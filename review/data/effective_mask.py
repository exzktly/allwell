"""The label image of a frame as it stands once the well's saved mask edits are applied (the effective mask).

Described in ``_Docs/Markdowns/ARCHITECTURE.md`` §6.2m. The mask edits file
(``review/persistence/mask_edits.py``) holds operations on cells; :func:`effective_frame` applies
the ones that address one field-frame to the label image the pipeline wrote (``review.domain.mask_edits``) and is
the one function every reader of an edited label image calls: the track viewer through
:func:`load_effective_mask`, the track store through :func:`frame_index` and :func:`read_label_frame` (it applies
the same operations to the same pixels in :func:`review.data.track_store.load_well_tracks`, so what its link table
says about a cell is about the cell this function draws), and the exchange bundle writer, which has the original
frame in hand and passes it as *original*.

No Qt and no widget; :func:`load_effective_mask` takes a duck-typed ``ctx`` only to find the frame loader's mask and
the dataset's folder and filename schema, and :func:`effective_frame` needs no ``ctx`` at all.

**What is never silent.** A mask edits file that cannot be used (newer, unreadable), an archive whose frames cannot be
listed, and an operation judged stale or refused all come back in :attr:`EffectiveFrame.problem` /
``report``; the pixels returned are then the original's, never a half-edited image.

**Field tokens.** An operation names the field by the token the record holds (``"001"``); a caller may hold the
normalised form (``"1"``). Both sides are compared through ``normalize_fov``, which the store guarantees is
one-to-one within a well.
"""

from __future__ import annotations

import logging
import threading
import zipfile
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from domain.image_identity import normalize_fov
from pipeline import track_tables as tt
from review.domain.mask_edits import MaskEditReport, apply_mask_edits
from review.persistence.mask_edits import EditsFormatTooNew, EditsUnreadable, read_mask_edits
from util.well_token import canonical_well_label

__all__ = [
    "EffectiveFrame",
    "FrameEntry",
    "archive_path",
    "effective_frame",
    "effective_mask",
    "frame_index",
    "load_effective_mask",
    "read_label_frame",
    "read_label_stack",
]

log = logging.getLogger("review")

_ARCHIVE_SUFFIX = "_out.zip"
_INDEX_MAX = 8

#: The checksum text given for a frame the archive does not hold: no operation's ``frames`` can equal it, so every
#: operation addressing that frame is stale, not unchecked.
NO_SUCH_FRAME = ""


@dataclass(frozen=True)
class FrameEntry:
    """One label image of the archive: its member name and the checksum text operations record it by."""

    member: str
    checksum: str


@dataclass(frozen=True)
class EffectiveFrame:
    """The label image and what the edits did to it.

    ``mask`` is the original image object itself when no operation addresses the frame or the edits could not be
    used (read it, never write it), else a new array. ``report`` is ``None`` when no operation addressed the frame
    and the :class:`~review.domain.mask_edits.MaskEditReport` otherwise. ``problem`` is a sentence when the edits
    could not be used at all, ``None`` otherwise.
    """

    mask: np.ndarray
    report: MaskEditReport | None
    problem: str | None = None


# --- The archive --------------------------------------------------------------------------------------------


def archive_path(out_dir: Path | str, well: str) -> Path | None:
    """The well's ``<WELL>_out.zip`` under any spelling of its label, or ``None``.

    The listing compares each stem as a whole, so a pattern built from the label cannot take ``A10``'s for ``A1``'s.
    """
    out_dir = Path(out_dir)
    try:
        names = sorted(e.name for e in out_dir.iterdir() if e.name.endswith(_ARCHIVE_SUFFIX))
    except OSError:
        return None
    for name in names:
        stem = name[: -len(_ARCHIVE_SUFFIX)]
        if (canonical_well_label(stem) or stem) == well:
            return out_dir / name
    return None


_INDEX: OrderedDict[tuple, dict[tuple[str, str], FrameEntry]] = OrderedDict()
_LOCK = threading.Lock()


def frame_index(archive: Path, *, schema: object, sep: object) -> dict[tuple[str, str], FrameEntry]:
    """``(normalised field, timepoint)`` to the archive's label member and checksum text, for every label image.

    Read from the zip directory with nothing decompressed, and kept while the archive's size and modification time
    and the schema and separator are unchanged. Raises :class:`pipeline.track_tables.TrackError` when the archive
    cannot be opened or holds two label images for one frame.
    """
    try:
        info = archive.stat()
        key = (str(archive), info.st_size, info.st_mtime_ns, str(schema), str(sep))
    except OSError:
        key = None
    with _LOCK:
        if key is not None and key in _INDEX:
            _INDEX.move_to_end(key)
            return _INDEX[key]
    frames = tt.label_frames(archive, schema=schema, sep=sep)
    found = {
        (normalize_fov(f.fov), f.timepoint): FrameEntry(f.member, tt.frame_checksum_text(f.timepoint, f.crc, f.size))
        for members in frames.values()
        for f in members
    }
    if key is not None:
        with _LOCK:
            _INDEX[key] = found
            while len(_INDEX) > _INDEX_MAX:
                _INDEX.popitem(last=False)
    return found


