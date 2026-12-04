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
| A1 | `render_action_row(specs, binder, …) -> OverflowRow`: the specs' buttons in one shared row | todo | |
| A2 | `dialog_chrome.footer` with no primary returns an `OverflowRow`, not a plain box row | todo | |
| A3 | Multi-button `render_actions` sites laid out by hand use A1: `playground/tab_view.py` (open image / use dataset), `export/properties_view.py` (reset / save preset / export), `home/ratios/tab_view.py`, `home/tab_view.py` header actions, `preview/frame_scope_view.py` | todo | |
| A4 | The 16 functions that put two or more buttons into a `QHBoxLayout` by hand (AST scan, §4) each become an `OverflowRow` or are exempted with a reason | todo | |
| A5 | Guard: no function puts two or more buttons into one `QHBoxLayout`; exemptions are rows with reasons; a case in `tests/test_guards_bite.py` | todo | |
| A6 | ARCHITECTURE.md: the row rule names `render_action_row` and the guard | todo | |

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
| B2 | Every literal plot text size in `review/`, `analyze/`, `datasets/` reads a role | done | 242 sites in 38 files, all in `review/`, rewritten by an AST codemod keyed on the value; the 16 off-scale values moved to the role below them (5.5 and 6.5 → 6, 7.5 → 7, 8.5 → 8, 9.5 → 9), so those texts are up to 1 pt smaller. The Nanowells renderer's `ANNOTATION_PT` / `CROWDED_PT` / `FOOTER_PT` and `_rare_render._TITLE_PT` alias roles. Not converted, by decision: `nanowell/_identity_diagnostics_layout.py`'s typeset scale (its fits are measured against it) and 40-odd `*_PT` constants that are distances, not text sizes |
| B3 | Guard: no literal `fontsize` / `labelsize` in plot code, in `tests/test_hardcoded_tokens.py`, with a bite case | done | `test_no_literal_plot_text_sizes`; `test_guards_bite.py::test_plot_size_guard_*` (four shapes caught, a role and a scaled role cleared) |
| B4 | Plot text falls back to a font that has the glyph (`plot_style.plot_font_family`) | done | `plot_style.plot_font_stack`; `tests/test_plot_text_draws_every_glyph.py::test_a_label_with_a_character_the_ui_font_lacks_draws_it`, seen failing on the old code with `Glyph 9656 … missing from font(s) Inter` |
| B5 | `plot_style._fit_axis_label` measures a multi-line label line by line, and fits one that is too wide | done | `tests/test_plot_text_draws_every_glyph.py::test_a_two_line_label_is_fitted_line_by_line`, seen failing on the old code (the newline measured as a glyph) |
| B6 | ARCHITECTURE.md §8 states the plot roles | done | §8 after the Qt type sizes; the guard table row |

### C — the page tour looks inside the plots

All 73 every-page cases passed while the Heat Map's plate was a 25 px strip on
every phone, a label drew a missing-glyph box, and a figure's axes collapsed to
zero. The figure checks (`tests/_layout_checks.py`) measure text against the
canvas and each other; none measures the axes or what matplotlib warned while
drawing.

| Row | Item | State | Evidence |
|---|---|---|---|
| C1 | Check: a glyph the font could not draw, read from matplotlib's warning while the canvas draws | todo | |
| C2 | Check: constrained layout gave up ("axes sizes collapsed to zero") | todo | |
| C3 | Check: a data axes squeezed to a sliver of its canvas | todo | |
| C4 | Fix what C1–C3 find: the Heat Map on a phone first | todo | |
| C5 | Bite cases for C1–C3 in `tests/test_guards_bite.py` | todo | |

### D — widths follow the text they hold

`tests/test_hardcoded_tokens.py` refuses a literal in a size setter, and the
tree answered by naming the number: 164 module constants such as
`_ZOOM_LBL_W = 60`. A named number still does not follow the text size, and
the phone's touch scaling multiplies a fixed width that then cannot give way
(CLAUDE.md §7.10 #3). The Ratios table's column widths are a literal tuple, and
its headers are cut on a phone.

| Row | Item | State | Evidence |
|---|---|---|---|
| D1 | A helper that sizes a widget from the text it holds (`ui.metrics`), at the widget's own font | todo | |
| D2 | The Ratios table's columns are as wide as their headers | todo | |
| D3 | Constants that size a text-holding widget become D1 widths | todo | |
| D4 | Ratchet: the count of module pixel constants only moves down | todo | |

### E — hand-built inputs only move down

Panes still construct 44 `QComboBox`, 31 `QLineEdit`, 16 `QCheckBox` and 4
`QRadioButton` directly rather than through `ui.controls` specs, and nothing
holds that number.

| Row | Item | State | Evidence |
|---|---|---|---|
| E1 | Ratchet: hand-built inputs per kind, per file, only move down, with a liveness test | todo | |
| E2 | Convert the hand-built inputs whose page already has a binder and a store | todo | |
| E3 | ARCHITECTURE.md names the ratchet | todo | |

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
