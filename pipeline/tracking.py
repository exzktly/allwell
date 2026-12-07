"""The tracking step: read a well's label and raw stacks, correct drift, tile, link, write the tracks.

This module is Qt-free and imports the standard library, numpy and :mod:`pipeline.track_tables` at module scope.
``tifffile``, ``skimage``, ``torch``, ``trackastra``, ``networkx`` and ``geff`` are imported inside the functions
that use them, so the module can be imported (and most of it tested) without any of them. It never imports
``process_microscopy``: it runs in another process, in another environment, so nothing can be passed in; the one
helper it needs from there, the nuclear-filename classifier, lives in :mod:`util.schema`.

This part of the module is the reading half: which frames a well has, and the stacks of one field.

* :func:`well_timepoints` and :func:`list_well_frames` read **names only** from the two archives of a well.
* :func:`read_field_stacks` reads the pixels of one field, never from a sibling folder, and refuses a field whose
  arrays alone would not fit in memory, with both sizes in the message.

The weights half: Trackastra's model weights live in one folder per host, the weights root, each model in the
sub-folder named after it. :func:`weights_path` only looks, so a compute node with no weights fails before it opens
a socket; :func:`fetch_weights` is the one function that may download, and Bootstrap runs it on the login node.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import sys
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from pipeline import track_tables as tt
from pipeline.incremental_keys import fov_tp_from_name
from util.image_exts import is_run_input_member
from util.safe_delete import safe_rmtree
from util.schema import channel_slot, is_nuclear_filename, parse_schema
from util.timepoint import parse_hours, sort_key as timepoint_sort_key


#: Where a host keeps Trackastra's weights, one sub-folder per model; ``download_dir`` is this folder itself.
WEIGHTS_DIR = "~/.allwell-models/trackastra"
#: The variable that moves the weights root, for a host whose home folder is not where the weights should sit.
WEIGHTS_ENV = "ALLWELL_TRACK_WEIGHTS"
#: The pretrained models the bootstrap fetches; ``general_2d`` is the one the self-test and a run use.
MODELS: tuple[str, ...] = ("general_2d", "ctc")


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
    """One field's frames as arrays: ``labels`` ``(T, Y, X)`` ``int32`` and ``images`` ``(T, Y, X)``."""

    fov: str
    timepoints: tuple[str, ...]
    labels: np.ndarray
    images: np.ndarray
    shape_px: tuple[int, int]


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


def correct_stacks(stacks: FieldStacks, drift: np.ndarray) -> tuple[np.ndarray, np.ndarray, int]:
    """Each frame's shift applied to its labels and its image, and how many cells it pushed out of the frame.

    *drift* holds numbers (:func:`estimate_drift`); the stacks move by whole pixels, so each shift is rounded
    here and nowhere else, and labels are never interpolated.

    The third value is the number of ``(frame, cell)`` pairs whose mask had a pixel before the shift and has
    none after (the record's ``n_cells_shifted_out``). Such a cell still gets a row, which is built from the
    uncorrected masks, and has no link. With drift correction off the step passes a zero *drift*.
    """
    drift = np.asarray(drift)
    n_frames = stacks.labels.shape[0]
    if drift.shape != (n_frames, 2):
        raise ValueError(f"drift must be ({n_frames}, 2) for {n_frames} frames, not {drift.shape}")
    labels = np.empty_like(stacks.labels)
    images = np.empty_like(stacks.images)
    shifted_out = 0
    for t in range(n_frames):
        d_row, d_col = int(np.rint(drift[t, 0])), int(np.rint(drift[t, 1]))
        labels[t] = apply_shift(stacks.labels[t], d_row, d_col)
        images[t] = apply_shift(stacks.images[t], d_row, d_col)
        before = np.unique(stacks.labels[t])
        after = np.unique(labels[t])
        shifted_out += int(np.count_nonzero(before > 0)) - int(np.count_nonzero(after > 0))
    return labels, images, shifted_out


def field_memory_bytes(n_frames: int, shape_px: tuple[int, int], image_itemsize: int) -> int:
    """What a field's stacks need: the label and image stacks, each held raw and drift-corrected."""
    rows, cols = shape_px
    return 2 * n_frames * rows * cols * (4 + image_itemsize)