def read_label_frame(archive: Path, member: str, *, plane: int | None = None) -> np.ndarray:
    """One label image of the archive as a 2-D integer array.

    A member of one page (a 2-D run's mask) is returned as it is when *plane* is ``None``. A member of several pages (a
    whole-volume run's ``_labels``, a stack of its measured planes) raises ``ValueError`` saying it is a stack and how deep:
    this view reads one plane, and a caller that does not know about planes (tracking) must not be handed one by accident.

    *plane* is an **acquisition (original) plane index**, the number the plane had when it was acquired, which is what the
    acquisition record and the Z index in a cell's CSV row use; the member's recorded plane indices
    (``pipeline.zstack.read_plane_indices``) say which of its pages that is, so a Subset-cut dataset whose stored pages are
    acquisition planes ``[0, 2, 4]`` answers plane 2 with page 1. A plane the member does not hold (a ``--z_range_index`` or
    ``--z_step_every`` run did not measure it, or a cut removed it) raises ``ValueError`` naming the planes it holds.
    A member with no record holds its pages as planes ``0 .. n-1``.
    """
    with _open_member(archive, member) as st:
        if plane is None:
            if st.depth != 1:
                raise ValueError(f"{member} is a stack of {st.depth} planes; this view reads one plane.")
            return _one_plane(st, 0, member)
        held = _held_planes(st)
        if plane not in held:
            raise ValueError(f"{member} holds the plane(s) {list(held)}; plane {plane} was not measured.")
        return _one_plane(st, held.index(plane), member)


def read_label_stack(archive: Path, member: str) -> tuple[np.ndarray, tuple[int, ...] | None]:
    """``(labels, plane_indices)`` of one label member as the whole object a cell is in: ``YX`` and ``None`` for a one-page member
    (a 2-D run's mask), ``ZYX`` and the acquisition plane index of each page for a stack (a whole-volume run's ``_labels``,
    ``range(depth)`` when the member records none).

    The reader of a caller that works on every plane at once, which :func:`read_label_frame` refuses: the track store, which
    applies a well's mask edits to the whole volume and places a created cell in three dimensions. Each page must be a grey 2-D
    image, as in :func:`read_label_frame`."""
    with _open_member(archive, member) as st:
        if st.depth == 1:
            return _one_plane(st, 0, member), None
        held = _held_planes(st)
        pages = [_one_plane(st, page, member) for page in range(st.depth)]
    return np.stack(pages), tuple(held)


@contextmanager
def _open_member(archive: Path, member: str) -> Iterator:
    """The label member *member* of *archive* opened as a stack, no pixel decoded: the one open of :func:`read_label_frame` and
    :func:`read_label_stack`."""
    # heavy: would load tifffile
    from pipeline.zstack import open_stack

    with zipfile.ZipFile(archive) as zf:
        data = zf.read(member)
    with open_stack(data) as st:
        yield st


def _held_planes(stack) -> tuple[int, ...]:
    """The acquisition plane index of each page of the opened label *stack*: its own record
    (``pipeline.zstack.held_planes``), else ``0 .. depth-1``. No kept-plane list is passed as the second argument: a label
    member a run writes always carries its own record, and these readers know no dataset to take one from (the same reading
    on both, so a page and its index never differ between the two)."""
    # heavy: would load tifffile
    from pipeline.zstack import held_planes

    return held_planes(stack.plane_indices, None, stack.depth) or tuple(range(stack.depth))


def _one_plane(stack, page: int, member: str) -> np.ndarray:
    """Page *page* of the opened *stack*, which must be a grey 2-D image: a colour page is no label image."""
    pixels = stack.plane(page)
    if pixels.ndim != 2:
        raise ValueError(f"{member} is not a 2-D image")
    return pixels


# --- The effective frame ------------------------------------------------------------------------------------


def _addresses(op: object, fov: str, timepoint: str) -> bool:
    return (
        isinstance(op, dict)
        and isinstance(op.get("fov"), str)
        and normalize_fov(op["fov"]) == normalize_fov(fov)
        and op.get("timepoint") == str(timepoint)
    )


def filename_parameters(out_dir: Path, well: str, schema: object, sep: object) -> tuple[object, object]:
    """*schema* and *sep*, each falling back to the well's record (what its digests were made with)."""
    if schema is not None and sep is not None:
        return schema, sep
    try:
        record = tt.read_record(tt.record_path(Path(out_dir) / tt.TRACKS_DIR, well))
    except (tt.TrackError, OSError):
        return schema, sep
    parameters = record.get("parameters")
    parameters = parameters if isinstance(parameters, dict) else {}
    return (
        parameters.get("filename_schema") if schema is None else schema,
        parameters.get("filename_sep") if sep is None else sep,
    )


