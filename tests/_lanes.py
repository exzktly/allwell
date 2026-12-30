"""The test lanes beside the fast lane: which files are in each, and when each runs.

Kept free of every import beyond the standard library so that
``scripts/lane_needed.py`` — which CI runs, through ``scripts/lane_plan.py``,
before it has installed the test stack — and ``tests/conftest.py``, which marks the tests, read one copy.

Six rosters, each a lane of its own and each marked by the collection hook:

``NANOWELL_E2E_FILES`` (``nanowell_e2e``, ``scripts/test.sh --nanowell``)
    Rendered tiles through the real detection; seconds to a minute per test.
``NANOWELL_FEATURE_FILES`` (``nanowell_feature``, ``--nanowell-features``)
    Everything else about nanowells: the form, the page, the playground's
    array search, Review's nanowell data. About a third of what the fast lane
    used to spend.
``REMOTE_FILES`` (``remote_lane``, ``--remote``)
    ssh, rsync, the remote runner, batches, Slurm, the bootstrap, the Remotes
    dialogs.
``PUBLIC_DATA_FILES`` (``public_data``, ``--public-data``)
    The tests on the public datasets (``util/public_archives.py``), today the
    archives' shape checks and the best-focus score on CHO, from a download cache outside the tree. A fetch the network refuses skips the test, except under
    ``ALLWELL_PUBLIC_DATA_REQUIRED=1``, which CI sets.
``GL_FILES`` (``gl_lane``, ``--gl``)
    The 3-D view drawn for real: each test runs in a child process on an X server (``Xvfb``) the test starts,
    with Mesa's software OpenGL, because the suite's offscreen platform has no OpenGL context. Needs vispy and
    PyOpenGL (``tests/requirements-gl.txt``) and ``Xvfb``; without them it skips, except under
    ``ALLWELL_GL_REQUIRED=1``, which CI sets.
``UI_LANE_FILES`` (``ui_lane``)
    GUI layout and appearance. Part of the *local* fast lane; CI leaves them
    out with ``--no-ui`` and never runs them.

**When the gated lanes run.** Each of the first five has its own gate in
``GATES`` and, on a branch, runs only the test files the change can reach.
``scripts/lane_needed.py <gate> --files`` names them: a changed roster file, a
roster file that names a changed file by path (``process_microscopy.py``,
``requirements-remote.txt``), or one a changed definition reaches through the
names each importer takes, test helpers and borrowed test modules included. It
answers ``ALL`` — run the whole lane — when the change touches what every test
in the lane receives (a harness path in ``GATES``, the gate's own triggers here,
``pyproject.toml``'s ``[tool.pytest]``, a conftest hook or autouse fixture, a
diff that cannot be computed), and nothing when nothing is reached.
``scripts/test.sh``, ``scripts/preflight.sh`` and CI all follow it. CI runs every
lane whole on a push to ``main`` that ``scripts/merge_scope.py`` does not call
tested, on a ``workflow_dispatch`` and under a ``full-ci`` label, which is where
what the script cannot follow (a module named by a computed string, a data file
an application module reads) is caught.

**The UI roster.** Tests whose subject is how the GUI *looks and lays out*:
widget geometry, sizing, wrapping and fit, spacing, colours and painting,
stylesheets and theme tokens, phone layout, dashboards and their legends, and
reusable widgets from ``widgets/`` with no app knowledge. A test that drives a
control and asserts what reached the run spec, the argv, a state slice or a file
is a behaviour test even when it builds a Qt form: it must run in CI and does
not belong there. Each UI entry gives the reason it is a layout test.

No file is in two rosters, and no guard (a test that reads the whole source
tree) is in any: guards run on every push. ``tests/test_zstack_tests_are_placed.py``
holds the Z-stack work's test files to the lane their imports put them in (the
remote test hosts, the nanowell modules, the public-data helper) and asks that
each of its guards has a case in ``tests/test_guards_bite.py``.
"""
from __future__ import annotations

import re
import zlib

#: A test that builds a real ``ReviewApp``: ``slow``, in no fast lane, and in no roster that lists it as a fast file.
FULL_APP_FIXTURES = re.compile(r"\b(viewer_app|loaded_app|loaded_app_shape|image_table_app)\b")
#: A guard: its text names the helpers that walk the whole source tree, so any change can break it and it runs on every push.
WHOLE_TREE_GUARD = re.compile(r"\b(python_sources|parsed_sources|root_modules)\b")
#: What a roster has no use for: a full-app file or a whole-tree guard.
FULL_APP_OR_WHOLE_TREE = re.compile(r"\b(viewer_app|loaded_app|loaded_app_shape|image_table_app"
                                 r"|python_sources|parsed_sources|root_modules)\b")

#: Test files run by the local fast lane and left out of CI (``scripts/test.sh --no-ui``).
UI_LANE_FILES: dict[str, str] = {
    "test_a_band_summary_stands_level.py": "a picker's summary button the same height and level as a panel's on the band, measured in geometry under the theme",
    "test_tracking_fits_a_phone.py": "the Tracking page's Controls sheet, track viewer, notices, return surfaces and figures at a phone's size, measured in geometry, upright and sideways",
    "test_tracking_editor_strip_fits_a_desk.py": "the editor window with its three-frame strip on a 1440 x 900 desk: the window fits the screen and the middle frame is wider than the lone frame was, measured in geometry",
    "test_a_narrow_field_says_its_text_is_cut.py": "a narrow combo drawn with an ellipsis and a header held at its label, measured in pixels and geometry",
    "test_alternate_rows_follow_the_theme.py": "a tree's alternating rows drawn in the theme's colour, measured in pixels",
    "test_a_spec_page_fits_once_its_row_is_pressed.py": "every make_spec_panel page, opened by its row, measured at the desk and on a phone",
    "test_a_segmented_control_too_wide_becomes_a_choice.py": "a segmented spec in a row narrower than its segments: drawn as a choice, not cut off",
    "test_the_appearance_tab_takes_the_sheet.py": "the Appearance tab's settings area and foot in a phone sheet's height, at touch sizes",
    "test_bar_relative_to_popover_fit.py": "the Fold change popover grows with the Then relative to row",
    "test_review_bands_fit_one_row.py": "a band's height at the desk width, in the drawn font",
    "test_tracking_local_phone.py": "the Track cells card and the Local tracking dialog at a phone's size, upright and sideways, and the gap between the dialog's commands, measured in geometry",
    "test_zstack_card_phone.py": "the Analyze form's Z stack card, with its Plane row, range, stride and notes shown, at a phone's width, measured in geometry",
    "test_zstack_volume_fits_the_page.py": "what a whole-volume dataset adds to the Tracking band, the film's Z bar and Cell Gating's cutoff table fits the width its 2-D twin fits (a box's minimum width, a bar in a 318 px column, a table in a phone's viewport), measured in geometry",
    "test_zstack_bar_phone.py": "the Z bar's phone form: chevrons a thumb wide, the slider on its own full-width row, Show out of the bar, measured in geometry at touch sizes; and, from R14, what each page that hosts the bar asks of a phone once a plane is pressed (its content width, its chip's first sentence), in the same geometry",
    # ── reusable widgets (widgets/), no app knowledge ──────────────────────
    "test_a_plate_keeps_its_size.py": "plate height-for-width beside a growing sibling",
    "test_segment_draws_its_text.py": "a segmented control's text is painted under the app's style sheet (pixels)",
    "test_button_row.py": "a button row wraps instead of widening its host",
    "test_chip_group.py": "ChipGroup press/selection behaviour of a bare widget",
    "test_color_picker_popover.py": "the colour picker's SV square and hue strip",
    "test_color_swatch_row.py": "swatch layout, gaps and the Custom tile",
    "test_context_banner_fits.py": "a banner shows its whole sentence at any width",
    "test_control_band_threshold_placement.py": "Threshold sits last in the band at row height",
    "test_control_row_spacing.py": "control-row and checkbox geometry as numbers",
    "test_disabled_controls_look_disabled.py": "a disabled control renders differently",
    "test_drawer_edges.py": "drawer geometry on the right and bottom edges",
    "test_eventfilter_qstandarditem.py": "the drawer's event filter survives a stray item",
    "test_flow_group.py": "a label and its control stay one FlowLayout item",
    "test_flow_layout.py": "FlowLayout wrapping and vertical centring",
    "test_flow_layout_visibility.py": "FlowLayout re-lays out on show/hide",
    "test_plate_canvas_role.py": "the canvas plate role's size caps",
    "test_plate_order_editor.py": "the acquisition-ordering plate widget",
    "test_plate_progress.py": "PlateProgress headline, legend and divider layout",
    "test_plate_progress_dial.py": "a well in progress paints as a dial",
    "test_plate_selection_models.py": "the plate widget's selection models and rings",
    "test_plate_selection_rim.py": "a selected well looks selected",
    "test_plate_tooltip_guard.py": "the plate tooltip handler on an inactive window",
    "test_plot_card_header_state.py": "PlotCard header controls keep their state",
    "test_plot_card_save_button.py": "PlotCard's hover save buttons",
    "test_rail_nav_group_grid.py": "phone layout's rail grid keeps each group under its caption",
    "test_rail_nav_height.py": "a rail nav takes its rows' height, not the region's",
    "test_rail_nav_label_follows_selection.py": "only the selected rail entry is bright",
    "test_responsive_row.py": "a row of panels stacks before it clips",
    "test_segmented_control_tones.py": "the segmented control paints its declared tones",
    "test_selection_row_chips.py": "a saved selection's chips or placeholder",
    "test_split_view_layout.py": "Split View pane sizes and splitter handle",
    "test_stage_path_view.py": "the stage-path view's geometry borrowed from a plate",
    "test_stepper_affixes.py": "a stepper with a suffix validates its text",
    "test_stepper_focus_keeps_height.py": "focusing a stepper keeps its touch height",
    "test_widgets_support.py": "set_variant updates the style property",
    "test_wrap_checkbox.py": "a wrapping checkbox reports its height",
    "test_narrow_page_widgets.py": "wrapping radio / capped label / dock and Batch Export stacking / Triage buttons at a phone width",
    "test_section_header_layout.py": "a section title keeps one line while it fits",
    "test_toast_stays_in_its_window.py": "a toast follows its window's resize and wraps to its width",
    # ── theme tokens and the stylesheet (ui/theme.py) ──────────────────────
    "test_theme_accent_pairing.py": "accent2 moves with accent in every theme",
    "test_theme_icon_assets.py": "every icon URL in the stylesheet exists",
    "test_theme_registry.py": "the theme registry's start and fallback themes",
    "test_theme_section_header.py": "section-header titles are styled as headers",
    "test_nanowell_theme.py": "the nanowell occupancy colour ramp",
    "test_nanowell_pages_are_inspector_rows.py": "the Nanowells Data, Display, Conditions and Layers pages as caption-left rows in a phone sheet's width",
    "test_nanowell_array_band_layout.py": "the Nanowells band is one row on every view at 1500 px, frozen positions, greyed secondary",
    "test_home_plate_colors.py": "Home's plate paints one shared colour per state",
    "test_home_plate_render.py": "what Home's plate paints, sampled from pixels",
    "test_a_read_out_plate_leaves_an_idle_well_neutral.py": "an idle well on a report-only plate, sampled from pixels",
    "test_stats_results_pack_under_the_groups.py": "Statistics' report packed under its groups and a group's count drawn whole, measured in geometry",
    "test_automation_tabs_draw_no_base_line.py": "no white document-mode base line over Automation's tab strip, from pixels",
    "test_equation_row_drops_its_glyphs_on_a_phone.py": "Merge Plates' and Concatenate's + and = hidden when a phone stacks the row, from layout and visibility",
    "test_inspector_crumb_reads_apart_from_its_title.py": "the inspector header's crumb in the help role's size and ink, apart from its title",
    "test_page_tabs_set_share_apart.py": "Share a gap after the inspector's views; a disabled view's ink, from pixels",
    "test_an_on_switch_is_selected_not_the_action.py": "an on switch's track fill, sampled from pixels",
    "test_image_table_shelf_draws_no_inner_boxes.py": "Image Table's shelf draws no box inside the card, measured in pixels",
    # ── page layout: widths, fit, alignment, placement ─────────────────────
    "test_analyze_banners_are_readable.py": "Analyze's banners have a rule and room",
    "test_analyze_narrow_sidebar_fit.py": "the Analyze form fits the rail width",
    "test_left_panel_width_consistency.py": "the three left panels share one width",
    "test_mode_bar_collapse.py": "the mode bar collapses with the rail",
    "test_page_alignment.py": "every page starts its first row at one height",
    "test_review_actions_placement.py": "the dataset action cluster's place on the band",
    "test_playground_dock_fits.py": "the Playground dock never squeezes its text",
    "test_spin_box_shows_its_value.py": "a spin box has room for its number",
    "test_properties_panel_frame.py": "the Properties panel's frame and label column",
    "test_dataset_equation_row.py": "the 'dataset 1 + dataset 2 = destination' row",
    "test_sidebar_visibility.py": "the rail collapse toggle drives the right sidebar",
    "test_datasets_terminology.py": "Datasets headings and dashboard titles",
    # ── progress dashboards (paint + legend) ───────────────────────────────
    "test_dashboard_legends.py": "every dashboard legend matches what it paints",
    "test_datasets_dashboard_outcomes.py": "every Datasets dashboard paints the same end states",
    "test_merge_plates_dashboard.py": "Merge Plates dashboard colours and markers",
    "test_import_loose_dashboard.py": "Import Loose dashboard stages and markers",
    "test_subset_dashboard.py": "Subset dashboard stage display",
    "test_job_queue_view.py": "the job queue page's captions, scroll area and rows",
    # ── phone layout ───────────────────────────────────────────────────────
    "test_phone_layout.py": "phone layout's rules, type tokens and rescale pass",
    "test_phone_layout_app.py": "phone layout through the real window",
    "test_phone_fit.py": "a desk-shaped form narrowed to a phone",
    "test_zstack_converter_form_fits_a_phone.py": "the converters' pages, with the Z stacks row shown, narrowed to a phone",
    "test_phone_datasets_shell.py": "phone shell fits the Datasets pages",
    "test_phone_form_swipe.py": "form pages scroll by a drag on a phone",
    "test_phone_plot_swipe.py": "a swipe on a plot scrolls its page",
    "test_phone_windows.py": "a dialog or pop-out window covers the phone, scrolls, and closes from its foot",
    "test_home_phone_layout.py": "Home's Overview as one column on a phone",
    "test_sample_map_phone_layout.py": "Home's Sample Map layers as one scrolling column on a phone",
    "test_analyze_phone_view.py": "Analyze's form-as-page phone layout",
}


