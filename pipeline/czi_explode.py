"""De-interleave a Zeiss CZI into the per-well ``.zip`` archives the pipeline reads.

A plate scan saved as a single ``.czi`` holds every well, field of view,
timepoint, channel and focal plane of the run in one file. All-Well's pipeline
is filename-token driven and wants the opposite: one 2-D TIFF per
(channel, well, FOV, timepoint), named to the filename schema, grouped into one
archive per well. This module is the bridge, and it is the CZI half of the pair
:mod:`pipeline.ome_explode` is the OME-TIFF half of — same output layout, same
per-well atomic archives, same resume rule, all of it shared through
:mod:`pipeline.explode_common`.

**Z is kept by default**: each (scene, tile, T, C) is written as one multi-page member
holding every plane that coordinate has, in the file's own order, with the original plane
indices in its metadata. A coordinate with a single plane (a brightfield beside a
fluorescent stack) is written 2-D, and one holding fewer planes than its own channel does
elsewhere is written as it is and counted (``ExplodeResult.z_short``), never padded.
``z_import="max_projection"`` collapses each by maximum-intensity projection instead —
the reduction the OME exploder applies — and writes the bytes it always did.

**Where the wells come from is the one real difference from the OME importer.**
A packed OME-TIFF records stage coordinates and leaves the plate layout to be
reconstructed from them, which is why that page asks for a grid. A CZI plate
scan normally names its scenes after the wells they were taken from, so this
importer reads the mapping out of the file and the user confirms it rather than
supplying it. When the file does not name its scenes — a manually defined scene
list, an older ZEN version — the grid is still there, and
:func:`resolve_well_map` says which of the two produced the answer so the page
can show it. It never mixes them: a mapping that is half from the file and half
from a grid is right exactly where a user is most likely to spot-check it.

Depends on numpy, tifffile and :mod:`pipeline.czi_read` plus the ``util``
helpers — no ``review`` / ``widgets`` / Qt, so it stays inside the pipeline
self-sufficiency contract (ARCHITECTURE §6.2).
"""

from __future__ import annotations

import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from pipeline.czi_read import CziNoImageError, CziReader, CziReadError, z_description
from pipeline.czi_set import CziSet, ScenePosition, read_czi_set
from pipeline.czi_acquisition import (
    StageReporter, acquisition_publication, source_catalog, frame_comment, prepare_publication, resumable_wells,
)
from pipeline.explode_common import (
    ExplodeCancelled,
    ExplodeResult,
    encode_stack,
    encode_tiff,
    kept_planes_note,
    pick_workers,
    plane_plan,
    publishing_total,
    resolve_positions,
    resolve_z_import,
    shortfall_summary,
    kept_timepoints_note,
    uneven_fields_note,
    subset_note,
    timepoint_plan,
    wells_to_convert,
    worker_groups,
)
from util.filename_token import safe_token
from util.plate_grid import block_well_labels
from util.zip_write import atomic_zip
from util.z_words import plane_list, planes_phrase

#: Where the well label of each scene comes from. ``"file"`` reads the names
#: the CZI's own metadata gives its scenes; ``"grid"`` ignores them and lays the
#: acquisition order over a rectangular block of the plate, exactly as the
#: OME-TIFF importer does.
WELL_SOURCES = ("file", "grid")


class CziExplodeCancelled(ExplodeCancelled):
    """Raised when a ``should_abort`` callback stops a conversion mid-run."""


@dataclass(frozen=True)
class WellMap:
    """Which stage positions belong to which well, and where that was decided.

    ``positions[i]`` is the stage positions making up ``wells[i]``, in the
    order they become FOV 0, 1, … of that well. Each carries the file it is in,
    so a plate split into one file per scene and a plate held in a single file
    produce the same structure and the exploder below does not have to know
    which it was given — nor which of the two well sources produced the labels.
    """

    wells: list[str] = field(default_factory=list)
    positions: list[list[ScenePosition]] = field(default_factory=list)
    fovs_per_well: int = 0
    #: True when ``wells`` came from the CZI's own scene names. Reported rather
    #: than inferred from the settings, because the page's readout has to say
    #: which of the two answers the user is looking at — the counts are
    #: identical either way.
    from_file: bool = False

    @property
    def n_wells(self) -> int:
        return len(self.wells)


def _default_experiment(selected: Path, czi_set: CziSet) -> str:
    """The experiment token a conversion uses when the user names none.

    The *folder* for a set of several files, the file's own stem for one. A
    split-scene export is a folder of ``Exp7_A1.czi``, ``Exp7_A2.czi``, … and
    taking the stem of whichever member sorted first would stamp that one
    scene's well into every archive on the plate:
    ``Exp7_A1_DAPI_H11_f0_t0.tif``. The folder is the thing they are all part
    of, which is what the token is for.
    """
    if czi_set.n_files > 1:
        folder = selected if selected.is_dir() else selected.parent
        return folder.name or selected.stem
    return selected.stem


