"""The Cell Tracking Challenge scorer (``tests/_ctc_score.py``) against cases worked by hand (tracker rows E6 and E7).

The scorer is what makes the public tracking measurement trustworthy, so every answer here is worked out on paper
in the docstring of its case and written as a literal. Nothing is computed with the scorer's own helpers.
"""
from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pytest

from tests import _ctc_score as ctc

# Two truth cells a (label 1) and b (label 2) live for frames 0..2. A 2-D image with a 4 x 4 square for each.
def _image(a_at: tuple[int, int] | None, b_at: tuple[int, int] | None, labels=(1, 2)) -> np.ndarray:
    img = np.zeros((20, 20), np.uint16)
    for label, at in zip(labels, (a_at, b_at)):
        if at is not None:
            img[at[0]:at[0] + 4, at[1]:at[1] + 4] = label
    return img


def _marker(at: tuple[int, int], label: int, shape=(20, 20)) -> np.ndarray:
    img = np.zeros(shape, np.uint16)
    img[at[0] + 1:at[0] + 3, at[1] + 1:at[1] + 3] = label   # a 2 x 2 blob inside the square
    return img


TRACKS = ctc.parse_man_track("1 0 2 0\n2 0 2 0\n")   # two cells alive over t = 0, 1, 2: 4 truth links
SQUARES = {1: (2, 2), 2: (12, 12)}                    # truth label -> top-left of its square


def _matches(run_ids_by_t: dict[int, dict[int, int]]) -> dict[int, dict[int, int]]:
    """Detection matches built through the scorer from images: truth markers vs the run's squares at each frame."""
    out = {}
    for t, run_ids in run_ids_by_t.items():
        markers = _marker(SQUARES[1], 1) + _marker(SQUARES[2], 2)
        run = _image(SQUARES[1], SQUARES[2], labels=(run_ids[1], run_ids[2]))
        out[t] = ctc.detection_matches(markers, run)
    return out


def test_clipping_the_truth_to_the_timepoints_run():
    """Tracks 1 (0..3), 2 (4..9, parent 1), 3 (7..9, parent 2). Run to t = 5: track 3 is dropped, track 2 ends at 5 and
    keeps its parent; its links are 1's three steps (0->1, 1->2, 2->3), 2's one step (4->5) and the division
    (1 at t3 -> 2 at t4). Run to t = 2: tracks 2 and 3 are dropped and track 1 ends at 2."""
    tracks = ctc.parse_man_track("1 0 3 0\n2 4 9 1\n3 7 9 2\n")
    assert ctc.clip_tracks(tracks, 5) == {1: (0, 3, 0), 2: (4, 5, 1)}
    assert ctc.clip_tracks(tracks, 2) == {1: (0, 2, 0)}
    assert ctc.truth_links(ctc.clip_tracks(tracks, 5)) == {
        ((0, 1), (1, 1)), ((1, 1), (2, 1)), ((2, 1), (3, 1)), ((4, 2), (5, 2)), ((3, 1), (4, 2))}


def test_detection_matches_by_hand():
    """Marker 1 (rows 3-4, cols 3-4, centroid (3.5, 3.5) rounds to (4, 4)) lies in run label 7's square (rows 2-5);
    marker 2's centroid (13.5, 13.5) rounds to (14, 14), inside label 9's square. A marker on background is missed."""
    markers = _marker((2, 2), 1) + _marker((12, 12), 2) + _marker((8, 0), 3)
    run = np.zeros((20, 20), np.uint16)
    run[2:6, 2:6] = 7
    run[12:16, 12:16] = 9
    assert ctc.detection_matches(markers, run) == {1: 7, 2: 9}


def test_detection_projects_a_stack_by_each_labels_own_voxels():
    """A (3, 20, 20) marker stack: label 1 fills a 2 x 2 block at rows 5-6, cols 5-6 on planes 0 and 1 (one object over
    two planes, centroid (5.5, 5.5)), label 2 a 2 x 2 block at rows 10-11, cols 10-11 on plane 2 (centroid
    (10.5, 10.5)). Each keeps its own centroid, and they round to (6, 6) and (11, 11), inside run objects 4 and 5."""
    stack = np.zeros((3, 20, 20), np.uint16)
    stack[0, 5:7, 5:7] = 1
    stack[2, 10:12, 10:12] = 2
    stack[1, 5:7, 5:7] = 1          # label 1 spans two planes: still one centroid
    centroids = ctc.marker_centroids(stack)
    assert centroids == {1: (5.5, 5.5), 2: (10.5, 10.5)}
    run = np.zeros((20, 20), np.uint16)
    run[4:9, 4:9] = 4
    run[9:14, 9:14] = 5
    assert ctc.detection_matches(stack, run) == {1: 4, 2: 5}


def test_a_perfect_run_scores_one_and_one():
    """Truth links: 1@0->1@1, 1@1->1@2, 2@0->2@1, 2@1->2@2 = 4. The run, which numbers its cells 11 and 12 at every
    frame, links all four, so 4 of 4 are reproduced (recall 1) and 4 of 4 run links are true (precision 1)."""
    matches = _matches({0: {1: 11, 2: 12}, 1: {1: 11, 2: 12}, 2: {1: 11, 2: 12}})
    run_links = [((0, 11), (1, 11)), ((1, 11), (2, 11)), ((0, 12), (1, 12)), ((1, 12), (2, 12))]
    got = ctc.link_scores(TRACKS, run_links, matches)
    assert (got["recall"], got["precision"]) == (1.0, 1.0)
    assert (got["n_truth_links"], got["n_reproduced"], got["n_run_links"], got["n_run_links_correct"]) == (4, 4, 4, 4)


