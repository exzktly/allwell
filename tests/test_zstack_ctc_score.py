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
from tests._repo_scan import parse_source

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


def test_detection_by_the_majority_rule_by_hand():
    """Marker 1 is a 2 x 2 block (4 pixels) at rows 3-4, cols 3-4. Run object 7 is rows 2-5, cols 2-5 (16 pixels) and
    covers all 4 of them: matched (4 of 4 is more than half). Marker 2 (rows 13-14, cols 13-14) lies in run object 9 (rows
    12-15, cols 12-15): matched. Marker 3 (rows 9-10, cols 1-2) is half covered by run object 8 (col 2 only: 2 of 4
    pixels), which is NOT more than half: missed. The centroid rule, which asks only about the middle, says 3 is in 8."""
    markers = _marker((2, 2), 1) + _marker((12, 12), 2) + _marker((8, 0), 3)
    run = np.zeros((20, 20), np.uint16)
    run[2:6, 2:6] = 7
    run[12:16, 12:16] = 9
    run[9:11, 2:4] = 8
    assert ctc.detection_matches(markers, run) == {1: 7, 2: 9}
    assert ctc.centroid_matches(markers, run) == {1: 7, 2: 9, 3: 8}


def _overlapping_stack() -> np.ndarray:
    """Label 1 is a 4 x 4 block (rows 5-8, cols 5-8) on plane 0; label 2 is a 4 x 4 block (rows 6-9, cols 6-9) on plane 2.
    They overlap in XY over rows 6-8, cols 6-8 (9 pixels)."""
    stack = np.zeros((3, 20, 20), np.uint16)
    stack[0, 5:9, 5:9] = 1
    stack[2, 6:10, 6:10] = 2
    return stack


def test_a_projection_keeps_each_markers_own_voxels():
    """Per-label centroids: label 1's is (6.5, 6.5), label 2's (7.5, 7.5). A max projection of the stack would let label 2
    hide 9 of label 1's 16 pixels and so move label 1's centroid away from (6.5, 6.5); each marker still covers all 16 of its own pixels, overlap or not."""
    stack = _overlapping_stack()
    assert ctc.marker_centroids(stack) == {1: (6.5, 6.5), 2: (7.5, 7.5)}
    pixels = ctc.marker_pixels(stack)
    assert (len(pixels[1]), len(pixels[2])) == (16, 16) and len(pixels[1] & pixels[2]) == 9


def test_majority_matching_of_overlapping_projected_markers():
    """Run object 4 is rows 5-8, cols 5-7 minus the part object 5 overwrites; object 5 is rows 6-9, cols 7-9. Object 4 holds
    9 pixels, all inside marker 1's 16: 9 > 8, matched. Object 5 holds 12 pixels, all inside marker 2's 16: matched.
    Marker 1 meets object 5 in 6 pixels and marker 2 meets object 4 in 3: never more than half."""
    run = np.zeros((20, 20), np.uint16)
    run[5:9, 5:8] = 4
    run[6:10, 7:10] = 5
    assert ctc.detection_matches(_overlapping_stack(), run) == {1: 4, 2: 5}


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


def test_a_merged_detection_is_reported_and_credits_nothing():
    """Truth tracks 1 and 2 over t = 0..1 (two links: 1@0->1@1 and 2@0->2@1). At t0 both markers match run object 5: a merge
    (n_merged 1). The run's one link 5@0 -> 5@1 touches the merge. The truth links both start at a merged cell, so
    neither is reproduced: recall 0 of 2, not the 0.5 an unguarded scorer gives (it credited 1@0->1@1 through the link).
    The run link is in no denominator: precision is None, n_run_links_touching_merge 1."""
    tracks = ctc.parse_man_track("1 0 1 0\n2 0 1 0\n")
    got = ctc.link_scores(tracks, [((0, 5), (1, 5))], {0: {1: 5, 2: 5}, 1: {1: 5, 2: 6}})
    assert (got["recall"], got["precision"]) == (0.0, None)
    assert (got["n_merged"], got["n_merged_by_t"], got["n_run_links_touching_merge"]) == (1, {0: 1}, 1)


def test_a_merge_at_the_later_frame_credits_nothing_either():
    """The first test mirrored to t1: markers 1 and 2 match run objects 5 and 6 at t0 (unique) and both match run object
    7 at t1 (a merge). The run links 5@0 -> 7@1. A scorer that guarded only the link's first end would credit truth
    link 1@0->1@1 to recall while leaving the run link out of precision; it must credit nothing, and count the run link
    as touching the merge."""
    tracks = ctc.parse_man_track("1 0 1 0\n2 0 1 0\n")
    got = ctc.link_scores(tracks, [((0, 5), (1, 7))], {0: {1: 5, 2: 6}, 1: {1: 7, 2: 7}})
    assert (got["recall"], got["precision"]) == (0.0, None)
    assert (got["n_merged"], got["n_merged_by_t"], got["n_run_links_touching_merge"]) == (1, {1: 1}, 1)


