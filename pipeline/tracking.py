"""The tracking step: read a well's label and raw stacks, correct drift, tile, link, write the tracks.

This module is Qt-free and imports the standard library, numpy, pandas, :mod:`pipeline.track_tables` and a few first-party
helpers (:mod:`pipeline.incremental_keys` and ``util``'s ``image_exts``, ``json_write``, ``safe_delete``, ``schema``,
``timepoint`` and ``zip_write``) at module scope. ``tifffile``, ``skimage``, ``torch``, ``trackastra``, ``networkx`` and ``geff`` are imported inside the functions
that use them, so the module can be imported (and most of it tested) without any of them. It never imports
``process_microscopy``: it runs in another process, in another environment, so nothing can be passed in; the one
helper it needs from there, the nuclear-filename classifier, lives in :mod:`util.schema`.

This part of the module is the reading half: which frames a well has, and the stacks of one field.

* :func:`well_timepoints` and :func:`list_well_frames` read **names only** from the two archives of a well.
* :func:`read_field_stacks` reads the pixels of one field, never from a sibling folder, and refuses a field whose
  arrays alone would not fit in memory, with both sizes in the message.

The tiling half: :func:`cell_centroids` is the one centroid function, :func:`plan_tiles` chooses a grid of
overlapping windows for a field too dense to link whole, :func:`tile_labels` cuts one window, and :func:`stitch`
joins the tiles' edge tables by the rule that a link is kept from the tile owning its earlier cell.

The linking half: :func:`link_stack` is the one function that imports Trackastra and Torch to link, :func:`graph_to_edges`
turns the graph it returns into an edge table (by each node's ``time`` and ``label``, never by node id), and
:func:`edges_to_links` gives every cell the masks hold a row, linked or not.

The weights half: Trackastra's model weights live in one folder per host, the weights root, each model in the
sub-folder named after it. :func:`weights_path` only looks, so a compute node with no weights fails before it opens
a socket; :func:`fetch_weights` is the one function that may download, and Bootstrap runs it on the login node. It
loads each complete model once, and fetches into a staging folder beside the models, so a download that is cut short
never leaves a model's folder that reads as complete. It records each file's size beside the model, and a file of
another size makes the model one that is not there.

The command half: :func:`track_field` links one field, :func:`track_well` does a well (skipping each field whose
recorded tracks are still what this run would make, :func:`pipeline.track_tables.field_is_current`) and writes its
files, and :func:`main` is ``python -m pipeline.tracking``. Standard output is the progress channel: it carries
:data:`PROGRESS_FIELD` and :data:`PROGRESS_DONE` lines and nothing else, so whatever Trackastra prints is moved to
standard error around the call into it (:func:`linked`).
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import hashlib
import importlib.metadata
import io
import json
import logging
import os
import socket
import sys
import tempfile
import traceback
import warnings
import zipfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline import track_tables as tt
from pipeline.incremental_keys import fov_tp_from_name
from util.aw_safe import swallow, swallowed
from util.image_exts import is_run_input_member
from util.json_write import write_json_atomic
from util.safe_delete import safe_rmtree
from util.schema import channel_slot, is_nuclear_filename, parse_schema
from util.timepoint import parse_hours, sort_key as timepoint_sort_key
from util.zip_write import atomic_zip


#: Where a host keeps Trackastra's weights, one sub-folder per model; ``download_dir`` is this folder itself.
WEIGHTS_DIR = "~/.allwell-models/trackastra"
#: The variable that moves the weights root, for a host whose home folder is not where the weights should sit.
WEIGHTS_ENV = "ALLWELL_TRACK_WEIGHTS"
from util.track_models import (  # noqa: F401  (re-exported: the models' names are this module's too)
    MODEL_LABELS, MODELS, VOLUME_MODEL, VOLUME_MODELS, model_for_volume, place_name, setup_hint, volume_model_note,
)


class TrackingUnavailable(RuntimeError):
    """Tracking cannot run on this host: its weights (or its packages) are not there."""


class FieldSkipped(Exception):
    """A field that cannot be tracked for a reason that is not a fault; the message becomes its ``reason``."""


@dataclass(frozen=True)
class WellFrames:
    """What a well's two archives hold, by name.

    ``timepoints`` is the well's ordered list (the union over both archives), ``labels`` the label images per
    field, and ``raw`` maps the base name of each nuclear image of the input archive to its member name.
    """

    timepoints: tuple[str, ...]
    labels: dict[str, list[tt.LabelFrame]]
    raw: dict[str, str]


@dataclass
class FieldStacks:
    """One field's frames as arrays: ``labels`` ``int32`` and ``images``, both ``(T, Y, X)`` in a 2-D run and
    ``(T, Z, Y, X)`` in a whole-volume run (``z_handling`` ``volume``), where ``Z`` is the label stack's depth and
    ``z_plane_indices`` names the **acquisition** index of each ``Z`` position (the raw planes in ``images`` are the
    ones at those indices, paired by index and never by position). ``shape_px`` is ``(Y, X)`` in both.

    The reading half, the drift half (:func:`correct_stacks`, and :func:`track_field` up to the linking) and the
    centroids know the volume shape (a volume's ``plane_indices`` are all ``None``, so
    :func:`_plane_index_by_timepoint` reads ``None`` from it); :func:`_link_runs` cuts volume-shaped crops (every
    plane of the tile's window) and :func:`link_stack` links them with a model of :data:`VOLUME_MODELS`.

    ``plane_indices`` has one entry per frame: the 0-based plane of the raw member the frame *is* (page 0 of a stack
    read with no Z handling, or the plane ``plane``, ``best_focus`` or a phase channel's own best plane took), and
    ``None`` for a projection, for a 2-D member and for every frame of a volume. ``z_planes`` is the depth of the
    deepest raw member of the field (1 for 2-D input), whatever the handling, a whole-volume run included (the label
    stack's depth is the length of ``z_plane_indices``).
    """

    fov: str
    timepoints: tuple[str, ...]
    labels: np.ndarray
    images: np.ndarray
    shape_px: tuple[int, int]
    plane_indices: tuple[int | None, ...] = ()
    z_planes: int = 1
    z_plane_indices: tuple[int, ...] | None = None
    #: ``labels`` and ``images`` are ``np.memmap`` files on the node's local disk (:class:`FieldScratch`) because the
    #: field is above the in-memory limit: only one frame is resident while they are read, and the linker is given
    #: tiles sliced from them (:func:`track_field`).
    streamed: bool = False

    @property
    def is_volume(self) -> bool:
        """Whether the arrays carry a Z axis, ``(T, Z, Y, X)``."""
        return self.labels.ndim == 4


def _schema_fields(schema: str | Sequence[str]) -> list[str]:
    """The schema as the list of field names, whichever form the caller holds."""
    return parse_schema(schema) if isinstance(schema, str) else [str(f) for f in schema]


def _open_archive(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as err:
        raise tt.TrackFormatError(f"{Path(path).name} cannot be opened as an archive: {err}") from err


def _nuclear_members(in_zip: Path, *, schema: str | Sequence[str], sep: str, nuclear_token: str) -> dict[str, str]:
    """Base name to member name for each nuclear image of the input archive, the first occurrence winning.

    A member counts when it is a run input at all (no directory entry, dot-file, AppleDouble twin or
    ``__MACOSX/`` member) and its channel slot names the nuclear token; members may sit in sub-folders and are
    judged by base name, as ``find_image_groups_in_zip`` does.
    """
    fields = _schema_fields(schema)
    slot = channel_slot(fields)
    found: dict[str, str] = {}
    with _open_archive(in_zip) as archive:
        names = [info.filename for info in archive.infolist()]
    for name in names:
        if not is_run_input_member(name):
            continue
        base = name.rsplit("/", 1)[-1]
        if base in found:
            continue
        if is_nuclear_filename(base, Path(base).stem, nuclear_token, slot, sep) and _parses(
            Path(base).stem, fields, sep
        ):
            found[base] = name
    return found


def _parses(stem: str, fields: list[str], sep: str) -> bool:
    """Whether a name has a non-empty token in every well, field and timepoint slot the schema declares.

    A member that does not is not an image of the plate (``notes_DAPI_thing.tif``): it contributes no timepoint,
    no field and no gap, as the pipeline's grouping ignores it. A slot the schema does not declare is not asked
    for, so a plate with no timepoint in its names still reads as one timepoint, ``""``.
    """
    parts = stem.split(sep)
    for slot in ("well", "fov", "timepoint"):
        if slot in fields:
            at = fields.index(slot)
            if at >= len(parts) or not parts[at]:
                return False
    return True


def _plate_labels(out_zip: Path, *, schema: str | Sequence[str], sep: str) -> dict[str, list[tt.LabelFrame]]:
    """The label images whose names parse under the schema, per field."""
    fields = _schema_fields(schema)
    kept: dict[str, list[tt.LabelFrame]] = {}
    for fov, frames in tt.label_frames(out_zip, schema=schema, sep=sep).items():
        good = [
            f for f in frames
            if _parses(Path(f.member).stem[: -len(tt._LABELS_SUFFIX)], fields, sep)
        ]
        if good:
            kept[fov] = good
    return kept


def _order(tokens: set[str]) -> list[str]:
    return sorted(tokens, key=timepoint_sort_key)


def well_timepoints(
    in_zip: Path, out_zip: Path, *, schema: str | Sequence[str], sep: str, nuclear_token: str
) -> list[str]:
    """The well's ordered timepoints: the union of the nuclear images' and of the label images'.

    Ordered with :func:`util.timepoint.sort_key`, the order the pipeline lists timepoints in; a token's
    position is its zero-based timepoint index. It is computed from the two archives and not read from
    ``pipeline_info.json``, which describes the input folder a run was handed and in a batched run that is one
    batch. A timepoint with a raw image and no label image in a field is a gap in that field, so a timepoint
    whose segmentation failed in every field is still in the list.
    """
    raw = _nuclear_members(in_zip, schema=schema, sep=sep, nuclear_token=nuclear_token)
    labels = _plate_labels(out_zip, schema=schema, sep=sep)
    return _well_timepoints_of(raw, labels, schema=schema, sep=sep)


def _well_timepoints_of(
    raw: dict[str, str], labels: dict[str, list[tt.LabelFrame]], *, schema: str | Sequence[str], sep: str
) -> list[str]:
    """The union of the raw and label timepoints, refusing two spellings of one timepoint.

    ``T05`` and ``T5`` are one index to :func:`util.timepoint.parse_hours` and two tokens to everything that
    keys on the token, so a well holding both would silently get two timepoints one frame apart. It raises
    :class:`TrackFormatError` naming a member of each instead.
    """
    where: dict[str, str] = {}
    for base, member in raw.items():
        where.setdefault(fov_tp_from_name(base, schema=schema, sep=sep)[1], member)
    for frames in labels.values():
        for f in frames:
            where.setdefault(f.timepoint, f.member)
    by_hours: dict[float, str] = {}
    for token in sorted(where, key=timepoint_sort_key):
        hours = parse_hours(token)
        if hours is None:
            continue
        if hours in by_hours:
            other = by_hours[hours]
            raise tt.TrackFormatError(
                f"timepoints {other!r} (in {where[other]}) and {token!r} (in {where[token]}) are the same "
                "time spelled two ways"
            )
        by_hours[hours] = token
    return _order(set(where))


def list_well_frames(
    in_zip: Path, out_zip: Path, *, schema: str | Sequence[str], sep: str, nuclear_token: str
) -> WellFrames:
    """Name the well's frames: its timepoints, its label images per field and its nuclear images. Reads names only."""
    raw = _nuclear_members(in_zip, schema=schema, sep=sep, nuclear_token=nuclear_token)
    labels = _plate_labels(out_zip, schema=schema, sep=sep)
    timepoints = _well_timepoints_of(raw, labels, schema=schema, sep=sep)
    return WellFrames(timepoints=tuple(timepoints), labels=labels, raw=raw)


def _well_index(well: Sequence[str]) -> dict[str, int]:
    return {token: position for position, token in enumerate(well)}


def field_gaps(field_timepoints: Sequence[str], well_timepoints: Sequence[str]) -> list[str]:
    """Every timepoint of the well the field lacks, in the well's order (the record's ``gaps``)."""
    present = set(field_timepoints)
    return [token for token in well_timepoints if token not in present]


def split_at_gaps(field_timepoints: Sequence[str], well_timepoints: Sequence[str]) -> list[list[str]]:
    """The field's timepoints cut into runs of consecutive well indices.

    Each run is linked on its own and no link is made between runs, so a track never jumps a missing frame. A
    run of one timepoint is not linked and gives tracks of one cell. A timepoint the well does not list raises
    :class:`ValueError` naming it: the well's list is the union over the field's frames, so one that is missing
    means the two were read from different archives.
    """
    index = _well_index(well_timepoints)
    unknown = [token for token in field_timepoints if token not in index]
    if unknown:
        raise ValueError(f"timepoint {unknown[0]!r} of the field is not one of the well's timepoints")
    runs: list[list[str]] = []
    previous = None
    for token in sorted(set(field_timepoints), key=index.__getitem__):
        if previous is None or index[token] != previous + 1:
            runs.append([])
        runs[-1].append(token)
        previous = index[token]
    return runs


def apply_shift(a: np.ndarray, d_row: int, d_col: int) -> np.ndarray:
    """A new array of the same shape and dtype with the content moved by ``(d_row, d_col)``.

    Zeros fill what nothing moved into, and what moves past the edge is dropped. Integer slicing only, no
    interpolation, so every label value that survives is unchanged.
    """
    d_row, d_col = int(d_row), int(d_col)
    out = np.zeros_like(a)
    rows, cols = a.shape[-2:]
    if abs(d_row) >= rows or abs(d_col) >= cols:
        return out
    src_r = slice(max(0, -d_row), rows - max(0, d_row))
    dst_r = slice(max(0, d_row), rows - max(0, -d_row))
    src_c = slice(max(0, -d_col), cols - max(0, d_col))
    dst_c = slice(max(0, d_col), cols - max(0, -d_col))
    out[..., dst_r, dst_c] = a[..., src_r, src_c]
    return out


# The frame gaps over which the drift is measured, and so how many frames' transforms are held at once: the
# largest lag plus the frame being measured.
DRIFT_LAGS = (1, 2, 4, 8, 16, 32)
DRIFT_WINDOW = max(DRIFT_LAGS) + 1
DRIFT_UPSAMPLE = 20
DRIFT_DECIMALS = 3
DRIFT_REWEIGHT_PASSES = 3
# A measurement whose residual is at most this many pixels keeps full weight; a larger one is weighted
# ``1 / residual``.
DRIFT_FULL_WEIGHT_PX = 1.0
# ``phase_cross_correlation``'s normalised error is about 0.25 between two views of the same cells, 0.4 to 0.65
# with per-cell jitter of 1 to 3 px or a third of the cells replaced, and 0.98 between unrelated fields. A frame
# every one of whose measurements has an error above this shares (almost) no cells with the frames it was measured
# against, and its drift is not estimated. Residuals cannot tell: an unrelated frame's measurements all agree with
# one another, because its neighbours are copies of one another, so the fit absorbs them.
DRIFT_UNRELATED_ERROR = 0.9


def _frame_transform(mask: np.ndarray) -> np.ndarray:
    """A mask's Fourier transform, computed once per frame and reused by every lag that measures against it.

    ``complex64``: the window holds 33 of them, and at 1024 x 1024 that is half of what ``complex128`` takes.
    """
    from scipy import fft

    return fft.fft2(mask.astype(np.float32))


def _solve_drift(pairs: list[tuple[int, int]], shifts: np.ndarray, n: int) -> np.ndarray:
    """``d[1..n-1]`` (``d[0]`` is zero) from the measurements ``shifts[i] = d[a] - d[b]`` for ``pairs[i] = (a, b)``.

    A least-squares solve, then :data:`DRIFT_REWEIGHT_PASSES` passes that give each measurement the weight 1 when
    its residual is at most :data:`DRIFT_FULL_WEIGHT_PX` and ``1 / residual`` otherwise, so a lag whose two frames
    share few cells (a jump, a field of other cells) cannot drag the frames between them.

    Each solve is of the normal equations ``A^T W A x = A^T W s``, ``W`` the squared row weights. That matrix is
    symmetric and banded, its bandwidth the largest lag, so it is stored as its lower band and solved with
    ``scipy.linalg.solveh_banded`` for both axes at once: linear in the number of frames, where the dense
    least-squares solve took a minute and 400 MB for 2,000 frames.
    """
    from scipy.linalg import solveh_banded

    later = np.array([p[0] for p in pairs], dtype=np.int64)
    earlier = np.array([p[1] for p in pairs], dtype=np.int64)
    has_earlier = earlier > 0
    band = int((later - earlier)[has_earlier].max()) if has_earlier.any() else 0
    weight = np.ones(len(pairs))
    for _ in range(DRIFT_REWEIGHT_PASSES + 1):
        w2 = weight**2
        lower = np.zeros((band + 1, n - 1))
        np.add.at(lower[0], later - 1, w2)
        np.add.at(lower[0], earlier[has_earlier] - 1, w2[has_earlier])
        np.add.at(lower, ((later - earlier)[has_earlier], earlier[has_earlier] - 1), -w2[has_earlier])
        rhs = np.zeros((n - 1, 2))
        np.add.at(rhs, later - 1, w2[:, None] * shifts)
        np.add.at(rhs, earlier[has_earlier] - 1, -w2[has_earlier, None] * shifts[has_earlier])
        solution = solveh_banded(lower, rhs, lower=True)
        residual = _residuals(solution, later, earlier, shifts)
        weight = np.where(residual > DRIFT_FULL_WEIGHT_PX, 1.0 / np.maximum(residual, 1e-9), 1.0)
    return solution


def _residuals(solution: np.ndarray, later: np.ndarray, earlier: np.ndarray, shifts: np.ndarray) -> np.ndarray:
    padded = np.vstack([np.zeros((1, 2)), solution])
    return np.linalg.norm(padded[later] - padded[earlier] - shifts, axis=1)


def estimate_drift(labels: np.ndarray) -> tuple[np.ndarray, list[int]]:
    """The field's cumulative whole-frame drift, estimated from the binary masks, never from the image.

    *labels* is the field's ``(T, Y, X)`` stack over **all** its timepoints in order, gaps ignored, so one field
    has one coordinate system and a correction that links across a gap measures a real distance. Returns
    ``drift``, ``(T, 2)`` ``float64`` rounded to three decimals, and the frame indices whose shift was not
    estimated.

    ``drift[t]`` is the cumulative ``(row, col)`` shift that registers frame *t* onto the first frame that holds
    a cell: the content of frame *t* is moved by ``+drift[t]`` to line up with it, so a corrected position is the
    raw position plus ``drift[t]``. It is a number, not a whole pixel; the label and image stacks are shifted by
    the rounded value (:func:`correct_stacks`), the recorded positions by the number.

    Only frames that hold a cell are measured, in order, ``k = 0 .. n-1``; the first is the origin, drift
    ``(0, 0)``. Each frame is registered against the frames ``k - L`` for ``L`` in :data:`DRIFT_LAGS`
    (``skimage.registration.phase_cross_correlation`` at ``upsample_factor=20``, ``normalization=None``, on the
    Fourier transforms of the masks, each computed once), which gives ``s(k, L) = d[k] - d[k - L]``, and the
    drifts are the reweighted least-squares solution of all of them (:func:`_solve_drift`). A single previous
    frame cannot do it: a rounded step of under half a pixel is zero, so a drift of 0.2 px a frame was never
    seen, and the error of every step is added to the next. Lags up to 32 keep the error from growing with the
    number of frames, and ``normalization=None`` is required (the library's default recovered none of five known
    shifts on discs with cell jitter).

    Frames that hold no cell are outside the system, and the lags span them. One takes the previous frame's drift
    (``(0, 0)`` before the first cell frame) and its index is returned. So does a frame that shares no cells with
    the frames it was measured against (a replaced frame): every one of its measurements has a correlation error
    above :data:`DRIFT_UNRELATED_ERROR`. At most :data:`DRIFT_WINDOW` frames' transforms
    are held at once. The image is never read.

    **Limit.** Phase correlation is circular, so a shift of more than half the field between two frames wraps: on
    a 320 px field a true shift of 170 px is returned as the other way round (``-150``), with the wrong sign, and
    nothing here can tell. Drift between frames, and between frames 32 apart, is a few pixels in a plate
    imager's field; a stage that jumps by more than half a field is not corrected.
    """
    from skimage.registration import phase_cross_correlation

    stack = np.asarray(labels)
    if stack.ndim != 3:
        raise ValueError(f"the label stack must be (T, Y, X), not {stack.shape}")
    n_frames = stack.shape[0]
    cell_frames = [t for t in range(n_frames) if stack[t].any()]
    n = len(cell_frames)
    measured = np.zeros((n, 2))
    unrelated: set[int] = set()
    if n > 1:
        window: dict[int, np.ndarray] = {}
        pairs: list[tuple[int, int]] = []
        shifts: list[np.ndarray] = []
        errors: list[float] = []
        for k, t in enumerate(cell_frames):
            window.pop(k - DRIFT_WINDOW, None)
            window[k] = _frame_transform(stack[t] > 0)
            for lag in DRIFT_LAGS:
                if k - lag < 0:
                    continue
                shift, error, _phase = phase_cross_correlation(
                    window[k - lag], window[k], upsample_factor=DRIFT_UPSAMPLE, normalization=None, space="fourier"
                )
                pairs.append((k, k - lag))
                shifts.append(np.asarray(shift, dtype=np.float64))
                errors.append(float(error))
        measured[1:] = _solve_drift(pairs, np.array(shifts), n)
        best = np.full(n, np.inf)
        np.minimum.at(best, [p[0] for p in pairs], errors)
        np.minimum.at(best, [p[1] for p in pairs], errors)
        unrelated = {cell_frames[k] for k in range(1, n) if best[k] > DRIFT_UNRELATED_ERROR}
    drift = np.zeros((n_frames, 2))
    not_estimated: list[int] = []
    position = {t: k for k, t in enumerate(cell_frames)}
    for t in range(n_frames):
        if t in position and t not in unrelated:
            drift[t] = measured[position[t]]
        else:
            drift[t] = drift[t - 1] if t > 0 else 0.0
            not_estimated.append(t)
    return np.round(drift, DRIFT_DECIMALS), not_estimated


def correct_stacks(
    stacks: FieldStacks, drift: np.ndarray, scratch: FieldScratch | None = None
) -> tuple[np.ndarray, np.ndarray, int]:
    """Each frame's shift applied to its labels and its image, and how many cells it pushed out of the frame.

    *drift* holds numbers (:func:`estimate_drift`); the stacks move by whole pixels, so each shift is rounded
    here and nowhere else, and labels are never interpolated.

    The third value is the number of ``(frame, cell)`` pairs whose mask had a pixel before the shift and has
    none after (the record's ``n_cells_shifted_out``). Such a cell still gets a row, which is built from the
    uncorrected masks, and has no link. With drift correction off the step passes a zero *drift*.

    The stacks are ``(T, Y, X)`` or, for a whole-volume run, ``(T, Z, Y, X)``. A frame is shifted in its last two
    axes only (:func:`apply_shift`), so every plane of a volume frame moves together and **Z is never shifted**;
    ``drift`` has two columns, ``(row, col)``, for both shapes. A cell pushed out of the frame is counted once per
    frame, however many planes it had (the count is of ids, never of voxels).

    With a *scratch* the corrected stacks are written to ``np.memmap`` files there, one frame at a time, instead of
    being allocated in memory (a streamed field, :attr:`FieldStacks.streamed`).
    """
    if stacks.labels.ndim not in (3, 4) or stacks.images.shape != stacks.labels.shape:
        raise ValueError(
            f"correct_stacks takes label and image stacks of one (T, Y, X) or (T, Z, Y, X) shape, "
            f"not {stacks.labels.shape} and {stacks.images.shape}"
        )
    drift = np.asarray(drift)
    n_frames = stacks.labels.shape[0]
    if drift.shape != (n_frames, 2):
        raise ValueError(f"drift must be ({n_frames}, 2) for {n_frames} frames, not {drift.shape}")
    if scratch is None:
        labels, images = np.empty_like(stacks.labels), np.empty_like(stacks.images)
    else:
        scratch.require(stacks.labels.nbytes + stacks.images.nbytes)     # the corrected pair, beside the raw one
        labels = scratch.empty(stacks.labels.shape, stacks.labels.dtype)
        images = scratch.empty(stacks.images.shape, stacks.images.dtype)
    shifted_out = 0
    for t in range(n_frames):
        d_row, d_col = int(np.rint(drift[t, 0])), int(np.rint(drift[t, 1]))
        labels[t] = apply_shift(stacks.labels[t], d_row, d_col)
        images[t] = apply_shift(stacks.images[t], d_row, d_col)
        before = np.unique(stacks.labels[t])
        after = np.unique(labels[t])
        shifted_out += int(np.count_nonzero(before > 0)) - int(np.count_nonzero(after > 0))
    return labels, images, shifted_out


#: What ``Trackastra.track`` allocates on top of the arrays it is given, per voxel (Trackastra 0.5.3): an ``np.zeros_like``
#: of the label stack (``int32``, 4 bytes; ``utils.py`` ``graph_to_ctc`` via ``model_api.py``) and a ``float32`` copy of the
#: image stack (4 bytes; ``utils/utils.py``).
TRACKASTRA_BYTES_PER_VOXEL = 4 + 4

#: What the linker holds of one window it is given, per voxel: the label crop it is handed (``int32``, 4 bytes) and its own
#: :data:`TRACKASTRA_BYTES_PER_VOXEL`. This counts those allocations and nothing else, so it is a **floor** and not a
#: measurement: the whole-process host memory measured for 4-D input (1.4 GB on the CHO volumes, :func:`field_memory_bytes`)
#: cannot be split per voxel, and the interpreter, Torch and Trackastra's passes over the window are not in it (:func:`track_field` says what else is left
#: out).
LINK_BYTES_PER_VOXEL = 4 + TRACKASTRA_BYTES_PER_VOXEL


def field_memory_bytes(n_frames: int, shape_px: tuple[int, int], image_itemsize: int, *,
                       stack_planes: int = 1, stack_itemsize: int = 0, depth: int = 1) -> int:
    """What a field's arrays need at their peak: the label and image stacks, each held raw and drift-corrected,
    plus what ``Trackastra.track`` allocates on top of the arrays it is given
    (:data:`TRACKASTRA_BYTES_PER_VOXEL`, a pixel's worth of each).

    A raw member of ``stack_planes`` planes (itemsize ``stack_itemsize``) is decoded one at a time to be reduced
    to one frame, and the reduction works on a ``float32`` copy of it: when ``stack_planes`` is above 1 that
    transient, ``stack_planes * rows * cols * (stack_itemsize + 4)``, is added. ``image_itemsize`` is the itemsize
    of the frame that is kept (4 under ``mean``, the member's otherwise).

    A whole-volume field holds ``depth`` planes of every frame in both stacks, raw and corrected, and Trackastra's two
    copies, so each of those terms is multiplied by ``depth`` (the voxel count); the single-member transient above is
    a 2-D reduction's and is not. **Host memory for 4-D input is a formula, not a per-voxel measurement**: the ``m6`` case of ``pipeline/zstack_measure.py``
    on the CHO volumes measured 0.7 GB of GPU memory and 1.4 GB of host memory for the whole process (interpreter and Torch
    included), a total that cannot be split per voxel, so the figure is derived from the allocations Trackastra 0.5.3 makes,
    scaled by the voxel count."""
    rows, cols = shape_px
    need = depth * n_frames * rows * cols * (2 * (4 + image_itemsize) + TRACKASTRA_BYTES_PER_VOXEL)
    if stack_planes > 1:
        need += stack_planes * rows * cols * (stack_itemsize + 4)
    return need


def _psutil_available() -> int | None:
    """Available memory as psutil reads it (Trackastra requires psutil, so a tracking environment has it); ``None``
    without psutil. For Windows and macOS, where ``memory_available()`` reads nothing."""
    try:
        import psutil
    except ImportError:
        swallowed("psutil is not installed")
        return None
    with swallow("psutil could not read the memory"):
        return int(psutil.virtual_memory().available)
    return None


def stack_limit_bytes() -> int:
    """The most a field's stacks may need: the smaller of the setting and half the memory still available.

    The setting is ``ALLWELL_TRACK_MAX_STACK_GB`` (default 8). Half of ``memory_available()`` joins it where
    that can be read (where it cannot, psutil's figure where psutil is installed), so "would not fit the node's
    memory" and a fixed ceiling are one rule.
    """
    text = os.environ.get("ALLWELL_TRACK_MAX_STACK_GB", "8")
    try:
        limit = float(text) * 2**30
    except ValueError:
        raise ValueError(f"ALLWELL_TRACK_MAX_STACK_GB must be a number of gigabytes, not {text!r}") from None
    from pipeline import nanowell_parallel

    available = nanowell_parallel.memory_available()
    if available is None:
        available = _psutil_available()
    if available is not None:
        limit = min(limit, available / 2)
    return int(limit)




@dataclass(frozen=True)
class WindowBudget:
    """What one window handed to the linker may cost: *limit* bytes, each pixel of the window costing *bytes_per_px*
    (the run's frames, times the volume's depth, times :data:`LINK_BYTES_PER_VOXEL`)."""

    limit: int
    bytes_per_px: int

    @property
    def max_px(self) -> int:
        """The largest window area, in pixels, that fits."""
        return self.limit // self.bytes_per_px

    def need(self, window_px: int) -> int:
        return window_px * self.bytes_per_px


class FieldScratch:
    """Node-local disk for the stacks of one field that is above the in-memory limit.

    :meth:`empty` returns an ``np.memmap`` in a folder made on first use under
    :func:`pipeline.nanowell_tiles.local_temp_dir` (the node's own disk, never a network share or a RAM disk: on a node
    that is ``/scratch`` when it is mounted, then ``$SLURM_TMPDIR``, ``$TMPDIR`` and the system's temporary directory), and
    :meth:`close` removes the folder; the caller calls it in a ``finally`` (:func:`track_well`) **after every array
    made here has been let go**: Windows refuses to delete a file that is still mapped, and on POSIX the unlinked
    file's disk is returned only when the last map goes, so a map kept alive past :meth:`close` is a field's disk
    held for the next field's read. Where the platform allows (not Windows) each file is unlinked as soon as it is
    mapped, so the disk is returned even when the process is ended without running ``finally`` (the launcher stops a
    suspended step with SIGTERM). The folder itself is not: a step killed that way leaves an empty ``allwell_track_*``
    folder behind, which holds no data. A field that never
    needs the disk never makes the folder.
    """

    def __init__(self) -> None:
        self._folder: Path | None = None
        self._count = 0

    def _parent(self) -> Path:
        from pipeline.nanowell_tiles import local_temp_dir

        parent = local_temp_dir()
        if parent is None:
            raise FieldSkipped("this host has no local disk to hold the field's stacks while they are tracked")
        return parent

    def require(self, n_bytes: int) -> None:
        """Raise :class:`FieldSkipped` unless the scratch disk has *n_bytes* free."""
        import shutil

        free = shutil.disk_usage(self._parent()).free
        if n_bytes > free:
            raise FieldSkipped(
                f"the field's stacks need {_size_text(n_bytes)} of local disk and {_size_text(free)} is free"
            )

    def empty(self, shape: tuple[int, ...], dtype) -> np.memmap:
        """A zero-filled ``np.memmap`` of *shape* and *dtype* in this scratch's folder."""
        if self._folder is None:
            self._folder = Path(tempfile.mkdtemp(prefix="allwell_track_", dir=self._parent()))
        path = self._folder / f"stack{self._count}.dat"
        self._count += 1
        mapped = np.memmap(path, dtype=dtype, mode="w+", shape=tuple(int(n) for n in shape))
        if os.name != "nt":
            path.unlink()
        return mapped

    def close(self) -> None:
        """Remove the folder and whatever is left in it; harmless when none was made. It goes through the delete layer,
        held to the parent the folder was made in, so nothing outside the scratch this object created can be removed."""
        from util.safe_delete import safe_rmtree

        folder, self._folder = self._folder, None
        if folder is not None:
            safe_rmtree(folder, inside=folder.parent)


def _raw_member_for(label_member: str, raw: dict[str, str], in_zip: Path) -> str:
    """The input member the label image ``<stem>_labels<ext>`` was made from: base name ``<stem><ext>``."""
    stem, dot, suffix = label_member.rpartition(".")
    base = stem[: -len(tt._LABELS_SUFFIX)] + dot + suffix
    try:
        return raw[base]
    except KeyError:
        raise FieldSkipped(f"no raw image {base} in {Path(in_zip).name} for {label_member}") from None


def _header(archive: zipfile.ZipFile, member: str) -> tuple[tuple[int, ...], np.dtype]:
    """A TIFF member's ``(rows, columns)`` and dtype from its header; no pixel is decoded."""
    from pipeline.zstack import stack_header

    try:
        rows, columns, dtype, _depth = stack_header(archive.read(member))
    except ValueError as exc:        # a label member the reader would not guess at (axes it cannot read): say which
        raise FieldSkipped(f"{member}: {exc}") from exc
    return (rows, columns), dtype


def _read_2d(archive: zipfile.ZipFile, member: str, shape: tuple[int, ...]) -> np.ndarray:
    """A label image of the archive as one 2-D plane of *shape*.

    Opened by the shared reader without decoding anything: a member that holds several pages (a volume run's
    label stack) or a colour image is refused here, naming the member, before a pixel is read. Tracking in 3-D
    is not built, so a label stack is not reduced to one of its planes.
    """
    from pipeline.tiff_codecs import MissingCodecError
    from pipeline.zstack import open_stack

    try:
        with open_stack(archive.read(member)) as stack:
            if stack.kind != "plane":
                raise FieldSkipped(f"{member} is not a 2-D image")
            pixels = stack.plane(0)
    except MissingCodecError:
        raise                       # an install problem, said as one, not a field to skip
    except ValueError as exc:       # the reader would not guess at this file (axes it cannot read): say why
        raise FieldSkipped(f"{member}: {exc}") from exc
    if pixels.shape != shape:
        raise FieldSkipped(f"{member} is {pixels.shape}, the field's other frames are {shape}")
    return pixels


def _read_raw_plane(
    archive: zipfile.ZipFile, member: str, shape: tuple[int, ...], z_spec=None, *, phase: bool = False
) -> tuple[np.ndarray, int | None]:
    """A raw nuclear image of the archive as the one frame the run measured, and the plane index it took.

    With no Z handling (``z_spec`` is ``None`` or its handling is ``None``) this is the plane the pipeline measures
    without one: plane 0, in the member's dtype, decoded alone. The index returned is ``0`` for a member of several
    pages and ``None`` for a 2-D one. A colour image whose planes are equal is its grey plane, and one whose planes
    differ is refused.

    With a handling the member goes through :func:`pipeline.io.load_2d_reduced`, the reader the pipeline reduced it
    with, so the linker is given the frame the measurements were made on. The index is the plane the frame *is*
    (``plane``, ``best_focus`` and a phase channel's own best plane) and ``None`` for a projection or a 2-D member.
    Best focus is chosen on this stack by the same function over the same planes the run used on the same member, so
    the two choices agree. Every value of the result of ``max``, ``plane``, ``best_focus`` and the phase rule is a
    value of one integer plane, so that frame is returned in the member's dtype; ``mean`` stays ``float32``. A plate
    projected at import and tracked with no handling is therefore handed the same arrays.

    A plane or range beyond the member's depth is :class:`FieldSkipped`, naming the member and the depth; the shape
    check against the field's other frames follows.
    """
    from pipeline.io import ColourImageError, PlaneRequestError, load_2d_reduced
    from pipeline.tiff_codecs import MissingCodecError
    from pipeline.zstack import native_dtype, page_count, read_page0_2d, stack_header

    data = archive.read(member)
    index: int | None
    try:
        if z_spec is None or z_spec.handling is None:
            plane = read_page0_2d(data, member)
            index = 0 if page_count(data) > 1 else None
        else:
            dtype = stack_header(data)[2]
            reduced = load_2d_reduced(io.BytesIO(data), z_spec, phase=phase, name=member)
            plane = reduced.image
            index = reduced.plane_index if reduced.planes_total > 1 else None
            if z_spec.handling != "mean" or reduced.plane_index is not None:
                plane = native_dtype(plane, dtype)
    except MissingCodecError:
        raise                       # an install problem, said as one, not a field to skip
    except ColourImageError as exc:
        raise FieldSkipped(str(exc)) from exc
    except PlaneRequestError as exc:  # the message names the member and the depth already
        raise FieldSkipped(str(exc)) from exc
    except ValueError as exc:       # the reader would not guess at this file (axes it cannot read): say why
        raise FieldSkipped(f"{member}: {exc}") from exc
    if plane.shape != shape:
        raise FieldSkipped(f"{member} is {plane.shape}, the field's other frames are {shape}")
    return plane, index


def _as_int32(pixels: np.ndarray, member: str) -> np.ndarray:
    """A label frame as ``int32``; a value that does not fit raises, naming the member, and never wraps."""
    if pixels.dtype != np.int32 and pixels.size:
        low, high = int(pixels.min()), int(pixels.max())
        if low < 0 or high > np.iinfo(np.int32).max:
            raise tt.TrackFormatError(
                f"{member} holds label values {low} to {high}, which do not fit the 32-bit signed labels "
                "the step works in"
            )
    return pixels.astype(np.int32)


def _size_text(n_bytes: int) -> str:
    """A byte count for a message: GB with one decimal from 1 GB up, else whole MB, so a small figure is not 0.0."""
    if n_bytes >= 2**30:
        return f"{n_bytes / 2**30:.1f} GB"
    return f"{n_bytes / 2**20:.0f} MB"


def _raw_header(archive: zipfile.ZipFile, member: str) -> tuple[tuple[int, ...], np.dtype, int]:
    """A raw member's ``(rows, columns)`` and dtype and its depth in planes, from its headers; no pixel is decoded."""
    from pipeline.zstack import stack_header

    try:
        rows, columns, dtype, depth = stack_header(archive.read(member))
    except ValueError as exc:        # the reader would not guess at this file (axes it cannot read): say why
        raise FieldSkipped(f"{member}: {exc}") from exc
    return (rows, columns), dtype, depth


def _common_dtype(dtypes) -> np.dtype:
    """The one dtype a field's frames are kept in: theirs when they all share one, ``float32`` otherwise."""
    distinct = set(dtypes)
    return next(iter(distinct)) if len(distinct) == 1 else np.dtype(np.float32)


def _stack_images(images: Sequence[np.ndarray]) -> np.ndarray:
    """The frames of a field as one array, in :func:`_common_dtype` of them."""
    return np.stack(images).astype(_common_dtype(image.dtype for image in images), copy=False)


def _label_plane_indices(label_source, raw_source, considered: tuple, label_member: str, raw_member: str) -> tuple[int, ...]:
    """The acquisition index of each plane of a volume run's label stack: the one place those planes are named.

    The label member's own record (``write_stack(plane_indices=)``, :func:`pipeline.zstack.read_plane_indices`) when it
    carries one; otherwise the planes the Z request considers in the raw member (*considered*, the ``considered_pages`` of that member, the rule the run wrote
    the stack under, which also honours a cut raw member's own record). A count that differs from the label stack's
    depth is refused naming both numbers: the raw planes could not be matched to the label planes, and guessing would pair
    a mask with the wrong optical section. Every index must be a plane the raw member holds.
    """
    from pipeline.zstack import read_plane_indices

    try:
        own = read_plane_indices(label_source)
    except ValueError as exc:
        raise FieldSkipped(f"{label_member}: {exc}") from exc
    if own is not None:
        return tuple(own)
    planes = considered[3]
    if len(planes) != label_source.depth:
        raise FieldSkipped(
            f"{label_member} holds {label_source.depth} planes but the Z request names {len(planes)} planes of "
            f"{raw_member} ({raw_source.depth} planes): the raw planes cannot be matched to the label planes"
        )
    return tuple(planes)


def _volume_frame_plan(label_data: bytes, raw_data: bytes, z_spec, label_member: str, raw_member: str) -> tuple:
    """``(shape, label depth, raw dtype, plane indices, raw pages, raw depth)`` of one frame of a volume field from its headers."""
    from pipeline.io import PlaneRequestError, considered_pages
    from pipeline.zstack import open_stack

    try:
        with open_stack(label_data) as lst, open_stack(raw_data) as rst:
            rows, columns, _ldtype, ldepth = lst.header()
            raw_rows, raw_columns, raw_dtype, raw_depth = rst.header()
            if ldepth < 2:
                raise FieldSkipped(f"{label_member} is a single plane; a whole-volume run writes its labels as a stack")
            if (raw_rows, raw_columns) != (rows, columns):
                raise FieldSkipped(f"{raw_member} is {(raw_rows, raw_columns)}, {label_member} is {(rows, columns)}")
            considered = considered_pages(rst, z_spec, raw_member)
            indices = _label_plane_indices(lst, rst, considered, label_member, raw_member)
            try:
                pages = tuple(considered[0].page_of(i, rst.depth) for i in indices)
            except ValueError as exc:   # a plane the raw member does not hold: the one rule's own sentence
                raise FieldSkipped(f"{raw_member}: {exc}") from exc
    except (ValueError, PlaneRequestError) as exc:   # the reader would not guess at this file: say why
        raise FieldSkipped(f"{label_member}: {exc}") from exc
    return (rows, columns), ldepth, raw_dtype, indices, pages, raw_depth


def _read_volume_frame(labels_zip, raw_zip, member: str, raw: str, pages: Sequence[int]) -> tuple[np.ndarray, np.ndarray]:
    """One frame of a whole-volume field: its label stack whole and, from the raw member, the planes at *pages*."""
    from pipeline.zstack import open_stack, read_stack

    labels = _as_int32(read_stack(labels_zip.read(member)), member)
    with open_stack(raw_zip.read(raw)) as rst:
        return labels, np.stack([rst.plane(page) for page in pages])


def _read_volume_field(
    labels_zip, raw_zip, fov, members, raw_members, z_spec, limit: int, scratch: FieldScratch | None = None
) -> FieldStacks:
    """A whole-volume field's stacks, ``(T, Z, Y, X)``: each label stack whole and, from the raw member of its frame,
    the planes at the label planes' acquisition indices (:func:`_label_plane_indices`), paired by index and never by
    position. Every header is read and the memory counted before any pixel.

    A field whose figure (:func:`field_memory_bytes`) is above *limit* is **streamed** when a *scratch* is given: its
    two stacks are ``np.memmap`` files on the node's local disk and are filled one frame at a time, so one frame is
    resident while they are read (:attr:`FieldStacks.streamed`). Without a *scratch* it is skipped, as it was before."""
    from pipeline.tiff_codecs import MissingCodecError

    plans = [
        _volume_frame_plan(labels_zip.read(f.member), raw_zip.read(raw), z_spec, f.member, raw)
        for f, raw in zip(members, raw_members)
    ]
    shape, depth, _, indices, _, _ = plans[0]
    for (frame_shape, frame_depth, _, frame_indices, _, _), f in zip(plans, members):
        if frame_shape != shape:
            raise FieldSkipped(f"{f.member} is {frame_shape}, the field's other frames are {shape}")
        if frame_depth != depth:
            raise FieldSkipped(
                f"{f.member} holds {frame_depth} planes, the field's other frames hold {depth}: a field is "
                "tracked on one set of planes"
            )
        if frame_indices != indices:
            raise FieldSkipped(
                f"{f.member} has the planes {frame_indices}, the field's other frames have {indices}"
            )
    itemsize = max(plan[2].itemsize for plan in plans)
    need = field_memory_bytes(len(members), (shape[0], shape[1]), itemsize, depth=depth)
    streamed = need > limit
    if streamed and scratch is None:
        raise FieldSkipped(
            f"the field's stacks need {_size_text(need)} and the limit here is {_size_text(limit)} "
            "(ALLWELL_TRACK_MAX_STACK_GB)"
        )
    kept = (len(members), depth, int(shape[0]), int(shape[1]))
    labels: list[np.ndarray] = []
    images: list[np.ndarray] = []
    try:
        if streamed:
            image_dtype = _common_dtype(plan[2] for plan in plans)
            # only what is written now; the drift-corrected pair, when the run corrects drift, asks for its own
            # (:func:`correct_stacks`), so a run without drift correction is not refused for disk it never uses
            scratch.require(int(np.prod(kept)) * (4 + image_dtype.itemsize))
            labels_out = scratch.empty(kept, np.int32)
            images_out = scratch.empty(kept, image_dtype)
            for t, (f, raw, plan) in enumerate(zip(members, raw_members, plans)):
                labels_out[t], images_out[t] = _read_volume_frame(labels_zip, raw_zip, f.member, raw, plan[4])
        else:
            for f, raw, plan in zip(members, raw_members, plans):
                frame_labels, frame_images = _read_volume_frame(labels_zip, raw_zip, f.member, raw, plan[4])
                labels.append(frame_labels)
                images.append(frame_images)
    except MissingCodecError:
        raise                       # an install problem, said as one, not a field to skip
    return FieldStacks(
        fov=fov,
        timepoints=tuple(f.timepoint for f in members),
        labels=labels_out if streamed else np.stack(labels),
        images=images_out if streamed else _stack_images(images),
        shape_px=(int(shape[0]), int(shape[1])),
        plane_indices=(None,) * len(members),
        z_planes=max(plan[5] for plan in plans),
        z_plane_indices=indices,
        streamed=streamed,
    )


def read_field_stacks(
    in_zip: Path, out_zip: Path, frames: WellFrames, fov: str, *, max_bytes: int | None = None,
    z_spec=None, phase: bool = False, scratch: FieldScratch | None = None,
) -> FieldStacks:
    """The stacks of one field: its label images and the raw nuclear images they were made from.

    The raw frame of a label member ``<stem>_labels<ext>`` is the input member whose base name is
    ``<stem><ext>``: the pipeline names a label image after the nuclear image it segmented, so the pairing needs
    no channel list and cannot pick up a group the pipeline skipped. Frames are read from the archives, never
    from a sibling folder. ``images`` keeps the frames' dtype when they all share one and is ``float32``
    otherwise.

    A raw member of several planes is read as the run read it (:func:`_read_raw_plane`): *z_spec* is the run's Z
    request (``None`` reads plane 0, as a run with no handling measured) and *phase* says the nuclear channel is the
    run's phase channel, which takes its own best-focus plane under ``max``, ``mean`` and ``best_focus``. The
    memory check counts the planes of the deepest member when a handling is set. A whole-volume field above the limit
    is streamed from the *scratch* when one is given (:func:`_read_volume_field`) and skipped when it is not.

    Raises :class:`FieldSkipped` for a label image with no raw image, frames of two shapes, a frame that is not
    2-D, a member the reader will not guess at (axes it cannot read, such as a Z axis beside a channel axis), a
    plane or range the raw member does not have, and a field whose stacks would not fit (before any pixel is read).
    A label member that cannot be decoded raises its own error.
    """
    members = frames.labels.get(fov)
    if not members:
        raise FieldSkipped(f"no label images for field {fov!r} in {Path(out_zip).name}")
    raw_members = [_raw_member_for(f.member, frames.raw, in_zip) for f in members]
    limit = stack_limit_bytes() if max_bytes is None else max_bytes
    with _open_archive(out_zip) as labels_zip, _open_archive(in_zip) as raw_zip:
        if z_spec is not None and z_spec.handling == "volume":
            return _read_volume_field(labels_zip, raw_zip, fov, members, raw_members, z_spec, limit, scratch)
        shape, _ = _header(labels_zip, members[0].member)
        itemsize = 0
        depth = 1
        for member in raw_members:
            raw_shape, raw_dtype, raw_depth = _raw_header(raw_zip, member)
            if raw_shape != shape:
                raise FieldSkipped(f"{member} is {raw_shape}, the field's other frames are {shape}")
            itemsize = max(itemsize, raw_dtype.itemsize)
            depth = max(depth, raw_depth)
        reduces = z_spec is not None and z_spec.handling is not None
        need = field_memory_bytes(
            len(members), (shape[0], shape[1]), 4 if reduces and z_spec.handling == "mean" else itemsize,
            stack_planes=depth if reduces else 1, stack_itemsize=itemsize,
        )
        if need > limit:
            raise FieldSkipped(
                f"the field's stacks need {_size_text(need)} and the limit here is {_size_text(limit)} "
                "(ALLWELL_TRACK_MAX_STACK_GB)"
            )
        label_stack = np.stack([_as_int32(_read_2d(labels_zip, f.member, shape), f.member) for f in members])
        read = [_read_raw_plane(raw_zip, member, shape, z_spec, phase=phase) for member in raw_members]
    image_stack = _stack_images([image for image, _ in read])
    return FieldStacks(
        fov=fov,
        timepoints=tuple(f.timepoint for f in members),
        labels=label_stack,
        images=image_stack,
        shape_px=(int(shape[0]), int(shape[1])),
        plane_indices=tuple(index for _, index in read),
        z_planes=depth,
    )


# --------------------------------------------------------------------------------------------------------------
# Tiling: a field too dense to link whole is cut into overlapping windows, linked one by one, and stitched.
# --------------------------------------------------------------------------------------------------------------

#: The columns of an edge table: every link, from a whole field or from a tile. ``t_*`` is the frame's index in
#: the stack that was linked, ``id_*`` the label value (the ``nucleus_id``); ``weight`` is NaN when the linker
#: gave none.
EDGE_COLUMNS = ("t_prev", "id_prev", "t_next", "id_next", "weight")
#: The smallest overlap between neighbouring windows, whatever the cells' size.
TILE_MIN_OVERLAP_PX = 64
#: The overlap in cell diameters: the margin has to exceed how far a cell moves between two frames.
TILE_OVERLAP_DIAMETERS = 3


@dataclass(frozen=True)
class TilePlan:
    """A grid of tiles over a field. The cores partition the field; the windows overlap and are what is linked.

    ``row_edges`` and ``col_edges`` hold ``rows + 1`` and ``cols + 1`` values, ``(i * H) // rows`` and
    ``(j * W) // cols``. Tile ``(i, j)`` has index ``i * cols + j``.
    """

    rows: int
    cols: int
    overlap_px: int
    shape_px: tuple[int, int]
    row_edges: tuple[int, ...]
    col_edges: tuple[int, ...]

    def core(self, index: int) -> tuple[int, int, int, int]:
        """``(row0, row1, col0, col1)``, half-open: the part of the field this tile owns."""
        i, j = divmod(index, self.cols)
        return self.row_edges[i], self.row_edges[i + 1], self.col_edges[j], self.col_edges[j + 1]

    def window(self, index: int) -> tuple[int, int, int, int]:
        """The core widened by the overlap on each side and clipped to the image, half-open."""
        row0, row1, col0, col1 = self.core(index)
        height, width = self.shape_px
        pad = self.overlap_px
        return max(0, row0 - pad), min(height, row1 + pad), max(0, col0 - pad), min(width, col1 + pad)

    def owner(self, row: float, col: float) -> int:
        """The tile whose core contains the point."""
        return int(self.owners(np.asarray([row]), np.asarray([col]))[0])

    def owners(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        """:meth:`owner` for arrays of points; a point on a shared edge belongs to the tile after it."""
        i = np.searchsorted(np.asarray(self.row_edges[1:-1]), rows, side="right")
        j = np.searchsorted(np.asarray(self.col_edges[1:-1]), cols, side="right")
        return (i * self.cols + j).astype(np.int64)


def _make_plan(rows: int, cols: int, overlap: int, shape_px: tuple[int, int]) -> TilePlan:
    height, width = int(shape_px[0]), int(shape_px[1])
    return TilePlan(
        rows=rows,
        cols=cols,
        overlap_px=overlap,
        shape_px=(height, width),
        row_edges=tuple((i * height) // rows for i in range(rows + 1)),
        col_edges=tuple((j * width) // cols for j in range(cols + 1)),
    )


def _centroid_frame(t, ids, rows, cols, area) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "t": np.asarray(t, dtype=np.int64),
            "nucleus_id": np.asarray(ids, dtype=np.int64),
            "row": np.asarray(rows, dtype=np.float64),
            "col": np.asarray(cols, dtype=np.float64),
            "area": np.asarray(area, dtype=np.int64),
        }
    )


def cell_centroids(labels: np.ndarray, z_plane_indices: Sequence[int] | None = None) -> pd.DataFrame:
    """One row per label per frame of a ``(T, Y, X)`` or ``(T, Z, Y, X)`` stack: ``t``, ``nucleus_id``, ``row``,
    ``col``, ``area``, and for a volume ``z`` and ``volume_vox``.

    ``t`` is the frame's index in the stack passed (so it takes no timepoints). Label 0 is left out; rows are
    ordered by ``t`` then ``nucleus_id``.

    A ``(T, Y, X)`` frame: ``row`` and ``col`` are the mean row and column of the mask's pixels, ``area`` its pixel
    count, each frame counted with ``np.bincount``, never cell by cell.

    A ``(T, Z, Y, X)`` frame: ``row``, ``col`` and ``z`` are the means over the object's voxels (``z`` on the axis
    the paragraph on *z_plane_indices* below names), ``volume_vox`` is its voxel count and ``area`` is its **XY
    footprint**: the number of ``(y, x)`` positions at which any plane holds it
    (:func:`pipeline.zstack_cells.cell_footprints`), which is what :func:`overlap_px` and the tiling are in. The
    footprint is counted per id. The maximum of the ids down Z (``labels.max(axis=0)``) is not one: where two
    objects overlap in XY at different depths it keeps only the higher id, so the lower object loses the pixels
    the other hides.

    *z_plane_indices* (a volume only) is the acquisition index of each stack plane
    (``FieldStacks.z_plane_indices``): when given, ``z`` is the voxel mean of those indices
    (:func:`pipeline.zstack_cells.acquisition_position`), the number the per-cell CSV's ``centroid_z_index`` holds
    for the same cell; when ``None`` it is the position on the label stack's own axis.
    """
    labels = np.asarray(labels)
    if labels.ndim not in (3, 4):
        raise ValueError(
            f"cell_centroids takes a (T, Y, X) or (T, Z, Y, X) stack, not an array of shape {labels.shape}"
        )
    if labels.ndim == 4:
        return _volume_centroids(labels, z_plane_indices)
    height, width = labels.shape[1:]
    rows_of = np.repeat(np.arange(height, dtype=np.float64), width)
    cols_of = np.tile(np.arange(width, dtype=np.float64), height)
    parts: list[pd.DataFrame] = []
    for t in range(labels.shape[0]):
        flat = labels[t].ravel()
        counts = np.bincount(flat)
        ids = np.flatnonzero(counts)
        ids = ids[ids > 0]
        if ids.size == 0:
            continue
        sum_rows = np.bincount(flat, weights=rows_of, minlength=counts.size)
        sum_cols = np.bincount(flat, weights=cols_of, minlength=counts.size)
        parts.append(
            _centroid_frame(
                np.full(ids.size, t), ids, sum_rows[ids] / counts[ids], sum_cols[ids] / counts[ids], counts[ids]
            )
        )
    if not parts:
        return _centroid_frame([], [], [], [], [])
    return pd.concat(parts, ignore_index=True)


def _volume_centroids(labels: np.ndarray, z_plane_indices: Sequence[int] | None = None) -> pd.DataFrame:
    """:func:`cell_centroids` of a ``(T, Z, Y, X)`` stack, every geometric fact from :mod:`pipeline.zstack_cells`.

    ``z`` is on the acquisition axis when *z_plane_indices* is given (see :func:`cell_centroids`).

    Each frame is given its **own full id list** (every label but 0), so the centroid helper is never asked about a
    subset of the ids it was handed labels for."""
    from pipeline.zstack_cells import acquisition_position, cell_centroids_3d, cell_footprints

    columns = ["t", "nucleus_id", "row", "col", "area", "z", "volume_vox"]
    parts: list[pd.DataFrame] = []
    for t in range(labels.shape[0]):
        frame = labels[t]
        ids = np.unique(frame)
        ids = ids[ids > 0]
        if ids.size == 0:
            continue
        zyx = cell_centroids_3d(frame, ids)
        footprints = cell_footprints(frame)
        voxels = np.bincount(frame.ravel(), minlength=int(ids[-1]) + 1)[ids]
        part = _centroid_frame(
            np.full(ids.size, t), ids, zyx[:, 1], zyx[:, 2], [int(footprints[int(i)][2].sum()) for i in ids]
        )
        part["z"] = zyx[:, 0] if z_plane_indices is None else acquisition_position(frame, ids, z_plane_indices)
        part["volume_vox"] = voxels.astype(np.int64)
        parts.append(part)
    if not parts:
        empty = _centroid_frame([], [], [], [], [])
        empty["z"] = np.asarray([], dtype=np.float64)
        empty["volume_vox"] = np.asarray([], dtype=np.int64)
        return empty[columns]
    return pd.concat(parts, ignore_index=True)[columns]


def overlap_px(centroids: pd.DataFrame) -> int:
    """``max(64, ceil(3 * median diameter))``, a cell's diameter being ``2 * sqrt(area / pi)``.

    The median is over every cell of every frame; a field with no cell gets the 64 px floor.

    ``area`` is the cell's **XY footprint** in pixels in a 2-D run and in a volume run alike
    (:func:`cell_centroids`), so this equivalent diameter is in the unit the tiling is in. A sphere-equivalent
    diameter from a volume's ``volume_vox`` would be wrong twice over: the voxels are not cubes (the Z step is not
    the pixel size, so a voxel count is not a volume in pixel units), and the margin has to cover a cell's motion in
    XY, the only axes the tiles are cut along.
    """
    if len(centroids) == 0:
        return TILE_MIN_OVERLAP_PX
    diameters = 2.0 * np.sqrt(centroids["area"].to_numpy(dtype=np.float64) / np.pi)
    return max(TILE_MIN_OVERLAP_PX, int(np.ceil(TILE_OVERLAP_DIAMETERS * float(np.median(diameters)))))


def _next_grid(a: int, b: int) -> tuple[int, int]:
    """The grid after ``(a, b)`` in ``(1, 2), (2, 2), (2, 3), (3, 3), (3, 4), ...``: ``b`` grows when ``a == b``."""
    return (a, b + 1) if a == b else (a + 1, b)


def _in_window(cells: pd.DataFrame, plan: TilePlan, index: int) -> np.ndarray:
    """Which rows of a centroid table lie in tile *index*'s window (half-open on every side)."""
    row0, row1, col0, col1 = plan.window(index)
    return ((cells["row"] >= row0) & (cells["row"] < row1) & (cells["col"] >= col0) & (cells["col"] < col1)).to_numpy()


def _busiest_window(centroids: pd.DataFrame, plan: TilePlan) -> int:
    """The most cells any one frame has in any one tile's window."""
    t = centroids["t"].to_numpy()
    busiest = 0
    for index in range(plan.rows * plan.cols):
        inside = _in_window(centroids, plan, index)
        if inside.any():
            busiest = max(busiest, int(np.bincount(t[inside]).max()))
    return busiest


def _largest_window_px(plan: TilePlan) -> int:
    """The area in pixels of the biggest window of *plan*, the one the linker is given at its most."""
    areas = []
    for index in range(plan.rows * plan.cols):
        row0, row1, col0, col1 = plan.window(index)
        areas.append((row1 - row0) * (col1 - col0))
    return max(areas)


def plan_tiles(
    centroids: pd.DataFrame, shape_px: tuple[int, int], *, max_cells: int = tt.TILE_MAX_CELLS,
    budget: WindowBudget | None = None,
) -> TilePlan | None:
    """The grid that keeps every tile's busiest frame at or under *max_cells*; ``None`` for a field already under.

    Grids are tried in the order ``(1, 2), (2, 2), (2, 3), (3, 3), (3, 4), ...``: ``(a, b)`` with ``a <= b``,
    ``b`` the number of tiles along the longer side (columns when ``W >= H``). A tile's count in a frame is the
    cells whose corrected centroid lies in its **window**, since the window is what the linker is given. When
    the next grid would make a core narrower than twice the overlap, on either side, the field is skipped with
    the numbers (the grid last tried, written ``rows × cols``, and its busiest tile), so a field is never
    linked whole above the threshold and never dropped without a reason.

    With a *budget* (a streamed field, whose stacks are on disk and only the window is resident) the window must also
    fit it: the grid goes on until the largest window costs no more than ``budget.limit``, and a field whose smallest
    possible windows still cost more is skipped with that cost and the limit, in the same words the reader uses.
    """
    if len(centroids) == 0:
        return None
    height, width = int(shape_px[0]), int(shape_px[1])
    busiest = int(np.bincount(centroids["t"].to_numpy()).max())
    if busiest <= max_cells and (budget is None or height * width <= budget.max_px):
        return None
    overlap = overlap_px(centroids)
    a = b = 1
    last = (1, 1)
    last_px = height * width
    while True:
        a, b = _next_grid(a, b)
        rows, cols = (a, b) if width >= height else (b, a)
        plan = _make_plan(rows, cols, overlap, (height, width))
        narrowest = min(min(np.diff(plan.row_edges)), min(np.diff(plan.col_edges)))
        if narrowest < 2 * overlap:
            if busiest <= max_cells:
                cut = (
                    "even uncut it needs" if last == (1, 1)
                    else f"the smallest tiles it can be cut into ({last[0]} × {last[1]} grid) still need"
                )
                raise FieldSkipped(
                    f"too large to track: {cut} {_size_text(budget.need(last_px))} to be linked and the limit here "
                    f"is {_size_text(budget.limit)} (ALLWELL_TRACK_MAX_STACK_GB)"
                )
            raise FieldSkipped(
                f"too dense to tile: a {last[0]} × {last[1]} grid still has {busiest} cells in one tile, "
                f"and smaller tiles would be narrower than twice the {overlap} px overlap"
            )
        busiest = _busiest_window(centroids, plan)
        last_px = _largest_window_px(plan)
        if busiest <= max_cells and (budget is None or last_px <= budget.max_px):
            return plan
        last = (rows, cols)


def tile_labels(labels: np.ndarray, centroids: pd.DataFrame, plan: TilePlan, index: int) -> np.ndarray:
    """The window's crop of the ``(T, Y, X)`` or ``(T, Z, Y, X)`` label stack, with every cell centred outside the
    window set to 0.

    Tiles are cut in XY only: ``[..., row0:row1, col0:col1]`` keeps every plane of a volume, so a tile has its full
    depth (a slice of the form ``[:, row0:row1, ...]`` would cut Z on a 4-D stack and say nothing).

    A cell whose centroid is inside keeps the pixels that fall inside the window, cut at its edge; a sliver of
    a cell that belongs to a neighbouring window is not offered to the linker. *centroids* is
    :func:`cell_centroids` of the same stack.
    """
    row0, row1, col0, col1 = plan.window(index)
    crop = np.array(labels[..., row0:row1, col0:col1], copy=True)
    inside = centroids[_in_window(centroids, plan, index)]
    kept = inside.groupby("t")["nucleus_id"]
    for t in range(crop.shape[0]):
        frame = crop[t]  # (Y, X), or (Z, Y, X): the mask below clears a cell on every plane
        keep = kept.get_group(t).to_numpy() if t in kept.groups else np.empty(0, dtype=np.int64)
        frame[~np.isin(frame, keep)] = 0
    return crop


def _empty_edges() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "t_prev": np.empty(0, dtype=np.int64),
            "id_prev": np.empty(0, dtype=np.int64),
            "t_next": np.empty(0, dtype=np.int64),
            "id_next": np.empty(0, dtype=np.int64),
            "weight": np.empty(0, dtype=np.float64),
        }
    )


def _owners_of(
    edges: pd.DataFrame, centroids: pd.DataFrame, plan: TilePlan, which: str
) -> np.ndarray:
    """The owner tile of each edge's earlier (``which="prev"``) or later (``"next"``) cell."""
    keys = pd.MultiIndex.from_frame(edges[[f"t_{which}", f"id_{which}"]])
    place = centroids.set_index(["t", "nucleus_id"])[["row", "col"]]
    found = place.reindex(keys)
    if found["row"].isna().any():
        missing = edges[found["row"].isna().to_numpy()].iloc[0]
        raise ValueError(
            f"an edge names the cell (t={int(missing[f't_{which}'])}, id={int(missing[f'id_{which}'])}), which has "
            "no centroid in the table, so no tile owns it"
        )
    return plan.owners(found["row"].to_numpy(), found["col"].to_numpy())


def stitch(
    tile_edges: Sequence[pd.DataFrame], centroids: pd.DataFrame, plan: TilePlan
) -> tuple[pd.DataFrame, int]:
    """One edge table from the tiles' own, and the number of cells that were left with two parents.

    ``tile_edges[k]`` is tile *k*'s edge table in whole-stack frame indices and field label values (labels are
    never relabelled, so the tiles agree on them). An edge is kept only from the tile that owns the centroid of
    its earlier cell. A cell then left with more than one kept edge keeps one: the highest ``weight`` (NaN
    counting as lowest), then the edge from the tile that owns the **later** cell's centroid, then the lowest
    tile index. A cell with two *children* is a division and is untouched. The table is sorted by ``t_next``,
    ``id_next``.
    """
    if len(tile_edges) != plan.rows * plan.cols:
        raise ValueError(
            f"stitch was given {len(tile_edges)} edge tables for a {plan.rows} × {plan.cols} plan of "
            f"{plan.rows * plan.cols} tiles; there must be one per tile, in tile order"
        )
    kept: list[pd.DataFrame] = []
    for k, table in enumerate(tile_edges):
        if len(table) == 0:
            continue
        table = table[list(EDGE_COLUMNS)].astype(
            {"t_prev": np.int64, "id_prev": np.int64, "t_next": np.int64, "id_next": np.int64, "weight": np.float64}
        )
        table = table.drop_duplicates()  # a link a tile lists twice is one link, not two parents
        mine = table[_owners_of(table, centroids, plan, "prev") == k].copy()
        if len(mine) == 0:
            continue
        mine["tile"] = k
        mine["later_owned"] = _owners_of(mine, centroids, plan, "next") == k
        kept.append(mine)
    if not kept:
        return _empty_edges(), 0
    both = pd.concat(kept, ignore_index=True)
    n_conflicts = int((both.groupby(["t_next", "id_next"]).size() > 1).sum())
    ranked = both.sort_values(
        ["weight", "later_owned", "tile"], ascending=[False, False, True], na_position="last", kind="stable"
    )
    one = ranked.drop_duplicates(["t_next", "id_next"], keep="first")
    out = one[list(EDGE_COLUMNS)].sort_values(["t_next", "id_next"], kind="stable").reset_index(drop=True)
    return out, n_conflicts


def weights_root() -> Path:
    """The folder that holds every model's weights: ``$ALLWELL_TRACK_WEIGHTS`` when set and not blank, else
    :data:`WEIGHTS_DIR`, with ``~`` expanded. Not resolved and not created."""
    raw = os.environ.get(WEIGHTS_ENV, "")
    return Path(os.path.expanduser(raw if raw.strip() else WEIGHTS_DIR))


#: The files ``Trackastra.from_pretrained`` reads from a model's folder (``model_api.py`` ``from_folder`` and
#: ``model.py`` ``from_folder``); it skips its download when the folder exists, so a folder without all three
#: would fail at the first tracked well.
REQUIRED_WEIGHT_FILES: tuple[str, ...] = ("config.yaml", "model.pt", "train_config.yaml")

#: What :func:`fetch_weights` leaves in a model's folder: the size of each weight file it saw whole. A dot file, so it
#: is not itself a weight and not part of :func:`weights_hash`.
SIZES_NAME = ".allwell_sizes.json"

#: What :func:`fetch_weights` prints when another fetch holds the weights root's lock.
WAITING_LINE = "Another download is going: waiting for it to finish."

#: The ``errno`` values with which a folder refuses to be written.
_UNWRITABLE = frozenset({errno.EROFS, errno.EACCES, errno.EPERM})


def _weight_files(folder: Path) -> list[tuple[str, Path]]:
    """Each regular file under *folder* at any depth, as ``(POSIX relative path, path)`` in ascending path order.

    Files and folders whose name starts with ``.`` (``.DS_Store``, a downloader's ``.tmp``) are not weights and are
    skipped. Symbolic links are followed, so a linked sub-folder's files count; a folder reached a second time
    through a link is not walked again, so a link loop ends.
    """
    found: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for here, dirs, names in os.walk(folder, followlinks=True):
        real = os.path.realpath(here)
        if real in seen:
            dirs[:] = []
            continue
        seen.add(real)
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in names:
            path = Path(here) / name
            if not name.startswith(".") and path.is_file():
                found.append((path.relative_to(folder).as_posix(), path))
    return sorted(found, key=lambda pair: pair[0])


def _weights_missing(model: str) -> str:
    """The sentence for a model that is not there, naming where it was looked for and how to set it up."""
    return f"weights for {model} are not on {place_name()}: {setup_hint()}"


def _folder_fault(folder: Path) -> str | None:
    """``None`` when *folder* is a complete model folder (each of :data:`REQUIRED_WEIGHT_FILES` a regular file
    directly inside it), else what to add to :func:`_weights_missing`: empty for a folder that is not there."""
    present = folder.is_dir() and bool(_weight_files(folder))
    lacking = [n for n in REQUIRED_WEIGHT_FILES if not (folder / n).is_file()]
    if present and not lacking:
        cut = _cut_file(folder)
        return None if cut is None else f" (the folder {folder} holds a {cut} that is not whole; delete it)"
    if present:
        return f" (the folder {folder} lacks {', '.join(lacking)}; delete it)"
    if folder.is_dir():
        return f" (the folder {folder} holds no weights; delete it)"
    return ""


def _cut_file(folder: Path) -> str | None:
    """The first file of *folder*'s record of sizes (:data:`SIZES_NAME`) that is missing or of another size, else
    ``None``. A folder with no record, or one that cannot be read as a record, is taken as it is. Nothing is loaded or
    hashed."""
    record = folder / SIZES_NAME
    if not record.is_file():
        return None
    try:
        recorded = json.loads(record.read_text(encoding="utf-8"))
        for relative, size in recorded.items():
            path = folder / relative
            if not path.is_file() or path.stat().st_size != size:
                return relative
    except (OSError, ValueError, AttributeError):
        swallowed(f"the record of sizes {record} could not be read")
    return None


def _record_sizes(folder: Path) -> None:
    """Note in *folder* how large each of its weight files is, once. A folder that cannot be written keeps none."""
    record = folder / SIZES_NAME
    if record.exists():
        return
    with swallow(f"the sizes of the weights in {folder} could not be recorded"):
        write_json_atomic(record, {relative: path.stat().st_size for relative, path in _weight_files(folder)})


def weights_path(model: str) -> Path:
    """The folder of *model*'s weights, which must hold each of :data:`REQUIRED_WEIGHT_FILES` as a regular file
    directly inside it (see :func:`_weight_files` for what else counts as a weight).

    Raises ``ValueError`` for a model not in :data:`MODELS` and :class:`TrackingUnavailable` for a missing,
    empty or incomplete folder; for the last two the message names the folder (and the files it lacks), which
    :func:`fetch_weights` replaces (Trackastra skips its download when the folder exists, so an empty or
    half-filled one would never be completed). Creates nothing and imports nothing heavy.
    """
    if model not in MODELS:
        raise ValueError(f"unknown tracking model {model!r}; the models are {', '.join(MODELS)}")
    folder = weights_root() / model
    fault = _folder_fault(folder)
    if fault is None:
        return folder
    raise TrackingUnavailable(_weights_missing(model) + fault)


def weights_hash(model: str) -> str:
    """The first 20 hex digits of a SHA-256 over *model*'s weights folder.

    For each file of :func:`_weight_files` in ascending order of its POSIX relative path, the bytes of
    ``"<n>\\n"`` where *n* is the byte length of the UTF-8 relative path, the relative path itself,
    ``"\\n<size>\\n"``, and then the file's *size* bytes. The length prefix makes the stream unambiguous: no
    file name can be read as a size and a content. Modification times and the folder's own location are not in it.
    """
    digest = hashlib.sha256()
    for relative, path in _weight_files(weights_path(model)):
        data = path.read_bytes()
        name = relative.encode("utf-8")
        digest.update(f"{len(name)}\n".encode() + name + f"\n{len(data)}\n".encode() + data)
    return digest.hexdigest()[:20]


def _remove(path: Path, *, inside: Path) -> None:
    """Remove the file, link or folder at *path*, which may be absent. A link is removed, never followed."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        safe_rmtree(path, inside=inside)


def _clear_staging(staging: Path) -> None:
    """Remove the download staging folder and what an interrupted fetch left in it. Its entries are removed with
    the staging folder as their root, so a weights root that is the home folder does not make this refuse."""
    if staging.is_dir() and not staging.is_symlink():
        for child in staging.iterdir():
            _remove(child, inside=staging)
        staging.rmdir()
    else:
        _remove(staging, inside=staging.parent)


def fetch_weights(models: Sequence[str] = MODELS) -> dict[str, str]:
    """Download each missing or unloadable model into the weights root and return ``{model: weights_hash(model)}``.

    The only function that downloads. A model whose folder is complete is loaded once and kept if that works, and
    when every model is, nothing is locked or written but the record of sizes (:data:`SIZES_NAME`), so a weights root
    that cannot be written is enough. Any other model is downloaded, under the root's lock and after looking at it
    again, into a staging folder beside the models, with the temporary directory moved there too, so Trackastra's
    final move is a rename on one disk; only a staged model that loaded and is complete replaces the old folder. A
    download that is cut short therefore leaves no model folder behind that reads as complete. ``download_dir`` is
    never a model's own folder: Trackastra puts a model in ``<download_dir>/<model name>``. One download runs at a
    time per weights root, and a second says that it is waiting. Raises :class:`TrackingUnavailable` when a
    downloaded model is missing or incomplete or the root cannot be written, and whatever Trackastra raises when it
    cannot fetch or load it.
    """
    from trackastra.model import Trackastra

    root = weights_root()
    wanted = [name for name in models if not _loads(Trackastra.from_pretrained, name, root)]
    if wanted:
        try:
            _download(Trackastra.from_pretrained, wanted, root)
        except OSError as err:
            if err.errno not in _UNWRITABLE or not str(err.filename or "").startswith(str(root)):
                raise
            raise TrackingUnavailable(f"the models cannot be downloaded into {root}, which cannot be written "
                                      f"({err.strerror})") from err
    for name in models:
        _record_sizes(root / name)
    return {name: weights_hash(name) for name in models}


def _loads(load: Callable[..., object], name: str, root: Path, *, level: int = logging.DEBUG) -> bool:
    """Whether the model *name* is in *root*, complete, and *load* reads it."""
    folder = root / name
    if _folder_fault(folder) is not None:
        return False
    try:
        load(name, device="cpu", download_dir=str(root))
    except Exception:  # a truncated file raises whatever Torch's reader raises
        swallowed(f"the {name} model in {folder} could not be loaded; downloading it again", level=level)
        return False
    return True


def _download(load: Callable[..., object], models: Sequence[str], root: Path) -> None:
    """Fetch *models* into *root* through a staging folder, one process at a time (see :func:`fetch_weights`)."""
    from pipeline.file_lock import exclusive_file_lock

    root.mkdir(parents=True, exist_ok=True)
    staging = root / f".incoming-{socket.gethostname()}"
    with exclusive_file_lock(root / ".fetch.lock", on_wait=lambda: print(WAITING_LINE, flush=True)):
        _clear_staging(staging)
        try:
            for name in models:
                folder = root / name
                if _loads(load, name, root, level=logging.WARNING):
                    continue          # another download brought it while this one waited
                staging.mkdir(exist_ok=True)
                previous, tempfile.tempdir = tempfile.tempdir, str(staging)
                try:
                    load(name, device="cpu", download_dir=str(staging))
                finally:
                    tempfile.tempdir = previous
                if _folder_fault(staging / name) is not None:
                    raise TrackingUnavailable(_weights_missing(name))
                _record_sizes(staging / name)
                _remove(folder, inside=root)
                os.replace(staging / name, folder)
        finally:
            with swallow(f"the download folder {staging} could not be removed", level=logging.WARNING):
                _clear_staging(staging)


#: The linking modes Trackastra's ``model.track`` offers, as the step passes them through.
MODES: tuple[str, ...] = ("greedy", "greedy_nodiv", "ilp")
DEVICES: tuple[str, ...] = ("auto", "cpu", "cuda")

#: Models already loaded in this process, keyed ``(model, device)``, so a well loads its model once.
_LOADED_MODELS: dict[tuple[str, str], object] = {}


class NoProgress:
    """A progress bar that draws nothing: Trackastra's ``progbar_class``, so its bars never reach the log.

    Trackastra 0.5.3 also calls ``tqdm`` directly in a few places (``tracking/tracking.py``, ``tracking/utils.py``);
    those bars go to standard error, which is not the progress channel, so they are left alone.

    It stands in for ``tqdm``: constructed with an iterable (and any keyword arguments), iterable, usable as a
    context manager, and answering every other method (``update``, ``set_postfix``, ``close``, ...) with nothing.
    """

    def __init__(self, iterable=None, *args, **kwargs):
        self._iterable = iterable

    def __iter__(self):
        return iter(self._iterable if self._iterable is not None else ())

    def __len__(self) -> int:
        return len(self._iterable) if self._iterable is not None else 0

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args, **kwargs: None


def graph_to_edges(graph) -> pd.DataFrame:
    """The edge table of the graph ``model.track`` returns.

    Each graph edge ``(u, v)`` becomes ``t_prev`` / ``id_prev`` from node *u*'s ``time`` and ``label`` attributes
    and ``t_next`` / ``id_next`` from node *v*'s; node ids and node order are never used. ``weight`` is the
    edge's own ``weight`` attribute (Trackastra puts the link probability there; its nodes all carry a constant
    ``weight`` of 1, which is not a score and is never read), else NaN. Raises
    :class:`pipeline.track_tables.TrackFormatError` for an edge that does not run forward in time.
    """
    rows = []
    for u, v, data in graph.edges(data=True):
        t_prev, t_next = int(graph.nodes[u]["time"]), int(graph.nodes[v]["time"])
        id_prev, id_next = int(graph.nodes[u]["label"]), int(graph.nodes[v]["label"])
        if not t_next > t_prev:
            raise tt.TrackFormatError(
                f"the linker returned an edge from frame {t_prev} (label {id_prev}) to frame {t_next} "
                f"(label {id_next}), which does not run forward in time"
            )
        weight = data.get("weight")
        rows.append((t_prev, id_prev, t_next, id_next, float("nan") if weight is None else float(weight)))
    if not rows:
        return _empty_edges()
    return pd.DataFrame(rows, columns=list(EDGE_COLUMNS)).astype(
        {"t_prev": np.int64, "id_prev": np.int64, "t_next": np.int64, "id_next": np.int64, "weight": np.float64}
    )


def link_stack(images: np.ndarray, labels: np.ndarray, *, mode: str, model: str, device: str = "auto") -> pd.DataFrame:
    """Link a ``(T, Y, X)`` or ``(T, Z, Y, X)`` stack with Trackastra and return its edge table (frame indices are
    positions in the stack given, label values are the ``nucleus_id``). A 4-D stack needs a model of
    :data:`VOLUME_MODELS`; any other raises :class:`pipeline.track_tables.TrackingRefused` naming it, before the
    weights are read.

    The only function that imports Trackastra and Torch to link (the other import of Trackastra is
    :func:`fetch_weights`, the only one that downloads): :func:`weights_path` is asked first, so a host with no
    weights raises :class:`TrackingUnavailable` before anything is imported or any socket is opened. A step that
    links one run of a field split at a gap adds the run's first frame's position in the field to the returned
    frame indices itself.
    """
    if mode not in MODES:
        raise ValueError(f"unknown tracking mode {mode!r}; the modes are {', '.join(MODES)}")
    if device not in DEVICES:
        raise ValueError(f"unknown tracking device {device!r}; the devices are {', '.join(DEVICES)}")
    if np.ndim(labels) == 4 and model not in VOLUME_MODELS:
        raise tt.TrackingRefused(f"The {MODEL_LABELS.get(model, model)} model links 2-D images only and cannot link a "
                                 "whole volume.")
    weights_path(model)
    try:
        import torch
    except ImportError as err:
        raise TrackingUnavailable(f"the tracking environment cannot import torch: {setup_hint()}") from err
    try:
        from trackastra.model import Trackastra
    except ImportError as err:
        raise TrackingUnavailable(f"the tracking environment cannot import trackastra: {setup_hint()}") from err
    if mode == "ilp":
        # model.track imports trackastra.tracking.ilp only for this mode, and that imports motile (and through it
        # ilpy and the SCIP solver); without this the failure would escape as a bare ModuleNotFoundError.
        try:
            import motile  # noqa: F401
        except ImportError as err:
            raise TrackingUnavailable(
                f"the tracking environment cannot import motile (needed for mode ilp): {setup_hint()}"
            ) from err
    if device == "cuda" and not torch.cuda.is_available():
        # Trackastra falls back to the CPU by itself; the cache key and the record would then say cuda.
        raise TrackingUnavailable("cuda was asked for but this host has no usable GPU")
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if (model, device) not in _LOADED_MODELS:
        _LOADED_MODELS[(model, device)] = Trackastra.from_pretrained(
            model, device=device, download_dir=str(weights_root())
        )
    graph = _LOADED_MODELS[(model, device)].track(images, labels, mode=mode, progbar_class=NoProgress)[0]
    return graph_to_edges(graph)


def edges_to_links(
    edges: pd.DataFrame, cell_ids: Sequence[np.ndarray], timepoints: Sequence[str], fov: str
) -> pd.DataFrame:
    """The link table's key and link columns, one row for **every** cell, whether or not an edge names it.

    ``cell_ids[t]`` is the sorted array of label values in the **uncorrected** ``labels[t]`` and ``timepoints[t]``
    is that frame's token. A cell that is some edge's ``(t_next, id_next)`` gets ``prev_timepoint`` and
    ``prev_nucleus_id`` from it; every other cell, including one Trackastra left out of its graph, has both
    missing. Raises :class:`pipeline.track_tables.TrackFormatError` when an edge names a cell the masks do not
    hold, or when a cell is the later cell of two edges.
    """
    if len(timepoints) != len(cell_ids):
        raise ValueError(f"{len(cell_ids)} frames of cell ids but {len(timepoints)} timepoints")
    frames = [np.unique(np.asarray(ids, dtype=np.int64)) for ids in cell_ids]
    for t, ids in enumerate(frames):
        if len(ids) and ids[0] <= 0:
            raise tt.TrackFormatError(
                f"frame {timepoints[t]} of field {fov!r} lists the cell id {int(ids[0])}; cell ids are positive"
            )
    t_all = np.repeat(np.arange(len(frames), dtype=np.int64), [len(ids) for ids in frames])
    id_all = np.concatenate(frames) if frames else np.empty(0, dtype=np.int64)
    cells = pd.MultiIndex.from_arrays([t_all, id_all])

    def locate(side: str) -> np.ndarray:
        found = cells.get_indexer(pd.MultiIndex.from_arrays([edges[f"t_{side}"], edges[f"id_{side}"]]))
        if (found < 0).any():
            bad = edges.iloc[int(np.flatnonzero(found < 0)[0])]
            t, i = int(bad[f"t_{side}"]), int(bad[f"id_{side}"])
            when = timepoints[t] if 0 <= t < len(timepoints) else f"frame {t}"
            raise tt.TrackFormatError(
                f"the linker named the cell {tt.cell_text(fov, when, i)}, which the masks do not hold"
            )
        return found

    later = locate("next")
    locate("prev")  # an edge from a cell the masks do not hold is refused as well
    twice = pd.Series(later).duplicated(keep=False).to_numpy()
    if twice.any():
        bad = edges.iloc[int(np.flatnonzero(twice)[0])]
        raise tt.TrackFormatError(
            f"the cell {tt.cell_text(fov, timepoints[int(bad['t_next'])], int(bad['id_next']))} is the later "
            "cell of two links"
        )
    prev_t = np.full(len(cells), -1, dtype=np.int64)
    prev_id = np.zeros(len(cells), dtype=np.int64)
    prev_t[later] = edges["t_prev"].to_numpy(dtype=np.int64)
    prev_id[later] = edges["id_prev"].to_numpy(dtype=np.int64)
    linked = prev_t >= 0
    names = np.asarray(list(timepoints), dtype=object)
    prev_tp = pd.Series(pd.array([None] * len(cells), dtype="string"))
    prev_tp[linked] = names[prev_t[linked]]
    prev_nid = pd.Series(pd.array([pd.NA] * len(cells), dtype="Int64"))
    prev_nid[linked] = prev_id[linked]
    return pd.DataFrame(
        {
            "fov": pd.Series([fov] * len(cells), dtype="string"),
            "timepoint": pd.Series(names[t_all] if len(cells) else [], dtype="string"),
            "nucleus_id": pd.Series(id_all, dtype="Int64"),
            "prev_timepoint": prev_tp,
            "prev_nucleus_id": prev_nid,
        }
    )


#: The self-test's discs: ``(row, column)`` of each frame-0 centre, the move each makes, and the label it carries in
#: frame 1. Frame 0 labels the discs 1 to 6 in this order. The frame-1 labels are a permutation, so pairing by label
#: value is wrong for every disc, and the moves are small against the spacing, so pairing by position is right.
_SELFTEST_CENTRES = ((20, 20), (20, 64), (20, 108), (64, 30), (64, 98), (108, 64))
_SELFTEST_MOVES = ((3, 0), (0, 4), (-2, 2), (5, 0), (0, -5), (-3, -3))
_SELFTEST_LABELS_1 = (4, 6, 1, 5, 2, 3)
_SELFTEST_RADIUS = 6
#: The modes the self-test must pass on 2-D frames, linked with ``general_2d``. ``greedy_nodiv`` is left out because it runs
#: the same ``track_greedy`` with ``allow_divisions=False``, so ``greedy`` already exercises its code. ``ctc`` is self-tested
#: on the 3-D case only (:data:`SELFTEST_VOLUME_MODE`); a 2-D run asked for ``ctc`` is not self-tested with it.
SELFTEST_MODES: tuple[str, ...] = ("greedy", "ilp")
#: The self-test's key for the 3-D case, which links :func:`selftest_frames_3d` with :data:`VOLUME_MODEL`; the marker holds
#: it beside :data:`SELFTEST_MODES`, and ``services.remote_conda.TRACK_VOLUME_SELFTEST_MODE`` must equal it.
SELFTEST_VOLUME_MODE = "volume"
#: The marker's file name, in the env's prefix; ``services.remote_conda.TRACK_SELFTEST_MARKER`` must equal it
#: (``tests/test_track_env_readiness.py`` holds the pair).
SELFTEST_MARKER_NAME = ".allwell_track_selftest"
#: The distributions whose versions the marker records; ``services.remote_conda.TRACK_MARKER_DISTS`` must equal it.
SELFTEST_DISTS: tuple[str, ...] = ("trackastra", "motile", "torch")


def selftest_frames() -> tuple[np.ndarray, np.ndarray, dict[int, int]]:
    """``(images, labels, expected)``: two 128 x 128 frames of six discs, the second moved and relabelled.

    ``labels`` is ``int32`` and ``images`` ``float32`` (1000 inside a disc, 100 outside). ``expected`` maps each
    frame-1 label to its frame-0 label, and is not the identity for any label.
    """
    rows, cols = np.mgrid[0:128, 0:128]
    labels = np.zeros((2, 128, 128), dtype=np.int32)
    for k, (r0, c0) in enumerate(_SELFTEST_CENTRES):
        dr, dc = _SELFTEST_MOVES[k]
        labels[0][(rows - r0) ** 2 + (cols - c0) ** 2 <= _SELFTEST_RADIUS**2] = k + 1
        labels[1][(rows - r0 - dr) ** 2 + (cols - c0 - dc) ** 2 <= _SELFTEST_RADIUS**2] = _SELFTEST_LABELS_1[k]
    images = np.where(labels > 0, 1000.0, 100.0).astype(np.float32)
    expected = {_SELFTEST_LABELS_1[k]: k + 1 for k in range(len(_SELFTEST_CENTRES))}
    return images, labels, expected


def selftest_frames_3d() -> tuple[np.ndarray, np.ndarray, dict[int, int]]:
    """``(images, labels, expected)``: two ``(5, 128, 128)`` frames, stacked as ``(2, 5, 128, 128)``, of six balls that
    each span planes 1 to 3, the second frame moved and relabelled as :func:`selftest_frames` does (a permutation, so
    pairing by label is wrong for every ball and pairing by position right).

    ``labels`` is ``int32`` and ``images`` ``float32`` (1000 inside a ball, 100 outside). ``expected`` maps each
    frame-1 label to its frame-0 label, and is not the identity for any label.
    """
    flat_images, flat_labels, expected = selftest_frames()
    labels = np.zeros((2, 5, 128, 128), dtype=np.int32)
    labels[:, 1:4] = flat_labels[:, None]
    images = np.where(labels > 0, 1000.0, 100.0).astype(np.float32)
    return images, labels, expected


def _failure_text(err: BaseException) -> str:
    """``"<Type>: <message>"``: what a failing mode's result says."""
    return "{}: {}".format(type(err).__name__, err)


def self_test(modes: Sequence[str] = SELFTEST_MODES, *, device: str = "cpu") -> dict[str, str]:
    """Link the synthetic stack in each mode: ``"ok"``, ``"wrong pairing: <pairs found>"`` or ``"<Type>: <message>"``.

    Never raises for a failing mode: the reason is the value, so a caller can say why.
    """
    images, labels, expected = selftest_frames()
    images_3d, labels_3d, _ = selftest_frames_3d()
    results: dict[str, str] = {}
    for mode in modes:
        if mode == SELFTEST_VOLUME_MODE:
            results[mode] = _selftest_pairing(images_3d, labels_3d, expected, mode="greedy", model=VOLUME_MODEL, device=device)
        else:
            results[mode] = _selftest_pairing(images, labels, expected, mode=mode, model="general_2d", device=device)
    return results


def _selftest_pairing(images: np.ndarray, labels: np.ndarray, expected: Mapping[int, int], **link) -> str:
    """``"ok"`` when linking the stack pairs every frame-1 cell with its frame-0 cell, else the reason it did not."""
    wanted = sorted((0, prev, 1, nxt) for nxt, prev in expected.items())
    try:
        edges = linked(images, labels, **link)
    except Exception as err:  # the contract: a failing mode is a result, and its reason is kept
        return _failure_text(err)
    found = sorted(tuple(int(v) for v in row) for row in edges[["t_prev", "id_prev", "t_next", "id_next"]].to_numpy())
    return "ok" if found == wanted else f"wrong pairing: {found} (t_prev, id_prev, t_next, id_next), wanted {wanted}"


def linker_versions() -> dict[str, str]:
    """Installed version of each distribution the marker names; ``""`` for one that is not installed."""
    versions: dict[str, str] = {}
    for name in SELFTEST_DISTS:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = ""
    return versions


def write_selftest_marker(
    path: Path, results: Mapping[str, str], versions: Mapping[str, str], *, device: str = "cpu"
) -> bool:
    """Record a passing self-test at *path*; an existing marker is removed first, so a failure leaves none.

    Returns ``False`` and writes nothing unless every result is ``"ok"`` (and there is at least one).
    """
    Path(path).unlink(missing_ok=True)
    if not results or any(v != "ok" for v in results.values()):
        return False
    write_json_atomic(path, {
        "format_version": 1,
        "result": "ok",
        "modes": dict(results),
        "versions": dict(versions),
        "device": device,
        "written_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    return True


# --------------------------------------------------------------------------------------------------------------
# The command: one field, one well, and the command line
# --------------------------------------------------------------------------------------------------------------

#: What the step prints before each field, and after the last; ``analyze``'s progress parser reads both.
PROGRESS_FIELD = "Well {well}: tracking field {i} of {n}"
PROGRESS_DONE = "Well {well}: tracked {k} of {n} fields"

_LINK_ROW_COLUMNS = list(tt.LINK_KEY_COLUMNS + tt.LINK_STORED_COLUMNS)


@contextlib.contextmanager
def _stdout_to_stderr() -> Iterator[None]:
    """Standard output is the progress channel, so what a library prints while it runs goes to standard error.

    Moves ``sys.stdout`` and the stream of every root-logger handler that writes to it, and puts both back in a
    ``finally``. Output written straight to file descriptor 1 by native code is not moved.
    """
    real = sys.stdout
    moved = [
        h for h in logging.getLogger().handlers
        if isinstance(h, logging.StreamHandler) and getattr(h, "stream", None) is real
    ]
    real.flush()
    sys.stdout = sys.stderr
    for handler in moved:
        handler.setStream(sys.stderr)
    try:
        yield
    finally:
        sys.stdout = real
        for handler in moved:
            handler.setStream(real)


def linked(images: np.ndarray, labels: np.ndarray, **kwargs) -> pd.DataFrame:
    """:func:`link_stack` with its standard output moved to standard error: the one call into Trackastra."""
    with _stdout_to_stderr():
        return link_stack(images, labels, **kwargs)


def _link_runs(
    stacks: FieldStacks,
    corrected_labels: np.ndarray,
    corrected_images: np.ndarray,
    runs: Sequence[Sequence[str]],
    plan: TilePlan | None,
    corrected_centroids: pd.DataFrame,
    *,
    mode: str,
    model: str,
    device: str,
) -> tuple[pd.DataFrame, int]:
    """The field's edge table (frame indices are positions in the whole stack) and the stitch's conflict count.

    Each run of consecutive well timepoints is linked on its own, whole or one window at a time and stitched,
    so no edge joins two runs.
    """
    position = {token: k for k, token in enumerate(stacks.timepoints)}
    parts: list[pd.DataFrame] = []
    conflicts = 0
    for run in runs:
        if len(run) < 2:
            continue
        first, last = position[run[0]], position[run[-1]] + 1
        if plan is None:
            found = linked(
                corrected_images[first:last], corrected_labels[first:last], mode=mode, model=model, device=device
            )
            found = found.assign(t_prev=found["t_prev"] + first, t_next=found["t_next"] + first)
        else:
            tiles: list[pd.DataFrame] = []
            in_run = (corrected_centroids["t"] >= first) & (corrected_centroids["t"] < last)
            run_centroids = corrected_centroids[in_run].assign(t=lambda c: c["t"] - first)
            for index in range(plan.rows * plan.cols):
                crop = tile_labels(
                    corrected_labels[first:last], run_centroids, plan, index
                )
                if not crop.any():
                    tiles.append(_empty_edges())
                    continue
                row0, row1, col0, col1 = plan.window(index)
                tile = linked(
                    corrected_images[first:last, ..., row0:row1, col0:col1], crop, mode=mode, model=model, device=device
                )
                tiles.append(tile.assign(t_prev=tile["t_prev"] + first, t_next=tile["t_next"] + first))
            found, extra = stitch(tiles, corrected_centroids, plan)
            conflicts += extra
        if len(found):
            parts.append(found)
    return (pd.concat(parts, ignore_index=True) if parts else _empty_edges()), conflicts


def _plane_index_by_timepoint(stacks: FieldStacks) -> dict[str, int] | None:
    """``{timepoint: plane index}`` for the frames that are one plane of their member, ``None`` when none is
    (every frame a projection, or 2-D input). What a film of the field shows, for a reader that says which plane."""
    found = {
        token: int(index) for token, index in zip(stacks.timepoints, stacks.plane_indices) if index is not None
    }
    return found or None


def _drift_masks(labels: np.ndarray) -> np.ndarray:
    """What :func:`estimate_drift` is given: *labels* itself for ``(T, Y, X)``, and for ``(T, Z, Y, X)`` the XY masks
    (:func:`pipeline.zstack_cells.footprint_union` of each frame), a ``(T, Y, X)`` boolean stack. Drift is estimated and corrected in XY only: the
    projection is of the masks, whichever plane a cell is on, so a cell that moves between planes is still the
    same footprint, and Z is never registered (the record says so: ``parameters["drift_axes"]``)."""
    from pipeline.zstack_cells import footprint_union

    labels = np.asarray(labels)
    return np.stack([footprint_union(frame) for frame in labels]) if labels.ndim == 4 else labels


def resident_bytes(stacks: FieldStacks, drift_correction: bool) -> int:
    """What a streamed volume field holds in memory whatever window the linker is given, counted from its shape.

    Drift correction builds the ``(T, Y, X)`` boolean stack of footprint masks (:func:`_drift_masks`, one byte a
    pixel) and, a frame at a time, the ``(Z, Y, X)`` boolean copy of a frame's labels that
    :func:`pipeline.zstack_cells.footprint_union` reduces to one footprint. Both are counted against the limit before
    the window is sized, although the masks are let go once the drift is estimated, because nothing here knows when the
    allocator hands those pages back. A run without drift correction builds neither, and this is 0.
    """
    if not drift_correction:
        return 0
    frames, depth, rows, cols = (int(n) for n in stacks.labels.shape)
    return (frames + depth) * rows * cols


def track_field(
    stacks: FieldStacks,
    well_timepoints: Sequence[str],
    *,
    mode: str,
    model: str,
    drift_correction: bool,
    device: str = "auto",
    max_cells: int = tt.TILE_MAX_CELLS,
    scratch: FieldScratch | None = None,
    limit: int | None = None,
) -> tuple[pd.DataFrame, dict]:
    """One field's link table (the key and stored columns, one row per mask) and its record entry.

    The entry is a ``tracked`` one without ``labels_digest``, which the caller knows and adds. Drift is estimated on
    the whole stack and removed before tiling and linking; the recorded positions are the **uncorrected**
    centroids plus the drift. For a volume field the drift is estimated on the projected masks and applied to
    every plane (XY only, :func:`_drift_masks`), and the volume is linked whole or tile by tile (:func:`link_stack`). :class:`FieldSkipped` (no cell at all, or too dense to tile) and
    :class:`pipeline.track_tables.TrackingRefused` (a nucleus id that does not fit a node id) propagate.

    A *streamed* field (:attr:`FieldStacks.streamed`) has its stacks on disk: the drift-corrected stacks are written to
    *scratch* (required) one frame at a time, and the linker is given windows sliced from the files. What is resident is
    then one window's :data:`LINK_BYTES_PER_VOXEL`, so the grid is made fine enough that the largest window costs no
    more than *limit* (:func:`stack_limit_bytes` when ``None``) less :func:`resident_bytes`, or the field is skipped
    with the figure (:func:`plan_tiles`).

    **The figure is a floor.** It counts the allocations that can be counted from the shape: the window's
    :data:`LINK_BYTES_PER_VOXEL` and the drift masks. It does not count the per-frame transient of :func:`cell_centroids`
    (about 69 bytes for each foreground voxel of a frame), Trackastra's own passes over the window, or the interpreter and
    Torch (together 1.4 GB of host memory for the whole process on the CHO volumes, :func:`field_memory_bytes`). A field the
    figure admits can therefore still run a host out of memory when ``ALLWELL_TRACK_MAX_STACK_GB``
    is set near what the host has; the default takes half of what is available.
    """
    n_frames = stacks.labels.shape[0]
    top = int(stacks.labels.max()) if stacks.labels.size else 0
    tt.check_ids_fit(top, tt.NODE_ID_BASE, fov=stacks.fov)
    if top <= 0:
        raise FieldSkipped(f"field {stacks.fov!r} has no cell in any of its frames")
    # What is resident depends on the shape alone, so a field whose masks by themselves reach the limit is skipped here,
    # before a mask is built, the drift estimated or a frame corrected; the window is sized from the rest below.
    total = resident = 0
    if stacks.streamed:
        total = stack_limit_bytes() if limit is None else limit
        resident = resident_bytes(stacks, drift_correction)
        if resident >= total:
            raise FieldSkipped(
                f"too large to track: the masks drift correction needs come to {_size_text(resident)} alone, and the "
                f"limit here is {_size_text(total)} (ALLWELL_TRACK_MAX_STACK_GB); with drift correction off those masks are not built"
            )
    if drift_correction:
        drift, not_estimated = estimate_drift(_drift_masks(stacks.labels))
        corrected_labels, corrected_images, shifted_out = correct_stacks(
            stacks, drift, scratch if stacks.streamed else None
        )
    else:
        drift, not_estimated = np.zeros((n_frames, 2)), []
        corrected_labels, corrected_images, shifted_out = stacks.labels, stacks.images, 0
    raw_centroids = cell_centroids(stacks.labels, stacks.z_plane_indices)
    # a volume's also carries ``z`` (acquisition axis, as the per-cell CSV's centroid_z_index), which is stored as it is
    corrected_centroids = cell_centroids(corrected_labels, stacks.z_plane_indices)
    runs = split_at_gaps(stacks.timepoints, well_timepoints)
    budget = None
    if stacks.streamed:
        longest = max((len(run) for run in runs), default=1)
        budget = WindowBudget(
            total - resident, max(longest, 1) * int(stacks.labels.shape[1]) * LINK_BYTES_PER_VOXEL
        )
    plan = plan_tiles(corrected_centroids, stacks.shape_px, max_cells=max_cells, budget=budget)
    edges, conflicts = _link_runs(
        stacks, corrected_labels, corrected_images, runs, plan, corrected_centroids,
        mode=mode, model=model, device=device,
    )
    cell_ids = [np.unique(frame[frame > 0]) for frame in stacks.labels]
    links = edges_to_links(edges, cell_ids, stacks.timepoints, stacks.fov)
    drift_by_timepoint = {
        token: [float(drift[t, 0]), float(drift[t, 1])] for t, token in enumerate(stacks.timepoints)
    }
    centre = pd.DataFrame(
        {
            "fov": pd.Series([stacks.fov] * len(raw_centroids), dtype="string"),
            "timepoint": pd.Series([stacks.timepoints[t] for t in raw_centroids["t"]], dtype="string"),
            "nucleus_id": raw_centroids["nucleus_id"].astype("Int64"),
            "row": raw_centroids["row"],
            "col": raw_centroids["col"],
            # the voxel mean of each cell's acquisition indices, stored as ``z_index``: no mapping, no np.interp
            **({"z": raw_centroids["z"]} if stacks.is_volume else {}),
        }
    )
    links = tt.add_positions(links, centre, {stacks.fov: drift_by_timepoint})
    has_prev = links["prev_nucleus_id"].notna()
    named = set(zip(links.loc[has_prev, "prev_timepoint"], links.loc[has_prev, "prev_nucleus_id"].astype(int)))
    is_named = pd.Series(
        [(t, int(i)) in named for t, i in zip(links["timepoint"], links["nucleus_id"])], index=links.index
    )
    entry = {
        "status": "tracked",
        "reason": None,
        "timepoints": list(stacks.timepoints),
        "gaps": field_gaps(stacks.timepoints, well_timepoints),
        "shape_px": [int(stacks.shape_px[0]), int(stacks.shape_px[1])],
        "drift": drift_by_timepoint,
        "drift_not_estimated": [stacks.timepoints[t] for t in not_estimated],
        "tiling": (
            None if plan is None else {"rows": plan.rows, "cols": plan.cols, "overlap_px": plan.overlap_px}
        ),
        "n_cells": int(len(links)),
        "n_unlinked": int((~has_prev & ~is_named).sum()),
        "n_two_parent_conflicts": int(conflicts),
        "n_cells_shifted_out": int(shifted_out),
        "z_planes": int(stacks.z_planes),
        "plane_index_by_timepoint": _plane_index_by_timepoint(stacks),
        "shape_vox": [int(stacks.labels.shape[1]), int(stacks.shape_px[0]), int(stacks.shape_px[1])]
        if stacks.is_volume else None,
    }
    return links, entry


#: The handlings under which a phase channel takes its own best-focus plane (a projection of brightfield is not an
#: image anyone reads); ``plane`` names the plane for every channel alike.
_PHASE_PLANE_HANDLINGS = ("max", "mean", "best_focus")


def z_provenance(z_spec, phase_plane: bool) -> dict:
    """The record's ``provenance["z"]``: what the raw frames handed to the linker were read under.

    Always a dict, never ``None``, so the reuse check can compare it: ``{"handling", "plane_index", "range_index"
    ([A, B] or ``None``), "step_every" (1 when unset), "phase_plane"}``. *z_spec* is the run's
    :class:`pipeline.zstack.ZSpec` or ``None`` for a run with no handling. ``phase_plane`` says the nuclear frame
    took the phase channel's own plane; it is ``True`` only where that changes the frame (under ``max``, ``mean`` and
    ``best_focus``), so a handling with no such rule has one spelling whatever channel the nuclear slot holds.
    """
    handling = getattr(z_spec, "handling", None)
    if handling is None:
        return {"handling": None, "plane_index": None, "range_index": None, "step_every": 1, "phase_plane": False}
    rng = z_spec.range_index
    return {
        "handling": handling,
        "plane_index": z_spec.plane_index,
        "range_index": None if rng is None else [int(rng[0]), int(rng[1])],
        "step_every": int(z_spec.step_every),
        "phase_plane": bool(phase_plane) and handling in _PHASE_PLANE_HANDLINGS,
    }


def z_spec_from_record(record: Mapping) -> tuple[object, bool]:
    """The :class:`pipeline.zstack.ZSpec` and the phase flag a record's ``provenance["z"]`` describes.

    ``(None, False)`` for a record with no ``z`` (a well the launcher did not track) and for a run with no handling. The pair is what
    :func:`read_field_stacks` is given to read the frames as the step saw them, for a reader that shows them.
    """
    from pipeline.zstack import ZSpec

    z = (record.get("provenance") or {}).get("z")
    spec = ZSpec.from_block(z)
    if spec is None:
        return None, False
    return spec, bool(z.get("phase_plane"))


def _well_record(
    *,
    well: str,
    well_timepoints: Sequence[str],
    schema: str,
    sep: str,
    nuclear_token: str,
    mode: str,
    model: str,
    drift_correction: bool,
    weights: str | None,
    version: str,
    interval_min: float | None,
    tile_max_cells: int,
    z: Mapping,
    scales: Mapping,
    fields: Mapping[str, Mapping],
) -> dict:
    return tt.build_record(
        well=well,
        well_timepoints=well_timepoints,
        provenance={
            "mode": mode,
            "model": model,
            "drift_correction": bool(drift_correction),
            "weights_hash": weights,
            "trackastra_version": version or None,
            "frame_interval_min": interval_min,
            "nuclear_token": nuclear_token,
            "z": dict(z),
        },
        parameters={
            "edge_margin_px": tt.EDGE_MARGIN_PX,
            "tile_max_cells": int(tile_max_cells),
            "node_id_base": tt.NODE_ID_BASE,
            "drift_sign": "corrected = raw + drift",
            "drift_axes": list(tt.DRIFT_AXES),
            "filename_schema": schema,
            "filename_sep": sep,
            "um_per_px": scales["um_per_px"],
            "um_per_plane_index": scales["um_per_plane_index"],
            "distances_3d_reason": scales["distances_3d_reason"],
        },
        fields=fields,
    )


def well_scales(
    in_zip: Path, well_timepoints: Sequence[str], *, volume: bool, entered_z_step_um: float | None = None,
    entered_pixel_size_um: float | None = None,
) -> dict:
    """The scales a well's distances are made in, from the acquisition record beside its input archive.

    ``{"um_per_px", "um_per_plane_index", "distances_3d_reason"}``, read once per well from ``<in_zip's folder>/
    acquisition.json`` (``util.acquisition_record.read_record_file``). ``um_per_px`` is the one pixel size the record gives for
    every timepoint of the well (:func:`util.acquisition_record.recorded_pixel_size_um`, the reading the run's own scale makes), unless
    the run's typed ``--pixel_size_um`` (*entered_pixel_size_um*) is given, which **wins** over the record's
    (:func:`util.acquisition_record.pixel_size_um_in_force`, the run's own rule); ``None`` when there is no record (it cannot be
    read: said on standard error), it states none and none was entered. The Tracking page reads this number back from the record.
    ``um_per_plane_index`` is micrometres between two **original** plane indices
    (:func:`util.acquisition_record.um_per_plane_index`, given *entered_z_step_um*, the Z step the run used, which counts only when the
    record states none; the acquired spacing: ``z_index`` counts original planes, and
    the stored step is that times the gap between kept planes); only a *volume* run has one. ``distances_3d_reason`` is ``None``
    for every run but a volume's, and for a volume's it is the sentence :func:`util.distances_3d_reason.reason_3d` gives for the
    scale that is missing (the Z step, the pixel size or both: the words the Spatial page uses), ``None`` when both are stated.

    None of the three is a reuse key and none is written into a table: the links and tracks files hold pixels and planes, and
    the micrometre columns are derived from these numbers on read, so a corrected pixel size takes effect without relinking.
    """
    from util.acquisition_record import (
        RECORD_FILENAME, AcquisitionRecordError, read_record_file, pixel_size_um_in_force,
        recorded_pixel_size_um, um_per_plane_index,
    )
    from util.distances_3d_reason import reason_3d

    path = Path(in_zip).parent / RECORD_FILENAME
    try:
        record = read_record_file(path)
    except AcquisitionRecordError as err:
        print(f"the acquisition record {path.name} is not used for distances in micrometres: {err}", file=sys.stderr)
        record = None
    recorded = recorded_pixel_size_um(record, well_timepoints)
    pixel = pixel_size_um_in_force(entered_pixel_size_um, recorded)
    plane = um_per_plane_index(record, entered_z_step_um) if volume else None
    return {
        "um_per_px": pixel,
        "um_per_plane_index": plane,
        "distances_3d_reason": reason_3d(no_step=plane is None, no_pixel=pixel is None) if volume else None,
    }


def _old_record(path: Path) -> dict | None:
    """The well's existing record, or ``None`` when there is none or it cannot be used (said in one line)."""
    if not path.exists():
        return None
    try:
        return tt.read_record(path)
    except (tt.TrackFormatError, tt.TrackFormatTooNew) as err:
        print(f"the earlier record {path.name} is not used and will be replaced: {err}", file=sys.stderr)
        return None


def _carried_rows(
    old_links: pd.DataFrame | None, old_record: dict, fov: str, *, volume: bool = False
) -> pd.DataFrame | None:
    """The stored columns of one field from the earlier links file, or ``None`` when they do not match its entry.

    A *volume* run's rows carry ``z_index`` too; an earlier links file without it cannot be carried, and the field is linked
    again."""
    if old_links is None:
        return None
    columns = _LINK_ROW_COLUMNS + (list(tt.LINK_OPTIONAL_COLUMNS) if volume else [])
    if any(c not in old_links.columns for c in columns):
        return None
    rows = old_links[old_links["fov"].astype(str) == fov][columns]
    if len(rows) == 0 or len(rows) != old_record["fields"][fov].get("n_cells"):
        return None
    return rows.reset_index(drop=True)


def _track_one_field(
    in_zip: Path, out_zip: Path, frames: WellFrames, fov: str, well_timepoints: Sequence[str], *,
    scratch: FieldScratch, z_spec, phase: bool, **track_kwargs,
) -> tuple[pd.DataFrame, dict]:
    """Read one field and link it: :func:`read_field_stacks` then :func:`track_field`.

    A function of its own so that the field's stacks, which are ``np.memmap`` files when it is streamed, are locals
    of this frame and no other: when it returns or raises they are let go, and the caller can remove the *scratch*
    folder (:meth:`FieldScratch.close`) with nothing still mapped. Read and tracked inside the caller's own frame, they
    would outlive the call and still be mapped when the folder is removed.
    """
    stacks = read_field_stacks(in_zip, out_zip, frames, fov, z_spec=z_spec, phase=phase, scratch=scratch)
    return track_field(stacks, well_timepoints, scratch=scratch, **track_kwargs)


def _environment_hider() -> Callable[[str], str]:
    """In an app run, what replaces this Python's folders in text that goes into a record or the log.

    A field's reason is part of the dataset and the interpreter's path is a setting of this computer (the launcher's
    :func:`pipeline.tracking_launch.environment_hider` does the same for what it records). ``sys.executable`` is not
    resolved, so a virtual environment is found under its own folder.
    """
    from pipeline.tracking_launch import environment_hider

    return environment_hider(sys.executable, sys.prefix, sys.base_prefix)


def track_well(
    *,
    in_zip: Path,
    out_zip: Path,
    tracks_dir: Path,
    well: str,
    schema: str,
    sep: str,
    nuclear_token: str,
    mode: str,
    model: str,
    drift_correction: bool,
    interval_min: float | None,
    device: str = "auto",
    tile_max_cells: int = tt.TILE_MAX_CELLS,
    exchange: Callable | None = None,
    z_spec=None,
    phase_token: str = "",
    z_step_um: float | None = None,
    pixel_size_um: float | None = None,
) -> dict:
    """Track every field of one well and write its files; returns the record written.

    A field whose recorded tracks are what this run would make again (:func:`pipeline.track_tables.field_is_current`,
    and the record's format and the field's gaps unchanged) keeps its stored link columns and its entry; the others
    are linked. Track numbers are derived once, over the whole well. Raises only for a fault outside any field (an
    archive that cannot be opened, a table that cannot be written): a field's own failure is its ``failed`` entry.
    :class:`TrackingUnavailable` from the weights or the linker ends the well with a record in which every field
    is ``skipped``, and no tables.

    *z_spec* is the run's Z request (:class:`pipeline.zstack.ZSpec`, or ``None`` for a run with no handling) and
    *phase_token* its phase channel: the raw nuclear frame is read as the run reduced it (:func:`read_field_stacks`),
    and the handling joins the reuse key and the record (:func:`z_provenance`). A ``volume`` handling links with
    :func:`model_for_volume` of *model* whatever the caller asked for, says so on standard error
    (:func:`volume_model_note`), and records the model that linked.
    """
    from pipeline.output_images import is_phase_token

    phase = is_phase_token(nuclear_token, phase_token)
    z = z_provenance(z_spec, phase)
    if z["handling"] == "volume":
        # A volume is linked with a model that takes one (:data:`VOLUME_MODELS`); the record, the reuse key and the
        # weights below are those of the model used, and the run log says which and why.
        print(volume_model_note(model), file=sys.stderr, flush=True)
        model = model_for_volume(model)
    in_zip, out_zip, tracks_dir = Path(in_zip), Path(out_zip), Path(tracks_dir)
    frames = list_well_frames(in_zip, out_zip, schema=schema, sep=sep, nuclear_token=nuclear_token)
    digests = tt.field_digests(out_zip, schema=schema, sep=sep)
    old_record = _old_record(tt.record_path(tracks_dir, well))
    well_tps = list(frames.timepoints)
    scales = well_scales(in_zip, well_tps, volume=z["handling"] == "volume", entered_z_step_um=z_step_um,
                         entered_pixel_size_um=pixel_size_um)
    fovs = sorted(frames.labels)  # the fields whose names parse; a stray member such as overview_labels.tif is no field
    listed = {fov: [f.timepoint for f in frames.labels[fov]] for fov in fovs}
    version = linker_versions()["trackastra"]
    shared = dict(
        well=well, well_timepoints=well_tps, schema=schema, sep=sep, nuclear_token=nuclear_token, mode=mode,
        model=model, drift_correction=drift_correction, version=version, interval_min=interval_min,
        tile_max_cells=tile_max_cells, z=z, scales=scales,
    )

    hide = _environment_hider()

    def untracked(fov: str, status: str, reason: str) -> dict:
        return tt.untracked_field(status, hide(reason), timepoints=listed[fov], labels_digest=digests.get(fov))

    def all_skipped(reason: str, weights: str | None) -> dict:
        """The well ends with no tracks: every field ``skipped`` for *reason*, and no tables on disk."""
        entries = {fov: untracked(fov, "skipped", reason) for fov in fovs}
        record = _well_record(weights=weights, fields=entries, **shared)
        empty = tt._empty_derived()
        tt.write_well_tracks(
            tracks_dir, well, empty, tt.track_table(empty, well_timepoints=well_tps, fields=entries), record
        )
        return record

    try:
        weights = weights_hash(model)
    except TrackingUnavailable as err:
        return all_skipped(str(err), None)

    old_links: pd.DataFrame | None = None
    if old_record is not None:
        try:
            old_links = tt.read_links(tt.links_path(tracks_dir, well))
        except tt.TrackFormatError as err:
            print(f"the earlier links {tt.links_path(tracks_dir, well).name} are not used: {err}", file=sys.stderr)
    entries: dict[str, dict] = {}
    pieces: list[pd.DataFrame] = []
    for i, fov in enumerate(fovs, 1):
        print(PROGRESS_FIELD.format(well=well, i=i, n=len(fovs)), flush=True)
        digest = digests.get(fov)
        carried = None
        if (
            old_record is not None
            and digest is not None
            and old_record.get("format_version") == tt.RECORD_FORMAT_VERSION
            and tt.field_is_current(
                old_record, fov, labels_digest=digest, mode=mode, model=model, weights_hash=weights,
                trackastra_version=version or None, drift_correction=drift_correction,
                tile_max_cells=tile_max_cells, z=z,
            )
            and old_record["fields"][fov].get("gaps") == field_gaps(listed[fov], well_tps)
        ):
            carried = _carried_rows(old_links, old_record, fov, volume=z["handling"] == "volume")
        if carried is not None:
            entry = dict(old_record["fields"][fov])
            # an entry an earlier run of this format wrote has no ``shape_vox``: a 2-D field has none to state, and a
            # volume field's cannot be known without reading its labels, so that one is linked again
            if "shape_vox" not in entry and z["handling"] == "volume":
                carried = None
            else:
                entry.setdefault("shape_vox", None)
        if carried is not None:
            entries[fov] = entry
            pieces.append(carried)
            continue
        scratch = FieldScratch()
        try:
            rows, entry = _track_one_field(
                in_zip, out_zip, frames, fov, well_tps, scratch=scratch, z_spec=z_spec, phase=z["phase_plane"],
                mode=mode, model=model, drift_correction=drift_correction, device=device, max_cells=tile_max_cells,
            )
        except TrackingUnavailable as err:
            return all_skipped(str(err), weights)
        except FieldSkipped as err:
            # kept as the field's reason, which the launcher puts in the run log and Review shows
            entries[fov] = untracked(fov, "skipped", str(err))
        except tt.TrackingRefused as err:
            entries[fov] = untracked(fov, "failed", str(err))
        except Exception as err:  # one field's fault is its own record entry, with the traceback kept in the log
            print(hide(traceback.format_exc()), end="", file=sys.stderr)
            entries[fov] = untracked(fov, "failed", f"{type(err).__name__}: {err}")
        else:
            entries[fov] = {**entry, "labels_digest": digest}
            pieces.append(rows)
        finally:
            scratch.close()      # after the clause above has released its exception and, with it, the helper's stacks

    record = _well_record(weights=weights, fields=entries, **shared)
    if pieces:
        links = tt.derive_track_columns(
            pd.concat(pieces, ignore_index=True),
            well_tps,
            field_timepoints={fov: e["timepoints"] for fov, e in entries.items() if e["status"] == "tracked"},
        )
    else:
        links = tt._empty_derived()
    table = tt.track_table(links, well_timepoints=well_tps, fields=record["fields"])
    tt.write_well_tracks(
        tracks_dir, well, links, table, record,
        exchange=(
            (lambda path: exchange(path, well=well, links=links, record=record)) if exchange is not None else None
        ),
    )
    return record


# --- The exchange archive (row F1) ------------------------------------------------------------------------------

#: A zip member's modification time. Fixed, so the same links give the same archive bytes from any process.
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
#: The archive folder of a field whose token is the empty string.
_EMPTY_FIELD_FOLDER = "_"


def ctc_rows(links: pd.DataFrame, timepoints: Sequence[str]) -> list[tuple[int, int, int, int]]:
    """One field's Cell Tracking Challenge track table: ``(track_id, start, end, parent)`` per track.

    *links* is one field's rows of the link table with its derived columns; *timepoints* is the well's ordered
    timepoint tokens. ``start`` and ``end`` are the well's timepoint **indices** of the track's first and last cell,
    so a track that spans a timepoint no cell of the field has keeps the hole (``end - start`` is one more than its
    cell count less one). ``parent`` is the parent's ``track_id``, or 0 for a root. Ascending ``track_id``.
    Raises :class:`pipeline.track_tables.TrackFormatError` for a timepoint token the well does not list and for a
    track whose rows name two different parents.
    """
    index_of = {str(t): i for i, t in enumerate(timepoints)}
    span: dict[int, list[int]] = {}
    parent_of: dict[int, int] = {}
    for track_id, token, parent in zip(
        links["track_id"].tolist(), links["timepoint"].tolist(), links["parent_track_id"].tolist()
    ):
        if str(token) not in index_of:
            raise tt.TrackFormatError(f"timepoint {str(token)!r} of track {track_id} is not one of the well's")
        index = index_of[str(token)]
        parent_id = 0 if pd.isna(parent) else int(parent)
        track_id = int(track_id)
        if track_id not in span:
            span[track_id] = [index, index]
            parent_of[track_id] = parent_id
            continue
        span[track_id][0] = min(span[track_id][0], index)
        span[track_id][1] = max(span[track_id][1], index)
        if parent_of[track_id] != parent_id:
            raise tt.TrackFormatError(f"track {track_id} has the parents {parent_of[track_id]} and {parent_id}")
    return [(track_id, span[track_id][0], span[track_id][1], parent_of[track_id]) for track_id in sorted(span)]


def _field_graph(nx, rows: pd.DataFrame, *, index_of: Mapping[str, int], base: int, fov: str):
    """The field's cells as a ``networkx.DiGraph``: a node per cell, an edge from each cell's predecessor to it.

    A node's id is ``node_id(timepoint_index, nucleus_id, base)``; its attributes are ``t`` (the timepoint index),
    ``y`` and ``x`` (the **corrected** row and column in pixels), ``nucleus_id``, ``fov`` and ``timepoint``. A volume field's
    rows carry ``z_index`` (:data:`pipeline.track_tables.LINK_OPTIONAL_COLUMNS`), and each node then has ``z`` too: the cell's
    Z centroid in original plane indices, as the link table stores it. A 2-D field's nodes have no ``z``.
    """
    graph = nx.DiGraph()
    columns = ("timepoint", "nucleus_id", "corrected_row_px", "corrected_col_px", "prev_timepoint", "prev_nucleus_id")
    cells = list(zip(*(rows[c].tolist() for c in columns)))
    z_values = rows["z_index"].tolist() if "z_index" in rows.columns else None
    for position, (token, nucleus, row, col, _, _) in enumerate(cells):
        if str(token) not in index_of:
            raise tt.TrackFormatError(f"field {fov!r} has a cell at timepoint {str(token)!r}, which the well lacks")
        t = index_of[str(token)]
        position_z = {} if z_values is None else {"z": float(z_values[position])}
        graph.add_node(
            tt.node_id(t, int(nucleus), base),
            t=t, **position_z, y=float(row), x=float(col), nucleus_id=int(nucleus), fov=str(fov), timepoint=str(token),
        )
    for token, nucleus, _, _, prev_token, prev_nucleus in cells:
        if pd.isna(prev_nucleus):
            continue
        if str(prev_token) not in index_of:
            raise tt.TrackFormatError(
                f"field {fov!r} has a link from timepoint {str(prev_token)!r}, which the well lacks"
            )
        source = tt.node_id(index_of[str(prev_token)], int(prev_nucleus), base)
        if source not in graph:
            raise tt.TrackFormatError(
                f"field {fov!r}: the cell {tt.cell_text(fov, token, nucleus)} links from the cell "
                f"{tt.cell_text(fov, prev_token, prev_nucleus)}, which is not in the link table"
            )
        graph.add_edge(source, tt.node_id(index_of[str(token)], int(nucleus), base))
    return graph


def _write_geff(
    graph, store_path: Path, *, extra: dict, volume: bool = False,
    um_per_px: float | None = None, um_per_plane_index: float | None = None,
) -> None:
    """Write *graph* as a GEFF store (zarr format 2) at *store_path*, with *extra* in the store's metadata.

    The one place ``geff`` is imported. ``geff.write`` accepts no ``extra`` keyword, so the metadata is read back
    and written again with it.

    A 2-D field has the axes ``t, y, x`` (units none, ``pixel``, ``pixel``). A *volume* field has ``t, z, y, x``
    (units none, ``plane``, ``pixel``, ``pixel``), and its nodes carry ``z`` (:func:`_field_graph`). **The stored values stay
    in pixels and original plane indices; the micrometre scales go into the axis metadata.** When the installed ``geff``'s
    ``write`` has ``axis_scales`` and ``scaled_units``, a known *um_per_plane_index* is the ``z`` axis's scale and a known
    *um_per_px* is ``y``'s and ``x``'s, each with the scaled unit ``micrometer`` (an unknown one is left unset), so a
    reader multiplies the stored value by the scale to get micrometres. When it has none, the units stay ``plane`` and
    ``pixel`` and the scales that are known (only those) go in the store's extra metadata as ``allwell_um_per_px`` and
    ``allwell_um_per_plane_index``. When neither scale is known, neither axis scales nor extra keys are written. The installed version is read from the signature, not assumed: ``geff`` arrives
    as a dependency of Trackastra and is not pinned here.
    """
    import inspect

    import geff

    if not volume:
        axes = {"axis_names": ["t", "y", "x"], "axis_types": ["time", "space", "space"], "axis_units": [None, "pixel", "pixel"]}
    else:
        axes = {
            "axis_names": ["t", "z", "y", "x"], "axis_types": ["time", "space", "space", "space"],
            "axis_units": [None, "plane", "pixel", "pixel"],
        }
        known = {key: value for key, value in (("allwell_um_per_px", um_per_px), ("allwell_um_per_plane_index", um_per_plane_index))
                 if value is not None}
        if not known:
            pass  # neither scale is known: nothing is written for them, neither axis scales nor extra keys
        elif {"axis_scales", "scaled_units"} <= set(inspect.signature(geff.write).parameters):
            scales = [None, um_per_plane_index, um_per_px, um_per_px]
            axes["axis_scales"] = scales
            axes["scaled_units"] = [None if v is None else "micrometer" for v in scales]
        else:
            extra = {**extra, **known}
    with warnings.catch_warnings():
        # ``plane`` is deliberate: the stored z is an original plane index, unscaled; geff warns that it is not an
        # OME-Zarr unit, once per field, which is noise in the run log.
        warnings.filterwarnings("ignore", message=r"Spatial unit plane not in valid OME-Zarr units", category=UserWarning)
        geff.write(graph, store_path, zarr_format=2, **axes)
    _, metadata = geff.read(store_path)
    metadata.model_copy(update={"extra": extra}).write(store_path)


def _add_member(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=_ZIP_EPOCH)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    archive.writestr(info, data)


def write_export(path: Path, *, well: str, links: pd.DataFrame, record: Mapping) -> None:
    """Write the well's exchange archive at *path*: per field, a GEFF store, a CTC track table and the timepoints.

    For each field whose status is ``tracked`` and that has rows in *links* (the link table with its derived
    columns), in ascending string order, under the folder ``<fov>/`` (``_/`` for the empty token):
    ``tracks.geff/…``, ``man_track.txt`` (:func:`ctc_rows`) and ``timepoints.txt`` (the well's tokens, one per line).
    No mask is copied (so a volume run has no ZYX mask stack to write: the export is the graph, the track table and the
    timepoints). A volume field's GEFF has the axes ``t, z, y, x`` (:func:`_write_geff`). The archive is published atomically (:func:`util.zip_write.atomic_zip`); a failure leaves
    nothing at *path* but what was there before. When no field has rows to write, :class:`util.zip_write.ZipWriteError`
    is raised and nothing is published (a direct caller, such as a later re-export, must expect it). ``networkx`` and
    ``geff`` are imported only here.
    """
    import networkx as nx

    timepoints = [str(t) for t in record["timepoints"]]
    index_of = {t: i for i, t in enumerate(timepoints)}
    base = int(record["parameters"]["node_id_base"])
    fovs = links["fov"].astype("string")
    tracked = sorted(str(fov) for fov, entry in record["fields"].items() if entry["status"] == "tracked")
    volume_run = (record["provenance"].get("z") or {}).get("handling") == "volume"
    parameters = record["parameters"]
    with atomic_zip(path) as archive:
        for fov in tracked:
            rows = links[(fovs == fov).to_numpy()]
            if len(rows) == 0:
                continue
            folder = fov or _EMPTY_FIELD_FOLDER
            graph = _field_graph(nx, rows, index_of=index_of, base=base, fov=fov)
            volume = volume_run and "z_index" in rows.columns
            extra = {"allwell": {"node_id_base": base, "timepoints": list(timepoints), "well": well, "fov": fov}}
            # Beside the archive and named as its staging files are, so that a step that is killed here leaves
            # something `pipeline.tracking_launch.remove_well_files` removes with the well's other staging files.
            with tempfile.TemporaryDirectory(prefix=f"__aw_tmp_{Path(path).name}.geff-", dir=Path(path).parent) as scratch:
                store = Path(scratch) / "tracks.geff"
                axes = (
                    {"volume": True, "um_per_px": parameters.get("um_per_px"),
                     "um_per_plane_index": parameters.get("um_per_plane_index")}
                    if volume else {}
                )
                _write_geff(graph, store, extra=extra, **axes)  # a 2-D field's call is the one it always was
                for member in sorted(p for p in store.rglob("*") if p.is_file()):
                    name = f"{folder}/tracks.geff/{member.relative_to(store).as_posix()}"
                    _add_member(archive, name, member.read_bytes())
            man_track = "".join(f"{a} {b} {c} {d}\n" for a, b, c, d in ctc_rows(rows, timepoints))
            _add_member(archive, f"{folder}/man_track.txt", man_track.encode("utf-8"))
            _add_member(archive, f"{folder}/timepoints.txt", "".join(f"{t}\n" for t in timepoints).encode("utf-8"))


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"{value} is less than 1")
    return value


#: Flags that must be given for a well, ``(attribute, flag)``; none is needed for ``--self_test`` or ``--fetch_weights``.
_REQUIRED_FOR_A_WELL = (
    ("in_zip", "--in_zip"), ("out_zip", "--out_zip"), ("tracks_dir", "--tracks_dir"), ("well", "--well"),
    ("filename_schema", "--filename_schema"), ("filename_sep", "--filename_sep"),
    ("nuclear_token", "--nuclear_token"),
)


def build_parser() -> argparse.ArgumentParser:
    """The command line of ``python -m pipeline.tracking``. Bootstrap's script passes ``--fetch_weights`` and
    ``--self_test``; ``tests/test_track_step.py`` holds every flag it passes against this parser."""
    parser = argparse.ArgumentParser(prog="python -m pipeline.tracking", description="Cell tracking for one well.")
    parser.add_argument("--fetch_weights", action="store_true",
                        help="download Trackastra's weights into the weights root and print their hashes")
    parser.add_argument("--self_test", action="store_true",
                        help="link a synthetic stack in every mode and write the self-test marker")
    parser.add_argument("--in_zip", type=Path, help="the well's input archive")
    parser.add_argument("--out_zip", type=Path, help="the well's output archive (holds the label images)")
    parser.add_argument("--tracks_dir", type=Path, help="the folder the well's tracking files are written to")
    parser.add_argument("--well", help="the well's label")
    parser.add_argument("--filename_schema", help="the pipeline's filename schema")
    parser.add_argument("--filename_sep", help="the pipeline's filename separator")
    parser.add_argument("--nuclear_token", help="the channel token of the nuclear images")
    parser.add_argument("--mode", choices=MODES, default="greedy")
    parser.add_argument("--model", choices=MODELS, default="general_2d")
    parser.add_argument("--no_drift", action="store_true", help="do not correct the field's drift")
    parser.add_argument("--interval_min", type=float, default=None, help="minutes between frames, when known")
    parser.add_argument("--device", choices=DEVICES, default="auto")
    parser.add_argument("--tile_max_cells", type=_positive_int, default=tt.TILE_MAX_CELLS,
                        help="cells in one frame above which a field is tiled")
    # The run's Z request, with the pipeline's own names and meanings. The tuple is ``pipeline.zstack.REDUCTIONS``
    # plus ``EVERY_PLANE``, written out because importing that module here would import tifffile at module scope.
    # ``volume`` reads each label stack whole and the raw planes at its planes (``read_field_stacks``).
    parser.add_argument("--z_handling", choices=("max", "mean", "best_focus", "plane", "volume"), default=None,
                        help="the Z handling the run measured on: the raw nuclear frame is read the same way")
    parser.add_argument("--z_plane_index", type=int, default=None, help="the plane for --z_handling plane, from 0")
    parser.add_argument("--z_range_index", default=None, help="the planes considered, A:B inclusive, from 0")
    parser.add_argument("--z_step_every", type=_positive_int, default=None,
                        help="every n-th plane of the range, starting at its first")
    parser.add_argument("--z_step_um", type=float, default=None,
                        help="the Z step the run used, in micrometres between adjacent stored planes: taken only when the "
                             "acquisition record states none")
    parser.add_argument("--pixel_size_um", type=float, default=None,
                        help="the XY pixel size the run used, in micrometres: it wins over the acquisition record's, as it "
                             "does in the run's own measurements")
    parser.add_argument("--phase_token", default="",
                        help="the run's phase channel: when it is the nuclear channel it takes its own best plane")
    return parser


def _run_self_test() -> int:
    """``--self_test``: the marker goes first, so a test that is killed leaves none; then every mode is linked."""
    marker = Path(sys.prefix) / SELFTEST_MARKER_NAME
    marker.unlink(missing_ok=True)
    results = self_test((*SELFTEST_MODES, SELFTEST_VOLUME_MODE), device="cpu")
    for mode, result in results.items():
        print(f"self-test {mode}: {result}")
    return 0 if write_selftest_marker(marker, results, linker_versions(), device="cpu") else 1


def exit_with_launcher(poll_s: float = 1.0) -> bool:
    """End this process when the process that launched it is gone; ``False`` when it was not launched by one.

    ``pipeline.tracking_launch`` sets :data:`pipeline.tracking_launch.PARENT_PID_ENV` to its own pid. A launcher
    killed outright cannot stop its step, and a step left running would write files over those of a resumed run, so
    a daemon thread waits for it to go (:func:`_wait_for_launcher`) and ends the process with ``os._exit``: nothing
    is left to report to, and what it was writing is staging that the next launch removes.
    """
    import threading

    from pipeline.tracking_launch import PARENT_PID_ENV

    raw = os.environ.get(PARENT_PID_ENV, "")
    if not raw.isdigit() or not hasattr(os, "getppid"):
        return False
    parent = int(raw)

    def _watch() -> None:
        _wait_for_launcher(parent, poll_s)
        os._exit(ORPHAN_EXIT_CODE)

    threading.Thread(target=_watch, name="aw-exit-with-launcher", daemon=True).start()
    return True


#: Whether the launcher is watched through a Windows process handle instead of this process's parent.
_IS_WINDOWS = os.name == "nt"


def _wait_for_launcher(pid: int, poll_s: float) -> None:
    """Return once the process *pid*, which launched this one, is gone.

    POSIX re-parents an orphan, so this polls until the parent is no longer *pid*. A POSIX shell wrapper used as the
    interpreter must therefore ``exec`` Python; one that starts Python as its child is not the launcher's pid, and the
    step would end at once. Windows does not re-parent, and a virtual environment's ``python.exe`` may start the real
    interpreter as its child, so there the launcher's own process is opened and waited for by pid.
    """
    import time

    if not _IS_WINDOWS:
        while os.getppid() == pid:
            time.sleep(poll_s)
        return
    _wait_for_windows_process(pid, poll_s)


def _wait_for_windows_process(pid: int, poll_s: float) -> None:
    """:func:`_wait_for_launcher` on Windows. A launcher that cannot be looked at never ends the step: this then does
    not return, because failing to look must not end a healthy step."""
    import ctypes
    from ctypes import wintypes

    synchronize, infinite, wait_object_0, invalid_parameter = 0x00100000, 0xFFFFFFFF, 0, 87
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(synchronize, False, pid)
    if handle:
        waited = kernel32.WaitForSingleObject(handle, infinite)
        error = ctypes.get_last_error()        # before CloseHandle, which sets its own
        kernel32.CloseHandle(handle)
        if waited == wait_object_0:
            return
    else:
        error = ctypes.get_last_error()
        if error == invalid_parameter:         # there is no process with that pid: the launcher is already gone
            return
    logging.getLogger(__name__).warning(
        "Cannot watch the process that started this step (pid %d, Windows error %d): the step will not end by itself "
        "if that process is killed.", pid, error)
    _sleep_for_ever(poll_s)


def _sleep_for_ever(poll_s: float) -> None:
    import time

    while True:
        time.sleep(poll_s)


#: The exit status of a step that ended because its launcher had.
ORPHAN_EXIT_CODE = 4


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; the return value is the exit code.

    0: a record was written (its fields may be ``failed`` or ``skipped``); 3: a record was written in which every
    field is ``skipped``, so the well has no tracks; 1: any exception, printed; 2: argparse's own, for a flag it
    does not know or a required one that is missing. The launcher reads the record as this run's only after 0 or 3.
    """
    parser = build_parser()
    given_argv = sys.argv[1:] if argv is None else list(argv)
    args = parser.parse_args(given_argv)
    if args.fetch_weights:
        exit_with_launcher()
        try:
            hashes = fetch_weights()
        except Exception as err:  # the command's contract: any failure is said, with exit 1
            print(f"{type(err).__name__}: {err}", file=sys.stderr)
            return 1
        print(f"weights folder: {weights_root()}")
        for model, digest in hashes.items():
            print(f"{model}: {digest}")
        return 0
    if args.self_test:
        exit_with_launcher()
        return _run_self_test()
    if not given_argv:
        parser.print_usage(sys.stderr)
        return 2
    missing = [flag for attribute, flag in _REQUIRED_FOR_A_WELL if getattr(args, attribute) is None]
    if missing:
        parser.error("the following arguments are required: " + ", ".join(missing))
    exit_with_launcher()
    try:
        z_spec = None
        if args.z_handling is not None:
            from pipeline.zstack import ZSpec

            z_spec = ZSpec.from_args(args)
        record = track_well(
            in_zip=args.in_zip, out_zip=args.out_zip, tracks_dir=args.tracks_dir, well=args.well,
            schema=args.filename_schema, sep=args.filename_sep, nuclear_token=args.nuclear_token,
            mode=args.mode, model=args.model, drift_correction=not args.no_drift,
            interval_min=args.interval_min, device=args.device, tile_max_cells=args.tile_max_cells,
            exchange=write_export, z_spec=z_spec, phase_token=args.phase_token, z_step_um=args.z_step_um,
            pixel_size_um=args.pixel_size_um,
        )
    except Exception as err:  # the command's contract: any fault outside a field is said, with exit 1
        hide = _environment_hider()
        print(hide(traceback.format_exc()), end="", file=sys.stderr)
        print(hide(f"{type(err).__name__}: {err}"), file=sys.stderr)
        return 1
    statuses = [entry["status"] for entry in record["fields"].values()]
    print(PROGRESS_DONE.format(well=args.well, k=statuses.count("tracked"), n=len(statuses)), flush=True)
    return 3 if statuses and all(status == "skipped" for status in statuses) else 0


if __name__ == "__main__":
    raise SystemExit(main())
