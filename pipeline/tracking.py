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
"""

from __future__ import annotations

import io
import os
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from pipeline import track_tables as tt
from pipeline.incremental_keys import fov_tp_from_name
from util.image_exts import is_run_input_member
from util.schema import channel_slot, is_nuclear_filename, parse_schema
from util.timepoint import sort_key as timepoint_sort_key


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
        if is_nuclear_filename(base, Path(base).stem, nuclear_token, slot, sep):
            found[base] = name
    return found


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
    tokens = {
        fov_tp_from_name(base, schema=schema, sep=sep)[1]
        for base in _nuclear_members(in_zip, schema=schema, sep=sep, nuclear_token=nuclear_token)
    }
    for frames in tt.label_frames(out_zip, schema=schema, sep=sep).values():
        tokens.update(f.timepoint for f in frames)
    return _order(tokens)


def list_well_frames(
    in_zip: Path, out_zip: Path, *, schema: str | Sequence[str], sep: str, nuclear_token: str
) -> WellFrames:
    """Name the well's frames: its timepoints, its label images per field and its nuclear images. Reads names only."""
    raw = _nuclear_members(in_zip, schema=schema, sep=sep, nuclear_token=nuclear_token)
    labels = tt.label_frames(out_zip, schema=schema, sep=sep)
    timepoints = well_timepoints(in_zip, out_zip, schema=schema, sep=sep, nuclear_token=nuclear_token)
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
        raw_shape, raw_dtype = _header(raw_zip, raw_members[0])
        if len(raw_shape) != 2:
            raise FieldSkipped(f"{raw_members[0]} is not a 2-D image")
        if raw_shape != shape:
            raise FieldSkipped(f"{raw_members[0]} is {raw_shape}, the field's other frames are {shape}")
        need = field_memory_bytes(len(members), (shape[0], shape[1]), raw_dtype.itemsize)
        if need > limit:
            raise FieldSkipped(
                f"the field's stacks need {need / 2**30:.1f} GB and the limit here is {limit / 2**30:.1f} GB "
                "(ALLWELL_TRACK_MAX_STACK_GB)"
            )
        label_stack = np.stack([_read_2d(labels_zip, f.member, shape) for f in members]).astype(np.int32)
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
