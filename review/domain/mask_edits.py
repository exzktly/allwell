"""Applying a field-frame's mask edits to its label image.

A mask edit is one operation addressing the cells of one frame by label (``add``, ``redraw``, ``delete``,
``merge`` or ``paint``; the file they live in is read and written by ``review/persistence/mask_edits.py``).
:func:`apply_mask_edits` takes one field-frame's label image as the pipeline wrote it and that frame's
operations in file order, and returns the *effective mask* the operations leave plus a
:class:`MaskEditReport` saying what happened to each operation and which labels were created, reshaped or
removed. It reads no file and builds no widget, so an in-app editor can call it on a proposed operation to
preview it or to refuse it before anything is saved. Numpy only, no Qt, no file access.

The caller passes the operations of **one** field-frame (the file holds a well's); an operation is judged
against the frame the operations before it left, so the order is part of the meaning: ``delete`` of a cell
then ``redraw`` of it is a refusal (the label is gone), and the reverse leaves it deleted.

Operation keys (every one also carries ``id``, ``fov``, ``timepoint``, ``frames`` -- the checksum of the
frame it was made on, ``{timepoint: checksum}`` -- and, written by the file layer, ``source``, ``batch`` and
``written_at``):

====================  ================================================================================
``add``               ``label``, ``polygon``: a new cell filling the polygon; refused if the label exists
``redraw``            ``label``, ``polygon``: the existing cell's pixels become the polygon
``delete``            ``label``: the cell's pixels become background (0)
``merge``             ``labels`` (two or more), ``into`` (one of them): every listed cell becomes ``into``
``paint``             ``label``, ``rle``: the cell's pixels are exactly the encoded set; creates the label
====================  ================================================================================

A drawn shape (``add``, ``redraw``, ``paint``) takes the pixels it covers from the cells already there
(decision D2). A cell left with no pixel by that is removed from the frame and listed in
:attr:`MaskEditReport.emptied` with the operation that emptied it, never silently.

**Rasterisation.** Polygon vertices are ``[x, y]`` in full-frame pixel-edge coordinates: pixel ``(row r,
column c)`` covers the square ``[c, c + 1) x [r, r + 1)`` and its *centre* is ``(c + 0.5, r + 0.5)``, so ``x``
runs along columns and ``y`` along rows. A pixel belongs to the polygon when its centre is inside it under the
even-odd rule (a centre is inside when a ray towards +x crosses an odd number of edges). Edges are half-open
in ``y`` (an edge counts for a centre row ``py`` when exactly one of its ends is strictly below ``py``, i.e.
``(y1 > py) != (y2 > py)``) and a crossing counts when the centre is strictly left of it (``px < x_cross``),
so a centre exactly on an edge is decided the same way every time: a centre on a left-hand vertical edge is
inside, and one on a right-hand vertical edge is outside. Vertices on integer coordinates never meet a
centre, so a hand-drawn rectangle ``[x0, x1] x [y0, y1]`` on integers covers exactly rows ``y0..y1-1`` and
columns ``x0..x1-1``. Pixels outside the frame are dropped; a polygon with no pixel in
the frame is refused.

**Run-length encoding** (``paint``). ``rle`` is a flat list of non-negative integers ``[start0, length0,
start1, length1, ...]``: each pair is a run of ``length`` set pixels beginning at row-major (C order) flat
index ``start`` of the frame, ``length >= 1``, runs ascending and not overlapping. The frame's own shape gives
the geometry, so the encoding holds none. :func:`encode_rle` and :func:`decode_rle` are the pair.

**A volume.** In a whole-volume dataset the label image is a ``ZYX`` stack of the measured planes (``plane_indices`` says
which acquisition plane each page is, ``range(depth)`` when it says nothing) and a cell is one 3-D object. A pixel
operation (``add``, ``redraw``, ``paint``) then carries ``plane_index``, the acquisition plane it was drawn on, and is applied
to that page alone; a pixel operation with no plane, or on a plane the stack does not hold, is refused
(:data:`REASON_NO_PLANE`, :data:`REASON_PLANE_NOT_HELD`) rather than guessed. ``delete`` with a ``plane_index`` erases the
cell from that page; without one, and ``merge``, act on every plane. An operation that would leave a cell it touched in two
pieces (:func:`split_check`) is refused with :func:`review.domain.z_view.split_refusal`'s sentence and changes nothing.

An operation that cannot be applied is reported and changes nothing: ``unknown`` (a kind this version does not
know), ``not_applicable`` with one of the ``REASON_*`` texts, or ``stale`` (the frame it was made on has
changed since). The input array is never mutated.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

__all__ = [
    "MaskEditReport",
    "OpEffect",
    "apply_mask_edits",
    "decode_rle",
    "encode_rle",
    "minted_labels",
    "next_label",
    "rasterise_polygon",
    "REASON_MALFORMED",
    "REASON_LABEL_TAKEN",
    "REASON_NO_LABEL",
    "REASON_NO_PIXELS",
    "REASON_BAD_MERGE",
    "REASON_NO_PLANE",
    "REASON_PLANE_NOT_HELD",
    "split_check",
]

REASON_MALFORMED = "the operation is missing a key or has a value of the wrong type"
REASON_LABEL_TAKEN = "the label is already a cell in this frame"
REASON_NO_LABEL = "the cell is not in this frame"
REASON_NO_PIXELS = "the shape covers no pixel of this frame"
REASON_BAD_MERGE = "a merge needs two or more different cells, and `into` must be one of them"
REASON_NO_PLANE = "the shape names no plane, and this frame is a stack of planes"
REASON_PLANE_NOT_HELD = "the plane is not one this frame holds"

_KINDS = ("add", "redraw", "delete", "merge", "paint")
_REQUIRED = {
    "add": ("label", "polygon"),
    "redraw": ("label", "polygon"),
    "delete": ("label",),
    "merge": ("labels", "into"),
    "paint": ("label", "rle"),
}


@dataclass(frozen=True)
class OpEffect:
    """What one applied operation did, in labels (each tuple sorted ascending).

    ``created``: labels that were not in the frame before it. ``reshaped``: labels that stay but whose
    pixels changed (a redrawn cell, a cell that lost pixels to a polygon, the ``into`` of a merge).
    ``removed``: labels that were in the frame and are not after it (deleted, merged away, emptied).
    ``detached``: labels that stay and whose links to other cells are to be cut (the ``into`` of a merge: a merged
    cell starts with no parent and no daughter until the user links it, decision D3).
    """

    op_id: str
    created: tuple[int, ...]
    reshaped: tuple[int, ...]
    removed: tuple[int, ...]
    detached: tuple[int, ...] = ()


@dataclass(frozen=True)
class MaskEditReport:
    """What applying a frame's operations did, by operation id.

    ``applied``, ``not_applicable`` (``(id, reason)``), ``stale`` and ``unknown`` partition the operations
    (an operation with no id is reported as ``"#<its index in the list>"``). ``effects`` has one
    :class:`OpEffect` per applied operation, in order. ``emptied`` lists ``(label, id of the operation that
    emptied it)`` for every cell another cell's shape took the last pixel of. ``created``, ``reshaped`` and
    ``removed`` are the net change from the input frame to the effective one, computed by comparing the two
    images: a label created and erased again by later operations is in neither. ``detached`` is the labels a merge
    made the ``into`` of that are still in the frame after every operation: their links are cut (the cell starts
    unlinked).
    """

    applied: tuple[str, ...]
    not_applicable: tuple[tuple[str, str], ...]
    stale: tuple[str, ...]
    unknown: tuple[str, ...]
    effects: tuple[OpEffect, ...]
    emptied: tuple[tuple[int, str], ...]
    created: frozenset[int]
    reshaped: frozenset[int]
    removed: frozenset[int]
    detached: frozenset[int] = frozenset()


# --- shapes -----------------------------------------------------------------------------------------------


def _is_int(value: object) -> bool:
    return isinstance(value, numbers.Integral) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, numbers.Real) and not isinstance(value, bool) and math.isfinite(float(value))


def _vertices(polygon: object) -> list[tuple[float, float]] | None:
    """*polygon* as at least three ``(x, y)`` pairs of finite numbers, or ``None``."""
    if not isinstance(polygon, (list, tuple)) or len(polygon) < 3:
        return None
    out: list[tuple[float, float]] = []
    for vertex in polygon:
        if not isinstance(vertex, (list, tuple)) or len(vertex) != 2 or not all(_is_number(v) for v in vertex):
            return None
        out.append((float(vertex[0]), float(vertex[1])))
    return out


def rasterise_polygon(polygon: Sequence[Sequence[float]], shape: tuple[int, int]) -> np.ndarray:
    """The boolean image of *shape* ``(rows, columns)`` whose pixel centres lie inside *polygon* (even-odd).

    Coordinates are ``[x, y]`` in pixel-edge units, as the module docstring specifies. Raises ``ValueError``
    for fewer than three vertices or a non-finite coordinate.
    """
    verts = _vertices(polygon)
    if verts is None:
        raise ValueError("a polygon needs three or more [x, y] vertices of finite numbers")
    rows, cols = shape
    inside = np.zeros((rows, cols), dtype=bool)
    xs = np.array([v[0] for v in verts])
    ys = np.array([v[1] for v in verts])
    r0 = max(0, int(math.floor(ys.min() - 0.5)))
    r1 = min(rows, int(math.ceil(ys.max() + 0.5)) + 1)
    c0 = max(0, int(math.floor(xs.min() - 0.5)))
    c1 = min(cols, int(math.ceil(xs.max() + 0.5)) + 1)
    if r0 >= r1 or c0 >= c1:
        return inside
    py = np.arange(r0, r1, dtype=float) + 0.5
    px = np.arange(c0, c1, dtype=float) + 0.5
    block = np.zeros((r1 - r0, c1 - c0), dtype=bool)
    for (x1, y1), (x2, y2) in zip(verts, verts[1:] + verts[:1]):
        if y1 == y2:
            continue
        straddles = (y1 > py) != (y2 > py)
        crossing = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
        block ^= straddles[:, None] & (px[None, :] < crossing[:, None])
    inside[r0:r1, c0:c1] = block
    return inside


def encode_rle(pixels: np.ndarray) -> list[int]:
    """The run-length encoding of a boolean image: ``[start0, length0, ...]`` over row-major flat indices."""
    flat = np.asarray(pixels, dtype=bool).ravel()
    padded = np.concatenate(([False], flat, [False])).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    out: list[int] = []
    for start, end in zip(edges[::2], edges[1::2]):
        out.extend((int(start), int(end - start)))
    return out


def decode_rle(rle: object, shape: tuple[int, int]) -> np.ndarray | None:
    """The boolean image of *shape* that *rle* encodes, or ``None`` when it is not a valid encoding for it.

    Invalid: not a list of integers, an odd count, a negative start, a run shorter than one, runs that are
    not ascending or that overlap, or a run past the end of the frame. An empty list is valid and is all
    ``False``.
    """
    if not isinstance(rle, (list, tuple)) or len(rle) % 2 or not all(_is_int(v) for v in rle):
        return None
    size = int(shape[0]) * int(shape[1])
    flat = np.zeros(size, dtype=bool)
    cursor = 0
    for start, length in zip(rle[::2], rle[1::2]):
        start, length = int(start), int(length)
        if start < cursor or length < 1 or start + length > size:
            return None
        flat[start : start + length] = True
        cursor = start + length
    return flat.reshape(shape)


# --- labels -----------------------------------------------------------------------------------------------


def _named_labels(op: Mapping) -> list[int]:
    """Every integer label an operation names, whatever its kind and whether or not it is well formed."""
    names: list[object] = [op.get("label"), op.get("into")]
    labels = op.get("labels")
    if isinstance(labels, (list, tuple)):
        names.extend(labels)
    return [int(v) for v in names if _is_int(v)]


def minted_labels(ops: Sequence[Mapping], fov: str, timepoint: str) -> set[int]:
    """Every label the operations of one field-frame name: what an ``add`` or ``paint`` minted, and what the rest address.

    A superset of the labels minted on purpose, taken so that a label never comes back to life under an
    operation that still names it, including one that is stale or refused today.
    """
    out: set[int] = set()
    for op in ops:
        if isinstance(op, Mapping) and op.get("fov") == fov and op.get("timepoint") == timepoint:
            out.update(_named_labels(op))
    return out


def named_cells(value: object, fov: str, timepoint: str) -> set[int]:
    """Every label a nested structure addresses on field-frame ``(fov, timepoint)`` as a cell triple ``[fov, timepoint, label]``.

    Used on the track corrections file's operations (``cell``, ``parent`` and ``child`` are such triples, and so is anything a
    later All-Well adds in the same shape), walked recursively so a key this version does not know is still read. A triple
    for another field-frame, or whose label is not an integer, names nothing here.
    """
    out: set[int] = set()
    if isinstance(value, Mapping):
        for item in value.values():
            out |= named_cells(item, fov, timepoint)
    elif isinstance(value, (list, tuple)):
        if len(value) == 3 and value[0] == fov and value[1] == timepoint and _is_int(value[2]):
            out.add(int(value[2]))
        else:
            for item in value:
                out |= named_cells(item, fov, timepoint)
    return out


def high_water(marks: object, fov: str, timepoint: str) -> int:
    """The largest label field-frame ``(fov, timepoint)`` has ever had written, from the ``{fov: {timepoint: label}}`` record
    the mask corrections file keeps; ``0`` for a frame it has none for or a record that is not that shape."""
    frames = marks.get(fov) if isinstance(marks, Mapping) else None
    value = frames.get(timepoint) if isinstance(frames, Mapping) else None
    return int(value) if _is_int(value) else 0


def raised_high_water(marks: object, ops: Sequence[Mapping]) -> dict:
    """A copy of the high-water record *marks* raised to cover every label *ops* name, each for its own field-frame.

    It only ever raises: withdrawing an operation does not call this with a smaller number, so the record is the largest label
    that file has ever held for the frame, whether or not the operation that held it is still there.
    """
    out: dict = {f: dict(t) if isinstance(t, Mapping) else {} for f, t in marks.items()} if isinstance(marks, Mapping) else {}
    for op in ops:
        if not (isinstance(op, Mapping) and isinstance(op.get("fov"), str) and isinstance(op.get("timepoint"), str)):
            continue
        top = max(_named_labels(op), default=0)
        frames = out.setdefault(op["fov"], {})
        if top > high_water(out, op["fov"], op["timepoint"]):
            frames[op["timepoint"]] = top
    return out


def next_label(
    mask: np.ndarray,
    ops: Sequence[Mapping],
    fov: str,
    timepoint: str,
    taken: Iterable[int] = (),
) -> int:
    """The label for a cell about to be added to field-frame ``(fov, timepoint)``: one more than the largest of the
    original frame's labels, every label any of *ops* names for that field-frame, and every label in *taken*.

    *mask* is the **original** label image (not the effective one: a label an erased cell held stays taken
    through the operation that names it). *taken* is everything else that has ever named a label of this frame and can
    outlive the operation that minted it: the high-water mark the mask corrections file keeps (withdrawing an operation
    does not lower it), the labels the track corrections file's operations address, and the curation overrides. A label is
    therefore never given out twice, undo included, so a link or an override written for a cell cannot attach to a later
    one. *ops* may hold other fields' and frames' operations; they are ignored.
    """
    top = int(mask.max()) if mask.size else 0
    return max(top, *minted_labels(ops, fov, timepoint), *(int(v) for v in taken), 0) + 1


# --- applying ---------------------------------------------------------------------------------------------


class _Frame:
    """The working label image of one :func:`apply_mask_edits` call and the effects it has recorded.

    A 2-D *mask* is one frame; a 3-D one is a ``ZYX`` stack whose page ``i`` holds acquisition plane ``plane_indices[i]``."""

    def __init__(self, mask: np.ndarray, plane_indices: Sequence[int] | None = None) -> None:
        self.mask = mask.copy()
        self.limit = int(np.iinfo(mask.dtype).max) if np.issubdtype(mask.dtype, np.integer) else None
        self.planes = tuple(int(i) for i in plane_indices) if plane_indices is not None else tuple(range(mask.shape[0])) \
            if mask.ndim == 3 else None

    def has(self, label: int) -> bool:
        return bool((self.mask == label).any())

    def fits(self, label: int) -> bool:
        return label > 0 and (self.limit is None or label <= self.limit)

    def page(self, op: Mapping) -> np.ndarray | str:
        """The 2-D image a pixel operation draws on: the frame itself for a 2-D one, else the page holding the operation's
        ``plane_index`` (a view, so a write lands in the frame); a reason (:data:`REASON_NO_PLANE`,
        :data:`REASON_PLANE_NOT_HELD`) when the operation has none or the stack does not hold it."""
        if self.mask.ndim == 2:
            return self.mask
        plane = op.get("plane_index")
        if not _is_int(plane):
            return REASON_NO_PLANE
        if int(plane) not in self.planes:
            return REASON_PLANE_NOT_HELD
        return self.mask[self.planes.index(int(plane))]

    def take(self, label: int, pixels: np.ndarray, page: np.ndarray | None = None) -> tuple[list[int], list[int]]:
        """Set *pixels* of *page* (the frame when ``None``) to *label*; return ``(reshaped, emptied)`` among the cells they
        were taken from. A cell is emptied when no pixel of it is left anywhere in the frame."""
        page = self.mask if page is None else page
        victims = np.unique(page[pixels])
        victims = [int(v) for v in victims if v not in (0, label)]
        page[pixels] = label
        emptied = [v for v in victims if not self.has(v)]
        return [v for v in victims if v not in emptied], emptied


def split_check(frame_after: np.ndarray, label: int) -> bool:
    """Whether the voxels of *label* in *frame_after* are no longer one object: ``True`` when they fall in more than one
    26-connected component (8-connected for a 2-D image), counting a voxel that touches another only at a corner as joined.

    The check is on the label's own crop, so it costs the cell and not the volume. A label with no voxel is not split."""
    from scipy import ndimage

    where = np.argwhere(np.asarray(frame_after) == label)
    if len(where) == 0:
        return False
    low, high = where.min(axis=0), where.max(axis=0) + 1
    crop = np.asarray(frame_after)[tuple(slice(int(a), int(b)) for a, b in zip(low, high))] == label
    _labelled, count = ndimage.label(crop, structure=np.ones((3,) * crop.ndim, dtype=bool))
    return count > 1


