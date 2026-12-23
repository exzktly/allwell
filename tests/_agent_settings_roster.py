"""Every control of the app that holds a value and that no agent request offers, for
``tests/test_agent_settings_cover_the_app.py``: the row of the agent tracker that owes it, or the reason there is none.

An id is as ``tests/_agent_settings_scan`` reads it off the source, with ``*`` for a computed part. The controls of the six
plots are not here: they are offered, or their reason is in ``review/features/agent/_settings_pages.py``. A row that offers
a page's controls takes that page out of :data:`OWED`.
"""

from __future__ import annotations

from tests._spec_pages import _drop_the_entries_of_a_feature_that_is_not_in_the_build as _drop_absent

#: ``{row: {module: ids}}``.
OWED: dict[str, dict[str, str]] = {
    "AG26": {
        "review.features.nanowell._layers_controls": (
            "layer_* layer_colour"),
        "review.features.nanowell._section_controls": (
            "array_image array_image_channel array_notes array_overlays array_positions control crop_cells "
            "crop_metrics dist_bins dist_show dist_smooth extremes_n goto identity_colour identity_mode "
            "image_channel popout_colour popout_corner popout_labels popout_layout popout_metrics popout_order "
            "popout_sort popout_source qc_per_well qc_wells queue_per_well rare_direction rare_donor rim_focus "
            "rim_pct stats_test stats_unit subset_choice"),
        "review.features.nanowell._subset_controls": (
            "subset_match subset_name subset_saved"),
        "review.features.nanowell.controls": (
            "axis baseline baseline_moving channel cohort metric moving moving_kind popout_channels popout_tps "
            "responding timepoint well"),
        "review.features.nanowell.display_range_view": (
            "display_range_value"),
        "review.features.nanowell.qc_view": (
            "nw_qc_problem"),
    },
    "AG27": {
        "review.features.home.cell_gating.optimizer_view": (
            "opt_baseline opt_channel opt_control opt_ctrl_op opt_max opt_min opt_order opt_steps opt_t0_op "
            "opt_timepoint opt_weight opt_well_a opt_well_b"),
        "review.features.qc.controls": (
            "qc_* qc_border_cells qc_enabled qc_flagged_fields qc_focus_min qc_soft_cells"),
        "review.features.stats.controls": (
            "channel control property statistic test timepoint var_a var_b"),
    },
    "AG28": {
        "analyze.bg_map_controls": (
            "bg_map_mode"),
        "analyze.dialog_controls": (
            "zmeasure_* zmeasure_quick"),
        "analyze.form_controls": (
            "analyze_cellpose_cellprob analyze_cellpose_diameter analyze_cellpose_flow analyze_cellpose_model "
            "analyze_cellpose_nuclei_channel analyze_channel_*_name analyze_channel_*_role "
            "analyze_classical_foreground analyze_classical_seeds analyze_cytoplasm analyze_expected_nucleus_um "
            "analyze_filename_schema analyze_min_nucleus_area analyze_run_on analyze_seg_channel "
            "analyze_seg_method analyze_stardist_nms analyze_stardist_prob"),
        "analyze.nanowell_controls": (
            "analyze_plate_type"),
        "analyze.qc_controls": (
            "analyze_shape_metrics"),
        "analyze.z_stack_controls": (
            "analyze_z_range"),
        "datasets.core.packed_form": (
            "packed_cols packed_destination packed_direction packed_experiment packed_fovs packed_origin "
            "packed_rows packed_serpentine packed_source packed_stride packed_well_source packed_workers "
            "packed_z_import packed_z_stride"),
    },
}