#: The nanowell end-to-end files, which run in their own lane
#: (``scripts/test.sh --nanowell``, a CI job of its own) rather than the fast
#: lane. Each renders synthetic tiles and runs the real lattice and site
#: detection over them, so a test body is seconds to a minute of NumPy and
#: SciPy: together about 1,075 s of the fast lane's 1,960 s when they joined it,
#: which took the lane from about 2.5 min to 9.5 min on four workers and put
#: CI within three minutes of its 15-minute cap. ``test_nanowell_run.py`` alone
#: was 475 s, and with one file per worker it set the whole lane's wall time.
#: Qt-free; the nanowell form and page tests stay in the fast lane.
#: ``tests/test_the_fast_lane_stays_fast.py`` holds every entry to a real file
#: and the CI workflow to running this lane.
NANOWELL_E2E_FILES = {
    "test_agent_workflow.py": "an agent's whole session, CZI files to the PDF, through a real MCP client, server and worker and a run on the stand-in Slurm cluster; 130 s, and skipped without ALLWELL_AGENT_PYTHON",
    "test_agent_anchor_workflow.py": "an agent finds lost and misplaced central squares, sets their anchors and runs the wells again, from CZI files, through a real MCP client, server and worker and the stand-in Slurm cluster; skipped without ALLWELL_AGENT_PYTHON",
    "test_agent_anchors.py": "the tools that list a nanowell plate's doubtful timepoints, show an array and set its anchor, over one painted plate the real pipeline ran; about 90 s",
    "test_allwell_check_nanowells.py": "the check a person runs on their own files (allwell_check.py), over one painted plate the real pipeline ran, and a trial run from CZI files; about 150 s",
    "test_nanowell_run.py": "the (well, timepoint) task body on rendered tiles; 475 s",
    "test_zstack_nanowell_geometry.py": "a stack run locates each tile on its own sharpest phase plane, whatever it is measured on, on rendered stacks, and a run under One plane through the task that watches its opens, its tile cache and its thread sizing; about 80 s",
    "test_zstack_nanowell_volume_run.py": "a Whole volume run on rendered seven-plane stacks with known answers, end to end through process_microscopy.main: counts per nanowell (a cell over three planes, a stacked pair, a seam cell, a leaning cell), integrated fluorescence, volumes and Z centres, confluence and focus on the locating plane, the 2-D path unchanged, and the linked and 3d methods told apart by a stand-in engine that labels each as its real one does (two more runs, plus one with no Z step that falls back to linked); about 80 s",
    "test_zstack_nanowell_volume_review_load.py": "that Whole volume run read back through Review's Nanowells readers (load_nanowell_data, site_metrics, tile_read, the Z bar's opening view): the page's count per nanowell, its cell volume in micrometres cubed against the painted voxels, and the plane each tile is read on (the located one, not the bar's opening plane), on the run file's own plate and runs (one more run, planes 2 to 6); about 20 s",
    "test_zstack_nanowell_preview.py": "Test detection on rendered stacks: locates on the run's geometry images, counts on the named plane, says which planes, refuses a short stack, and under Whole volume counts a 3-D cell once and outlines its footprint; about 150 s",
    "test_nanowell_empty_well_background_run.py": "fluorescence above the empty well's floor, through the real run; 200 s",
    "test_nanowell_confluence_reference_run.py": "confluence read against a named empty well, through the real run",
    "test_nanowell_threads_change_nothing.py": "a rendered well serial against threaded, and through the task",
    "test_nanowell_timepoint_frames.py": "a nanowell keeps its address across timepoints, on rendered tiles; 120 s",
    "test_nanowell_identity.py": "the identity check on rendered montages, each fault injected; 22 s",
    "test_nanowell_identity_run.py": "the identity check over the real run's output, and its mutation; 30 s",
    "test_nanowell_relabel.py": "Validate relabels a dataset whose timepoints were addressed a step apart; 150 s",
    "test_nanowell_infer.py": "array inference on rendered images; 210 s",
    "test_nanowell_cli.py": "process_microscopy.main in nanowell mode, end to end; 111 s",
    "test_nanowell_lattice_placement.py": "a tile's lattice placement against the rendered truth, on rendered plates through locate_timepoint (tracker G5); about 100 s",
    "test_nanowell_detect.py": "lattice and site detection on rendered tiles; 52 s",
    "test_nanowell_resume.py": "a killed well resumes; 42 s",
    "test_nanowell_reanchor.py": "the end-of-run re-anchoring pass; 39 s",
    "test_nanowell_review_fixes.py": "review findings pinned on rendered runs; 37 s",
    "test_nanowell_merge_endtoend.py": "datasets concatenated then analysed, raw and analysed; 39 s",
    "test_nanowell_preview.py": "test detection on one well and timepoint; 33 s",
    "test_nanowell_sites.py": "site state on rendered tiles; 22 s",
    "test_nanowell_detection_chain.py": "image in, addresses out; 18 s",
    "test_nanowell_registration_reuse.py": "a second run reuses the first's tile registration; 29 s",
    "test_nanowell_located_reuse.py": "a named Reuse registration folder is taken as it is, on rendered runs; 60 s",
    "test_a_nanowell_well_is_read_in_place.py": "a nanowell well reads its tiles from the archive, never unpacked; 30 s",
    "test_a_dropped_last_frame_leaves_no_failure_behind.py": "a damaged last timepoint left out by a re-conversion or a Subset leaves no failure or unchecked identity behind; 17 s",
    "test_nanowell_tile_brightness.py": "tiles of different gain and offset, and a misread surround, measure alike; 105 s",
    "test_nanowell_real_plate.py": "tracker section F: the real plate's geometry on rendered tiles; 20 s",
    "test_nanowell_manual_anchor_run.py": "an anchor set by hand addresses a well end to end; 40 s",
    "test_nanowell_mask_reuse_run.py": "a well re-run after a click takes its cell masks from the run before; 90 s",
    "test_nanowell_segmenter_input_sheet.py": "a run writes the sample of what its segmenter was given; 8 s",
    "test_nanowell_outlines_run.py": "every counted cell's outline is kept, centred on its row, through the real run; 23 s",
    "test_a_remote_nanowell_run_on_a_standin_cluster.py": "a batched remote nanowell run through its final re-anchoring pass on the stand-in cluster (tracker P1); 27 s",
    "test_agent_run_nanowell.py": "an agent plans and runs a nanowell plate through the real worker and pipeline; 30 s",
}