def _shape_pixels(kind: str, op: Mapping, shape: tuple[int, int]) -> np.ndarray | None:
    """The pixels an ``add``/``redraw``/``paint`` operation covers, or ``None`` when its shape is malformed."""
    if kind == "paint":
        return decode_rle(op["rle"], shape)
    verts = _vertices(op["polygon"])
    return None if verts is None else rasterise_polygon(verts, shape)


def _draw(frame: _Frame, kind: str, op: Mapping, label: int) -> tuple[OpEffect | str, list[int]]:
    """Apply a shape operation. Returns ``(effect-or-reason, emptied)``; a reason string means refused."""
    page = frame.page(op)
    if isinstance(page, str):
        return page, []
    pixels = _shape_pixels(kind, op, page.shape)
    if pixels is None:
        return REASON_MALFORMED, []
    if not pixels.any():
        return REASON_NO_PIXELS, []
    existed = frame.has(label)
    page[page == label] = 0
    reshaped, emptied = frame.take(label, pixels, page)
    created = () if existed else (label,)
    own = (label,) if existed else ()
    return OpEffect(str(op.get("id")), created, tuple(sorted(reshaped + list(own))), tuple(sorted(emptied))), emptied


def _delete(frame: _Frame, op: Mapping, label: int) -> OpEffect | str:
    """``delete``: the cell's pixels become background, on every plane, or on the one the operation names (a volume only)."""
    plane = op.get("plane_index")
    if frame.mask.ndim == 3 and plane is not None:
        page = frame.page(op)
        if isinstance(page, str):
            return page
        if not (page == label).any():
            return REASON_NO_LABEL
        page[page == label] = 0
        left = frame.has(label)
        return OpEffect(str(op.get("id")), (), (label,) if left else (), () if left else (label,))
    frame.mask[frame.mask == label] = 0
    return OpEffect(str(op.get("id")), (), (), (label,))


