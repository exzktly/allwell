"""De-interleave a single packed OME-TIFF into per-well ``.zip`` archives.

Some acquisition software emits one OME-TIFF holding every timepoint, channel,
Z-plane and stage position (well × field-of-view) of a plate scan, with the
dimension order described in the embedded OME-XML metadata. All-Well's pipeline,
by contrast, is filename-token driven: it wants one 2-D TIFF per
(channel, well, FOV, timepoint), named to the filename schema, grouped per well.

This module bridges the two by *exploding* the packed file directly into the
per-well ``<WELL>.zip`` archives the pipeline reads — the same layout
``resolve_input_output`` accepts as ready input (no ``well_plate_zipper`` pass).
Wells are converted in parallel across a thread pool, each written as one atomic
archive (``util.zip_write.atomic_zip``), which also collapses the thousands of
per-file fsyncs a loose-TIF explode would cost into two per well.

Two axes get special handling:

* **Z** is collapsed by **maximum-intensity projection** per (position, T, C) —
  the standard reduction for fluorescence quantification.
* the **stage-position** axis (one OME ``Image`` / ``tifffile`` series per
  position) is mapped to a 96-well label via :mod:`util.plate_grid`, using the
  serpentine acquisition order and the imaged well-grid dimensions the user
  supplies. Each position is one well × FOV; FOVs-per-well is derived as
  ``n_positions / (grid_rows * grid_cols)``.

Channel names and timepoint labels come from the OME-XML when present, falling
back to positional tokens (``c0``, ``t0``) otherwise.

Depends only on numpy + tifffile (like :mod:`pipeline.io`) plus the stdlib and
the ``util`` helpers — no ``review`` / ``widgets`` / Qt imports, so it stays
inside the pipeline self-sufficiency contract (ARCHITECTURE §6.2).
"""

from __future__ import annotations

import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import numpy as np
import tifffile

from pipeline.explode_common import (
    ExplodeCancelled,
    ExplodeResult,
    encode_stack,
    encode_tiff,
    elapsed_hour_tokens,
    expected_members,
    hours_token,
    kept_planes_note,
    pick_workers,
    plane_plan,
    planes_kept,
    publishing_total,
    resolve_positions,
    resolve_z_import,
    stored_depth,
    kept_timepoints_note,
    subset_note,
    timepoint_plan,
    well_is_complete,
    wells_to_convert,
    worker_groups,
)
from pipeline.converter_record import discard_record, publish_record
from pipeline.io import first_2d_plane
from pipeline.zstack import running_max
from util.filename_token import safe_token
from util.plate_grid import block_well_labels, normalize_well_order
from util.zip_write import atomic_zip
from util.z_words import plane_list, z_log_note

# How a single-image file's flat T-frame sequence splits into (position, timepoint):
#   "single"      — every frame is a distinct position; one timepoint.
#   "pos_in_time" — time on the outside: frame = t*n_positions + p.
#   "time_in_pos" — position on the outside: frame = p*n_timepoints + t.
FRAME_ORDERS = ("single", "pos_in_time", "time_in_pos")


#: The cancellation this exploder raises. It is :class:`
#: ~pipeline.explode_common.ExplodeCancelled` itself rather than a subclass of
#: it: the two importers stop for the same reason and a caller that catches one
#: means to catch the other. Kept under this name because it is the name
#: ``datasets.ome_import`` raises and catches, and renaming a module's public
#: exception to tidy an alias is a change with no user on either end of it.
OmeExplodeCancelled = ExplodeCancelled


