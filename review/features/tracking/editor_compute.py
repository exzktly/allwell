"""What the editor draws for one field-frame, worked out with no widget: outline pixels, their ink, the cells' centres.

The editor (:mod:`.editor_view`) shows a whole label image with every cell outlined in the ink of its link state
(:mod:`.link_state_compute`; the inks are the viewer's, ``viewer_view.link_ink``, passed in so this module needs no
theme). Everything here is numpy on a label image and a few dictionaries.

**A cell with no row in the links.** The links table has a row for every tracked cell and nothing for a label the
pipeline never tracked or a cell an operation made. Such a cell has, by definition, no parent and no daughter, and
:func:`cell_states` says so under the same exemption as every other cell: a cell of the field's first timepoint cannot
have a parent and one of its last cannot have a daughter (:func:`unlinked_state`). The colour is therefore "whatever the
cause", as decision D4 asks, and never the ordinary ink for a cell that is linked to nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

import numpy as np

from review.features.tracking import link_state_compute as states


def boundary(mask: np.ndarray) -> np.ndarray:
    """The one-pixel boundary of every cell of *mask* (bool, same shape): a pixel of a cell with a 4-neighbour that is
    not the same label (another cell, background, or the frame's edge)."""
    m = np.asarray(mask)
    padded = np.pad(m, 1, mode="constant", constant_values=0)
    centre = padded[1:-1, 1:-1]
    return (centre != 0) & (
        (centre != padded[:-2, 1:-1]) | (centre != padded[2:, 1:-1])
        | (centre != padded[1:-1, :-2]) | (centre != padded[1:-1, 2:])
    )


def _rgb(ink: str) -> tuple[int, int, int]:
    text = ink.lstrip("#")
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)


def outline_rgba(mask: np.ndarray, state_of: Mapping[int, str], ink_of: Callable[[str], str]) -> np.ndarray:
    """An ``(H, W, 4)`` uint8 image: each boundary pixel in the ink of its cell's state, fully opaque; every other pixel
    transparent. A label *state_of* does not name is drawn in the ``NEITHER`` ink."""
    m = np.asarray(mask)
    rgba = np.zeros((*m.shape, 4), dtype=np.uint8)
    edge = boundary(m)
    for label in np.unique(m[edge]).tolist():
        pixels = edge & (m == label)
        rgba[pixels, :3] = _rgb(ink_of(state_of.get(int(label), states.NEITHER)))
        rgba[pixels, 3] = 255
    return rgba


def footprint_rgba(stack: np.ndarray, state_of: Mapping[int, str], ink_of: Callable[[str], str],
                   keep: np.ndarray) -> np.ndarray:
    """An ``(H, W, 4)`` uint8 image of a projection's outlines: each cell's **footprint** (every pixel any plane of the cell
    covers, ``pipeline.zstack_cells``) bounded in the ink of the cell's state, whatever other cell lies over it, then only the
    pixels *keep* says are drawn (the shared look-only dash, ``ui.dash_mask``), so the picture reads as look-only. *stack* is the
    ``ZYX`` label stack; *keep* is ``(H, W)`` bool. Every other pixel is transparent."""
    # heavy: would load scipy
    from pipeline.zstack_cells import cell_footprints

    rgba = np.zeros((*stack.shape[1:], 4), dtype=np.uint8)
    for label, (ys, xs, footprint) in cell_footprints(stack).items():
        edge = boundary(np.where(footprint, label, 0))
        part = rgba[ys, xs]                                  # a view: the write lands in rgba
        part[edge, :3] = _rgb(ink_of(state_of.get(int(label), states.NEITHER)))
        part[edge, 3] = 255
    rgba[~np.asarray(keep, dtype=bool), 3] = 0
    return rgba


def label_centres(mask: np.ndarray) -> dict[int, tuple[float, float]]:
    """``{label: (row, col)}``: the centroid of every cell, in pixel-centre coordinates (a one-pixel cell at row 3,
    column 5 is ``(3.0, 5.0)``)."""
    m = np.asarray(mask)
    rows, cols = np.nonzero(m)
    if not len(rows):
        return {}
    labels = m[rows, cols].astype(np.int64)
    top = int(labels.max()) + 1
    count = np.bincount(labels, minlength=top)
    sum_r = np.bincount(labels, weights=rows, minlength=top)
    sum_c = np.bincount(labels, weights=cols, minlength=top)
    return {int(v): (float(sum_r[v] / count[v]), float(sum_c[v] / count[v])) for v in np.nonzero(count)[0] if v}