#: Nanowell feature tests: the form, the page, the playground's search, Review's
#: nanowell data — everything nanowell that is not the rendered end-to-end runs
#: above. ``scripts/test.sh --nanowell-features``. The description is each file's
#: own docstring; membership is by subject, so no further reason is owed.
NANOWELL_FEATURE_FILES: dict[str, str] = {
    "test_a_detection_is_remembered_by_its_whole_input.py": "the end-to-end tests' shared detection hands a result back only for the input and the pipeline it was computed with; a stand-in detection, no rendering",
    "test_the_rare_analysis_is_remembered_by_its_whole_input.py": "the page tests' shared Rare responders analysis hands a result back only for the input it was computed from; no page",
    "test_zstack_nanowell_card.py": "Whole volume with nanowell mode on the Analyze card and the CLI, and the cost its preflight states: nanowell_volume_cost against figures worked from the ``m8`` measurement, the sentence, the logged line through the real AnalyzeTab; builds an AnalyzeTab, no rendering",
    "test_zstack_nanowell_volume.py": "a nanowell run under Whole volume: a cell is one 3-D object counted by its voxel-mean centroid, measured over every plane, the volume columns, the footprint outlines, and Cellpose in 3-D's refusal; small arrays, no rendering",
    "test_zstack_nanowell_preview_job.py": "Test detection's job carries the form's Z values, compute hands them on, the preview locates on 2-D geometry images, and the Playground's montage reads a stack; builds the Test detection window and renders a small well",
    "test_zstack_nanowell_volume_controls.py": "every Nanowells page control (Fixed cohort, Subset, the plot picker and the rest) reaches the volume metrics the way it reaches their siblings, one control at a time; builds nanowell data and the page",
    "test_zstack_nanowell_volume_page.py": "the Nanowells page on a whole-volume run: the cell volume metric offered there only, the labels that name the plane or volume each measure comes from, volume under the moving average and Cell Gating, size classes judged on volume, and each cell's outline drawn dashed as a footprint with its caption; builds the real page twice, no rendering of tiles",
    "test_zstack_nanowell_bar.py": "the Nanowells page's Z bar and its chip: shown with the raw tiles of a Z dataset only, a step reads each tile again at that plane, the view is the page's own and never saved, the hover values say they are the run's; builds nanowell data and the page",
    "test_zstack_nanowell_reads.py": "the Nanowells page's raw-tile readers go through the decode door at the plane each image is of: phase on the plane the wells were located on, fluorescence as measured, and the sentences that say so; builds nanowell data and the page",
    "test_zstack_pipeline_info.py": "Home > Pipeline info's rows naming what a run did to Z, including the Nanowells geometry's image kind and plane; imports pipeline.nanowell_tiles, so the Z-stack placement guard puts it here",
    "test_zstack_readers_read_one_plane.py": "every reader of a possibly multi-page tif reads plane one, the nanowell tile readers included; imports pipeline.nanowell_tiles, pipeline.nanowell_task and the Nanowells page's crop readers (placed by the Z-stack placement guard)",
    "test_zstack_nanowell_tiles.py": "the tile cache reads a stack member from the archive once however many reads it serves, keeps each read in its own dtype, and estimates the reductions it keeps, not the planes; no detection",
    "test_zstack_nanowell_threads.py": "the nanowell thread limits count a stack tile's transient decode and say the planes; a 2-D record is unchanged; arithmetic only",
    "test_zstack_nanowell_preflight.py": "the nanowell preflight warns, from the record alone, that a Z handling reads every tile whole",
    "test_zstack_nanowell_callers.py": "the montage and tile callers pass the chosen plane through, a reset dataset forgets the old tile store's depth, and the montage clause asks only the crops the figure shows; builds nanowell data and the page",
    "test_zstack_nanowell_reuse_rule.py": "a located result found on another kind of image is refused for reuse, naming both rules",
    "test_zstack_volume_columns.py": "the volume columns of a whole-volume dataset in the QC debris gate and the size classes, with the nanowell area and size-class counts held unchanged beside them; imports review.features.nanowell, so the Z-stack placement guard puts it here",
    "test_nanowell_test_helpers_stay_cheap.py": "the synthetic-plate painter and tile renderer: exact, and cheap",
    "test_nanowell_key_title_fits.py": "the occupancy key's title stays inside its band, however narrow the figure is",
    "test_nanowell_observations_service.py": "the plot tools' nanowell observations, from the Nanowells service",
    "test_nanowell_confluence_reference.py": "confluence against the empty reference well, on a painted scene",
    "test_nanowell_segmenter_reference.py": "the rim-removed count input divided by the empty reference well's template",
    "test_nanowell_masks.py": "the kept cell masks: answered only for the same segmenter input",
    "test_nanowell_count_takes_cellpose_thresholds.py": "the count's flow and cell-prob thresholds, form to Cellpose's call, keyed only when changed",
    "test_nanowell_parallel.py": "A nanowell worker's threads: results in order, one segmenter call at a time, budgets",
    "test_nanowell_tiles.py": "A nanowell well's tiles read from its archive once, or from a node-local copy",
    "test_nanowell_seams.py": "A fused nanowell's image: its holding tile, or a seam tile blended from the tiles covering it",
    "test_nanowell_identity_review.py": "Review honours the identity check's verdicts (NANOWELL_IDENTITY_TRACKER C1-C3)",
    "test_nanowell_rim_focus.py": "Review leaves out a nanowell at a timepoint its own rim was out of focus",
    "test_nanowell_site_table_read.py": "the nanowell focus filter reads its site tables with pyarrow, as pandas did",
    "test_nanowell_focus_filter.py": "the nanowell focus filter (NW_Focus_Pass) reaches every tab and the Cell Gating panel",
    "test_nanowell_identity_view.py": "The Nanowells page's Identity view: distances, blink, side by side, diagnostics (tracker D1-D5)",
    "test_nanowell_identity_check_button.py": "Run identity check: the Identity view's button runs the check and the page re-reads its verdicts",
    "test_nanowell_identity_diagnostics_layout.py": "The Identity view's Diagnostics holds together at every size the plot card takes",
    "test_nanowell_square_calibration.py": "the central square's thresholds calibrated against hand-set anchors and the identity check",
    "test_nanowell_identity_rules.py": "The identity check's verdict rules on hand-built tables (review tracker M3, M4, M6, L17-L19)",
    "test_nanowell_relabel_progress.py": "Validate's nanowell relabel says how far it has got, and streams a cell table",
    "test_nanowell_relabel_judgement.py": "Validate's nanowell relabel clears only the flags it explains, and judges only the timepoints the run flagged",
    "test_a_nanowell_release_keeps_what_it_cannot_see.py": "A nanowell batch releases a well from the remote only on answers the host actually gave (row A4)",
    "test_nanowell_anchor_queue.py": "The QC view's Anchor queue: every timepoint the run left unaddressed, shown one montage …",
    "test_nanowell_array_band.py": "the Array view's controls: Where, the walk in its place, greyed with a reason",
    "test_nanowell_qc_view.py": "The Nanowells page's QC view: every well and timepoint's state, a click on a cell, the queue",
    "test_nanowell_resolve.py": "The QC view's Resolve walk: a click on a problem takes you to it, says what is wrong …",
    "test_an_unaddressed_nanowell_timepoint_offers_its_anchor.py": "A nanowell timepoint the run left unaddressed is named as such, and opens straight onto …",
    "test_an_unaddressed_nanowell_well_is_not_staged_and_never_processed.py": "A nanowell well whose timepoints ran and could not be addressed is partial on Home, not …",
    "test_batch_export_nanowell_mode.py": "Batch Export's Nanowells mode (tracker I4): per export group, the chosen view per metric …",
    "test_nanowell_addressing.py": "Exact address conventions independent of image detection",
    "test_nanowell_anchors_follow_the_dataset_tools.py": "The nanowell anchors set by hand go where the tools put the images …",
    "test_nanowell_array_controls.py": "The Array view's band stays put, its overlays toggle with one button, its labels carry the …",
    "test_nanowell_array_short_canvas.py": "the Array view on a canvas 89, 60 and 30 px tall keeps a positive panel height and its footer (tracker N16); renders a three-site scene with matplotlib, no tiles, no detection",
    "test_nanowell_array_refits_and_position_colours.py": "Two reported Nanowells defects",
    "test_nanowell_batch_release.py": "A batched nanowell run frees each batch's wells on the remote once the batch has ended",
    "test_nanowell_cell_dots.py": "The Array view's Cells layer: a dot at the centre of each cell the run counted (nanowell …",
    "test_nanowell_cell_rows_are_linear.py": "A nanowell well's per-cell rows cost the same per cell at a million cells as at ten",
    "test_nanowell_final_pass.py": "A batched nanowell run's re-anchoring is one parallel pass after the last batch",
    "test_nanowell_cellpose_model.py": "The Cellpose model the nanowell count segments with (nanowell tracker L2)",
    "test_nanowell_completeness.py": "Completeness of a nanowell well is counted in timepoints, the unit of work there (tracker P8)",
    "test_nanowell_contents.py": "Section C: what is inside each nanowell (tracker §3.5, §3.6)",
    "test_nanowell_count_settings_sit_with_segmentation.py": "The nanowell count's own segmentation settings sit in the Segmentation section, shown in …",
    "test_nanowell_crop_cells.py": "The counted cells drawn on every Nanowells crop, as the Array view's Cells layer draws them …",
    "test_nanowell_crop_outlines.py": "Each counted cell's outline drawn over the Nanowells crops",
    "test_nanowell_crop_size_classes.py": "Each cell on a Nanowells crop in its Cell Gating size class's colour",
    "test_nanowell_size_fold_changes.py": "Each size class's count, and their ratio, over the Nanowells Baseline",
    "test_nanowell_outlines.py": "Each counted cell's outline, kept beside a nanowell run's cell table",
    "test_nanowell_concatenate_link.py": "Concatenate of two analysed nanowell datasets joins dataset 2's timepoints onto dataset 1's …",
    "test_nanowell_popout_grid.py": "The **Nanowell crops** pop-out's choice of timepoints, channels and grid shape, and its …",
    "test_nanowell_saves_to_saved_plots.py": "Every Nanowells figure reaches Saved Plots: the site detail, the crop strip and the …",
    "test_nanowell_crop_view.py": "The selected nanowell's crops: the strip under the site detail, and **Pop out**, which …",
    "test_nanowell_dataset_carry.py": "Subset and Merge Plates carry a dataset's nanowell tables (tracker P10b, P10c), driven …",
    "test_nanowell_dataset_tools.py": "Subset, Merge Plates and Concatenate refuse nanowell results they cannot carry, by name; …",
    "test_agent_nanowell_saves.py": "What saving an AI agent's nanowell figure keeps: the whole picture and what was drawn",
    "test_agent_nanowell_page_saves.py": "The Nanowells page's settings an AI agent saves in a dataset, and puts back",
    "test_agent_nanowell_settings.py": "Each setting of the Nanowells page an AI agent gives, held against the page's own figure and test",
    "test_agent_nanowell_view.py": "The array, extremes and gallery pictures an AI agent asks for, held against the page's own",
    "test_agent_nanowell_image.py": "The picture of a nanowell an AI agent asks for by its address, checked pixel by pixel",
    "test_agent_nanowells.py": "The nanowell figure and Rare responders test an AI agent asks for, and how many wells it takes",
    "test_a_saved_plot_keeps_its_observations.py": "Replaying a saved plot of nanowells or cells, whatever Observations is set to by then",
    "test_a_saved_beeswarm_is_read_on_white.py": "The saved Nanowells beeswarm: its heading and medians in dark ink, the hours alone in its heading",
    "test_nanowell_rare_says_what_these_wells_can_show.py": "The Rare responders figure: doses in order, too few wells said as that, room for the HC curves",
    "test_nanowell_default_subset.py": "The Subset a nanowell dataset opens with (ring ≤21, starting cells ≥6), and who keeps their own …",
    "test_nanowell_display_range.py": "The Nanowells page's **Display range**: a *min* / *max* / **Auto** brightness window for …",
    "test_nanowell_values_row.py": "the Display page's Cohort, Baseline and Smoothing lines, and its one Display range row",
    "test_nanowell_display_page.py": "the Nanowells band is Metric, Channel, Subset and Where; every other control is on the Display page and works from it (#1375)",
    "test_nanowell_subset_chip_says_subset_once.py": "the status line's Subset chip names the subset as its figure does, \"Subset: \" once",
    "test_nanowell_status_line.py": "the Nanowells status line: a chip per condition shaping the figure, each opening the page that owns it",
    "test_nanowell_figures_fit_narrow.py": "the Nanowells figures keep their words inside a phone-sized or short figure",
    "test_nanowell_edge_points_vectorised.py": "``nanowell_detect._edge_points`` is vectorised over its rays without changing a bit",
    "test_nanowell_site_rows.py": "Extremes and the Distribution window draw their rows of crops through one renderer",
    "test_nanowell_window_slots.py": "a Distribution window drawn around one well's swarm takes that well, not the wells beside it or the column it grazes",
    "test_nanowell_window_members.py": "the Distribution window's members, every and any, snapping and its sentences, from hand-built models",
    "test_nanowell_subset_label_beside_key.py": "the figure's subset label and the occupancy key's title fitted beside each other, measured in whatever font draws them",
    "test_nanowell_window_gate_detail.py": "a window in the Subset: its Detail page and Remove from subset, through the real page and buttons",
    "test_nanowell_window_page.py": "drawing a Distribution window on the real page: the drag, the band and rings, a click still selecting",
    "test_nanowell_window_popout.py": "the Distribution window in the pop-out: its rows, pages, clicks and controls",
    "test_nanowell_composite_layout.py": "the window's hex composite: one patch per well, tiles by rank on a spiral, pages",
    "test_nanowell_composite_render.py": "drawing the composite: tiles, the missing placeholder, one brightness scale, provenance on click",
    "test_nanowell_window_subset.py": "a Distribution window frozen into the Subset: the window_sites condition, from hand-built tables",
    "test_nanowell_extremes_layout.py": "The Extremes montage laid out to fill its figure, the timepoints it shows chosen, and each …",
    "test_nanowell_fiducial_reason.py": "An unaddressed timepoint says why the central square was refused (tracker F1)",
    "test_nanowell_figures_read.py": "The Nanowells page's figures read at the size they are drawn: type scaled to the panel, …",
    "test_nanowell_footer_under_phone_engine.py": "A Nanowells figure redrawn under the phone's layout engine keeps its whole footer out of the panels",
    "test_nanowell_fixed_cohort.py": "The fixed-cohort option (tracker I8): every line over time follows one set of nanowells",
    "test_nanowell_moving_average.py": "The moving average over time on Distribution and Trajectories (moving_compute)",
    "test_nanowell_brightness_background.py": "Cell fluorescence (mean per cell) is measured above the same background as …",
    "test_nanowell_form_fluor_background.py": "The Analyze form's nanowell fluorescence background, and the Image …",
    "test_nanowell_metric_labels.py": "The Nanowells page's two fluorescence metrics say on every axis whether the …",
    "test_nanowell_fluorescence_channel.py": "Fluorescence on the Nanowells page: the page's own *Channel* control for Brightness and …",
    "test_nanowell_form.py": "The Nanowells section, driven through the real ``AnalyzeTab`` (tracker A1, A2, A3, A5; …",
    "test_nanowell_form_controls_are_specs.py": "The Analyze form's Nanowells section is control specs on the typed state (tracker A4)",
    "test_nanowell_form_grid.py": "The Analyze form's custom plate format (tracker A7) and tile grid for a dataset with no …",
    "test_nanowell_form_registration.py": "The Analyze form's *Reuse registration* field: an earlier nanowell run's output folder …",
    "test_nanowell_form_review.py": "Behaviour of the Nanowells section that a reviewer found missing, each driven through the …",
    "test_nanowell_form_settings.py": "The settings the Analyze form exposes reach the analysis, not just the argv (tracker A2)",
    "test_nanowell_full_montage.py": "The Array view at full resolution: a well's registered montage drawn from the raw tiles, …",
    "test_nanowell_geometry_review.py": "Findings of an independent review of the geometry modules, each reproduced before it was fixed",
    "test_nanowell_lattice.py": "Recover geometry against independently known lattice coordinates",
    "test_nanowell_levels.py": "Bringing a nanowell to the template's levels before dividing by it (``nanowell_measure`` …",
    "test_nanowell_manual_anchor.py": "Anchors set by hand for nanowell wells whose central square the run could not find …",
    "test_nanowell_measure_fast_paths.py": "The measuring's fast paths compute exactly what the code they replaced did",
    "test_nanowell_ownership.py": "Ownership checks calculate seam geometry without using the implementation",
    "test_nanowell_page.py": "The Nanowells page driven through its real builder, worker and canvas, in a minimal shell …",
    "test_nanowell_controls_are_specs.py": "The Nanowells band and Data-page rows rendered from specs, through the real builder",
    "test_every_spec_shows_its_state.py": "every spec-built control shows its state in every home; its one page so far is Nanowells",
    "test_nanowell_goto_every_view.py": "The band's Nanowell box selects, details and frames one nanowell on every view",
    "test_nanowell_distribution_style.py": "The Distribution view's Show (Auto / Beeswarm / Violin) and violin Smoothing, …",
    "test_nanowell_selection_redraws_rings_only.py": "Selecting a nanowell or closing the site detail re-rings the Distribution figure, not rebuilds it",
    "test_nanowell_crop_caption_room.py": "The crop strip's crops start above its caption as matplotlib wraps it, on a bare Agg figure",
    "test_nanowell_page_on_a_phone.py": "The Nanowells page's site detail, crop strip and footer in phone layout, in a minimal shell",
    "test_nanowell_conditions_and_layers_rows.py": "the Conditions page's Match row and ⋯ menu, and the Layers page's check rows and preset rows, each still writing what its control wrote",
    "test_nanowell_subset_fits_a_phone.py": "The Nanowells page's Subset editor at a phone's size, upright and sideways, in a minimal shell",
    "test_phone_nanowell_popout.py": "The nanowell crops pop-out in phone layout covers the phone and closes from its foot",
    "test_nanowell_counts_follow_cell_gating.py": "The Nanowells page counts only the cells Home's Cell Gating includes …",
    "test_nanowell_size_classes.py": "Two labelled size classes, counted per nanowell over the cells Cell Gating keeps …",
    "test_nanowell_size_classes_panel.py": "The size classes through the real controls: typed into Cell Gating's panel …",
    "test_nanowell_saved_subsets.py": "Subsets are named and saved in the dataset, listed in the Subset box and applied from it",
    "test_nanowell_array_hover.py": "Hovering a nanowell on the Array view shows its address, state, counts, focus and place",
    "test_nanowell_count_labels_split_by_size_class.py": "A nanowell's count, in crop captions, hover cards and Corner, split by size class",
    "test_nanowell_array_key.py": "The Array view keys its nanowell outlines: a ring swatch per state in view, with counts",
    "test_nanowell_array_marks_are_distinct.py": "Every cause of a nanowell's exclusion draws its own mark on the Array view",
    "test_nanowell_page_array_layers.py": "The Array view's elements are each turned on and off, and the three views it replaced are …",
    "test_nanowell_page_compute.py": "The Nanowells page's pure layer: the beeswarm geometry and the Distribution model (tracker …",
    "test_nanowell_page_extremes.py": "The Nanowells page's Extremes view: one well's nanowells with the largest and the smallest …",
    "test_nanowell_page_starting_cells.py": "The Nanowells page's *Starting cells* presets of its *Subset*: only the nanowells that held …",
    "test_nanowell_page_views.py": "The Array map, Trajectories, Position and Array QC data, and the nanowell crops (tracker …",
    "test_nanowell_page_views_ui.py": "The Nanowells page's Array, Trajectories and Position views, driven through the real builder,",
    "test_nanowell_pattern_record.py": "The record built from a described grid for a dataset without one (tracker P15)",
    "test_nanowell_plate_diameters.py": "Each well's nanowell diameter against its plate's (tracker F11)",
    "test_nanowell_plate_rigid.py": "Plate transforms tested against an independently evaluated screen rotation",
    "test_nanowell_preview_job.py": "Test detection runs in a child process, so a segmenter that kills its process cannot kill the app",
    "test_nanowell_reads_selected_wells.py": "The Nanowells page reads only the wells it draws",
    "test_nanowell_load_progress.py": "The Nanowells page shows a progress bar while it reads the nanowell tables",
    "test_nanowell_responding_threshold.py": "Fraction responding is counted above a cut the user sets, one per metric, with no default …",
    "test_nanowell_review_data.py": "Review's nanowell data and calculations (tracker Section D), on tables written in the …",
    "test_nanowell_review_load.py": "Review reads what a real nanowell run wrote (tracker D1), and the well loader never reads …",
    "test_nanowell_segment_crops.py": "The nanowell count's segmenter is given a crop around each nanowell, not the whole tile …",
    "test_nanowell_segment_on.py": "What the nanowell count's segmenter is given: the tile as imaged, or the rim-divided tile …",
    "test_nanowell_segmenter_view.py": "What the segmenter is shown, written beside each nanowell's count",
    "test_nanowell_shows_the_rail_plate.py": "Opening the Nanowells page shows the rail plate",
    "test_nanowell_page_variables.py": "The Nanowells page honours the plate's sample variables: Group by, Colour by, Split by and Then by",
    "test_nanowell_statistics.py": "The Nanowells page's Statistics view: wells or groups compared by t-test, Mann-Whitney, KS or Dunnett",
    "test_nanowell_rare_responders.py": "the rare-responder analysis: QC, exceedance / HC / AD calibrated over wells, self-check",
    "test_nanowell_rare_responders_page.py": "the Rare responders test on the real Statistics view, its report and flagged crops",
    "test_nanowell_rare_moving_average.py": "the Rare responders test tests moving averages, excluding what the window leaves",
    "test_nanowell_rare_timepoint_is_the_views.py": "the Rare responders test resolves the page's Timepoint as the sample tests do",
    "test_nanowell_rare_per_nanowell_metric.py": "the Rare responders test keeps the nanowells the sample tests keep for a per-nanowell metric",
    "test_nanowell_rare_reference_values.py": "the exceedance test's fit, z, p and interval against a worked example, and the few-wells caveat",
    "test_nanowell_rare_donor.py": "the Rare responders test per donor: each donor's own control, BH within each donor",
    "test_nanowell_rare_small_design_gate.py": "a small design is detected only when the whole-well relabeling q agrees",
    "test_nanowell_rare_donor_page.py": "the Rare responders test's Donor combo on the real Statistics view",
    "test_nanowell_statistics_pan_zoom.py": "a pan or zoom on the Statistics figure stays; an empty click redraws nothing",
    "test_nanowell_baseline_window_says_why.py": "a Baseline average that can never be complete says so on every view",
    "test_nanowell_subset.py": "The Nanowells page's *Subset*: any number of conditions — starting cells, a metric at a …",
    "test_nanowell_moving_average_is_said.py": "A figure of moving averages says so on its subset line, through the page's controls",
    "test_nanowell_subset_scatter_gates.py": "The Nanowells page's *Subset* can name a gate drawn on the Scatter Plot's …",
    "test_nanowell_subset_row_flags.py": "The Subset's per-timepoint nanowell properties (found, identity, focus, …), read through site_metrics",
    "test_nanowell_synth.py": "Ground-truth geometry is checked independently of the fitting code",
    "test_nanowell_timepoint_hours.py": "A nanowell run's per-cell CSV carries ``timepoint_hours``, as the per-field path's does",
    "test_nanowell_timepoints_are_named_by_their_hours.py": "Array, the pop-out grid and QC name a timepoint by its hours, as the page's controls do",
    "test_nanowell_text_is_legible.py": "Every Nanowells view, drawn through the real page at the desk and a phone's width, draws no text under the caption size",
    "test_playground_nanowell_button.py": "The Playground's Nanowell array buttons, pressed for real, fill the window with the Analyze …",
    "test_playground_nanowell_compute.py": "The Playground's nanowell array search: from one well to the Analyze form's Nanowells settings",
    "test_remote_fetch_nanowells.py": "A nanowell well's tables come back with its other output (tracker P9)",
    "test_test_detection_outlines_can_be_hidden.py": "Test detection's nanowell outlines can be turned off, to see the montage they cover",
    "test_tile_register.py": "Registration, montage and fused crops, checked against tiles rendered from a known array",
}