@dataclass
class OmeLayout:
    """The dimensions and metadata labels read from a packed OME-TIFF.

    Two structures are represented:

    * **Multi-image** — the plate scan is stored as several OME ``<Image>``
      elements (one ``tifffile`` series each), one per stage position. Then
      ``single_image`` is False, ``n_positions`` is the series count, and
      ``size_t`` is the timepoints *per* position.
    * **Single-image packed** — one ``<Image>`` whose ``T`` axis packs every
      stage position (and any real timepoints) into one flat frame sequence,
      because OME allows only X/Y/Z/C/T in an Image (no position dimension).
      Then ``single_image`` is True and ``n_frames`` is that ``SizeT`` frame
      count; how it splits into positions × timepoints is decided at explode time
      from the user's grid and frame-order.

    The fields after ``n_frames`` describe the file's *soundness* rather than its
    shape — whether it is an OME-TIFF at all, whether the dimensions it declares
    are the ones it turned out to have, and whether every plane it declares is
    backed by image data. :meth:`validation_report` turns them into the one
    sentence a caller shows; :func:`series_page_gaps` defines what a gap is.
    """

    n_positions: int
    size_t: int
    size_c: int
    size_z: int
    channel_names: list[str]      # length == size_c
    timepoint_tokens: list[str]   # length == size_t (multi-image only)
    axes_per_series: list[str]    # tifffile axes string per series
    # T/C/Z as each series actually holds them. `size_t`/`size_c`/`size_z`
    # above come from series[0] alone, which is the whole plate's shape only if
    # every position agrees — and a plate whose acquisition was stopped early at
    # one well does not. Recorded so `validation_report` can say so before a
    # single archive is written.
    sizes_per_series: list[dict[str, int]] = field(default_factory=list)
    #: What the user should be told about the timepoint names — a whole
    #: sentence, or ``""``. Never empty when they are positional *because*
    #: something was unreadable, since a plate named by position with nothing
    #: said about it is indistinguishable from one whose writer recorded no
    #: ``DeltaT`` at all.
    timepoint_note: str = ""
    single_image: bool = False
    n_frames: int = 0             # single-image: the T-axis frame count
    total_planes: int = 0         # image planes the metadata declares, all series
    missing_planes: int = 0       # of those, the ones the file holds no data for
    # Series indices (= stage positions, for a multi-image file) holding at least
    # one missing plane; the first missing plane's index within its own series
    # (-1 when none), which locates the shortfall in a single-image file where
    # there are no positions to name; and companion files the OME-XML references
    # that are not on disk beside the source — the usual reason planes go missing.
    incomplete_positions: list[int] = field(default_factory=list)
    first_missing_plane: int = -1
    missing_files: list[str] = field(default_factory=list)
    # Is this an OME-TIFF at all, and did its OME structure survive the read?
    # Three separate questions, because a plain TIFF stack is a legitimate input
    # here while a *named* ``.ome.tif`` with no readable OME-XML is a damaged
    # one. ``series_kind`` is ``tifffile``'s own verdict: anything other than
    # ``"ome"`` means it declined to build the series from the OME structure and
    # fell back to enumerating pages, so channel and timepoint identity are
    # guesses whatever the metadata says.
    named_ome: bool = False
    has_ome_xml: bool = True
    series_kind: str = "ome"
    # ``SizeT``/``SizeC``/``SizeZ`` as the OME-XML states them, against which the
    # series tifffile actually produced is checked: a file can declare forty
    # frames and yield one.
    declared_sizes: dict[str, int] = field(default_factory=dict)
    # Physical IFDs in the file that no series slot references. Non-zero means
    # image data is present that the metadata's index map never points at — the
    # third cause of a missing plane, and the only one where nothing is lost.
    unreferenced_pages: int = 0
    # What ``tifffile`` itself said while reading. It diagnoses every fault here
    # (bad page offsets, out-of-range TiffData indices, missing companion files)
    # and writes it to a logger, so a caller that does not listen throws the
    # file's own account of what is wrong with it away.
    warnings: list[str] = field(default_factory=list)
    # ``(x, y)`` stage coordinates per plane, in the OME-XML's plane order, for
    # callers that infer the plate layout from where the images were taken.
    stage_positions: list[tuple[float, float]] = field(default_factory=list)
    # True when those coordinates were converted to **micrometres** from a unit
    # the file stated. Without it a layout can only be read from the *ratios*
    # between positions, which cannot tell wells two apart from wells one apart
    # unless something in the scan is adjacent; with it, a coordinate names its
    # well outright. False when the file states no unit, or states one that is
    # not a length (OME's default for PositionX is "reference frame", which is
    # the microscope's own and has no fixed size).
    stage_positions_in_um: bool = False
    #: The spacing between adjacent Z-planes (µm) every image states, ``None`` when none does or they differ.
    z_step_um: float | None = None
    # What metadata the file turned out to carry, as ``{source: count}``, and a
    # sample of the keys in it. Neither is used to decide anything — they exist
    # so a file that yields no layout can say what it *does* hold instead of
    # only what it does not. Without that, "no stage coordinates" is
    # indistinguishable from "looked in the wrong place", and the only way to
    # tell them apart is to have the file in hand.
    metadata_blocks: dict[str, int] = field(default_factory=dict)
    metadata_key_sample: list[str] = field(default_factory=list)
    # One name per ``<Image>``, from its ``<StageLabel>`` or its own ``Name``.
    # Coordinates say where on the *stage* a position was; only these ever say
    # where on the *plate*, so they are the one place a starting well can come
    # from rather than be typed.
    position_names: list[str] = field(default_factory=list)
    # The channel names as the OME-XML spells them, before ``safe_token``
    # strips them to filename tokens. Kept only so a token collision can name
    # the two channels a user has to go and rename; nothing decides anything
    # from these.
    raw_channel_names: list[str] = field(default_factory=list)
    #: The ``Type`` the file's ``<Experiment>`` declares (OME's own terms: ``"TimeLapse"``, ``"ZStack"``, ...), ``[]`` when it
    #: has none. The one statement a file with no stage coordinates makes about what its ``T`` axis is.
    experiment_types: list[str] = field(default_factory=list)

    def _colliding_tokens(self) -> tuple[str, str, list[str]] | None:
        """The first token collision the exploded filenames would carry.

        Returns ``(what, token, the names that produced it)``, or ``None``.

        Every image is published as
        ``<experiment>_<channel>_<well>_f<fov>_<timepoint>.tif``, so two channels
        whose names reduce to the same token — ``"488 nm"`` and ``"488nm"``,
        ``"GFP-1"`` and ``"GFP_1"``, or simply two channels both called ``GFP`` —
        write the *same member name* into one archive. ``zipfile`` accepts that
        with a ``UserWarning`` and keeps both copies of the bytes; a reader
        returns only the last, so one channel is unreachable and the run reports
        two images written for one readable image. ``atomic_zip``'s
        verification cannot catch it either: the duplicate name is on both sides
        of the comparison, so ``landed == written``. The same holds for two
        timepoints whose ``DeltaT`` values render alike at ``%g``'s six
        significant figures — though :func:`_parse_ome_labels` heads that half
        off by falling back to positional tokens, so in practice this fires on
        channel names. The timepoint arm stays because the invariant belongs to
        the member name rather than to one producer of it.
        """
        for what, tokens, sources in (
            ("channel", self.channel_names,
             self.raw_channel_names or self.channel_names),
            ("timepoint", self.timepoint_tokens, self.timepoint_tokens),
        ):
            # Keyed case-**insensitively**, because every consumer of these
            # tokens folds case: `_SchemaReader.channel`, `auto_threshold`'s
            # member index and `process_microscopy`'s two grouping sites all
            # `.lower()` the channel they read out of a filename. So `GFP` and
            # `gfp` write two distinct member names, pass this check and pass
            # `atomic_zip` — and then collapse into one key downstream, which
            # is the same channel-becomes-unreachable outcome by a slower
            # route. Comparing raw tokens made the refusal blind to exactly
            # the pair a user is most likely to produce.
            seen: dict[str, list[str]] = {}
            for i, tok in enumerate(tokens):
                src = sources[i] if i < len(sources) else tok
                seen.setdefault(str(tok).lower(), []).append(str(src))
            for tok, names in seen.items():
                if len(names) > 1:
                    return what, tok, names
        return None

    def z_depths(self) -> tuple[int, int]:
        """``(shallowest, deepest)`` Z depth over the positions (series), each at least 1.

        Equal for a plate whose positions all hold the same stack. ``size_z`` is series 0's
        alone, so a run's Z choice is resolved against the deepest, which is what the
        conversion reads.
        """
        depths = [int(s.get("Z", 1)) for s in self.sizes_per_series] or [int(self.size_z)]
        depths = [max(1, d) for d in depths]
        return min(depths), max(depths)

    def position_depths(self) -> list[int]:
        """Each series' Z depth, in series order (at least 1): one entry per position of a multi-image file."""
        depths = [max(1, int(s.get("Z", 1))) for s in self.sizes_per_series]
        return depths or [max(1, int(self.size_z))]

    def depth_at(self, position: int) -> int:
        """The Z depth of stage position *position*: its own series' for a multi-image file, the one series' for
        a packed single-image file, whose positions all share it."""
        depths = self.position_depths()
        return depths[0] if self.single_image else depths[min(position, len(depths) - 1)]

    def _ragged_positions(self) -> tuple[str, int, int, int] | None:
        """The first axis on which the positions disagree, or ``None``.

        Returns ``(axis label, series-0 size, offending index, its size)``.
        Single-image files have one series and cannot be ragged.

        **T and C only.** Those are the axes the explode loop indexes, once per
        position, from series 0's sizes — so a position that holds fewer of
        them is asked for a plane it does not have. Z is not one of them: each
        position is read for its own depth, so positions with different stack
        depths (routine with per-position autofocus) convert correctly and
        produce exactly the members they should — a stack of that position's
        own depth when planes are kept, its maximum when projected. Blocking on
        Z refused a sound file. A differing depth is not hidden for that:
        :meth:`z_depths` reports it, the converter's readout states it, and the
        log names it.
        """
        if self.single_image or len(self.sizes_per_series) < 2:
            return None
        labels = {"T": "timepoints", "C": "channels"}
        first = self.sizes_per_series[0]
        for ax in ("T", "C"):
            want = int(first.get(ax, 1))
            for i, sizes in enumerate(self.sizes_per_series[1:], start=1):
                got = int(sizes.get(ax, 1))
                if got != want:
                    return labels[ax], want, i, got
        return None

    def validation_report(self, name: str = "") -> str:
        """The one blocking problem with this file, or ``""`` if it is sound.

        Ordered by how far upstream the fault is: a file that is not an OME-TIFF
        cannot have its dimensions checked, and dimensions that were not
        realised make a plane count meaningless. Each branch names the remedy,
        because the causes need different ones and the wrong remedy costs a
        re-export of a plate that did not need one.
        """
        subject = name or "This file"
        detail = f" {self.warnings[0]}" if self.warnings else ""
        # A plain TIFF stack carries no OME-XML and is a legitimate input, so
        # only a file *named* .ome.tif is expected to have any: one that does
        # not has almost certainly been truncated in transit, which leaves a
        # structurally valid TIFF holding a fraction of the plate.
        if self.named_ome and not self.has_ome_xml:
            return (
                f"{subject} has no readable OME metadata, so the wells, channels "
                f"and timepoints it holds are unknown.{detail} A copy that stopped "
                f"part-way does this — the file still opens as a plain TIFF and "
                f"reads as a fraction of its real size. Check its size against the "
                f"original and copy it again."
            )
        if self.has_ome_xml and self.series_kind != "ome":
            return (
                f"{subject} carries OME metadata that does not describe its pages, "
                f"so the reader fell back to a plain sequence and the channel and "
                f"timepoint of each plane are unknown.{detail} Re-export it from "
                f"the acquisition software."
            )
        # Every position must agree about T/C/Z, because the explode loop asks
        # each of them for `t` in `range(self.size_t)` and `size_t` is read from
        # series[0] alone. A position holding fewer used to have its last frame
        # written out again under each later timepoint's name — a fold-change
        # over time of exactly 1.000, indistinguishable from a measured null.
        # The file is not damaged and declares nothing false, so none of the
        # checks above sees it: it is honestly describing two differently
        # shaped Images.
        ragged = self._ragged_positions()
        if ragged:
            ax, first, odd_pos, odd = ragged
            return (
                f"{subject} holds {self.n_positions} stage positions that do "
                f"not agree about how many {ax} they have: position 1 has "
                f"{first} and position {odd_pos + 1} has {odd}. Every position "
                f"has to carry the same {ax} for the timepoints and channels to "
                f"line up across the plate. Re-export it from the acquisition "
                f"software, or export the affected position separately."
            )
        # Names, not shape: two channels (or two timepoints) that reduce to one
        # filename token would publish one member name twice, and the second
        # copy is unreachable for ever after. Refused here, before an archive is
        # written, because nothing downstream can see it — see
        # :meth:`_colliding_tokens`.
        collision = self._colliding_tokens()
        if collision:
            what, tok, names = collision
            shown = ", ".join(repr(n) for n in names)
            return (
                f"{subject} has {len(names)} {what}s whose names all reduce to "
                f"the filename token {tok!r}: {shown}. Every image is named "
                f"<experiment>_<channel>_<well>_f<fov>_<timepoint>.tif, so those "
                f"would be written to the same name inside one archive and only "
                f"the last would be readable — the rest would be lost without "
                f"the run reporting a single missing image. Rename the {what}s "
                f"in the acquisition software so they differ by more than "
                f"punctuation or spacing, and export again."
            )
        realised = self.n_frames if self.single_image else self.size_t
        declared_t = int(self.declared_sizes.get("T", 0))
        if self.single_image and declared_t and realised and declared_t != realised:
            return (
                f"{subject} declares SizeT={declared_t} but the image series it "
                f"produced holds {realised} — its metadata and its pages disagree, "
                f"so which plane is which cannot be trusted. Re-export it from the "
                f"acquisition software."
            )
        return self.missing_plane_report(name)

    def missing_plane_report(self, name: str = "") -> str:
        """A user-facing explanation of the file's missing planes, or ``""``.

        Returns the empty string when every declared plane is backed by image
        data. Otherwise the message names the shortfall and the likeliest cause,
        because the three causes need different fixes. Missing companion files
        are recovered by putting them back beside the source. An acquisition that
        stopped early has to be re-exported with the dimensions it really holds.
        And a **broken index map** — ``TiffData`` entries pointing at IFDs the
        file does not have, or carrying a coordinate outside the declared sizes,
        which ``tifffile`` reports and then leaves as a hole — loses nothing at
        all: the pixels are in the file and only the metadata is wrong, so
        telling that user to re-export a shorter file would throw away data that
        is there. The tell is *unreferenced pages*: image data the map never
        points at.
        """
        if self.missing_planes <= 0:
            return ""
        subject = f"{name} is incomplete" if name else "This OME-TIFF is incomplete"
        where = ""
        if self.single_image:
            if self.first_missing_plane >= 0:
                # Plane, not frame: the planes are ordered by the file's own
                # DimensionOrder, so a plane index is a frame index only when
                # there is a single channel and a single Z.
                where = (" The first plane with no image data is number "
                         f"{self.first_missing_plane} of {self.total_planes}.")
        elif self.incomplete_positions:
            shown = ", ".join(str(p) for p in self.incomplete_positions[:6])
            more = (f" and {len(self.incomplete_positions) - 6} more"
                    if len(self.incomplete_positions) > 6 else "")
            where = f" Affected stage position(s): {shown}{more}."
        if self.missing_files:
            cause = (
                " Companion file(s) the metadata references are not in the same "
                f"folder as the source: {', '.join(self.missing_files)}. Put them "
                "back beside it and convert again."
            )
        elif self.unreferenced_pages > 0:
            cause = (
                f" No image data is missing: the file still holds "
                f"{self.unreferenced_pages} image plane(s) that its own index map "
                "never points at, so the fault is in the metadata rather than the "
                "pixels. Re-export or repair the OME-XML rather than re-running "
                "the acquisition."
            )
        else:
            cause = (
                " That usually means the acquisition was stopped before it "
                "finished, leaving the planned dimensions in the header. "
                "Re-export the file with the dimensions it actually holds, or "
                "trim the run to the planes that were written."
            )
        return (
            f"{subject}: its OME metadata declares {self.total_planes} image "
            f"plane(s) but {self.missing_planes} of them carry no image data, so "
            f"converting would write blank images indistinguishable from real "
            f"ones.{where}{cause}"
        )