def test_marker_pixels_outside_the_run_image_count_against_the_match():
    """Marker 1 is a 2 x 2 block at rows 18-19, cols 4-5 in a 20-row marker image; the run's image has 19 rows, so row 19
    lies outside it. Run object 4 covers row 18 (2 of the marker's 4 pixels): exactly half, not more, so no match. A
    scorer that divided by the pixels inside the run's image (2 of 2) would match it."""
    markers = _marker((17, 3), 1)
    run = np.zeros((19, 20), np.uint16)
    run[18, 4:6] = 4
    assert ctc.detection_matches(markers, run) == {}


def test_a_cell_merged_in_every_frame_is_never_credited_twice():
    """Both markers match run object 5 at t0 and at t1: two merges (n_merged 2), and a run that links 5@0 -> 5@1 would,
    unguarded, reproduce both truth links. Recall is 0 of 2, precision None, and the one run link touched a merge."""
    tracks = ctc.parse_man_track("1 0 1 0\n2 0 1 0\n")
    got = ctc.link_scores(tracks, [((0, 5), (1, 5))], {0: {1: 5, 2: 5}, 1: {1: 5, 2: 5}})
    assert (got["recall"], got["precision"], got["n_merged"], got["n_run_links_touching_merge"]) == (0.0, None, 2, 1)


def test_a_merge_does_not_disturb_the_cells_beside_it():
    """Track 3 beside the merged pair is matched to run object 8 at t0 and t1 and the run links 8@0 -> 8@1: of the three
    truth links one is reproduced (1/3), and of the two run links, one between uniquely matched cells that the truth holds
    (precision 1 of 1), the other touching the merge."""
    tracks = ctc.parse_man_track("1 0 1 0\n2 0 1 0\n3 0 1 0\n")
    matches = {0: {1: 5, 2: 5, 3: 8}, 1: {1: 5, 2: 5, 3: 8}}
    got = ctc.link_scores(tracks, [((0, 5), (1, 5)), ((0, 8), (1, 8))], matches)
    assert got["recall"] == pytest.approx(1 / 3) and got["precision"] == 1.0
    assert (got["n_run_links_between_matched"], got["n_run_links_touching_merge"]) == (1, 1)


def test_a_parent_missing_from_the_table_leaves_the_child_with_none():
    """Malformed input: track 2 begins at t = 3, inside the window, and names parent 9, which the table does not hold.
    Clipping keeps the track and gives it parent 0, so no division link is invented for a parent that is not there."""
    tracks = ctc.parse_man_track("1 0 5 0\n2 3 5 9\n")
    assert ctc.clip_tracks(tracks, 5) == {1: (0, 5, 0), 2: (3, 5, 0)}
    assert ctc.truth_links(ctc.clip_tracks(tracks, 5)) == {((t, 1), (t + 1, 1)) for t in range(5)} | {((3, 2), (4, 2)), ((4, 2), (5, 2))}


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


def test_volume_detection_is_the_majority_rule_on_voxels():
    """One truth marker fills a 2 x 2 block in each of two planes (8 voxels), a second fills one plane's 2 x 2 (4 voxels).
    A run object covering 5 of the first's 8 voxels matches it; the second marker, covered 2 of 4 by one object (exactly
    half), is missed, because the rule is MORE than half. A run that cuts the first marker into one object per plane covers
    4 of 8 with each, which is not more than half: missed, though every plane is perfect."""
    markers = np.zeros((2, 8, 8), np.uint16)
    markers[:, 1:3, 1:3] = 1
    markers[0, 5:7, 5:7] = 2
    run = np.zeros_like(markers)
    run[0, 1:3, 1:3] = 7            # 4 voxels
    run[1, 1, 1:3] = 7              # 2 voxels
    run[1, 2, 1] = 7                # 1 voxel: 7 in all, covering 7 of 8 of marker 1
    run[0, 5, 5:7] = 9              # 2 of marker 2's 4 voxels: exactly half
    assert ctc.volume_detection_matches(markers, run) == {1: 7}
    split = np.zeros_like(markers)
    split[0, 1:3, 1:3] = 3
    split[1, 1:3, 1:3] = 4
    split[0, 5:7, 5:7] = 5
    assert ctc.volume_detection_matches(markers, split) == {2: 5}


def test_volume_detection_refuses_a_run_of_another_shape():
    with pytest.raises(ValueError, match="stack of the markers' shape"):
        ctc.volume_detection_matches(np.ones((2, 4, 4)), np.ones((4, 4)))


def test_seg_score_refuses_an_empty_truth():
    with pytest.raises(ValueError):
        ctc.seg_score(np.zeros((3, 3)), np.zeros((3, 3)))


def test_the_scorer_imports_nothing_from_the_app():
    """The scorer must be independent of what it scores (tracker K11's warning): numpy and the standard library."""
    tree = parse_source(Path(ctc.__file__))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "numpy"}, imported
