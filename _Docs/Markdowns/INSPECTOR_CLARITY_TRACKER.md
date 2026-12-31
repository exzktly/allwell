# The inspector's Data and Detail tabs — making them explain themselves

A remediation tracker (CLAUDE.md §6.1). The user asked for a UI/UX expert to look at the inspector's **Data** and **Detail**
tabs, which "are far from clear and self explanatory". The expert rendered the real app and found eleven problems. The user then
asked for a tracker that fixes all the findings and recommendations, with rows that can be given to workers who have no other
context.

Each row below has a **brief** of its own, further down. A brief and the *Worker rules* section are everything a worker needs:
no brief relies on a conversation or on a screenshot. Line numbers are those of commit `e364168`; find the named symbol
if the lines have moved.

The counts are derived from the rows: read the State column. They are deliberately not typed here. Update a row in the same
commit as its work. The pull request that closes the last row deletes this file.

## Scope

- Smallest: rows T1 to T4, the four that are wrong rather than unclear (Detail lost, Detail unexplained, no word on what each tab affects, Detail cut off): about 3 hours.
- Middle: rows T1 to T14, every finding fixed within today's design: about 6 hours.
- Full: every row, adding the redesign's parts that do not contradict the first fourteen: about 10 hours.
- Added later: T22, by the user on 2026-12-31: about 1 hour, beside other rows, so it does not lengthen the critical path.
- Added later: T23, by the user on 2026-12-31: about 1 hour 30 minutes, beside other rows. Unlike every other row it changes plotted and exported numbers, which the user approved.
- Added later: T24 and T25, by the user on 2026-12-31: about 1 hour 30 minutes each with a review, side by side, before T21. T25's fix cannot be estimated until its cause is known.
- Added later: T27, T28 and T29, by the user on 2026-12-31: about 2 hours for T27 and T28 one after the other, T29 beside them, about 45 minutes. T27 and T28 change plotted and exported numbers, which the user approved.
- Choice: Full. The user asked on 2026-12-30 for all the findings and recommendations. Where two recommendations exclude each other (keep the tab names, or rename them) the expert's own preference was taken, and the other is declined with its reason (T19).

Estimate: 10 hours of wall time with three workers, from about 40 minutes for each row's build, its own test selection and one review, and one bounce for every second row. It has not been measured on these rows.

Critical path: T1 -> T4 -> T5 -> T6 -> T15 -> T17 -> T18 -> T21

## Rulings the briefs rest on

Settled for these rows. A worker who disagrees reports it and does not build something else.

1. The tab names stay **Data | Appearance | Detail** on every page.
2. Clicking a thing still switches the inspector to Detail, except on Tracking's Cells view, where it never has.
3. Detail can be opened while empty, on the pages where a click fills it. On every other page it stays greyed.
4. The image's channel stays separate from the figure's channel, and is labelled so (T5). T18 adds a way to tie them.
5. *Correct tracks* stays in the band, below the settings. The viewer keeps its own button, renamed (T8).

6. Statistics keeps its controls in the row above the page (T20).

## Rows

States: `open`, `building`, `review`, `done` (with evidence), `held` (waits for the user), `declined` (with the reason).
*Files* names what the row edits, so two rows that share a file are never built at the same time; `Depends` already orders them.

