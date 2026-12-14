"""Score a run's detections and links against the Cell Tracking Challenge's truth (tracker rows E6 and E7).

Written from the challenge's published definitions (the ``man_track###.tif`` marker stacks, the
``man_track.txt`` table of ``label begin end parent`` rows, and the SEG measure), and **not** from the app's track
tables: this module imports numpy and nothing else, in particular nothing from ``pipeline`` or ``review``. A scorer
that read the run's tracks through the app's own reader would agree with the app by construction (tracker row K11's
warning). The run's links are handed in as plain tuples, which the caller reads from the run's CSV with pandas.

Vocabulary used by the three functions:

* detection follows the challenge's TRA rule (a truth marker belongs to the run object covering more than half of its
  pixels, :func:`detection_matches`); the looser centroid rule is :func:`centroid_matches`, named as such wherever
  its number is reported, and is never the challenge's;
* a *cell* is a pair ``(t, label)``: a timepoint index and a label, the truth's or the run's;
* ``matches_by_t[t]`` maps each truth label at timepoint ``t`` to the run's nucleus label that covers it
  (:func:`detection_matches`); a truth label with no entry is a missed detection;
* a *truth link* is ``((t, a), (t + 1, a))`` for each step inside a track of ``man_track.txt``, and
  ``((end_of_parent, parent), (begin_of_child, child))`` for each child, whose parent column is not 0;
* a *run link* is ``((t_prev, prev_label), (t, label))``, one per cell the run linked to a predecessor.
"""
from __future__ import annotations

import numpy as np

__all__ = ["centroid_matches", "clip_tracks", "detection_matches", "marker_pixels", "merged_objects", "link_scores", "marker_centroids", "parse_man_track", "seg_score", "truth_links", "volume_detection_matches"]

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


def marker_pixels(markers) -> dict[int, set[tuple[int, int]]]:
    """``{truth label: set of (row, col)}``: the pixels each marker covers once a 3-D marker is projected onto the last two
    axes (a pixel is in the marker when any plane of the stack holds the label there)."""
    arr = np.asarray(markers)
    if arr.ndim < 2:
        raise ValueError(f"markers need at least two axes (rows, columns), got shape {arr.shape}")
    coords = np.nonzero(arr)
    out: dict[int, set[tuple[int, int]]] = {}
    for label, r, c in zip(arr[coords].tolist(), coords[-2].tolist(), coords[-1].tolist()):
        out.setdefault(int(label), set()).add((r, c))
    return out


def _majority_owner(run_values, object_size: int) -> tuple[int, int] | None:
    """The challenge's matching rule, shared by TRA detection and SEG: the run label covering **more than half** of an
    object of *object_size* pixels, given the run's labels under that object (zeros for background count against it).
    Returns ``(run label, pixels it covers)``, or ``None`` when no run object covers more than half. At most one can."""
    values = np.asarray(run_values, dtype=np.int64)
    values = values[values > 0]
    if len(values) == 0:
        return None
    ids, counts = np.unique(values, return_counts=True)
    best = int(np.argmax(counts))
    if int(counts[best]) * 2 > object_size:
        return int(ids[best]), int(counts[best])
    return None


def _run_image(labels_2d) -> np.ndarray:
    """The run's labels as one 2-D image, or ``ValueError``: the run being scored is a 2-D image."""
    run = np.asarray(labels_2d)
    if run.ndim != 2:
        raise ValueError(f"the run's labels must be one 2-D image, got shape {run.shape}")
    return run


def detection_matches(markers_2d, labels_2d) -> dict[int, int]:
    """``{truth label: run label}`` by the Cell Tracking Challenge's TRA rule: a truth marker is matched to the run object
    that covers **more than half of the marker's pixels**.

    *markers_2d* is a 2-D marker image, or a 3-D marker stack that this function projects to 2-D by taking the
    pixels each label covers in any plane (:func:`marker_pixels`), because the run being scored is a 2-D image.
    At most one run object can cover more than half, so the match is unique per marker; a marker with no such run
    object is missed and has no entry. Several markers may be matched to the same run object: that is a merge, which
    :func:`link_scores` reports and does not credit. The centroid rule, which is looser, is :func:`centroid_matches`.
    """
    run = _run_image(labels_2d)
    height, width = run.shape
    matches: dict[int, int] = {}
    for label, pixels in marker_pixels(markers_2d).items():
        inside = [(r, c) for r, c in pixels if 0 <= r < height and 0 <= c < width]
        # A marker pixel outside the run's image is covered by no run object: it counts against every candidate.
        owner = _majority_owner([run[r, c] for r, c in inside], len(pixels))
        if owner is not None:
            matches[label] = owner[0]
    return matches