def effective_frame(
    out_dir: Path | str,
    well: str,
    fov: str,
    timepoint: str,
    original: np.ndarray,
    *,
    schema: object = None,
    sep: object = None,
    plane_indices: tuple[int, ...] | None = None,
) -> EffectiveFrame:
    """*original*, the label image of ``(well, fov, timepoint)``, with the saved mask edits of that frame applied.

    In a whole-volume dataset *original* is a ``ZYX`` stack (*plane_indices*: the acquisition plane of each page, ``range(depth)``
    when ``None``): the edits are applied to the whole volume, each pixel edit to the page of its ``plane_index``, and judged
    against the whole cell (a redraw may grow a cell onto a plane it was not on; an erase that would split it is refused). A plane
    is shown by taking its page of the result, never by editing the page alone, which would drop the other planes the rules
    depend on. A 2-D frame that is handed edits addressed to planes is returned untouched with a ``problem``: it is no volume.

    *out_dir* is the dataset's output folder (the one holding ``tracks/`` and ``<WELL>_out.zip``). *schema* and
    *sep* are the dataset's filename schema and separator (``pipeline_info["schema"]`` / ``["separator"]``); ``None``
    takes the well's record's own. The frame checksum each operation is judged by is the archive's; with no archive
    on this machine no operation can be judged and none is stale. A frame no operation addresses is returned
    untouched and the archive is not opened.
    """
    out_dir = Path(out_dir)
    try:
        ops = read_mask_edits(out_dir, well)
    except EditsFormatTooNew:
        return EffectiveFrame(
            original, None, f"The mask corrections file for {well} was written by a newer All-Well and is not applied."
        )
    except EditsUnreadable as err:
        return EffectiveFrame(
            original, None, f"The mask corrections file for {well} could not be read and is not applied: {err.reason}"
        )
    mine = [op for op in ops if _addresses(op, fov, timepoint)]
    if not mine:
        return EffectiveFrame(original, None)
    checksum: str | None = None
    archive = archive_path(out_dir, well)
    if archive is not None:
        schema, sep = filename_parameters(out_dir, well, schema, sep)
        try:
            entry = frame_index(archive, schema=schema, sep=sep).get((normalize_fov(fov), str(timepoint)))
        except tt.TrackError as err:
            return EffectiveFrame(
                original, None, f"{archive.name} cannot be read ({err}), so the mask corrections to {well} are not applied."
            )
        checksum = NO_SUCH_FRAME if entry is None else entry.checksum
    if original.ndim == 2 and any(op.get("plane_index") is not None for op in mine):
        return EffectiveFrame(
            original, None,
            f"The mask corrections for {well} are made on planes of a volume, and this frame is one image, "
            "so they are not applied.",
        )
    edited, report = apply_mask_edits(original, mine, checksum, plane_indices=plane_indices)
    return EffectiveFrame(edited, report)


def effective_mask(
    out_dir: Path | str,
    well: str,
    fov: str,
    timepoint: str,
    original: np.ndarray,
    *,
    schema: object = None,
    sep: object = None,
    plane_indices: tuple[int, ...] | None = None,
) -> np.ndarray:
    """The label image alone: :func:`effective_frame`'s ``mask``. Read it, never write it."""
    return effective_frame(out_dir, well, fov, timepoint, original, schema=schema, sep=sep,
                           plane_indices=plane_indices).mask


def load_effective_mask(ctx, cache, well, tp, fov, decode_errors: set | None = None) -> np.ndarray | None:
    """The int32 label image for ``(well, tp, fov)`` as the viewer draws it: the frame loader's mask with the saved
    mask edits applied, or ``None`` where :func:`review.data.frame_load.load_mask_array` gives none.

    A sibling of that loader with the same arguments. The folder and the filename schema come from
    ``ctx.state.dataset`` (``data_dir`` and ``pipeline_info``). A mask edits problem is logged; the original mask is
    returned then, and the Tracking page says it through the store's report.
    """
    # heavy: would load tifffile
    from review.data import frame_load

    original = frame_load.load_mask_array(ctx, cache, well, tp, fov, decode_errors=decode_errors)
    if original is None:
        return None
    dataset = ctx.state.dataset
    info = dataset.pipeline_info or {}
    result = effective_frame(
        Path(dataset.data_dir), well, str(fov), str(tp), original,
        schema=info.get("schema"), sep=info.get("separator"),
    )
    if result.problem:
        log.warning("Tracking: %s", result.problem)
    return result.mask
