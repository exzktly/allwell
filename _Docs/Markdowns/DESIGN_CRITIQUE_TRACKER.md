# Design critique tracker

A live tracker for the high-confidence findings of an app-wide visual design critique. Where comparable software
already handles a finding better, the row names it. The tracker follows CLAUDE.md §6.1: one row per finding, each row
updated in the same commit as its fix, counts derived from the rows, and this file deleted by the pull request that
closes its last row.

## Where the findings came from

The every-page render harness (`tests/_page_render_case.py`) was run at `230738e` with `ALLWELL_PAGE_SHOTS` set. It
covered the images, nanowell and tracked datasets at the desk (1640 × 980), and the mini dataset at the desk and on a
phone held upright (432 × 936). The shots were read against the design language (ARCHITECTURE.md, "The design
language"), and then against the vendors' documentation for MetaXpress, IN Carta, CellProfiler Analyst, napari,
QuPath, GraphPad Prism 10, FlowJo 10 and Spotfire. None of those applications was run, and none of their
screenshots was seen. Where the *Peer* column says "no peer source", the row rests on the screenshot and on
All-Well's own design language alone.

**High confidence** means two things: the defect was seen in a screenshot, and it is either a measured fact (a
contrast ratio, a size) or a contradiction of a rule the design language states. Findings that were inferred, or that
an earlier tracker already decided, are listed under *Considered and not tracked*, each with its reason. Every row is
a hypothesis about the tree at `230738e`, and is reproduced before it is fixed (§6.1).

To regenerate the evidence, run:

```bash
env QT_QPA_PLATFORM=offscreen ALLWELL_DESKTOP=1 ALLWELL_PAGE_SHOTS=<dir> PYTHONPATH=$PWD \
    python -m tests._page_render_case <images|nanowell|tracked|mini> <desk|phone-upright> <dir>/out.json
```

## States

| State | Meaning |
|---|---|
| `open` | not started |
| `decide` | waiting on a decision from the user, which is written into the row once made |
| `doing` | in progress |
| `done` | fixed, with a test that fails without the fix |
| `declined` | not a defect, with the reason |

The counts are derived from the rows. Run
`grep -cE '^\| P[0-9]+ .*\| (open|decide|doing|done|declined) \|' _Docs/Markdowns/DESIGN_CRITIQUE_TRACKER.md` once for
each state.

## Findings

### Figures and image controls

| Row | Finding | Peer | Evidence | State | Resolution |
|---|---|---|---|---|---|
| P1 | **On screen, a figure's text runs from about 7 pt to 18 pt in one panel.** In Screen mode the style pass applies the export's sizes: 18 pt for the title, the axis labels and the ticks (`review/core/plot_style.py::DEFAULT_EXPORT_STYLE_PREFS`). Every other text in the figure keeps its `ui/theme.py::PlotType` size, 6–9 pt for notes, "n = …" counts, colour-bar labels and footers. The Nanowells figures use small, uniform type, so the app draws two figure styles. | FlowJo's Layout Editor shows the figure as the page it exports, so its text keeps its exported proportions. Prism does the same (from general knowledge, not from a source). | `images_desk_Plotting-Bar-Plots.png`, `tracked_desk_Tracking-Traces.png`, `tracked_desk_Tracking-Lineage.png`; compare `nanowell_desk_Nanowells-Distribution.png` | done | The user chose (a), **a screen type scale**: in Screen mode the style pass maps the title, axis labels and ticks onto `PlotType` steps, and Publication mode keeps the Properties sizes. The page preview was not chosen. Done when a Screen-mode bar plot's largest-to-smallest text ratio is within a stated bound, and that test fails on `230738e`. Implemented: `review/core/plot_style.SCREEN_TYPE_SHARE` (0.62, the Nanowells page's own share); the style pass records both sets of sizes on the axes (`widgets.plot_card.MODE_TYPE_ATTR`) and `PlotCard.setPlotTheme` moves between them (`follow_theme_type`), since a capture switches theme with no redraw. `tests/test_screen_figures_draw_type_at_the_screen_share.py`: making Screen use the publication sizes fails two of its tests, and removing the switch's resize fails two others. `tests/test_saved_cells_on_scatter.py`'s long-title test asserted the old size implicitly (its title broke onto two lines only at 18 pt); its set name is now long enough to need the break at the screen size, and it asserts the title was not shrunk. |
| P2 | Figure titles and axis labels are in Title Case ("Fraction of Cells Above Threshold", "Events above threshold (N)" next to it), against rule 7's sentence case. The sentence-case guard read widget literals only. | No peer source | `images_desk_Plotting-Bar-Plots.png` | done | Measured by scanning every `set_title` / `set_xlabel` / `set_ylabel` / `suptitle` literal and every `*_title` helper's returns: seven sites, all fixed — `metric_labels.fraction_title`, Cell Gating's three axis texts and two more "Cumulative probability" labels, and smFISH's. The metric names inside composed titles ("DAPI Mean Intensity") are left as they are: they are the Property list's own item names, shown identically in the band's combo, so changing them is a rename of the metric labels, not of a figure's text. `tests/test_labels_are_sentence_case.py` now reads figure text and title helpers; reverting `fraction_title` and smFISH's label made it name exactly those two files (2 of 2), and `tests/test_guards_bite.py` gained `sentence_case_figure_text` and `sentence_case_title_helper`. |
| P3 | **Display ranges are typed into min/max text fields.** Image Table's LUT and Tracking's Detail brightness each give a channel's range as two text fields and an *Auto* button, and other image surfaces hold their own copies (Playground, Cell Browser, Scatter's cell viewer, smFISH, Segmentation's Brightness), to be enumerated when this row starts. The repository has no range slider; `widgets/styled_slider.py` has one handle. | napari's contrast limits are a two-handled slider, with numeric entry on right-click and auto-contrast that runs once or continuously. IN Carta puts a min/max slider beside its heat map. | `images_desk_Image-Browser-Image-Table.png`, `tracked_desk_Tracking-Traces.png` | done | **Image Table: done** — `widgets/range_slider.py` (two handles, snaps to a power of ten, keys and Tab between handles) sits between the LUT row's min and max fields (`image_table/_lut_slider.py`); the track spans the channel's data from the Generate's pooling pass (`data_range_by_channel`, now measured for set ranges too); pinned by `tests/test_image_table_lut_range_slider.py`, mutation-proven twice. The number fields stay, as napari keeps numeric entry beside its slider. **Tracking's Detail brightness: done** — a slider above the min and max fields spans the track's pixels (`film_compute.track_extent`) and redraws every frame as it is dragged; pinned by `tests/test_tracking_viewer.py::test_dragging_the_brightness_slider_redraws_the_track_with_the_dragged_range`, which fails with the slider disconnected. **Scatter's cell viewer: done** — the slider between Brightness min and max spans the crop's pixels; a drag previews and shares nothing, letting go shares the channel's window as typing does; pinned by `tests/test_scatter_cell_popup.py::test_dragging_the_brightness_slider_previews_and_letting_go_shares_it`, which fails with either signal disconnected (its first version passed with the slider 9 px wide and unmoved, caught by asserting the handle moved). **Cell Browser, Segmentation's Brightness and the Nanowells display range: done**, through the one `widgets/range_page.RangePage` they share, which gained the slider under its fields once its caller gives an extent (the page of cells' pixels measured on the loader's thread; the image on screen; the crops read so far); pinned by `tests/test_range_page.py`, `tests/test_cell_browser_lut_editor.py`, `tests/test_review_image_lut.py` and `tests/test_nanowell_display_range.py`, each mutation-proven (Segmentation's extent is set in two places, on opening and on each refresh, and fails only with both removed). **Playground and smFISH: done** — a slider under each LUT min / max spans the frame on screen, synced by every redraw's exit (`playground.controller._set_frame_status`, `smfish.tab_view._smfish_redraw`), and letting go writes both limits with one redraw; pinned by `tests/test_playground_controls_are_specs.py` and `tests/test_smfish_controls_are_specs.py`, each mutation-proven. All eight sites the row named now have a slider. **The done criterion was revised, not met as written:** the number fields stayed beside each slider (as napari and IN Carta keep numeric entry), so "no min/max pair outside the widget" no longer describes the goal, and no guard was written — no syntactic signature tells an image display range from the plot axis limits and colour scales (Batch Export axes, Heatmap vmin/vmax, the CDF x-range) that are not in this row's scope. Each site is instead held by a test through its real builder that drags a handle and reads what was drawn or stored. Plan: Build one `widgets/range_slider.py` with no app knowledge, replace every display-range pair with it, and keep each site's saved keys. Done when a guard finds no min/max pair outside the widget (proven with `scripts/prove_guard.sh`), and a test drags a handle on the real Image Table page and sees the display range change. |
| P4 | Image Table uses text characters as icons (⣿ drag handles, ⧉ *Overlay*, ∥ *corr*), against rule 7's "icons from the drawn set, never a text glyph". | No peer source | `images_desk_Image-Browser-Image-Table.png` | done | Measured first: the *corr* button's mark is the drawn sliders icon, not a ∥, so that third of the finding was wrong. The drag grip is now the drawn `grip-vertical` icon (`widgets/icons.py`), *Overlay* has no ⧉, and the Build line says `overlay [GFP,RFP]`. `tests/test_labels_are_sentence_case.py` counts ⣿ and ⧉ as glyphs; proving it on the old file named one site of two, because a lone sign in a `QLabel` was exempted as text (for a × between fields), so the exemption no longer covers a character of `GLYPHS`, after which it names both. `tests/test_guards_bite.py::sentence_case_lone_glyph_label` holds that evasion. The Build line's `⧉[` was built by `parts.append` and is out of the guard's reach; it was fixed by hand. |
| P5 | Image Table nests boxes four deep (card ▸ Rows panel ▸ row ▸ *corr* button), against rule 5's "a card has a hairline; nothing else draws a box". | No peer source | `images_desk_Image-Browser-Image-Table.png` | open | Remove the inner frames: rows become list rows divided by hairlines inside the card. Add a page-tour check that counts framed ancestors of a visible control and allows at most one card. |
| P6 | Image Table's *Table / Movie* is a full-width segmented control, and directly under it sits a *Table ▾* pop-up holding the same word. | No peer source | `images_desk_Image-Browser-Image-Table.png` | open | Reproduce what each control does. Merge them or rename one, so that one word means one thing on the page. |

### Plates and selection

| Row | Finding | Peer | Evidence | State | Resolution |
|---|---|---|---|---|---|
| P7 | Statistics and Batch Export each show the rail plate (the selection) beside an in-page plate (group assignment) of the same size and shape, with nothing to say which one drives what. | Spotfire keeps *marking* and *filtering* as two named mechanisms. IN Carta links its chart, table and image viewer through one selection. | `images_desk_Statistics.png`, `images_desk_Batch-Export-Bar-Plots.png` | open | The user chose to **hide the rail plate** on pages whose own plate assigns groups (Statistics and Batch Export, plus any other page found with one). The done test builds each page and asserts that the rail plate is hidden there and shown on the others. |
| P8 | **At idle, the Analyze run plate draws all 96 wells dark blue, which matches no legend entry.** The legend has Pending in grey and Processed in blue, so an idle plate reads as nearly processed. | MetaXpress and IN Carta both draw plate states from a stated colour scheme (documented); nothing more specific was found. | `mini_desk_analyze-form.png` | done | Cause: `WellPlateSelector._paint_well` tinted every enabled, uncoloured well with the accent (the *can be picked* cue), and the run plate enables all 96 so each can carry a state. A report-only plate (`set_report_only`, set by `apply_plate_geometry(role="status")`: run dashboard, plate progress, Analyze's phone view, the converter dashboard while it reports) now paints an idle well as the neutral empty-well recess, measured (27, 29, 33) against the old (30, 56, 82); a plate wells can be picked from keeps the tint. Pinned by `tests/test_a_read_out_plate_leaves_an_idle_well_neutral.py` (UI lane), which fails with the old paint as `assert (82 - 30) < 12`. |

### The design language's own rules

| Row | Finding | Peer | Evidence | State | Resolution |
|---|---|---|---|---|---|
| P9 | "not set" and "not recorded" are drawn in the disabled ink, which is 4.0 : 1 on a card (ARCHITECTURE's grey palette figures). That is below the 4.5 : 1 that 12–13 px text needs, for information the reader must read. Home ▸ Overview is full of it. | No peer source; WCAG 1.4.3 | `images_desk_Home-Overview.png` | open | `NOT_SET` draws in the secondary ink, and the disabled ink stays for disabled controls. Update the rule in ARCHITECTURE and `tests/test_unset_reads_not_set.py`. |
| P10 | The resting button edge is 2.6 : 1 (ARCHITECTURE's grey figures), below the 3 : 1 non-text minimum, and it is the only thing that marks a secondary button as a button. Quiet text buttons have no edge at all and read as labels (*Reload*, *Clear all*, *Sync from app*, *Copy from a run…*, *Clear completed*). | No peer source; WCAG 1.4.11 | `images_desk_Home-Overview.png`, `images_desk_Batch-Export-Bar-Plots.png`, `mini_desk_datasets-Automation.png` | open | Raise `button_edge` to at least 3 : 1 in both palettes. Give quiet buttons the accent ink. Add both to `tests/test_theme_contrast.py`. |
| P11 | **The accent has two jobs.** Switches that are on are filled with the same accent as the page's one primary button, so on Image Table *Generate* sits beside three accent switches, and Nanowells has *Rim focus*. Rule 3 makes the accent mean "actionable or selected", and rule 4 depends on it meaning one thing. | No peer source | `images_desk_Image-Browser-Image-Table.png`, `nanowell_desk_Nanowells-Distribution.png` | open | An on switch draws in the selected fill, and accent fill is for the primary button only. Rule 3 is reworded to match. The test renders an on switch and asserts its fill is not the accent. |
| P12 | Band chips carry their state in their labels (*Statistics: SEM · per well ›*, *ON threshold: 0 ›*, *Timepoints: all 1*, *Features: None ›*). That breaks two of the language's own rules: no button carries its state in its label, and every band control has its label above it. *Timepoints* also has no chevron where the others do. | Ribbons in FlowJo and Prism overflow into menus (an inference, not sourced) | `images_desk_Plotting-Bar-Plots.png`, `images_desk_Multivariate-Correlation.png` | open | Specify a *summary disclosure* in the design language (label above, current value inside, chevron) and build every band chip through it. Extend `tests/test_no_state_in_a_button_label.py` to the "Name: value" pattern. |
| P13 | Views are drawn as segmented controls, against "views of a page are tabs, never a segmented control": Sample Map's Replicates / Variables / Well Labels, and the title bar's Review / Analyze / Datasets. | No peer source | `images_desk_Home-Sample-Map.png` | open | Sample Map becomes tabs. The user chose to keep the title bar's switch and **record it as a stated exception**, with its reason: it switches between whole panes, not between views of one page. |
| P14 | The inspector's view group puts a command (*Share ▾*) among its views (Data · Appearance · Detail). A disabled view (*Detail*) looks the same as an unselected one (*Data*). | Prism's inspector keeps commands out of its tabs (documented tab list) | `images_desk_Plotting-Bar-Plots.png`, `images_desk_Multivariate-Correlation.png` | open | Move *Share* out of the group into the panel's footer, beside *Export…*. Draw a disabled view in the disabled ink with its reason as a tooltip, and test that the two states render differently. |
| P15 | The page-title role ("one per page, top left") is followed on Home, Batch Export, Analyze and the Datasets tools, and absent from Plotting, Statistics, Review CSV, Saved Plots, Spatial and Multivariate. | No peer source | `images_desk_Statistics.png`, `images_desk_Review-CSV.png` | decide | Deferred by the user, who asked for it to be left alone for now. The question is whether a plot page's tab strip stands in for the page title, or every page gets one. |
| P16 | Destructive actions are not red: Segmentation's *Delete cell* and *Delete scope: this frame ›* sit among ordinary buttons. That is against the language's "the destructive one red text and not the default". | No peer source | `images_desk_Image-Browser-Segmentation.png` | open | Give them the destructive kind and set them apart. Extend `tests/test_buttons_have_one_of_four_kinds.py`, or a roster, to flag a "Delete…" label that is not destructive. |
| P17 | Spatial's Metric reads "— (no metric)", where the language reserves "—" as a value for `NOT_SET`. | No peer source | `images_desk_Spatial.png` | open | Use `NOT_SET`. Check why `tests/test_unset_reads_not_set.py` misses this site and fix the guard first. |

### Page composition

| Row | Finding | Peer | Evidence | State | Resolution |
|---|---|---|---|---|---|
| P18 | Statistics: group names are truncated ("Ctrl (1 solo w…") with room to spare, about 250 px is empty between *Comparison groups* and *Full report*, and the reason the test cannot run is plain text in a bordered text box, not a notice. | No peer source | `images_desk_Statistics.png` | open | Let the names take the list's width, let the report take the space, and show a blocking reason as an attention notice (`widgets/notice.py`). |
| P19 | Sample Map spreads its actions over four places (top right, a middle row, a right-aligned *Make replicates from variables*, a bottom-left *From selection*). Its empty state has to tell the user where they are ("Use 'Add' above or 'From selection' below"). | No peer source | `images_desk_Home-Sample-Map.png` | open | One action row per card, following the form-page skeleton. The empty state names the actions without referring to positions. |
| P20 | Disabled with no reason given: Review CSV's *Open in Segmentation*, Nanowells' *Channel* combo. The language requires a reason beside a disabled control when it is not obvious. | No peer source | `images_desk_Review-CSV.png`, `nanowell_desk_Nanowells-Distribution.png` | open | Reproduce each, and give each its reason as help text or a tooltip. |
| P21 | Multivariate with no features chosen draws a large black canvas and leaves *Lasso cells* enabled. | No peer source | `images_desk_Multivariate-Correlation.png` | open | Disable *Lasso cells* (with a reason) while nothing is plotted. Test by pressing it on the empty page. |
| P22 | Automation: the *Recipes* button duplicates the *Recipes* tab beside it, *Add job* appears twice, and a hairline runs above only part of the tab strip. | No peer source | `mini_desk_datasets-Automation.png` | open | Remove the duplicate button. Keep *Add job* in the empty state only while the queue is empty. Find what draws the partial line and remove it. |
| P23 | Merge Plates' "+" and "=" glyphs between the folder fields wrap onto rows of their own on a phone, where they mean nothing. | No peer source | `mini_phone-upright_datasets-Merge-Plates.png` | open | Hide the glyphs when the row stacks, or replace them with the field labels' wording. |
| P24 | The Heat Map inspector's header "Data Layout" wraps onto two lines beside its back chevron. | No peer source | `images_desk_Plotting-Heat-Map.png` | open | Fit or elide the header on one line, and add the inspector header to the page tour's clipped-text check. |

## Considered and not tracked

Each of these was in the critique. A row here records why it is not tracked, so it cannot be mistaken for one that
was forgotten (§6.1).

| Finding | Why not tracked |
|---|---|
| "N settings not offered for this plot" announced rather than hidden (as MetaXpress does) | Decided otherwise: `UX_REVIEW_TRACKER.md` U13 made the line open a list of what is missing and why. |
| No light palette; Saved Plots shows white figures on the dark canvas (napari and QuPath offer light themes) | Decided otherwise: U24 declined the white thumbnail, because the gallery shows the publication capture that is saved. A light palette is a product choice. |
| The rail's always-visible scroll bar | Declined in U20: the rail overflows on pages that hold the plate, and an always-on bar would take the width from every page. |
| An empty tab-strip row on sections with no sub-pages | Declined in U20: it keeps the content from moving between sections. P15 covers the title question. |
| The type scale (12 / 13 / 15 / 17) is too flat to carry hierarchy | A design judgment, not a measured defect. It belongs to a design-language revision decided with the user, not to a tracker row. |
| The inspector split by intent (Data / Appearance / Detail) and then by object, where Prism splits by object | It is not known which is better. This needs user testing. |
| The persistent amber "!" on the log icon | Not reproduced: the test dataset may log a real warning. Check on a clean dataset before tracking. |
| The Analyze form column and the empty space under the Run card | Inferred from one screen size; the form column width is a stated design choice (`Metrics.form_column_w`). |
| The *Along x* label sits about 2 px off the other band labels | Under the threshold of a tracked defect; check it when P12 rebuilds the band. |

## Sources

- [FlowJo Layout Editor controls](https://flowjo.com/docs/flowjo10/graphical-reports/le-controls)
- [napari image layer: contrast limits](https://napari.github.io/dev/howtos/layers/image.html)
- [IN Carta: view, classify and export results](https://www.moleculardevices.com/sites/default/files/en/assets/user-guide/dd/img/in-carta-software-view-classify-and-export-results.pdf)
- [MetaXpress: measurements in Review Plate Data](https://www.moleculardevices.com/sites/default/files/en/assets/training-material/dd/img/metaxpress-6-software-viewing-analysis-measurements-in-review-plate-data.pdf)
- [Spotfire details visualizations](https://docs.tibco.com/pub/spotfire/6.5.0/doc/html/vis/vis_what_is_a_details_visualization.htm)
- [Prism Graph Inspector](https://graphpad.com/guides/prism/latest/user-guide/graph_inspector.htm)
- [napari preferences](https://melissawm.github.io/napari.github.io/stable/guides/preferences.html)
- [QuPath styling](https://qupath.readthedocs.io/en/0.5/docs/reference/styling.html)
