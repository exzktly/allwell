"""Assemble one acquisition record from the archives actually published.

Headers identify kept channel/field/timepoint tiles, so cancelled, resumed and
subset conversions do not advertise planned pixels that never reached disk.
Raw plane timestamps stay transient and reduce to one clock per timepoint.
"""

from __future__ import annotations

import copy
import zipfile
import logging
from contextlib import contextmanager
from datetime import datetime
from itertools import groupby
from pathlib import Path

from pipeline.czi_read import AcquisitionClock, CziReader
from pipeline.timepoints import elapsed_hour_tokens
from util.acquisition_record import (
    AcquisitionRecordError, RECORD_FILENAME, new_record, new_timepoint, parse_record_text,
    publication_marker, record_plane_cut, source_z_step, write_record_file,
)
from util.image_exts import is_run_input_member
from util.json_write import write_json_atomic
from util.zip_write import atomic_zip
from util.well_token import well_archives

FRAME_COMMENT_PREFIX = b"allwell:czi-source-timepoint="

#: The slow metadata passes a conversion reports through ``RecordBuilder.report``. Each reads metadata only, no
#: pixels, but one plane at a time, so on a large plate or a network drive each can take minutes with nothing else
#: on screen moving: the first before any archive is written, the other two after the last one.
STAGE_TIMES = "times"          # reading every tile's acquisition time, to name the timepoints
STAGE_ARCHIVES = "archives"    # listing what each published archive holds
STAGE_TILES = "tiles"          # reading the metadata of every published tile for the record
STAGE_NAMES = "names"          # renaming archives an earlier conversion wrote under another naming rule


def frame_comment(index):
    """A native ordinal for recovery, never a per-image acquisition clock."""
    return FRAME_COMMENT_PREFIX + str(index).encode("ascii")


def shared_timepoint_tokens(timepoints):
    """Shared starts feed the existing rounded naming rules; timezone stays native."""
    indices = sorted(timepoints)
    positional = {index: f"t{index}" for index in indices}
    if len(indices) == 1:
        # A single frame is named 0h by rule, with or without a clock: nothing about the name is
        # degraded, so no reason is given. The unknown start itself stays visible as the
        # timepoint's null started_at with its own start_reason.
        return {indices[0]: "0h"}, None
    if any(timepoints[index]["started_at"] is None for index in indices):
        return positional, "Some shared acquisition starts are unknown"
    stamps = {index: datetime.fromisoformat(timepoints[index]["started_at"])
              for index in indices}
    if len({stamp.tzinfo is not None for stamp in stamps.values()}) > 1:
        return positional, "Shared acquisition starts mix zoned and unzoned clocks"
    if not stamps:
        return {}, None
    origin = stamps[indices[0]]
    hours = {ordinal: (stamps[index] - origin).total_seconds() / 3600
             for ordinal, index in enumerate(indices)}
    named = elapsed_hour_tokens(hours, len(indices))
    if named.tokens is None:
        return positional, "; ".join(named.reasons)
    return dict(zip(indices, named.tokens)), named.note or None


