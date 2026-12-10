# Small-screen fit tracker

A live tracker for the layout defects found on a small landscape tablet in phone layout. It follows CLAUDE.md §6.1:
one row per finding, the row updated in the same commit as its fix, counts derived from the rows, and this file
deleted by the pull request that closes its last row.

## Where the findings came from

A user photographed Analyze ▸ Progress on a Windows tablet in phone layout: the run dashboard's counts and plate were
drawn underneath its colour key. The photo was reproduced in the page-render harness at 1280 × 720 (and 1280 × 660),
where `tests/_layout_checks.check_window` reported nothing. A new check — a widget laid out smaller than the minimum
its layout promised it — was then run over every page of the page tour, for the `mini`, `nanowell` and `images`
datasets, in phone layout at 1280 × 720, and over Nanowells ▸ Distribution with a nanowell selected, in phone layout
and at the desk. Measured on `main` at `e9f39f1`.

Every finding is a hypothesis about the tree at `e9f39f1`. Each row is reproduced before it is fixed, and a row that
turns out not to be a defect is `declined` with the reason written here and at the site.

## States

`open` (not started), `doing`, `done` (fixed, with a test that fails without the fix), `declined` (not a defect, with
the reason). The counts are derived from the rows: run
`grep -cE '^\| F[0-9]+ .*\| (open|doing|done|declined) \|' _Docs/Markdowns/SMALL_SCREEN_FIT_TRACKER.md` per state.

## Findings