#: Tests that read the public datasets (Fluo-N3DH-CHO, Fluo-N2DL-HeLa, Fluo-N2DH-GOWT1, tubhiswt-4D, BBBC050). ``scripts/test.sh
#: --public-data``. Today these are the archives' shape checks and the best-focus score on CHO.
PUBLIC_DATA_FILES: dict[str, str] = {
    "test_demo_public_2d.py": "The two 2-D Cell Tracking Challenge samples (HeLa, GOWT1) prepared as the app prepares them and run with the argv Run builds from their suggested settings, all 92 frames of both sequences: detection against the challenge's TRA markers over every frame and segmentation against its hand-drawn masks, each held to a floor a little under what was measured; the tracking flags are checked and then taken off",
    "test_demo_public.py": "Each downloaded sample (CHO, HeLa, GOWT1, BBBC050) prepared as the app prepares it and checked against what the catalogue says it holds; CHO and BBBC050 run with the argv Run builds from the catalogue's suggested settings: CHO's 92 timepoints, its first at the recorded 11 and 9 objects, with all 10 and 4 of the silver truth's nuclei matched at IoU > 0.5, BBBC050's four embryos (eleven timepoints each) matched to the test set's instance labels at IoU above 0.5 at t001, t301 and t501; the tracking flags are checked and then taken off",
    "test_zstack_public_data.py": "The two public archives are the ones recorded (file counts, page counts, shapes, dtype, compression and OME axes, read with tifffile directly), and the fluorescence best-focus score picks the sharpest plane on 19 of 20 CHO frames, with the floor kept and with 5 grey levels removed",
    "test_zstack_public_cho.py": "The CHO stacks as an All-Well dataset (one well, two fields, timepoints t000, t014 and t032 in the short form) built through Zip Loose Folder from multi-page and from per-plane files, run through process_microscopy.py at max, mean, best focus and one plane, each equal to a plate of 2-D images an oracle built from the source pixels with numpy; the 92-timepoint form is a slow case",
    "test_zstack_public_classical_seeding.py": "The classical segmenter seeded in micrometres on CHO (0.202 um pixels): the max projection of sequences 01 and 02 gives 10 and 5 objects against the truth's 10 and 4 (within one), where 5-pixel seeding gave 188 and 64, and a whole volume is a few nuclei and not hundreds, with the nuclei matched to the truth at IoU > 0.5 pinned for the projection (9 of 10, 4 of 4) and the volume (6 of 10, 4 of 4)",
    "test_zstack_public_tracking.py": "Fluo-N3DH-CHO sequence 01 run at the max projection with --track greedy and the general_2d Trackastra model (in its own interpreter, ALLWELL_TRACK_PYTHON), the run's links scored against the challenge's 01_GT/TRA with tests/_ctc_score.py, which imports nothing from the app; the numbers are printed and recorded, not asserted; 5 timepoints in the lane, 20 as a slow case; also holds a whole-volume case, scored on voxels, linked with the ctc model and asserted to say so in the record; skips without Trackastra and its weights",
    "test_zstack_public_volume.py": "Fluo-N3DH-CHO's first timepoints run as a whole volume (classical linked, classical 3d with and without a Z step, StarDist and Cellpose where installed) and the run's 3-D label stacks scored with tests/_ctc_score.seg_score against 01_ST/SEG and 02_ST/SEG and, where a file exists, the one annotated plane of 0x_GT/SEG; the 3d run's matched nuclei at t000 equal the counts test_zstack_public_classical_seeding.py pins for the segmenter called directly, the linked run's are pinned too, per run and per plane, and the fallback run's labels equal the linked run's; the SEG scores are printed and recorded, not asserted",
    "test_zstack_public_ome_suggestion.py": "Convert OME-TIFF suggests one well, one field per well and time-in-position for the tubhiswt-4D file, whose one image has a T axis of 43 timepoints and declares a time lapse",
    "test_zstack_public_ome.py": "The public tubhiswt-4D OME-TIFF set (86 files, one image of 2 channels, 43 timepoints, 10 planes) converted through Convert OME-TIFF once keeping the planes and once projecting them, the kept dataset run at max equal byte for byte to the projected one run with no Z flag (T4's oracle on a file another program wrote), the kept members equal to the source files' own pages in order, and the record stating the Z import and step; the 43-timepoint form is a slow case",
}

