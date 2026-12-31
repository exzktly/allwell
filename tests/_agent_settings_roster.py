"""Every control of the app that holds a value and that no agent request offers, for
``tests/test_agent_settings_cover_the_app.py``: owed to the agent, or the reason there is none. ``AC1`` is the key under
which what an agent lacks is held: something a person can do in the window that no request does, and that is not plainly
the person's alone. :data:`COMMANDS` and :data:`OWED_COMMANDS` say the same of the command buttons.

An id is as ``tests/_agent_settings_scan`` reads it off the source, with ``*`` for a computed part. The controls of the six
plots are not here: they are offered, or their reason is in ``review/features/agent/_settings_pages.py``. Nor are those of
the Analyze form, whose reasons are in ``analyze/agent_form.py``. Offering
a page's controls takes that page out of :data:`OWED`.
"""

from __future__ import annotations

from tests._spec_pages import _drop_the_entries_of_a_feature_that_is_not_in_the_build as _drop_absent

#: ``{AC1: {module: ids}}``.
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
        "the Identity view's choice of picture and colors: nanowell_view draws its Blink alone, so which other of its "
        "pictures the page shows is the person's.",
        "identity_colour identity_mode",
        ("nanowell_view",)),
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
        "picks the wells, fields and timepoints that a Delete scope or a Crop scope acts on.",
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

