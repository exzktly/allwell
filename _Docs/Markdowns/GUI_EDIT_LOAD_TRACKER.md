# GUI edit load — plan and tracker

This is a tracker in the sense of CLAUDE.md §6.1, for one body of work: making
the next theme, layout and phone-layout change to the GUI an edit in one place
rather than a sweep across every page. It is written to be handed to another
assistant session that has not seen the conversation that produced it.

The pull request that closes the last row deletes this file and says so in its
body. Counts are derived from the rows (§6); no total is typed anywhere else.

Line numbers were read on `main` at `1152756`; the tree moves, so re-find each
site by its symbol before editing.

---

## 1. Why

The last several GUI pull requests were sweeps. #1391 ("rows of buttons stay on
one line") changed 24 source files and 1,153 lines, one of its commits titled
"Twelve more action rows"; 57 of the 342 commits on `main` between 2026-11-15
and 2026-12-03 are phone, fit, clip or wrap fixes. A sweep happens whenever a
rule lives at each call site instead of in the thing the call sites share. An
audit of the tree found five such places. Each is one pull request here, and
each pull request ends with a guard, so the shared thing stays the only way.

What is already central and needs no work: push and tool buttons (no pane
constructs one), per-widget style sheets (five sites in the tree), spacing and
margins (every literal is 0), phone forms (declared where built,
`widgets.form_registry`), inline hex colours and literal size-setter arguments
(`tests/test_hardcoded_tokens.py`).

## 2. The five pull requests

Stacked, in this order; each targets the branch of the one before it, and each
body says: *this targets X rather than `main`; once X merges, retarget this to
`main` before merging it* (CLAUDE.md §6).

| PR | Branch | Subject |
|---|---|---|
| A | `claude/tender-mayer-02d1ew` | A row of buttons is one shared row |
| B | `claude/tender-mayer-02d1ew-plot-type` | Plot text sizes are roles, and plot text has a fallback font |
| C | `claude/tender-mayer-02d1ew-plot-checks` | The page tour looks inside the plots |
| D | `claude/tender-mayer-02d1ew-sizes` | Widths follow the text they hold |
| E | `claude/tender-mayer-02d1ew-inputs` | Hand-built inputs only move down |

After each: the guard family, the files covering the change, `ruff check .`,
the fast lane (the UI tests run only locally — CLAUDE.md §2), the lanes the
change reaches (`scripts/lane_needed.py`), and an adversarial review of the
pushed diff by a fresh agent; its real findings become rows here before they
are fixed.

## 3. Rows

States: `todo`, `doing`, `done` (with the test that pins it, seen failing
without the fix — CLAUDE.md §7.7 #2), `declined` (with the reason, here and at
the site).

### A — a row of buttons is one shared row

`ui.controls.build.render_actions` returns a list of buttons and every caller
lays them out itself; `ui.dialog_chrome.footer` with no primary returns a plain
`QHBoxLayout` row. So the one-line rule (`widgets.overflow_row.OverflowRow`)
reached a row only when someone converted that row by hand.

Correction to the audit that started this: it counted "25 of 30 files calling
`render_actions` without `ActionRow`/`OverflowRow`". Read per call site, most of
those calls build **one** button that goes into a form row, a header or a
dialog footer, which is right. The rows that hold several buttons in a plain
box layout are the ones listed in A3 and A4.