def _apply_one(frame: _Frame, kind: str, op: Mapping) -> tuple[OpEffect | str, list[int]]:
    """One operation against the working frame: ``(effect, emptied)``, or ``(reason, [])`` when refused."""
    if kind == "merge":
        return _merge(frame, op), []
    label = op["label"]
    if not _is_int(label) or not frame.fits(int(label)):
        return REASON_MALFORMED, []
    label = int(label)
    if kind == "add" and frame.has(label):
        return REASON_LABEL_TAKEN, []
    if kind in ("redraw", "delete") and not frame.has(label):
        return REASON_NO_LABEL, []
    if kind == "delete":
        return _delete(frame, op, label), []
    return _draw(frame, kind, op, label)


def _refuse_a_split(frame: _Frame, before: np.ndarray) -> str | None:
    """The sentence refusing the operation just applied to *frame* when it left a cell it touched in two pieces that were
    not two before, else ``None``. The caller puts *before* back."""
    # heavy: would load tifffile
    from review.domain.z_view import split_refusal

    moved = before != frame.mask
    for label in sorted(set(np.unique(before[moved]).tolist()) | set(np.unique(frame.mask[moved]).tolist())):
        if label and split_check(frame.mask, label) and not split_check(before, label):
            return split_refusal(label)
    return None


