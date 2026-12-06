# Gaps report, "Review join, Tracking page, track viewer (§9.7–9.8)": one line per point

"Closed (where)" names the row of the replacement (`s97_98.md`) that now states it. Points are in the report's order.

## Whole section

1. Row table vs §9 (§9.10 amends J6, J11, K1, K2 and the rows were not updated) — closed: the amendments are in rows J6, J11, J13/K2 and K1; `s97_98_sec5.md` deletes the four redundant bullets of §9.10.

## J13

2. "Builds on mini_dataset / dataset_builder" is wrong — closed (J13): confirmed against `tests/fixtures/`; the row has its own writer in the layout of `tests/_page_datasets.py::image_plate`.
3. The record, positions, field shapes, real `_labels` members, `pipeline_info.json` keys, `dest` — closed (J13): the script table gives every position; `_record(...)` lists every key; label members are always real; the `pipeline_info.json` keys are listed; `dest` is the root and Review loads `dest/out`.
4. Timepoint tokens and the gap's timepoint — closed (J13): `00h00m` … `05h30m` (checked: `util.timepoint.parse_hours("05h30m") == 5.5`); `gap_fov="002"`, `gap_index=6`.
5. K2 conflict (no interior gap from the step; no edits file) — closed (J13 `edits=`, K2's gap test).

## J1

6. `build_tracking_tab(ctx)` signature — closed (J1): `(ctx, parent)`; `review/core/feature_registry.py` calls `build(ctx, frame)`.
7. "Spatial and Nanowells shape" — closed (J1, sec5 A): descriptor written out from the Nanowells one (`review/features/registry.py:1242-1272`).
8. Spatial is the wrong template — closed (section preamble, J1).
9. DESIGN §2 "a slot per view" — closed (preamble; sec5 B corrects DESIGN).
10. `rail_sections=_MAIN` missing — closed (J1).
11. `cells_cb` and what Save cell data… exports — closed (J1, `cell_scope_compute.py`).
12. Whether `TrackingState` persists; `reset_tracking`; snapshot on an unbuilt page — closed (J1: not persisted; no `reset_tracking`; J10: snapshot reads the state slice only).
13. `waypoints` is Spatial's icon — closed (J1: `"move"`, an existing unused glyph).

## J2

14. Roster incomplete — closed (J2 table, twenty rows with exact entries), **declined in part**: `tests/test_review_bands_fit_one_row.py` is not joined (DESIGN §11.11 accepts a two-row Traces band; Nanowells is not in that list either). The persistence clause is moot (no persistence module).
15. `_FIGURE_OWNING_FEATURES` entry text — closed (J2: `("_tr_fig", "Tracking")`).

## J3

16. `-> str | None` — closed (J3: `EmptyReason | None`, `review/core/ui_helpers.py:197`).
17. One sentence vs heading and explanation; the third state — closed (J3, five ordered cases).
18. Stale text carries a date the record does not store — closed (J3: no date; sec5 B corrects DESIGN).
19. "Show the run log", failed vs not asked for, "out of memory", three caption wordings — closed (J3: reasons from the record's field `error`/`reason`; one wording per surface), **declined in part**: the *Show the run log* action is not built; no seam in Review ties a loaded dataset to a run log.

## J4

20. `min_frames` vs "2.0 h" — closed (preamble *Steps*; decision 17).
21. Counts cannot yield the caption — closed (J4: `one_frame`, `short`, `no_birth`, `not_whole_movie`, `excluded`).
22. Mean stops under 5 tracks; ± SD band — closed (J4 *Compute*).
23. Measurement plus channel to a column — closed (preamble *State*; `col_for_scatter_axis`).
24. Inclusion layers — closed (preamble *Inclusion*; decision 18).
25. Hours on x; wells ending at different times — closed (preamble *Hours*; J4: a group mean is defined only where every usable well's mean is).

## J5

26. "Compressed" — closed (J5: never compressed; fixed pitch; decision 17).
27. Colour is per cell but the layout takes the table — closed (J5: `branch_values(cells, layout)`).
28. Daughter order; fork x — closed (J5: ascending `track_id`; fork at the parent's last timepoint).
29. End marks, percentile range — closed (J5 *Draw*, `colour_range`).

## J6

30. No shortest-cycle parameter; table vs per-cell hours — closed (J6: `min_cycle_steps`; durations from the well's hours).
31. `n_complete` before or after the filter; division time; denominator — closed (J6: before; the dividing track's last timepoint; tracks whose `start` is `first_frame`).
32. Per-well arrays with no well column — closed (`collect_wells` returns one `WellData` per well).

## J7

33. Thresholds, longest lag, 60-path cap — closed (J7).
34. `n_tracks` per lag — closed (J7: kept in the data, not drawn, following DESIGN §11.9).

## J8

35. Table widget, label, filters, phone form — closed (J8: `QTableWidget` as Review CSV builds it; *Save track table…*; Start, Fate, Search; scrolls inside itself on a phone).

## J9

36. Depends on J4, J6, J7 — closed (J9: `group_value` and the Traces group mean; three numeric cases).

## J10

37. "Emits one bus event" — closed (J10: no signal; decision 19; the app-wide focused cell is not touched).
38. Pick event vs nearest within 6 px; points — closed (J10: `button_press_event`, `pick_compute.nearest_track`, points included).
39. Selection change; restored focus that no longer exists — closed (J10).

## J11

40. Colour fallbacks not in the row — closed (J11).

## J12

41. `EMPTY` entries — closed (J12: the thirty entries for the three existing datasets are listed); the entries for the `("tracked", …)` keys **could not be verified without running the test** and the row says to settle them by running it.
42. `INSPECTOR_PAGES_OF`; `UI_LANE_FILES` — closed (J12, with the exact roster text).
43. Which widget and which `form_registry` kind — closed (J12: none; `ControlBand` and `PlotCard` declare their own, `widgets/control_band.py:267`, `widgets/plot_card.py:270`).
44. Viewer below the figure vs Detail tab — closed (J12; decision 17; sec5 A corrects §5.9).

## K1

45. `load_cell` cannot give a fixed window — closed (K1, K4: `load_frame_array` / `load_mask_array`).
46. Window size unknown until every mask is read — closed (K1: `window_side` from `area_px`, already in memory; the per-cell CSV has no bounding-box columns).
47. Centre must not be `corrected_*` — closed (K1: `shape_centroid_row/col`).
48. Percentile rule — closed (K1: 1st to 99.9th of the track; `track_window`).
49. `track_cells` cannot emit gaps; `CellAddress` — closed (K1: `track_frames(cells, track_id, well_timepoints)`; §9.1's three-part address).
50. Hosting, Pop out, brightness fields, facts line, keyboard, glyphs — closed (K1), with two facts **not verified**: how `widgets/icons.py` wants a glyph added, and how the Nanowells page opens its top-level window (the row names the file to read). Hover tooltips of DESIGN §8 are **declined**: the report lists them under K1, they are a figure behaviour, and no row tests them; they are left to the design document as optional appearance.

## K2

51. Buttons vs cards — closed (K2: cards; decision 17).
52. Gap via an edits file — closed (K2, J13 `edits=`).

## K3

53. Page activation; button absent without the service — closed (K3: `ctx.window._notebook.setCurrentByName("Tracking")`, the call at `review/features/image_browser/controller.py:95`; both buttons are built only when their service exists).

## K4

54. LRU bound and key — closed (K4: 512 entries, key includes channel, source and side).

## K5

55. Traces only vs Traces and Lineage; since-birth x — closed (K5; decision 17).

## Closing line of the report

56. "Implementable as written: none fully" — closed by the above; nothing to answer on its own.

## Added since the report (coordinator's instructions)

57. Decision 8a — closed (preamble *Cells of no track*; J8 `Corrected` column; K1 facts line; K2 relatives after a deletion).
58. §5.12 point 5 and decision 21 — closed (§9.8 interface: `current_cell()`, `focused_track()`, the hidden edit row registered as `_tr_viewer_edit_row`; K1's tests; `controller.tr_refresh_well` for `apply_track_ops` / `withdraw_track_ops`).

## Facts the replacement could not verify, each marked in its row

- The meaning of the three flags in `tests/test_a_page_has_the_three_fixed_actions.py::PAGES` (J2 says to read the docstring).
- Whether `tests/test_properties_panel_redraws.py`'s fixture can build the Tracking page (J2).
- The return shape of `plot_group_well_lists` (preamble sends the implementer to `nanowell/controller.py::page_groups`).
- The folder row H4 reads the acquisition record from (J13 `pixel_size_um`).
- How a sample group is defined in the minimal shell for J9's first case (it uses `collect_traces` with a group passed in, so it does not depend on it).
- The accessor for a plot card's current plot theme (J11).
- The `EMPTY` entries of the new `tracked` dataset for pages other than Tracking (J12).
- How a glyph is added to `widgets/icons.py`, and the Nanowells pop-out mechanism (K1).
