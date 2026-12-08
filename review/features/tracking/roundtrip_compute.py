"""What a Motile Tracker return changes, as edit operations (tracker rows L7 and L8, section 5.8).

:func:`compare` sets the links and label stack that were sent beside the ones that came back and says what the user
did: cells deleted, links cut, links made, cells whose mask changed, cells added. :func:`to_ops` turns that into the
operations of ``review.persistence.track_edits`` (``delete``, ``cut`` and ``link``, written by
``controller.apply_track_ops`` and by nothing else), and :func:`summary` words the notice that offers them.

All-Well never imports a mask (decision 8a): a cell whose returned mask differs from the one sent takes the whole
track it belongs to, as the returned links define it, out of tracking, and a cell the editor added is counted and
otherwise ignored. Qt-free; pandas and numpy only.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline import track_tables as tt
from review.features.tracking import bundle_compute
from review.features.tracking.bundle_compute import ReturnRejected

#: A cell as every other part of the feature addresses it: ``(fov, timepoint token, nucleus_id)``.
Cell = tuple[str, str, int]

#: The ``why`` an operation carries when it deletes a cell because a mask changed (decision 8a).
WHY_MASK_CHANGED = "mask_changed"
#: The ``source`` of every operation that comes back from Motile Tracker.
SOURCE = "motile"
#: The notice's lead when there is something to apply or to read.
LEAD = "Corrections came back from Motile Tracker."


@dataclass(frozen=True)
class Comparison:
    """What the return differs in. Every tuple is sorted by timepoint index, then ``nucleus_id``."""

    deletes: tuple[Cell, ...]                   # decision 8: a cell of the sent graph that is not in the returned one
    cuts: tuple[Cell, ...]                      # the child of each link taken away
    links: tuple[tuple[Cell, Cell], ...]        # (parent, child), the parent the returned graph gives the child
    mask_changed: tuple[Cell, ...]              # a cell in both whose returned mask is not the one sent
    mask_tracks: tuple[tuple[Cell, ...], ...]   # decision 8a: the cells of each track that holds a changed mask
    added_nodes: tuple[int, ...]                # node ids the editor created; never imported
    links_not_importable: int                   # returned links with an added node at either end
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


def _masks_changed(common: set[int], sent_labels: np.ndarray, returned_labels: np.ndarray, base: int) -> list[int]:
    """The nodes of *common* whose returned mask is not the one sent.

    A cell's returned mask is the pixels of the returned frame that hold its **node id**, compared with the pixels
    of the sent frame that hold its ``nucleus_id``. The returned frame is never reduced modulo *base*: a cell the
    editor added has an id of the editor's choosing, and its remainder could equal a real ``nucleus_id``.
    One pass per frame: a pixel on which the two readings of the frame disagree names every cell it touches.
    """
    by_frame: dict[int, list[int]] = {}
    for node in sorted(common):
        by_frame.setdefault(node // base, []).append(node)
    changed: list[int] = []
    for t, nodes in by_frame.items():
        offset = t * base
        node_array = np.asarray(nodes, dtype=np.int64)
        returned_frame = np.asarray(returned_labels[t]).astype(np.int64, copy=False)
        sent_frame = np.asarray(sent_labels[t]).astype(np.int64, copy=False)
        returned_ids = np.where(np.isin(returned_frame, node_array), returned_frame - offset, 0)
        sent_ids = np.where(np.isin(sent_frame, node_array - offset), sent_frame, 0)
        differ = returned_ids != sent_ids
        if differ.any():
            flagged = set(np.unique(returned_ids[differ]).tolist()) | set(np.unique(sent_ids[differ]).tolist())
            flagged.discard(0)
            changed.extend(offset + i for i in flagged)
    return sorted(changed)


def _mask_tracks(
    common: set[int], parents: Mapping[int, int], changed: Sequence[int], *, fov: str, timepoints: Sequence[str],
    base: int,
) -> tuple[tuple[int, ...], ...]:
    """Decision 8a: the nodes of every track that holds a changed cell, as the returned links define the tracks.

    The tracks are derived by ``pipeline.track_tables.derive_track_columns`` over the returned graph restricted to
    the cells that were sent, so "the track" means what it means everywhere else. A link that does not go forward in
    time is left out here (applying it would be declined, so it can join no track).
    """
    nodes = sorted(common)
    parent_of = {c: p for c, p in parents.items() if c in common and p in common and p // base < c // base}
    table = pd.DataFrame(
        {
            "fov": [fov] * len(nodes),
            "timepoint": [_token(timepoints, n // base) for n in nodes],
            "nucleus_id": [n % base for n in nodes],
            "prev_timepoint": [_token(timepoints, parent_of[n] // base) if n in parent_of else None for n in nodes],
            "prev_nucleus_id": pd.array([parent_of[n] % base if n in parent_of else None for n in nodes],
                                        dtype="Int64"),
            "corrected_row_px": [0.0] * len(nodes),
            "corrected_col_px": [0.0] * len(nodes),
        }
    )
    derived = tt.derive_track_columns(table, list(timepoints))
    index_of = {str(t): i for i, t in enumerate(timepoints)}
    track_of = {
        index_of[str(tp)] * base + int(nid): int(track)
        for tp, nid, track in zip(derived["timepoint"], derived["nucleus_id"], derived["track_id"])
    }
    hit = {track_of[n] for n in changed}
    members: dict[int, list[int]] = {}
    for node, track in track_of.items():
        if track in hit:
            members.setdefault(track, []).append(node)
    return tuple(sorted((tuple(sorted(v)) for v in members.values()), key=lambda cells: cells[0]))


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
) -> Comparison:
    """What the returned tracks and masks change, against what was sent (decisions 8 and 8a).

    *sent* is the bundle's ``links.csv`` and *returned* the return's (``node_id``, ``t``, ``parent_node_id``); the
    label stacks are ``(T, Y, X)``, the sent one holding ``nucleus_id`` values and the returned one node ids.
    *well* is only for the sentence of a rejection. Raises :class:`~review.features.tracking.bundle_compute.ReturnRejected`
    for a node given two parents.
    """
    base = node_id_base
    _reject_two_parents(returned, well=well, fov=fov, timepoints=timepoints, base=base)
    sent_nodes, returned_nodes = _node_ids(sent), _node_ids(returned)
    sent_parent, returned_parent = _parent_map(sent), _parent_map(returned)

    added = returned_nodes - sent_nodes
    not_importable = sum(1 for c, p in returned_parent.items() if c in added or p in added)
    # a link that touches an added node, or names a node the return does not hold, is absent from here on
    usable = {c: p for c, p in returned_parent.items() if c not in added and p in returned_nodes and p not in added}

    common = sent_nodes & returned_nodes
    deletes = sorted(sent_nodes - returned_nodes)
    cuts: list[int] = []
    links: list[tuple[int, int]] = []
    reparented: list[int] = []
    for child in sorted(common):
        before, now = sent_parent.get(child), usable.get(child)
        if now == before:
            continue
        if now is None:
            if before in returned_nodes:
                cuts.append(child)
        else:
            links.append((now, child))
            if before is not None and before in returned_nodes:
                reparented.append(child)
    links.sort(key=lambda pair: (pair[1], pair[0]))

    changed = _masks_changed(common, sent_labels, returned_labels, base)
    tracks = _mask_tracks(common, usable, changed, fov=fov, timepoints=timepoints, base=base) if changed else ()

    def cell(node: int) -> Cell:
        return (fov, _token(timepoints, node // base), node % base)

    return Comparison(
        deletes=tuple(cell(n) for n in deletes),
        cuts=tuple(cell(n) for n in cuts),
        links=tuple((cell(p), cell(c)) for p, c in links),
        mask_changed=tuple(cell(n) for n in changed),
        mask_tracks=tuple(tuple(cell(n) for n in track) for track in tracks),
        added_nodes=tuple(sorted(added)),
        links_not_importable=not_importable,
        reparented=tuple(cell(n) for n in reparented),
    )


def to_ops(
    c: Comparison, frames: Mapping[str, str], *, batch: str, written_at: str, new_id: Callable[[], str]
) -> list[dict]:
    """The operations *c* is, in the order they are written: deletes, cuts, a cut of each re-parented child, links, then
    the changed masks' tracks.

    *frames* maps a timepoint token to the checksum of its frame (``bundle.json``); each operation carries the
    checksums of the frames of its own cells. Nothing is written for an added node, and none for a changed mask as
    such: only the ``delete`` of each cell of its track that is not already deleted (decision 8a).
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

    ops: list[dict] = [stamp({"op": "delete", "cell": list(cell)}, cell) for cell in c.deletes]
    ops += [stamp({"op": "cut", "cell": list(cell)}, cell) for cell in c.cuts]
    ops += [stamp({"op": "cut", "cell": list(cell)}, cell) for cell in c.reparented]
    ops += [stamp({"op": "link", "parent": list(parent), "child": list(child)}, parent, child)
            for parent, child in c.links]
    already = set(c.deletes)
    for track in c.mask_tracks:
        for cell in track:
            if cell not in already:
                already.add(cell)
                ops.append(stamp({"op": "delete", "cell": list(cell), "why": WHY_MASK_CHANGED}, cell))
    return ops


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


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
    if c.mask_tracks:
        cells = sum(len(track) for track in c.mask_tracks)
        sentences.append(
            f"{_count(len(c.mask_tracks), 'track', 'tracks')} ({_count(cells, 'cell', 'cells')}) will be deleted "
            "because a mask was changed."
        )
    if c.added_nodes:
        n = len(c.added_nodes)
        sentences.append(f"{n} cell{'' if n == 1 else 's'} added in Motile Tracker {'is' if n == 1 else 'are'} "
                         "not imported.")
    if not sentences:
        return LEAD, head + "nothing was changed."
    return LEAD, head + " ".join(sentences)