#: ``{module: {id: (requests, why)}}`` of the command buttons (and page rows), which hold no value. ``requests`` are the
#: methods of ``agent.protocol.METHODS`` that do what the button does, ``()`` where none does and none should, and ``why``
#: says how, or why not. An id is as the scan reads it, so ``"*"`` is a button whose id is wholly computed.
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
            ("open_dataset", "run_record", "plan_run"),
            "fills the form from any run's pipeline_info.json; open_dataset opens that run's dataset, run_record "
            "reads what the run was given, and plan_run takes those values as its settings."),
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
        "remote_form_setup_key": (
            (),
            "opens the SSH key wizard, whose command the person runs themselves with the server's password."),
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
    "datasets.concatenate.controls": {
        "concat_open": (("open_dataset",), "opens the new dataset in Review; open_dataset opens a folder by its path."),
        "concat_undo_append": (
            ("plan_undo_addition", "start_dataset_change"),
            "plan_undo_addition says what undoing would do and start_dataset_change does it."),
    },
    "datasets.core.packed_form": {
        "packed_open": (
            ("plan_run",),
            "takes the new dataset to the Analyze form; plan_run takes its folder by its path."),
    },
    "datasets.import_loose.controls": {
        "loose_open": (
            ("plan_run",),
            "takes the new dataset to the Analyze form; plan_run takes its folder by its path."),
    },
    "datasets.job_queue.controls": {
        "queue_add": (
            ("list_recipes", "plan_recipe", "start_recipe", "plan_run", "start_run", "plan_conversion",
             "start_conversion", "plan_concatenate", "plan_subset", "plan_merge_plates", "plan_repair",
             "start_dataset_change", "plan_watch", "start_watch"),
            "sets up a job or queues a recipe in the person's queue; an agent's work goes in a line of its own, not "
            "that queue: list_recipes, plan_recipe and start_recipe for a recipe, plan_run and start_run for an "
            "analysis, plan_conversion and start_conversion for a conversion, plan_concatenate, plan_subset, "
            "plan_merge_plates, plan_repair and start_dataset_change for a change of datasets, and plan_watch and "
            "start_watch for a watched folder."),
        "queue_add_empty": (
            ("list_recipes", "plan_recipe", "start_recipe", "plan_run", "start_run", "plan_conversion",
             "start_conversion", "plan_concatenate", "plan_subset", "plan_merge_plates", "plan_repair",
             "start_dataset_change", "plan_watch", "start_watch"),
            "sets up a job or queues a recipe in the person's queue; an agent's work goes in a line of its own, not "
            "that queue: list_recipes, plan_recipe and start_recipe for a recipe, plan_run and start_run for an "
            "analysis, plan_conversion and start_conversion for a conversion, plan_concatenate, plan_subset, "
            "plan_merge_plates, plan_repair and start_dataset_change for a change of datasets, and plan_watch and "
            "start_watch for a watched folder."),
        "queue_clear_all": (
            (),
            "the person's Job Queue is theirs, which an agent only reads; clearing it is not an agent's to do."),
        "queue_clear_completed": (
            (),
            "the person's Job Queue is theirs, which an agent only reads; clearing it is not an agent's to do."),
        "queue_start": (
            (),
            "the person's Job Queue is theirs, which an agent only reads; starting and pausing it are not an "
            "agent's to do."),
        "queue_stop": (
            ("stop_job",),
            "stops the queue's running job, discarding what it has in flight; stop_job ends one the agent started, "
            "and the person's own is theirs to stop."),
    },
    "datasets.merge_plates.controls": {
        "merge_open": (("open_dataset",), "opens the new dataset in Review; open_dataset opens a folder by its path."),
    },
    "datasets.ome_import.controls": {
        "ome_open": (
            ("plan_run",),
            "takes the new dataset to the Analyze form; plan_run takes its folder by its path."),
    },
    "datasets.subset.controls": {
        "subset_open": (("open_dataset",), "opens the new dataset in Review; open_dataset opens a folder by its path."),
    },
    "datasets.validate.controls": {
        "validate_apply_repairs": (
            ("plan_repair", "start_dataset_change"),
            "plan_repair says what can be put right and start_dataset_change does it."),
        "validate_complete_run": (
            ("plan_resume", "plan_run"),
            "takes an unfinished run to the Analyze form; plan_resume answers with what going on with it would do, "
            "and plan_run analyses what is missing."),
    },
    "ui.local_storage_view": {
        "open": ((), "shows All-Well's own folder on this computer in the person's file manager."),
        "close": ((), "closes the Storage window of this computer."),
    },
    "ui.mcp_window.controls": {
        "mcp_close": ((), "closes the MCP window."),
        "mcp_connect": (
            (),
            "adds All-Well to Claude Desktop's settings, which decides whether an agent can reach it at all and is "
            "the person's to do."),
        "mcp_certificate": ((), "explains a certificate error and the command the person runs in a terminal for it."),
        "mcp_check": ((), "starts the connection as Claude does to test it, which a connected agent is already doing."),
        "mcp_disconnect": (
            (),
            "takes All-Well out of Claude Desktop's settings, which is the person's to decide for their agent."),
        "mcp_add_folder": ((), "widens the folders an agent may use, which only the person may do."),
        "mcp_remove_folder": ((), "narrows the folders an agent may use, which only the person may do."),
        "mcp_show_job": (("job_status",), "job_status with show_window opens a run's progress window."),
        "mcp_stop_job": (("stop_job",), "stop_job ends a job the agent began."),
        "mcp_save_note": (("save_lab_note",), "save_lab_note adds a note or puts it in the place of another."),
        "mcp_new_note": ((), "empties the note box so that the person can write another one."),
        "mcp_delete_note": (("save_lab_note",), "save_lab_note with remove takes a note away."),
    },
    "ui.shell_controls": {
        "shell_help": ((), "opens the help drawer, whose manual an agent is sent as a resource."),
        "shell_mcp": ((), "opens the MCP window, whose buttons are listed with ui.mcp_window.controls."),
        "shell_refresh": (("open_dataset",), "reads the dataset again; open_dataset reads it from disk."),
        "shell_remote": (
            ("list_run_targets",),
            "opens the Manage Remotes window; list_run_targets names the saved connections."),
        "shell_share": (
            ("draw_plot", "batch_export"),
            "opens the phone's sheet for saving or copying the figure or its numbers; draw_plot returns the "
            "figure and batch_export writes figures with tables of their numbers."),
    },
    "review.core.fold_change_specs": {
        "fc_pairs": (
            ("draw_plot",),
            "opens the page with a control for each sample; draw_plot takes them as the fc_control_of settings."),
    },
    "review.core.recipe_view": {
        "cancel": ((), "closes the copy dialog without copying anything."),
    },
    "review.core.reset_scopes_view": {
        "cancel": ((), "closes the reset dialog without discarding anything."),
    },
    "review.features.barplot.controls": {
        "reset_order": (
            ("draw_plot",),
            "takes the bars back from a dragged order; draw_plot draws the groups in the order a request gives them."),
    },
    "review.features.batch_export.controls": {
        "add_group": (
            ("batch_export",),
            "starts a group in the export's list; batch_export takes the groups themselves."),
        "clear_all": (("batch_export",), "empties the export's groups; batch_export takes the groups a request names."),
        "export": (
            ("batch_export",),
            "batch_export writes the figures of the groups and the channels a request names."),
        "sync": (
            ("batch_export", "describe_dataset"),
            "replaces the export's groups with the app's replicate sets; describe_dataset lists them and batch_export "
            "takes them as groups."),
        "cancel_export": (
            (),
            "stops the export the window is running, which is the person's; a request's export answers when it is done."),
        "out_dir_browse": (
            (),
            "opens a folder dialog for where the figures go, which a request names as its destination."),
    },
    "review.features.export._pref_controls": {
        "auto_scale": (
            ("draw_plot",),
            "clears the typed axis limits; draw_plot draws with the plot's own limits when a request names none."),
    },
    "review.features.export.controls": {
        "profile": (
            ("batch_export",),
            "applies one of the person's saved presets; batch_export takes a preset as its profile setting."),
        "reset": (
            ("draw_plot",),
            "puts the Appearance panel back to its defaults; draw_plot takes appearance settings for its own figure "
            "and changes no panel."),
        "export": (
            ("batch_export",),
            "saves the figure to a file in a chosen format; batch_export writes the pages' figures to files, in the "
            "format its settings give."),
    },
    "review.features.heatmap.controls": {
        "autopopulate": (
            ("draw_plot",),
            "fills the grid with the wells selected on the plate; draw_plot takes the grid's size and the wells of "
            "each of its rows."),
        "clear": (
            ("draw_plot",),
            "empties every square of the grid; draw_plot takes the wells of each row, with - for an empty square."),
        "own_grid": (
            ("draw_plot",),
            "goes back from a restored view's grid to the dataset's own; draw_plot takes the layout by name."),
        "empty_cell": (
            ("draw_plot",),
            "takes the well out of one square; draw_plot takes the wells of each row, with - for an empty square."),
        "transpose": (
            ("draw_plot",),
            "swaps the rows and columns of the grid; draw_plot takes the grid's size and the wells of each row the "
            "other way round."),
    },
    "review.features.home.cell_gating.controls": {
        "jump_cdf": ((), "scrolls the page down to its distributions."),
        "optimize": (
            ("suggest_cutoff", "save_cell_rules"),
            "opens the optimizer, which keeps the cutoff it finds as the channel's; suggest_cutoff does the scan and "
            "saves nothing, and save_cell_rules saves its answer as cells.on_cutoffs."),
    },
    "review.features.home.cell_gating.optimizer_view": {
        "optimize": (
            ("suggest_cutoff", "save_cell_rules"),
            "scans the cutoffs for two wells and keeps the best as the channel's; suggest_cutoff does the scan and "
            "saves nothing, and save_cell_rules saves its answer as cells.on_cutoffs."),
    },
    "review.features.home.controls": {
        "*": (
            ("open_dataset",),
            "Reload, the one command of HOME_ACTIONS, reads the open dataset again, which open_dataset does."),
        "validate": (("validate_dataset",), "opens the Validate page on this dataset; validate_dataset checks it."),
    },
    "review.features.home.groups.controller": {
        "create": (("save_groups",), "makes the group of the wells picked; save_groups adds a group with its wells."),
        "cancel": ((), "closes the new-group dialog without making a group."),
    },
    "review.features.home.groups.controls": {
        "apply": (
            ("save_groups",),
            "makes replicate groups by the quick rule; save_groups takes the groups themselves."),
    },
    "review.features.home.ratios.controls": {
        "add": (("save_ratios",), "save_ratios adds a ratio."),
        "remove": (("save_ratios",), "save_ratios removes ratios by name."),
    },
    "review.features.home.triage.controls": {
        "open": (("field_image",), "shows the field in the Segmentation page; field_image returns its picture."),
        "exclude": (("save_triage",), "save_triage leaves findings' fields out, with a reason."),
        "accept": (("save_triage",), "save_triage accepts findings."),
        "reopen": (("save_triage",), "save_triage reopens findings."),
        "rerun": (
            ("plan_run", "start_run"),
            "opens Analyze set to re-segment the wells picked; plan_run takes wells and replace, and start_run does "
            "it."),
        "anchor": (
            ("nanowell_anchor_view", "set_nanowell_anchor"),
            "nanowell_anchor_view shows the well's timepoint and set_nanowell_anchor says where its central square "
            "is."),
    },
    "review.features.home.variables.controls": {
        "var_add": (("save_groups",), "save_groups makes a sample variable."),
    },
    "review.features.image_browser.cell_browser.controls": {
        "load_next": (
            ("cell_images",),
            "shows the next tiles; cell_images takes how many to show and how many to skip."),
        "inspect_cell": (
            ("cell_images",),
            "opens the Cell Inspector on the focused cell; cell_images takes that cell and shows its planes and its "
            "cut."),
    },
    "review.features.image_browser.playground.controls": {
        "open_image": (
            ("try_segmentation",),
            "opens a file dialog for one image file; try_segmentation takes the file as image."),
        "use_dataset": (
            ("try_segmentation",),
            "goes back from a loose image to a frame of the dataset; try_segmentation takes a well, field and "
            "timepoint."),
        "lut_auto": (
            ("try_segmentation",),
            "sets both display limits of the preview to auto, which try_segmentation takes as its lut_min and "
            "lut_max settings."),
    },
    "review.features.image_browser.playground.nanowell_view": {
        "copy": ((), "puts the settings tried on the person's clipboard."),
    },
    "review.features.preview.controls": {
        "reset_colors": ((), "puts the colors of the outlines and tint back, which are the person's own to see by."),
    },
    "review.features.review_csv.controls": {
        "refresh": (("read_cells",), "reads the tables again; read_cells reads them each time."),
        "open_row": (
            ("field_image",),
            "shows the selected row's cell in the Segmentation page; field_image returns that field's picture."),
    },
    "review.features.saved_cells.controls": {
        "view_set": (("cell_images",), "shows a saved list's cells; cell_images takes a saved_list."),
        "delete": (
            ("save_cell_list",),
            "removes a saved list; save_cell_list takes all its cells off, and a list without cells is gone."),
        "manage": (("save_cell_rules",), "goes to Cell Gating, where gates are changed; save_cell_rules changes them."),
        "use_subset": (
            ("draw_nanowells",),
            "makes a saved subset the Nanowells page's Subset; draw_nanowells takes it by name in its rules."),
    },
    "review.features.smfish.controls": {
        "apply": (("save_spot_counts",), "save_spot_counts counts every well's cells again at the threshold given."),
        "refresh": (("smfish_image",), "redraws the preview; smfish_image draws the field each time."),
    },
    "review.features.spatial.controls": {
        "recompute": (("draw_spatial",), "computes the summary again; draw_spatial computes it for the request."),
    },
    "review.features.stats.controls": {
        "run": (("compare_groups",), "compare_groups runs the test."),
    },
    "review.features.nanowell._layers_controls": {
        "preset_*": (
            ("nanowell_view", "save_nanowell_settings"),
            "switches on a bundle of layers; nanowell_view takes the layers and save_nanowell_settings keeps them."),
    },
    "review.features.nanowell._section_controls": {
        "array_clear_anchor": (("set_nanowell_anchor",), "set_nanowell_anchor with clear takes the anchor away."),
        "array_rerun": (
            ("plan_run", "start_run"),
            "runs the anchored wells again; plan_run takes rerun_for_anchors and start_run does it."),
        "qc_rerun": (
            ("plan_run", "start_run"),
            "runs the anchored wells again; plan_run takes rerun_for_anchors and start_run does it."),
        "array_one": ((), "zooms the picture on screen to one screen pixel to one image pixel."),
        "go_to_popout": (
            ("nanowell_view",),
            "nanowell_view with view identity and center_on draws the Identity view's Blink zoomed onto that nanowell; "
            "the button also moves the person's page there, which is theirs."),
        "go_to_strip": (
            ("nanowell_view",),
            "nanowell_view with view identity and center_on draws the Identity view's Blink zoomed onto that nanowell; "
            "the button also moves the person's page there, which is theirs."),
        "display_range": (
            ("nanowell_view", "save_nanowell_settings"),
            "opens the page that sets the brightness of the pictures; nanowell_view takes window_low and window_high, "
            "and save_nanowell_settings keeps it."),
        "exclude": (
            ("save_nanowell_settings",),
            "takes a well out of the page; save_nanowell_settings keeps the excluded wells."),
        "goto_origin": (
            ("nanowell_view",),
            "moves the view to the nanowell at the origin; nanowell_view takes a nanowell to centre on as center_on."),
        "identity_reset": ((), "resets the zoom of the panels on screen."),
        "popout_reset_zoom": ((), "resets the zoom of the pop-out window's view."),
        "queue": (
            ("nanowell_problems", "nanowell_anchor_view", "set_nanowell_anchor"),
            "starts the walk through the timepoints that wait for an anchor; nanowell_problems lists them, "
            "nanowell_anchor_view shows each and set_nanowell_anchor anchors it."),
        "queue_skip": ((), "leaves a timepoint without an anchor in the walk, which a request does by setting none."),
        "queue_stop": ((), "ends the walk and puts the selection back."),
        "rare_flagged": (
            ("test_nanowells", "nanowell_image"),
            "shows the flagged nanowells; test_nanowells names the nanowells past the cutoff and nanowell_image shows "
            "them."),
    },
}