class _ReaderPool:
    """The :class:`~pipeline.czi_read.CziReader` handles one worker thread holds.

    Opened lazily, one per file that thread's wells actually read from, and all
    closed together on exit. Lazily because a split-scene plate has one file
    per well: opening every file in every thread would be ninety-six handles
    per thread to read one well, and closing them only at the end of the run
    would hold all of them open at once.

    Not shared between threads. A reader owns a file position, so two threads
    reading through one would interleave seeks — which is the same reason
    ``explode_ome_tiff`` gives every worker its own ``TiffFile``.
    """

    def __init__(self, layouts: "dict[Path, object]") -> None:
        self._layouts = layouts
        self._open: dict[Path, CziReader] = {}

    def __enter__(self) -> "_ReaderPool":
        return self

    def __exit__(self, *exc_info) -> None:
        for reader in self._open.values():
            reader.__exit__(*exc_info)
        self._open.clear()

    def for_path(self, path: Path) -> CziReader:
        reader = self._open.get(path)
        if reader is None:
            reader = CziReader(path, self._layouts.get(path))
            reader.__enter__()
            self._open[path] = reader
        return reader


def resolve_well_map(
    source: CziSet,
    *,
    well_source: str = "file",
    grid_rows: int = 0,
    grid_cols: int = 0,
    origin: str = "A01",
    direction: str = "row",
    serpentine: bool = True,
    fovs_per_well: int | None = None,
    name: str = "This file",
) -> WellMap:
    """Resolve *layout*'s scenes and tiles onto well labels.

    Two sources, and only two: the scene names in the file, or a rectangular
    block of the plate. There is deliberately no third — the OME-TIFF importer
    additionally accepts an explicit click-defined visit order because its page
    has an editor that produces one, and a parameter with no producer is a
    branch the application never takes however well it is written (CLAUDE.md
    §7.7). Adding it back alongside such an editor is four lines.

    Raises ``ValueError`` — before anything is written — when the settings
    cannot produce a whole mapping: a grid that does not divide the positions,
    a grid that runs off the plate, a FOVs-per-well that contradicts the file,
    or ``well_source="file"`` on a file that does not name its scenes.
    """
    if well_source not in WELL_SOURCES:
        raise ValueError(
            f"Unknown well source {well_source!r}; expected one of {WELL_SOURCES}."
        )
    if source.problem:
        raise ValueError(source.problem)
    positions = list(source.positions)
    if not positions:
        raise ValueError(f"{name} holds no image tiles to convert.")

    if well_source == "file":
        groups = source.scene_well_groups()
        if not groups:
            raise ValueError(_why_the_file_cannot_name_the_wells(source, name))
        tiles = source.fovs_per_scene
        if tiles <= 0:
            raise ValueError(
                f"{name}'s scenes hold different numbers of tiles, so there is "
                f"no single fields-of-view-per-well for the plate."
            )
        # Every scene in the set holds exactly ``tiles`` tiles — ragged scenes
        # are refused inside a file by ``CziLayout`` and across a set by
        # ``_MUST_AGREE`` — so scene *i* owns ``positions[i * tiles:]``, and a
        # well's fields are its scenes' tiles laid end to end in scene order.
        wells = [well for well, _scenes in groups]
        grouped: list[list[ScenePosition]] = [
            [position
             for scene in scenes
             for position in positions[scene * tiles:(scene + 1) * tiles]]
            for _well, scenes in groups
        ]
        # The nominal count is the largest, so that a plate where one well was
        # imaged at fewer positions is described by its plate rather than by
        # its smallest well. Every well keeps its own count in ``positions``.
        fovs = max(len(block) for block in grouped)
        if fovs_per_well is not None and fovs_per_well != fovs:
            raise ValueError(
                f"{name} holds {fovs} field(s) per well, but FOVs per well is "
                f"set to {fovs_per_well}. Clear it to use the file's own "
                f"count, or switch the well source to the plate grid."
            )
        return WellMap(wells=wells, positions=grouped, fovs_per_well=fovs,
                       from_file=True)

    if grid_rows <= 0 or grid_cols <= 0:
        raise ValueError(
            "Enter the imaged well-grid dimensions (rows × columns) as "
            "positive whole numbers."
        )
    wells = block_well_labels(grid_rows, grid_cols, origin=origin or "A01",
                              direction=direction, serpentine=serpentine)
    fovs = resolve_positions(len(positions), len(wells), fovs_per_well,
                             what="stage position(s)", name=name)
    return WellMap(
        wells=wells,
        positions=[positions[i * fovs:(i + 1) * fovs] for i in range(len(wells))],
        fovs_per_well=fovs,
        from_file=False,
    )


