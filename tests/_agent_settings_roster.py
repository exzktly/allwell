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
OWED: dict[str, dict[str, str]] = {}

#: ``{module: (why, ids, requests)}`` of the controls that are no setting of a request. ``requests`` are the methods of
#: ``agent.protocol.METHODS`` that ``why`` relies on, ``()`` for none: every method ``why`` names is among them.
NO_REQUEST: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "analyze.bg_map_controls": (
        "what a click in the window that pairs blanks with wells does; the run setting bg_map_pair takes the pairs themselves.",
        "bg_map_mode",
        ()),
    "review.features.nanowell._section_controls": (
        "the Identity view, which shows how the run told one nanowell from the next. No request draws it.",
        "identity_colour identity_mode",
        ()),
    "review.features.nanowell._subset_controls": (
        "a part of the Subset editor: a request's rules give conditions, how they combine and saved subsets by name.",
        "subset_match subset_name subset_saved",
        ()),
    "review.features.nanowell.qc_view": (
        "the walk through timepoints that wait for an anchor, which a person sets by clicking on the image.",
        "nw_qc_problem",
        ()),
    "analyze.dialog_controls": (
        "how long run files are kept on a computer, which is not part of a run. "
        "And whether a connection keeps a node, which is the person's to set there; a run says it for itself with keep_node.",
        "remote_form_keep_node storage_expire_days storage_host_days",
        ()),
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
        "sizes one image that is picked on the screen.",
        "cell_* cell_col cell_row",
        ()),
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
        "what a person does with a list: save_cell_list changes only which cells are on it.",
        "exclude highlight rename",
        ("save_cell_list",)),
    "review.features.smfish.controls": (
        "smfish_image takes them as arguments.",
        "channel fov lut_max lut_min overlays threshold timepoint",
        ("smfish_image",)),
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

