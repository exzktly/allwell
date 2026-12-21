"""What a Motile Tracker return changes, as edit operations (tracker rows L7, L8 and R2 to R4).

:func:`compare` sets the links and label stack that were *sent* (read from the bundle folder, never from the archive:
what the user was shown, which with local mask edits is not what the archive holds) beside the ones that came back,
and says what the user did: cells erased, cells redrawn, cells added, cells deleted from the tracks, links cut, links
made. :func:`to_ops` turns that into operations, all stamped ``source`` ``"motile-tracker"`` and one ``batch`` so a
whole return can be withdrawn, in the order they apply: first the mask operations of
``review.persistence.mask_edits`` (``delete`` of an erased cell, ``paint`` of a redrawn or added one, with the cell's
pixels as the run-length encoding of ``review.domain.mask_edits``), then the track operations of
``review.persistence.track_edits`` (``delete``, ``cut`` and ``link``). :func:`split_ops` separates the two lists,
because each goes to its own writer in ``controller``. :func:`summary` words the notice that offers them.

The masks are diffed cell by cell, frame by frame, on the labels that were sent:

* a label only in the return is a new cell: a ``paint``, with the label the editor gave it (its returned value less
  its frame's ``timepoint index * node_id_base``) unless that is not a valid nucleus id or is already taken in that
  field-frame (by the sent frame, by a label any mask operation of the well names, or by another new cell of this
  return), in which case the next free label is chosen by the rule of ``review.domain.mask_edits.next_label`` and
  the cell is marked ``renumbered``;
* a label only in what was sent is an erased cell: a mask ``delete``;
* a label in both whose pixels differ is a redrawn cell: a ``paint`` of its returned pixels, same label, so its
  links stay.

Because a mask operation leaves the effective links as the mask rules say (a cell removed from the frame is taken
out of the tracks, a new cell starts unlinked), a cell the returned *graph* lacks is a track ``delete`` only while its
pixels are still in the returned frame; an erased cell needs no second operation. A link that touches a new cell is a
track ``link`` like any other, written after the ``paint`` that creates the cell. A link or a cut whose end is a cell
that no longer exists is not written and is counted in ``links_not_importable``.

Two histories are never merged: a return whose field was edited in All-Well after it was sent, by adding or
withdrawing any mask or track operation, is refused by :func:`edits_since`, and the notice offers to discard it.
Qt-free; pandas and numpy only.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from domain.image_identity import normalize_fov
from review.domain import mask_edits as mask_domain
from review.features.tracking import bundle_compute
from review.features.tracking.bundle_compute import ReturnRejected

#: A cell as every other part of the feature addresses it: ``(fov, timepoint token, nucleus_id)``.
Cell = tuple[str, str, int]

#: The ``source`` of every operation that comes back from Motile Tracker.
SOURCE = "motile-tracker"
#: The notice's lead when there is something to apply or to read.
LEAD = "Corrections came back from Motile Tracker."
#: The notice's lead when the return is refused because the field was edited after it was sent.
STALE_LEAD = "The corrections are out of date."


@dataclass(frozen=True)
class MaskPaint:
    """One cell's returned pixels: ``cell`` (its final label), ``rle`` (``review.domain.mask_edits.encode_rle`` of them)
    and, for a new cell, whether its label had to be chosen here (``renumbered``) and the value the return held
    (``returned``, a node id). A volume's cell carries ``planes`` and ``cleared`` instead of one ``rle``."""

    cell: Cell
    rle: tuple[int, ...]
    returned: int = 0
    renumbered: bool = False
    #: A whole-volume field's cell is drawn plane by plane (``rle`` is then empty): ``(plane_index, rle)`` of each plane
    #: whose pixels of the cell differ from the sent ones and still hold some, ``plane_index`` the **acquisition** plane
    #: (``review.domain.mask_edits`` addresses a pixel operation by it), and ``cleared``, the planes the cell was on and the return
    #: took it off. ``by_plane`` says the cell is a volume's (both may then be empty); all three are unset for a 2-D field.
    planes: tuple[tuple[int, tuple[int, ...]], ...] = ()
    cleared: tuple[int, ...] = ()
    by_plane: bool = False