def _why_the_file_cannot_name_the_wells(source: CziSet, name: str) -> str:
    """Which of the two conditions ``scene_well_groups`` refused on, and how.

    It refuses unless **every** scene names a well: either none of them does,
    or some do and some do not. One sentence covered both, and it quoted the
    count of scenes that *did* resolve whatever had actually failed, so the
    message a user got was built out of the check that passed.

    Scenes naming the *same* well is not one of the causes and never was a
    fault — several scenes in one well are that well's fields of view, which
    is what ``CziSet.scene_well_groups`` reads them as. The sentence for it
    said a well "would be written from more than one scene and only the last
    would survive", which described a converter that no longer exists.

    Every sentence names the scenes rather than the source, so that the verb
    does not have to agree with a subject that is one file here and six
    hundred there.
    """
    labels = list(source.scene_wells)
    where = (f"{name}'s {source.n_files} file(s)" if source.n_files > 1
             else name)
    advice = ("Switch the well source to the plate grid and set the imaged "
              "rows and columns, which lays the acquisition order over the "
              "plate instead.")
    if not labels or not any(labels):
        return (f"No well is named for any of the {len(labels)} scene(s) in "
                f"{where}. {advice}")

    unnamed = [index for index, label in enumerate(labels) if not label]
    shown = ", ".join(str(index) for index in unnamed[:3])
    more = "" if len(unnamed) <= 3 else f", and {len(unnamed) - 3} more"
    return (f"{len(unnamed)} of the {len(labels)} scene(s) in {where} "
            f"name no well (scene {shown}{more}); the other "
            f"{len(labels) - len(unnamed)} do. A mapping where some "
            f"scenes land on their real wells and the rest land wherever "
            f"the grid put them is wrong exactly where it would be "
            f"spot-checked. {advice}")


def _z_fields(layout, keep_planes: bool, kept: "list[int] | None" = None) -> dict:
    """The Z entries of an :class:`ExplodeResult`: the stored depth and, when channels differ, each one's.

    *kept* is the plane plan's cut (``None``: every plane): the depth stored is the planes it keeps, a
    channel of one plane still storing its one.
    """
    if not keep_planes:
        return {"z_planes": 1}
    depths = {name: layout.z_planes_by_channel.get(index, 1)
              for index, name in enumerate(layout.channel_names)}
    if kept is not None:
        depths = {name: (depth if depth <= 1 else len([i for i in kept if i < depth]))
                  for name, depth in depths.items()}
        return {"z_planes": len(kept),
                "z_planes_by_channel": depths if len(set(depths.values())) > 1 else {}}
    return {"z_planes": layout.size_z,
            "z_planes_by_channel": depths if len(set(depths.values())) > 1 else {}}


def plan_planes(czi_set: CziSet, stride: int = 1, subset=()) -> list[int]:
    """The original Z indices a conversion of *czi_set* keeps, by the plan of :func:`plane_plan`.

    Planned against the deepest channel of the set. A channel of one plane (a brightfield beside a
    stack) is kept whole whatever the plan, so it is never a reason to refuse; a **stacked** channel the
    plan leaves with no plane at all is, naming the channel: ``"GFP holds planes 1 to 4 only; none of the
    ticked planes (5, 6) are in it."``. Raises ``ValueError`` for a stride or a plane the stack does not hold
    (:func:`plane_plan`), before anything is written.
    """
    layouts = list(czi_set.layouts) or [czi_set.layout]
    kept = plane_plan(max(lay.size_z for lay in layouts), stride, subset)
    for lay in layouts:
        for index, name in enumerate(lay.channel_names):
            depth = lay.z_planes_by_channel.get(index, 1)
            if depth > 1 and not any(i < depth for i in kept):
                raise ValueError(
                    f"{name} holds planes 1 to {depth} only; none of the ticked planes "
                    f"({plane_list(i + 1 for i in kept)}) are in it.")
    return kept


def _czi_plane_cut(czi_set: CziSet, stride: int, subset) -> "tuple[list[int] | None, str]":
    """``(the planes kept or None for all, the run log's sentence about them)``, planned before any write."""
    layout = czi_set.layout
    deepest = max(lay.size_z for lay in (czi_set.layouts or [layout]))
    if deepest <= 1:
        return None, ""
    kept = plan_planes(czi_set, stride, subset)
    if len(kept) >= deepest:
        return None, ""
    note = kept_planes_note(deepest, stride, len(subset), kept)
    flat = [name for index, name in enumerate(layout.channel_names)
            if layout.z_planes_by_channel.get(index, 1) <= 1]
    if flat:
        note += (f"; {', '.join(flat)} {'has' if len(flat) == 1 else 'have'} one plane and "
                 f"{'is' if len(flat) == 1 else 'are'} kept whole")
    return kept, note