def volume_detection_matches(markers_3d, labels_3d) -> dict[int, int]:
    """``{truth label: run label}`` by the TRA rule on **voxels**: a truth marker belongs to the run object covering more than
    half of the marker's voxels, the marker and the run both a whole ``(Z, Y, X)`` stack of one shape (a run of whole volumes;
    :func:`detection_matches` is the 2-D image's). A run object that splits a marker into one piece per plane covers at most
    half of it plane by plane and is missed here, as the challenge's 3-D rule has it. Several markers matched to one run object
    are a merge, as in :func:`detection_matches`. The centroid rule has no volume form: it is reported for 2-D runs only."""
    markers = np.asarray(markers_3d)
    run = np.asarray(labels_3d)
    if markers.ndim != 3 or run.shape != markers.shape:
        raise ValueError(f"a volume run's labels must be a stack of the markers' shape {markers.shape}, got {run.shape}")
    matches: dict[int, int] = {}
    for label in np.unique(markers[markers > 0]).tolist():
        covered = markers == label
        owner = _majority_owner(run[covered], int(covered.sum()))
        if owner is not None:
            matches[int(label)] = owner[0]
    return matches


def centroid_matches(markers_2d, labels_2d) -> dict[int, int]:
    """``{truth label: run label}`` by the **centroid rule** (looser than, and not, the challenge's rule): the run object
    that covers the marker's centroid (:func:`marker_centroids`, rounded half up). Reported beside the TRA rule only."""
    run = _run_image(labels_2d)
    height, width = run.shape
    matches: dict[int, int] = {}
    for label, (row, col) in marker_centroids(markers_2d).items():
        r, c = int(np.floor(row + 0.5)), int(np.floor(col + 0.5))
        if 0 <= r < height and 0 <= c < width and run[r, c] > 0:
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


def merged_objects(matches_by_t) -> dict[int, set[int]]:
    """``{t: run labels matched by more than one truth marker at t}``: the run's merged detections."""
    out: dict[int, set[int]] = {}
    for t, m in matches_by_t.items():
        counts: dict[int, int] = {}
        for run in m.values():
            counts[run] = counts.get(run, 0) + 1
        out[t] = {run for run, n in counts.items() if n > 1}
    return out


def link_scores(truth_tracks, run_links, matches_by_t) -> dict:
    """Link recall and link precision of a run against the truth, judging every link the same way.

    *truth_tracks* is :func:`parse_man_track`'s result, *run_links* an iterable of ``((t_prev, prev), (t, label))``
    and *matches_by_t* ``{t: {truth label: run label}}``. A run object matched by more than one truth marker in a
    frame is a **merge** (:func:`merged_objects`); only uniquely matched run objects identify a truth cell.

    * A truth link is **reproduced** when both of its cells are uniquely matched and the run holds a link between the
      two run labels. Recall is reproduced over *all* truth links (a link whose cell was missed or merged is a miss).
    * Precision is, over the run's links whose two ends are both uniquely matched run objects, the share the truth
      holds. A run link with an end on a merged object is in neither: it credits no truth link and is not counted in
      the denominator; ``n_run_links_touching_merge`` says how many there were.

    Worked in the tests. ``recall`` / ``precision`` are ``None`` when their denominator is 0 (nothing to measure is
    not a score of zero). ``n_merged`` is the number of merged run objects over all frames, ``n_merged_by_t`` per frame.
    """
    truth = truth_links(truth_tracks)
    links = {(tuple(a), tuple(b)) for a, b in run_links}
    merged = merged_objects(matches_by_t)
    unique = {t: {lab: run for lab, run in m.items() if run not in merged[t]} for t, m in matches_by_t.items()}
    reproduced = 0
    for (ta, a), (tb, b) in truth:
        ra = unique.get(ta, {}).get(a)
        rb = unique.get(tb, {}).get(b)
        if ra is not None and rb is not None and ((ta, ra), (tb, rb)) in links:
            reproduced += 1
    inverse = {t: {run: lab for lab, run in m.items()} for t, m in unique.items()}
    between_matched = correct = touching_merge = 0
    for (ta, ra), (tb, rb) in links:
        if ra in merged.get(ta, ()) or rb in merged.get(tb, ()):
            touching_merge += 1
            continue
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
        "n_run_links_touching_merge": touching_merge,
        "n_merged": sum(len(v) for v in merged.values()),
        "n_merged_by_t": {t: len(v) for t, v in sorted(merged.items()) if v},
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
        owner = _majority_owner(run[mask], t_size)
        if owner is not None:
            r_id, inter = owner
            total += inter / (t_size + int(r_sizes[r_id]) - inter)
    return float(total / len(t_ids))