#: Remote / HPC tests: ssh, rsync, the remote runner and its batches, Slurm,
#: the bootstrap and the Remotes dialogs. ``scripts/test.sh --remote``.
REMOTE_FILES: dict[str, str] = {
    "test_incremental_force_wells_replaces_rows.py": "A well forced under --incremental ends with the new run's rows, archive, field-quality record and settings record, locally and in a remote fetch, and the plate's other wells are untouched (tracker row P23)",
    "test_remote_volume_runs.py": "A remote whole-volume run's archive (stacked masks, overlay), CSV and plane tags travel through the fetch, retry, listings, reuse and Resume as a 2-D well's do",
    "test_remote_key_derives_the_seeding.py": "The remote client's settings key carries the classical seeding the acquisition record gives (and a volume run's record pixel size), so finished_here, the incremental refusal, the recovery and the checkpoint stamps agree with the key the host recorded",
    "test_zstack_incremental_refusal_remote.py": "An incremental remote run, or one the app made incremental by recovery, never adds to a well measured here with other settings",
    "test_zstack_stacked_planes_refused_remote.py": "Remote staging refuses an archive of one file per Z-plane before it uploads anything",
    "test_remote_unsealed_resume.py": "A remote Resume never downloads a well the host left unsealed, and a CSV is the run's only under its own csv_prefix (tracker P20)",
    "test_remote_keeps_cell_gating.py": "A remote fetch keeps the local cell_gating, its Z stamp and z_previous",
    "test_zstack_record_fetch.py": "A remote fetch keeps the z block's page-0 wells that the host did not measure",
    "test_zstack_remote.py": "A remote run carries the Z options: the argv digest, the post-batch threshold pass's whitelist, the batch argv, the upload estimate, and the incremental refusal's page-0 key",
    "test_zstack_remote_channel_slot.py": "Remote staging keeps a member by the schema's channel slot",
    "test_track_launch.py": "The pipeline starts the tracking step for each finished well, and the flags reach it through the remote command (tracker D1)",
    "test_track_remote_fetch.py": "A tracked remote run's tracking files are fetched with the well, retried at the end of the run and deleted with it (tracker D5)",
    "test_track_finished_note.py":"A tracked remote run says before it uploads how many already-analysed wells will not be tracked (tracker E2)",
    "test_track_tracking_block_fetch.py": "A remote run that does not track keeps the plate's tracking block in the fetched sidecar (tracker C11)",
    "test_a_batched_host_s_blank_copy_is_not_a_setting.py": "A plate a batched host computed against its copy of the blank is finished for a later remote or local run",
    "test_a_finished_remote_rerun_updates_the_plate_record.py": "A remote re-run with nothing to send still records the focus cut and the cell-gating choice, and gates the plate here",
    "test_a_batched_restart_reuses_the_remote.py": "A restarted batched run looks at the remote before it uploads or runs anything",
    "test_a_node_is_asked_for_before_staging.py": "A scheduled run queues its job before the plate is staged and hands it the run once it is ready",
    "test_a_batched_resume_does_not_download_first.py": "A batched resume starts the run at once; wells already here are painted, whatever the …",
    "test_a_batched_subset_run_finds_its_wells.py": "A remote run split into batches can be limited to named wells",
    "test_a_failed_remote_listing_keeps_the_data.py": "A remote command that failed is never read as nothing there: the fetch keeps the well, verify fails closed",
    "test_a_failing_heartbeat_is_reported.py": "A heartbeat that is not reaching the host says so, before the host acts on the silence",
    "test_batch_size_follows_the_workers.py": "A remote Batch size of 0 is one well per worker, counted before the run the way the node counts it",
    "test_the_next_batch_uploads_while_one_runs.py": "A batched run uploads the next batch a well at a time as the current one's wells leave the remote, and stops that upload when the run ends without it",
    "test_a_fetched_record_names_this_computer_s_registration.py": "A remote nanowell run's fetched sidecar names this computer's Reuse registration folder, not the host's copy",
    "test_a_remote_rerun_reuses_registration.py": "A remote nanowell run is sent this computer's stored tile registration and cell masks, and its masks come back",
    "test_a_slow_heartbeat_is_measured_and_tolerated.py": "A heartbeat on a slow shared filesystem is measured, given time to land, and kept out of the busy folder",
    "test_a_stuck_heartbeat_says_where_it_is_stuck.py": "A beat that never returns, and an app that was not running, each leave a line in the run log",
    "test_a_control_command_returns_at_its_timeout_on_windows.py": "A timed-out ssh control command returns at its timeout on Windows, though a process it started holds its pipes",
    "test_agent_node.py": "A node an agent keeps: asking, waiting, ending, giving back, against the stand-in scheduler",
    "test_agent_storage.py": "What All-Well keeps on a host, listed and deleted for an agent, with the real scripts",
    "test_agent_connection.py": "The tests of a saved connection for an agent: ssh, the scheduler and the kept node, against stand-ins",
    "test_agent_node_runs.py": "Which node an agent's run goes to: the one the agent keeps, or the person's, with a run on it",
    "test_agent_run_remote.py": "An agent's run on a saved connection: which there are, a host that wants a sign-in, and a Slurm run on the stand-in cluster",
    "test_a_run_stream_has_its_own_connection.py": "A run's output stream rides a connection of its own, never the shared master",
    "test_a_forced_well_keeps_the_plate_s_reuse.py": "Forcing one well redoes it; the run's address and re-attach stay the plate's",
    "test_a_launch_runs_one_copy_of_the_job.py": "A launch runs one copy of the job, however many tasks the environment asks srun for",
    "test_a_lost_batch_driver_is_not_a_stop.py": "A batch driver that went away is a failure with a reason, not the user's Stop",
    "test_a_lost_batch_handoff_is_noticed.py": "A batch handed to the batch driver either reaches it, or the run says it did not",
    "test_a_remote_cleanup_says_what_it_removed.py": "A remote cleanup says what it removed; a batch that cannot be pruned does not run",
    "test_a_remote_run_end_to_end.py": "A remote run, driven end to end against a host that really has a filesystem",
    "test_a_remote_run_keeps_the_mac_awake.py": "A remote run holds caffeinate from its start to its end, on macOS only",
    "test_a_remote_run_on_a_standin_cluster.py": "The app's remote path and the real remote side as a pair — srun, driver, conda guard, the pipeline — with faults on cue (tracker P1)",
    "test_a_remote_run_over_a_failing_link.py": "The same pair over a link whose nth ssh fails or one call hangs: correct or visibly failed (tracker P1)",
    "test_a_run_on_a_granted_node_is_a_step.py": "While a node is granted a run launches as a step of it: plainly, with a job.step sidecar, announcing no queue wait",
    "test_a_run_claims_the_granted_node.py": "A run claims the granted node one at a time, waits for it and asks for none of its own, and gets a fresh one when it would outlast the limit",
    "test_a_crashed_windows_claim_is_taken_over.py": "A claim on the granted node left by a crashed All-Well on this computer is taken over at once, unless its run's step is still on the node",
    "test_a_queued_granted_node_overlaps_the_upload.py": "A run claims a granted node that is still queued at once, uploads the plate meanwhile, and waits for the grant only at launch",
    "test_quitting_gives_back_the_granted_node.py": "Quitting releases the nodes this window asked for, only stops beating for one it found, and cannot hang on a silent host",
    "test_remote_node_indicator_reads.py": "The granted node keeps the state its host last reported, which the window header's indicator reads; a release forgets it only when no node of the user's is left",
    "test_manage_remotes_granted_node.py": "Manage Remotes' Granted node panel: Request, Release (asking first while a run uses the node), Test the node, and finding a node already granted",
    "test_a_run_keeps_its_node.py": "A run asks for the node that stays when it fails, in the window as for an agent, unless the connection says not to",
    "test_a_failed_run_is_rerun_on_the_same_granted_node.py": "Request a node, run, fail, run again: the same node, no second allocation, and the end of a run never cancels the node",
    "test_a_run_never_cancels_the_granted_node.py": "A run on a granted node ends its own step; no cancel, probe, sweep or clean-up of a run releases the node",
    "test_handshake_clear_never_removes_a_directory.py": "Clearing a batched run's handshake files: only files directly in the run dir, and rm -f so no directory can go",
    "test_remote_commands_cannot_run_cut.py": "Every remote command line packed and every bash -s script grouped, so a cut or re-parsed one runs nothing; no rm outside the staging dir",
    "test_remote_hold_finds_slurm.py": "Requesting a granted node on a host whose Slurm tools are not on the control shell's PATH: the prelude that finds them, for every control script",
    "test_remote_hold_request.py": "Requesting a granted node: the sbatch sent, the queue wait, the boot retry, and giving the node back",
    "test_a_long_queue_wait_survives_a_host_that_does_not_answer.py": "A granted-node request still queued keeps waiting through a look the host did not answer, instead of cancelling the job",
    "test_remote_hold_script.py": "The granted node's hold script, run under sh: release, idle, app-gone and time-limit endings, and what must not end it",
    "test_a_remote_run_says_how_it_ended.py": "A remote run says what ended it, and calls its job closed only once the host confirms it",
    "test_a_silent_remote_stream_is_noticed.py": "A remote run quiet for twenty minutes outside a queue wait is said and checked with the host",
    "test_a_remote_suspend_winds_the_run_down.py": "A remote Suspend asks the pipeline to wind down; it does not kill the session",
    "test_a_resume_keeps_checkpoints_when_the_blank_moves.py": "A resumed batched run keeps its wells' part-way checkpoints though the blank's path changed",
    "test_a_resumed_remote_run_downloads_before_uploading.py": "Resuming a remote run downloads what the server finished; it never re-uploads it",
    "test_a_retry_keeps_the_staged_batches.py": "A batched run that dies before its node boots does not re-send its uploads",
    "test_a_run_reserves_its_node.py": "A scheduled run asks Slurm for its node to itself (--exclusive) unless the Remotes dialog says not to",
    "test_a_second_incremental_remote_run_does_its_work.py": "A resumed remote run must run the groups it uploaded, however often it resumes",
    "test_a_slow_merge_does_not_hold_the_next_download.py": "One well's merge does not hold the next well's download — or anyone's remote copy but its own",
    "test_a_starved_slurm_job_says_so.py": "A Slurm job given one core of a big node says so in the run log",
    "test_a_stop_mid_download_leaves_nothing_broken.py": "A Stop part-way through a download leaves a truncated zip; the next attempt replaces it, …",
    "test_a_subset_run_resumes_only_its_wells.py": "A run limited to named wells resumes only those wells, so an unrelated unfinished run does …",
    "test_a_vanished_app_suspends_the_batch_in_flight.py": "An app that disappears while a batch is running hands the node back",
    "test_a_verified_run_cleans_its_earlier_attempts.py": "Auto-delete after a verified run removes earlier attempts, never a live job's or held wells",
    "test_acquisition_remote_transport.py": "Metadata reaches scoped uploads and changes cache identity without pixel edits",
    "test_an_allocation_belongs_to_the_run_that_made_it.py": "A scheduler job is cancelled only by the run that asked for it; a resume checks earlier attempts",
    "test_analyze_background_remote_ui.py": "Analyze-tab UI grouping regressions (runs headless / offscreen Qt)",
    "test_analyze_run_target_is_the_users_choice.py": "Audit U2 — \"Run on:\" keeps the target the user picked",
    "test_track_remote_guard.py": "A tracked remote run gets its tracking interpreter from the launch guard, and an unready env never stops it",
    "test_launch_script.py": "A batched launch is a script written to the run directory and a short command that sources it",
    "test_batch_driver.py": "One Slurm allocation for every batch, instead of one per batch",
    "test_batched_empty_well_correction.py": "Empty-well correction has to reach every batch, from one upload",
    "test_batched_remote_returncode.py": "Audit E1 — a crashed batched remote run must NOT report success",
    "test_batched_remote_teardown.py": "Audit X10 / E20 — batched-remote teardown safety",
    "test_batched_run_progress.py": "Run progress over a batched remote run must count wells, not markers",
    "test_bootstrap_cellpose_env.py": "The bootstrap creates, probes and installs the ``allwell-cellpose`` env beside ``allwell``",
    "test_bootstrap_env_repair.py": "Bootstrap can rebuild an environment whose creation failed part-way",
    "test_bootstrap_frozen_dispatch.py": "Guardrail: the remote-bootstrap subprocess must use the frozen dispatch",
    "test_bootstrap_lib_key.py": "Tests for services/remote_bootstrap (v5.2.2 additions)",
    "test_bootstrap_log_retention.py": "Audit X15 — bootstrap logs must not grow without bound",
    "test_bootstrap_probes_every_requirement.py": "A re-bootstrap installs whatever the remote env is missing, not only TensorFlow",
    "test_default_remote_index.py": "Pure test for the Analyze 'Run on:' default-selection helper",
    "test_fetch_builds_a_runnable_launcher.py": "Fetch turns a JupyterHub profile into a launcher srun can run",
    "test_fetch_materialize_atomic.py": "Audit X2 / X9 / E14 — remote-fetch robustness",
    "test_fetch_reports_what_it_is_doing.py": "The plate and the log must agree about where a well's download is",
    "test_force_reprocesses_a_remote_run.py": "Force reprocess all wells reprocesses all wells on a remote run",
    "test_jupyterhub_profiles.py": "Tests for JupyterHub compute-profile discovery in services.remote_config",
    "test_merge_into_gz_csv.py": "A downloaded partial merges straight into the well's ``.csv.gz`` — fast, never plain on disk",
    "test_the_app_never_picks_windows_builtin_ssh.py": "Windows' built-in ssh is the last resort, never the choice while another exists, and the run log names the ssh used",
    "test_one_known_hosts_file_on_windows.py": "On Windows every ssh the app starts reads one known-hosts file, so a changed host key is …",
    "test_only_wells_remote.py": "``--only_wells`` on a remote run: only the subset is sent, and the host is",
    "test_reattach_makes_its_own_run_dir.py": "A re-attached run still needs the directory its *own* control files live in",
    "test_remote_allocation_overlap.py": "Ask the scheduler for a node while the plate is still uploading",
    "test_track_env_readiness.py": "A host is ready for cell tracking only when the Cellpose env is ready, the tracking install did not fail and the self-test passed on what is installed",
    "test_track_env.py": "Cell tracking's requirements file, probe and install step live apart from the Cellpose env, so a failed install leaves Cellpose ready",
    "test_remote_cellpose_env.py": "A Cellpose run on a remote host uses the ``allwell-cellpose`` env when the host has it, …",
    "test_remote_conda_env.py": "The remote run resolves — and checks — the conda environment it will use",
    "test_remote_config.py": "Tests for services/remote_config.py",
    "test_remote_config_writer.py": "Tests for services.remote_config.write_remote / delete_remote",
    "test_remote_dialog.py": "Smoke tests for analyze.remote_dialog (v5.1.0)",
    "test_remote_dialog_defects.py": "Audit U4, U5, U9, U10, U11, U14, U15, U16 — the Manage Remotes dialogs",
    "test_remote_dialogs_follow_the_design_language.py": "The Manage Remote Servers dialogs and the windows under them: title, cards, one primary, the foot (#1375)",
    "test_remote_env_readiness.py": "A remote env is ready when the bootstrap's install did not fail and the pipeline's modules import",
    "test_a_stop_does_not_strand_a_fetched_wells_marker.py": "A Stop between a well's output and its settings marker must not leave it marked unknown (tracker H20)",
    "test_remote_fetch_freshness.py": "A remote run has to prove it replaced the output it was told to replace",
    "test_remote_fetch_verification.py": "What a remote run's fetched output must prove before the remote copy goes",
    "test_remote_incremental.py": "Client-side incremental split for remote runs",
    "test_remote_input_scan_cost.py": "Starting a remote run must not stat every image in a FLAT plate",
    "test_remote_process.py": "The single-launch remote process keeps its promises to the Fetcher",
    "test_remote_runner_facade.py": "The remote runner's facade is its ``__all__``, and nothing else is reached",
    "test_remote_scratch_dir.py": "The pipeline's scratch volume on the remote is a per-host setting",
    "test_remote_spawn_phases.py": "What ``RemoteRunner.spawn`` leaves behind for the rest of the run",
    "test_remote_staging.py": "Local input staging cleans up after itself, on success and on failure",
    "test_remote_scripts_parse_on_old_bash.py": "Remote scripts parse on bash before 5.2: no bare case pattern inside $( )",
    "test_storage_through_a_real_remote_run.py": "The storage hooks through a real RemoteRunner.spawn / verify_and_cleanup against the fake host",
    "test_remote_storage.py": "The remote staging folders: labels, the listing, deletion and expiry, run in real bash",
    "test_remote_storage_liveness.py": "A folder something still needs is never deleted: each in-use and integrity rule, with stand-in squeue/stat/date/rm",
    "test_remote_storage_is_confined.py": "The storage scripts delete nothing but a run or dataset folder, against a sandbox of decoys",
    "test_remote_storage_dialog.py": "The Manage Remotes Storage browser, driven through its buttons against a local staging tree",
    "test_phone_remote_windows.py": "The Remotes dialogs in phone layout: every button whole and reachable, a Close on screen",
    "test_remote_transit_volume.py": "A remote run must not write to the home volume",
    "test_remote_write_retry.py": "The remote client's own writes survive a transient storage fault",
    "test_rsync_retry.py": "Tests for the v5.1.1 rsync retry helper",
    "test_run_journal_reattach.py": "Re-attaching a remote run to the output directory a previous one recorded",
    "test_scheduler_probe.py": "The Remotes dialog's scheduler test runs through the real launch path",
    "test_srun_boot_retry.py": "The ``srun`` wrapper prefers awake nodes and retries a node that fails to boot",
    "test_ssh_key_setup.py": "Tests for services.ssh_key_setup (v5.2.1)",
    "test_staged_archives_key_the_same.py": "A retry of an unchanged plate keys its staged upload the same; a changed image or channel list keys it anew",
    "test_staging_rewrite_reasons.py": "Why an upload rewrites a well archive, and when it should not bother",
    "test_stop_never_waits_on_a_remote_upload.py": "Stop, pressed while a remote run is still uploading, answers at once",
    "test_stream_rsync_retry.py": "Audit A11 — the shared streaming-rsync retry loop",
    "test_the_launch_command_survives_the_command_line.py": "The launch command reaches the remote intact from a Windows client",
    "test_the_remote_link_fails_fast.py": "A bad link to the remote is noticed, retried or reported — never waited on",
    "test_the_slurm_job_indicator.py": "The Analyze pane's Slurm-job indicator: lit only while a job is open",
    "test_the_srun_wrapper_keeps_a_started_run.py": "The srun wrapper never replays a started run, enforces Max queue wait, refuses output redirection",
    "test_transient_progress_lines.py": "Transfer progress is live state, so it does not go in the log",
    "test_upload_rail_counts_wells.py": "The Upload rail counts wells that are on the remote, not rsync's chatter",
    "test_what_a_run_uses_on_the_remote_stays_put.py": "What a run is using on the remote is not changed or deleted under it",
}