# OME's ``UnitsTime`` enumeration, as hours per unit. Only the units an
# acquisition realistically writes are listed, plus the spellings this module
# accepted before (``minute``, and the bare ``m`` that OME itself does not
# define). ``µ`` is here twice: MICRO SIGN (U+00B5) is what OME's schema uses and
# GREEK SMALL LETTER MU (U+03BC) is what several writers emit instead, and they
# are different characters.
#
# Anything *not* in this table is unknown, and unknown is not a synonym for
# seconds. Treating it as seconds is how a file whose DeltaT is in milliseconds
# produced a "1000h" token for a frame taken one hour in — the token becomes the
# filename's timepoint field and the app's chronological key, so every hours axis
# in Review was scaled by 1000. An unreadable unit now leaves the timepoint
# tokens positional (``t0``, ``t1``, …), which orders correctly and states no
# number it cannot back up.

#: Named for the module so a converted OME-TIFF's warnings land in the run log
#: beside everything else the pipeline says about that file.
_log = logging.getLogger(__name__)

#: SI symbols whose meaning depends on their case, and which therefore must be
#: matched **before** the case-insensitive table below. OME's `UnitsTime`
#: enumeration contains both `Ms` (megasecond) and `ms` (millisecond);
#: lower-casing the lookup folded them together and read a megasecond as a
#: millisecond — off by a factor of 10^9, which is the same class of error, an
#: order of magnitude worse, that reading every unit as seconds produced.
_DELTA_T_HOURS_PER_SYMBOL = {
    "Ms": 1_000_000.0 / 3600.0,     # megasecond
    "ks": 1_000.0 / 3600.0,         # kilosecond
    "hs": 100.0 / 3600.0,           # hectosecond
    "das": 10.0 / 3600.0,           # decasecond
    "ds": 0.1 / 3600.0,             # decisecond
    "cs": 0.01 / 3600.0,            # centisecond
    "ms": 1.0 / 3_600_000.0,        # millisecond
}

_DELTA_T_HOURS_PER_UNIT = {
    "ms": 1.0 / 3_600_000.0,
    "millisecond": 1.0 / 3_600_000.0,
    "milliseconds": 1.0 / 3_600_000.0,
    "µs": 1.0 / 3_600_000_000.0,
    "μs": 1.0 / 3_600_000_000.0,
    "us": 1.0 / 3_600_000_000.0,
    "microsecond": 1.0 / 3_600_000_000.0,
    "microseconds": 1.0 / 3_600_000_000.0,
    "ns": 1.0 / 3.6e12,
    "nanosecond": 1.0 / 3.6e12,
    "nanoseconds": 1.0 / 3.6e12,
    "s": 1.0 / 3600.0,
    "sec": 1.0 / 3600.0,
    "secs": 1.0 / 3600.0,
    "second": 1.0 / 3600.0,
    "seconds": 1.0 / 3600.0,
    "min": 1.0 / 60.0,
    "mins": 1.0 / 60.0,
    "minute": 1.0 / 60.0,
    "minutes": 1.0 / 60.0,
    "m": 1.0 / 60.0,
    "h": 1.0,
    "hr": 1.0,
    "hrs": 1.0,
    "hour": 1.0,
    "hours": 1.0,
    "d": 24.0,
    "day": 24.0,
    "days": 24.0,
}


def _localname(tag: str) -> str:
    """Strip an XML namespace (``{ns}Local`` → ``Local``)."""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


#: Rendering an elapsed hour into a filename token is shared with the CZI
#: converter — see :func:`pipeline.explode_common.hours_token` for why the two
#: must not have separate definitions of it.
_hours_token = hours_token


@dataclass(frozen=True)
class _DeltaTScan:
    """What one file's ``<Plane>`` elements yielded, and what they could not.

    Kept as a value rather than four return values because every field is
    evidence for the same decision — whether the timepoints can be named by
    elapsed time — and three of them exist only to be reported when they cannot.
    """

    hours_by_index: dict[int, float]
    unreadable_units: frozenset[str]
    unreadable_planes: int
    out_of_range: int


def _scan_delta_t(pixels, size_t: int) -> _DeltaTScan:
    """Read every ``<Plane>``'s ``DeltaT`` into hours, keyed by ``TheT``."""
    hours: dict[int, float] = {}
    unreadable: set[str] = set()
    unreadable_planes = 0
    out_of_range = 0
    for el in pixels:
        if _localname(el.tag) != "Plane":
            continue
        the_t = el.get("TheT")
        delta = el.get("DeltaT")
        if the_t is None or delta is None:
            continue
        try:
            ti = int(the_t)
            value = float(delta)
        except ValueError:
            continue
        # ``TheT`` is a zero-based index into the T axis, and a writer that
        # stamps it one-based is the common deviation. Unchecked, those keys
        # still satisfy the completeness test below while attaching every
        # elapsed time to the wrong array index — a file with TheT 1,2,3 and
        # SizeT 3 rendered ``['t0', '0h', '1h']``, mixing the two vocabularies
        # and giving two timepoints the same 0 h reading, with nothing saying so.
        if not (0 <= ti < size_t):
            out_of_range += 1
            continue
        # OME's default for DeltaT is seconds, so an *absent* unit is seconds.
        # An unrecognised one is not: it is a unit this module cannot convert.
        unit = (el.get("DeltaTUnit") or "s").strip()
        per_hour = _hours_per_unit(unit)
        if per_hour is None:
            unreadable.add(unit)
            unreadable_planes += 1
            continue
        hours.setdefault(ti, value * per_hour)
    return _DeltaTScan(hours, frozenset(unreadable), unreadable_planes,
                       out_of_range)


def _hours_per_unit(unit: str) -> float | None:
    """Hours per one *unit*, or ``None`` when this module cannot convert it."""
    # Case-sensitive symbols first: ``Ms`` and ``ms`` are different units and
    # only their case tells them apart.
    per_hour = _DELTA_T_HOURS_PER_SYMBOL.get(unit)
    if per_hour is not None:
        return per_hour
    if unit.lower() in _DELTA_T_HOURS_PER_SYMBOL:
        # A case-significant symbol in a spelling OME does not use. ``"MS"`` is
        # neither of its two, and lower-casing it would make it the millisecond
        # — the exact 10^9 fold that table exists to prevent. Silently picking
        # the smaller of two units a spelling could mean is worse than
        # declining to read it.
        return None
    return _DELTA_T_HOURS_PER_UNIT.get(unit.lower())


def _source_reasons(scan: _DeltaTScan, size_t: int) -> list[str]:
    """The reasons only OME-XML can produce, for the shared decision to carry.

    The generic ones — an incomplete set, a collision, a value the timepoint
    parser cannot read — belong to
    :func:`pipeline.explode_common.elapsed_hour_tokens`, because they are true
    of any source of elapsed times. These two are about how *this* file spelled
    them.
    """
    why: list[str] = []
    if scan.unreadable_units:
        why.append(
            f"{scan.unreadable_planes} plane(s) carry a DeltaTUnit this "
            f"converter cannot read ({', '.join(sorted(scan.unreadable_units))})")
    if scan.out_of_range:
        why.append(
            f"{scan.out_of_range} plane(s) carry a TheT outside "
            f"0..{size_t - 1}, so the file's T indexing is not this "
            f"converter's")
    return why


def _timepoint_tokens(pixels, size_t: int) -> tuple[list[str] | None, str]:
    """``["0h", "1h", …]`` from the planes' ``DeltaT``, or ``None``.

    Returned as ``(tokens, note)``. ``None`` tokens mean the caller keeps its
    positional ones, and the note is the one sentence saying why — carried back
    rather than only logged, because the converter page shows it before the run
    starts and a log line arrives too late to re-export a plate. Every route here is a *degradation*: the
    file stated a time and the archive will not carry it, so Review orders the
    timepoints by index and can put no number on an axis. Each one says so,
    because a ``t0``/``t1`` plate is otherwise indistinguishable from one whose
    writer recorded no ``DeltaT`` at all.

    The warning is emitted only when the fallback actually happens. Reporting an
    unreadable unit wherever one was seen said "the timepoints are named by
    position" about a file whose timepoints had resolved perfectly — one
    channel's planes carrying a bad unit while another's carried seconds is
    enough — and a log line asserting data loss that did not occur sends a user
    to re-export a plate for nothing.
    """
    scan = _scan_delta_t(pixels, size_t)
    if not size_t:
        return None, ""

    # The rendering, the completeness test and the collision test are shared
    # with the CZI converter; only the reasons peculiar to OME-XML are built
    # here (an unreadable DeltaTUnit, a TheT outside the file's own T axis).
    resolved = elapsed_hour_tokens(scan.hours_by_index, size_t,
                                   source_reasons=_source_reasons(scan, size_t))
    if resolved.tokens is not None:
        return resolved.tokens, (
            f"{resolved.note[:1].upper()}{resolved.note[1:]}."
            if resolved.note else "")
    if not resolved.reasons:
        return None, ""
    note = (f"Timepoints are named by position (t0, t1, …) rather than by "
            f"elapsed time — {'; '.join(resolved.reasons)}.")
    _log.warning("OME timepoints: %s", note)
    return None, note


def _parse_ome_labels(
    ome_xml: str | None, size_c: int, size_t: int
) -> tuple[list[str], list[str], list[str], str]:
    """Return ``(channel_names, timepoint_tokens, raw_channel_names)`` from OME-XML.

    Channel names come from the first ``Image``'s ``Channel`` elements (channels
    are the same across positions in a plate scan). ``raw_channel_names`` are
    those names before ``safe_token`` normalises them, which is what a refusal
    message has to quote: the user renames a channel in their acquisition
    software, not in the filename token it reduces to.

    Timepoint tokens come from the per-plane ``DeltaT`` when present — rendered
    as ``"<hours>h"`` so the app's timepoint parser reads them chronologically —
    otherwise positional ``t0``, ``t1``, …. :func:`_timepoint_tokens` owns that
    decision and says in the run log whenever it falls back. Any parse failure
    here falls back cleanly to positional tokens for both, so a malformed or
    absent metadata block never aborts the explode.
    """
    channel_names = [f"c{i}" for i in range(size_c)]
    timepoint_tokens = [f"t{i}" for i in range(size_t)]
    raw_names: list[str] = []
    if not ome_xml:
        return channel_names, timepoint_tokens, raw_names, ""

    try:
        root = ET.fromstring(ome_xml)
    except ET.ParseError:
        return channel_names, timepoint_tokens, raw_names, ""

    image = next((el for el in root.iter() if _localname(el.tag) == "Image"), None)
    if image is None:
        return channel_names, timepoint_tokens, raw_names, ""

    pixels = next(
        (el for el in image.iter() if _localname(el.tag) == "Pixels"), None
    )
    if pixels is None:
        return channel_names, timepoint_tokens, raw_names, ""

    # Channel names, in channel order.
    names: list[str] = []
    for el in pixels:
        if _localname(el.tag) == "Channel":
            names.append(el.get("Name") or "")
    if names:
        raw_names = [str(names[i]) if i < len(names) else "" for i in range(size_c)]
        channel_names = [
            safe_token(names[i] if i < len(names) else "", f"c{i}")
            for i in range(size_c)
        ]

    elapsed, note = _timepoint_tokens(pixels, size_t)
    timepoint_tokens = elapsed or timepoint_tokens

    return channel_names, timepoint_tokens, raw_names, note