@dataclass(frozen=True)
class Comparison:
    """What the return differs in. Every tuple is sorted by timepoint index, then label."""

    deletes: tuple[Cell, ...]                   # a cell of the sent graph that is not in the returned one, pixels kept
    cuts: tuple[Cell, ...]                      # the child of each link taken away
    links: tuple[tuple[Cell, Cell], ...]        # (parent, child), the parent the returned graph gives the child
    mask_erased: tuple[Cell, ...]               # a cell sent whose label is not in the returned frame
    mask_redrawn: tuple[MaskPaint, ...]         # a cell in both whose returned pixels are not the ones sent
    mask_added: tuple[MaskPaint, ...]           # a label in the returned frame that was not sent
    links_not_importable: int                   # returned links with a cell that does not exist at either end
    #: children that moved from one surviving parent to another. Each is cut from its old parent before the links are
    #: made: the engine declines a link to a parent that already has two daughters, so two parents swapping a daughter
    #: each would decline the other's link whichever came first. Not counted in the summary: the user made one link.
    reparented: tuple[Cell, ...] = ()


def _is_missing(value: object) -> bool:
    return value is None or bool(pd.isna(value))


def _parent_map(table: pd.DataFrame) -> dict[int, int]:
    """``child node id -> parent node id`` for every row of *table* that has a parent."""
    out: dict[int, int] = {}
    for node, parent in zip(table["node_id"].tolist(), table["parent_node_id"].tolist()):
        if not _is_missing(node) and not _is_missing(parent):
            out[int(node)] = int(parent)
    return out


def _node_ids(table: pd.DataFrame) -> set[int]:
    return {int(n) for n in table["node_id"].tolist() if not _is_missing(n)}


def _token(timepoints: Sequence[str], index: int) -> str:
    return str(timepoints[index]) if 0 <= index < len(timepoints) else f"#{index}"


def _reject_two_parents(returned: pd.DataFrame, *, well: str, fov: str, timepoints: Sequence[str], base: int) -> None:
    counts: dict[int, int] = {}
    for node in returned["node_id"].tolist():
        if not _is_missing(node):
            counts[int(node)] = counts.get(int(node), 0) + 1
    twice = sorted(n for n, k in counts.items() if k > 1)
    if twice:
        node = twice[0]
        raise ReturnRejected(
            f"The returned tracks give {well} · field {fov}, {_token(timepoints, node // base)}, "
            f"cell {node % base} two parents, which All-Well cannot hold. Nothing was imported."
        )


# --- the masks ------------------------------------------------------------------------------------------------------


@dataclass
class _Masks:
    """What the frame-by-frame diff found, in nodes (``frame index * base + label``) until it is turned into cells."""

    erased: set[int]
    present: set[int]                   # nodes whose label is in both the sent and the returned frame
    redrawn: list[int]
    added: dict[tuple[int, int], MaskPaint]     # (frame index, returned value) -> the cell it became
    sent_pixels: set[int]               # every node the sent stack holds


def _differing(sent_frame: np.ndarray, returned_frame: np.ndarray, offset: int, common: set[int]) -> list[int]:
    """The nodes of *common* whose returned pixels are not the ones sent, in one pass over the frame.

    A returned pixel is read as its node id less *offset* (never reduced modulo the base: an added cell has an id of the
    editor's choosing and its remainder could equal a real label), and a pixel on which the two readings disagree names
    every cell it touches.
    """
    nodes = np.asarray(sorted(common), dtype=np.int64)
    returned_ids = np.where(np.isin(returned_frame, nodes), returned_frame - offset, 0)
    sent_ids = np.where(np.isin(sent_frame, nodes - offset), sent_frame, 0)
    differ = returned_ids != sent_ids
    if not differ.any():
        return []
    flagged = set(np.unique(returned_ids[differ]).tolist()) | set(np.unique(sent_ids[differ]).tolist())
    flagged.discard(0)
    return sorted(offset + i for i in flagged)