#: Files that are prose and nothing else: no module imports them, and the app reads
#: only the manual (``ui/help_topics.py``). A change confined to these and
#: ``version.py`` is **docs-only**, and ``scripts/change_scope.py`` narrows the fast
#: lane to the tests that read them. A ``.md`` file outside this list (under
#: ``_Docs/design/``, say) is not here because nothing has checked that no build or
#: test consumes it; a change to it runs everything, which is the safe direction.
DOCS_ONLY_PATTERNS: tuple[str, ...] = (
    r"^_Docs/Markdowns/[^/]+\.md$",
    r"^CLAUDE\.md$",
    r"^tests/FAST_LANE\.md$",
)

#: The 3-D view drawn with real OpenGL (Mesa's software renderer on Xvfb). ``scripts/test.sh --gl``.
GL_FILES: dict[str, str] = {
    "test_view_3d_gl.py": "The 3-D view on real OpenGL: the graphics check passes under xcb with llvmpipe and refuses OpenGL 1.4 (MESA_GL_VERSION_OVERRIDE) without the app's process crashing; through the real Segmentation page builder the window draws a non-blank image, the cells' surfaces in the outline colour and the focused one in the accent, shrinks a field past a forced 3-D texture limit, a synthesised click selects the front cell, the camera keeps the angle turned to through a new read of the field and an open resets it, and five opens and closes and a quit with the window open exit cleanly",
}