def stack_limit_bytes() -> int:
    """The most a field's stacks may need: the smaller of the setting and half the memory still available.

    The setting is ``ALLWELL_TRACK_MAX_STACK_GB`` (default 8). Half of ``memory_available()`` joins it where
    that can be read, so "would not fit the node's memory" and a fixed ceiling are one rule.
    """
    text = os.environ.get("ALLWELL_TRACK_MAX_STACK_GB", "8")
    try:
        limit = float(text) * 2**30
    except ValueError:
        raise ValueError(f"ALLWELL_TRACK_MAX_STACK_GB must be a number of gigabytes, not {text!r}") from None
    from pipeline import nanowell_parallel

    available = nanowell_parallel.memory_available()
    if available is not None:
        limit = min(limit, available / 2)
    return int(limit)


def _raw_member_for(label_member: str, raw: dict[str, str], in_zip: Path) -> str:
    """The input member the label image ``<stem>_labels<ext>`` was made from: base name ``<stem><ext>``."""
    stem, dot, suffix = label_member.rpartition(".")
    base = stem[: -len(tt._LABELS_SUFFIX)] + dot + suffix
    try:
        return raw[base]
    except KeyError:
        raise FieldSkipped(f"no raw image {base} in {Path(in_zip).name} for {label_member}") from None


def _header(archive: zipfile.ZipFile, member: str) -> tuple[tuple[int, ...], np.dtype]:
    """A TIFF member's shape and dtype from its header; no pixel is decoded."""
    import tifffile

    with tifffile.TiffFile(io.BytesIO(archive.read(member))) as tif:
        page = tif.pages[0]
        return tuple(page.shape), np.dtype(page.dtype)


def _read_2d(archive: zipfile.ZipFile, member: str, shape: tuple[int, ...]) -> np.ndarray:
    import tifffile

    pixels = tifffile.imread(io.BytesIO(archive.read(member)))
    if pixels.ndim != 2:
        raise FieldSkipped(f"{member} is not a 2-D image")
    if pixels.shape != shape:
        raise FieldSkipped(f"{member} is {pixels.shape}, the field's other frames are {shape}")
    return pixels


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


def read_field_stacks(
    in_zip: Path, out_zip: Path, frames: WellFrames, fov: str, *, max_bytes: int | None = None
) -> FieldStacks:
    """The stacks of one field: its label images and the raw nuclear images they were made from.

    The raw frame of a label member ``<stem>_labels<ext>`` is the input member whose base name is
    ``<stem><ext>``: the pipeline names a label image after the nuclear image it segmented, so the pairing needs
    no channel list and cannot pick up a group the pipeline skipped. Frames are read from the archives, never
    from a sibling folder. ``images`` keeps the frames' dtype when they all share one and is ``float32``
    otherwise.

    Raises :class:`FieldSkipped` for a label image with no raw image, frames of two shapes, a frame that is not
    2-D, and a field whose stacks would not fit (before any pixel is read). A label member that cannot be decoded
    raises its own error.
    """
    members = frames.labels.get(fov)
    if not members:
        raise FieldSkipped(f"no label images for field {fov!r} in {Path(out_zip).name}")
    raw_members = [_raw_member_for(f.member, frames.raw, in_zip) for f in members]
    limit = stack_limit_bytes() if max_bytes is None else max_bytes
    with _open_archive(out_zip) as labels_zip, _open_archive(in_zip) as raw_zip:
        shape, _ = _header(labels_zip, members[0].member)
        if len(shape) != 2:
            raise FieldSkipped(f"{members[0].member} is not a 2-D image")
        itemsize = 0
        for member in raw_members:
            raw_shape, raw_dtype = _header(raw_zip, member)
            if len(raw_shape) != 2:
                raise FieldSkipped(f"{member} is not a 2-D image")
            if raw_shape != shape:
                raise FieldSkipped(f"{member} is {raw_shape}, the field's other frames are {shape}")
            itemsize = max(itemsize, raw_dtype.itemsize)
        need = field_memory_bytes(len(members), (shape[0], shape[1]), itemsize)
        if need > limit:
            raise FieldSkipped(
                f"the field's stacks need {need / 2**30:.1f} GB and the limit here is {limit / 2**30:.1f} GB "
                "(ALLWELL_TRACK_MAX_STACK_GB)"
            )
        label_stack = np.stack([_as_int32(_read_2d(labels_zip, f.member, shape), f.member) for f in members])
        images = [_read_2d(raw_zip, member, shape) for member in raw_members]
    dtypes = {image.dtype for image in images}
    image_stack = np.stack(images) if len(dtypes) == 1 else np.stack(images).astype(np.float32)
    return FieldStacks(
        fov=fov,
        timepoints=tuple(f.timepoint for f in members),
        labels=label_stack,
        images=image_stack,
        shape_px=(int(shape[0]), int(shape[1])),
    )


