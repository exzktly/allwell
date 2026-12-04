# UX review tracker

A live tracker for the findings of a UX review of every page, at the desk and on a phone held upright. It follows
CLAUDE.md §6.1: one row per finding, the row updated in the same commit as its fix, counts derived from the rows, and
this file deleted by the pull request that closes its last row.

## Where the findings came from

The every-page render test (`tests/test_every_page_renders.py`) was run on `main` at `3aaf24d` with
`ALLWELL_PAGE_SHOTS` set, for three datasets (mini, nanowell, images) at the desk (1640 × 980) and on a phone held
upright (432 × 936). Two reviewers read the screenshots independently, one per screen. The first items of each were
checked against the screenshots before this tracker was written: U1, U2, U3, U5 (the QC Triage header), U6, U7 and the
Statistics report in U4.

Every finding is a hypothesis about the tree at `3aaf24d`, from a picture of synthetic data. Each row is reproduced
before it is fixed, and a row that turns out not to be a defect is `declined` with the reason written here and at the
site.

## States

`open` (not started), `doing`, `done` (fixed, with a test that fails without the fix), `declined` (not a defect, with
the reason). The counts are derived from the rows: run
`grep -cE '^\| U[0-9]+ .*\| (open|doing|done|declined) \|' _Docs/Markdowns/UX_REVIEW_TRACKER.md` per state.

## Pull requests

| PR | Branch | Rows | Theme |
|---|---|---|---|
| 1 | `claude/tender-mayer-02d1ew` | U1–U3, U6, U12 | What a figure claims is what was measured |
| 2 | `claude/tender-mayer-02d1ew-ux-fit` | U4, U5, U7, U8 | Text that fits and can be read |
| 3 | `claude/tender-mayer-02d1ew-ux-consistency` | U9–U11 | One name, one primary action, one empty state |
| 4 | `claude/tender-mayer-02d1ew-ux-phone` | U13–U19 | Phone sheets and touch targets |
| 5 | `claude/tender-mayer-02d1ew-ux-chrome` | U20–U24 | Margins, switchers and density |

## Findings