#: ``{module: (why, ids)}`` of a page no agent request works on.
NO_REQUEST: dict[str, tuple[str, str]] = {
    "analyze.dialog_controls": (
        "how long run files are kept on a computer.",
        "storage_expire_days storage_host_days"),
    "analyze.tracking_env_controls": (
        "where a program is on this computer.",
        "loctrack_path"),
    "datasets.concatenate.controls": (
        "joins two datasets in time: plan_concatenate has fields of its own for it.",
        "concat_dataset1 concat_dataset2 concat_destination concat_gap"),
    "datasets.import_loose.controls": (
        "groups loose image files into wells: plan_conversion has fields of its own for it.",
        "loose_destination loose_in_place loose_source"),
    "datasets.job_queue.controls": (
        "a filter of the runs list, and whether the window opens a result.",
        "recipe_open_result runs_recipe_filter"),
    "datasets.merge_plates.controls": (
        "merges two plates: plan_merge_plates has fields of its own for it.",
        "merge_dataset1 merge_dataset2 merge_destination merge_remap merge_remap_origin"),
    "datasets.ome_import.controls": (
        "converts OME files: plan_conversion has fields of its own for it.",
        "ome_cols ome_destination ome_direction ome_flip_x ome_flip_y ome_fovs ome_frame_order ome_origin "
        "ome_rows ome_snake ome_source ome_stride ome_workers ome_z_import ome_z_stride"),
    "datasets.subset.controls": (
        "copies part of a dataset: plan_subset has fields of its own for it.",
        "subset_destination subset_in_place subset_schema subset_separator subset_source"),
    "datasets.validate.controls": (
        "the folder to check, which validate_dataset takes itself.",
        "validate_dataset"),
    "datasets.watch_folder.controls": (
        "starts runs by itself as files arrive; an agent starts one with the person's approval.",
        "watch_folder watch_give_up_hours watch_quiet_minutes watch_require_change"),
    "review.core.z_bar_view": (
        "which plane an image page shows; field_image takes one itself.",
        "z_bar_show"),
    "review.features.batch_export.controls": (
        "Batch Export writes files for many figures at once; draw_plot and save_plot make one.",
        "axes_*_* axes_*_included axes_*_scale cell_rows cluster display fc_baseline fc_control fit_bottom "
        "fit_model fit_top fmt hist_bins multi_tp nw_axis nw_baseline nw_baseline_moving nw_cohort nw_cut_* "
        "nw_metrics nw_moving nw_moving_kind nw_subset nw_timepoint nw_view out_dir pool_reps profile sc_* "
        "sc_agg_xlog sc_agg_ylog sc_color_tp sc_gates sc_layout sc_split_tp series timepoints to_deck "
        "to_files to_gallery violin_smooth x_var"),
    "review.features.cell_inspector.controls": (
        "looks at one cell's image.",
        "channel show_neighbours"),
    "review.features.home.groups.controller": (
        "the name of a group, which save_groups gives.",
        "name"),
    "review.features.home.groups.controls": (
        "how a click makes groups; save_groups takes the groups themselves.",
        "iter_order pair_dir rep_size"),
    "review.features.home.sample_map.controls": (
        "which layer the sample map page shows.",
        "layer"),
    "review.features.home.variables.controls": (
        "a sample variable's name, kind and unit, which save_groups gives.",
        "var_kind var_name var_unit"),
    "review.features.image_browser.cell_browser.controls": (
        "how cell images are shown.",
        "boundaries cb_lut_* cb_tint_* image page_size spot_counts tile_mode"),
    "review.features.image_browser.image_table._cell_controls": (
        "how a table of images is shown.",
        "cell_* cell_col cell_row"),
    "review.features.image_browser.image_table._output_controls": (
        "how a table of images is written to a file.",
        "image_table_movie_fmt image_table_movie_fps image_table_movie_size image_table_movie_time "
        "image_table_output"),
    "review.features.image_browser.image_table.controls": (
        "how a table of images is shown.",
        "cell_gap cell_pad col_group_gap dpi gallery_quality group_font_pt label_bg label_cells label_color "
        "label_font_pt label_font_px label_img_corner label_mode pad_inches pixel_size_um row_group_gap "
        "scale_bar_cells scale_bar_color scale_bar_img_corner scale_bar_label scale_bar_show "
        "scale_bar_thickness_px scale_bar_um show_titles title_fontsize transparent_bg"),
    "review.features.image_browser.playground.controls": (
        "tries segmentation on one image; a run's own settings are AG28's.",
        "background bgwell binary channel colors fft_small flatfield fov lut_max lut_min mesh_ratio "
        "mesh_sigma overlay qc_max qc_min radius seg_live seg_nms seg_prob side_mode side_views stage "
        "threshold timepoint"),
    "review.features.multivariate.controls": (
        "the Multivariate page, which no request draws.",
        "cluster_count cluster_method color_by corr_view dimred_method facet_agg facet_col facet_row "
        "facet_value features linkage standardize timepoint"),
    "review.features.preview._frame_scope_controls": (
        "which images are shown.",
        "*_*"),
    "review.features.preview.controls": (
        "how images are shown.",
        "binary color_* layers lut outline side_follow stage"),
    "review.features.saved_cells.controls": (
        "the lists of saved cells, which no request makes.",
        "exclude highlight rename"),
    "review.features.smfish.controls": (
        "the smFISH page, which no request draws.",
        "channel fov lut_max lut_min overlays threshold timepoint"),
    "review.features.spatial.controls": (
        "the Spatial page, which no request draws.",
        "boundary distances eps level method metric min_samples summary_display summary_metric timepoint viz"),
    "review.features.tracking._film_side_view": (
        "how the tracking film is shown.",
        "film_side_mode film_side_views"),
    "review.features.tracking.controls": (
        "the Tracking page, which no request draws.",
        "channel colour_by editor lineage max_lag_steps max_lines metric min_cycle_steps min_steps "
        "msd_min_steps panels show_band show_tracks show_well_means table_fate table_search table_start "
        "tracks x_mode"),
    "review.features.tracking.editor_frame_bar_view": (
        "how tracks are corrected by hand.",
        "track_editor_auto_advance"),
    "review.features.tracking.viewer_view": (
        "how the tracking film is shown.",
        "tracking.viewer.channel tracking.viewer.high tracking.viewer.low tracking.viewer.source"),
    "review.features.view_3d.controls": (
        "the 3-D view, which no request draws.",
        "channel show stretch"),
    "ui.dialog_checklist": (
        "which stored items one dialog acts on.",
        "*_*"),
    "ui.local_storage_view": (
        "which local files one dialog clears.",
        "area_*"),
    "ui.shell_controls": (
        "which parts of the window are shown.",
        "shell_controls shell_mode shell_navigator shell_present shell_section shell_wells"),
}

for _package in ("analyze.tracking_env_controls", "review.features.cell_inspector", "review.features.tracking",
                 "review.features.view_3d"):
    _drop_absent(_package, NO_REQUEST, *OWED.values())