def weights_root() -> Path:
    """The folder that holds every model's weights: ``$ALLWELL_TRACK_WEIGHTS`` when set and not blank, else
    :data:`WEIGHTS_DIR`, with ``~`` expanded. Not resolved and not created."""
    raw = os.environ.get(WEIGHTS_ENV, "")
    return Path(os.path.expanduser(raw if raw.strip() else WEIGHTS_DIR))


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


def weights_path(model: str) -> Path:
    """The folder of *model*'s weights, which must hold at least one regular file at any depth (see
    :func:`_weight_files` for what counts).

    Raises ``ValueError`` for a model not in :data:`MODELS` and :class:`TrackingUnavailable` for a missing or
    empty folder; for an empty one the message names the folder, which :func:`fetch_weights` removes before it
    downloads (Trackastra skips its download when the folder exists, so an empty one would never fill).
    Creates nothing and imports nothing heavy.
    """
    if model not in MODELS:
        raise ValueError(f"unknown tracking model {model!r}; the models are {', '.join(MODELS)}")
    folder = weights_root() / model
    if folder.is_dir() and _weight_files(folder):
        return folder
    said = f"weights for {model} are not on this host: run Bootstrap"
    if folder.is_dir():
        said += f" (the folder {folder} holds no weights; delete it)"
    raise TrackingUnavailable(said)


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


def fetch_weights(models: Sequence[str] = MODELS) -> dict[str, str]:
    """Download each missing model's weights into the weights root and return ``{model: weights_hash(model)}``.

    The only function that downloads. ``download_dir`` is the root in every call, never a model's own folder:
    Trackastra puts a model in ``<download_dir>/<model name>``. A model whose folder is already complete is not
    downloaded again; a folder with no weights in it is removed first, because Trackastra would skip the download
    for an existing folder and leave it empty for ever. Raises :class:`TrackingUnavailable` when a model's folder
    is still missing or empty afterwards.
    """
    from trackastra.model import Trackastra

    root = weights_root()
    root.mkdir(parents=True, exist_ok=True)
    for name in models:
        try:
            weights_path(name)
            continue
        except TrackingUnavailable:
            folder = root / name
            if folder.is_symlink():
                folder.unlink()
            elif folder.exists():
                safe_rmtree(folder, inside=root)
        Trackastra.from_pretrained(name, device="cpu", download_dir=str(root))
    return {name: weights_hash(name) for name in models}


def build_parser() -> argparse.ArgumentParser:
    """The command line of ``python -m pipeline.tracking``. Bootstrap's script passes ``--fetch_weights`` and
    ``--self_test``; ``tests/test_track_step.py`` holds every flag it passes against this parser."""
    parser = argparse.ArgumentParser(prog="python -m pipeline.tracking", description="Cell tracking for one well.")
    parser.add_argument("--fetch_weights", action="store_true",
                        help="download Trackastra's weights into the weights root and print their hashes")
    parser.add_argument("--self_test", action="store_true",
                        help="link a synthetic stack in every mode and write the self-test marker")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; the return value is the exit code. An unknown flag is argparse's own exit 2."""
    parser = build_parser()
    args = parser.parse_args(None if argv is None else list(argv))
    if args.fetch_weights:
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
        print("the tracking self-test is not built yet", file=sys.stderr)
        return 1
    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