# ``tifffile`` sizes a series' page list from the dimensions the *metadata*
# declares and leaves a slot ``None`` wherever the file carries no IFD for it —
# an acquisition stopped early, or a multi-file OME whose companion files are
# absent. Its own ``series.asarray()`` zero-fills those slots ("Missing data are
# zeroed"); this module reads pages individually, so a gap surfaced as
# ``AttributeError: 'NoneType' object has no attribute 'asarray'`` mid-run, after
# the wells before it had already been written. Only these three series builders
# can produce a gap, so only they are worth the scan.
_SPARSE_SERIES_KINDS = ("ome", "mmstack", "ndtiff")


def series_page_gaps(series) -> list[int]:
    """The indices of the page slots *series* declares that hold no image data.

    Empty for a complete series, and empty for any series kind that cannot carry
    a gap (see :data:`_SPARSE_SERIES_KINDS`) — which also keeps the scan off the
    contiguous-series path, where indexing every slot would walk the whole IFD
    chain of a file this converter otherwise reads a plane at a time.
    """
    if str(getattr(series, "kind", "")).lower() not in _SPARSE_SERIES_KINDS:
        return []
    gaps: list[int] = []
    for i in range(len(series.pages)):
        try:
            page = series.pages[i]
        except IndexError:
            page = None  # declared past the end of what the file holds
        if page is None:
            gaps.append(i)
    return gaps


@contextmanager
def _captured_tifffile_warnings():
    """Collect what ``tifffile`` logs while the block runs, as a list of strings.

    ``tifffile`` diagnoses every fault this module cares about — an invalid page
    offset, a ``TiffData`` index out of range, a companion file it could not
    read, frames it had to zero — and reports them through its logger, which
    nothing here was attached to. It is the file's own account of what is wrong
    with it, and it costs nothing to keep.
    """
    messages: list[str] = []
    # Only this thread's records. The logger is global and shared, so a page
    # reading a file on the UI thread while a conversion reads another on a
    # worker would otherwise each collect both — and ``validation_report``
    # quotes ``warnings[0]`` as the closing sentence of a refusal, so one file's
    # refusal could end by describing what is wrong with a different file.
    owner = threading.get_ident()

    class _Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if threading.get_ident() == owner:
                messages.append(record.getMessage())

    handler = _Collect()
    logger = logging.getLogger("tifffile")
    logger.addHandler(handler)
    try:
        yield messages
    finally:
        logger.removeHandler(handler)


def _unreferenced_page_count(tf, series) -> int:
    """Physical IFDs in *tf* that no slot of *series* points at.

    Distinguishes the two shapes a hole in the index map can take. An
    acquisition that stopped early has fewer pages than the metadata declares
    and every page it does have is referenced, so this is zero. A file whose
    ``TiffData`` entries point at IFDs it does not have — or carry a coordinate
    outside the declared sizes, which ``tifffile`` drops — has the pixels on
    disk with nothing pointing at them, and this counts them.
    """
    mapped: set[int] = set()
    for s in series:
        if str(getattr(s, "kind", "")).lower() not in _SPARSE_SERIES_KINDS:
            return 0
        for i in range(len(s.pages)):
            try:
                page = s.pages[i]
            except IndexError:
                continue
            if page is not None:
                mapped.add(int(page.index))
    return max(0, len(tf.pages) - len(mapped))


def _declared_sizes(ome_xml: str | None) -> dict[str, int]:
    """``{"T": …, "C": …, "Z": …}`` as the OME-XML's first ``Pixels`` states them.

    Read from the document rather than from the series so the two can be
    compared: ``tifffile`` silently produces whatever series the *pages* support,
    which for a damaged file can be a fraction of what the metadata claims.
    """
    if not ome_xml:
        return {}
    try:
        root = ET.fromstring(ome_xml)
    except ET.ParseError:
        return {}
    pixels = next((el for el in root.iter() if _localname(el.tag) == "Pixels"), None)
    if pixels is None:
        return {}
    out: dict[str, int] = {}
    for ax in ("T", "C", "Z"):
        raw = pixels.get(f"Size{ax}")
        if raw is None:
            continue
        try:
            out[ax] = int(raw)
        except ValueError:
            continue
    return out


# Length units an OME file may state for a stage position, as micrometres each.
# "reference frame" is deliberately absent: it is OME's default and means the
# microscope's own frame, which has no defined size.
_LENGTH_UNITS_UM = {
    "m": 1e6, "dm": 1e5, "cm": 1e4, "mm": 1e3,
    "µm": 1.0, "um": 1.0, "micron": 1.0, "micrometer": 1.0, "micrometre": 1.0,
    "nm": 1e-3, "pm": 1e-6, "Å": 1e-4, "angstrom": 1e-4,
    "in": 25400.0, "inch": 25400.0, "mi": 1.609344e9, "ft": 304800.0,
    "yd": 914400.0, "thou": 25.4, "li": 201168000.0,
}


def _unit_to_um(raw: str | None) -> float | None:
    """Micrometres per *raw* unit, or ``None`` if it is not a stated length."""
    if not raw:
        return None
    return _LENGTH_UNITS_UM.get(raw.strip()) or _LENGTH_UNITS_UM.get(
        raw.strip().lower())


def _stage_positions(ome_xml: str | None) -> tuple[list[tuple[float, float]], bool]:
    """``(x, y)`` per ``Plane``, in document order, for layout inference.

    Only planes carrying both coordinates are returned, and within one
    ``<Image>`` each ``(TheZ, TheC)`` combination collapses onto its ``TheT`` —
    the stage does not move between a plane's channels or Z-slices, so one
    coordinate per frame is what a caller counting *positions* wants.

    That collapse is **per Image**, not per document. A multi-image plate scan
    has one ``<Image>`` per stage position and every one of them numbers its
    planes from ``TheT="0"``, so a document-wide key keeps the first Image and
    throws the other ninety-five away — leaving one coordinate for a whole
    plate, or, for a multi-image timelapse, several coordinates that are all the
    same position.

    Returns ``(positions, in_micrometres)``. Coordinates are converted to
    micrometres whenever **every** plane states a length unit for both axes, and
    left exactly as written otherwise — a consumer comparing distances within
    one file needs no scale, but one asking "which well is this?" of a scattered
    selection cannot answer without one. Mixed or missing units are reported as
    not-converted rather than guessed: a scale that is wrong is worse than none,
    because it is the thing everything downstream then trusts.
    """
    if not ome_xml:
        return [], False
    try:
        root = ET.fromstring(ome_xml)
    except ET.ParseError:
        return [], False
    order: list[tuple[float, float]] = []
    scales: list[float | None] = []
    images = [el for el in root.iter() if _localname(el.tag) == "Image"]
    for image in images or [root]:
        seen: set[int] = set()
        for el in image.iter():
            if _localname(el.tag) != "Plane":
                continue
            x, y = el.get("PositionX"), el.get("PositionY")
            if x is None or y is None:
                continue
            try:
                xy = (float(x), float(y))
            except ValueError:
                continue
            sx = _unit_to_um(el.get("PositionXUnit"))
            sy = _unit_to_um(el.get("PositionYUnit"))
            scale = sx if sx is not None and sx == sy else None
            the_t = el.get("TheT")
            try:
                key = int(the_t) if the_t is not None else len(seen)
            except ValueError:
                key = len(seen)
            if key in seen:
                continue
            seen.add(key)
            order.append(xy)
            scales.append(scale)
    if order and all(s is not None for s in scales) and len(set(scales)) == 1:
        factor = scales[0]
        return [(x * factor, y * factor) for x, y in order], True
    return order, False


# Vendor blocks ``tifffile`` parses in their own right, in the order they are
# worth trying. An OME-TIFF written by acquisition software usually carries the
# instrument's *original* metadata alongside the OME-XML — Bio-Formats copies it
# into ``StructuredAnnotations`` as ``OriginalMetadata`` key/value pairs, and
# tifffile parses the vendor's own tags separately — and the stage coordinates
# live there for plenty of files whose OME ``<Plane>`` elements carry none.
_VENDOR_BLOCKS = ("micromanager_metadata", "imagej_metadata", "metaseries_metadata",
                  "stk_metadata", "fluoview_metadata", "lsm_metadata",
                  "scanimage_metadata", "sis_metadata", "andor_metadata")

# A stage coordinate's key, as the instruments spell it. Vendors differ on word
# order, separators and whether a unit is appended, and the *stem* in front of
# the axis is what pairs an X with its own Y — "Position 3 XPos" belongs with
# "Position 3 YPos" and with nothing else.
_AXIS_KEY = re.compile(
    r"^(?P<stem>.*?)[\s_.\-]*"
    r"(?:(?P<pos>position|stage)[\s_.\-]*(?P<axis1>[xy])"
    r"|(?P<axis2>[xy])[\s_.\-]*(?:position|pos|stage)?)"
    r"(?:[\s_.\-]*[\(\[]?(?:um|µm|microns?|mm)[\)\]]?)?$",
    re.IGNORECASE,
)


