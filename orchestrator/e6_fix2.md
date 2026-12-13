# E6 round 2 (review REJECT of zstack/e6 cb3dc3dce)

Work on zstack/e6 from cb3dc3dce; merge origin/claude/kind-hypatia-zqnzam first. One commit, push zstack/e6.
ALLWELL_TEST_WORKERS=1; the files you touch + guard family; ruff. Re-run the 5-timepoint public case; re-run the
20-timepoint case once at the end and report its new numbers.

Orchestrator decisions (held for the user's confirmation in tracker §8b; build them now):

1. Detection matching follows the Cell Tracking Challenge's TRA rule, not the centroid rule: a truth marker is
   matched to the run object that covers MORE THAN HALF of the marker's voxels (pixels, after any projection of
   a 3-D marker to 2-D for a 2-D run — say which in the docstring). Keep the centroid rule as a second, named
   function and report its detection recall beside the primary number, labelled "centroid rule (looser)". The
   module docstring and ARCHITECTURE §10.9 must say which rule each number uses; nowhere may the centroid rule be
   called the challenge's. Reviewer's measurement for reference: 5-tp CHO, centroid 34/48, majority 20/48.
2. Merged detections: a run object matched by more than one truth marker in a frame is a MERGE. Report n_merged
   (per run and total). Links: build the run→truth map only from uniquely matched run objects; a run link touching
   a merged object reproduces no truth link (not credited to recall) and is not counted in the precision
   denominator either; report how many run links touched a merge. Recall and precision then judge every link the
   same way. Hand-worked tests: the reviewer's two inputs
   (tracks "1 0 1 0\n2 0 1 0\n", matches {0:{1:5,2:5},1:{1:5,2:6}}, run links [((0,5),(1,5))] — today recall 0.5 /
   precision 0.0; and {0:{1:5,2:5},1:{1:5,2:5}} — today credited twice) with the new expected values worked out in
   the docstring.
3. tests/test_zstack_ctc_score.py:66-79: put the two markers on different planes over OVERLAPPING XY so a max
   projection of the markers gives a different answer from per-label centroids; confirm the mutation
   `arr = arr.max(axis=0)` in marker_centroids now fails it.
4. The printed/recorded result must carry: segmentation method (E2's classical_threshold), run cells per frame
   (median), detection recall under both rules, n_merged, link recall with n_reproduced/n_truth_links, link
   precision with n_between_matched/n_run_links_total. Say in the print that precision is measured only between
   uniquely matched cells.
5. clip_tracks' `p if p in kept else 0`: keep it but add a test with a hand-built man_track whose child begins
   inside the window and whose parent is absent from the table (malformed input) — or remove it; your choice,
   say which.
6. Report the new numbers for 5 and 20 timepoints in a table with every column above.
