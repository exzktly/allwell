"""The server's tools, by what they are about. ``server.build_tools`` makes a :class:`~agent.mcp_server.tools.kit.Kit`
and hands it to each module here.

| module    | holds                                                                                                    |
|-----------|----------------------------------------------------------------------------------------------------------|
| ``kit``     | no tool: what tools are built with (the annotations, ``said``, ``with_its_pictures``, asking the worker, |
|             | ``by_window_too``, which asks for an approval in a window, and ``_JobsTold``, which follows a job)       |
| ``reading`` | ``open_dataset``, ``describe_dataset``, ``plate_briefing``, ``explain_value``, ``show_pictures``, ``lab_notes``, |
|             | ``save_lab_note``, ``validate_dataset``, ``run_errors``, ``inspect_input``                                |
| ``images``  | ``field_image``, ``smfish_image``, ``volume_image``, ``image_grid``, ``image_movie``, ``cell_images``,   |
|             | ``read_cells``, ``cell_lists``, ``save_cell_list``, ``try_segmentation``, ``nanowell_image``,            |
|             | ``track_images``, ``list_files``, ``edit_image``, ``save_image``, ``qc_triage``, ``run_record``,         |
|             | ``nanowell_fiducials``, ``nanowell_problems``, ``nanowell_anchor_view``                                  |
| ``plots``   | ``draw_plot``, ``draw_multivariate``, ``draw_spatial``, ``list_settings``, ``compare_groups``,          |
|             | ``suggest_cutoff``, ``draw_nanowells``, ``draw_tracks``, ``list_tracks``, ``test_nanowells``,            |
|             | ``nanowell_view``, ``nanowell_test_design``                                                             |
| ``saved``   | ``read_plate_map``, ``export_report``, ``batch_export``, ``save_groups``, ``save_cell_rules``,           |
|             | ``save_ratios``, ``save_spot_counts``, ``set_nanowell_anchor``, ``save_triage``,                         |
|             | ``save_nanowell_settings``, ``save_plot``, ``remove_saved_plot``                                         |
| ``work``    | ``list_conversion_settings``, ``plan_conversion``, ``start_conversion``, ``plan_concatenate``,           |
|             | ``plan_subset``, ``plan_merge_plates``, ``plan_repair``, ``plan_undo_addition``, ``start_dataset_change``, |
|             | ``list_run_targets``, ``list_connections``, ``list_run_settings``, ``plan_run``, ``start_run``,         |
|             | ``job_status``, ``stop_job``,                                                                           |
|             | ``suspend_job``, ``plan_resume``, ``test_connection``, ``list_host_storage``, ``delete_host_storage``,   |
|             | ``node_status``, ``request_node``, ``release_node``, ``list_samples``, ``plan_sample``, ``start_sample`` |
| ``recipes`` | ``list_jobs``, ``move_job``, ``list_recipes``, ``read_recipe``, ``save_recipe``, ``plan_recipe``,         |
|             | ``start_recipe``, ``continue_recipe``, ``plan_watch``, ``start_watch``                                    |

Every tool of the full server is in one of these modules; ``server.py`` builds the Kit, calls each ``add`` and serves the
result. The two tools of the server that installs what All-Well lacks are in ``server.py`` itself.

**How a tool module is written.** It has one function, ``add(kit: Kit)``, which registers its tools:

* a tool that only reads is decorated ``@tool`` (``tool = kit.tool``), and takes ``READ_ONLY``;
* any other is defined first and registered after it, ``tool(save_lab_note, CHANGES_SAVED)``, with the annotation
  from ``kit``;
* ``add`` begins by taking from the kit what its tools use (``ask, tool = kit.ask, kit.tool``), so that a tool's
  body reads the same wherever it is;
* a tool's docstring is its description and its arguments' ``Field`` descriptions are what a model reads;
* every name an annotation uses is imported at the module's top level, because the SDK reads annotations there
  (``from __future__ import annotations`` makes each one a string);
* what changes at run time is read through the module and never imported by name (see ``kit``'s docstring). Inside
  ``add`` the name ``kit`` is the :class:`~agent.mcp_server.tools.kit.Kit`, so a tool module that needs ``WINDOWS`` or a
  wait imports the module under another name, ``from agent.mcp_server.tools import kit as kit_module``;
* ``kit.job`` is set after the module that registers ``job_status`` has run, so a tool reads it when it is called and
  ``add`` does not take it with the others (``recipes`` asks for it through a function of its own, so that it can be
  added before ``work``);
* of this server a tool module imports only ``kit``, ``schemas``, ``questions`` and ``paths``, of All-Well only
  ``agent.protocol`` besides, and never ``server``.
"""