def _flatten_metadata(value, prefix: str = "", out: dict | None = None) -> dict:
    """Flatten a nested vendor metadata mapping into ``{"a.b.c": leaf}``.

    Vendor blocks arrive as arbitrarily nested dicts and lists, and the keys
    worth finding sit at unpredictable depths. Flattening once here means the
    matchers below can be simple string tests rather than a walker each.
    """
    out = {} if out is None else out
    if isinstance(value, dict):
        for key, sub in value.items():
            _flatten_metadata(sub, f"{prefix}.{key}" if prefix else str(key), out)
    elif isinstance(value, (list, tuple)):
        for i, sub in enumerate(value):
            _flatten_metadata(sub, f"{prefix}[{i}]", out)
    elif prefix:
        out[prefix] = value
    return out


def _original_metadata(ome_xml: str | None) -> dict:
    """Bio-Formats' copy of the instrument's own metadata, as ``{key: value}``.

    It writes the original file's metadata into the OME-XML as
    ``<OriginalMetadata><Key>…</Key><Value>…</Value></OriginalMetadata>``
    annotations, which is where the stage coordinates end up for files whose
    ``<Plane>`` elements have none.
    """
    if not ome_xml:
        return {}
    try:
        root = ET.fromstring(ome_xml)
    except ET.ParseError:
        return {}
    out: dict = {}
    for el in root.iter():
        if _localname(el.tag) != "OriginalMetadata":
            continue
        key = next((c.text for c in el if _localname(c.tag) == "Key"), None)
        val = next((c.text for c in el if _localname(c.tag) == "Value"), None)
        if key:
            out[str(key)] = val
    return out


def _paired_coordinates(flat: dict) -> list[tuple[float, float]]:
    """``(x, y)`` per position from a flattened metadata mapping, or ``[]``.

    Pairs an X key with the Y that shares its stem — the same path in a nested
    block, or the same prefix in a flat one — so a per-position list keeps its
    order and a stray coordinate elsewhere in the block cannot pull a pair out
    of line. Nothing is returned below two complete pairs: one describes no
    layout, and a partial set is worse than none.
    """
    found: dict[str, dict[str, float]] = {}
    order: list[str] = []
    for key, value in flat.items():
        head, _, leaf = str(key).rpartition(".")
        match = _AXIS_KEY.match(leaf)
        if match is None:
            continue
        axis = (match.group("axis1") or match.group("axis2") or "").lower()
        if axis not in ("x", "y"):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        stem = f"{head}.{match.group('stem')}" if head else match.group("stem")
        if stem not in found:
            found[stem] = {}
            order.append(stem)
        found[stem][axis] = number
    pairs = [(found[s]["x"], found[s]["y"]) for s in order
             if "x" in found[s] and "y" in found[s]]
    return pairs if len(pairs) >= 2 else []


def _vendor_positions(tf, ome_xml: str | None) -> list[tuple[float, float]]:
    """Stage coordinates from the instrument's own metadata, or ``[]``.

    Tried only when the OME ``<Plane>`` elements carry none — which is common,
    since the OME-XML a converter writes need not repeat what the original file
    already recorded.
    """
    sources: list[dict] = [_original_metadata(ome_xml)]
    for name in _VENDOR_BLOCKS:
        block = getattr(tf, name, None)
        if block:
            sources.append(_flatten_metadata(block))
    for flat in sources:
        pairs = _paired_coordinates(flat)
        if pairs:
            return pairs
    return []


# How many keys to keep as a sample. Enough to recognise a vendor's spelling of
# a stage coordinate, few enough to paste into a message.
_KEY_SAMPLE = 40


def _metadata_inventory(tf, ome_xml: str | None) -> tuple[dict, list]:
    """``({source: key count}, [sample keys])`` for everything the file carries.

    Diagnostic only. A file that yields no layout should be able to say what it
    *does* hold — which blocks are present, how large they are, and what their
    keys look like — because "no stage coordinates found" and "looked in the
    wrong place" are otherwise the same sentence, and telling them apart
    currently needs the file itself.
    """
    blocks: dict[str, int] = {}
    sample: list[str] = []

    def _take(name: str, flat: dict) -> None:
        if not flat:
            return
        blocks[name] = len(flat)
        for key in list(flat)[:_KEY_SAMPLE]:
            if len(sample) < _KEY_SAMPLE:
                sample.append(f"{name}: {key}")

    if ome_xml:
        blocks["ome_xml_chars"] = len(ome_xml)
    _take("original_metadata", _flatten_metadata(_original_metadata(ome_xml)))
    for name in _VENDOR_BLOCKS:
        with_block = getattr(tf, name, None)
        if with_block:
            _take(name, _flatten_metadata(with_block))
    return blocks, sample


def _position_names(ome_xml: str | None) -> list[str]:
    """One name per ``<Image>``: its ``<StageLabel>``'s, else the Image's own.

    Acquisition software routinely writes the well into these — ``"B02"``,
    ``"Well B2, Site 1"``, ``"scan_B02_f0"`` — which is the only thing in an
    OME-TIFF that says where on the *plate* a position was, as opposed to where
    on the stage. Returned raw; reading a well out of one is the caller's job.
    """
    if not ome_xml:
        return []
    try:
        root = ET.fromstring(ome_xml)
    except ET.ParseError:
        return []
    names: list[str] = []
    for image in (el for el in root.iter() if _localname(el.tag) == "Image"):
        label = next((el for el in image.iter()
                      if _localname(el.tag) == "StageLabel"), None)
        name = (label.get("Name") if label is not None else None) or image.get("Name")
        names.append(str(name or ""))
    return names


def _experiment_types(ome_xml: str | None) -> list[str]:
    """The ``Type`` of every ``<Experiment>`` the OME-XML declares, in document order (``[]`` when none or unparseable)."""
    if not ome_xml:
        return []
    try:
        root = ET.fromstring(ome_xml)
    except ET.ParseError:
        return []
    return [str(el.get("Type") or "") for el in root.iter() if _localname(el.tag) == "Experiment"]


def _referenced_filenames(ome_xml: str | None) -> list[str]:
    """The companion filenames the OME-XML's ``UUID`` elements point at.

    A multi-file OME-TIFF stores its planes across several files and names them
    in the master's ``TiffData``/``UUID`` elements. Order-preserving and
    de-duplicated; an unparseable document yields nothing, since this only ever
    sharpens an error message.
    """
    if not ome_xml:
        return []
    try:
        root = ET.fromstring(ome_xml)
    except ET.ParseError:
        return []
    names: list[str] = []
    for el in root.iter():
        if _localname(el.tag) != "UUID":
            continue
        fname = el.get("FileName")
        if fname and fname not in names:
            names.append(fname)
    return names


def companion_files(ome_path: Path | str) -> list[Path]:
    """The other files a multi-file OME-TIFF's metadata names, where they would be: beside *ome_path*."""
    ome_path = Path(ome_path)
    with tifffile.TiffFile(str(ome_path)) as tf:
        names = _referenced_filenames(tf.ome_metadata)
    return [ome_path.parent / name for name in names if name.lower() != ome_path.name.lower()]


def _missing_companion_files(ome_xml: str | None, ome_path: Path) -> list[str]:
    """Companion files the OME-XML names that are not beside *ome_path*."""
    directory = ome_path.parent
    return [
        name for name in _referenced_filenames(ome_xml)
        if name.lower() != ome_path.name.lower()
        and not (directory / name).exists()
    ]


def read_ome_layout(ome_path: Path | str) -> OmeLayout:
    """Open *ome_path* and read its position/T/C/Z sizes and metadata labels.

    A multi-image file (several OME ``<Image>`` elements → several ``tifffile``
    series) has one series per stage position, and ``size_t`` is the timepoints
    per position. A single-image file has one series whose ``T`` axis packs every
    stage position into a flat frame sequence — ``single_image`` is True and
    ``n_frames`` is that ``SizeT`` (the split into positions × timepoints is
    decided at explode time). Sizes are taken from the first series (a plate scan
    is dimensionally uniform).

    The same pass audits the file — see :meth:`OmeLayout.validation_report` —
    so a conversion can refuse an unsound one up front rather than failing
    part-way through, or, worse, writing images that look like data. Everything
    it collects is metadata: page offsets, sizes and the OME-XML. No pixels are
    read, so the cost is one file open however large the plate is.
    """
    ome_path = Path(ome_path)
    with _captured_tifffile_warnings() as warnings:
        with tifffile.TiffFile(str(ome_path)) as tf:
            series = list(tf.series)
            if not series:
                raise ValueError(f"{ome_path.name} contains no image series.")
            axes_per_series = [str(s.axes).upper() for s in series]
            axes0 = axes_per_series[0]
            shape0 = series[0].shape

            def _sizes_of(ser, ax_str: str) -> dict[str, int]:
                shp = ser.shape
                return {
                    ax: (int(shp[ax_str.index(ax)]) if ax in ax_str else 1)
                    for ax in ("T", "C", "Z")
                }

            sizes_per_series = [
                _sizes_of(ser, ax) for ser, ax in zip(series, axes_per_series)
            ]

            def _size(ax: str) -> int:
                return int(shape0[axes0.index(ax)]) if ax in axes0 else 1

            size_t, size_c, size_z = _size("T"), _size("C"), _size("Z")
            ome_xml = tf.ome_metadata
            series_kind = str(getattr(series[0], "kind", "") or "")
            vendor_positions = _vendor_positions(tf, ome_xml)
            blocks, key_sample = _metadata_inventory(tf, ome_xml)
            gaps = [series_page_gaps(s) for s in series]
            total_planes = sum(len(s.pages) for s in series)
            unreferenced = _unreferenced_page_count(tf, series)

    single_image = len(series) == 1
    # For a single-image file the T axis is the frame sequence, not timepoints, so
    # don't manufacture size_t timepoint tokens (there could be thousands).
    channel_names, timepoint_tokens, raw_channel_names, timepoint_note = (
        _parse_ome_labels(ome_xml, size_c, 0 if single_image else size_t))
    ome_positions, positions_in_um = _stage_positions(ome_xml)
    return OmeLayout(
        n_positions=len(series),
        size_t=0 if single_image else size_t,
        size_c=size_c,
        size_z=size_z,
        channel_names=channel_names,
        timepoint_tokens=timepoint_tokens,
        timepoint_note=timepoint_note,
        axes_per_series=axes_per_series,
        sizes_per_series=sizes_per_series,
        single_image=single_image,
        n_frames=size_t if single_image else 0,
        total_planes=total_planes,
        missing_planes=sum(len(g) for g in gaps),
        incomplete_positions=[i for i, g in enumerate(gaps) if g],
        first_missing_plane=next((g[0] for g in gaps if g), -1),
        missing_files=_missing_companion_files(ome_xml, ome_path),
        named_ome=ome_path.name.lower().endswith((".ome.tif", ".ome.tiff")),
        has_ome_xml=bool(ome_xml),
        series_kind=series_kind,
        declared_sizes=_declared_sizes(ome_xml),
        unreferenced_pages=unreferenced,
        warnings=list(warnings),
        stage_positions=(ome_positions or vendor_positions),
        # Only the OME planes carry a unit. A vendor block's coordinates are in
        # whatever the instrument writes, so a scale read from the OME half must
        # not be claimed for the fallback half.
        stage_positions_in_um=(positions_in_um and bool(ome_positions)),
        position_names=_position_names(ome_xml),
        metadata_blocks=blocks,
        metadata_key_sample=key_sample,
        raw_channel_names=raw_channel_names,
        experiment_types=_experiment_types(ome_xml),
        z_step_um=_agreed_z_step(ome_xml),
    )