def source_stamp(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def _stated_depth(layout) -> int:
    """The planes per image a layout holds: its deepest channel's, which :func:`_depth_by_channel` refines."""
    depths = layout.z_planes_by_channel.values()
    return int(max(depths)) if depths else int(layout.size_z)


def _depth_by_channel(layout) -> "dict[str, int] | None":
    """``{channel name: depth}`` when the channels differ in depth, else ``None`` (one depth says it all)."""
    depths = {name: int(layout.z_planes_by_channel.get(index, 1))
              for index, name in enumerate(layout.channel_names)}
    return depths if len(set(depths.values())) > 1 else None


class StageReporter:
    """Turns ``RecordBuilder.report`` counts into what a person watching the conversion sees.

    Each stage logs one line as it starts, saying what it does and that the dataset is not usable until it ends,
    and one as it ends, with how long it took. In between, *status* receives a short running count, at most every
    *interval* seconds, so a pass over hundreds of thousands of tiles repaints a label a few times a second rather
    than once per tile. *log* and *status* may be ``None``; *clock* is injectable for tests.
    """

    #: stage -> (the line that starts it, the status prefix, the unit counted)
    TEXT = {
        STAGE_TIMES: ("Reading the acquisition time of every tile, to name the timepoints, before any archive is "
                      "written", "Reading acquisition times", "tile(s)"),
        STAGE_ARCHIVES: ("All archives written. Writing the acquisition record (in/acquisition.json), which the "
                         "dataset cannot be analysed without: checking the archives",
                         "Writing the acquisition record: checking archives", "archive(s)"),
        STAGE_TILES: ("Writing the acquisition record: reading the metadata of every converted tile",
                      "Writing the acquisition record", "tile(s)"),
        STAGE_NAMES: ("Writing the acquisition record: checking every archive's image names, and rewriting any "
                      "an earlier conversion named under another rule",
                      "Writing the acquisition record: checking names", "archive(s)"),
    }

    def __init__(self, log=None, status=None, *, interval: float = 0.25, clock=None):
        import time

        self._log, self._status = log, status
        self._interval = interval
        self._clock = clock or time.monotonic
        self._started: dict = {}
        self._finished: set = set()
        self._last_status = None

    def __call__(self, stage: str, done: int, total: int) -> None:
        if stage in self._finished:
            return
        start_line, prefix, unit = self.TEXT[stage]
        now = self._clock()
        if stage not in self._started:
            self._started[stage] = now
            if self._log:
                self._log(f"[czi] {start_line} ({total:,} {unit})…\n")
            self._show(f"{prefix}: 0 of {total:,} {unit}…", now)
        if done >= total:
            self._finished.add(stage)
            self._show(f"{prefix}: {total:,} of {total:,} {unit}", now)
            if self._log:
                self._log(f"[czi] {prefix} — done in {now - self._started[stage]:.1f}s.\n")
        elif self._last_status is None or now - self._last_status >= self._interval:
            self._show(f"{prefix}: {done:,} of {total:,} {unit}…", now)

    def _show(self, text: str, now: float) -> None:
        self._last_status = now
        if self._status:
            self._status(text)


def _coordinate(readings, attribute) -> list | None:
    positions = {getattr(item, attribute) for item in readings
                 if getattr(item, attribute) is not None}
    return list(next(iter(positions))) if len(positions) == 1 else None


class RecordBuilder:
    """Source catalog and immutable file identity for one conversion."""

    def __init__(self, directory, source, positions, timepoint_plan, experiment, *, stamps=None, report=None,
                 z_import=None, z_kept=None):
        #: The original Z indices the conversion kept, ``None`` when every plane was (the plane plan, tracker I10b).
        self.z_kept = z_kept
        #: The conversion's resolved Z choice (``"kept"``, ``"max_projection"`` or ``None``); recorded only
        #: where the source holds a stack.
        self.z_import = z_import
        self.directory = Path(directory)
        #: ``(stage, done, total)`` as the slow metadata passes advance: ``STAGE_TIMES`` while the acquisition
        #: clocks are read before any archive is written, then ``STAGE_ARCHIVES`` and ``STAGE_TILES`` while the
        #: record is built after the last one. Each pass reports ``done == 0`` first and ``done == total`` last.
        self.report = report or (lambda stage, done, total: None)
        self.layouts = dict(zip(source.files, source.layouts))
        self.stamps = {path: source_stamp(path) if stamps is None else stamps[path]
                       for path in source.files}
        self.experiment = experiment
        self.channels = source.layout.channel_names
        self.source_time_count = source.layout.size_t
        self.aliases = {token: index for index, token in timepoint_plan}
        previous = self.directory / RECORD_FILENAME
        if previous.exists():
            payload = parse_record_text(previous.read_text(encoding="utf-8"), source=str(previous))
            self.aliases.update({token: data["source_timepoint_index"]
                                 for token, data in payload["timepoints"].items()
                                 if data.get("source_timepoint_index") is not None})
        self.positions = {}
        for well, fields in positions.items():
            for field, position in enumerate(fields):
                for t_index, _token in timepoint_plan:
                    self.positions[well, f"f{field}", t_index] = position, t_index
        self.clocks = self._source_clocks()
        self.tokens, self.naming_reason = shared_timepoint_tokens(
            {index: clock.summary() for index, clock in self.clocks.items()})
        self.final_tokens = []

    def _source_clocks(self):
        clocks = {}
        fields = {(well, field): position
                  for (well, field, _index), (position, _t) in self.positions.items()}
        ordered = sorted(fields, key=lambda key: (fields[key].path, key))
        total, done = len(ordered) * self.source_time_count, 0
        self.report(STAGE_TIMES, 0, total)
        for path, keys in groupby(ordered, key=lambda key: fields[key].path):
            with CziReader(path, self.layouts[path]) as reader:
                for key in keys:
                    position = fields[key]
                    for index in range(self.source_time_count):
                        readings = reader.position_metadata(position.scene, position.tile, index)
                        clocks.setdefault(index, AcquisitionClock()).add_tile(
                            item.acquired_at for item in readings)
                        done += 1
                        self.report(STAGE_TIMES, done, total)
        if done < total or not total:
            self.report(STAGE_TIMES, total, total)
        self._unchanged()
        return clocks

    def _correct_name(self, info, well):
        key, channel = self._identity(info, well)
        return info.filename == (f"{self.experiment}_{self.channels[channel]}_"
                                 f"{well}_{key[1]}_{self.tokens[key[2]]}.tif")

    def _identity(self, info, well):
        prefix, token = info.filename.rsplit("_", 1)
        token = token.removesuffix(".tif")
        if info.comment.startswith(FRAME_COMMENT_PREFIX):
            index = int(info.comment[len(FRAME_COMMENT_PREFIX):])
        else:
            index = self.aliases.get(token)
        for channel, name in enumerate(self.channels):
            head = f"{self.experiment}_{name}_{well}_"
            if prefix.startswith(head):
                key = well, prefix[len(head):], index
                if key in self.positions:
                    return key, channel
        raise AcquisitionRecordError(
            f"{well}.zip: {info.filename!r} does not belong to this CZI conversion")

    def _published_tiles(self, *, ignore_wells=(), report=False):
        tiles = {}
        archives = [path for path in well_archives(self.directory) if path.stem not in ignore_wells]
        if report:
            self.report(STAGE_ARCHIVES, 0, len(archives))
        for done, path in enumerate(archives, 1):
            with zipfile.ZipFile(path) as archive:
                found = False
                for info in archive.infolist():
                    if not is_run_input_member(info.filename):
                        continue
                    key, channel = self._identity(info, path.stem)
                    tiles.setdefault(key, set()).add(channel)
                    found = True
                if not found:
                    raise AcquisitionRecordError(f"{path.name} has no published input images")
            if report:
                self.report(STAGE_ARCHIVES, done, len(archives))
        return tiles

    def well_complete(self, well):
        path = self.directory / f"{well}.zip"
        if not path.exists():
            return False
        try:
            with zipfile.ZipFile(path) as archive:
                images = [info for info in archive.infolist()
                          if is_run_input_member(info.filename)]
                if not all(self._correct_name(info, well) for info in images):
                    return False
                actual = [self._identity(info, well) for info in images
                          if is_run_input_member(info.filename)]
        except (AcquisitionRecordError, ValueError, zipfile.BadZipFile):
            return False
        expected = {(key, channel) for key in self.positions if key[0] == well
                    for channel in range(len(self.channels))}
        return len(actual) == len(expected) and set(actual) == expected

    def _relabel(self, tokens):
        archives = well_archives(self.directory)
        for done, path in enumerate(archives):
            self.report(STAGE_NAMES, done, len(archives))
            with zipfile.ZipFile(path) as source:
                renamed = []
                for info in source.infolist():
                    target = copy.copy(info)
                    if is_run_input_member(info.filename):
                        key, channel = self._identity(info, path.stem)
                        well, field, index = key
                        target.filename = (f"{self.experiment}_{self.channels[channel]}_"
                                           f"{well}_{field}_{tokens[index]}.tif")
                        target.comment = frame_comment(index)
                    renamed.append((info, target))
                if all(old.filename == new.filename and old.comment == new.comment
                       for old, new in renamed):
                    continue
            # Windows cannot replace an archive while its old read handle is
            # open. Close the source before atomic_zip publishes the staging file.
            with atomic_zip(path, compression=zipfile.ZIP_STORED) as destination:
                with zipfile.ZipFile(path) as source:
                    destination.comment = source.comment
                    for old, new in renamed:
                        destination.writestr(new, source.read(old))
        self.report(STAGE_NAMES, len(archives), len(archives))

    def preflight(self, selected_wells):
        """Retained archives must belong to the source before pixels change."""
        self._unchanged()
        retained = self._published_tiles(ignore_wells=selected_wells)
        self._check_retained_names(selected_wells)
        active = {position.path for key, (position, _t) in self.positions.items()
                  if key[0] in selected_wells or key in retained}
        if len({path.name for path in active}) != len(active):
            raise AcquisitionRecordError("Source filenames are not unique; tile provenance would be ambiguous")
        # One acquisition cannot carry two different known magnifications.
        # Unknown axes remain unknown rather than borrowed from another file.
        for axis in ("x", "y"):
            known = {self.layouts[path].pixel_size_um[axis] for path in active
                     if self.layouts[path].pixel_size_um[axis] is not None}
            if len(known) > 1:
                raise AcquisitionRecordError(
                    f"CZI files disagree about pixel_size_um.{axis}: {sorted(known)}")

    def _check_retained_names(self, selected_wells):
        for path in well_archives(self.directory):
            if path.stem in selected_wells:
                continue
            with zipfile.ZipFile(path) as archive:
                if any(not self._correct_name(info, path.stem) for info in archive.infolist()
                       if is_run_input_member(info.filename)):
                    raise AcquisitionRecordError(
                        f"{path.stem} uses the former timepoint naming rule; include that well "
                        "in the resumed selection so it can be re-converted")

    def build(self):
        self._unchanged()
        return self._assemble()

    def _unchanged(self):
        for path, stamp in self.stamps.items():
            if source_stamp(path) != stamp:
                raise AcquisitionRecordError(f"Source changed during conversion: {path.name}")

    def _assemble(self):
        published = self._published_tiles(report=True)
        record = new_record()
        clocks = self.clocks
        used_paths = {}
        sizes_by_timepoint = {}
        ordered = sorted(published, key=lambda key: (self.positions[key][0].path, key))
        self.report(STAGE_TILES, 0, len(ordered))
        done = 0
        for path, keys in groupby(ordered, key=lambda key: self.positions[key][0].path):
            with CziReader(path, self.layouts[path]) as reader:
                for key in keys:
                    done += 1
                    self.report(STAGE_TILES, done, len(ordered))
                    well, field, token = key
                    position, t_index = self.positions[key]
                    readings = reader.position_metadata(
                        position.scene, position.tile, t_index, channels=sorted(published[key]))
                    used_paths.setdefault(token, set()).add(path)
                    sizes_by_timepoint.setdefault(token, set()).update(
                        item.tile_size_px for item in readings)
                    record["tiles"].append({
                        "well": well, "field": field, "timepoint": token,
                        "mosaic_xy_px": _coordinate(readings, "mosaic_xy_px"),
                        "stage_xy_um": _coordinate(readings, "stage_xy_um"),
                        "source_file": path.name,
                    })
        for token, paths in used_paths.items():
            metadata = new_timepoint()
            metadata.update(clocks[token].summary())
            metadata["source_timepoint_index"] = token
            for axis in ("x", "y"):
                scales = {self.layouts[path].pixel_size_um[axis] for path in paths}
                metadata["pixel_size_um"][axis] = next(iter(scales)) if len(scales) == 1 else None
                sizes = {size[0 if axis == "x" else 1] if size is not None else None
                         for size in sizes_by_timepoint[token]}
                metadata["tile_size_px"][axis] = next(iter(sizes)) if len(sizes) == 1 else None
            z_step, unstated = source_z_step([self.layouts[path].z_step_um for path in paths], "files")
            depths = {_stated_depth(self.layouts[path]) for path in paths}
            metadata["z_step_um"] = z_step
            metadata["z_planes"] = next(iter(depths)) if len(depths) == 1 else None
            metadata["z_step_acquired_um"] = metadata["z_step_um"]
            # Gated on the deepest file, not on the agreed depth: files of different depth agree on none
            # (``z_planes`` is ``null``), and a projected set must still say it was projected.
            deepest = max(_stated_depth(self.layouts[path]) for path in paths)
            if deepest > 1:
                metadata["z_import"] = self.z_import
                # The plan was made against the deepest channel of the set, so it names planes a shallower file
                # does not hold; what is recorded is the cut of the deepest, which is what ``z_planes`` counts.
                record_plane_cut(metadata, self.z_kept, z_import=self.z_import, unstated=unstated)
            by_channel = [_depth_by_channel(self.layouts[path]) for path in paths]
            if by_channel[0] is not None and all(item == by_channel[0] for item in by_channel):
                metadata["z_planes_by_channel"] = by_channel[0]
            record["timepoints"][token] = metadata
        paths = set().union(*used_paths.values()) if used_paths else set()
        record["source_files"] = sorted(path.name for path in paths)
        record["clock_source_file_stats"] = {
            path.name: {"size": stamp[0], "mtime_ns": stamp[1]}
            for path, stamp in sorted(self.stamps.items())}
        record["source_file_stats"] = {
            path.name: {"size": self.stamps[path][0], "mtime_ns": self.stamps[path][1]}
            for path in sorted(paths)}
        tokens, reason = self.tokens, self.naming_reason
        record["timepoints"] = {tokens[index]: metadata
                                for index, metadata in record["timepoints"].items()}
        for tile in record["tiles"]:
            tile["timepoint"] = tokens[tile["timepoint"]]
        record["timepoint_naming"] = {"reason": reason}
        self._relabel(tokens)
        self.final_tokens = [tokens[index] for index in sorted(used_paths)]
        self._unchanged()
        return record


@contextmanager
def acquisition_publication(builder):
    """Guard ZIP/JSON changes; preserve precise partial output on exceptions.

    A metadata failure or hard interruption leaves the guard. A matching resume
    reconstructs from source and actual ZIP headers. This is a guarded publish,
    not an assertion that two filesystem replacements are one atomic operation.
    """
    path = builder.directory / RECORD_FILENAME
    marker = publication_marker(path)
    write_json_atomic(marker, {"source_files": sorted(p.name for p in builder.layouts)})
    try:
        yield
    except BaseException:
        # The conversion failed or was cancelled. Publish what was actually written so a resume
        # can pick it up, but never let a failure to publish replace the error that is in
        # flight: a cancel must still reach the caller as a cancel. If publication fails the
        # marker stays, which is the state that says the conversion has to be resumed.
        try:
            _publish_record(builder, path, marker)
        except Exception as failure:
            logging.getLogger(__name__).warning(
                "Could not publish the partial acquisition record (%s); the dataset stays marked "
                "for resumption", failure)
        raise
    else:
        _publish_record(builder, path, marker)


def _publish_record(builder, path, marker):
    write_record_file(path, builder.build())
    marker.unlink()


def prepare_publication(directory, source, well_map, plan, experiment, stamps, selected, *, report=None,
                        z_import=None, z_kept=None):
    builder = RecordBuilder(directory, source, dict(zip(well_map.wells, well_map.positions)),
                            plan, experiment, stamps=stamps, report=report, z_import=z_import, z_kept=z_kept)
    builder.preflight({well_map.wells[index] for index in selected})
    return builder


def resumable_wells(builder, well_map, selected):
    return {well_map.wells[index] for index in selected
            if builder.well_complete(well_map.wells[index])}


def source_catalog(selected, files):
    from pipeline.czi_set import discover_czi_files
    paths = list(files) if files is not None else discover_czi_files(selected)
    return paths, {path: source_stamp(path) for path in paths}