def _planes_of(reader: CziReader, channel: int, kept: "list[int] | None") -> "list[int] | None":
    """The planes to read for *channel*, or ``None`` for all it has: a channel of one plane is kept whole."""
    if kept is None or reader.layout.z_planes_by_channel.get(channel, 1) <= 1:
        return None
    return kept


def _stack_extent(reader: CziReader, position: ScenePosition, t_index: int, channel: int,
                  kept: "list[int] | None" = None) -> "tuple[list[int], list[int] | None, int]":
    """``(the plane indices the member holds, those indices if the stack is short else None, the channel's depth)``.

    Decided from the layout alone, with no pixel read: the rule :func:`_read_member` writes a
    member by and a resumed run re-derives for the wells it kept, so the two cannot disagree
    about which stacks are short. The planes held are the coordinate's own that the plan *kept*
    names; a stack is short when they are not the planes the plan expects of its channel
    (*kept* below the channel's depth, or all of it when nothing was cut).
    """
    held = reader.z_indices(position.scene, position.tile, t_index, channel)
    depth = reader.layout.z_planes_by_channel.get(channel, 1)
    planes = _planes_of(reader, channel, kept)
    indices = held if planes is None else [i for i in held if i in set(planes)]
    expected = list(range(depth)) if planes is None else [i for i in planes if i < depth]
    return indices, (indices if indices != expected else None), depth


def _read_member(reader: CziReader, position: ScenePosition, t_index: int, channel: int,
                 keep_planes: bool, kept: "list[int] | None" = None) -> "tuple[bytes, list[int] | None, int]":
    """``(member bytes, the plane indices held if the stack is short else None, the channel's depth)``.

    Projected, the bytes are :func:`encode_tiff` of the maximum. Kept, they are the
    coordinate's planes with their original indices. A one-plane coordinate of a channel whose
    depth is 1 (a brightfield beside a stack) is written 2-D, not as a one-page stack carrying
    stack metadata; the lone remnant of a *deeper* channel is written as a stack of one with
    its index, so which plane survived is not lost. A stack is short when its indices are not the
    ones the plane plan *kept* expects of its channel (:func:`_stack_extent`). Raises :class:`CziReadError` for a coordinate holding no
    plane, or planes that differ in shape, with the reader's own sentence.
    """
    planes = _planes_of(reader, channel, kept)
    if not keep_planes:
        return encode_tiff(reader.read_projection(
            position.scene, position.tile, t_index, channel, planes)), None, 1
    stack = reader.read_stack(position.scene, position.tile, t_index, channel, planes)
    indices, short, depth = _stack_extent(reader, position, t_index, channel, kept)
    data = (encode_tiff(stack[0]) if len(indices) == 1 and depth == 1
            else encode_stack(stack, plane_indices=indices))
    return data, short, depth


class _Gaps:
    """What a conversion says about the members that came out short or were skipped.

    One instance per run, shared by the worker threads: a well belongs to exactly one thread, so no
    two of them touch one well's entries. ``notes`` is what ``INCOMPLETE_WELLS.txt`` records.
    """

    def __init__(self) -> None:
        self.notes: dict[str, list[str]] = {}
        self.unreadable: dict[str, int] = {}
        self.z_short: dict[str, int] = {}

    def skipped(self, well: str, where: str, exc: CziReadError, fov: int, tp_token: str,
                channel_name: str) -> str:
        """Record a skipped member and return its log line; the reader's own sentence is the reason."""
        self.notes.setdefault(well, []).append(f"{where}: skipped — {exc}")
        if isinstance(exc, CziNoImageError):
            return f"  {well}: no image data for field {fov}, {tp_token}, {channel_name} — skipped"
        self.unreadable[well] = self.unreadable.get(well, 0) + 1
        return f"  {well}: {where} skipped — {exc}"

    def short(self, well: str, where: str, held: "list[int]", depth: int,
              kept: "list[int] | None" = None) -> str:
        """Record a short stack and return its log line (planes numbered from 1).

        Under a plane plan (*kept*) the stack is short against the planes the plan kept of its channel, not
        against the acquired depth: "1 of the 2 planes kept (of 4)", since a stack thinned to 2 of 4 was
        never expected to hold 4.
        """
        expected = [i for i in kept if i < depth] if kept is not None and depth > 1 else None
        of = f"{depth}" if expected is None else f"the {len(expected)} kept (of {depth})"
        which = (f"plane {_plane_numbers(held)} only, of {of}" if len(held) == 1
                 else f"planes {_plane_numbers(held)} of {of}")
        self.notes.setdefault(well, []).append(f"{where}: {which}")
        self.z_short[well] = self.z_short.get(well, 0) + 1
        what = (planes_phrase(depth) if expected is None else f"the {len(expected)} planes kept (of {depth})")
        return f"  {well}: {where} holds {len(held)} of {what} — kept as is"