def _new_label(
    candidate: int, base: int, taken: set[int], sent_frame: np.ndarray, mask_ops: Sequence[Mapping], fov: str,
    token: str, assigned: list[dict],
) -> int:
    """The label of a new cell: the editor's own when it is a valid nucleus id nothing in the field-frame holds,
    else the next free one by ``review.domain.mask_edits.next_label``."""
    if 1 <= candidate <= base - 1 and candidate not in taken:
        return candidate
    return mask_domain.next_label(sent_frame, [*mask_ops, *assigned], fov, token)


def _planes_of(
    returned_cell: np.ndarray, sent_cell: np.ndarray | None, plane_indices: Sequence[int]
) -> tuple[tuple[tuple[int, tuple[int, ...]], ...], tuple[int, ...]]:
    """``(planes, cleared)`` of one cell of a ``ZYX`` stack: *returned_cell* and *sent_cell* are the boolean ZYX masks of its
    returned and its sent pixels (``None``: it was not sent). A plane whose page is unchanged is left out; one that is
    changed and still holds the cell is ``(plane_index, rle of its page)``; one that held it and does not now is cleared."""
    drawn: list[tuple[int, tuple[int, ...]]] = []
    cleared: list[int] = []
    for z, plane in enumerate(plane_indices):
        page = returned_cell[z]
        if sent_cell is not None and np.array_equal(page, sent_cell[z]):
            continue
        if page.any():
            drawn.append((int(plane), tuple(mask_domain.encode_rle(page))))
        else:
            cleared.append(int(plane))
    return tuple(drawn), tuple(cleared)


def _diff_masks(
    sent_labels: np.ndarray, returned_labels: np.ndarray, *, fov: str, timepoints: Sequence[str], base: int,
    mask_ops: Sequence[Mapping], plane_indices: Sequence[int] | None = None,
) -> _Masks:
    found = _Masks(set(), set(), [], {}, set())
    for t in range(returned_labels.shape[0]):
        offset, token = t * base, _token(timepoints, t)
        returned_frame = np.asarray(returned_labels[t]).astype(np.int64, copy=False)
        sent_frame = np.asarray(sent_labels[t]).astype(np.int64, copy=False)
        returned_nodes = {int(v) for v in np.unique(returned_frame) if v}
        sent_nodes = {offset + int(v) for v in np.unique(sent_frame) if v}
        found.sent_pixels |= sent_nodes
        found.erased |= sent_nodes - returned_nodes
        common = sent_nodes & returned_nodes
        found.present |= common
        if common:
            found.redrawn.extend(_differing(sent_frame, returned_frame, offset, common))
        taken = {n - offset for n in sent_nodes} | mask_domain.minted_labels(mask_ops, fov, token)
        assigned: list[dict] = []
        for value in sorted(returned_nodes - sent_nodes):
            label = _new_label(value - offset, base, taken, sent_frame, mask_ops, fov, token, assigned)
            taken.add(label)
            assigned.append({"fov": fov, "timepoint": token, "label": label})
            renumbered = label != value - offset
            if returned_frame.ndim == 3:
                planes, _cleared = _planes_of(returned_frame == value, None, _planes(returned_frame, plane_indices))
                found.added[(t, value)] = MaskPaint((fov, token, label), (), value, renumbered, planes, (), True)
            else:
                rle = tuple(mask_domain.encode_rle(returned_frame == value))
                found.added[(t, value)] = MaskPaint((fov, token, label), rle, value, renumbered)
    return found


def _planes(frame: np.ndarray, plane_indices: Sequence[int] | None) -> Sequence[int]:
    """The acquisition plane of each page of a ``ZYX`` *frame*: *plane_indices*, ``range(Z)`` when the bundle names none."""
    return range(frame.shape[0]) if plane_indices is None else plane_indices


