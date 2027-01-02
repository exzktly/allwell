# A32 accepted, A33 rejected once at ea29c037a (branch claude/quality-a-report). Fix round owed, to builder abbaa06377ae0e352, when a slot is free:
B1 save_to_pipeline_info: a refused WRITE must also hold the edit (cg.unsaved = True), wording to fit a file that could be read but not written.
N1 late load failure: default_replicate_unit only when the view was not restored yet. N2 notice when the file vanished and no gating was ever saved; `if not sidecar_seen and not unsaved`.
N3 README on the refused reset. N4 one parse shared per save / channel switch. N5 stale or loose wording ("is missing or cannot be read"). N6 docstring.
Tests for the four survivors: clear_from_pipeline_info clearing unsaved; `written is not None` before SAVED_AGAIN; the four other load notes on the chip; reports_on through a symlink; plus B1, N1, N2.
Then a FRESH or the same Opus reviewer (a93b0227c30e5d673) checks.
Fix round sent to abbaa06377ae0e352 at 18:19 UTC.
Fix round done adf2e7355; re-check by a93b0227c30e5d673 since 19:14 UTC.
A32+A33 ACCEPTED; combined with b1b and c9 at 9586baa4c in worktree agent-abbaa06377ae0e352. NEXT: once the b1b run is green, merge b1b, then in that worktree ALLWELL_RESUME=1 ALLWELL_TEST_WORKERS=2 scripts/test.sh and the three other sets, then merge.
MERGED ec81de571