def _kept_well_gaps(gaps: "_Gaps", readers: "_ReaderPool", positions, label: str, tp_plan,
                    tokens, layout, keep_planes: bool, log, kept: "list[int] | None" = None) -> None:
    """Record, and log, the short stacks of a well a resumed run kept.

    The interrupted run died before it wrote a record, so a kept well's short stacks are worked
    out again from the source layout, by the rule its members were written by
    (:func:`_stack_extent`, no pixel read). Only short stacks can be found: a well missing an
    image holds fewer members than the plan calls for, so ``resumable_wells`` never keeps it.
    """
    for fov, position in enumerate(positions if keep_planes else ()):
        reader = readers.for_path(position.path)
        for t_index, _tp_token in tp_plan:
            for channel in range(layout.size_c):
                _held, short, depth = _stack_extent(reader, position, t_index, channel, kept)
                if short is not None:
                    log(gaps.short(
                        label, f"{layout.channel_names[channel]}, field {fov}, {tokens[t_index]}",
                        short, depth, kept))


def czi_shortfall_summary(result: ExplodeResult) -> str:
    """:func:`shortfall_summary` worded for the CZI: an image can be skipped for more than having no plane.

    "Had no data in the source" is only true of an image with no plane; when any image was
    skipped because its read failed (planes of differing shape), the sentence says so and
    points at the reasons recorded per image.
    """
    if not result.images_unreadable:
        return shortfall_summary(result.images_missing)
    unreadable = sum(result.images_unreadable.values())
    if unreadable >= sum(result.images_missing.values()):
        # Every skipped image failed to read: "some because they had no data" would be false.
        return shortfall_summary(
            result.images_missing,
            reason=("were skipped because they could not be read (the reason for each is in "
                    "the run log and in INCOMPLETE_WELLS.txt)"))
    return shortfall_summary(
        result.images_missing,
        reason=("were skipped, some because they had no data in the source and "
                f"{sum(result.images_unreadable.values())} because they could not be read (the "
                "reason for each is in the run log and in INCOMPLETE_WELLS.txt)"))


def _plane_numbers(indices: "list[int]") -> str:
    """``"1, 2, 4"``: 0-based indices as a person numbers planes."""
    return plane_list((index + 1 for index in indices), words=False)


def short_stack_summary(z_short: dict) -> str:
    """One sentence naming the wells that hold a stack shorter than its channel's, or ``""``.

    Said beside the missing-image summary: such a stack is in the dataset as it was
    acquired, with the plane indices it has, and a closing line that said only how many
    images were written would read like a plate whose stacks are all whole.
    """
    if not z_short:
        return ""
    wells = ", ".join(f"{well} ({count})" for well, count in sorted(z_short.items()))
    return (f"{sum(z_short.values())} stack(s) hold fewer Z-planes than their channel does "
            f"elsewhere — kept as they are, never padded: {wells}.")