| Row | Finding | Measured | State | Resolution |
|---|---|---|---|---|
| F1 | A 16:9 tablet is sized as a phone: `phone_layout.phone_unit` takes every screen's short side as 390 pt, so a 720 px short side makes a point 1.85 px, a touch target 101 px and a plot row 406 px | 1280 × 720: Analyze needs 634 px of height, has 543 | done | `core.phone_layout.reference_width_pt`: a screen of neither a phone's shape (`PHONE_SHAPE_MIN_ASPECT`, 1.85) nor a foldable's is taken as a tablet 768 pt across (`TABLET_REFERENCE_WIDTH_PT`), so 1280 × 720 draws a point as 1 px. Re-rendered: Progress fits with no finding, and the sideways sheet is 390 px of 1280. `tests/test_phone_layout.py::test_a_screen_of_no_phone_s_shape_is_sized_as_a_tablet` fails on the old reference (1.85 for 1280 × 720). Cost: a 16:9 phone over RealVNC (iPhone SE) now reads as a tablet |
| F2 | A hidden page's minimum height holds every page: the centre `NamedPageStack` (and the panes' stacks above it) take the largest minimum of all their pages, so once Spatial is built (a plot card pinned to 711 px) the window needs 888 px everywhere | 1280 × 720: `AppRoot` least height 590 before Spatial, 888 after, on 60+ stops | done | `widgets.page_stack.LeastOfCurrentPageStack`: a stack whose least size is its current page's. `NamedPageStack` (Review's centre and Plotting stacks, Datasets' tools, Scatter's pages) is one, and the shell's pane stack (`review/core/app_shell_view.py`, `ShellPage`) is built as one. Measured: leaving Spatial at 1280 × 720 now takes the window's least height from 644 px back to 369 px (888 px, and stuck, before). `tests/test_a_hidden_page_holds_no_page_up.py`: three of its four tests fail with the override disabled |
| F3 | Spatial's plot card is not in a scroll area, so its canvas's phone-layout floor (2 rows) reaches the page's minimum instead of scrolling | canvas 812 px, card pinned 711 px | done | Spatial's card is in a `QScrollArea` (`_sp_scroll_canvas`), as Line Graphs' and Bar Plots' are. `tests/test_spatial_rows_keep_their_height.py::test_a_window_shorter_than_the_rows_scrolls_them_and_lays_nothing_out_under_its_least` fails without it (the page's least height 2,212 px against the rows' 2,130) |
| F4 | The inspector's `_FillBox` gives a lent widget the box's height even when that is below the widget's minimum, so Nanowells' site detail (series figure 1,624 px, crops figure 406 px) is drawn into 506 px: the series shows its title only and the crops controls lie under the crops card | `_FillBox` 674 × 506 against a least 462 × 2,423 | done | `widgets.inspector._FillBox.event` passes its widget's layout request up, so a least height that grows after the loan (the site detail's figures pin their rows once drawn) reaches the slot and the tab scrolls. Re-rendered at 1280 × 720: the detail draws its four series panels and its crops in full, no finding. `tests/test_inspector.py::test_a_filled_tab_scrolls_when_its_widget_s_least_height_grows_past_the_tab` times out waiting for the scroll range without it |
| F5 | Analyze ▸ Progress overlaps when the page is shorter than its least: the fit stops at the plate's floor and Qt then lays the rest out below their minimums | 1280 × 720: column 442 px against 533 | done | In phone layout the run column sits in a scroll area (`analyze/phone_view.AnalyzePhoneView._wrap_column`, held at the viewport's height by `_ColumnBox`, which asks for a refit when the column's least size changes); the fit measures the viewport, so the page scrolls only when even the plate's floor does not fit. The floor is never under the plate's own least width (`_narrowest`), which had laid its grid out under 12 px wells. Also found by the new check: the same overlap on the phone held sideways (936 × 432), an existing every-page screen. Re-rendered at 432 × 936, 936 × 432, 1280 × 600, 1280 × 720 and 1335 × 939: no finding. `tests/test_analyze_phone_view.py::test_progress_shorter_than_its_floor_scrolls_rather_than_overlapping` fails on the old code (the splitter laid out 197 px tall against its 331); `test_progress_on_a_short_screen_fits_the_page_without_scrolling` now asserts no scroll bar is shown when the page fits, rather than no scroll area at all, which was stricter than the report it guards |
| F6 | Progress's colour key wraps to two lines although the card has the width for one: the stacked dashboard is capped at 812 px | key 68 px tall | open | |
| F7 | Progress's header row (Run, Clear, Show log) is a touch row tall although its links are text | 101 px | done | F1 took the touch floor on a 1280 × 720 screen from 101 px to 44, which is the row's height now. The rest was an empty row above the status: `PlateProgress`'s ETA label was shown with no text, so an idle dashboard spent its first line on nothing. It is hidden until it has text (`PlateProgress.set_eta`), and every dashboard clears it through `set_eta("")` rather than `setText` (`widgets/run_dashboard.py`, the six Datasets dashboards). `tests/test_run_dashboard.py::test_an_idle_phone_dashboard_spends_no_row_on_an_empty_header` fails 27 == 8 with the fix stashed. |
| F8 | The sideways Controls / Detail sheet is as wide as an upright phone (720 px of 1280), covering most of the plot | 720 px | open | |
| F9 | The phone strip's row is laid out under its least height | `OverflowRow` 82 px against 104 | open | |
| F10 | An icon button in every Controls sheet is under the touch floor | 78 px against 81 | open | |
| F11 | Home ▸ Cell Gating: two fields clipped at 1280 × 720 in phone layout | `field` × 2 | open | |
| F12 | Desk layout at 1280 × 720: the nanowell site detail's crops caption overlaps its "no crop" labels, and the series figure's y labels are clipped | Distribution, A01 · 1,0 selected | open | |
| F13 | Desk layout needs 1,426 px of width, more than a 1280 px screen has (inferred: offscreen Qt does not enforce a window's minimum) | `AppRoot` least width 1,426 | open | |
| F14 | No check measures a widget laid out under its least size, so none of the above was ever reported | `check_window` empty at 1280 × 660 | done | `tests/_layout_checks.laid_out_under_least`, in `CHECKS`: one finding per squeezed branch at its outermost widget, naming the deepest squeezed widgets inside it; a widget capped by its own maximum or with an `Ignored` policy is not judged. `tests/test_guards_bite.py::test_under_least_check_*`: the catching case fails with the check disabled |
| F15 | The every-page render test has no landscape tablet screen | `tests/_screens.SCREENS` | done | `tests/_screens.TABLET_SIDEWAYS` (1280 × 720) as `phone-tablet-sideways` in `SCREENS`, so the every-page render test runs it |
| F16 | No fast test holds that building one page leaves another page's least size alone | — | done | `tests/test_a_hidden_page_holds_no_page_up.py`, in the fast lane: a stack's and a window's least height follow the current page, and the shell's pane stack is built as a `LeastOfCurrentPageStack` |