| Row | Item | State | Evidence |
|---|---|---|---|
| A1 | `render_action_row(specs, binder, …) -> OverflowRow`: the specs' buttons in one shared row | done | `ui/controls/build.render_action_row`; used by the A3 sites, each of which the A5 guard named on `main` |
| A2 | `dialog_chrome.footer` with no primary returns an `OverflowRow`, not a plain box row | done | `ui/dialog_chrome.footer`; non-buttons kept on the row. Covered by the existing footer tests in the fast lane |
| A3 | Multi-button `render_actions` sites laid out by hand use A1: `playground/tab_view.py` (open image / use dataset), `export/properties_view.py` (reset / save preset / export), `home/ratios/tab_view.py`, `home/tab_view.py` header actions, `preview/frame_scope_view.py` | done | The first four converted. `preview/frame_scope_view.py` adds its two buttons to the inspector page's vertical layout (`make_spec_panel`'s `lay`), one per line, so it was never a row; the guard, which reads only `QHBoxLayout`s, does not name it |
| A4 | The 16 functions that put two or more buttons into a `QHBoxLayout` by hand (AST scan, §4) each become an `OverflowRow` or are exempted with a reason | done | The guard's own scan found 18, not the §4 grep's 16: 15 converted (with A3), 3 exempt with reasons (`build_label_grid`, `SelectionFooter.__init__`, `build_pairing_window`) |
| A5 | Guard: no function puts two or more buttons into one `QHBoxLayout`; exemptions are rows with reasons; a case in `tests/test_guards_bite.py` | done | `tests/test_a_row_of_buttons_is_one_shared_row.py`; `scripts/prove_guard.sh` on `main`: AssertionError naming 15 sites, the 15 converted. Bite cases `ROW_OF_BUTTONS_*` |
| A7 | Found by the fast lane: `OverflowRow.sizeHint` left out the row's own contents margins, so the converted Playground rows (padded `0, 4, 0, 4`) drew their buttons 21 px against 25 (`test_playground_dock_fits`) | done | Fixed in `widgets/overflow_row.py`; `test_overflow_row.py::test_a_padded_row_asks_for_its_padding_on_top_of_its_buttons` fails without it (`23 == 31`) |
| A6 | ARCHITECTURE.md: the row rule names `render_action_row` and the guard | done | The `OverflowRow` row of the widget table and the `ui/controls/build.py` entry |
| A8 | Review: `dialog_chrome.footer` with no primary added every button alike, so the row emptied from its end — Close into the ⋯ first, the destructive Clear kept (Local storage, the bootstrap log, the granted-node log); on a phone, whose window adds no Close when the foot has one, the way out was inside a menu | done | The last button is kept and a destructive one leaves first; `test_overflow_row.py::test_a_foot_with_no_primary_keeps_its_way_out_and_lets_the_destructive_command_go_first` fails without it with the reviewer's own result, `['Close']` |
| A9 | Review: the guard missed an annotated assignment, `insertWidget`, `QPushButton(text=…)`, `QBoxLayout`, and the menu-button factories | done | Each is read now; four new `ROW_OF_BUTTONS_VIOLATIONS` cases fail against the old scan and pass against the new. No live site in the tree was hidden by them. Buttons made in a loop from text held in a variable stay unseen, stated in the guard's docstring |
| A10 | Review: `render_action_row` dropped a `keep` / `overflow_first` id that names no spec in silence | done | It raises `ValueError`; `test_overflow_row.py::test_render_action_row_refuses_an_id_that_is_not_in_the_row` reads "DID NOT RAISE" without it |
| A11 | Review: the Export sidebar's three buttons no longer share the panel's width | done | A row that hands some buttons to a ⋯ cannot also stretch them; they now sit at the panel's right at their own widths, Export… last and kept, as a foot row's do. A visual change, named in the PR body |
| A12 | Review: the size-hint fix (A7) also changes two rows padded before this branch — Cell Gating's radio row (`home/cell_gating/tab_view.py`, top padding) and the Preview panel's row (`preview/panel_view.py`) | done | Both now ask for their padding on top of their items instead of taking it out of the buttons' height — the same squeeze A7 fixed. The fast lane on `9cc9281`, which carries the fix, UI tests included, failed only on A7's own new test (fixed in A8's commit), none of the two pages' tests |

### B — plot text sizes are roles; plot text has a fallback font

Qt text has four sizes (`ui.theme.Typography`). Plot code wrote 241 literal
`fontsize=` / `labelsize=` / `size=` values across 38 files, ten distinct sizes
from 5.5 to 11 pt; about 110 of them (`ax.text`, `annotate`, `suptitle`, a
colour bar's `set_label`) are never touched by the style pass, so they follow
neither the Properties preferences nor the phone. The plot font is Inter alone,
which has no `▸` (U+25B8): the Scatter page's "Nanowell ▸ Cell count" drew a
missing-glyph box.

| Row | Item | State | Evidence |
|---|---|---|---|
| B1 | `ui.theme.PlotType`: the plot text roles and their sizes, one place | done | `ui/theme.py` `PlotType` (micro 6, caption 7, small 8, body 9, emph 10, title 11) and `ReportType` (12–28) for the PDF report |
| B2 | Every literal plot text size in `review/`, `analyze/`, `datasets/` reads a role | done | 242 sites in 38 files, all in `review/`, rewritten by an AST codemod keyed on the value; the 16 off-scale values moved to the role below them (5.5 and 6.5 → 6, 7.5 → 7, 8.5 → 8, 9.5 → 9), so those texts are up to 1 pt smaller. The Nanowells renderer's `ANNOTATION_PT` / `CROWDED_PT` / `FOOTER_PT` and `_rare_render._TITLE_PT` alias roles. Not converted, by decision: the measured scales — `nanowell/_identity_diagnostics_layout.py`'s typeset scale and the text-size constants each measured against a fit beside it (`renderer._EXT_*_PT`, `_ARRAY_FOOT_PT`, `_rare_render._REPORT_PT` / `_TEST_PT`, `_statistics_render.REPORT_PT` / `REPORT_MIN_PT`, `_qc_render._SUMMARY_PT` / `_NOTE_PT`, `_identity_render._FOOTER_PT`), listed in ARCHITECTURE §8. The first version of this row called the untouched constants "distances, not text sizes"; the review (B7–B11) showed several are text sizes |
| B3 | Guard: no literal `fontsize` / `labelsize` in plot code, in `tests/test_hardcoded_tokens.py`, with a bite case | done | `test_no_literal_plot_text_sizes`; `test_guards_bite.py::test_plot_size_guard_*` (four shapes caught, a role and a scaled role cleared) |
| B4 | Plot text falls back to a font that has the glyph (`plot_style.plot_font_family`) | done | `plot_style.plot_font_stack`; `tests/test_plot_text_draws_every_glyph.py::test_a_label_with_a_character_the_ui_font_lacks_draws_it`, seen failing on the old code with `Glyph 9656 … missing from font(s) Inter` |
| B5 | `plot_style._fit_axis_label` measures a multi-line label line by line, and fits one that is too wide | done | `tests/test_plot_text_draws_every_glyph.py::test_a_two_line_label_is_fitted_line_by_line`, seen failing on the old code (the newline measured as a glyph) |
| B6 | ARCHITECTURE.md §8 states the plot roles | done | §8 after the Qt type sizes; the guard table row |
| B7 | Review: Extremes' crop message fitted at 5.5 pt and drawn at `PlotType.micro` (6) after the codemod rounded the draw alone | done | Fit and draw read one `pt`. Measured before fixing: on a sweep of 90 figure widths × 4 notes the widest message reached 0.93 of its crop on the old code, because `_width_pt` errs wide, so the predicted overflow did not occur; the test pins the invariant instead. `test_nanowell_site_rows.py::test_a_crop_s_message_is_measured_at_the_size_it_is_drawn_at` fails on the old code (`drawn at 6.0 pt, measured at [5.5]`) |
| B8 | Review: the identity diagnostics' `_say` wrapped at 7.5 pt and drew at `PlotType.caption` (7) | done | Wrap and draw read one `pt`; `test_nanowell_identity_diagnostics_layout.py::test_a_panel_s_message_is_wrapped_at_the_size_it_is_drawn_at` fails on the old code (`wrapped at [7.5], drawn at 7.0`) |
| B9 | Review: the guard read three keywords only; `set_fontsize(7)`, `legend_fontsize=7` and a `fontsize=8` default were live beside converted sites | done | The guard reads `*_fontsize`, `set_fontsize(literal)` and parameter defaults; it named four live sites (the three, and `_export_scatter_figure(legend_fontsize=8)`), all converted. Three new `PLOT_SIZE_VIOLATIONS` cases fail on the old guard |
| B10 | Review: B2 and ARCHITECTURE §8 overclaimed ("a renderer never writes a number"; the untouched constants "distances") | done | Both rewritten to list the measured scales by name |
| B11 | Review: stale measurements — `focus_curve_view._NOTE_WRAP` measured at 8.5, the footnote now drawn at 8; `renderer._pack(…, 8.0)` beside a `PlotType.small` draw | done | The `_pack` call reads the role; the `_NOTE_WRAP` comment says the footnote is drawn smaller than it was measured at, so its lines end short of the room, never past it. Not tested: a comment, and a call whose value is unchanged |
| B12 | Found by the fast lane: the codemod's added `from ui import theme` took `scatter/controller.py` and `barplot/controller.py` one line over their budgets | done | Each folds a multi-line import of its own into one line; `test_monolith_budgets.py` green |

### C — the page tour looks inside the plots

All 73 every-page cases passed while the Heat Map's plate was a 25 px strip on
every phone, a label drew a missing-glyph box, and a figure's axes collapsed to
zero. The figure checks (`tests/_layout_checks.py`) measure text against the
canvas and each other; none measures the axes or what matplotlib warned while
drawing.

| Row | Item | State | Evidence |
|---|---|---|---|
| C1 | Check: a glyph the font could not draw, read from matplotlib's warning while the canvas draws | done | `tests/_layout_checks.figure_missing_glyphs`, in `CHECKS`; bites in `tests/test_the_plot_checks_bite.py` (fails when its warning text is changed) |
| C2 | Check: constrained layout gave up ("axes sizes collapsed to zero") | done | `tests/_layout_checks.figure_layout_collapsed`, in `CHECKS`; bites in `tests/test_the_plot_checks_bite.py` |
| C3 | Check: a data axes squeezed to a sliver of its canvas | done | `tests/_layout_checks.figure_axes_squeezed` (largest data axes under `AXES_SHARE_MIN` = 0.25 of the canvas's width or height, a grid judged per panel); bites in `tests/test_the_plot_checks_bite.py`, the per-panel rule included. The first form (a 0.12 width-to-height ratio) passed the Heat Map's 71 x 588 px grid at 0.121. After review: a colour bar is never a panel (tagged or not), only panels at least half the largest's size count as columns and rows, and a fixed-aspect axes is judged by the room it was given (a 2 x 24 image was a false finding); a plot beside a larger key axes is a stated blind spot |
| C4 | Fix what C1–C3 find: the Heat Map on a phone first | done | Nanowell phone-upright case: 8 Heat Map stops found at 71 x 588 px on a 406 x 754 canvas, none after. Three causes, each a margin fitted at the hidden canvas's unlaid 74 x 244 px and kept: `figure_fit.keep_labels_on_figure` only ever widened (now reversible per size); it and `margin_fit` both moved the grid, and `margin_fit` restored a home saved before the other moved it (`figure_fit` now leaves a margin-fitted figure alone and `margin_fit` takes its margins back first); and `apply_export_style_prefs` pinned the widened position as the renderer's (`_fixed_axes_position`, now taken after giving fitted margins back). Each pinned by a test seen failing without its fix: `test_every_plot_card_fits_its_words.py::test_a_margin_widened_for_a_small_figure_is_given_back_when_the_figure_grows` (0.404), `test_margin_fit.py::…_not_taken_as_home` (0.421), `::…_pins_the_renderer_s_placement…` (0.421). Adversarial review then found the reversible margin keyed on pixels, so a 300 dpi export gave margins back mid-save (two exports 1252 and 850 px wide): now keyed on inches and never given back while saving; and a margin that crept right on every restyle (pre-existing, made reachable in one more order here): given back on every style pass. Each pinned (`test_an_export_at_another_dpi_draws_the_figure_the_screen_settled`, `test_a_figure_drawn_at_another_dpi_keeps_its_fitted_margin`, `test_restyling_a_card_does_not_walk_its_margin_further_each_time`, `test_a_margin_widened_twice_is_given_back_to_where_it_started`, `test_a_figure_margin_fit_insets_is_left_to_it`); nine mutations of the fix and the checks each fail their own test. Not done here: the colour bar's numbers still draw at the phone's 18 pt tick size and take about 40 % of the figure's width |
| C5 | Bite cases for C1–C3 in `tests/test_guards_bite.py` | done | In `tests/test_the_plot_checks_bite.py` instead: `test_guards_bite.py` hands AST guards a source file, and these checks measure a drawn canvas. A defect figure and a clean one per check; each mutated check (warning text, collapse text, `AXES_SHARE_MIN` = 0, per-panel factor removed) failed exactly its own case |

### D — widths follow the text they hold

`tests/test_hardcoded_tokens.py` refuses a literal in a size setter, and the
tree answered by naming the number: 199 constants across the GUI packages
(D4's count on the base) such as
`_ZOOM_LBL_W = 60`. A named number still does not follow the text size, and
the phone's touch scaling multiplies a fixed width that then cannot give way
(CLAUDE.md §7.10 #3). The Ratios table's column widths are a literal tuple, and
its headers are cut on a phone.

| Row | Item | State | Evidence |
|---|---|---|---|
| D1 | A helper that sizes a widget from the text it holds (`ui.metrics`), at the widget's own font | done | `ui/metrics.py`: `text_width` / `chars_width` equal Qt's own size hint for a spin box, double spin box, combo box and label (margin and indent included) under the app's style sheet, to the pixel; `keep_columns_fitted` re-fits on show, font, style, rows added and headers relabelled. `tests/test_widths_follow_their_text.py`; ten mutations of the helper each fail a test |
| D2 | The Ratios table's columns are as wide as their headers | done | The tuple `(140, 130, 150, 140, 170, 110)` replaced by `keep_columns_fitted`; built through `RatioMetricsPanel` with a ratio in it, no header is cut at the desk or at a 1.7 UI scale (the tuple fails that test) After adversarial review: the ε column was 383 px (the spin box's hint and held minimum are for 1e9 at six places), now sized for the text it names, `size_cell_for(eps, "1000.000000")` (814 px for the six columns against the tuple's 840), pinned by an exact assertion in that test; and a column the user dragged was reset on every tab switch, now refit on show only when the fonts changed (`test_a_column_the_user_dragged_survives_…`) |
| D3 | Constants that size a text-holding widget become D1 widths | done | Eight constants in six files, each read at its site: the zoom readout (`"400%"`, its clamp), the Concatenate merge count (every well merged, held again when the wells are set), and the digit-sized fields of Cell Gating (8), Batch Export's plateau (8) and axis limits (7) and the Cell Browser's bounds (4); each within 4 px of the old number at the desk. Each holds its width (`hold_text_width` / `hold_chars_width`): measured again when the type changes and left alone by `phone_shell`'s fixed-width rescale. `ui.metrics` gained a push-button branch, equal to Qt's hint. After adversarial review: a width measured while phone layout was on stayed the phone's at the desk and tripled on the next switch (`test_a_width_measured_while_phone_type_is_on_…`, failing without the `phone_shell` skip or without re-measuring); a line edit at its width scrolled 1 px with the cursor at the end (the cursor's width, `test_a_line_edit_at_its_text_width_…`, failing without it); `chars_width` measured `0`, narrower than `4` in Inter (`test_a_count_of_digits_…`); the merge count was measured before its text role was set; the old 40 px merge count fails `test_the_merge_count_…` at a 1.7 scale. Not converted: grid column floors (`setColumnMinimumWidth`) and sizes with no text (pitches, bars, icons), which D4 holds at their count; `widgets/run_dashboard.py` already scales its widths with `scaled_px` and `widgets/` does not import `ui/` |
| D4 | Ratchet: the count of module pixel constants only moves down | done | `tests/test_pixel_constants_only_move_down.py`: per-file budget over every package but the Qt-free ones (191 in 95 files, from 199 on the base), and a liveness test that fails when a budget is above its file's count. After review it also counts class bodies, statements under `if` / `try` / `with`, chained assignments and tuples (25 constants its first form missed, nine of them Analyze's form-field widths in `analyze/form_chrome.py`). Bite cases in `tests/test_guards_bite.py` for each shape caught and for character counts, floats, flags and locals cleared; raising or lowering one budget by one fails the matching test |

### E — hand-built inputs only move down

Panes still construct 44 `QComboBox`, 31 `QLineEdit`, 16 `QCheckBox` and 4
`QRadioButton` directly rather than through `ui.controls` specs, and nothing
holds that number.

| Row | Item | State | Evidence |
|---|---|---|---|
| E1 | Ratchet: hand-built inputs per kind, per file, only move down, with a liveness test | done | `tests/test_hand_built_inputs_only_move_down.py`: per file under `review/`, `analyze/`, `datasets/` and per kind, constructions of six input kinds or of any class in `widgets/`, `ui/` or a pane derived from one, through an import alias too (119 in 52 files on the base by its own count, 116 in 50 here; the 44 / 31 / 16 / 4 above was a grep). Review found the first version counted class definitions and missed `SpinBox` / `ValueCombo`; it now counts calls only and derives the app's own input classes from the tree. Bite cases in `tests/test_guards_bite.py` (a call, a qualified call, a subclass constructed, an app spin box, an app combo, an alias caught; an `isinstance` and a spec cleared); raising or lowering one budget by one fails the matching test |
| E2 | Convert the hand-built inputs whose page already has a binder and a store | done | The aggregate Scatter's two hidden stat combos, a value derived from the Axes page's state parked in widgets, are `scatter.controller.scatter_agg_stats`, which the redraw and the exporter call; `tests/test_scatter_agg_stats_follow_their_axes.py` fails with the axes swapped, which every other scatter test passed; the stats are composed before the redraw's `try`, so a failure there is not swallowed as an empty plot. The aggregate export read its timepoints from `agg_tp_checks`, which nothing writes (on `main` too): it now reads the picker's `agg_tp_selections`, and `test_the_scatter_aggregate_exports_the_timepoints_its_picker_has_ticked` fails on the old read. The Nanowells page's unused `_combo` / `_select` helpers are deleted. Measured and left in the budget, each with its reason in ARCHITECTURE §8: rows a user adds (criteria, conditions), table cell editors, dialogs with no page state, and the hidden per-tab channel and metric mirrors, which `core/channel_state_controller.py` reads back (`_plot_chan_var`, `_chan_var`); removing those is a refactor of that controller, not a conversion of an input |
| E3 | ARCHITECTURE.md names the ratchet | done | §8 *The control specs* (what is counted, what stays hand-built and why, the hidden mirrors, which are not inputs a user touches) and a contracts row |

## 4. How the counts were taken

- Button rows: an AST pass over `review/`, `analyze/`, `datasets/` and
  `allwell.py`, per function: a name assigned `QHBoxLayout(...)` that receives
  `addWidget` of two or more arguments whose source mentions `btn` or `button`.
- Plot sizes: an AST pass for calls with a numeric literal `fontsize`,
  `labelsize` or `size` keyword.
- Pixel constants: `^\s*_[A-Z_]+_(W|H|WIDTH|HEIGHT|PX)\s*=\s*[0-9]+`.
- Inputs: `\bQ(ComboBox|LineEdit|CheckBox|RadioButton)\(` outside
  `isinstance` / `findChild`.

## 5. Notes

## 6. Counts

Derived from the rows above when this file is read; not typed.