def _agreed_z_step(ome_xml) -> "float | None":
    """The one Z step every **stacked** image of the XML states, or ``None`` when any lacks it or two disagree.

    An image of one plane has no spacing to state, so it neither agrees nor disagrees.
    """
    # cycle: ome_explode -> ome_acquisition -> ome_explode
    from pipeline.ome_acquisition import ome_tile_sources
    steps = {s.z_step_um for s in ome_tile_sources(ome_xml).values() if (s.z_planes or 1) > 1}
    return next(iter(steps)) if len(steps) == 1 else None


def _series_page(series, axes: str, idx: dict[str, int]):
    """The page of *series* at the leading-axis coordinates *idx*, or a stated failure.

    Pages are ordered by the series' leading axes (everything but Y/X), first axis slowest,
    so the flat page index is the mixed-radix ravel of the (T, C, Z) indices against those
    axis sizes, honouring whatever order the file's ``DimensionOrder`` produced. Both
    paths read through here: a packed file's single series and a multi-image file's
    series per position, a page at a time, so no position is ever loaded whole.

    An index the series cannot hold **raises**: a position that legitimately holds fewer
    timepoints than series 0 must not have its last frame written out again under every
    later timepoint's name, which a clamped index would do and nothing would then tell
    from a measured null. An axis the series does not have accepts only index 0.
    """
    axes = axes.upper()
    page_axes = _page_axes(series)
    leading = [a for a in axes if a not in page_axes]
    sizes = {a: int(series.shape[axes.index(a)]) for a in leading}
    for axis, value in idx.items():
        if axis not in sizes:
            if value:
                raise ValueError(
                    f"{axis} {value} requested from a series with no {axis} axis "
                    f"(axes {axes!r})")
        elif value >= sizes[axis]:
            raise ValueError(
                f"{axis} {value} requested from a series that holds {sizes[axis]} "
                f"(axes {axes!r})")
    flat = 0
    for a in leading:
        flat = flat * sizes[a] + idx.get(a, 0)
    page = series.pages[flat]
    if page is None:
        # A slot the metadata declares but the file has no data for. The explode refuses such a
        # file up front (``OmeLayout.missing_planes``), so reaching here means the gap appeared
        # after that check; say what is missing rather than raising on ``None.asarray``.
        raise ValueError(
            f"This OME-TIFF declares a plane at frame {idx.get('T', 0)}, channel "
            f"{idx.get('C', 0)}, Z {idx.get('Z', 0)} that carries no image data — "
            f"the file is incomplete.")
    return page


def _page_axes(series) -> str:
    """The axes one page holds (``"YX"``, ``"YXS"`` for an interleaved colour page, ``"SYX"`` for a
    planar one), from the series' key page. Only the axes *outside* a page index its pages: counting
    the sample axis as one multiplies the flat index by the sample count and reads the wrong page."""
    keyframe = getattr(series, "keyframe", None)
    return str(getattr(keyframe, "axes", "YX")).upper()


def _series_length(series, axes: str, axis: str) -> int:
    """How many entries *series* holds along *axis* (1 when it has no such axis)."""
    axes = axes.upper()
    return int(series.shape[axes.index(axis)]) if axis in axes else 1


def _series_depth(series, axes: str) -> int:
    """How many Z-planes *series* holds (1 when it has no Z axis)."""
    return _series_length(series, axes, "Z")


@contextmanager
def _files_open(pages):
    """Hold open the files *pages* live in, for the reads made inside the block.

    A multi-file OME set (a master whose ``TiffData``/``UUID`` elements name companion files) is read
    by tifffile opening each companion to index it and closing it again, so a page of a companion read
    afterwards reopens its file, and says so: ``UserWarning: reading array from closed file``, once per
    page. The bytes were right either way; this keeps the handles open for the block, so each file is
    opened once and no page is read from a closed one. Files already open (the master) are left alone.
    Callers pass the pages of ONE member, never a whole series: a series can span a file per timepoint,
    and holding them all would exhaust the process's open-file limit.
    """
    with ExitStack() as stack:
        seen: set[int] = set()
        for page in pages:
            parent = getattr(page, "parent", None)
            if parent is None or id(parent) in seen:
                continue
            seen.add(id(parent))
            handle = parent.filehandle
            if handle.closed:
                handle.open()
                stack.callback(handle.close)
        yield


def _member_pages(series, axes: str, t: int, c: int, planes=None) -> list:
    """The pages :func:`_encode_member` reads for member ``(t, c)``: one per kept Z plane."""
    indices = range(_series_depth(series, axes)) if planes is None else planes
    return [_series_page(series, axes, {"T": t, "C": c, "Z": z}) for z in indices]


def _read_page(series, axes: str, t: int, c: int, z: int) -> np.ndarray:
    """One page as one 2-D plane. A colour page whose planes are equal (grey saved as RGB) is that
    plane; one whose planes differ is refused (``ColourImageError``), never read as its first channel."""
    page = _series_page(series, axes, {"T": t, "C": c, "Z": z})
    return first_2d_plane(page.asarray(), f"OME-TIFF plane (T {t}, C {c}, Z {z})",
                          axes=_page_axes(series))


def read_end_image(ome_path: Path | str, *, last: bool) -> np.ndarray:
    """The file's first image, or its last, read as the conversion reads it: whether it can be, without converting."""
    with tifffile.TiffFile(str(ome_path)) as tf:
        series = tf.series[-1 if last else 0]
        axes = str(series.axes).upper()
        t, c, z = (_series_length(series, axes, axis) - 1 if last else 0 for axis in "TCZ")
        with _files_open([_series_page(series, axes, {"T": t, "C": c, "Z": z})]):
            return _read_page(series, axes, t, c, z)


def _series_stack(series, axes: str, t: int, c: int, planes=None) -> np.ndarray:
    """The ``(Z, Y, X)`` stack at timepoint/frame *t*, channel *c*, read a page at a time.

    *planes*, when given, are the original Z indices to read (ascending): only those pages are decoded.
    Preallocated at the stack's size, so the peak is one stack. Never calls
    ``series.asarray()``, which would read every timepoint and channel of the position.
    """
    indices = list(range(_series_depth(series, axes)) if planes is None else planes)
    first = _read_page(series, axes, t, c, indices[0])
    stack = np.empty((len(indices),) + first.shape, dtype=first.dtype)
    stack[0] = first
    for slot, z in enumerate(indices[1:], start=1):
        stack[slot] = _read_page(series, axes, t, c, z)
    return stack


def _series_plane(series, axes: str, t: int, c: int, planes=None) -> np.ndarray:
    """The ``(Y, X)`` maximum over Z at *t*, *c* (over *planes* when given), holding one plane and the running maximum."""
    indices = list(range(_series_depth(series, axes)) if planes is None else planes)
    if not indices:
        raise IndexError("a maximum over Z needs at least one plane")
    return running_max(_read_page(series, axes, t, c, z) for z in indices)


def _position_planes(series, axes: str, stride: int, subset) -> "list[int] | None":
    """The Z indices to keep of this position's stack, or ``None`` for all of them.

    Each position is planned for its own depth, so positions of different depth are each thinned by the
    same stride and pick. A position of one plane is kept whole whatever the pick (:func:`plane_plan`
    is not asked: a pick names planes of the stacked positions).
    """
    depth = _series_depth(series, axes)
    if depth <= 1:
        return None
    kept = plane_plan(depth, stride, subset)
    return None if len(kept) >= depth else kept


def _encode_member(series, axes: str, t: int, c: int, keep_planes: bool, planes=None) -> bytes:
    """One member's bytes: the kept ``(Z, Y, X)`` stack, or its maximum as one 2-D plane.

    *planes* are the original Z indices to keep (``None``: every plane). A kept stack that is not the whole
    one is written with the indices it holds (``encode_stack(plane_indices=)``), so the cut is in the member.
    """
    if keep_planes:
        return encode_stack(_series_stack(series, axes, t, c, planes), plane_indices=planes)
    return encode_tiff(_series_plane(series, axes, t, c, planes))


def check_planes(layout: OmeLayout, stride: int, subset) -> None:
    """Refuse a stride or pick that some stacked image of *layout* cannot meet, naming that image.

    Each distinct depth is planned once, at the first image that has it; an image of one plane is kept whole
    whatever the pick. Used by the page's plan and by the run, so both say the same sentence.
    """
    depths = layout.position_depths()
    deepest = max(depths)
    ragged = len({d for d in depths if d > 1}) > 1 and not layout.single_image
    problems: list[str] = []
    tail = " Clear the selection to convert every plane."
    if ragged:
        # A plane no image holds is stated once, for the file; only planes some images lack are named per image.
        beyond = sorted({int(i) for i in (subset or ()) if int(i) >= deepest})
        if beyond:
            numbers = plane_list((i + 1 for i in beyond), words=False)
            problems.append(f"The Z-planes to convert include {numbers}, which no image in this file holds: "
                            f"the deepest has planes 1 to {deepest}.{tail}")
            subset = [i for i in subset if int(i) < deepest]
    for depth in sorted({d for d in depths if d > 1}):
        # Every image of this depth is named, not the first: a pick beyond the shallower stacks is missing from
        # all of them, and a refusal that names one sends the user round once per image.
        images = [f"image {index + 1}" for index, d in enumerate(depths) if d == depth]
        try:
            plane_plan(depth, stride, subset, image=images if ragged else None, deepest=deepest)
        except ValueError as exc:
            problems.append(str(exc))
    if len(problems) > 1:
        raise ValueError(" ".join(p.removesuffix(tail) if i < len(problems) - 1 else p
                                  for i, p in enumerate(problems)))
    if problems:
        raise ValueError(problems[0])


