"""Score a run's detections and links against the Cell Tracking Challenge's truth (tracker rows E6 and E7).

Written from the challenge's published definitions (the ``man_track###.tif`` marker stacks, the
``man_track.txt`` table of ``label begin end parent`` rows, and the SEG measure), and **not** from the app's track
tables: this module imports numpy and nothing else, in particular nothing from ``pipeline`` or ``review``. A scorer
that read the run's tracks through the app's own reader would agree with the app by construction (tracker row K11's
warning). The run's links are handed in as plain tuples, which the caller reads from the run's CSV with pandas.

Vocabulary used by the three functions:

* a *cell* is a pair ``(t, label)``: a timepoint index and a label, the truth's or the run's;
* ``matches_by_t[t]`` maps each truth label at timepoint ``t`` to the run's nucleus label that covers it
  (:func:`detection_matches`); a truth label with no entry is a missed detection;
* a *truth link* is ``((t, a), (t + 1, a))`` for each step inside a track of ``man_track.txt``, and
  ``((end_of_parent, parent), (begin_of_child, child))`` for each child, whose parent column is not 0;
* a *run link* is ``((t_prev, prev_label), (t, label))``, one per cell the run linked to a predecessor.
"""
from __future__ import annotations

import numpy as np

__all__ = ["clip_tracks", "detection_matches", "link_scores", "marker_centroids", "parse_man_track", "seg_score", "truth_links"]

Cell = tuple[int, int]
Link = tuple[Cell, Cell]


def marker_centroids(markers) -> dict[int, tuple[float, float]]:
    """``{truth label: (row, col)}``: each label's centroid over all of its voxels, projected onto the last two axes.

    The mean is taken over the label's voxels (not over a max projection of the markers), so two markers one above
    the other in a stack stay two markers whose centroids are their own, and a label that is the union of several
    blobs has the centroid of the whole.
    """
    arr = np.asarray(markers)
    if arr.ndim < 2:
        raise ValueError(f"markers need at least two axes (rows, columns), got shape {arr.shape}")
    coords = np.nonzero(arr)
    if len(coords[0]) == 0:
        return {}
    labels = arr[coords].astype(np.int64)
    ids, inverse = np.unique(labels, return_inverse=True)
    counts = np.bincount(inverse)
    rows = np.bincount(inverse, weights=coords[-2]) / counts
    cols = np.bincount(inverse, weights=coords[-1]) / counts
    return {int(i): (float(r), float(c)) for i, r, c in zip(ids, rows, cols)}


def detection_matches(markers_2d, labels_2d) -> dict[int, int]:
    """``{truth label: run label}``: the run's nucleus whose label covers each truth marker's centroid.

    A marker whose rounded centroid falls outside the image, or on the run's background (label 0), is missed and
    has no entry. *markers_2d* may carry leading axes (a 3-D marker stack): see :func:`marker_centroids`.
    """
    run = np.asarray(labels_2d)
    if run.ndim != 2:
        raise ValueError(f"the run's labels must be one 2-D image, got shape {run.shape}")
    height, width = run.shape
    matches: dict[int, int] = {}
    for label, (row, col) in marker_centroids(markers_2d).items():
        r, c = int(np.floor(row + 0.5)), int(np.floor(col + 0.5))
        if 0 <= r < height and 0 <= c < width:
            if run[r, c] > 0:
                matches[label] = int(run[r, c])
    return matches


def parse_man_track(text: str) -> dict[int, tuple[int, int, int]]:
    """``man_track.txt`` (one ``label begin end parent`` row per track) as ``{label: (begin, end, parent)}``."""
    tracks: dict[int, tuple[int, int, int]] = {}
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        label, begin, end, parent = (int(p) for p in parts[:4])
        tracks[label] = (begin, end, parent)
    return tracks


def clip_tracks(truth_tracks: dict[int, tuple[int, int, int]], last_t: int) -> dict[int, tuple[int, int, int]]:
    """The truth as it stands when only timepoints ``0 .. last_t`` were run: later tracks dropped, longer ones ended
    at *last_t*, and a parent that was dropped no longer named (a track whose parent lies outside the movie has none)."""
    kept = {k: (b, min(e, last_t), p) for k, (b, e, p) in truth_tracks.items() if b <= last_t}
    return {k: (b, e, p if p in kept else 0) for k, (b, e, p) in kept.items()}