def _merge(frame: _Frame, op: Mapping) -> OpEffect | str:
    labels, into = op["labels"], op["into"]
    if not isinstance(labels, (list, tuple)) or not all(_is_int(v) for v in labels) or not _is_int(into):
        return REASON_MALFORMED
    distinct = sorted({int(v) for v in labels})
    if len(distinct) < 2 or int(into) not in distinct or not all(frame.fits(v) for v in distinct):
        return REASON_BAD_MERGE
    if not all(frame.has(v) for v in distinct):
        return REASON_NO_LABEL
    into = int(into)
    away = [v for v in distinct if v != into]
    frame.mask[np.isin(frame.mask, away)] = into
    return OpEffect(str(op.get("id")), (), (into,), tuple(away), (into,))


def _is_stale(op: Mapping, frame_checksum: str | None) -> bool:
    if frame_checksum is None:
        return False
    frames = op["frames"]
    return not isinstance(frames, Mapping) or frames.get(op["timepoint"]) != frame_checksum


def _labels_in(image: np.ndarray) -> set[int]:
    """The non-zero labels of *image*. A 16-bit (or narrower) unsigned image is counted with ``bincount``, which is one
    pass over the pixels; ``np.unique`` sorts the whole image, and that sort was most of the time of applying a frame's
    edits to a 1024 x 1024 label image."""
    if image.dtype.kind == "u" and image.dtype.itemsize <= 2:
        return {int(v) for v in np.flatnonzero(np.bincount(image.ravel()))} - {0}
    return set(np.unique(image).tolist()) - {0}