def test_a_missed_link_halves_recall_and_keeps_precision():
    """Frames 0 and 1 only: two truth links (1@0->1@1, 2@0->2@1). The run links cell 11 but leaves cell 12 with no
    predecessor: 1 of 2 reproduced is recall 0.5, and its one link is true, precision 1.0."""
    tracks = ctc.parse_man_track("1 0 1 0\n2 0 1 0\n")
    matches = _matches({0: {1: 11, 2: 12}, 1: {1: 11, 2: 12}})
    got = ctc.link_scores(tracks, [((0, 11), (1, 11))], matches)
    assert (got["recall"], got["precision"]) == (0.5, 1.0)
    assert got["n_truth_links"] == 2 and got["n_reproduced"] == 1


def test_a_swapped_identity_scores_zero_and_zero():
    """Same two truth links; the run joins cell 11 at t0 to cell 12 at t1 and 12 to 11. Neither link is the truth's
    (1@0->2@1 and 2@0->1@1): recall 0 of 2, precision 0 of 2 run links between matched cells."""
    tracks = ctc.parse_man_track("1 0 1 0\n2 0 1 0\n")
    matches = _matches({0: {1: 11, 2: 12}, 1: {1: 11, 2: 12}})
    got = ctc.link_scores(tracks, [((0, 11), (1, 12)), ((0, 12), (1, 11))], matches)
    assert (got["recall"], got["precision"]) == (0.0, 0.0)
    assert got["n_run_links_between_matched"] == 2 and got["n_run_links_correct"] == 0


def test_a_division_is_two_links_and_one_missed_daughter_is_half():
    """Track 1 lives t0..t1, tracks 2 and 3 are its daughters from t2 (parent column 1). Truth links: 1@0->1@1,
    then 1@1->2@2 and 1@1->3@2 = 3. The run (cells 11 / 12 / 13) holds 11@0->11@1 and 11@1->12@2 but never gives the
    other daughter a predecessor: 2 of 3 reproduced (recall 2/3), both run links true (precision 1)."""
    tracks = ctc.parse_man_track("1 0 1 0\n2 2 2 1\n3 2 2 1\n")
    matches = {0: {1: 11}, 1: {1: 11}, 2: {2: 12, 3: 13}}
    got = ctc.link_scores(tracks, [((0, 11), (1, 11)), ((1, 11), (2, 12))], matches)
    assert got["n_truth_links"] == 3 and got["n_reproduced"] == 2
    assert got["recall"] == pytest.approx(2 / 3) and got["precision"] == 1.0


def test_an_undetected_cell_is_a_missed_link_and_not_a_wrong_one():
    """Truth cell 2 is never matched at t1. Its link is missed (recall 1 of 2) and a run link that ends on an
    unmatched run object is not counted in precision (1 of 1)."""
    tracks = ctc.parse_man_track("1 0 1 0\n2 0 1 0\n")
    matches = {0: {1: 11, 2: 12}, 1: {1: 11}}
    got = ctc.link_scores(tracks, [((0, 11), (1, 11)), ((0, 12), (1, 99))], matches)
    assert (got["recall"], got["precision"]) == (0.5, 1.0)
    assert got["n_run_links_between_matched"] == 1


def test_nothing_to_measure_is_none_not_zero():
    got = ctc.link_scores({}, [], {})
    assert got["recall"] is None and got["precision"] is None


def test_seg_score_by_hand():
    """Truth objects: A is 10 pixels (a 2 x 5 block), B is 4 pixels, C is 6 pixels.
    Run: covers A with a 10-pixel object holding 8 of A's pixels plus 2 outside (Jaccard 8 / 12 = 2/3), covers B
    exactly (1.0), and C is split in two halves of 3 (neither covers MORE than half: 0). Mean (2/3 + 1 + 0) / 3."""
    truth = np.zeros((10, 20), np.uint16)
    truth[0:2, 0:5] = 1
    truth[5:7, 10:12] = 2
    truth[8:10, 14:17] = 3
    run = np.zeros_like(truth)
    run[0:2, 0:4] = 5         # 8 of A
    run[0:1, 5:7] = 5         # 2 outside A: the run object is 10 pixels
    run[5:7, 10:12] = 6       # B exactly
    run[8, 14:17] = 7         # half of C
    run[9, 14:17] = 8         # the other half of C
    assert ctc.seg_score(truth, run) == pytest.approx((8 / 12 + 1.0 + 0.0) / 3)


def test_seg_score_scores_a_volume_as_a_volume():
    """One truth cell fills a 2 x 2 block in each of two planes (8 voxels). A run that cuts it into one object per
    plane covers exactly half of it with each, which is not MORE than half: 0, though each plane is perfect. The same
    run equal to the truth is 1."""
    truth = np.zeros((2, 4, 4), np.uint16)
    truth[:, 1:3, 1:3] = 1
    run = truth.copy()
    run[1][run[1] > 0] = 2
    assert ctc.seg_score(truth, run) == 0.0
    assert ctc.seg_score(truth, truth) == 1.0


def test_seg_score_refuses_an_empty_truth():
    with pytest.raises(ValueError):
        ctc.seg_score(np.zeros((3, 3)), np.zeros((3, 3)))


def test_the_scorer_imports_nothing_from_the_app():
    """The scorer must be independent of what it scores (tracker K11's warning): numpy and the standard library."""
    tree = ast.parse((Path(ctc.__file__)).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "numpy"}, imported