#: The one file whose sole change is **version-only**: no test can be affected by
#: the number. Pull requests no longer move it; ``version-bump.yml`` does, on main.
VERSION_FILE = "version.py"


#: The harness files every gate watches by name: how the lanes are run and with which packages. Four more harness
#: files are compared rather than matched, in ``scripts/lane_needed.py``: this file (a gate runs only when its own
#: rosters, patterns or entry points change), ``pyproject.toml`` (only when its ``[tool.pytest]`` table does),
#: ``tests/conftest.py`` (a hook, an autouse fixture, or a fixture one of the gate's tests asks for) and
#: ``.github/workflows/ci.yml`` (only the lane's own job, or what the workflow sets for every job).
#: ``scripts/lane_needed.py`` and ``scripts/change_scope.py`` are absent on purpose: they decide which lanes run,
#: no gated test runs them, and their own tests are in the fast lane.
_HARNESS = (
    r"^scripts/test\.sh$",
    r"^tests/requirements-dev\.txt$",
)

#: Gate name -> (the rosters it runs, the harness paths that trigger it). Nothing else is listed:
#: ``scripts/lane_needed.py`` follows a changed definition through every module that imports it to the roster
#: files, and reads from the roster files themselves which files they name by path (the pipeline they run, the
#: launcher source they check, the requirements they parse). A pattern added here must be anchored: an unanchored
#: word (``ssh``, ``bootstrap``) also names files that have nothing to do with the gate.
GATES: dict[str, tuple[tuple[dict[str, str], ...], tuple[str, ...]]] = {
    "nanowell-e2e": (
        (NANOWELL_E2E_FILES,),
        _HARNESS,
    ),
    "nanowell-features": (
        (NANOWELL_FEATURE_FILES,),
        _HARNESS,
    ),
    "remote": (
        (REMOTE_FILES,),
        _HARNESS,
    ),
    "public-data": (
        (PUBLIC_DATA_FILES,),
        _HARNESS + (r"^util/public_archives\.py$", r"^util/public_data\.py$"),
    ),
    "gl": (
        (GL_FILES,),
        # Two reaches the import graph does not make. The lane's tests reach the window and the Segmentation page's stack reader
        # only through ``registry.py``'s service factories, which name a module and an attribute as strings, and the graph follows
        # the names a changed definition's importers take, so a change inside ``canvas_view``, ``controller``, ``volume_compute``
        # or ``_side_views_page.read_stack`` reached no roster file (measured: with these two patterns removed, each of those
        # changes selected nothing). ``_view_3d_entry`` needs no pattern: the graph reaches it through the page builder the lane's
        # child process drives. ``tests/test_gl_lane_triggers_cover_the_3d_view.py`` holds that every service the 3-D view calls
        # resolves to a module these patterns match, and that each pattern still matches a file.
        _HARNESS + (r"^tests/requirements-gl\.txt$", r"^review/features/view_3d/[^/]+\.py$",
                    r"^review/features/image_browser/review_image/_side_views_page\.py$"),
    ),
}