| Row | Finding | Screen | Evidence (screenshot) | State | Resolution |
|---|---|---|---|---|---|
| U1 | A figure with no value for a well draws it as a dashed line at 0.00 on a ±0.05 axis, which reads as measured zero; the fraction panel shows only tiny "n/a" marks | both | done | Reproduced: a dataset with no cell above the ON threshold has an undefined mean in every well, so each bar was the dashed placeholder and the axis autoscaled to ±0.05 around them. `barplot/_annotations.say_panel_has_no_value` now removes such a panel's value ticks and names why it is empty, citing the threshold when every fraction is a measured 0. The fraction panel's "n/a" marks are correct (a measured 0 with an undefined spread) and stay. `tests/test_an_empty_bar_panel_says_so.py`: two of its three tests fail with the call removed |
| U2 | The Overview plate fills each well with its palette colour while the legend beside it gives those colours QC meanings (A01 blue = "Images, no measurements", with every count 0 and "Not checked" 4) | desk | done | Reproduced in pixels: three selected unchecked wells drew `#519df0`, orange and teal, against `#232e50` for an unselected one. Home's plate spends its fill on state but had not turned on the selection rim that Variables, OME import and the converters use, so selection lit each well in its palette colour. `plate_panel.build_home_plate` turns it on; `test_home_plate_render.py::test_a_selected_well_keeps_the_colour_of_its_state` fails without it. Declined in part: the review's note that the rail plate also draws selection in the well's own colour is by design there, because that colour is the well's ink in every plot |
| U3 | A missing completeness record is reported five times on Overview (top right, banner with "Check it now", plate caption, Coverage tile, Health with "Check this dataset now") | both | done | Reproduced from the code: the masthead, the plate caption, the Wells and Coverage tiles' sub-lines and Health's row each wrote `collect.record_reason`, and Health's quiet *Check this dataset now* sat beside the notice's *Check it now*. The notice keeps the sentence and the button; the masthead and caption say nothing of it, the tiles keep the reason as their dash's tooltip, Health's row reads "not checked", and Health's button shows only once a record exists. `test_home_collect.py::test_the_reason_is_on_screen_once_in_the_notice_not_under_every_dash` and `test_home_page.py::test_a_dataset_with_no_record_says_so_on_the_page` (which fails with the button left visible) hold it; the manual's Home section says where the message is |
| U4 | Plot text on the nanowell pages is far below legible size: the Statistics report (~10 px grey monospace), Extremes' crop placeholders (grey on white tiles), captions on Array / Position / Trajectories, facet ticks on Distribution, QC's row labels | both | `nanowell_phone-upright_Nanowells-Statistics.png`, `nanowell_desk_Nanowells-Extremes.png` | open | |
| U5 | Text is cut off: property combos ("Mean Intens", "GFP Mean Ir"), QC Triage's header ("oble") and cells ("No …"), Ratios ("Numerator chan…"), Saved Cells' fields, Pipeline Info ("Filename sche…"), Cell Gating's bounds ("not…"), Sample Map's tab ("Import…"), Response Curves' hint, the placeholders on the CZI / ND2 / OME-TIFF pages; on a phone QC Triage and Ratios scroll sideways | both | `mini_desk_Plotting-Bar-Plots.png`, `mini_phone-upright_Home-QC-Triage.png`, `mini_phone-upright_Home-Ratios.png` | open | |
| U6 | Nanowell pages show the pipeline's timepoint tokens ("A01 · t_c", "at t_a · 5 h", column headers t_c / t_a) beside combos that say "0 h" / "5 h" | both | done | Part right. Statistics' "at t_a · 5 h", Distribution's and Rare's are the existing convention (`summary_compute.timepoint_phrase`: the label with its hours, so the label is still findable in the files), and Trajectories' "Timepoints: 0 h t_c · 5 h t_a" is the key that maps one to the other: both declined. The defect was the sites printing the label alone. Fixed: the Array title and its nothing-to-draw sentence (`ArrayScene.when`), Position's heading, the pop-out crop grid's panel titles (`render_crop_grid(tp_names=…)`) — all now `t_a · 5 h` — and QC's column headers, which are narrow and so take the control's own name `5 h` (`timepoint_short`, from `QcMatrix.times_h`). `tests/test_nanowell_timepoints_are_named_by_their_hours.py` (Array through `draw_array`; QC fails on `['t_c', 't_a']` with the naming removed), and seven assertions in `test_nanowell_page_views_ui.py` / `test_nanowell_popout_grid.py` that pinned the old labels through the real page now pin the new ones. Left: diagnostic notes that name the grid record's own key ("no montage for A01 at t_c"), which is the name in the file they point at |
| U7 | The Heat Map on a phone draws four filled cells in an empty 8 × 12 grid, numbers its rows 1–8 rather than A–H, and runs its column ticks together | phone | `mini_phone-upright_Plotting-Heat-Map.png` | open | |
| U8 | Plot fit: Distribution's legend covers bars; Line Graphs' Fraction legend sits on the data; Scatter's log axes show one tick each ("100"); Spatial's panels are ~150 px tall on a phone with "x (px)" touching the next title; Bar Plots' third subplot title is cut at the bottom | both | `mini_desk_Plotting-Distribution.png`, `mini_phone-upright_Plotting-Scatter-Plot.png`, `mini_phone-upright_Spatial.png` | open | |
| U9 | The run action is not consistently primary: nine Datasets tools use a grey Run button indistinguishable from "Add to queue"; Validate orders "Add to queue \| Apply repairs \| Check", the first step last | desk | `mini_desk_datasets-Validate-Repair.png`, `mini_desk_datasets-Concatenate-Datasets.png` | open | |
| U10 | The same thing has different names: Plotting's Bar Plots / Line Graphs against Batch Export's Bar / Line (in another order); "GFP" against "gfp"; timepoints as "0 h", "0", "0h", "0.0"; "Color & split" beside "Colours"; the rail's "Saved Cells" against the title "Saved cell sets" | both | `mini_desk_Batch-Export-Line.png`, `mini_desk_Saved-Cells.png` | open | |
| U11 | Empty states are inconsistent and some are wrong: Identity and QC tell a scientist to run a `python -m` command, and Identity repeats a clause; Faceting asks for a feature when Value is set; smFISH says its message twice; Playground shows a blank canvas; Response Curves names a row "X" that Controls calls "Curves"; three visual styles | both | `nanowell_desk_Nanowells-Identity.png`, `mini_desk_Multivariate-Faceting.png`, `mini_desk_smFISH.png` | open | |
| U12 | A page contradicts itself: Cell Gating ticks "Exclude cells touching the image border" beside a note that nothing can be excluded; Image Table's rail says "No wells selected" beside a table built for A01; nanowell Overview says Timepoints "not recorded" while the rail says 2; a fresh Analyze form defaults segmentation to NIR and warns about it | desk | `mini_desk_Home-Cell-Gating.png`, `images_desk_Image-Browser-Image-Table.png`, `mini_desk_analyze-form.png` | open | |
| U13 | The phone's Appearance sheet scrolls inside the sheet's own scroll, its footer leaving ~580 px; accordion rows ~36 px tall; their titles outrank the section headers; "N settings not offered" is shown with no way to see which | phone | `mini_phone-upright_Plotting-Bar-Plots-Appearance__FULL.png`, `nanowell_phone-upright_Nanowells-Extremes-Appearance__FULL.png` | open | |
| U14 | Actions sit in the Appearance sheet rather than Controls (Spatial's "Recompute", smFISH's "This frame CDF") | phone | `mini_phone-upright_Spatial-Appearance__FULL.png` | open | |
| U15 | Labels sit beside some fields and above others in one sheet; Faceting's Value combo ~110 px; Zip Loose Folder keeps an empty label column; Convert OME-TIFF stacks "1", "×", "1" | phone | `nanowell_phone-upright_Nanowells-Array-Controls__FULL.png`, `mini_phone-upright_datasets-Convert-OME-TIFF.png` | open | |
| U16 | Touch targets of 12–32 px: spin box arrows, Segmentation's zoom −/+, Datasets' folder buttons, Statistics' pencil / × icons, Saved Plots' ↑ / ↓, feature checkboxes, swatches, a ~50 px slider | phone | `mini_phone-upright_datasets-Watch-Folder.png`, `mini_phone-upright_Image-Browser-Segmentation.png` | open | |
| U17 | Image Table's Controls sheet is a desk builder in a 2,961 px scroll: the zoom buttons stack, the threshold value sits on its field's edge, the layout is built by dragging chips | phone | `mini_phone-upright_Image-Browser-Image-Table-Controls__FULL.png` | open | |
| U18 | The page picker for Saved Cells, Saved Plots, Spatial and Statistics has no ▾ and grey text, so looks disabled; Analyze has no ≡; the "<" has no label; Nanowells squeezes a fifth "⋯" into the bottom bar | phone | `mini_phone-upright_Saved-Cells.png`, `mini_phone-upright_analyze-Settings.png` | open | |
| U19 | Marks clipped at a nanowell canvas's right edge at mid-height (a half circle, a red mark) | phone | `nanowell_phone-upright_Nanowells-Statistics.png`, `…-Array.png` | open | |
| U20 | Margins drift: rail text at x = 0 on Segmentation and Image Table; the rail 320 px on Home and Image Browser but 310 px elsewhere; content from x = 348, 360 or 372; an empty 25 px tab band on six pages; Datasets pages capped at ~720 px | desk | `mini_desk_Image-Browser-Segmentation.png`, `mini_desk_Home-QC-Triage.png` | open | |
| U21 | The panel switcher moves: a sidebar on Plotting, an inline strip on Multivariate, Spatial and Nanowells; "Share ▾" a menu in some places and a grey tab in others | desk | `mini_desk_Multivariate-Clustering.png`, `mini_desk_smFISH.png` | open | |
| U22 | Controls far from what they belong to: Sample Map's "Apply quick replicates" ~500 px from its fields; Batch Export's timepoint checkboxes ~750 px from their labels; OME-TIFF's fields at x = 936 where CZI and ND2 put them at 496 | desk | `mini_desk_Home-Sample-Map.png`, `mini_desk_datasets-Convert-OME-TIFF.png` | open | |
| U23 | Image Table's builder fills the viewport; the result starts at y ≈ 780 | desk | `images_desk_Image-Browser-Image-Table.png` | open | |
| U24 | Density: "Plots draw one member per selected well." wraps into a narrow column on every plot page; Datasets pages open with 8–11 lines of prose; Saved Plots shows a white thumbnail on the dark theme | both | `mini_phone-upright_datasets-Automation.png`, `mini_desk_Saved-Plots.png` | open | |
