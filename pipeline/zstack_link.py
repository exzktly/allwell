"""Link the 2-D masks of consecutive planes into 3-D objects by overlap (Qt-free).

:func:`link_planes` takes one independently labelled 2-D label image per **measured** plane (after the run's range and
stride) and returns one ``(Z, Y, X)`` label image in which every object has one id on every plane it spans. It is the
whole-volume path of StarDist (which segments in 2-D only), and one of two paths of the seeded watershed and of the
classical segmenter (the other is a true 3-D watershed); ``pipeline.zstack_volume`` is its caller.

The rule
--------
* Only **adjacent measured planes** are compared: plane *k* of the sequence with plane *k + 1*. No gap is bridged. An
  object absent from one plane and present again two planes on is two objects, because the sequence cannot say that the
  object on both sides of the gap is one cell, and a measurement should not claim what the images do not show.
* The overlap of every pair of labels is read from one ``np.bincount`` over the paired label values, and a pair's
  intersection over union (IoU) is that count over the two areas less the count. A pair whose IoU is below *min_iou* is
  never linked; one exactly at *min_iou* is.
* Pairs are linked **greedily, one to one, by descending IoU**. A tie is broken by the lower id already assigned on
  plane *k*, then by the lower label on plane *k + 1*, so the result depends on the images and not on the order a
  dictionary or a sort happened to visit them in.
* An unmatched label on plane *k + 1* starts a new object. An unmatched object on plane *k* ends there.
* Ids run ``1..N`` in order of first appearance: by plane, then by label on that plane. ``0`` stays background.

What it gets wrong
------------------
These are the three shapes of failure, written here because the accuracy evidence (the public-data test that scores linked
masks against ``Fluo-N3DH-CHO``'s reference stacks) measures them, and because the choice of a true 3-D segmentation as
the default for the engines that offer one rests on them:

* **Split.** One cell on plane *k* overlaps two on plane *k + 1* (a cell the 2-D segmenter cut in two on that plane). The
  larger IoU keeps the id; the other starts a new object, so one nucleus is counted as two.
* **Merge.** Two cells on plane *k* overlap one on plane *k + 1* (two touching nuclei the 2-D segmenter fused on that
  plane). The larger IoU keeps its id; the other ends, so its lower half is one object and its upper half is missing.
* **Pole dropout.** A nucleus's top or bottom plane is small. Its IoU with the plane below falls under *min_iou*, and it
  becomes a separate one-plane object, again counted twice.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np


def _pair_ious(previous: np.ndarray, current: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``(a, b, iou)``: every label *a* of *previous* that overlaps a label *b* of *current*, and the pair's IoU.

    The overlaps are counted with ``np.unique(..., return_counts=True)`` over the paired labels rather than the dense
    ``np.bincount`` over ``a * width + b`` the spec sketches: the dense table has one cell per *pair of label values*, so
    two planes of a few thousand cells each would allocate a table of millions to hold a few thousand overlaps, while the
    sorted unique keys hold exactly the pairs that touch."""
    both = (previous > 0) & (current > 0)
    if not both.any():
        empty = np.zeros(0, dtype=np.int64)
        return empty, empty, np.zeros(0, dtype=np.float64)
    a, b = previous[both].astype(np.int64), current[both].astype(np.int64)
    width = int(b.max()) + 1
    keys, inter = np.unique(a * width + b, return_counts=True)
    a, b = keys // width, keys % width
    area_a = np.bincount(previous.ravel().astype(np.int64))
    area_b = np.bincount(current.ravel().astype(np.int64))
    return a, b, inter / (area_a[a] + area_b[b] - inter)


def _greedy_links(a: np.ndarray, b: np.ndarray, iou: np.ndarray, ids: np.ndarray, min_iou: float) -> dict[int, int]:
    """``{label on plane k + 1: id it takes}``: the one-to-one links, taken by descending IoU, ties by lower id, then label."""
    keep = iou >= min_iou
    a, b, iou = a[keep], b[keep], iou[keep]
    order = np.lexsort((b, ids[a], -iou))
    taken_a: set[int] = set()
    links: dict[int, int] = {}
    for la, lb in zip(a[order].tolist(), b[order].tolist()):
        if la in taken_a or lb in links:
            continue
        taken_a.add(la)
        links[lb] = int(ids[la])
    return links


def link_planes(plane_labels: Sequence[np.ndarray] | np.ndarray, *, min_iou: float = 0.5) -> np.ndarray:
    """One ``(Z, Y, X)`` ``int32`` label image from *plane_labels*, each plane labelled independently.

    The linking rule, its three failure shapes and the order of the ids are in the module docstring. An empty sequence
    raises ``ValueError``; planes that are all background come back as zeros.
    """
    planes = [np.asarray(p) for p in plane_labels]
    if not planes:
        raise ValueError("link_planes needs at least one plane")
    if any(p.ndim != 2 or p.shape != planes[0].shape for p in planes):
        raise ValueError(f"link_planes needs 2-D planes of one shape; got {[p.shape for p in planes]}")
    out = np.zeros((len(planes), *planes[0].shape), dtype=np.int32)
    next_id = 1
    ids = np.zeros(1, dtype=np.int64)            # ids[label on the previous plane] = the object's id there
    for k, current in enumerate(planes):
        width = int(current.max()) + 1 if current.size else 1
        taken: dict[int, int] = {}
        if k:
            a, b, iou = _pair_ious(planes[k - 1], current)
            taken = _greedy_links(a, b, iou, ids, min_iou)
        now = np.zeros(width, dtype=np.int64)
        for label in np.unique(current[current > 0]).tolist():
            if label in taken:
                now[label] = taken[label]
            else:
                now[label] = next_id
                next_id += 1
        out[k] = now[current]
        ids = now
    return out