#: How a conftest autouse fixture uses an application name (:data:`AUTOUSE_SEAMS`).
#: ``REPLACED``: the fixture puts a stand-in in its place for the test and never runs the original, so nothing the
#: original does can change what any test is given. ``CALLED``: the fixture calls it, reads it or writes it, so a
#: change to what it does changes what every test is given.
#: ``BY_NAME``: the fixture finds an object of the class on a live thread, by the class's name, and reads or calls
#: the attribute on it (``_RUN_THREAD_OWNERS``). No import leads there, so the row says which lanes run whole.
REPLACED = "replaced"
CALLED = "called"
BY_NAME = "found by name"

#: Every application name the hooks and autouse fixtures of ``tests/conftest.py`` touch, by module, with how and why.
#: Every test receives those fixtures, so ``scripts/lane_needed.py`` once ran each lane whole for any change that
#: reached one of them by name, and a three-line rule in ``ui/theme.py``'s touch style sheet ran all five gated
#: lanes and the fast lane whole. But a fixture is one more caller of the module, not a way for the whole module to
#: reach every test. With this roster the selector runs a lane whole only when a ``CALLED`` name here is among the
#: names the change affects in that module, or when the module changed in a way that cannot be narrowed (a new
#: statement at its top runs when a fixture imports it); any other change to the module is followed through its
#: importers like a change to any module. A module that is not listed still runs every lane whole when it reaches
#: such a fixture.
#:
#: A ``BY_NAME`` row is keyed ``Class.attribute`` and is ``(BY_NAME, why, lanes, definitions)``: the lanes (keys of
#: :data:`LANE_FLAGS`) it runs whole, and the member names of the module whose change counts as a change to the
#: attribute. A method is its own definition; an instance attribute is also made by ``__init__``. The other lanes
#: select per file. A module whose rows are all ``BY_NAME`` is otherwise treated as a module with no row: a change
#: that cannot be narrowed is followed through its importers, and runs a lane whole when it reaches a hook or an
#: autouse fixture by import. Two changes a method's row does not see: a change to only the class's header (a base
#: class, a decorator), and a change to code the method reaches through another object (``Fetcher.cancel`` calls
#: ``self._placer.cancel()``). They select per file, unless they also reach ``__init__``, which an attribute's row
#: counts (``Placer`` is built there).
#:
#: ``tests/test_autouse_seams_are_declared.py`` reads the real conftest and fails on a name its fixtures touch that
#: is missing here, on a row they no longer touch, and on a ``REPLACED`` row for a name a fixture calls.
_RUN_THREAD_LANES = ("remote",)
_RUN_THREAD_WHY = ("; the remote lane runs whole, where most tests that create these objects are. The fast, "
                   "nanowell-features and nanowell-e2e lanes also hold some, and those are selected per file")
_INIT_WHY = ". __init__ makes the attribute, so a change to it counts"
AUTOUSE_SEAMS: dict[str, dict[str, tuple]] = {
    "services/remote_fetch.py": {
        "Fetcher.cancel": (BY_NAME, "_stop_live_run_threads calls it on a fetcher a test left running"
                           + _RUN_THREAD_WHY, _RUN_THREAD_LANES, ("cancel",)),
        "Fetcher._stop": (BY_NAME, "_live_run_threads reads it to tell a leak from a thread on its way out"
                          + _INIT_WHY + _RUN_THREAD_WHY, _RUN_THREAD_LANES, ("_stop", "__init__")),
        "Fetcher._sidecar_done": (BY_NAME, "_live_run_threads reads it to tell a leak from a thread on its way out"
                                  + _INIT_WHY + _RUN_THREAD_WHY, _RUN_THREAD_LANES, ("_sidecar_done", "__init__")),
    },
    "services/remote_heartbeat.py": {
        "_UploadHeartbeat.stop": (BY_NAME, "_stop_live_run_threads calls it on a heartbeat a test left beating"
                                  + _RUN_THREAD_WHY, _RUN_THREAD_LANES, ("stop",)),
        "_UploadHeartbeat._stop": (BY_NAME, "_live_run_threads reads it to tell a leak from a thread on its way out"
                                   + _INIT_WHY + _RUN_THREAD_WHY, _RUN_THREAD_LANES, ("_stop", "__init__")),
    },
    "core/app_settings.py": {
        "app_settings": (REPLACED, "_settings_go_to_a_scratch_file and its session twin point the settings store at "
                                   "a scratch file by replacing this function; the real one never runs in a test"),
    },
    "services/run_journal.py": {
        "index_path": (REPLACED, "_isolated_run_journal_index replaces it with a scratch path"),
    },
    "widgets/menu_exec.py": {
        "exec_menu": (REPLACED, "_no_modal_dialogs replaces it with a function that fails the test"),
    },
    "ui/theme.py": {
        "touch_unit": (CALLED, "_layout_state reads it before and after each test to find a touch unit left on"),
        "set_touch_unit": (CALLED, "_give_layout_state_back calls it to put the desk back after a leak"),
        "refresh_legacy_palette": (CALLED, "_give_layout_state_back calls it after putting the colour tokens back"),
        "Colors": (CALLED, "_colour_tokens copies the class's tokens and _give_layout_state_back writes them back. A "
                           "token's value is data the copy carries whatever it is, and a changed token does not "
                           "name the class; a changed method or base of the class does"),
    },
    "core/phone_layout.py": {
        "is_on": (CALLED, "_layout_state reads it before and after each test to find phone layout left on"),
        "_state": (CALLED, "_give_layout_state_back clears its flag without notifying listeners"),
    },
}

#: The flag of ``scripts/test.sh`` that runs each lane. ``scripts/lane_needed.py`` finds a lane's job in
#: ``.github/workflows/ci.yml`` as the one job that runs the script with this flag, and runs the lane whole for a
#: change to that job or to what the workflow sets for every job, not for a change to another lane's job.
LANE_FLAGS: dict[str, str] = {
    "fast": "--no-ui",
    "nanowell-e2e": "--nanowell",
    "nanowell-features": "--nanowell-features",
    "remote": "--remote",
    "public-data": "--public-data",
    "gl": "--gl",
}

#: The workflow that runs the lanes on a pull request, compared a job at a time (:data:`LANE_FLAGS`).
CI_FILE = ".github/workflows/ci.yml"

#: How many jobs CI splits its fast lane across. One job ran out of its 20-minute cap: the lane alone takes about
#: 13 minutes on a runner, and installing Qt's system libraries took from under a minute to ten, so a slow mirror
#: left the lane too little time. Each job runs the files ``shard_of`` gives it (``ALLWELL_SHARD=k/N``, read by
#: the collection hook in ``tests/conftest.py``).
FAST_LANE_SHARDS = 2


def shard_of(name: str, shards: int) -> int:
    """The shard, 1 to ``shards``, that runs the test file named ``name`` (its basename).

    Decided by a hash of the name alone, so a file stays in the same shard whatever else a branch adds or selects,
    and every file is in exactly one. Over the fast lane's files the two halves measured 9,670 and 9,782 tests.
    """
    return zlib.crc32(name.encode("utf-8")) % shards + 1


def parse_shard(value: str) -> tuple[int, int] | None:
    """``"k/N"`` as ``(k, N)``; ``None`` for an empty value. Anything else is an error, never a silent whole lane."""
    if not value:
        return None
    k, _, n = value.partition("/")
    if not (k.isdigit() and n.isdigit() and 1 <= int(k) <= int(n)):
        raise ValueError(f"ALLWELL_SHARD must be k/N with 1 <= k <= N, got {value!r}")
    return int(k), int(n)
