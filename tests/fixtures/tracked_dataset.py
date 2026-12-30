"""A small tracked dataset, written by the real writers, for every Review-side test of cell tracking.

``build_tracked_dataset(dest, ...)`` writes the layout Review loads (``dest / "out"``) with real label images,
the per-cell CSV, ``pipeline_info.json`` and ``out/tracks/`` made by ``pipeline.track_tables``: the link table is
hand-built from the script below, positions come from ``add_positions``, the derived columns from
``derive_track_columns``, the per-track table from ``track_table`` and the record from ``build_record``. Nothing
under ``out/tracks/`` is written by hand. The files it writes are those
``_Docs/Markdowns/ARCHITECTURE.md`` §6.2m describes.

**The script.** One block of 64 rows by 64 columns holds nine nuclei. A well with ``copies[well] = k`` repeats the
block ``k`` times side by side (field shape ``(64, 64 * k)``): copy ``c`` is shifted ``64 * c`` columns and its
nucleus ids are raised by ``10 * c``. Each nucleus is a 5 x 5 square of its id, centred on the position below, the
field's **corrected** position. Every field after the first has the cumulative drift ``[0, -i]`` at timepoint index
``i``, so its images and ``shape_centroid_*`` hold the nucleus at ``(row, col + i)``.

**The volume variant.** ``depth=D`` (at least 5) makes the dataset a whole-volume run's: every label and raw member is a
``(D, 64, 64 * k)`` stack written by ``pipeline.zstack.write_stack``, each nucleus is a 5 x 5 x 3 box (its square, three
stack positions deep) whose centre sits at the stack position ``_zpos(n, i)`` below, so nuclei move in X, Y **and** Z.
``plane_indices`` names the acquisition (original) index of each stack position (default ``0..D-1``), so ``z_index`` --
the Z position the tracked outputs and ``expected`` speak in -- is ``plane_indices[position]``, which differs from the
position whenever planes were cut; ``z_step_um`` is the source's spacing between adjacent **acquired** planes, written to
the acquisition record the way the importers write it. ``pipeline_info.json`` gains the run's ``z`` block (``handling`` ``volume``, ``planes_total`` the stack positions the files hold,
``plane_indices``, ``z_step_um``), as a whole-volume run writes it. Without ``depth`` (the default) nothing below changes: the
output is byte-identical to what this module wrote before the variant existed.

The numbers in ``expected`` are derived here from the script alone (segments, parents, a numbering by the rule of
decision 5, and the start and fate rules), never by calling ``pipeline.track_tables``: a test that compares the
tables the module wrote with ``expected`` is therefore a comparison of two implementations.
"""

from __future__ import annotations

import csv
import io
import json
import math
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pipeline import track_tables as tt
from util.acquisition_record import new_record, new_timepoint, write_record
from util.json_write import write_json_atomic
from util.timepoint import parse_hours

SCHEMA = "experiment:channel:well:fov:timepoint"
SEPARATOR = "_"
NUCLEAR_TOKEN = "DAPI"
FLUOR_TOKENS = ["DAPI", "GFP"]
BLOCK = 64
HALF = 2  # a nucleus is a (2 * HALF + 1) square
LAST_NUCLEUS = 9
#: A 5 x 5 square's circularity, 4 * pi * area / perimeter**2 = pi / 4, the same for every nucleus.
CIRCULARITY = round(math.pi / 4, 3)
#: The script has twelve timepoints.
MAX_TIMEPOINTS = 12

#: (first index, last index, linked_from) per nucleus number; ``linked_from`` is ``None`` when the nucleus
#: continues itself, else the nucleus it was born from, at its own first index minus one.
_SCRIPT: dict[int, tuple[int, int, int | None]] = {
    1: (0, 11, None),
    2: (0, 3, None),
    3: (4, 7, 2),
    4: (4, 11, 2),
    5: (8, 11, 3),
    6: (8, 11, 3),
    7: (0, 5, None),
    8: (0, 6, None),
    9: (3, 3, None),
}