| Id | Item | Files | Depends | State | Evidence |
|---|---|---|---|---|---|
| T0 | The Lineage list said "Of the focused track" with nothing focused, and went out of sight with the Data tab | `review/features/tracking/` | — | done | Commit `e364168`: `tests/test_tracking_lineage.py::test_the_row_stays_on_screen_while_the_track_viewer_has_the_inspector` and `::test_the_lineage_control_lists_the_lineages_and_shows_the_one_drawn` |
| T1 | Detail is emptied by visiting another page while its thing is still picked | `inspector_service.py`, tracking `controller.py`, nanowell `tab_view.py`, `cell_viewer_view.py` | — | done | Branch `inspector-t1` up to its last commit, `A nanowell of a well not read never opens another one's detail`: `tests/test_inspector_hosts.py` (a pick stays with its page), `tests/test_nanowell_page_on_a_phone.py` (every case of `settle_ask`'s table) and `tests/test_tracking_pick_split_view_app.py` |
| T2 | An empty Detail tab gives a wrong reason and no help | `inspector_service.py`, `band_fixed_actions.py`, `cell_inspector/controller.py`, `viewer_view.py`, and the tab builders of Tracking, Scatter Plot and Nanowells | T1 | done | Head `d59f119`: `tests/test_inspector_detail_hint.py` and `tests/test_scatter_cell_popup.py`, 74 cases; every view offers the hint only while a click there fills the tab, and each new condition was broken and caught |
| T3 | Nothing says that Data is about the whole figure and Detail about one thing | `widgets/inspector.py`, `inspector_service.py` | T2 | done | Commits `5a5bbf0` and `0d40167`: `tests/test_inspector_tab_notes.py`, 15 cases; the review drove the real app through every page and found no wrong or stale line |
| T4 | Scatter Plot's Detail is wider than the inspector and is cut off | `cell_viewer_view.py` | T1 | done | Commits `ab358eb`, `937b11e` and `b303e3f`: `tests/test_scatter_cell_popup.py` (the least width, the picture's shape at every width from 280 to 400 px and back, each control driven, Tab's order) |
| T5 | "Channel" means the measured channel in Data and the picture's in Detail | `cell_viewer_view.py`, `viewer_view.py` | T2, T4 | done | Commits `e3c97b9` and `a8fde51`: `tests/test_image_channel_lists.py` and `tests/test_tracking_image_channel.py`; a small row, reviewed by the coordinator, who found no reader of the lists' text left |
| T6 | One cell carries two "#" numbers, a track's and a nucleus's | `focus_state.py`, `cell_viewer_view.py`, `viewer_view.py` | T5 | done | Commit `a49456f`: `tests/test_cell_focus.py`, `test_scatter_cell_popup.py` and `test_tracking_viewer.py` (track 3, nucleus 7, field 001); text only, reviewed by the coordinator |
| T7 | The Data tab opens with ACTIONS above every setting | `control_band_form.py` | — | done | Commit `3928f94`, merged in `488ab9d`: `tests/test_control_band_form.py::test_the_form_is_the_data_tab_panel_rows_are_rows_and_a_tab_s_root_is_not_in_it` and `::test_a_page_of_actions_alone_starts_at_the_top_and_one_of_none_has_no_heading`; the first fails with the old order, the second with an empty section left showing |
| T8 | "Edit in All-Well…" does not say what it does, in All-Well | `editor_view.py` | — | done | Commits `2fb836b` and `43fa854`: `tests/test_tracking_editor.py::test_the_viewers_edit_row_holds_the_entry_and_it_opens_the_editor_at_the_frame_on_show`; and, at a frame where the track has a gap, which used to open the field's first frame, `tests/test_tracking_viewer.py::test_at_a_gap_the_entry_opens_the_editor_at_the_frame_on_show` |
| T9 | The track viewer's brightness is far from the picture it changes | `_viewer_phone.py` | — | done | Commits `d62b02a` and `af44062`: `tests/test_tracking_viewer.py::test_the_brightness_is_under_the_legend_at_a_desk_and_under_the_filmstrip_on_a_phone`, `::test_tab_order_follows_what_is_seen_at_a_desk_and_on_a_phone` and `tests/test_zstack_tracking_film_side_views.py::test_the_z_bar_and_side_views_fall_under_the_scrubber_for_the_eye_and_for_tab` |
| T10 | "Color & split" and "Fold change" show no value when off | `group_by_controller.py`, `fold_change_controls_view.py` | — | done | Commits up to `aa7bbfc`: `tests/test_a_row_that_is_off_says_so.py`, among them `::test_the_row_names_the_baseline_the_numbers_use` and `::test_what_the_row_of_the_narrowest_inspector_shows_whole`; `tests/test_control_band_form.py::test_a_panel_row_s_long_value_asks_for_no_width` |
| T11 | "Timepoints" is a boxed button among list rows | `control_band_form.py` | T7 | done | Commit `efe0340`: `tests/test_timepoints_is_a_list_row.py`, 16 cases on the four pages; all fail with the property removed |
| T12 | Labels that say nothing: "Viz", Nanowells' "Settings", a bare "A01" | spatial `controls.py`, nanowell `tab_view.py`, review_image `renderer.py` | T2 | done | Commits `0fb04e9`, `4ec7d8e` and `69c8a35`; the Nanowells page is named *Subset & baseline*, because the brief's longer name took three lines on a phone: `tests/test_spatial_controls_are_specs.py::test_the_visualisation_picker_is_captioned_plot_type`, `tests/test_segmentation_controls_are_specs.py::test_the_band_says_the_well_on_show_is_a_well`, `tests/test_nanowell_display_page.py::test_the_data_tab_is_the_band_and_its_data_page_row_opens_the_data_page` |
| T13 | Tracking's settings are not grouped by what they affect | `control_band_form.py`, `ui/controls/build.py`, tracking `controls.py`, `list_row.py` | T11 | done | Commits `aeb676c`, `d4d31a4`, `b7bf860`, `f5236eb`, `83b5ff3`, `cf30194` and `39d04a4`: `tests/test_tracking_settings_headings.py`, `tests/test_a_focused_list_row_shows_a_ring.py`, and in `tests/test_inspector_hosts.py` the tests of where the focus goes when a page is shown over another |
| T14 | On Cells, two panels describe one cell and call the next frame a daughter | `inspector_compute.py`, `editor_inspector_view.py` | — | done | Commits `f7572a7`, `a89d36f` and `0411d8a`: `tests/test_tracking_inspector_compute.py::test_a_link_is_named_for_what_it_is_a_frame_of_the_same_track_or_a_division`, `tests/test_tracking_strip_proposal_compute.py::test_a_relative_is_a_parent_or_a_daughter_only_across_a_division`, `::test_a_waiting_link_that_cuts_nothing_names_parents_only_at_a_division` and `tests/test_tracking_editor_inspector_look.py::test_a_cells_page_fits_the_column_with_its_sections_open_folded_and_with_a_long_status` |
| T15 | Segmentation rings the clicked cell but Detail stays empty on an ordinary run | `cell_viewer_view.py` (moved), image_browser `_navigate.py` and `controller.py` | T2, T6 | done | Commits `64353e7` to `5e1477c`: `tests/test_segmentation_clicked_cell.py` and `_app.py`; the user accepted on 31 December that a click stays on Segmentation and a button makes the jump to Review CSV |
| T16 | The track viewer is one long ungrouped stack | `viewer_view.py`, `_viewer_phone.py` | T5, T6, T8, T9 | done | Commits `c7a73b2` to `b380714`: `tests/test_tracking_viewer_sections.py`, `tests/test_overflow_row.py` and the phone cases in `tests/test_tracking_fits_a_phone.py`; two reviews rejected it and their reviewer wrote the last fix |
| T17 | The cell viewer and the track viewer each build their own brightness row | the moved cell viewer, `viewer_view.py` | T15, T16 | done | Commits `02a17cc`, `2a4d9c3`, `edd654b`, `6b9b297`, `75f3889`, `98e5406`, `372cf84`: `tests/test_brightness_row.py`, and `tests/test_tracking_fits_a_phone.py` for the picture beside the row on a sideways phone. It also mends two older faults of the boxes: leaving an untouched one counted as typing, and a new min above the old max was refused before the max could be typed |
| T18 | No way to make the picture follow the figure's channel | `viewer_view.py`, tracking `state.py` | T17 | done | Commits `821752e`, `3f06a15`: `tests/test_tracking_viewer_match_figure.py`; with the figure on a feature that is no image the picture stays on its last channel, and a tap on the grey list says why on a phone |
| T19 | Rename the tabs to Figure / Style / Track, Cell or Nanowell | — | — | declined | It excludes T3, which keeps the names and says what each affects. The expert preferred that: names that differ by page undo the documented rule that the tabs are the same on every page (README, *The inspector*) |
| T20 | Statistics has no inspector, so its controls stand in the top row | `review/features/stats/` | — | declined | The user ruled on 2026-12-30 that Statistics keeps its controls in the top row; the reason is in its brief |
| T22 | Fold change can name a baseline timepoint its numbers did not use | `domain/fold_change.py`, `fold_change_specs.py`, `fold_change_controls_view.py` | T10 | done | Commits `138c7af`, `10e1b61`, `087101f`, `1f4e7a5`, `f2dfcd6` and `2091344`: `tests/test_the_title_names_the_baseline_the_numbers_use.py`, 48 cases; the first review drew its own plate 1,520 ways and found no number changed |
| T23 | Bar figures are divided by the wrong baseline in two cases | `barplot/collect.py`, `batch_export/bar_panel.py` | T22 | done | Commits `598a5d1`, `22c1da0`, `530292e`: `tests/test_bar_figures_divide_by_the_chosen_baseline.py`; the user accepted the third case (control subtracted, ratio to a baseline where the sample reads zero) on 31 December |
| T24 | Line Graphs stops with an error when the control has no positive cells, and other older fold-change faults are not measured | `domain/fold_change.py`, `lineplot/controller.py` | T23 | done | Commit `3946e35`: `tests/test_an_ungrouped_well_whose_control_has_no_on_cell.py`, 9 cases, all failing without the fix; no number moved in 4,096 combinations of settings. The six measurements, reproduced by the review, are in T21, step 5, and wait for the user |
| T25 | After a mask is corrected in the track editor, Segmentation's outlines lack some pixels | `tests/test_tracking_editor_app.py` | T15 | done | Commit `088182d`. Nothing is wrong on screen: the 16 pixels are the outline of the track in focus, which Segmentation rings in yellow since `6378cb4` made the track and the cell in focus one. The test asserts the ring now, and fails when the correction, the ring or the shared focus is broken |
| T26 | On a phone and in Split View, *Observations* is a boxed button that reads only *Cells ›* | `observation_band.py`, `widgets/control_band_form.py` | T4 | done | Commits `731fcfc`, `160adf8`, `54243c3` and the merge after them: `tests/test_observations_row_in_the_data_list.py` and `tests/test_a_list_row_in_the_form_gives_its_value_the_room.py`. It also carries what the page tour found: Scatter Plot's *Axes* value was cut on the unfolded phone while the column beside it stood empty |
| T27 | Six older fold-change faults on Bar Plots, Line Graphs, violins, beeswarms and histograms | `domain/fold_change.py`, `barplot/collect.py`, `lineplot/controller.py`, `export/service.py`, `batch_export/bar_panel.py` | T24 | done | Commits `76b89a4` to `3db4136` and the merge after them: `tests/test_the_older_fold_change_faults.py`. The review computed 10,368 values from the raw cells and found one error bar drawn as 0, fixed with `::test_a_difference_of_zero_keeps_its_error_when_it_is_divided` |
| T28 | Batch Export draws violins, beeswarms and histograms as raw intensities with fold change on | `batch_export/` | T27 | done | Commit `b68fca5`: `tests/test_batch_export_cell_plots_follow_fold_change.py` |
| T29 | Lineage marks the focused track with two lines that read as two more tracks | tracking `renderer.py` | — | done | Commits `bdab3d2`, `1ee8d16` and the merge after them: `tests/test_tracking_lineage_outline.py`, which measures the closed outline in pixels at desk and phone widths, in both views and after a resize |
| T21 | Reconcile: every finding against the tree, the page tour, the documents | documents | T3, T7, T10, T12, T13, T14, T18, T22, T23, T24, T25, T26, T27, T28, T29 | open | |

## Running the rows in parallel

For the coordinator. These are CLAUDE.md §6.1 to §6.4 applied to this tracker.

**How many.** At most five agents at once, workers and reviewers together: the user lowered it on 2026-12-31 to save quota. Workers are on Sonnet, reviewers on Opus. When one reports, the next row whose `Depends` are met starts in the same turn. A verification
run of merged rows does not hold up the next row.

**Order.** The rows of a wave share no code file, so they can be built side by side. A row need not wait for its whole wave, only for its own `Depends`. A row
that waits on one unfinished row may start from that row's branch head, and merge its later changes in.

| Wave | Rows | Can start when |
|---|---|---|
| 1 | T1, T7, T10, then T8, T9, T14 as places free up | at once |
| 2 | T2, T4, T11 | T1 for T2 and T4; T7 for T11 |
| 3 | T3, T5, T12, T13, T22 | T2 for T3 and T12; T2 and T4 for T5; T11 for T13; T10 for T22 |
| 4 | T6, T23 | T5 for T6; T22 for T23 |
| 5 | T15, T16 | T2 and T6 for T15; T5, T6, T8 and T9 for T16 |
| 6 | T17, then T18 | T15 and T16 |
| 6 | T24, T25 | T23 for T24; T15 for T25 |
| 7 | T27, T29, then T28 | T24 for T27; T27 for T28 |
| 8 | T21, the coordinator's | everything else |

**What the workers share, and what keeps it safe.**

| Shared | Rule |
|---|---|
| The checkout | Each row has its own worktree, `.claude/worktrees/<row>`, on the local branch `inspector-<row>`, cut from the integration branch. A worker works, runs and reads only there |
| Memory and CPU | Every test run goes through `scripts/test.sh`, which queues runs container-wide. `ALLWELL_TEST_WORKERS` is 2 for a run of more than three files, unset otherwise, and `ALLWELL_TEST_GATE=0` is never used |
| Temporary files | Nobody deletes under `/tmp` what they did not make, and nobody stops a process they did not start |
| README and ARCHITECTURE | Most rows edit them. A row changes only the sentences it makes untrue; the coordinator resolves conflicts by hand when merging, never by taking one side of the file |
| This tracker | Only the coordinator edits it |
| The integration branch | Only the coordinator merges and pushes, one push for each verified round. No pull request is open while rows are being built |

**A row's path.** `open` → `building` → `review` → `done`.

1. The worker reports as the *Worker rules* say. A row whose selection is the whole lane does not run it; the whole lane runs once, on the integration branch (T21).
2. A fresh reviewer, on Opus, gives the first review with the template of CLAUDE.md §6.2, reads the diff and what it calls, and lists everything it finds in one pass.
3. Findings go back to the same worker. A row rejected twice gets its next fix from Opus, by preference the reviewer who found the defects, and then a fresh Opus reviewer.
4. When two rows are rejected for the same kind of finding, that finding is added to *Worker rules* before the next row starts.
5. The coordinator merges the row, runs the test files both sides touched, pushes, and sets `done` in the same commit, naming the test that fails without the row.

**Check-ins.** One an hour while anything is running, with `python scripts/fleet_status.py`; a restart armed five and a half hours ahead for a usage limit. If the finish moves by more than
half of the estimate, tell the user what moved it and offer to cut scope.

**Hand-off.** CLAUDE.md §6 asks for unfinished work to be saved to GitHub every ten minutes: a snapshot of each worktree on `wip/inspector-<row>`, and the row's briefs, reviews and
transcripts on `wip/inspector-<row>-handoff`. The names carry `inspector` because older `wip/` branches of other work exist. The Hand-off column of the table below
names a row's branch once it is there. Until then the row's work is only in the session that builds it, and a lost session means building it again.

| Row | Worktree and local branch | Hand-off |
|---|---|---|
| T1 | `.claude/worktrees/t1`, `inspector-t1` | `wip/inspector-t1-handoff` |
| T7 | `.claude/worktrees/t7`, `inspector-t7` | `wip/inspector-t7-handoff` |
| T8 | `.claude/worktrees/t8`, `inspector-t8` | `wip/inspector-t8-handoff` |
| T9 | `.claude/worktrees/t9`, `inspector-t9` | `wip/inspector-t9-handoff` |
| T10 | `.claude/worktrees/t10`, `inspector-t10` | `wip/inspector-t10-handoff` |
| T11 | `.claude/worktrees/t11`, `inspector-t11` | `wip/inspector-t11-handoff` |
| T13 | `.claude/worktrees/t13`, `inspector-t13` | `wip/inspector-t13-handoff` |
| T22 | `.claude/worktrees/t22`, `inspector-t22` | `wip/inspector-t22-handoff` |
| T23 | `.claude/worktrees/t23`, `inspector-t23` | `wip/inspector-t23-handoff` |
| T24 | `.claude/worktrees/t24`, `inspector-t24` | `wip/inspector-t24-handoff` |
| T25 | `.claude/worktrees/t25`, `inspector-t25` | `wip/inspector-t25-handoff` |
| T26 | `.claude/worktrees/t26`, `inspector-t26` | `wip/inspector-t26-handoff` |
| T27, T28 | `.claude/worktrees/t27`, `inspector-t27` | `wip/inspector-t27-handoff` |
| T29 | `.claude/worktrees/t29`, `inspector-t29` | `wip/inspector-t29-handoff` |
| T2 | `.claude/worktrees/t2`, `inspector-t2` (from T1's unmerged head) | `wip/inspector-t2-handoff` |
| T3 | `.claude/worktrees/t3`, `inspector-t3` (from T2's unmerged head) | `wip/inspector-t3-handoff` |
| T15 | `.claude/worktrees/t15`, `inspector-t15` (with T3's unmerged head) | `wip/inspector-t15-handoff` |
| T16 | `.claude/worktrees/t16`, `inspector-t16` | `wip/inspector-t16-handoff` |
| T17 | `.claude/worktrees/t17`, `inspector-t17` (with T15's and T16's unmerged heads) | `wip/inspector-t17-handoff` |
| T6 | `.claude/worktrees/t6`, `inspector-t6` | `wip/inspector-t6-handoff` |
| T5 | `.claude/worktrees/t5`, `inspector-t5` (from T2's unmerged head) | `wip/inspector-t5-handoff` |
| T4 | `.claude/worktrees/t4`, `inspector-t4` (from T1's unmerged head) | `wip/inspector-t4-handoff` |
| T12 | `.claude/worktrees/t12`, `inspector-t12` (from the integration branch: it shares one file with T2, in another place) | `wip/inspector-t12-handoff` |
| T14 | `.claude/worktrees/t14`, `inspector-t14` | `wip/inspector-t14-handoff` |

## Handing out a row

Give a worker this, with the row's id filled in:

> In the All-Well repository read `CLAUDE.md` sections 1, 2, 4, 5 and 6.2, then in
> `_Docs/Markdowns/INSPECTOR_CLARITY_TRACKER.md` read *Rulings the briefs rest on*, *Worker rules* and the brief of row **T_n_**. Build that row, and nothing
> else, in the worktree you were given. Commit on its local branch. Do not push, open a pull request, comment on GitHub, start subagents or edit
> the tracker. Report as the rules say.

## Worker rules

**What this is about.** All-Well is a PySide6 desktop app. Its Review pane has one *inspector*, a column at the right
of the page (on a phone, the Controls sheet) with the tabs **Data**, **Appearance** and **Detail**. Data holds the page's
controls. Detail holds the one thing the user clicked: a cell, a track or a nanowell. The code:

- `review/core/inspector_service.py`: the only way features reach the inspector. `show_detail`, `clear_detail`, `sync` (runs on
  every page change), `_fill_roots` (empties the tabs and fills them for the page on screen), `current_leaf` (the page's name).
- `widgets/inspector.py`: the widget. It *borrows* widgets (`setTabWidget`) and gives them back. It may know nothing of All-Well.
- `review/core/band_fixed_actions.py`: the `Data | Appearance | Detail` button group. `refresh` greys tabs and sets tooltips.
- `review/core/desk_data_band.py` and `widgets/control_band_form.py`: how a page's row of controls becomes the Data tab.
- `review/features/scatter/cell_viewer_view.py`: `ScatterCellViewer`, the Scatter Plot's Detail.
- `review/features/tracking/viewer_view.py`: `TrackViewer`, Tracking's Detail.

**Before you report**, all of this:

1. A test for each behaviour in *Done when*. Drive the real control or the real service call, and assert the exact text or
   value, not that "something changed". See each test fail with your fix undone.
2. Break each statement you added or changed by hand, one at a time, against the test files that cover it, and name the test that fails.
   Restore each. A break that no test notices gets a test, or one sentence saying why losing that statement changes nothing. Do not run
   `scripts/diff_mutants.py`: these files are reached by over a thousand test files, and one run did not finish in 40 minutes.
3. `ruff check .`, then, through `scripts/test.sh` with named files: the files covering your change, those importing the modules you changed or
   holding wording you replaced, `tests/test_profile_build.py`, and the guard family of CLAUDE.md §2. Start them as two runs of independent files. Never run
   `pytest` directly, never pass `-m slow`, and set `ALLWELL_TEST_WORKERS=2` for a run of more than three
   files: unset, such a run waits for all four slots at once, and one waited 27 minutes behind smaller runs without starting. The whole selection is over a thousand files on this branch: the
   coordinator runs the whole lane once, in T21.
   Keep scratch files in a subfolder named for the row (`<scratch>/t5`): the scratch folder is shared, and one reviewer overwrote another's script.
4. The documents, in the same commit. `_Docs/Markdowns/README_WellViewer.md` for what the user sees, and
   `_Docs/Markdowns/ARCHITECTURE.md` for structure. Rewrite the sentence that is now wrong; never write "new", "now" or a version.
   Find them by searching both files for the old wording **and** for the concept.
5. A search of `tests/`, `review/`, `agent/` and `_Docs/Markdowns/` for each string you replaced. An existing test that asserts the old
   wording is updated; one that asserts a behaviour you did not mean to change is a defect in your change.

**Rules that fail the suite if broken:** no `except Exception: pass` (use `core.safe.swallow()`); no hardcoded colour or
pixel size (`ui.theme`); nothing outside `ui/`, `core/` and `*_phone.py` files asks whether phone layout is on
(`inspector_service` already does, through `_on_phone(h)`); a feature never imports another feature (use
`ctx.features.query`); line and complexity budgets only go down, so extract a module rather than raise a number.

**Report:** the commit; what you changed, in three sentences; the mutants line; the tests run, with counts and failures by name;
every string a user can see that you added or changed, word for word; anything in the brief that turned out to be untrue. Each brief is
a claim about the tree as it was: if you cannot reproduce the problem it describes, stop and say so rather than build.

## Briefs

### T1 — Detail comes back with its page

**Problem.** On Tracking, click a track: Detail shows it. Go to Bar Plots and return. The figure still marks the track, but
Detail is greyed. Clicking the same track again enables the tab and does not open it.

**Cause.** `_fill_roots` in `review/core/inspector_service.py` calls `setTabWidget(key, None)` for every tab when the page changes,
and only the Data and Appearance tabs have a *root finder* to refill them. In `review/features/tracking/controller.py`,
`show_viewer` passes `reveal=changed and not on_cells`, and `changed` is false for the track the viewer already holds.

**Build.**
1. `InspectorHost` remembers, per page name, the widget last given to `show_detail` and its `fill`. Hold the widget weakly.
2. After `_fill_roots` has emptied the tabs for a new page, it lends that page's remembered widget back to Detail, if it is still a
   valid object (`shiboken6.isValid`). The order in `sync` already returns the user to the tab they were on when it is enabled.
3. `clear_detail` forgets the entry of the page on screen. Add `forget_detail(ctx, widget)`, which forgets *widget* on every
   page and clears the tab if it is on show. Call it where a pick is dropped while its page may be hidden: `_drop_focus` in the
   tracking controller, the nothing-picked branch of `show_detail` in `_detail_tab` (`review/features/nanowell/tab_view.py`,
   which has two widgets, `detail` and `gate_page`), and `_close_dock` of the Scatter viewer.
4. Opening another dataset forgets every entry.
5. `set_focus` in the tracking controller opens Detail when the user picks the track already focused, except on Cells. A
   *redraw* must still never reopen an inspector the user closed, so give `show_viewer` an argument for "the user picked this" and
   pass it from `set_focus` only.

**Done when.** (a) Pick, leave, return: Detail is enabled and holds the same widget; if the user was on Detail when leaving a
page and the next page has none, returning does not raise. (b) Pick, leave, clear the focus from the other page, return: Detail is
not filled. (c) With Data on show, clicking the focused track again opens Detail; a redraw does not. (d) Close the
inspector, change a setting: it stays closed. (e) Two pages with a pick each get their own back.

**Tests to extend.** `tests/test_inspector_hosts.py` (its `desk` fixture switches pages with `leaf["name"] = …` and `svc.sync(ctx)`) and
`tests/test_tracking_focus.py`. Keep `test_a_redraw_of_a_page_off_screen_leaves_the_detail_tab_to_the_page_on_screen` green.

### T2 — An empty Detail tab says how to fill it

**Problem.** With nothing picked, Detail is grey on every page and its tooltip reads "This page has no Detail settings.". That is
untrue on Tracking, Scatter Plot and Nanowells, where a click fills it, and Detail never holds settings.

**Build.**
1. `inspector_service.set_detail_hint(leaf, text)`: a page declares what fills its Detail tab. Each feature calls it from the
   module that builds its page, so a build without the feature declares nothing. Use the page's name as `current_leaf`
   returns it. The texts:
   - Tracking: `No track selected. Click a line, branch, point, cell or table row to see its images.`
   - Scatter Plot: `Click a point to see its cell.` (a cell focused on another page can be ringed here, so it does not say none is selected)
   - Nanowells: `No nanowell selected. Click one on Distribution, Array or Extremes to see its cells.`
   A hint is offered only while the page draws something that can be clicked.
2. On a page with a hint and nothing picked, Detail is enabled and shows the hint: a word-wrapped `QLabel` with
   `textRole` = `help`, made by the service. `clear_detail` puts it back.
3. The hint is not a pick. Add `picked_detail(ctx)`, which returns the Detail widget or `None` when that is the hint, and use it
   wherever `tabWidget("detail")` is read to mean "something is picked": `open_inspector` in
   `review/features/cell_inspector/controller.py` (it would otherwise offer *Back* to the hint), the tracking controller, the track
   viewer's `pop_out`, the nanowell page. Search for `tabWidget("detail")`.
4. Clearing the pick while on Detail still moves the user to Data, as it does today. Changing page while on Detail goes to
   Data unless the new page has a real pick. The hint alone never opens or keeps open an inspector.
5. In `band_fixed_actions.refresh`, a greyed Detail tab's tooltip is `Nothing on this page opens in Detail.` Appearance and Data
   keep theirs.

**Done when.** Each of the five points has a test, including: the three real pages declare a hint under the name `current_leaf`
gives them (build each page; a typo in the name must fail); Bar Plots' Detail is disabled with the new tooltip; on a phone the
Controls sheet shows the hint and it wraps inside the sheet.

**Documents.** README, *One controls row on every tab* and *The inspector* ("A tab the page has nothing for is greyed out");
ARCHITECTURE, the paragraph that quotes the old tooltip.

### T3 — Each tab says what it is about

**Problem.** Nothing on the panel says that Data changes the whole figure and Detail concerns the one thing clicked.

**Build.** One line at the top of a tab's first page, above the content and scrolling with it, in the `help` text role:

- Data: `What this page shows, and what changes its numbers.`
- Detail, when something is picked: `Only what you clicked.` On Scatter Plot, the one page where it is true, also `Changing the picture here does not change the figure.`
  (measured while building: Tracking's player moves the time cursor on Traces, and two of the nanowell detail's controls redraw the figure)
- Appearance: no line.

Give `widgets/inspector.py` a generic `setTabNote(key, text)`. It must not know the words, and the line is hidden on a pushed page
(one reached through a row with ›) and counted in `contentHeight`. `inspector_service` sets the words, at the desk only: a phone's
sheet has no room to spare, so there the notes are empty (`_on_phone(h)`), including after switching layout both ways.

**Check first** that the Detail sentence is true on Scatter Plot, Tracking and Nanowells: change every control in each Detail and
see whether the main figure redraws differently. The brightness on Scatter Plot is shared with the Image Table, which is not the
figure beside it. If one of them does change its figure, report it and leave that page's note out.

**Done when.** The exact lines show and hide as described, wrap at the inspector's narrowest width (`MIN_WIDTH`, 280 px)
without a sideways scroll, and T2's hint is not accompanied by the Detail line.

### T4 — Scatter Plot's Detail fits the inspector

**Problem.** Click a point on Scatter Plot. In the 360 px inspector the content needs about 419 px, so the picture and the "max" box are
cut off at the right and the **Auto** button cannot be reached: the inspector never scrolls sideways.

**Cause.** `ScatterCellViewer._build_ui` in `review/features/scatter/cell_viewer_view.py`: the brightness row is one `QHBoxLayout`
holding a label, two fixed-width boxes, a slider and a button, and the image label has a minimum width of 300.

**Build.** The way `TrackViewer._build` (`review/features/tracking/viewer_view.py`) does it: the slider on a line of its own at full
width; under it a `widgets.flow_layout.FlowLayout` with the pairs "min" + box and "max" + box, and **Auto**, each pair kept on
one line; boxes with `setMaximumWidth`, not `setFixedWidth`. Channel and Source become two pairs in a flow as well. Give the
picture a much smaller minimum width and let it scale to the width it gets; it must also shrink again when the inspector
is narrowed, so its pixmap may not hold the label wide.

**Done when.** At widths of 280, 360 and 640 px every control of the viewer is wholly inside it and the picture is not cut.
Widen, then narrow, and it still holds. Assert it from geometry (`mapTo` the viewer, `rect().contains`), with an image loaded:
an empty label hides the defect. Typing, dragging and Auto still work (`tests/test_scatter_cell_popup.py`).

### T5 — The picture's channel is called the image channel

**Problem.** Data's **Channel** is what is measured; Detail's **Channel** is which image is shown. Setting one to GFP leaves the
other on DAPI, and nothing says they differ. Data writes "DAPI", Detail "dapi".

**Build.** In both viewers (`cell_viewer_view.py`, and `_CHANNEL`, `_SOURCE` and the two `_pair` captions in `viewer_view.py`):

- `Channel` becomes `Image channel`, and `Source` becomes `Image source`.
- The image channel's tooltip: `Which channel's image is shown here. The figure's own channel is set in the Data tab.`
- The list shows the channel in capitals and keeps the dataset's spelling as the item's *data*
  (`addItem(name.upper(), name)`). Read the choice with `currentData()`, set it with `findData`. Every place that reads
  `currentText()` from these two lists must change: the crops, the brightness window and the image files are looked up by the real
  spelling. Two channels that differ only in case must both stay selectable.

**Done when.** The list reads `DAPI` and `GFP` while the image, the brightness window and *Open in 3-D view* still get
`dapi` and `gfp`. Use a channel whose real name is not all capitals, or the test cannot fail. The wider captions still fit
T4's three widths and a phone (`tests/test_tracking_fits_a_phone.py`).

### T6 — A number says what it numbers

**Problem.** Detail says "Track · A01 · field 001 · #8" while the marker at the window's bottom left says "A01 · 1 · 04h30m · #5" for the same cell:
the first is a track's number, the second a nucleus's.

**Build.** `#n` is kept for tracks. A cell is written `cell n`.

- `FocusedCell.caption` in `review/core/focus_state.py`: `A01 · 1 · 04h30m · cell 5`. It feeds the marker (`review/core/focus_view.py`)
  and the note in `review/core/cell_picking.py`.
- `CellAddress.caption` in `cell_viewer_view.py`: the same form. The heading was `Cell · A01 · F001 · 0h · #2`; make it
  `Cell 2 · A01 · F001 · 0h` so "cell" is not said twice.
- The track viewer's heading (`viewer_view.py`, `set_track`): `Track #8 · A01 · field 001`.
- `review/features/image_browser/review_image/_navigate.py` line 82 and `review/features/cell_inspector/collect.py` line 25: `cell #n` becomes `cell n`.

Check whether anything *parses* a caption before changing it. Figure labels such as `A01 · #6` are tracks and stay.

**Done when.** With a track focused whose number differs from its nucleus's, the heading and the marker read as above.
Tests known to assert the old text: `tests/test_cell_focus.py`, `test_scatter_cell_popup.py`, `test_pick_cells_on_projections_and_maps.py`,
`test_tracking_viewer.py`.

### T7 — Settings first, actions after

**Problem.** Tracking's Data tab opens with an ACTIONS heading and a full-width **Correct tracks ▾** above every setting. On Divisions
it outweighs the page's only setting.

**Build.** In `widgets/control_band_form.py` the sections are `SECTIONS = ("Actions", "Data")`. Put Data first. The module docstring
argues for the old order ("Data runs as long as the page has controls"); rewrite it. This changes every page and the phone's sheet,
which is intended.

**Done when.** The Actions grid is below the last visible row on a page with both; a page with only actions has no gap above them; a
page with no visible action shows no heading; closing the inspector puts every control back in the band in its old order
(`tests/test_the_desk_data_tab_holds_the_band.py`). `tests/test_control_band_form.py` lines 172 to 175 assert the old order.
List in your report which pages have actions, from the running code, so the reviewer can look at them.

### T8 — "Correct this track…"

**Problem.** The track viewer's button reads **Edit in All-Well…**, though the user is in All-Well. It opens the field in the track editor.

**Build.** In `review/features/tracking/editor_view.py`: `ENTRY_TEXT = "Correct this track…"` and
`ENTRY_TIP = "Open this track's field in the Cells view with editing on, at this frame"`. First confirm that this is what pressing it does
(`open_editor`). The band's menu entry *Correct tracks in All-Well…* is a different one, beside *Correct tracks in Motile Tracker*, and stays.

**Done when.** The button reads so, still opens the same field and frame, and in phone layout is disabled with `Editing needs the desk layout`. The
old text is gone from the code, the README (two places) and ARCHITECTURE (three places). Comments and docstrings count.

### T9 — Brightness under the picture

**Problem.** In the track viewer the brightness controls are last, below the relatives and the links, and at a window height of 900 px they are
below the fold, though they change the picture at the top.

**Build.** `DESK_ORDER` in `review/features/tracking/_viewer_phone.py`: move `"brightness"` to directly after `"legend"`. In
`PHONE_ORDER` leave the frame, legend and scrubber together and move `"brightness"` to directly after `"strip"`.

**Done when.** A test reads the parts' positions in a built viewer at the desk and on a phone, not the tuples. The tab order
(`_chain_tab_order`) follows what is seen. `tests/test_tracking_fits_a_phone.py` stays green.

### T10 — A row that is off says so

**Problem.** In the Data tab, **Statistics** reads "SEM · per well ›" but **Color & split** and **Fold change** read only "›", so
the user cannot tell off from broken.

**Build.**
- `decoration_summary` in `review/core/group_by_controller.py` returns `""` when the plate has no variables: return `No variables`.
  With variables and nothing chosen it returns `none · none`: return `Off`. Otherwise it stays `Dose · none`.
- `make_fold_change_panel` in `review/core/fold_change_controls_view.py` passes no `summary` to `make_spec_panel`. Pass one:
  `Off` with neither a control nor a baseline; `vs <control>`; `vs <baseline>`; `vs <control>, <baseline>` with both; `Per sample`
  in per-sample mode, or `Per sample, <baseline>` when a baseline is on too. The earliest baseline reads `earliest`; a control that
  resolves to nothing reads `vs <control> (missing)`; with two parts the control is cut to 6 characters (8 did not fit at 280 px), so the baseline always shows. Take the names from the option labels the page's own lists show (`control_options`, `baseline_options` in
  `review/core/fold_change_specs.py`), so the row and the page agree. Shorten a long name with `inspector_panels.short`. The Bar tab has an
  extra *Then relative to* choice on the same page: leave it out of the summary, and say so in the docstring.
- The row must update when the setting changes from its page, from another tab (the setting is shared by Bar Plots, Line Graphs and Response
  Curves) and on opening a saved plot. Look at how `make_row` in `review/core/decoration_specs.py` uses `binder.after_refresh`.

**Done when.** Each value above is asserted on the button built by the real page, for all three tabs, after a change made in a different tab. The row
in the band above the plot (inspector closed) shows the same value and still fits. Then grep for other `make_spec_panel` calls with no
`summary` and list them in the report; do not change them.

### T11 — Timepoints looks like the rows around it

**Problem.** In Bar Plots' Data tab every row that opens a page is a flat list row with its value at the right, except **Timepoints**, a boxed
button reading "1 of 12 ›".

**Cause.** `_label_from_button` in `widgets/control_band_form.py` draws a list row only for a button whose `bandPanel` property is `"row"`. The
timepoint picker is a `widgets.multi_select.MultiSelectButton` (`review/core/multi_pickers.plain_picker`), a wrapper whose inner button
lacks it.

**Build.** Have the form draw that inner button as a list row (`widgets.list_row.make_list_row`), with the whole row pressable, and
undo it when the band returns to its row. A picker that opens a menu rather than a page keeps its box: only one that opens an
inspector page looks like this. Decide that from a property the picker sets, never from its class name.

**Done when.** Bar Plots, both Scatter Plot modes and Response Curves show Timepoints as a list row; pressing its label or its value opens the page; the
value follows the ticks; closing the inspector restores the band's button exactly (size policy, frame, text). A phone's sheet too.

### T12 — Three labels that say nothing

**Build.**
- Spatial, `review/features/spatial/controls.py`: the `viz` control's label `Viz` becomes `Plot type`. The id stays `viz`: saved settings and
  agents use it. README's Spatial section names it in a list and in a table heading.
- Nanowells, `review/features/nanowell/tab_view.py`: `make_data_page("Settings", …)` becomes `make_data_page("Subset, baseline & more", …)`.
  This is the row's text and the opened page's title. Keep the tooltip. If the row cuts the text at the inspector's default width, report it with a shorter proposal.
- Segmentation, `review/features/image_browser/review_image/renderer.py`: the label `_review_image_well_lbl` reads `A01`; make it `Well A01`. `No well selected`
  stays. Search for code that reads that label's `text()` to learn the well, and give it the well from the state instead.

**Done when.** Each new text is asserted on the built page. Search all of `tests/` and the README for the old words, including "Settings ›".

### T13 — Tracking's settings under headings

**Problem.** On Motility the settings are *Shortest track*, *Shortest track for displacement* and *Longest lag*. Only a tooltip says that the last two belong to
the displacement panel. Nothing separates "what is measured" from "which tracks count".

**Build.**
1. A control's `place` already takes a band group: `k.band("…")`. Let the form show a small heading above the first *visible* control
   of a group that has a title, and hide the heading when none of the group is visible. The title is declared where the controls are
   rendered (`render_band` in `ui/controls/build.py`), as an argument naming titles by group. A group with no title gets no
   heading, so no other page changes. In the band's row above the plot there are no headings. Undo on leaving the form.
2. In `review/features/tracking/controls.py`:
   - heading `Measure`: Channel, Property, Color by;
   - heading `Which tracks`: Tracks, Shortest track, Shortest cycle counted, Start, Fate, Search;
   - heading `Axis`: Time axis;
   - heading `Displacement`: Shortest track for displacement and Longest lag, relabelled `Shortest track used` and `Longest time gap`, each with its unit as today
     (`(h)` or `(frames)`), and the tooltips' word "lag" explained as "time gap (lag)". The agent finds controls by id, so ids do not change.
   The group `LINEAGE_ROW` in that file is a row on the page and not in the band: leave it alone.
3. Keep the order in the band's row above the plot as it is today, unless grouping forces a change; if so, say which.

4. A list row in the inspector shows no sign of keyboard focus: `ListRowPainter.paint` in `widgets/list_row.py` never asks `hasFocus()`, so every panel row (Fold change, Statistics, Timepoints …)
   looks the same focused or not. Draw it a focus edge in the accent, inside the row's own rectangle so nothing moves, and add list rows to ARCHITECTURE's **Focus** paragraph. T11's review found it.

**Done when.** A focused list row's pixels differ from an unfocused one's, in a test. For each of the six views, the headings and controls top to bottom are asserted by reading the built form. The figure's own axis labels
and captions that say "lag" are left as they are, and the README explains the term once.

**Decided after its first review (2026-12-31).** The two displacement settings read `Shortest for displacement` and `Displacement up to`, not the words above: the row above the plot has no headings, so
`Shortest track used` stood unexplained beside `Shortest track`, and "gap" already means missing time on this page. The headings follow the row's order. The track film's *Show* gets a
heading of its own, `Track film`.

### T14 — One cell, two panels, no contradiction

**Problem.** On Tracking's Cells view the pane beside the picture ("Cell 3") and the inspector's Detail ("Track #6") both describe the clicked cell. Under
**Daughters** the pane lists "3 @ 02h30m", which is the *same* cell in the next frame, not a daughter; Detail lists the real daughters, #8 and #9.

**Cause.** `daughters` in `review/features/tracking/inspector_compute.py` (about line 451) is every cell linked in the next frame
(`strip_compute.daughters_of`), and `_build_cell` in `editor_inspector_view.py` labels them all "Daughters". "Parent" has the same problem.

**Build.** Label by what the link is. One linked cell in the next frame, on the same track: `Next frame`. Two, a division: `Daughters`. In the other
direction: `Previous frame` when that cell is on the same track, `Parent` when the track began at a division. With no link, show `Next frame` / `Previous frame`
with today's "none" text. Compute the words in the Qt-free `inspector_compute.py`. Rename the pane's section "Lineage" to `Links`, and change
nothing else in the pane: its subtitle already names the track and the frame.

**Done when.** Four cells are asserted: mid-track; the frame before a division; the first frame after a division; an unlinked cell. Editing mode, which
uses the same pane, still names links correctly after a link is added and removed. If the saved state of folded sections is keyed by title, keep the user's choice for the renamed one.

**Second round, after an accepting review of `f7572a7` (2026-12-31).** The contradiction was still on the same screen, so the row also covers: the captions over the side pictures (`strip_compute.caption_parts`)
and the messages after a link (`link_words`, `_advance`), which say "daughter" only at a division, by the rule the panel uses; and the panel's values, cut off at the right because its content
needs 298 px in a 270 px viewport.

### T15 — Segmentation's clicked cell opens in Detail

**Problem.** In Image Browser ▸ Segmentation a click rings a nucleus and the status says "highlighted nucleus 1", but Detail stays empty. Only
whole-volume runs have a cell inspector (`can_inspect` in `review/features/cell_inspector/controller.py`).

**Build.**
1. Move `ScatterCellViewer` and `CellAddress` to `review/core/cell_viewer_view.py` as `CellViewer`: a module used by two features lives in the pane's core
   (`tests/test_a_module_lives_at_its_widest_use.py`). `address_from_row`, which reads a clicked Scatter row, stays in the feature. Split `show_cell`
   so that it takes a `CellAddress`. Run `scripts/rename_sweep_check.sh` for the move.
2. On an ordinary run, clicking a nucleus in Segmentation outside its Edit mode shows it in Detail through `inspector_service.show_detail`. Clicking
   empty background, changing field, timepoint or well clears it. On a whole-volume run nothing changes.
3. *Show in Segmentation* is not offered there, since the user is already on it.
4. Declare the hint (T2) for Segmentation: `No cell selected. Click a cell to see it here.` On a whole-volume run use the text that matches how its inspector is opened
   (a right-click: `inspect_on_right_click` in `_navigate.py`). Do the same for Cell Browser, whose *Inspect cell* fills Detail on a whole-volume run
   while its greyed tooltip says nothing opens there.
5. Reading the cell's images stays off the UI thread, as the class already does it.

**Done when.** A real mouse click on the picture fills Detail with that nucleus, a second click on another replaces it, a slow load that finishes after the second click is
dropped, Edit mode's clicks do nothing to Detail, and Scatter Plot behaves as before.

### T16 — The track viewer in three parts

**Problem.** The track viewer is one long stack: facts, picture, legend, player, thumbnails, edit button, relatives, links.

**Build.** Keep the heading, facts, channel choice, picture, legend, brightness, player and side views always visible. Put the rest in three foldable
sections, in this order, each open at first and its state remembered for the session:

- `Frames`: the thumbnails and their note;
- `Relatives`: the parent and daughter cards and the sentence under them. The section is absent for a track with no relatives and no sentence;
- `Go to`: *Correct this track…* and the row *Open in Segmentation*, *Open in 3-D view*, *Pop out*.

Use `CollapsibleSection` (`widgets/collapsible_section.py`) rather than writing one. The sections
are arranged by name through `_viewer_phone.order`, on a phone too.

**Done when.** Folding hides and shows each part; the state survives picking another track; a folded Frames section still lets the player step; with all three open nothing is wider than
the 280 px minimum; phone tests stay green with touch-sized headers.

### T17 — One brightness row

**Problem.** The cell viewer and the track viewer each build a slider, two boxes, Auto and a sentence, and have already drifted apart (T4 was one result).

**Build.** One widget, `review/core/brightness_row.py`: a sentence, the range slider, "min", "max", **Auto**. Signals for a drag, a commit (typing or letting go) and Auto. It holds
no rule about *which* window applies: the cell viewer's is shared per channel with the Image Table, the track viewer's is one range for the whole track. Both viewers use it and keep their own
rule and sentence. Delete the two copies.

On a phone held sideways the picture and its slider cannot be seen together (225 px are visible; the picture alone is up to 300): with the row shared, make both fit there, in a `*_phone.py` beside the view.

**Done when.** The existing brightness tests of both viewers pass unchanged except for widget lookups; invalid typing (text, max below min) restores the range in force in both; searching
`review/features/tracking/viewer_view.py` and the cell viewer finds no `RangeSlider`. If another viewer builds the same row, name it in the report and leave it.

### T18 — The picture can follow the figure

**Problem.** After T5 the two channels are labelled apart, but someone who wants them the same has to set both.

**Build.** In the track viewer, a switch beside **Image channel**: `Match figure`. Off to begin with. On, the image channel is the page's Channel and follows it, and the list is
disabled with the tooltip `Follows the Data tab's channel. Turn off Match figure to choose.` When the figure's channel is no image (a shape feature such as area), the picture keeps
its last channel and the tooltip says `The figure's channel has no image.` Store it as `viewer_match_channel: bool = False` on `TrackingState`, in
`to_config` / `from_config`, so Saved Plots keep it. Scatter Plot has two channels on its axes, so it gets no switch.

**Done when.** On: changing the page's channel reloads the picture once. Off: it does not. A shape feature, a saved plot reopened, and a dataset without the old channel each have a test.
`tests/test_tracking_page.py` and `tests/test_tracking_focus.py` hold round-trip tests that name every stored field.

### T20 — Statistics and the inspector

**Declined by the user, 2026-12-30.** Statistics is the one analysis page whose controls stay in a row above the page. The expert
noted that this breaks "same place everywhere". It stays, because the page has a form and a report, no figure to style and nothing to click: in
the inspector its controls would be five lists beside two greyed tabs, and would take width from the group editor. ARCHITECTURE already
says so ("Statistics' band has no tab group").

### T22 — Fold change names the baseline its numbers use

**Added by the user, 2026-12-31**, from what T10's review and fix rounds found. The defect is older than this tracker.

**Problem.** With **Fold change** on and a **Baseline** timepoint chosen, each plotted member is divided by its own value at that timepoint. A member with nothing measured
there is divided by its *earliest* measured point instead (`_baseline_point` in `review/domain/fold_change.py`; that choice is deliberate and its docstring says why).
What the user reads does not follow it:

- **A stored timepoint the run does not have** (a saved view opened on another run). T10 made the Data tab's row and the Baseline list say `earliest`. The figure's title still
  says, for example, `vs 6 h`, because `fold_change_suffix_for` prints `parse_baseline_tp(ctx)` unchecked.
- **A timepoint that `pipeline_info.json` lists but at which nothing was measured**, for example 72 h. It is in `all_timepoints_cache` (`review/core/dataset_state.py`), so the list offers it, and
  the row, the list and the title all say `72 h` while every bar uses the earliest point.
- **A timepoint that only some of the plotted members have.** The title names it for all of them.

**Build.** Do not change which point a member is divided by, and do not change any number.

1. The Baseline list offers only timepoints at which the loaded run has measurements. Do not remove the others from `all_timepoints_cache`, which other pages read. The answer has to be
   cached with the loaded data, never computed by scanning the table each time the list opens.
2. A stored timepoint that is not offered reads `earliest` in the row and in the list (T10's `baseline_value` does this once the list is right), and `first timepoint` in the
   title, which is what the title already says when no timepoint is chosen. The stored value is kept, so that going back to a run which has it brings it back.
3. When some plotted members fall back and others do not, the title keeps the timepoint and adds the count: `vs 72 h; first timepoint for 2 of 6`. The count comes from the points the drawing used,
   on Bar Plots, Line Graphs and Response Curves. If a page cannot supply it without computing the series again, stop and report that instead of recomputing.
4. Batch Export, the headless report and Saved Plots draw through the same suffix. Check that each says the same as the page.

The title prints hours through the time correction (`format_scaled(…, rescale_for(plot))`), while the list prints them uncorrected. Leave that as it is.

**Done when.** One test for each case above compares the words with the value the bars were divided by, on input where the earliest value and the chosen timepoint's value differ. One more has every member
measured at the chosen timepoint, and its title is unchanged from today's. README's Fold change text and ARCHITECTURE's say what happens in the three cases.

### T23 — Bar figures divide by the baseline that was chosen

**Added by the user, 2026-12-31**, from what T22's review measured. Both defects are older than this tracker. This row **changes plotted and exported numbers**, in the two cases below and in no other.

**Problem A: Batch Export's bar figure and its CSV ignore the chosen Baseline timepoint.** `collect_bar_items_for_group` (`review/features/barplot/collect.py`) takes `fc_baseline_tp=None`, no
caller in `batch_export/bar_panel.py` passes it, and it never reads the stored one, so each member is divided by its first timepoint. Measured with baseline 24 h and bars at 48 h: a well that
reads 1.28487 on the Bar tab is exported as 1.79668, and under *subtract* 48.0 is exported as 96.0. A well with nothing at 24 h agrees in both places.

**Problem B: a control with nothing at the baseline timepoint.** With **vs control** and **vs baseline** both on, Bar Plots chooses each member's baseline from its raw points and then
`_stack_axes` divides that baseline by the control *at that timepoint*. Where the control has no value there it returns the baseline undivided, so the bar is a value over the control, divided by a
raw value: another quantity. Measured with a control that has no positive cells at 24 h and baseline 24 h: the control's own bar at 0 h reads 0.0068 on Bar Plots and 1.0 on Line Graphs.

**Build.**

1. A: `if fc_baseline_tp is None: fc_baseline_tp = _fc.parse_baseline_tp(ctx)`, as the sibling collectors do (`collect.py` near line 466, `lineplot/controller.py`,
   `batch_export/_line_series_runner.py`). The figure and the CSV both call this function: check both, and the raw columns, which must not change.
2. A: the figure's title says which baseline was used, in T22's words and with T22's count (`vs 24 h; first timepoint for 1 of 2`). `_scale_group_bar` has the three resolved timepoints; carry them
   out on `BarItem.baseline_ts`, as the tab's bars do, and title the panels as the exported line figure does.
3. B: Line Graphs is the reference (`_normalize_field` and `_normalize_field_t0_first` in `review/domain/fold_change.py`). With *Control first*, a member's point where the control has no value is
   undefined, so its baseline is resolved among the points where the control has one: the chosen timepoint, else the earliest of those. With *Baseline first*, a control without a value at the baseline
   timepoint leaves the bar undefined, and an undefined bar is drawn as one is today, never as 0. Do this once, where both the tab's collector (`_BarRequest`'s baselines) and `_scale_group_bar` get it,
   for the mean, the fraction and the events panels, each with its own baseline.
4. A control that has no value at any timepoint keeps what it does today.

**Done when.** One test compares every value and spread of three figures at the same settings, the Bar tab, Batch Export's bars and its CSV, with Line Graphs' point at that timepoint, on an uneven
plate: a well without the baseline timepoint, a control without it, a control with a zero there, ratio and subtract, *Control first* and *Baseline first*, by field and by well, grouped and not. Each of the two
defects, put back, fails it. A second comparison, of the code before and after, shows that no number moves outside the two cases, and the report lists which moved. README and
ARCHITECTURE say which baseline an exported bar uses. An existing test that asserts the old exported value (`96, 96`) is asserting the defect: rewrite it and say so.

### T24 — Line Graphs' error, and the other older fold-change faults measured

**Added by the user, 2026-12-31**, from what T23's reviews found. The user's ruling: **fix the error; measure the rest; no other number changes without asking them.** The reviewers' measurements are in T21, step 5.

**Build: the error only.** With wells not grouped (one line per well), **vs control** on and a control with no positive cell at any timepoint, `collect_line_series` raises `TypeError: float() argument must be … not 'NoneType'`:
`blank_point` (`review/domain/fold_change.py`) pads the point with `None` and `lineplot/controller.py` calls `float()` on it. The line of a well whose value is undefined is left out or broken there, exactly as an undefined
point is drawn today, never as 0, and the page says what it says today for a control without values. Check every caller that reads such a point (the page, its CSV, Batch Export's lines, the headless report, the agent).

**Measure, and change nothing.** For each, a short script on an uneven plate, the settings that show it, the numbers now, the numbers it should give and why, how many ordinary settings it reaches, and the smallest fix with
the files it would touch:

1. A control with no mean at the bar's own timepoint blanks all three bar panels, where Line Graphs keeps the fraction and the events.
2. Violin, beeswarm and histogram cells with **vs control** and **vs baseline** both on: `build_cell_scaling` appears to divide by the control at the bar's timepoint and the well's raw baseline. Compare the median or mean of the drawn cells with the bar.
3. A divisor that is only rounding error away from zero is not refused, on bars or lines (`_apply_axis`, `_scale_pt`): 0.5 with a spread of 5.4e14 was drawn. Propose the tolerance and what it is relative to.
4. A title says `first timepoint` when the control rules that one out and a later one was used, on Bar Plots, Batch Export and Line Graphs.
5. With a single replicate at the baseline, the bars' spread includes the control's error and Line Graphs' does not. Say which is right, with the propagation written out.
6. A well with no rows at a timepoint has 0 events on the Bar tab and nothing in the export, with fold change off too.

**Done when.** The error's settings draw on the page and export, each with a test that fails without the fix; a comparison of the code before and after shows that no number moved; and the six measurements are in the report, each
ready to be put to the user as one question.

### T25 — Segmentation's outlines after a mask correction

**Added by the user, 2026-12-31.** Older than this tracker: it fails at the commits T15 and T16 started from.

**Problem.** `tests/test_tracking_editor_app.py::test_a_mask_edit_made_in_the_editor_reaches_every_page`, `[2d]` and `[volume]`, stops at its first assertion on Segmentation's picture after the editor is closed
(`np.array_equal(seg & ~before_seg, _perimeter()) and np.array_equal(seg & before_seg, before_seg)`): outline pixels that should be there are not, or others are.

**Find the cause before changing anything.** Print which pixels differ, which cells they belong to and what colour they have now. The picture is drawn differently for more than one reason: the correction itself, the cell or
track in focus (the test focuses track 1 between the two pictures, and a focused cell is ringed in another colour), and the zoom. Say which it is with a run that changes one of them at a time, and find the commit that made the
test fail with `git log` on the files concerned and a run on both sides of it in a worktree of your own.

**Then.** If a person sees a wrong outline, fix the drawing and keep the test as it is. If the picture is right and the test asserts something that is no longer meant to hold, correct the test so that it still fails when the
correction does not reach the page, prove that by breaking it, and say in the commit which change made the old assertion wrong. If two readings are defensible, stop and report both.

**Done when.** Both cases pass, the later parts of the same test pass too (it has never got past this line lately), and the report names the cause, the commit and what a person would have seen.

### T26 — The Observations row in the Data tab's list

**Problem.** Found on 2026-12-31 in T21's page pictures. On a nanowell dataset the Plotting pages have an *Observations* setting (cells, or nanowells). At a desk its button stands at the right end of the
Plotting tab row. On a phone, and in Split View, it goes back to a slot in the page's band (`register_page_tab_trailing` and `place_page_tab_trailing` in `review/core/app_shell_view.py`; the slot is made
in `build_observation_controls`, `review/core/observation_band.py`). When the band is read as the Data tab's list (`widgets/control_band_form.BandForm`), the rows around it have a name at the left, a
value and **›**; this one is a boxed button with only its value, *Cells ›*, in the middle, so nothing says what it sets. The likely cause, to be confirmed: the form looks at the band item itself for the
`bandPanel` property (`BandForm`, `summary_of`), and this item is a plain widget with the button inside it.

**Build.** In the form the row reads *Observations*, then *Cells ›* or *Nanowells ›*, drawn and pressed like *Fold change*. The button moves between the tab row and the slot while the app runs (phone layout
turned on or off, Split View opened or closed, also with the inspector open), so each place must look right after every move, and the desk's tab row must look as it does today. Prefer a general rule in
the form (an item whose only control is a panel row's button is that row) to a special case for this setting.

**Done when.** Tests through the real builder check the row's name, its value and that a press on the name opens its page, on a phone and in Split View, and that the button is back in the tab row, unchanged,
afterwards; also after the value changes, and on a page where the setting is hidden (a standard plate). README and ARCHITECTURE say it if what they say now is wrong.

### T27 — The six older fold-change faults

**Approved by the user, 2026-12-31: fix all six, and send them a before-and-after list of what moved.** T24 measured them; the figures are in T21, step 5, under *T24's six measurements*, numbered (1) to (6). Reproduce each before fixing it.

**Build.**

1. A control with cells but none ON at the bar's timepoint, subtracted, blanks only the panel whose own control value is missing. Fraction and events are drawn as Line Graphs draws them (`_fold_panels`, `_scale_group_bar`).
2. Violin, beeswarm and histogram cells with **vs control** and **vs baseline** both on use the bars' formula, in both orders and for ratio and subtract: `build_cell_scaling` divides (or subtracts) with the control at the
   baseline too. The mean of the drawn cells of a well then equals that well's bar wherever the formula is linear in the cell; say in the report where it is not.
3. A subtracted difference of at most 1e-12 of the larger operand counts as zero, so it is refused as a divisor: `_apply_axis`, `_subtract_pt`, `_subtract_field`, one shared function. A baseline that is small but real is **not** touched.
4. A title names the timepoint that was used where it is not the first (`baseline_words`, `baseline_fallbacks`). Words only.
5. With one replicate at the baseline, Line Graphs' spread includes the control's error at the baseline, as the bars' does (`normalize_pts`, `_field_baseline`).
6. A well with no rows at a timepoint has no events on the Bar tab, not 0 (`barplot/collect.py`). A well that was imaged and has no ON cell has 0 events and 0 fraction in the bar CSVs, as the bar draws (`export/service.py`,
   `batch_export/bar_panel.py`). Not computed and computed as zero must stay two different things everywhere they are read.

**Commit each fault on its own**, with a test that fails without it.

**Done when.** A comparison of every drawn and exported number before and after, over uneven plates (a missing timepoint, a control with no ON cell, one replicate, wells grouped and not) and every combination of the fold-change
settings, shows that only the six cases moved. The report lists every kind of number that moved with one example, before and after, written so it can be sent to the user. The page, its CSV, Batch Export, the headless report and the
agent agree with each other.

### T28 — Batch Export's cell plots follow fold change

**Approved by the user, 2026-12-31.** After T27, by the same worker, on the same branch.

**Problem.** With any fold change on, Batch Export draws violins, beeswarms and histograms from raw intensities while the page draws them scaled.

**Build.** They take the page's own scaling (`build_cell_scaling`, `cell_group_axes`), not a second formula, with the axis label and the title wording the page uses. A cell plot's CSV, if it has one, holds what is drawn; say in the
report what each file holds. With fold change off, not one byte of a figure's data changes. Look for other exports that draw cell plots (Saved Plots, the headless report, the agent) and say for each whether it already agrees.

**Done when.** For each of the three shapes and each fold-change setting, the exported cells equal the page's cells, asserted on the values drawn; and the README says what these exports hold.

### T29 — An outline round the focused branch on Lineage

**Chosen by the user from two pictures, 2026-12-31.**

**Problem.** `_focus_rails` in `review/features/tracking/renderer.py` draws a yellow line above and one below the focused branch, `RAIL_ROWS` (0.3) or `FIELD_RAIL_ROWS` (0.4) rows away. They read as two more tracks.

**Build.** A closed outline that hugs the focused branch's strip, in *One lineage* and in *All in field*: the strip's own height plus a small gap measured in points, so it stays close whatever the figure's height or the number of rows;
it covers the branch from its first to its last frame and does not hide the end mark or the neighbouring branches. It keeps the dark casing, the `focus:<well>:<track>` id, the screen and publication inks (`_paired_focus`), and
the legend's *Focused track*, whose swatch should look like the outline. Clicking a branch, the export, and the style pass work as before. The name stays above the branch and does not touch the outline.

**Done when.** A test measures, in pixels and at two figure heights and in both views, that the outline surrounds the strip and is within a few points of it, and fails with the old rails; and pictures of both views, on both themes, and at a
phone's size are in the worker's scratch folder.

### T21 — Reconcile and close

For the coordinator, not a worker. Check each finding against the running app and the tree, not against this file:

1. Render each page and look at both tabs with nothing picked and with something picked: Tracking's six views, Bar, Line, Heat Map, Scatter, Spatial, Nanowells, Segmentation, Statistics.
2. `scripts/test.sh tests/test_every_page_renders.py -m ""`: every page on every screen, about 87 minutes.
3. The whole fast lane once, `ALLWELL_FULL_LANE=1 scripts/test.sh`.
4. Read README *The inspector* and ARCHITECTURE's inspector section from top to bottom as one text: nine rows edited them separately.
5. Settle with the user what was found on the way and is older than these rows, none of it built: in Split View with both Scatter Plot and Nanowells open, Scatter's link to a
   nanowell opens nothing and says the build has no Nanowells page (`show_nanowell` in `_plot_links.py`: a page in Split View is not in the notebook); there too, the first click on
   Distribution in the pane not in use only changes pane.
   Found while building T23, all older than it: Line Graphs raises `TypeError` (`float(None)`, `lineplot/controller.py` near line 204) for ungrouped wells whose control has no positive cells at any timepoint;
   a control with no mean at the bar's own timepoint blanks all three bar panels where Line Graphs keeps the fraction and the events; and violin, beeswarm and histogram cells take another formula than
   the bars with both axes on (`build_cell_scaling`, read and not measured).
   T23's review confirmed the first two on a plate of its own and added: titles say `first timepoint` when the control rules it out and a later one was used (on Line Graphs too); with a single replicate at the
   baseline the bars' spread includes the control's error and Line Graphs' does not; and a well with no rows at a timepoint has 0 events on the Bar tab where the export leaves it empty.
   Its second review added: a divisor that is only rounding error away from zero (a sample equal to its control at the baseline, subtracted, about 1e-15) is not refused, on bars or on Line Graphs, and
   draws a meaningless number (0.5 with a spread of 5.4e14); the place is `_apply_axis` and `_scale_pt`, for both together.
   T15's review found that in Split View (Image Browser beside Multivariate) the jump to Review CSV highlights the page in the rail and moves the inspector to Data while neither pane changes; the click
   it replaces did the same by reading, and was not run.
   `test_nanowell_page_app.py::test_group_by_and_colour_by_are_one_setting_on_the_page_and_the_plotting_band` fails now and then with and without T1 (a legend label wraps); make it steady.
   **T24's six measurements, each reproduced by its review with scripts of its own. The user approved fixing all six on 2026-12-31: T27, and T28 for Batch Export's cell plots.** They replace what is said of the same faults above.
   (1) A control with cells but none ON at the bar's timepoint, subtracted: all three bars are blank where Line Graphs keeps fraction and events. Blank each panel on its own control in `_fold_panels` and `_scale_group_bar`.
   (2) Violin, beeswarm and histogram on the page with both axes on are wrong in all eight combinations (cells' mean 0.0125 where the bar is 0.8419): `build_cell_scaling` never divides the baseline by the control at the
   baseline (*Control first*), nor the control by it (*Baseline first*). Batch Export draws raw intensities for these shapes with any fold change on, and its title does not claim otherwise.
   (3) A subtracted difference that is only rounding error is used as a divisor: treat a difference of at most 1e-12 of the larger operand as zero, in `_apply_axis`, `_subtract_pt` and `_subtract_field`. A baseline that is
   small but real, below its own error, still draws a huge value and needs a rule of its own.
   (4) Titles say `first timepoint` where a later one was used, also without a control, for a well with no ON cell at the first: `baseline_words` and `baseline_fallbacks` have the hours used and should name them. Words only.
   (5) With one replicate at the baseline, Line Graphs' spread omits the control's error at the baseline (*Control first*), which the bars include (0.2537 against 0.2772): `normalize_pts` and `_field_baseline`.
   (6) A single well with no rows at a timepoint has 0 events on the Bar tab: `n_above=0.0` in `barplot/collect.py`. Beside it, the bar CSV leaves events and fraction empty for a well that was imaged and has no ON cell, where
   the bar draws 0 (`has=item.has_mean` in `export/service.py` and `batch_export/bar_panel.py`).
   Settled: the six tests that failed on `main` or at this work's start (`test_tracking_page_app`, `test_thresh_frac_quick_edit`, `test_spatial_properties_panel`, `test_agent_field_image_app`,
   `test_nanowell_page_app` and `test_scatter_cell_popup`'s Tab order) asserted an older arrangement or one font's widths, not a fault of the application. Each was corrected and passes.
6. Delete this file in the pull request that closes the last row, and say so in its description.