def _paint_of(
    node: int, sent_labels: np.ndarray, returned_labels: np.ndarray, *, fov: str, timepoints: Sequence[str], base: int,
    plane_indices: Sequence[int] | None = None,
) -> MaskPaint:
    t, label = divmod(node, base)
    frame = np.asarray(returned_labels[t])
    cell = (fov, _token(timepoints, t), label)
    if frame.ndim == 3:
        planes, cleared = _planes_of(frame == node, np.asarray(sent_labels[t]) == label, _planes(frame, plane_indices))
        return MaskPaint(cell, (), node, False, planes, cleared, True)
    return MaskPaint(cell, tuple(mask_domain.encode_rle(frame == node)), node)


def compare(
    sent: pd.DataFrame,
    returned: pd.DataFrame,
    sent_labels: np.ndarray,
    returned_labels: np.ndarray,
    *,
    well: str,
    fov: str,
    timepoints: Sequence[str],
    node_id_base: int,
    mask_ops: Sequence[Mapping] = (),
    plane_indices: Sequence[int] | None = None,
) -> Comparison:
    """What the returned tracks and masks change, against what was sent (decisions 8 and 9).

    *sent* is the bundle's ``links.csv`` and *returned* the return's (``node_id``, ``t``, ``parent_node_id``); the
    label stacks are ``(T, Y, X)`` (``(T, Z, Y, X)`` for a whole-volume field, *plane_indices* then naming the acquisition
    plane of each ``Z`` position, ``range(Z)`` when ``None``), the sent one (the bundle's own ``labels.tif``) holding ``nucleus_id`` values and the
    returned one node ids. *mask_ops* are the well's saved mask operations, which only the choice of a new cell's label
    reads. *well* is only for the sentence of a rejection. Raises
    :class:`~review.features.tracking.bundle_compute.ReturnRejected` for a node given two parents.
    """
    base = node_id_base
    _reject_two_parents(returned, well=well, fov=fov, timepoints=timepoints, base=base)
    sent_nodes, returned_nodes = _node_ids(sent), _node_ids(returned)
    sent_parent, returned_parent = _parent_map(sent), _parent_map(returned)
    masks = _diff_masks(sent_labels, returned_labels, fov=fov, timepoints=timepoints, base=base, mask_ops=mask_ops,
                        plane_indices=plane_indices)

    def cell_of_sent(node: int) -> Cell:
        return (fov, _token(timepoints, node // base), node % base)

    returned_t = {int(n): int(t) for n, t in zip(returned["node_id"].tolist(), returned["t"].tolist())
                  if not _is_missing(n) and not _is_missing(t)}

    def resolve(node: int) -> Cell | None:
        """The cell a node of the returned graph is once the mask operations have run, or ``None`` when it is none."""
        if node in masks.erased:
            return None
        if node in masks.present or (node in sent_nodes and node not in masks.sent_pixels):
            return cell_of_sent(node)
        paint = masks.added.get((returned_t.get(node, -1), node))
        if paint is None:
            # the editor's own ``t`` of a node is not the frame it was painted in: a value painted in one frame only is that cell
            held = [p for (_t, value), p in masks.added.items() if value == node]
            paint = held[0] if len(held) == 1 else None
        return paint.cell if paint is not None else None

    resolved = {node: resolve(node) for node in returned_nodes}
    not_importable = sum(1 for c, p in returned_parent.items() if resolved.get(c) is None or resolved.get(p) is None)
    usable = {c: p for c, p in returned_parent.items() if resolved.get(c) is not None and resolved.get(p) is not None}

    deletes = sorted(sent_nodes - returned_nodes - masks.erased)
    cuts: list[int] = []
    links: list[tuple[int, int]] = []
    reparented: list[int] = []
    for child in sorted(n for n, cell in resolved.items() if cell is not None):
        before = sent_parent.get(child) if child in sent_nodes else None
        now = usable.get(child)
        if now == before:
            continue
        survives = before is not None and resolved.get(before) is not None
        if now is None:
            if survives:
                cuts.append(child)
        else:
            links.append((now, child))
            if survives:
                reparented.append(child)
    links.sort(key=lambda pair: (pair[1], pair[0]))

    def cell(node: int) -> Cell:
        found = resolved.get(node)
        return found if found is not None else cell_of_sent(node)

    return Comparison(
        deletes=tuple(cell_of_sent(n) for n in deletes),
        cuts=tuple(cell(n) for n in cuts),
        links=tuple((cell(p), cell(c)) for p, c in links),
        mask_erased=tuple(cell_of_sent(n) for n in sorted(masks.erased)),
        mask_redrawn=tuple(_paint_of(n, sent_labels, returned_labels, fov=fov, timepoints=timepoints, base=base,
                                     plane_indices=plane_indices) for n in sorted(masks.redrawn)),
        mask_added=tuple(masks.added[key] for key in sorted(masks.added)),
        links_not_importable=not_importable,
        reparented=tuple(cell(n) for n in reparented),
    )


def to_ops(
    c: Comparison, frames: Mapping[str, str], *, batch: str, written_at: str, new_id: Callable[[], str]
) -> list[dict]:
    """The operations *c* is, in the order they apply: the mask ``delete`` of each erased cell, the ``paint`` of each
    redrawn cell and then of each new one, and then the track operations: ``delete``, ``cut``, a cut of each
    re-parented child, ``link``.

    *frames* maps a timepoint token to the checksum of its frame (``bundle.json``); each operation carries the
    checksums of the frames of its own cells. Every operation has ``source`` ``"motile-tracker"`` and the one *batch*.
    The two kinds are told apart by :func:`split_ops`.
    """
    def stamp(op: dict, *cells: Cell) -> dict:
        tokens = dict.fromkeys(cell[1] for cell in cells)
        return {
            "id": new_id(),
            **op,
            "frames": {t: frames[t] for t in tokens if t in frames},
            "source": SOURCE,
            "batch": batch,
            "written_at": written_at,
        }

    def at(cell: Cell) -> dict:
        return {"fov": cell[0], "timepoint": cell[1], "label": cell[2]}

    ops: list[dict] = [stamp({"op": "delete", **at(cell)}, cell) for cell in c.mask_erased]
    painted = (*c.mask_redrawn, *c.mask_added)
    # A volume's cell is one paint per plane that changed, each naming its plane (the acquisition index), in ascending plane
    # order so a cell that grows is joined to itself at every step; the planes it left follow as a delete of that plane.
    ops += [stamp({"op": "paint", **at(p.cell), "rle": list(rle), **({"plane_index": plane} if p.by_plane else {})}, p.cell)
            for p in painted for plane, rle in (p.planes if p.by_plane else ((None, p.rle),))]
    ops += [stamp({"op": "delete", **at(p.cell), "plane_index": plane}, p.cell) for p in painted for plane in p.cleared]
    ops += [stamp({"op": "delete", "cell": list(cell)}, cell) for cell in c.deletes]
    ops += [stamp({"op": "cut", "cell": list(cell)}, cell) for cell in c.cuts]
    ops += [stamp({"op": "cut", "cell": list(cell)}, cell) for cell in c.reparented]
    ops += [stamp({"op": "link", "parent": list(parent), "child": list(child)}, parent, child)
            for parent, child in c.links]
    return ops


def is_mask_op(op: Mapping) -> bool:
    """Whether *op* is one of the mask operations :func:`to_ops` writes (it names a ``label``; a track one names cells)."""
    return "label" in op


def split_ops(ops: Iterable[dict]) -> tuple[list[dict], list[dict]]:
    """``(mask operations, track operations)`` of *ops*, each in the order given: they go to different writers."""
    mask: list[dict] = []
    track: list[dict] = []
    for op in ops:
        (mask if is_mask_op(op) else track).append(op)
    return mask, track


# --- what changed here since the field was sent (decision D13) --------------------------------------------------------


def field_track_ops(ops: Iterable[Mapping], fov: str) -> list[Mapping]:
    """The saved track operations that name a cell (``cell``, ``parent`` or ``child``) of field *fov*, in file order."""
    return [op for op in ops
            if any(isinstance(c, (list, tuple)) and c and str(c[0]) == fov
                   for c in (op.get(key) for key in ("cell", "parent", "child")))]


def _ids(ops: Iterable[Mapping]) -> frozenset[str]:
    return frozenset(op["id"] for op in ops if isinstance(op.get("id"), str) and op["id"])


EditIds = tuple[frozenset[str], frozenset[str]]


def edit_ids(track_ops: Iterable[Mapping], mask_ops: Iterable[Mapping], fov: str) -> EditIds:
    """``(track operation ids, mask operation ids)`` of field *fov*: what the bundle records when it is sent and what
    the return is checked against. An operation with no id cannot be told apart and is left out. A field token is
    compared normalised (``1`` is ``001``), as ``effective_frame`` does when it applies the mask operations."""
    return (_ids(field_track_ops(track_ops, fov)),
            _ids(op for op in mask_ops
                 if isinstance(op, Mapping) and isinstance(op.get("fov"), str)
                 and normalize_fov(op["fov"]) == normalize_fov(fov)))


def edits_since(sent: EditIds, now: EditIds, where: str) -> str | None:
    """The sentence that refuses a return whose field was edited after it was sent, or ``None`` when it was not.

    *sent* and *now* are :func:`edit_ids` pairs. Any operation added or withdrawn since, mask or track, refuses it:
    the return was made against a field that no longer exists, and the two histories are never merged.
    """
    added = sum(len(b - a) for a, b in zip(sent, now))
    withdrawn = sum(len(a - b) for a, b in zip(sent, now))
    if not (added or withdrawn):
        return None
    detail = ", ".join(part for part in (f"{added} added" if added else "", f"{withdrawn} withdrawn" if withdrawn else "")
                       if part)
    return (f"Edits were made to {where} after it was sent to Motile Tracker ({detail}), so its corrections cannot be "
            "applied: two edit histories are never merged. Discard them, then send the field again to correct it as "
            "it stands now.")


# --- the notice -------------------------------------------------------------------------------------------------------


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def mask_words(redrawn: int, added: int, erased: int) -> str:
    """The mask edits in words, ``"3 cells redrawn, 1 added, 2 erased"``; each left out at 0 and the noun on the first
    clause only; ``""`` when all are 0."""
    shown = [(n, verb) for n, verb in ((redrawn, "redrawn"), (added, "added"), (erased, "erased")) if n]
    parts = []
    for i, (n, verb) in enumerate(shown):
        parts.append(f"{_count(n, 'cell', 'cells')} {verb}" if i == 0 else f"{n} {verb}")
    return ", ".join(parts)


def summary(c: Comparison, well: str, fov: str) -> tuple[str, str]:
    """The notice's lead and text (decision 17): each count in words, left out at 0, ``nothing was changed`` at all 0."""
    head = f"{well} · field {fov}: "
    clauses = [
        _count(len(c.cuts), "link removed", "links removed") if c.cuts else "",
        _count(len(c.links), "link added", "links added") if c.links else "",
        _count(len(c.deletes), "cell deleted", "cells deleted") if c.deletes else "",
    ]
    sentences = []
    shown = [clause for clause in clauses if clause]
    if shown:
        sentences.append(", ".join(shown) + ".")
    masks = mask_words(len(c.mask_redrawn), len(c.mask_added), len(c.mask_erased))
    if masks:
        sentences.append(f"Masks: {masks}.")
    renumbered = [p for p in c.mask_added if p.renumbered]
    if renumbered:
        n = len(renumbered)
        listed = ", ".join(f"{p.cell[1]} number {p.cell[2]}" for p in renumbered)
        sentences.append(f"{_count(n, 'added cell was', 'added cells were')} given a new number because the one "
                         f"{'it' if n == 1 else 'each'} came back with was taken or not usable ({listed}).")
    if not sentences:
        return LEAD, head + "nothing was changed."
    return LEAD, head + " ".join(sentences)


def is_empty(c: Comparison) -> bool:
    """Whether every count the notice states is 0, so there is nothing to apply."""
    return not (c.cuts or c.links or c.deletes or c.mask_erased or c.mask_redrawn or c.mask_added)


@dataclass(frozen=True)
class Offer:
    """What the notice is built from: the comparison and the frame checksums its operations carry, or the sentence of
    a return that was refused (then ``comparison`` is ``None``).

    ``stale`` is true when the refusal is :func:`edits_since`'s: the field was edited after it was sent. ``sent_ids`` are
    the operation ids ``bundle.json`` recorded (``None`` for a bundle that recorded none), which *Apply* checks again
    against what the field holds then.
    """

    comparison: Comparison | None
    frames: Mapping[str, str]
    rejected: str = ""
    stale: bool = False
    sent_ids: EditIds | None = None


def _recorded_ids(manifest: Mapping) -> EditIds | None:
    """The operation ids ``bundle.json`` recorded when it was sent, or ``None`` when it recorded none."""
    track, mask = manifest.get("track_op_ids"), manifest.get("mask_op_ids")
    if not (isinstance(track, list) and isinstance(mask, list)):
        return None
    return frozenset(i for i in track if isinstance(i, str)), frozenset(i for i in mask if isinstance(i, str))


def _plane_indices_of(manifest: Mapping) -> tuple[int, ...] | None:
    """The acquisition plane of each Z position of a volume bundle (``plane_indices``), ``None`` for a 2-D one."""
    planes = manifest.get("plane_indices")
    if isinstance(planes, list) and planes and all(isinstance(i, int) and not isinstance(i, bool) for i in planes):
        return tuple(planes)
    return None


def load_and_compare(
    bundle: Path, returned: bundle_compute.Returned | None, *, well: str, mask_ops: Sequence[Mapping] = (),
    current_ids: EditIds | None = None,
) -> Offer:
    """Read what was sent from *bundle*, and the return from it too unless *returned* is already read, and compare.

    Runs off the GUI thread. *mask_ops* are the well's saved mask operations (a new cell's label is chosen clear of
    them) and *current_ids* the field's operation ids now (:func:`edit_ids`); when the bundle recorded the ids it was
    sent with and they differ, the return is refused with :func:`edits_since`'s sentence, before anything is compared.
    A return that must not be read as this bundle's, and one with a node given two parents, come back as an
    :class:`Offer` holding the sentence and no comparison; any other failure to read raises.
    """
    import tifffile

    bundle = Path(bundle)
    try:
        manifest = json.loads((bundle / bundle_compute.MANIFEST_FILE).read_text(encoding="utf-8"))
        timepoints = [str(t) for t in manifest["timepoints"]]
        base, fov = int(manifest["node_id_base"]), str(manifest["fov"])
        checksums = manifest["frames"]
        if len(checksums) != len(timepoints):
            raise ValueError("bundle.json does not give a checksum for every timepoint")
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise ValueError(f"The bundle's manifest could not be read ({err}).") from err
    frames = {t: c for t, c in zip(timepoints, checksums) if isinstance(c, str)}
    recorded = _recorded_ids(manifest)
    sent = pd.read_csv(
        bundle / bundle_compute.LINKS_FILE,
        dtype={"node_id": "Int64", "t": "Int64", "parent_node_id": "Int64"}, encoding="utf-8",
    )
    sent_labels = np.asarray(tifffile.imread(bundle / bundle_compute.LABELS_FILE))
    plane_indices = _plane_indices_of(manifest)
    try:
        sent_labels = bundle_compute.as_stack(sent_labels, bundle_compute._sent_shape(manifest))
    except ValueError:      # a manifest that does not state its size: a lone frame is the one timepoint it is
        if sent_labels.ndim == 2:
            sent_labels = sent_labels[np.newaxis]
    try:
        back = returned if returned is not None else bundle_compute.read_returned(bundle)
        if back is None:
            raise ReturnRejected(bundle_compute.SENTENCE_INCOMPLETE)
        if recorded is not None and current_ids is not None:
            since = edits_since(recorded, current_ids, f"{well} · field {fov}")
            if since is not None:
                return Offer(None, frames, since, stale=True, sent_ids=recorded)
        comparison = compare(sent, back.links, sent_labels, back.labels, well=well, fov=fov,
                             timepoints=timepoints, node_id_base=base, mask_ops=mask_ops, plane_indices=plane_indices)
    except ReturnRejected as err:
        return Offer(None, frames, str(err))
    return Offer(comparison, frames, sent_ids=recorded)
