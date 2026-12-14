# K6 — the exchange archive (GEFF) on a volume run

Build row K6 of _Docs/Markdowns/Z_STACK_TRACKER.md on a new branch zstack/k6 from origin/zstack/pr-next
(9ab41099b or later), in your own worktree. Read the K6 row, `#### K6`, the §10.15/§10.16 entries naming K6,
the §8/§8a decisions it cites (incl. Q150: Z µm comes ONLY from util.acquisition_record.um_per_plane_index,
via tracking.well_scales — never recompute it), and CLAUDE.md §7.7, §7.8. Commit and push to origin zstack/k6
after each commit. ALLWELL_TEST_WORKERS=1, one pytest process at a time, never a whole lane, only scripts/test.sh.
Do not edit version.py or the tracker's status column.

Done means: the spec's Change and Tests items built; the spec's Break-it edit makes its named test fail with an
AssertionError; one test goes through the real writer entry point (the path the run uses), not a helper; a 2-D
run's archive is byte-identical in meaning to before (axes t, y, x); README/ARCHITECTURE updated if the spec says;
the touched tests + test_track_* + test_zstack_tracking_* + the guard family as a set + ruff green.
Report: commits, tests with counts, each mutation → failing test, files outside the row's Files, any new
user-visible strings verbatim (they need the user's approval).