#: ``{module: {id: (requests, why)}}`` of the command buttons (and page rows), which hold no value. ``requests`` are the
#: methods of ``agent.protocol.METHODS`` that do what the button does, ``()`` where none does and none should, and ``why``
#: says how, or why not. The id ``"*"`` stands for every button of its module, where all of them share that one reason.
COMMANDS: dict[str, dict[str, tuple[tuple[str, ...], str]]] = {
    "analyze.advanced_controls": {
        "analyze_scratch_browse": (
            (),
            "opens a folder dialog for the scratch folder, which a run takes as a path among its settings."),
    },
    "analyze.bg_map_controls": {
        "bg_map_pair": (
            ("plan_run",),
            "opens the window that pairs blanks with wells; plan_run takes the pairs themselves as the run setting "
            "bg_map_pair."),
        "bg_map_undo": (
            (),
            "takes back the last click in the pairing window; a request states the pairs whole, so there is nothing "
            "to take back."),
        "bg_map_clear": ((), "empties the pairing window; a request that names no pairs has none."),
        "bg_map_close": ((), "closes the pairing window."),
    },
    "analyze.form_controls": {
        "analyze_add_channel": (
            ("plan_run",),
            "adds a channel row to the form; plan_run names the channels to measure in its settings."),
        "analyze_copy_from_run": (
            ("run_record",),
            "fills the form from a run's pipeline_info.json; run_record reads that run, and its values are put into "
            "the settings of the next plan."),
        "analyze_input_browse": (
            (),
            "opens a folder dialog for the input folder; a request names the folder by its path."),
        "analyze_manage_remotes": (
            ("list_run_targets",),
            "opens the Manage Remotes window, whose own buttons are listed with analyze.dialog_controls; "
            "list_run_targets names the saved connections."),
        "analyze_queue": (
            ("start_run",),
            "puts the run behind the others in the person's queue; a run of start_run waits its turn when another is "
            "going."),
        "analyze_run": (
            ("plan_run", "start_run"),
            "runs the analysis: plan_run says what it would do and start_run does it."),
        "analyze_stop": (
            ("stop_job",),
            "ends the run that is going; stop_job ends one the agent started, and the person's own run is theirs to "
            "end."),
        "analyze_suspend": (
            ("suspend_job",),
            "suspends the run that is going; suspend_job does it for one the agent started."),
    },
    "analyze.nanowell_controls": {
        "analyze_nanowell_registration_browse": (
            (),
            "opens a folder dialog for the registration folder, which a run takes as a path among its settings."),
    },
    "analyze.tracking_env_controls": {
        "loctrack_browse": ((), "opens a file dialog for a Python program on this computer."),
        "loctrack_copy": ((), "puts the install commands on the person's clipboard."),
        "loctrack_close": ((), "closes the tracking setup window, or cancels the download it is showing."),
    },
    "analyze.dialog_controls": {
        "scheduler_close": (
            ("stop_job",),
            "closes the Test scheduler window, ending its test; stop_job ends a test the agent began."),
        "granted_refresh": (("node_status",), "reads the node's log again; node_status reads it each time."),
        "granted_copy": ((), "puts the node's log on the person's clipboard."),
        "granted_close": ((), "closes the Granted node log window."),
        "storage_delete": (
            ("delete_host_storage",),
            "delete_host_storage removes the folders named, the person approving first."),
        "storage_refresh": (("list_host_storage",), "list_host_storage reads the host's folders each time."),
        "storage_sweep": (
            ("list_host_storage", "delete_host_storage"),
            "removes what has expired now; list_host_storage says when each folder expires and delete_host_storage "
            "removes those named."),
        "storage_keep": ((), "exempts a folder from every clean-up, which is the person's to decide for their host."),
        "storage_expire": (
            (),
            "sets when a folder is removed without anyone asking, which is the person's to decide for their host."),
        "storage_clear": ((), "drops a folder's own expiry, which is the person's to set."),
        "storage_save": ((), "saves the host's automatic clean-up rule, which is the person's to set."),
        "storage_close": ((), "closes the Remote storage window."),
        "bootstrap_cancel": ((), "stops the bootstrap that this window is running; no request starts one."),
        "bootstrap_close": ((), "closes the Bootstrap log window."),
        "remote_form_cancel": ((), "closes the server form without saving."),
        "remote_form_test_ssh": (
            ("test_connection",),
            "tries the SSH sign-in; test_connection does it for a saved connection."),
        "remote_form_test_scheduler": (
            ("test_connection",),
            "sends a short job through the scheduler; test_connection does it for a saved connection."),
        "remote_form_setup_key": ((), "opens the SSH key wizard, where the person types the password of the server."),
        "manage_test": (("test_connection",), "tests the selected connection; test_connection does it."),
        "manage_storage": (
            ("list_host_storage",),
            "opens the Remote storage window of the selected host; list_host_storage reads what it shows."),
        "manage_close": ((), "closes the Manage Remotes window."),
        "keywizard_generate": (
            (),
            "makes a key that lets this computer sign in to the server, a grant of access the person makes and then "
            "completes with their password."),
        "keywizard_copy": ((), "puts the command the person types on their clipboard."),
        "keywizard_verify": (
            ("test_connection",),
            "checks that the key signs in; test_connection tries the sign-in of a saved connection."),
        "keywizard_use": ((), "puts the new key's path into the server form the person is filling."),
        "keywizard_close": ((), "closes the SSH key wizard."),
    },
}

#: ``{row: {module: {id: what is missing}}}``: a button that does something an agent cannot.
OWED_COMMANDS: dict[str, dict[str, dict[str, str]]] = {"AC1": {
    "analyze.nanowell_controls": {
        "analyze_nanowell_preview": (
            "no request counts the cells of a nanowell tile before a run, as Test detection does."),
    },
    "analyze.tracking_controls": {
        "analyze_track_local_setup": (
            "no request sets up tracking on this computer, which the window downloads and tests."),
    },
    "analyze.tracking_env_controls": {
        "loctrack_test": "no request downloads and tests the tracking environment on this computer.",
    },
    "analyze.dialog_controls": {
        "manage_add": "no request saves a new connection to a server.",
        "manage_edit": "no request changes a saved connection.",
        "manage_delete": "no request removes a saved connection.",
        "manage_bootstrap": "no request installs All-Well on a saved connection's server.",
        "remote_form_ok": "no request saves the connection the form holds.",
        "remote_form_fetch": "no request reads the compute profiles of a server's JupyterHub configuration.",
    },
}}

for _package in ("analyze.tracking_controls", "analyze.tracking_env_controls", "review.features.cell_inspector",
                 "review.features.tracking", "review.features.view_3d"):
    _drop_absent(_package, NO_REQUEST, COMMANDS, *OWED.values(), *OWED_COMMANDS.values())
