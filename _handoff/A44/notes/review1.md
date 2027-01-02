# A44 review 1 (in progress)
Reading done; probes next. Suspects: sync's `body.well not in selected_wells` vs page_wells (sets/solo); _refocus marks editor as seen when it never followed.
## MEASURED, blocking (probe tests/test_probe_a44_editor.py in reviewer's worktree)
1. cells_view.py:114 `body.well not in selected_wells`: with replicate sets the page's wells come from the sets and selected_wells may be empty -> clause always true -> every redraw follows -> original jump still happens (erase on 01h30m ends at 00h00m).
2. controller.py:1121 _refocus calls _editor_has_seen though editor never followed: erase in Cells, switch to Traces, focus another track while re-measure runs, land, back to Cells -> editor stays on old frame (01h30m, not 04h30m). Regression to confirm vs base.
3. controller.py on_app_focus hidden branch does not reset page_cell: pick Y then X on another page, come back -> editor not on X. (same root)
1-3 confirmed. Base ecfa7706c: #2 and #3 probes PASS on base => regressions of this row; #1 fails on both => claim (1) not met when groups defined.
Natural pending (prepare slowed 2 s) also shows #2.
OK measured: quick edits+step keep frame with right pixels; gating rapid passes, unheard end + failure, switch mid-pass, hold released; recents for pair/out/flat/rel/in-alone right.
Item 3: both saves raising -> "Loaded 4 well(s)", no toast, unsaved focus cut lost, 2 log lines; same on ecfa7706c. Disk-full (os.replace ENOSPC) does toast "qc_params could not be saved".
#1 CONFIRMED in real ReviewApp (sel_add + sel_strip_wells as Group does): selected_wells=set(), erase at 01h30m -> shown 00h00m, 2-D and volume. Volume ungrouped OK.
Item 4 real AllWellApp: desk 1280 label 982px: gap + left-behind visible, rest cut (tooltip whole); phone 432: label 134px "Loaded with 2 item(s)…".
VACUOUS TEST: test_a_replay_leaves_a_restores_line_waiting passes rec not rec.id -> store.get(rec) None -> returns at once (checking)
Mutations survived: page_cell in dataset_changed; sync well clause; status_owner=None after notes (fixture replaces set_status so assertion is vacuous); `asked = path` (no test that an in/out root IS remembered); not well_paths. Killed: refocus-seen, set_focus-reset, order, gating-prev, parent_gone.
Vacuous test CONFIRMED (passes with replay body raising). With rec.id it kills `and not adopt_groups` -> clause needed.
sync well clause NEEDED (editor on A02, focus A01, deselect A02 -> stays on A02 without it); untested.
orphaned-gate survived. Item 6: render_saved_plot with an unappliable setting: note='' reason='' -> log only; docstring claims report carries it.
VERDICT REJECT. Probes in ./probes