def label_boxes(mask: np.ndarray) -> dict[int, tuple[int, int, int, int]]:
    """``{label: (top, left, bottom, right)}``: the bounding box of every cell, ``bottom`` and ``right`` one past the last pixel
    (so ``right`` is the x of the box's right edge in image coordinates)."""
    m = np.asarray(mask)
    rows, cols = np.nonzero(m)
    if not len(rows):
        return {}
    order = np.argsort(m[rows, cols], kind="stable")
    labels, rows, cols = m[rows, cols][order], rows[order], cols[order]
    found, start = np.unique(labels, return_index=True)
    top, bottom = np.minimum.reduceat(rows, start), np.maximum.reduceat(rows, start) + 1
    left, right = np.minimum.reduceat(cols, start), np.maximum.reduceat(cols, start) + 1
    return {int(k): (int(t), int(le), int(b), int(r)) for k, t, le, b, r in zip(found, top, left, bottom, right)}


def unlinked_state(timepoint: str, bounds: tuple[str, str] | None) -> str:
    """The state of a cell with no row in the links at *timepoint*, in a field whose first and last timepoints are
    *bounds* (``None``: not known, so no exemption at either end)."""
    first, last = bounds if bounds is not None else (None, None)
    no_parent, no_daughter = timepoint != first, timepoint != last
    if no_parent and no_daughter:
        return states.BOTH
    if no_parent:
        return states.NO_PARENT
    if no_daughter:
        return states.NO_DAUGHTER
    return states.NEITHER


def cell_states(
    mask: np.ndarray,
    fov: str,
    timepoint: str,
    link_states: Mapping[tuple[str, str, int], str],
    bounds: Mapping[str, tuple[str, str]],
) -> dict[int, str]:
    """``{label: state}`` for every cell of *mask*: the state the links give it, else :func:`unlinked_state`."""
    field = bounds.get(fov)
    out: dict[int, str] = {}
    for label in np.unique(np.asarray(mask)).tolist():
        if label == 0:
            continue
        out[int(label)] = link_states.get((fov, timepoint, int(label))) or unlinked_state(timepoint, field)
    return out


def stepped(index: int, delta: int, count: int) -> int:
    """*index* moved by *delta* within ``0 .. count - 1`` (clamped; ``-1`` when there is nothing to step through)."""
    return -1 if count <= 0 else min(max(index + delta, 0), count - 1)


def field_timepoints(record: Mapping | None, fov: str, linked: Sequence[str]) -> list[str]:
    """The timepoints of field *fov* in order: the record's list for it with its interior gaps (:func:`interior_gaps`) put
    back in the well's order, else the *linked* tokens in the record's own timepoint order (and plain string order for any it
    does not list). A gap stays in the sequence so the editor shows it as a frame with no segmentation rather than stepping
    over it as if the field had no frame there (row U62)."""
    fields = (record or {}).get("fields") if isinstance(record, Mapping) else None
    entry = fields.get(fov) if isinstance(fields, Mapping) else None
    listed = entry.get("timepoints") if isinstance(entry, Mapping) else None
    if listed:
        gaps = interior_gaps(record, fov)
        if not gaps:
            return [str(t) for t in listed]
        order = {str(t): i for i, t in enumerate(record.get("timepoints") or ())}
        return sorted({str(t) for t in listed} | gaps, key=lambda t: order[t])
    order = {str(t): i for i, t in enumerate((record or {}).get("timepoints") or ())} if isinstance(record, Mapping) else {}
    return sorted({str(t) for t in linked}, key=lambda t: (order.get(t, len(order)), t))


def interior_gaps(record: Mapping | None, fov: str) -> set[str]:
    """The timepoints the record lists as gaps of field *fov* (``fields[fov]["gaps"]``, frames whose segmentation failed or
    is missing) that lie between the field's first and last listed timepoints, by the well's order
    (``record["timepoints"]``). A gap before the field's first frame or after its last is not a frame of its sequence; with no
    well order a gap cannot be placed, and none is returned."""
    if not isinstance(record, Mapping):
        return set()
    fields = record.get("fields")
    entry = fields.get(fov) if isinstance(fields, Mapping) else None
    if not isinstance(entry, Mapping):
        return set()
    order = {str(t): i for i, t in enumerate(record.get("timepoints") or ())}
    listed = [order[str(t)] for t in entry.get("timepoints") or () if str(t) in order]
    if not listed:
        return set()
    first, last = min(listed), max(listed)
    return {str(t) for t in entry.get("gaps") or () if str(t) in order and first < order[str(t)] < last}