def truth_links(truth_tracks: dict[int, tuple[int, int, int]]) -> set[Link]:
    """Every link the truth holds: each step inside a track, and each parent's last frame to its child's first."""
    links: set[Link] = set()
    for label, (begin, end, parent) in truth_tracks.items():
        for t in range(begin, end):
            links.add(((t, label), (t + 1, label)))
        if parent and parent in truth_tracks:
            links.add(((truth_tracks[parent][1], parent), (begin, label)))
    return links


def link_scores(truth_tracks, run_links, matches_by_t) -> dict:
    """Link recall and link precision of a run against the truth, over cells the run detected.

    *truth_tracks* is :func:`parse_man_track`'s result, *run_links* an iterable of ``((t_prev, prev), (t, label))``
    and *matches_by_t* ``{t: {truth label: run label}}``. A truth link is **reproduced** when both of its cells are
    matched and the run holds a link between the two run labels they matched. Recall is reproduced over all truth
    links (a link whose cell was never detected is a miss). Precision is, over the run's links whose two cells are
    both some truth cell's match, the share the truth holds.

    Worked by hand in the tests: a perfect run scores 1 and 1; a run that lacks one of two truth links, 0.5 and 1;
    a run that swaps two identities, 0 and 0. ``recall`` / ``precision`` are ``None`` when their denominator is 0
    (nothing to measure is not a score of zero).
    """
    truth = truth_links(truth_tracks)
    links = {(tuple(a), tuple(b)) for a, b in run_links}
    reproduced = 0
    for (ta, a), (tb, b) in truth:
        ra = matches_by_t.get(ta, {}).get(a)
        rb = matches_by_t.get(tb, {}).get(b)
        if ra is not None and rb is not None and ((ta, ra), (tb, rb)) in links:
            reproduced += 1
    inverse = {t: {run: lab for lab, run in m.items()} for t, m in matches_by_t.items()}
    between_matched = correct = 0
    for (ta, ra), (tb, rb) in links:
        a = inverse.get(ta, {}).get(ra)
        b = inverse.get(tb, {}).get(rb)
        if a is None or b is None:
            continue
        between_matched += 1
        if ((ta, a), (tb, b)) in truth:
            correct += 1
    return {
        "recall": reproduced / len(truth) if truth else None,
        "precision": correct / between_matched if between_matched else None,
        "n_truth_links": len(truth),
        "n_reproduced": reproduced,
        "n_run_links": len(links),
        "n_run_links_between_matched": between_matched,
        "n_run_links_correct": correct,
    }


def seg_score(truth_labels, run_labels) -> float:
    """The challenge's SEG: the mean, over truth objects, of the Jaccard index with the run object covering them.

    For each truth object ``T`` the run object ``R`` that covers more than half of ``T`` (``|T ∩ R| > |T| / 2``;
    at most one can) gives ``|T ∩ R| / |T ∪ R|``; with no such run object the truth object scores 0. The arrays
    are whole label stacks of any dimension and equal shape: a 3-D object is scored as the 3-D object it is, never
    plane by plane. Raises ``ValueError`` when the truth holds no object (nothing to score is not a score of 0).
    """
    truth = np.asarray(truth_labels)
    run = np.asarray(run_labels)
    if truth.shape != run.shape:
        raise ValueError(f"truth {truth.shape} and run {run.shape} label arrays differ in shape")
    t_ids = np.unique(truth[truth > 0])
    if len(t_ids) == 0:
        raise ValueError("the truth holds no object to score")
    r_sizes = dict(zip(*np.unique(run[run > 0], return_counts=True)))
    total = 0.0
    for t_id in t_ids:
        mask = truth == t_id
        t_size = int(mask.sum())
        inside, counts = np.unique(run[mask & (run > 0)], return_counts=True)
        for r_id, inter in zip(inside, counts):
            if inter * 2 > t_size:
                total += inter / (t_size + int(r_sizes[r_id]) - inter)
                break
    return float(total / len(t_ids))