def _plane_cut(layout: OmeLayout, stride: int, subset) -> "tuple[list[int] | None, str]":
    """``(the deepest position's kept planes or None for all, the run log's sentence)``, planned for every depth.

    Every depth a stacked position has is planned before anything is written, so a plane that a shallower
    position does not hold is refused here and not when the run reaches that position.
    """
    check_planes(layout, stride, subset)
    deepest = layout.z_depths()[1]
    kept = planes_kept(deepest, stride, subset)
    return kept, kept_planes_note(deepest, stride, len(subset), kept)


def _z_note(shallowest: int, deepest: int, keep_planes: bool) -> str:
    """The run log's Z clause: the depth (a range when positions differ) and what was done."""
    note = z_log_note(deepest, shallowest, keep_planes)
    if note and shallowest != deepest:
        note += " (positions differ in depth; each is read for its own)"
    return note


def _resolve_single_image(
    layout, n_wells: int, fovs_per_well: "int | None", frame_order: str, name: str,
) -> "tuple[int, int, int]":
    """Return ``(n_positions, n_timepoints, fovs_per_well)`` for a packed file."""
    n_frames = layout.n_frames
    if frame_order == "single":
        fovs = resolve_positions(n_frames, n_wells, fovs_per_well,
                                  what="frame(s)", name=name)
        return n_frames, 1, fovs
    if fovs_per_well is None:
        raise ValueError(
            f"{name} packs {n_frames} frames into one image with timepoints, so "
            f"FOVs per well is needed to separate positions from timepoints "
            f"(positions = wells x FOVs; timepoints = frames / positions)."
        )
    n_positions = n_wells * fovs_per_well
    n_timepoints, rem = divmod(n_frames, n_positions)
    if rem or n_timepoints < 1:
        raise ValueError(
            f"{name} has {n_frames} frame(s), which does not split evenly into "
            f"{n_wells} well(s) x {fovs_per_well} FOV(s) = {n_positions} "
            f"position(s) x a whole number of timepoints. Check the grid and "
            f"FOVs-per-well."
        )
    return n_positions, n_timepoints, fovs_per_well


def _frame_index(pos: int, t: int, n_positions: int, n_timepoints: int,
                 frame_order: str) -> int:
    """Map a (position, timepoint) to the packed T-axis frame index."""
    if frame_order == "pos_in_time":
        return t * n_positions + pos
    if frame_order == "time_in_pos":
        return pos * n_timepoints + t
    return pos  # "single" -- one timepoint, frame == position