def _centre(n: int, i: int) -> tuple[float, float]:
    """The nucleus *n*'s corrected centre (row, col) at index *i*, in copy 0."""
    return {
        1: (8.0, 8.0 + 2 * i),
        2: (24.0, 12.0),
        3: (20.0, 12.0),
        4: (30.0, 12.0),
        5: (17.0, 12.0),
        6: (23.0, 12.0),
        7: (float(40 - 7 * i), 40.0),
        8: (44.0, 24.0),
        9: (44.0, 44.0),
    }[n]


#: The stack positions a nucleus's box spans on each side of its centre: a box is ``2 * Z_HALF + 1`` positions deep.
Z_HALF = 1
#: The shallowest volume the script fits: a box centred on position 1, 2 or 3 spans positions 0 to 4.
MIN_DEPTH = 5


def _zpos(n: int, i: int) -> int:
    """The stack position of nucleus *n*'s centre at index *i*, for a volume (always 1, 2 or 3 of at least 5)."""
    return {
        1: 1 + min(i // 4, 2),   # sinks one position at index 4 and another at 8
        2: 2,
        3: 1,
        4: 3,                    # the two daughters of 2 are born one position above and one below it
        5: 1,
        6: 2,
        7: 3 - min(i // 3, 2),   # rises one position at index 3 (it only lives to index 5)
        8: 3,
        9: 1,
    }[n]


def timepoint_token(i: int) -> str:
    return f"{i // 2:02d}h{(i % 2) * 30:02d}m"


@dataclass(frozen=True)
class TrackedDataset:
    root: Path
    out_dir: Path
    in_dir: Path
    wells: tuple[str, ...]
    timepoints: tuple[str, ...]
    expected: dict


@dataclass(frozen=True)
class _Volume:
    """What a volume dataset writes: its depth, the acquisition index of each stack position, the acquired spacing."""

    depth: int
    plane_indices: tuple[int, ...]
    z_step_um: float | None
    stored_step_um: float | None  # what the stacks' own metadata says: the spacing between adjacent stored planes


@dataclass(frozen=True)
class _Cell:
    fov: str
    index: int
    nucleus: int  # the id in the label image: the script's number plus 10 * copy
    n: int  # the script's number, 1 to 9
    copy: int
    prev_index: int | None
    prev_nucleus: int | None
    row: float  # corrected
    col: float


def _gfp_base(position: int) -> int:
    """100, 300 and 200 for the first three wells, then 400, 500, ...: 100 * (position + 1) from the fourth on.

    Every well's base differs from every other's, so a mean taken over the wrong set of wells never equals the
    right one by coincidence.
    """
    return (100, 300, 200)[position] if position < 3 else 100 * (position + 1)


def _present(fov: str, i: int, gap_fov: str | None, gap_index: int) -> bool:
    return not (fov == gap_fov and i == gap_index)


def _cells_of_field(fov: str, copies: int, gap_fov: str | None, gap_index: int, n_timepoints: int) -> list[_Cell]:
    cells: list[_Cell] = []
    for copy in range(copies):
        for n, (first, last, source) in _SCRIPT.items():
            for i in range(first, min(last, n_timepoints - 1) + 1):
                if not _present(fov, i, gap_fov, gap_index):
                    continue
                prev_index = prev_nucleus = None
                if i > first:
                    if _present(fov, i - 1, gap_fov, gap_index):
                        prev_index, prev_nucleus = i - 1, n + 10 * copy
                elif source is not None and _present(fov, i - 1, gap_fov, gap_index):
                    prev_index, prev_nucleus = i - 1, source + 10 * copy
                row, col = _centre(n, i)
                cells.append(_Cell(fov, i, n + 10 * copy, n, copy, prev_index, prev_nucleus, row, col + BLOCK * copy))
    return cells


def _tif(array: np.ndarray) -> bytes:
    tifffile = pytest.importorskip("tifffile")
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, array)
    return buffer.getvalue()


def _paint(shape: tuple[int, int], cells: list[_Cell], index: int, drift_col: int, value) -> np.ndarray:
    """The raw-position image of one frame: *value(cell)* inside each nucleus's square."""
    image = np.zeros(shape, np.int32)
    for cell in cells:
        if cell.index != index:
            continue
        r, c = int(cell.row), int(cell.col - drift_col)
        image[r - HALF : r + HALF + 1, c - HALF : c + HALF + 1] = value(cell)
    return image


def _paint_volume(shape: tuple[int, int], depth: int, cells: list[_Cell], index: int, drift_col: int, value) -> np.ndarray:
    """The raw-position stack of one frame: *value(cell, position)* in each nucleus's box (``(depth, rows, cols)``)."""
    stack = np.zeros((depth, *shape), np.int32)
    for cell in cells:
        if cell.index != index:
            continue
        r, c = int(cell.row), int(cell.col - drift_col)
        z = _zpos(cell.n, index)
        for position in range(z - Z_HALF, z + Z_HALF + 1):
            stack[position, r - HALF : r + HALF + 1, c - HALF : c + HALF + 1] = value(cell, position)
    return stack


def _frame(shape: tuple[int, int], cells: list[_Cell], index: int, drift_col: int, value, volume: "_Volume | None") -> np.ndarray:
    """One frame painted with *value(cell)*: the 2-D image, or the volume's stack (the one painter dispatch)."""
    if volume is None:
        return _paint(shape, cells, index, drift_col, value)
    return _paint_volume(shape, volume.depth, cells, index, drift_col, lambda cell, position: value(cell))


def _encode(array: np.ndarray, volume: "_Volume | None") -> bytes:
    """The member's bytes: a 2-D TIFF, or the volume's stack as a run writes it."""
    return _tif(array) if volume is None else _stack_tif(array, volume)


def _raw_image(mask: np.ndarray, i: int, volume: "_Volume | None") -> np.ndarray:
    """The raw image of timepoint *i* where *mask* (a painted frame) is nonzero; a volume's planes differ by 10 each, so
    reading the wrong plane changes the array."""
    image = np.where(mask > 0, 1000 + 100 * i, 100).astype(np.uint16)
    if volume is not None:
        image = image + (10 * np.arange(volume.depth, dtype=np.uint16))[:, None, None]
    return image


def _stack_tif(stack: np.ndarray, volume: _Volume) -> bytes:
    """A ``ZYX`` stack as a whole-volume run writes it (``write_stack``), naming the planes it holds."""
    from pipeline.zstack import write_stack

    buffer = io.BytesIO()
    write_stack(buffer, stack, z_step_um=volume.stored_step_um, plane_indices=volume.plane_indices)
    return buffer.getvalue()


def _segments(cells: list[_Cell]) -> list[dict]:
    """The field's tracks as the script defines them, numbered locally by decision 5's rule (not yet well-wide)."""
    by_nucleus: dict[int, list[_Cell]] = {}
    for cell in cells:
        by_nucleus.setdefault(cell.nucleus, []).append(cell)
    segments: list[dict] = []
    for nucleus, run in by_nucleus.items():
        run.sort(key=lambda c: c.index)
        piece = [run[0]]
        for cell in run[1:]:
            if cell.prev_index is None:  # a nucleus continues itself only through a link
                segments.append({"nucleus": nucleus, "first": piece[0].index, "last": piece[-1].index})
                piece = []
            piece.append(cell)
        segments.append({"nucleus": nucleus, "first": piece[0].index, "last": piece[-1].index})
    segments.sort(key=lambda s: (s["first"], s["nucleus"]))
    return segments


def _expected_for(
    well: str,
    per_field: dict[str, list[_Cell]],
    fov_order: list[str],
    n_timepoints: int,
    gap_fov: str | None,
    gap_index: int,
    first_track_id: int,
    volume: "_Volume | None" = None,
    pixel_size_um: float | None = None,
) -> tuple[dict, int]:
    """What the tests assert for one well, from the script alone. Returns it and the next free track id."""
    next_id = first_track_id
    track_ids: dict[str, dict[int, tuple[int, ...]]] = {}
    lineage: dict[str, tuple[int, ...]] = {}
    start: dict[int, str] = {}
    fate: dict[int, str] = {}
    cycle: dict[int, int | None] = {}
    n_born = n_complete = 0
    volume_cells: dict[tuple[str, int, int], dict] = {}
    volume_tracks: dict[int, dict] = {}
    for fov in sorted(per_field):
        cells = per_field[fov]
        cell_at = {(c.index, c.nucleus): c for c in cells}
        segments = _segments(cells)
        for s in segments:
            s["id"] = next_id
            next_id += 1
        segment_of = {(i, s["nucleus"]): s for s in segments for i in range(s["first"], s["last"] + 1)
                      if (i, s["nucleus"]) in cell_at}
        for s in segments:
            first_cell = cell_at[(s["first"], s["nucleus"])]
            parent = None
            if first_cell.prev_index is not None and first_cell.prev_nucleus != first_cell.nucleus:
                parent = segment_of[(first_cell.prev_index, first_cell.prev_nucleus)]
            s["parent"] = parent
        children = {s["id"]: 0 for s in segments}
        for s in segments:
            if s["parent"] is not None:
                children[s["parent"]["id"]] += 1
        fov_gap = gap_index if fov == gap_fov else None
        for s in segments:
            if s["first"] == 0:
                begin = "first_frame"
            elif s["parent"] is not None:
                begin = "born"
            elif fov_gap is not None and s["first"] - 1 == fov_gap:
                begin = "after_gap"
            else:
                begin = "appeared"
            last_cell = cell_at[(s["last"], s["nucleus"])]
            drift_col = 0 if fov == fov_order[0] else -s["last"]
            if children[s["id"]] >= 2:
                end = "divided"
            elif s["last"] == n_timepoints - 1:
                end = "present_at_end"
            elif fov_gap is not None and s["last"] + 1 == fov_gap:
                end = "before_gap"
            elif _left_the_field(last_cell, drift_col, per_field_shape=BLOCK * (max(c.copy for c in cells) + 1)):
                end = "left_field"
            else:
                end = "lost"
            start[s["id"]], fate[s["id"]] = begin, end
            cycle[s["id"]] = s["last"] - s["first"] + 1 if begin == "born" and end == "divided" else None
            n_born += begin == "born"
            n_complete += begin == "born" and end == "divided"
        if volume is not None:
            _volume_answers(fov, cells, cell_at, segments, volume, pixel_size_um, volume_cells, volume_tracks)
        track_ids[fov] = {}
        for s in segments:
            if s["nucleus"] <= LAST_NUCLEUS:  # copy 0
                track_ids[fov].setdefault(s["nucleus"], ())
                track_ids[fov][s["nucleus"]] += (s["id"],)

        def root(s):
            while s["parent"] is not None:
                s = s["parent"]
            return s

        two = next(s for s in segments if s["nucleus"] == 2)
        lineage[fov] = tuple(sorted(s["id"] for s in segments if root(s)["id"] == root(two)["id"]))
    answers = {} if volume is None else {"volume": {
        "depth": volume.depth,
        "plane_indices": volume.plane_indices,
        "um_per_px": pixel_size_um,
        "um_per_plane_index": volume.z_step_um,
        "distances_3d": pixel_size_um is not None and volume.z_step_um is not None,
        "cells": volume_cells,
        "tracks": volume_tracks,
    }}
    return (
        {
            **answers,
            "track_ids": track_ids,
            "lineage_of_track_2": lineage,
            "start": start,
            "fate": fate,
            "cycle_frames": cycle,
            "n_tracks": next_id - first_track_id,
            "n_born": n_born,
            "n_complete": n_complete,
        },
        next_id,
    )


def _planes_text(first: float, last: float) -> str:
    """The Planes column's words for the acquisition indices *first* to *last*, which are voxel means and so may be
    fractional. Each is rounded half up (``floor(x + 0.5)``) to the plane it lies on, and a plane number is its index plus
    one (written here by the rule, not imported)."""
    first_number, last_number = math.floor(first + 0.5) + 1, math.floor(last + 0.5) + 1
    return f"{first_number}" if first_number == last_number else f"{first_number} to {last_number}"


def _z_index_of(cell: _Cell, volume: _Volume) -> float:
    """A cell's ``z_index`` by the script alone: the mean acquisition index over the box's stack positions."""
    z = _zpos(cell.n, cell.index)
    held = volume.plane_indices[z - Z_HALF : z + Z_HALF + 1]
    return sum(held) / len(held)


def _volume_answers(fov, cells, cell_at, segments, volume, pixel_size_um, volume_cells, volume_tracks) -> None:
    """Each cell's ``z_index`` and ``step_um`` and each track's planes, ``path_um`` and ``net_um``, by plain arithmetic.

    ``z_index`` is the mean over the cell's voxels of their acquisition index: the box is ``Z_HALF`` positions each side of
    its centre, every position holding the same 25 voxels, so it is the mean of ``plane_indices`` over those positions (the
    same as the centre position's index on an even cut, and a fraction on an uneven one). A step is the distance to the cell's
    predecessor (a daughter's first step runs from its mother): in micrometres through ``pixel_size_um`` (rows and
    columns) and ``volume.z_step_um`` (acquisition indices); with no Z step only the rows and columns count (the
    distance stays in XY), and with no pixel size there is no micrometre distance, so ``None``. A track's path is
    the sum of the steps of its cells after the first.
    """
    def z_of(cell) -> float:
        return _z_index_of(cell, volume)

    def distance(a, b) -> float | None:
        if pixel_size_um is None:
            return None
        dy, dx = (a.row - b.row) * pixel_size_um, (a.col - b.col) * pixel_size_um
        dz = 0.0 if volume.z_step_um is None else (z_of(a) - z_of(b)) * volume.z_step_um
        return math.sqrt(dy * dy + dx * dx + dz * dz)

    for cell in cells:
        before = None if cell.prev_index is None else cell_at[(cell.prev_index, cell.prev_nucleus)]
        volume_cells[(fov, cell.index, cell.nucleus)] = {
            "z_index": z_of(cell),
            "step_um": None if before is None else distance(cell, before),
        }
    for s in segments:
        run = [cell_at[(i, s["nucleus"])] for i in range(s["first"], s["last"] + 1)]
        steps = [volume_cells[(fov, c.index, c.nucleus)]["step_um"] for c in run[1:]]
        low, high = min(z_of(c) for c in run), max(z_of(c) for c in run)
        volume_tracks[s["id"]] = {
            "fov": fov,
            "z_index_range": (low, high),
            "planes": _planes_text(low, high),
            "path_um": None if pixel_size_um is None else sum(steps),
            "net_um": distance(run[-1], run[0]),
        }


def _left_the_field(cell: _Cell, drift_col: int, *, per_field_shape: int) -> bool:
    """Whether the cell's raw centre is strictly within the edge margin of a (64, per_field_shape) frame."""
    m = tt.EDGE_MARGIN_PX
    raw_row, raw_col = cell.row, cell.col - drift_col
    return raw_row < m or raw_col < m or raw_row > BLOCK - 1 - m or raw_col > per_field_shape - 1 - m


def _write_out_zip(path: Path, well: str, fovs: list[str], per_field: dict[str, list[_Cell]], tokens: list[str],
                   copies: int, with_images: bool, altered: bool, whole: dict[str, list[_Cell]],
                   volume: _Volume | None = None) -> None:
    """The well's output archive. *altered* rewrites the first label of every field with a different byte."""
    shape = (BLOCK, BLOCK * copies)
    with zipfile.ZipFile(path, "w") as zout:
        for position, fov in enumerate(fovs):
            cells = per_field[fov]
            present = sorted({c.index for c in cells})
            for i in range(len(tokens)):
                drift_col = 0 if position == 0 else -i
                # the drift is [0, -i]: raw = corrected - drift = corrected + i
                label = _frame(shape, cells, i, drift_col, lambda c: c.nucleus, volume)
                if i in present:
                    if altered and i == present[0]:
                        label[(BLOCK - 1, 0) if volume is None else (0, BLOCK - 1, 0)] = 99
                    stem = f"exp_DAPI_{well}_{fov}_{tokens[i]}"
                    zout.writestr(stem + "_labels.tif", _encode(label, volume))
                if with_images:
                    # a failed segmentation still has cells in the image: the gap's image shows the script's nuclei
                    image = _raw_image(_frame(shape, whole[fov], i, drift_col, lambda c: 1, volume), i, volume)
                    for channel in ("DAPI", "GFP"):
                        zout.writestr(f"exp_{channel}_{well}_{fov}_{tokens[i]}_tophat.tif", _encode(image, volume))


def _write_in_zip(path: Path, well: str, fovs: list[str], whole: dict[str, list[_Cell]], tokens: list[str],
                  copies: int, volume: _Volume | None = None) -> None:
    shape = (BLOCK, BLOCK * copies)
    with zipfile.ZipFile(path, "w") as zin:
        for position, fov in enumerate(fovs):
            for i in range(len(tokens)):
                drift_col = 0 if position == 0 else -i
                image = _raw_image(_frame(shape, whole[fov], i, drift_col, lambda c: 1, volume), i, volume)
                for channel in ("DAPI", "GFP"):
                    zin.writestr(f"exp_{channel}_{well}_{fov}_{tokens[i]}.tif", _encode(image, volume))


def _volume_of(depth, z_step_um, plane_indices) -> _Volume | None:
    """The variant's settings, checked; ``None`` for the 2-D dataset (and a refusal of Z settings without a depth)."""
    if depth is None:
        if z_step_um is not None or plane_indices is not None:
            raise ValueError("z_step_um and plane_indices describe a volume: give depth= with them")
        return None
    if not isinstance(depth, int) or depth < MIN_DEPTH:
        raise ValueError(f"depth must be an integer of at least {MIN_DEPTH}, which the script's boxes need, not {depth!r}")
    indices = tuple(range(depth)) if plane_indices is None else tuple(int(i) for i in plane_indices)
    if len(indices) != depth or any(i < 0 for i in indices) or any(a >= b for a, b in zip(indices, indices[1:])):
        raise ValueError(f"plane_indices must be {depth} ascending non-negative indices, not {tuple(plane_indices)!r}")
    if z_step_um is not None and not z_step_um > 0:
        raise ValueError(f"z_step_um must be positive, not {z_step_um!r}")
    stored = None
    if z_step_um is not None:
        gaps = {b - a for a, b in zip(indices, indices[1:])}
        stored = float(z_step_um) * gaps.pop() if len(gaps) == 1 else None
    return _Volume(depth=depth, plane_indices=indices, z_step_um=z_step_um, stored_step_um=stored)


def _record_volume(stamp: dict, volume: _Volume) -> None:
    """One timepoint's Z keys as the converters write them for a kept stack (``record_plane_cut``'s rule)."""
    from util.acquisition_record import record_plane_cut

    cut = volume.plane_indices != tuple(range(volume.depth))
    stamp["z_import"] = "kept"
    stamp["z_planes"] = volume.plane_indices[-1] + 1  # the acquired depth: at least as deep as the last kept index
    stamp["z_step_um"] = volume.z_step_um
    stamp["z_step_acquired_um"] = volume.z_step_um
    record_plane_cut(stamp, list(volume.plane_indices) if cut else None, z_import="kept")


def build_tracked_dataset(
    dest: Path,
    *,
    wells=("A01", "A02", "B01"),
    fovs=("001", "002"),
    n_timepoints: int = 12,
    gap_fov: str | None = "002",
    gap_index: int = 6,
    copies: dict[str, int] | None = None,
    stale=(),
    untracked=(),
    failed=(),
    with_images: bool = False,
    pixel_size_um: float | None = None,
    edits: dict[str, list[dict]] | None = None,
    depth: int | None = None,
    z_step_um: float | None = None,
    plane_indices=None,
) -> TrackedDataset:
    """Write the tracked dataset under *dest* and return it. See the module docstring and rows J13 and K11."""
    if not 1 <= n_timepoints <= MAX_TIMEPOINTS:
        raise ValueError(
            f"n_timepoints must be from 1 to {MAX_TIMEPOINTS}, the length of the script, not {n_timepoints}"
        )
    volume = _volume_of(depth, z_step_um, plane_indices)
    dest = Path(dest)
    wells, fovs = tuple(wells), tuple(fovs)
    copies = {"A02": 10} if copies is None else dict(copies)
    tokens = [timepoint_token(i) for i in range(n_timepoints)]
    in_dir, out_dir = dest / "in", dest / "out"
    in_dir.mkdir(parents=True)
    out_dir.mkdir()
    tracks_dir = out_dir / tt.TRACKS_DIR

    info = {
        "schema": SCHEMA, "separator": SEPARATOR, "schema_fields": SCHEMA.split(":"),
        "well_index": 2, "channel_index": 1, "fov_index": 3, "tp_index": 4,
        "nuclear_token": NUCLEAR_TOKEN, "fluor_tokens": list(FLUOR_TOKENS),
        "available_timepoints": list(tokens), "available_fovs": list(fovs),
    }
    if volume is not None:
        # the ``z`` block a whole-volume run writes (``pipeline.zstack_record.z_block_for_run``): the stacks it measured whole, the
        # planes the files hold, the acquisition index of each, and the acquired spacing
        from pipeline.zstack_record import z_block_for_run

        info["z"] = z_block_for_run({"z_handling": "volume", "outputs": "stacks", "pixel_size_um": pixel_size_um},
                                    planes_total=volume.depth, z_step_um=volume.z_step_um,
                                    plane_kept=list(volume.plane_indices))
    (out_dir / "pipeline_info.json").write_text(json.dumps(info))

    expected: dict[str, dict] = {}
    for position, well in enumerate(wells):
        k = copies.get(well, 1)
        per_field = {fov: _cells_of_field(fov, k, gap_fov, gap_index, n_timepoints) for fov in fovs}
        whole = {fov: _cells_of_field(fov, k, None, gap_index, n_timepoints) for fov in fovs}
        base = _gfp_base(position)

        if with_images:
            _write_in_zip(in_dir / f"{well}.zip", well, list(fovs), whole, tokens, k, volume)
        out_zip = out_dir / f"{well}_out.zip"
        _write_out_zip(out_zip, well, list(fovs), per_field, tokens, k, with_images, False, whole, volume)

        rows = []
        for field_position, fov in enumerate(fovs):
            for cell in sorted(per_field[fov], key=lambda c: (c.index, c.nucleus)):
                drift_col = 0 if field_position == 0 else -cell.index
                rows.append({
                    "filename": f"exp_DAPI_{well}_{fov}_{tokens[cell.index]}.tif", "experiment": "exp",
                    "channel": NUCLEAR_TOKEN, "well": well, "fov": fov, "timepoint": tokens[cell.index],
                    "timepoint_hours": parse_hours(tokens[cell.index]), "nucleus_id": cell.nucleus,
                    "area_px": (2 * HALF + 1) ** 2,
                    "gfp_mean_intensity": float(base + 10 * cell.index + cell.n),
                    "dapi_mean_intensity": 50.0,
                    "shape_centroid_row": cell.row, "shape_centroid_col": cell.col - drift_col,
                    "shape_circularity": CIRCULARITY,
                })
        with (out_dir / f"measurements_{well}.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

        if well in untracked:
            continue
        digests = tt.field_digests(out_zip, schema=SCHEMA, sep=SEPARATOR)
        fields: dict[str, dict] = {}
        link_rows = []
        centroids = []
        for field_position, fov in enumerate(fovs):
            cells = per_field[fov]
            listed = [tokens[i] for i in range(n_timepoints) if _present(fov, i, gap_fov, gap_index)]
            if well in failed:
                fields[fov] = tt.untracked_field("failed", "out of memory", timepoints=listed,
                                                 labels_digest=digests[fov])
                continue
            named = {(c.prev_index, c.prev_nucleus) for c in cells if c.prev_index is not None}
            n_unlinked = sum(1 for c in cells if c.prev_index is None and (c.index, c.nucleus) not in named)
            fields[fov] = {
                "status": "tracked", "reason": None, "timepoints": listed,
                "gaps": [t for t in tokens if t not in listed],
                "shape_px": [BLOCK, BLOCK * k],
                "drift": {tokens[i]: [0, 0 if field_position == 0 else -i]
                          for i in range(n_timepoints) if tokens[i] in listed},
                "drift_not_estimated": [], "tiling": None,
                "n_cells": len(cells), "n_unlinked": n_unlinked,
                "n_two_parent_conflicts": 0, "n_divisions_dropped": 0, "n_cells_shifted_out": 0,
                "labels_digest": digests[fov], "z_planes": 1 if volume is None else volume.depth,
                "plane_index_by_timepoint": None,
                "shape_vox": None if volume is None else [volume.depth, BLOCK, BLOCK * k],
            }
            for c in cells:
                link_rows.append((fov, tokens[c.index], c.nucleus,
                                  None if c.prev_index is None else tokens[c.prev_index], c.prev_nucleus))
                drift_col = 0 if field_position == 0 else -c.index
                centroids.append((fov, tokens[c.index], c.nucleus, c.row, c.col - drift_col,
                                  None if volume is None else _z_index_of(c, volume)))

        links = pd.DataFrame(
            {
                "fov": pd.array([r[0] for r in link_rows], dtype="string"),
                "timepoint": pd.array([r[1] for r in link_rows], dtype="string"),
                "nucleus_id": pd.array([r[2] for r in link_rows], dtype="Int64"),
                "prev_timepoint": pd.array([r[3] for r in link_rows], dtype="string"),
                "prev_nucleus_id": pd.array([r[4] for r in link_rows], dtype="Int64"),
            }
        )
        raw = pd.DataFrame(
            {
                "fov": pd.array([r[0] for r in centroids], dtype="string"),
                "timepoint": pd.array([r[1] for r in centroids], dtype="string"),
                "nucleus_id": pd.array([r[2] for r in centroids], dtype="Int64"),
                "row": [r[3] for r in centroids],
                "col": [r[4] for r in centroids],
                **({} if volume is None else {"z": [r[5] for r in centroids]}),
            }
        )
        if well in failed:
            links = links.assign(corrected_row_px=pd.Series([], dtype="float64"),
                                 corrected_col_px=pd.Series([], dtype="float64"))
        else:
            links = tt.add_positions(links, raw, {f: e["drift"] for f, e in fields.items()})
        derived = tt.derive_track_columns(
            links, tokens, field_timepoints={f: e["timepoints"] for f, e in fields.items()}
        )
        table = tt.track_table(derived, well_timepoints=tokens, fields=fields)
        record = tt.build_record(
            well=well, well_timepoints=tokens,
            provenance={
                "mode": "greedy", "model": "fixture", "weights_hash": "0" * 20, "trackastra_version": "0",
                "drift_correction": True, "division_filter": True, "frame_interval_min": 30,
                "nuclear_token": NUCLEAR_TOKEN,
                "z": {"handling": None if volume is None else "volume", "plane_index": None, "range_index": None,
                      "step_every": 1, "phase_plane": False},
            },
            parameters={
                "edge_margin_px": tt.EDGE_MARGIN_PX, "tile_max_cells": tt.TILE_MAX_CELLS,
                "node_id_base": tt.NODE_ID_BASE, "drift_sign": "corrected = raw + drift", "drift_axes": ["y", "x"],
                "filename_schema": SCHEMA, "filename_sep": SEPARATOR,
                # what the step reads from the acquisition record: the pixel size, and for a volume the micrometres
                # between two original plane indices (the acquired spacing, which the fixture is handed as it is)
                "um_per_px": pixel_size_um,
                "um_per_plane_index": None if volume is None else volume.z_step_um,
                "distances_3d_reason": (
                    "3-D distances need the Z step, which is not recorded."
                    if volume is not None and volume.z_step_um is None else None
                ),
            },
            fields=fields,
        )
        tt.write_well_tracks(tracks_dir, well, derived, table, record)

        if well in stale:
            # One label of every field is rewritten with other bytes after the tracks were written.
            _write_out_zip(out_zip, well, list(fovs), per_field, tokens, k, with_images, True, whole, volume)

        if well not in failed:
            first_id = 1
            expected_well, _ = _expected_for(well, per_field, list(fovs), n_timepoints, gap_fov, gap_index, first_id,
                                             volume, pixel_size_um)
            expected[well] = expected_well

    if pixel_size_um is not None or volume is not None:
        payload = new_record()
        for token in tokens:
            stamp = new_timepoint()
            if pixel_size_um is not None:
                stamp["pixel_size_um"] = {"x": float(pixel_size_um), "y": float(pixel_size_um)}
            if volume is not None:
                _record_volume(stamp, volume)
            payload["timepoints"][token] = stamp
            # a tile for every well, field and timepoint the dataset holds (the gap's raw image included), so the
            # record agrees with the archives; positions are nullable and unknown here
            for well in wells:
                for fov in fovs:
                    payload["tiles"].append({
                        "well": well, "field": fov, "timepoint": token, "mosaic_xy_px": None, "stage_xy_um": None,
                    })
        write_record(dest, payload)

    for well, operations in (edits or {}).items():
        tracks_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(tt.edits_path(tracks_dir, well), {"format_version": 1, "ops": [dict(o) for o in operations]})

    return TrackedDataset(
        root=dest, out_dir=out_dir, in_dir=in_dir, wells=wells, timepoints=tuple(tokens), expected=expected
    )
