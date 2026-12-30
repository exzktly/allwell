"""Every control of the app that holds a value and that no agent request offers, for
``tests/test_agent_settings_cover_the_app.py``: the row of the agent tracker that owes it, or the reason there is none.

An id is as ``tests/_agent_settings_scan`` reads it off the source, with ``*`` for a computed part. The controls of the six
plots are not here: they are offered, or their reason is in ``review/features/agent/_settings_pages.py``. Nor are those of
the Analyze form, whose reasons are in ``analyze/agent_form.py``. A row that offers
a page's controls takes that page out of :data:`OWED`.
"""

from __future__ import annotations

from tests._spec_pages import _drop_the_entries_of_a_feature_that_is_not_in_the_build as _drop_absent

#: ``{row: {module: ids}}``.
OWED: dict[str, dict[str, str]] = {
    "AC1": {
        # exclude: no request picks the set every plot excludes. rename: no request renames a saved set.
        "review.features.saved_cells.controls": "exclude rename",
    },
}

#: ``{module: (why, ids, requests)}`` of the controls that are no setting of a request. ``requests`` are the methods of
#: ``agent.protocol.METHODS`` that ``why`` relies on, ``()`` for none: every method ``why`` names is among them, and ``why`` names each.
NO_REQUEST: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "analyze.bg_map_controls": (
        "what a click in the window that pairs blanks with wells does; plan_run takes the pairs themselves, as the "
        "run setting bg_map_pair.",
        "bg_map_mode",
        ("plan_run",)),
    "review.features.nanowell._section_controls": (
        "the Identity view, which shows how the run told one nanowell from the next. No request draws it.",
        "identity_colour identity_mode",
        ()),
    "review.features.nanowell._subset_controls": (
        "a part of the Subset editor: the rules of draw_nanowells, test_nanowells, nanowell_view and "
        "nanowell_image give conditions, how they combine and saved subsets by name.",
        "subset_match subset_name subset_saved",
        ("draw_nanowells", "test_nanowells", "nanowell_view", "nanowell_image")),
    "review.features.nanowell.qc_view": (
        "which class of problem the QC view walks through: nanowell_problems takes the classes as a field, "
        "anchor_waiting among them, and set_nanowell_anchor sets the anchor a person sets by clicking on the image.",
        "nw_qc_problem",
        ("nanowell_problems", "set_nanowell_anchor")),
    "analyze.dialog_controls": (
        "how long run files are kept on a computer: list_host_storage says when each folder expires and "
        "delete_host_storage removes folders, but the number of days is the person's to set. And whether a connection keeps "
        "a node, which is theirs to set there; plan_run takes keep_node for one run.",
        "remote_form_keep_node storage_expire_days storage_host_days",
        ("list_host_storage", "delete_host_storage", "plan_run")),
    "analyze.tracking_env_controls": (
        "where a program is on this computer.",
        "loctrack_path",
        ()),
    "datasets.concatenate.controls": (
        "joins two datasets in time: plan_concatenate has fields of its own for it.",
        "concat_dataset1 concat_dataset2 concat_destination concat_gap",
        ("plan_concatenate",)),
    "datasets.core.packed_form": (
        "converts CZI and ND2 files: plan_conversion has fields of its own for it.",
        "packed_cols packed_destination packed_direction packed_experiment packed_fovs packed_origin packed_rows "
        "packed_serpentine packed_source packed_stride packed_well_source packed_workers packed_z_import packed_z_stride",
        ("plan_conversion",)),
    "datasets.import_loose.controls": (
        "groups loose image files into wells: plan_conversion has fields of its own for it.",
        "loose_destination loose_in_place loose_source",
        ("plan_conversion",)),
    "datasets.job_queue.controls": (
        "a filter of the runs list, and whether the window opens a result.",
        "recipe_open_result runs_recipe_filter",
        ()),
    "datasets.merge_plates.controls": (
        "merges two plates: plan_merge_plates has fields of its own for it.",
        "merge_dataset1 merge_dataset2 merge_destination merge_remap merge_remap_origin",
        ("plan_merge_plates",)),
    "datasets.ome_import.controls": (
        "converts OME files: plan_conversion has fields of its own for it.",
        "ome_cols ome_destination ome_direction ome_flip_x ome_flip_y ome_fovs ome_frame_order ome_origin "
        "ome_rows ome_snake ome_source ome_stride ome_workers ome_z_import ome_z_stride",
        ("plan_conversion",)),
    "datasets.subset.controls": (
        "copies part of a dataset: plan_subset has fields of its own for it.",
        "subset_destination subset_in_place subset_schema subset_separator subset_source",
        ("plan_subset",)),
    "datasets.validate.controls": (
        "the folder to check, which validate_dataset takes itself.",
        "validate_dataset",
        ("validate_dataset",)),
    "datasets.watch_folder.controls": (
        "starts runs by itself as files arrive: plan_watch has fields of its own for it, and start_watch begins it "
        "with the person's approval.",
        "watch_folder watch_give_up_hours watch_quiet_minutes watch_require_change",
        ("plan_watch", "start_watch")),
    "review.core.z_bar_view": (
        "which plane an image page shows; field_image takes one itself.",
        "z_bar_show",
        ("field_image",)),
    "review.features.cell_inspector.controls": (
        "turns one cell in 3-D on the screen; cell_images takes the channel and shows its planes and its cut.",
        "channel show_neighbours",
        ("cell_images",)),
    "review.features.home.cell_gating.optimizer_view": (
        "the arguments of suggest_cutoff; tests/test_agent_suggest_cutoff.py holds the two together.",
        "opt_baseline opt_channel opt_control opt_ctrl_op opt_max opt_min opt_order opt_steps opt_t0_op "
        "opt_timepoint opt_weight opt_well_a opt_well_b",
        ("suggest_cutoff",)),
    "review.features.home.groups.controller": (
        "the name of a group, which save_groups gives.",
        "name",
        ("save_groups",)),
    "review.features.home.groups.controls": (
        "how a click makes groups; save_groups takes the groups themselves.",
        "iter_order pair_dir rep_size",
        ("save_groups",)),
    "review.features.home.sample_map.controls": (
        "which layer the sample map page shows.",
        "layer",
        ()),
    "review.features.home.variables.controls": (
        "a sample variable's name, kind and unit, which save_groups gives.",
        "var_kind var_name var_unit",
        ("save_groups",)),
    "review.features.image_browser.cell_browser.controls": (
        "cell_images takes them as arguments: channels has the image, window and color, count the page size, outlines the "
        "boundaries, tile_shows the tiles, and a spot count is one of values.",
        "boundaries cb_lut_* cb_tint_* image page_size spot_counts tile_mode",
        ("cell_images",)),
    "review.features.image_browser.image_table._cell_controls": (
        "changes what one cell of the Image Table shows, for the odd cell out; image_grid lays a grid out by "
        "rows and columns and has no field for a single cell.",
        "cell_* cell_col cell_row",
        ("image_grid",)),
    "review.features.preview._frame_scope_controls": (
        "which images are shown.",
        "*_*",
        ()),
    "review.features.preview.controls": (
        "field_image and image_grid take the stage, window and outlines as arguments, and image_grid the binary mask; the "
        "colors of the outlines and the side views are the person's.",
        "binary color_* layers lut outline side_follow stage",
        ("field_image", "image_grid")),
    "review.features.saved_cells.controls": (
        "marks a list's cells on the person's scatter plot, and changes no number.",
        "highlight",
        ()),
    "review.features.smfish.controls": (
        "smfish_image takes them as arguments, and save_spot_counts the threshold to apply to every well.",
        "channel fov lut_max lut_min overlays threshold timepoint",
        ("smfish_image", "save_spot_counts")),
    "review.features.tracking._film_side_view": (
        "how the tracking film is shown.",
        "film_side_mode film_side_views",
        ()),
    "review.features.tracking.editor_frame_bar_view": (
        "how tracks are corrected by hand.",
        "track_editor_auto_advance",
        ()),
    "review.features.tracking.viewer_view": (
        "how the tracking film is shown; track_images takes them as its own fields.",
        "tracking.viewer.channel tracking.viewer.high tracking.viewer.low tracking.viewer.source",
        ("track_images",)),
    "review.features.view_3d.controls": (
        "volume_image takes them as arguments.",
        "channel show stretch",
        ("volume_image",)),
    "ui.dialog_checklist": (
        "which stored items one dialog acts on.",
        "*_*",
        ()),
    "ui.local_storage_view": (
        "which local files one dialog clears.",
        "area_*",
        ()),
    "ui.mcp_window.controls": (
        "what a person lets an agent use and do, which no request of an agent's may change.",
        "mcp_may mcp_run_on mcp_keep_node mcp_note_topic mcp_note_text",
        ()),
    "ui.shell_controls": (
        "which parts of the window are shown.",
        "shell_controls shell_mode shell_navigator shell_present shell_section shell_wells",
        ()),
}

for _package in ("analyze.tracking_env_controls", "review.features.cell_inspector", "review.features.tracking",
                 "review.features.view_3d"):
    _drop_absent(_package, NO_REQUEST, *OWED.values())