def is_empty(c: Comparison) -> bool:
    """Whether every count the notice states is 0, so there is nothing to apply."""
    return not (c.cuts or c.links or c.deletes or c.mask_tracks or c.added_nodes)


@dataclass(frozen=True)
class Offer:
    """What the notice is built from: the comparison and the frame checksums its operations carry, or the sentence of
    a return that was rejected (then ``comparison`` is ``None``)."""

    comparison: Comparison | None
    frames: Mapping[str, str]
    rejected: str = ""


def load_and_compare(bundle: Path, returned: bundle_compute.Returned | None, *, well: str) -> Offer:
    """Read what was sent from *bundle*, and the return from it too unless *returned* is already read, and compare.

    Runs off the GUI thread. A return that must not be read as this bundle's, and one with a node given two parents,
    come back as an :class:`Offer` holding the sentence and no comparison; any other failure to read raises.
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
    sent = pd.read_csv(
        bundle / bundle_compute.LINKS_FILE,
        dtype={"node_id": "Int64", "t": "Int64", "parent_node_id": "Int64"}, encoding="utf-8",
    )
    sent_labels = np.asarray(tifffile.imread(bundle / bundle_compute.LABELS_FILE))
    if sent_labels.ndim == 2:
        sent_labels = sent_labels[np.newaxis]
    try:
        back = returned if returned is not None else bundle_compute.read_returned(bundle)
        if back is None:
            raise ReturnRejected(bundle_compute.SENTENCE_INCOMPLETE)
        comparison = compare(sent, back.links, sent_labels, back.labels, well=well, fov=fov,
                             timepoints=timepoints, node_id_base=base)
    except ReturnRejected as err:
        return Offer(None, frames, str(err))
    return Offer(comparison, frames)