#: ``{row: {module: {id: (requests, what is missing)}}}``: a button that does something an agent cannot. ``requests`` are
#: those the sentence names, as in ``COMMANDS``.
OWED_COMMANDS: dict[str, dict[str, dict[str, tuple[tuple[str, ...], str]]]] = {"AC1": {
    "analyze.nanowell_controls": {
        "analyze_nanowell_preview": (
            (),
            "no request counts the cells of a nanowell tile before a run, as Test detection does."),
    },
    "analyze.tracking_controls": {
        "analyze_track_local_setup": (
            (),
            "no request sets up tracking on this computer, which the window downloads and tests."),
    },
    "analyze.tracking_env_controls": {
        "loctrack_test": ((), "no request downloads and tests the tracking environment on this computer."),
    },
    "analyze.dialog_controls": {
        "manage_add": ((), "no request saves a new connection to a server."),
        "manage_edit": ((), "no request changes a saved connection."),
        "manage_delete": ((), "no request removes a saved connection."),
        "manage_bootstrap": ((), "no request installs All-Well on a saved connection's server."),
        "remote_form_ok": ((), "no request saves the connection the form holds."),
        "remote_form_fetch": ((), "no request reads the compute profiles of a server's JupyterHub configuration."),
    },
    "ui.dataset_tools": {
        "*": (
            (),
            "no request copies another dataset's analysis into this one, or resets its view or its analysis, as the "
            "Dataset tools list does (its Reveal folder and Storage open the person's own windows)."),
    },
    "ui.local_storage_view": {
        "clear": ((), "no request clears the files All-Well keeps on this computer."),
    },
    "review.core.recipe_view": {
        "copy": (
            (),
            "no request copies another dataset's groups, gates, ratios, export groups and saved plots into this one."),
    },
    "review.core.reset_scopes_view": {
        "reset": ((), "no request discards a dataset's saved analysis by scope."),
    },
    "review.features.export.controls": {
        "save_preset": ((), "no request saves the appearance settings as a preset."),
    },
    "review.features.home.cell_gating.controls": {
        "auto_threshold": (
            (),
            "no request computes every channel's ON cutoff by Otsu on an analysed dataset and keeps it."),
    },
    "review.features.home.variables.controls": {
        "value_up": ((), "no request sets the order of a sample variable's values."),
        "value_down": ((), "no request sets the order of a sample variable's values."),
        "value_remove": (
            ("save_groups",),
            "no request drops a value from a sample variable; save_groups can only take it off its wells."),
    },
    "review.features.preview._frame_scope_controls": {
        "*_plate": (
            (),
            "no request deletes or crops cells across the wells a scope names; only a drag on the image does."),
        "*_reset": (
            (),
            "no request deletes or crops cells across the frames a scope names; only a drag on the image does."),
    },
    "review.features.qc.controls": {
        "qc_focus_curve": ((), "no request draws the plate's distribution of focus scores."),
    },
    "review.features.saved_cells.controls": {
        "view_gate": (
            ("cell_images", "list_settings"),
            "no request lists the cells of a gate drawn on a nanowell's value; one on two cell values is two ranges "
            "of cell_images' where, with the bounds list_settings gives."),
    },
    "review.features.saved_plots.controls": {
        "clear_all": (
            ("remove_saved_plot",),
            "no request removes a plot the person saved; remove_saved_plot removes only those an agent saved."),
    },
    "review.features.nanowell._section_controls": {
        "*identity_check": ((), "no request runs the identity check or draws its figures."),
    },
    "review.features.nanowell._subset_controls": {
        "subset_save": ((), "no request saves a subset on the Nanowells page."),
        "subset_rename": ((), "no request renames a saved subset."),
        "subset_delete": ((), "no request deletes a saved subset."),
    },
}}

for _package in ("analyze.tracking_controls", "analyze.tracking_env_controls", "review.features.cell_inspector",
                 "review.features.tracking", "review.features.view_3d"):
    _drop_absent(_package, NO_REQUEST, COMMANDS, *OWED.values(), *OWED_COMMANDS.values())