def explode_czi(
    czi_path: "Path | str",
    out_in_dir: "Path | str",
    *,
    well_source: str = "file",
    grid_rows: int = 0,
    grid_cols: int = 0,
    origin_well: str = "A01",
    direction: str = "row",
    serpentine: bool = True,
    experiment: str = "",
    fovs_per_well: "int | None" = None,
    timepoint_stride: int = 1,
    timepoint_subset: "tuple[str, ...]" = (),
    z_plane_stride: int = 1,
    z_plane_indices: "tuple[int, ...]" = (),
    files: "list[Path] | None" = None,
    workers: int = 0,
    log_fn: "Callable[[str], None] | None" = None,
    progress_fn: "Callable[[int, int], None] | None" = None,
    well_progress_fn: "Callable[[str, int, int], None] | None" = None,
    status_fn: "Callable[[str], None] | None" = None,
    should_abort: "Callable[[], bool] | None" = None,
    well_subset: "tuple[str, ...]" = (),
    resume: bool = False,
    z_import: "str | None" = "kept",
) -> ExplodeResult:
    """Explode *czi_path* into per-well ``<WELL>.zip`` archives in *out_in_dir*.

    *czi_path* is a single ``.czi`` or a folder of them; *files* names the
    exact set to convert when a caller has already decided (the converter
    page, whose tick-box widens one file to its folder). One file per scene is
    ZEN's *Split Scenes* export and is as ordinary an input as a single file
    holding the whole plate — see :mod:`pipeline.czi_set`.

    *timepoint_stride* converts every N-th timepoint instead of all of them,
    counting from the first and keeping the source's own tokens — see
    :func:`pipeline.explode_common.timepoint_plan`. The default of 1 converts
    everything.
    *timepoint_subset* converts only the named source tokens (empty: all of
    them), with the stride then applied within that selection.

    *z_plane_stride* and *z_plane_indices* thin each stack the way the timepoint pair thins the timelapse
    (:func:`pipeline.explode_common.plane_plan`): the pick (original 0-based indices) narrows first, the stride is
    applied within it, the first is always kept, and the planes keep their own indices. A channel of one plane is
    kept whole whatever they say. They apply to a projection as well: the maximum is over the planes kept.

    *z_import* is the Z choice: ``"kept"`` (the default) writes every plane of each
    image as one multi-page member (a one-plane coordinate stays 2-D), ``"max_projection"``
    writes the one projected plane, and ``None`` is resolved by
    :func:`pipeline.explode_common.resolve_z_import` (kept when the source is stacked).
    A source of one plane writes the same bytes either way. A split set whose files differ
    in stack depth is refused when kept and joined when projected (``czi_set._disagreement``).

    For every (scene, tile, kept timepoint, channel) the Z stack is stored (kept whole, or
    max-projected to a 2-D plane) as a member named
    ``<experiment>_<channel>_<well>_f<fov>_<timepoint>.tif`` inside that well's
    archive — the default filename schema, which is the layout the pipeline
    reads directly, so no ``well_plate_zipper`` pass is needed afterwards.
    A blank *experiment* takes the token from the source filename.

    Wells are converted in parallel across *workers* threads (0 = auto), each
    with its own read handle and its own disjoint set of wells, so no two
    threads touch one archive and none of them contend on a file position.

    *progress_fn* receives ``(images_written, total_images)``; *well_progress_fn*
    receives ``(well, images_written_for_that_well, images_per_well)``, once per
    plane and deliberately unthrottled — how often is often enough to repaint is
    a question about a UI, so the quantising belongs to the caller that owns one
    (``datasets.czi_import.apply``).

    *status_fn* receives a short line naming the stage in progress whenever the run is in one of its metadata
    passes rather than writing planes — reading every tile's acquisition time before the first archive, and building
    ``acquisition.json`` after the last — which ``progress_fn`` and ``well_progress_fn`` cannot show: no plane is
    written and no well changes then, yet each can take minutes on a large plate (``czi_acquisition.StageReporter``).
    Each pass also logs a line as it starts and ends.

    *should_abort* is polled per image and raises :class:`CziExplodeCancelled`;
    each in-flight well's staged archive is discarded, so no partial
    ``<WELL>.zip`` is ever published. Raises ``ValueError`` for an unsound
    source or a mapping that cannot be resolved — both before anything is
    written.
    """
    czi_path = Path(czi_path)
    out_in_dir = Path(out_in_dir)

    def _log(message: str) -> None:
        if log_fn and message:
            log_fn(message)

    def _abort() -> bool:
        return bool(should_abort and should_abort())

    source_paths, source_stamps = source_catalog(czi_path, files)
    czi_set = read_czi_set(czi_path, files=source_paths, z_import=z_import)
    # Refuse an unsound source before a single archive is written. Everything
    # this catches would otherwise reach the dataset as images that look like
    # data: a well short of a timepoint, two channels under one filename, a
    # dimension whose planes overwrite each other, or — across a split-scene
    # set — two files that disagree about what a channel token means.
    if czi_set.problem:
        raise ValueError(czi_set.problem)
    layout = czi_set.layout
    z_choice = resolve_z_import(z_import, layout.size_z)
    keep_planes = z_choice == "kept"
    z_note = z_description(layout, z_choice)
    # The planes this run keeps, planned against the deepest channel before anything is written; ``None`` is
    # every plane, which keeps each member's bytes what they were before the plane plan existed.
    z_kept, z_cut_note = _czi_plane_cut(czi_set, z_plane_stride, z_plane_indices)
    z_note += z_cut_note

    well_map = resolve_well_map(
        czi_set, well_source=well_source, grid_rows=grid_rows,
        grid_cols=grid_cols, origin=origin_well, direction=direction,
        serpentine=serpentine, fovs_per_well=fovs_per_well,
        name=czi_path.name,
    )
    # Blank means the file names itself. A constant default ("czi") would
    # give every plate converted through this function the same experiment
    # token, so two of them concatenated later would be indistinguishable
    # — and the source filename is right there.
    # A folder names the plate; a file names itself. Taking the stem of a
    # split-scene member would put that one scene's well into every archive's
    # filenames — ``Exp7_A1_DAPI_H11_f0_t0.tif``.
    exp_tok = safe_token(experiment or _default_experiment(czi_path, czi_set),
                         "czi")
    # Index *and* token together: the index reads the plane and the token
    # names it, and a stride that filtered one list without the other would
    # write the right image under the wrong timepoint.
    # The set's tokens, not the layout's: elapsed hours where the files'
    # acquisition stamps supported them, positional otherwise. These sampled
    # tokens identify legacy archives and the provisional preview. Publication
    # names images from starts reduced across the whole source acquisition.
    tp_plan = timepoint_plan(czi_set.timepoint_tokens, timepoint_stride,
                             timepoint_subset)
    tp_tokens = [token for _index, token in tp_plan]
    n_kept_t = len(tp_plan)
    fovs = well_map.fovs_per_well
    # Per well, because a CZI plate names one scene per imaged position and an
    # acquisition need not visit every well the same number of times. ``fovs``
    # is the plate's nominal count — the largest — and everything that counts
    # planes counts them from here instead.
    field_counts = [len(block) for block in well_map.positions]
    n_wells = well_map.n_wells
    selected = wells_to_convert(well_map.wells, well_subset)
    if czi_set.timepoint_note:
        _log(f"[czi] {czi_set.timepoint_note}\n")

    out_in_dir.mkdir(parents=True, exist_ok=True)
    # Counted over the wells this run writes, not over the plate: a subset run
    # denominated by the whole plate reports a complete conversion as a
    # fraction of one.
    n_selected = len(selected)
    images_in = {index: field_counts[index] * n_kept_t * layout.size_c
                 for index in selected}
    total = sum(images_in.values())
    n_workers = pick_workers(workers, n_selected)
    source = "the file's scene names" if well_map.from_file else "the plate grid"
    held_in = (f"{czi_set.n_files} file(s)" if czi_set.n_files > 1
               else czi_path.name)
    kept_note = kept_timepoints_note(timepoint_stride, layout.size_t,
                                     len(timepoint_subset), tp_tokens)
    _log(
        f"[czi] {held_in}: {czi_set.n_scenes} scene(s) -> "
        f"{subset_note(n_selected, n_wells)} x {fovs} FOV(s) x "
        f"{n_kept_t} timepoint(s)"
        f"{kept_note}, "
        f"{layout.size_c} channel(s)"
        f"{z_note}"
        f" -- wells from {source}, {n_workers} worker(s).\n"
    )
    uneven = uneven_fields_note(well_map.wells, field_counts, fovs)
    if uneven:
        _log(f"[czi] {uneven}\n")

    acquisition = prepare_publication(out_in_dir, czi_set, well_map, tp_plan,
                                      exp_tok, source_stamps, selected,
                                      report=StageReporter(log_fn, status_fn), z_import=z_choice, z_kept=z_kept)

    # Wells a previous attempt already finished. Each archive is published
    # atomically, so one that exists holding every member these settings call
    # for is complete and correct. Off by default: leaving wells alone is only
    # right once the caller has established that this folder holds *this*
    # conversion's interrupted output.
    resumable: set[str] = set()
    if resume:
        resumable = resumable_wells(acquisition, well_map, selected)
        if resumable:
            _log(f"[czi] Resuming: {len(resumable)} of {n_selected} well(s) are "
                 f"already converted and will be left alone.\n")

    lock = threading.Lock()
    gaps = _Gaps()
    done = 0

    def _bump(well: "str | None" = None, well_done: int = 0,
              well_total: int = 0) -> None:
        nonlocal done
        with lock:
            done += 1
            current = done
            if progress_fn:
                progress_fn(current, total)
        # The plane count is reported under the lock, so the counts arrive in order and the last one is the total:
        # reported after it, a thread holding count 2 could report after another had reported 3 and 4, and the page,
        # which keeps the last count, ended a four-image run on "2 of 4". The per-well report stays outside: each
        # call names its own well, so interleaving is harmless.
        if well_progress_fn and well is not None:
            well_progress_fn(well, well_done, well_total)

    if progress_fn:
        progress_fn(0, total)

    def _convert_wells(well_indices: "list[int]"):
        written = 0
        converted: list[str] = []
        resumed: list[str] = []
        missing: dict[str, int] = {}
        read_s = write_s = 0.0
        # One reader per file this thread actually touches, opened on first
        # use and closed together at the end. A split-scene plate has one file
        # per well, so opening every file per thread would be N handles for
        # one well's worth of reading; a single-file plate opens exactly one,
        # as it always did.
        with _ReaderPool(dict(zip(czi_set.files, czi_set.layouts))) as readers:
            for index in well_indices:
                if _abort():
                    raise CziExplodeCancelled()
                label = well_map.wells[index]
                images_per_well = max(1, images_in[index])
                if label in resumable:
                    # Reported full rather than silently absent: the plate map
                    # this drives would otherwise show a finished well as one
                    # that never ran.
                    resumed.append(label)
                    _kept_well_gaps(gaps, readers, well_map.positions[index], label, tp_plan,
                                    acquisition.tokens, layout, keep_planes, _log, z_kept)
                    if well_progress_fn:
                        well_progress_fn(label, images_per_well, images_per_well)
                    for _ in range(images_per_well):
                        _bump()
                    continue
                well_written = 0
                well_total = publishing_total(images_per_well)
                with atomic_zip(out_in_dir / f"{label}.zip",
                                compression=zipfile.ZIP_STORED) as archive:
                    for fov, position in enumerate(well_map.positions[index]):
                        reader = readers.for_path(position.path)
                        for t_index, tp_token in tp_plan:
                            for channel in range(layout.size_c):
                                if _abort():
                                    raise CziExplodeCancelled()
                                started = time.perf_counter()
                                try:
                                    data, held, depth = _read_member(
                                        reader, position, t_index, channel, keep_planes, z_kept)
                                except CziReadError as exc:
                                    # A coordinate the file holds no data for.
                                    # Skipped, never substituted: a zero-filled
                                    # image is indistinguishable from a real
                                    # dark field, which is the silent
                                    # substitution CLAUDE.md §7 is about. The
                                    # well still converts, and comes back
                                    # counted so that nothing reports it as
                                    # whole.
                                    read_s += time.perf_counter() - started
                                    missing[label] = missing.get(label, 0) + 1
                                    _log(gaps.skipped(
                                        label, f"{layout.channel_names[channel]}, field {fov}, "
                                        f"{acquisition.tokens[t_index]}", exc, fov, tp_token,
                                        layout.channel_names[channel]))
                                    well_written += 1
                                    _bump(label, well_written, well_total)
                                    continue
                                read_s += time.perf_counter() - started
                                started = time.perf_counter()
                                # The timepoint's final name, decided from every tile's
                                # acquisition time before the first archive is written
                                # (``RecordBuilder.tokens``). Written under a placeholder,
                                # every archive had to be copied whole at the end to rename
                                # it, which on a large plate was most of a silent last step.
                                member = (
                                    f"{exp_tok}_{layout.channel_names[channel]}_"
                                    f"{label}_f{fov}_{acquisition.tokens[t_index]}.tif")
                                info = zipfile.ZipInfo(member)
                                info.comment = frame_comment(t_index)
                                if held is not None:
                                    # Fewer planes than this channel holds elsewhere, or a
                                    # gap in them: kept as it is, with the indices it has,
                                    # and counted. Never padded — a zero plane is the silent
                                    # substitution CLAUDE.md §7 forbids.
                                    _log(gaps.short(
                                        label, f"{layout.channel_names[channel]}, field {fov}, "
                                        f"{acquisition.tokens[t_index]}", held, depth, z_kept))
                                archive.writestr(info, data)
                                write_s += time.perf_counter() - started
                                written += 1
                                well_written += 1
                                _bump(label, well_written, well_total)
                # Only now is the archive on disk under its own name — see
                # ``publishing_total`` for why the last image is not the end.
                if well_progress_fn:
                    well_progress_fn(label, well_total, well_total)
                converted.append(label)
        return written, converted, read_s, write_s, resumed, missing

    result = ExplodeResult(
        gap_notes=gaps.notes,
        images_unreadable=gaps.unreadable,
        z_short=gaps.z_short,
        **_z_fields(layout, keep_planes, z_kept),
        channels=list(layout.channel_names),
        timepoints=list(tp_tokens),
        fovs_per_well=fovs,
    )
    all_wells: list[str] = []
    all_resumed: list[str] = []
    read_total = write_total = 0.0
    started_at = time.perf_counter()
    with acquisition_publication(acquisition), ThreadPoolExecutor(max_workers=n_workers) as pool:
        futures = [pool.submit(_convert_wells, group)
                   for group in worker_groups(selected, n_workers)]
        for future in as_completed(futures):
            (count, wells, read_time, write_time, resumed,
             missing) = future.result()
            result.images_missing.update(missing)
            result.images_written += count
            all_wells.extend(wells)
            all_resumed.extend(resumed)
            read_total += read_time
            write_total += write_time
    result.timepoints = acquisition.final_tokens
    result.wells = sorted(set(all_wells) | set(all_resumed))
    result.wells_resumed = sorted(set(all_resumed))

    wall = time.perf_counter() - started_at
    rate = result.images_written / wall if wall > 0 else 0.0
    kept = (f" ({len(result.wells_resumed)} well(s) kept from the previous run)"
            if result.wells_resumed else "")
    _log(
        f"[czi] Wrote {result.images_written} image(s) for "
        f"{len(result.wells)} well(s){kept} into {out_in_dir.name}/ in "
        f"{wall:.1f}s ({rate:.0f} images/s; read {read_total:.1f}s, write "
        f"{write_total:.1f}s summed across {n_workers} worker(s)).\n"
    )
    if result.images_missing:
        # Last, and as its own line, because it is the one thing in this log a
        # reader must not scroll past: these wells are in the dataset and are
        # not whole. A closing line that reported only the total written would
        # read exactly like a complete plate (CLAUDE.md §7).
        _log(czi_shortfall_summary(result))
    _log(short_stack_summary(result.z_short))
    return result