def explode_ome_tiff(
    ome_path: "Path | str",
    out_in_dir: "Path | str",
    *,
    grid_rows: int,
    grid_cols: int,
    origin_well: str = "A01",
    direction: str = "row",
    serpentine: bool = True,
    experiment: str,
    fovs_per_well: "int | None" = None,
    timepoint_stride: int = 1,
    timepoint_subset: "tuple[str, ...]" = (),
    z_plane_stride: int = 1,
    z_plane_indices: "tuple[int, ...]" = (),
    frame_order: str = "single",
    well_order: "list[str] | None" = None,
    workers: int = 0,
    log_fn: "Callable[[str], None] | None" = None,
    progress_fn: "Callable[[int, int], None] | None" = None,
    well_progress_fn: "Callable[[str, int, int], None] | None" = None,
    should_abort: "Callable[[], bool] | None" = None,
    well_subset: "tuple[str, ...]" = (),
    resume: bool = False,
    z_import: "str | None" = "kept",
) -> ExplodeResult:
    """Explode a packed OME-TIFF into per-well ``<WELL>.zip`` archives in *out_in_dir*.

    For every (position, timepoint, channel) the Z stack is stored whole as one multi-page
    member, or max-projected to a 2-D plane when *z_import* is ``"max_projection"``, as a
    member named
    ``<experiment>_<channel>_<well>_f<fov>_<timepoint>.tif`` inside that well's
    archive (the default filename schema -- the layout the pipeline reads
    directly, so no ``well_plate_zipper`` pass is needed). Each stage position maps
    to a 96-well label by acquisition order: *well_order*, an explicit ordered
    list of wells (which need not be rectangular), is used verbatim when given;
    otherwise the label list is the serpentine sweep of the *grid_rows* x
    *grid_cols* imaged block. Each position is one well x FOV.

    Two source structures are handled (see :class:`OmeLayout`). A **multi-image**
    file has one series per position. A **single-image** file packs every position
    into one series' ``T`` axis; *frame_order* says how that flat frame sequence
    splits into positions x timepoints (see :data:`FRAME_ORDERS`), and planes are
    read one page at a time (the whole array can be far too large to load).
    A multi-image file's positions are read the same way: no path calls ``series.asarray()``,
    so a 120-plane position is read a stack, or a plane, at a time. Each position is read for
    its own depth, so positions of different depths convert to members of those depths.

    *z_import* is the Z choice: ``"kept"`` (the default) writes every plane of a stacked image
    as one multi-page member, ``"max_projection"`` the one projected plane, and ``None`` is
    resolved by :func:`pipeline.explode_common.resolve_z_import` against the deepest position
    (kept when any position is stacked, 2-D otherwise). A position of one plane writes the
    same bytes either way.

    *timepoint_stride* converts every N-th timepoint instead of all of them,
    counting from the first and keeping the source's own tokens -- see
    :func:`pipeline.explode_common.timepoint_plan`. The default of 1 converts
    everything.
    *timepoint_subset* converts only the named source tokens (empty: all of
    them), with the stride then applied within that selection.
    *z_plane_stride* and *z_plane_indices* thin each stack the same way
    (:func:`pipeline.explode_common.plane_plan`): the pick (original 0-based indices) narrows
    first, the stride is applied within it, the first is always kept, and the planes keep their
    own indices. Each stacked position is planned for its own depth (a position of one plane is
    kept whole); only the pages kept are read, and a projection is the maximum of them.

    Wells are converted in parallel: *workers* threads (0 = auto), each with its
    own read handle, each owning a disjoint set of wells and writing that well's
    archive alone (no locking on the zip handles). *fovs_per_well* is the
    fields-of-view per well; ``None`` derives it.

    *progress_fn* receives ``(images_written, total_images)`` as it proceeds, and
    *well_progress_fn* receives ``(well, images_written_for_that_well,
    images_per_well)`` — the same work split per well, so a caller can draw one
    well's share of the conversion rather than only the run's total. It fires
    once per image and is deliberately not throttled here: what counts as "often
    enough to be worth a repaint" is a UI question, so the quantising belongs to
    the caller that owns a UI (``datasets.ome_import.apply``), not to the
    pipeline.
    *should_abort*, polled per image, raises :class:`OmeExplodeCancelled` when it
    returns True -- each in-flight well's staged archive is discarded, so no
    partial ``<WELL>.zip`` is left (a re-run overwrites cleanly). Raises
    ``ValueError`` on any grid / FOVs / frame-order inconsistency, a grid that
    overflows the plate, or a source whose metadata declares planes the file does
    not contain (see :meth:`OmeLayout.missing_plane_report`) — all of them before
    anything is written.
    """
    ome_path = Path(ome_path)
    out_in_dir = Path(out_in_dir)

    def _log(msg: str) -> None:
        if log_fn:
            log_fn(msg)

    def _abort() -> bool:
        return bool(should_abort and should_abort())

    if frame_order not in FRAME_ORDERS:
        raise ValueError(
            f"Unknown frame order {frame_order!r}; expected one of {FRAME_ORDERS}."
        )

    layout = read_ome_layout(ome_path)
    # Refuse an unsound source before a single archive is written. Each fault
    # this catches otherwise reaches the dataset as images that look like data:
    # tifffile zero-fills a plane the file declares but does not hold, and a
    # file whose OME structure it could not use converts as whatever page
    # sequence it fell back to.
    unsound = layout.validation_report(ome_path.name)
    if unsound:
        raise ValueError(unsound)
    exp_tok = safe_token(experiment, "ome")
    # An explicit ordering (click-defined on the plate mockup) is used verbatim;
    # it needn't be rectangular. Otherwise reconstruct the rectangular serpentine
    # from the grid — both raise before any archive is written.
    if well_order:
        well_labels = normalize_well_order(well_order)
    else:
        well_labels = block_well_labels(
            grid_rows, grid_cols, origin=origin_well, direction=direction,
            serpentine=serpentine,
        )
    n_wells = len(well_labels)
    selected = wells_to_convert(well_labels, well_subset)

    if layout.single_image:
        n_positions, n_timepoints, fovs = _resolve_single_image(
            layout, n_wells, fovs_per_well, frame_order, ome_path.name)
        source_tokens = [f"t{t}" for t in range(n_timepoints)]
        head = f"single image, {layout.n_frames} frame(s) ({frame_order})"
    else:
        fovs = resolve_positions(layout.n_positions, n_wells, fovs_per_well,
                                  what="stage position(s)", name=ome_path.name)
        n_positions, n_timepoints = layout.n_positions, layout.size_t
        source_tokens = list(layout.timepoint_tokens)
        head = f"{layout.n_positions} position(s)"

    # Index *and* token together: the index reads the plane and the token
    # names it, so a stride that filtered one list without the other would
    # write the right image under the wrong timepoint's name.
    #
    # ``n_timepoints`` stays the *source* count on purpose. A single-image
    # file's frames are one flat sequence and ``_frame_index`` locates a plane
    # with ``pos * n_timepoints + t``, so that arithmetic is over the
    # timepoints the file holds, not the ones this run keeps. Rebinding it to
    # the kept count reads the wrong frame for every position after the first.
    tp_plan = timepoint_plan(source_tokens, timepoint_stride,
                             timepoint_subset)
    tp_tokens = [token for _index, token in tp_plan]
    n_kept_t = len(tp_plan)
    shallowest, deepest = layout.z_depths()
    keep_planes = resolve_z_import(z_import, deepest) == "kept"
    z_note = _z_note(shallowest, deepest, keep_planes)
    # Planned for every depth a stacked position has before anything is written, so a plane that a shallower
    # position does not hold is refused here and not when the run reaches that position.
    deepest_kept, cut_note = _plane_cut(layout, z_plane_stride, z_plane_indices)
    z_note += cut_note

    out_in_dir.mkdir(parents=True, exist_ok=True)
    # A record left by an earlier conversion describes that conversion; this one publishes its own on
    # completion (``_publish_record``), and a cancelled one leaves none rather than a stale one.
    earlier = discard_record(out_in_dir, ome_path.name)
    # Counted over the wells this run writes, not over the plate: a subset run
    # denominated by the whole plate reports a complete conversion as a
    # fraction of one.
    n_selected = len(selected)
    total = n_selected * fovs * n_kept_t * layout.size_c
    n_workers = pick_workers(workers, n_selected)
    kept_note = kept_timepoints_note(timepoint_stride, n_timepoints,
                                     len(timepoint_subset), tp_tokens)
    _log(
        f"[ome] {ome_path.name}: {head} -> "
        f"{subset_note(n_selected, n_wells)} x {fovs} FOV(s) x "
        f"{n_kept_t} timepoint(s)"
        f"{kept_note}"
        f", {layout.size_c} channel(s)"
        f"{z_note}"
        f" -- {n_workers} worker(s).\n"
    )

    # Wells a previous attempt already finished. A well's archive is published
    # atomically, so one that exists holding every member these settings call
    # for is complete and correct — there is no half-written archive to detect.
    # Off by default: silently leaving wells alone is only right when the caller
    # has established that the folder holds *this* run's interrupted output.
    resumable: set[str] = set()
    if resume:
        chosen = {well_labels[i] for i in selected}
        resumable = {
            label for label in well_labels
            if label in chosen and well_is_complete(
                out_in_dir / f"{label}.zip",
                expected_members(exp_tok, layout.channel_names, label,
                                  fovs, tp_tokens))
        }
        if resumable:
            _log(f"[ome] Resuming: {len(resumable)} of {n_selected} well(s) are "
                 f"already converted and will be left alone.\n")

    lock = threading.Lock()
    done = 0
    # Images one well accounts for: its FOVs x timepoints x channels. Every well
    # writes the same number, so this is the denominator of each well's share.
    images_per_well = max(1, fovs * n_kept_t * layout.size_c)

    # Each image is reported out of one more than the well holds; the last
    # step is the archive's publish, reported after ``atomic_zip`` exits.
    well_total = publishing_total(images_per_well)

    def _bump(well: "str | None" = None, well_done: int = 0) -> None:
        nonlocal done
        with lock:
            done += 1
            d = done
            if progress_fn:
                progress_fn(d, total)
        # The image count is reported under the lock, so the counts arrive in order and the last one is the total:
        # reported after it, a thread holding count 2 could report after another had reported 3 and 4, and the page,
        # which keeps the last count, ended a four-image run on "2 of 4". The per-well report stays outside: each
        # call names its own well, so interleaving is harmless.
        if well_progress_fn and well is not None:
            well_progress_fn(well, well_done, well_total)

    if progress_fn:
        progress_fn(0, total)

    def _convert_wells(well_indices: "list[int]"):
        written = 0
        wells: list[str] = []
        resumed: list[str] = []
        read_s = write_s = 0.0
        with tifffile.TiffFile(str(ome_path)) as tf:
            series0 = tf.series[0]
            axes0 = str(series0.axes).upper()
            for i in well_indices:
                if _abort():
                    raise OmeExplodeCancelled()
                label = well_labels[i]
                if label in resumable:
                    # Report it full rather than silently absent: the plate map
                    # this drives would otherwise show a finished well as one
                    # that never ran.
                    resumed.append(label)
                    if well_progress_fn:
                        well_progress_fn(label, images_per_well, images_per_well)
                    # ``images_per_well``, not the source timepoint count:
                    # under a stride the two differ, and bumping the larger
                    # one drove a fully-resumed run to 300% of its total.
                    for _ in range(images_per_well):
                        _bump()
                    continue
                well_written = 0
                base = i * fovs
                with atomic_zip(out_in_dir / f"{label}.zip",
                                compression=zipfile.ZIP_STORED) as zf:
                    for local_fov in range(fovs):
                        pos = base + local_fov
                        # The series this position is read from, and its axes: one series for
                        # the whole packed file, or this position's own. Pages only, never a
                        # whole-series ``asarray``.
                        series, axes = ((series0, axes0) if layout.single_image
                                        else (tf.series[pos], str(tf.series[pos].axes).upper()))
                        for ti, tp_token in tp_plan:
                            for c in range(layout.size_c):
                                if _abort():
                                    raise OmeExplodeCancelled()
                                r0 = time.perf_counter()
                                t_read = (_frame_index(pos, ti, n_positions, n_timepoints,
                                                       frame_order)
                                          if layout.single_image else ti)
                                planes = _position_planes(series, axes, z_plane_stride, z_plane_indices)
                                with _files_open(_member_pages(series, axes, t_read, c, planes)):
                                    data = _encode_member(series, axes, t_read, c, keep_planes, planes)
                                read_s += time.perf_counter() - r0
                                w0 = time.perf_counter()
                                member = (f"{exp_tok}_{layout.channel_names[c]}_"
                                          f"{label}_f{local_fov}_{tp_token}.tif")
                                zf.writestr(member, data)
                                write_s += time.perf_counter() - w0
                                written += 1
                                well_written += 1
                                _bump(label, well_written)
                # Only now is the archive on disk under its own name — see
                # ``publishing_total`` for why the last image is not the end.
                if well_progress_fn:
                    well_progress_fn(label, well_total, well_total)
                wells.append(label)
        return written, wells, read_s, write_s, resumed

    groups = worker_groups(selected, n_workers)
    result = ExplodeResult(
        channels=list(layout.channel_names),
        timepoints=tp_tokens,
        fovs_per_well=fovs,
        z_planes=stored_depth(deepest, deepest_kept, keep_planes),
    )
    all_wells: list[str] = []
    all_resumed: list[str] = []
    read_total = write_total = 0.0
    t_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=n_workers) as ex:
        futures = [ex.submit(_convert_wells, g) for g in groups]
        for fut in as_completed(futures):
            w, wells, rs, ws, resumed = fut.result()
            result.images_written += w
            all_wells.extend(wells)
            all_resumed.extend(resumed)
            read_total += rs
            write_total += ws
    result.wells = sorted(set(all_wells) | set(all_resumed))
    result.wells_resumed = sorted(set(all_resumed))

    wall = time.perf_counter() - t_start
    rate = result.images_written / wall if wall > 0 else 0.0
    kept = (f" ({len(result.wells_resumed)} well(s) kept from the previous run)"
            if result.wells_resumed else "")
    _log(
        f"[ome] Wrote {result.images_written} image(s) for "
        f"{len(result.wells)} well(s){kept} into {out_in_dir.name}/ in {wall:.1f}s "
        f"({rate:.0f} images/s; read {read_total:.1f}s, write {write_total:.1f}s "
        f"summed across {n_workers} worker(s)).\n"
    )
    _publish_record(ome_path, out_in_dir, layout, well_labels, exp_tok, fovs, tp_plan,
                    (n_positions, n_timepoints, frame_order), _log, written=result.wells, earlier=earlier,
                    z_import=resolve_z_import(z_import, deepest) if deepest > 1 else None,
                    z_plane_stride=z_plane_stride, z_plane_indices=z_plane_indices)
    return result


def _publish_record(ome_path: Path, out_in_dir: Path, layout: OmeLayout, well_labels, exp_tok: str,
                    fovs: int, tp_plan, frames, log_fn, *, written=(), earlier=(),
                    z_import: "str | None" = None, z_plane_stride: int = 1,
                    z_plane_indices: "tuple[int, ...]" = ()) -> None:
    """Write ``in/acquisition.json`` from the OME-XML's stage positions and calibration (tracker I5).

    A multi-image file's tile is ``(Image pos, TheT ti)``; a single-image file's is frame
    ``_frame_index(pos, ti, …)`` of its one Image — the same arithmetic the planes were read with.
    """
    # cycle: ome_explode -> ome_acquisition -> ome_explode
    from pipeline.ome_acquisition import ome_tile_sources, tile_source

    n_positions, n_timepoints, frame_order = frames
    # Inside the never-raises contract the record keeps: the images are converted either way, so metadata that
    # cannot be read costs the record, said in the run log, not the conversion (roll-up review X27).
    try:
        with tifffile.TiffFile(str(ome_path)) as tf:
            sources = ome_tile_sources(tf.ome_metadata)
    except Exception as exc:
        msg = (f"[record] No acquisition record written: the OME metadata could not be read "
               f"({type(exc).__name__}: {exc}).")
        _log.warning("%s", msg)
        if log_fn is not None:
            log_fn(msg + "\n")
        return

    def locate(well_index: int, fov: int, ti: int):
        pos = well_index * fovs + fov
        if layout.single_image:
            source = tile_source(sources, 0, _frame_index(pos, ti, n_positions, n_timepoints, frame_order))
        else:
            source = tile_source(sources, pos, ti)
        # The choice is the conversion's, the same for every tile; a source with no stack records none. The planes
        # kept are each position's own: its depth, thinned by the same stride and pick as the run read it with.
        depth = layout.depth_at(pos)
        kept = plane_plan(depth, z_plane_stride, z_plane_indices) if depth > 1 else None
        return replace(source, z_import=z_import,
                       z_plane_indices_kept=tuple(kept) if kept is not None and len(kept) < depth else None)

    publish_record(out_in_dir, ome_path.name, {label: i for i, label in enumerate(well_labels)},
                   experiment=exp_tok, channels=layout.channel_names, fovs=fovs, tp_plan=tp_plan,
                   locate=locate, written=written, earlier=earlier, log_fn=log_fn)