def apply_mask_edits(
    mask: np.ndarray,
    ops: Sequence[Mapping],
    frame_checksum: str | None,
    *,
    plane_indices: Sequence[int] | None = None,
) -> tuple[np.ndarray, MaskEditReport]:
    """The label image after *ops*, applied in list order, and a report of what each one did.

    *mask* is one field-frame's 2-D integer label image (0 is background; a label is the cell's nucleus id)
    and is not mutated; the result is a new array of the same dtype and shape. *ops* are that field-frame's
    operations. *frame_checksum* is the archive's checksum text of this frame, which each operation's
    ``frames[timepoint]`` must equal or it is ``stale`` and changes nothing; ``None`` means the archive is
    not on this machine and no operation can be checked, so none is stale.

    *mask* may also be a ``ZYX`` stack (a whole-volume dataset's labels): *plane_indices* then gives the acquisition plane of
    each page (``range(depth)`` when ``None``), a pixel operation is applied to the page of its ``plane_index``, and an
    operation that would split a cell is refused (see the module docstring, **A volume**).
    """
    frame = _Frame(np.asarray(mask), plane_indices)
    applied: list[str] = []
    not_applicable: list[tuple[str, str]] = []
    stale: list[str] = []
    unknown: list[str] = []
    effects: list[OpEffect] = []
    emptied: list[tuple[int, str]] = []
    for index, op in enumerate(ops):
        op_id = op.get("id") if isinstance(op, Mapping) else None
        op_id = op_id if isinstance(op_id, str) and op_id else f"#{index}"
        kind = op.get("op") if isinstance(op, Mapping) else None
        if kind not in _KINDS:
            unknown.append(op_id)
            continue
        if not all(key in op for key in (*_REQUIRED[kind], "frames", "timepoint")):
            not_applicable.append((op_id, REASON_MALFORMED))
            continue
        if _is_stale(op, frame_checksum):
            stale.append(op_id)
            continue
        volume_pixels = frame.mask.ndim == 3 and kind != "merge" and (kind != "delete" or op.get("plane_index") is not None)
        before = frame.mask.copy() if volume_pixels else None
        result, gone = _apply_one(frame, kind, dict(op, id=op_id))
        if before is not None and not isinstance(result, str):
            split = _refuse_a_split(frame, before)
            if split is not None:
                frame.mask[...] = before
                result, gone = split, []
        if isinstance(result, str):
            not_applicable.append((op_id, result))
            continue
        applied.append(op_id)
        effects.append(result)
        emptied.extend((label, op_id) for label in gone)
    original = np.asarray(mask)
    before, after = _labels_in(original), _labels_in(frame.mask)
    kept = sorted(before & after)
    # a kept label is reshaped when its pixel set differs: some pixel where the two images differ held it before or holds it
    # after. One pass over the differing pixels, not one full-image comparison per label (which is quadratic in the labels).
    moved = original != frame.mask
    touched = set(np.unique(original[moved]).tolist()) | set(np.unique(frame.mask[moved]).tolist())
    changed = frozenset(v for v in kept if v in touched)
    report = MaskEditReport(
        applied=tuple(applied),
        not_applicable=tuple(not_applicable),
        stale=tuple(stale),
        unknown=tuple(unknown),
        effects=tuple(effects),
        emptied=tuple(emptied),
        created=frozenset(after - before),
        reshaped=changed,
        removed=frozenset(before - after),
        detached=frozenset(v for e in effects for v in e.detached) & after,
    )
    return frame.mask, report
