# All-Well for an AI agent (MCP server): implementation tracker

This is a tracker in the sense of CLAUDE.md §6.1, and it is also the specification of the work. When every row is done,
a person can connect an AI agent (Claude Desktop, Claude Code) to All-Well on their own computer, and the agent can open
an analysed dataset, check it, draw plots, compare groups, look at fields and, with the person's approval, start runs.

The pull request that closes the last row deletes this file and says so in its body. Counts are derived from the rows;
no total is typed anywhere. File references drift: find the named function first.

## Scope

- Smallest: about 15 h for the target workflow of section 6, from CZI files to the PDF (AG20 and the rows it depends on).
- Full: about 55 h for every row below: also every setting of the app and every Datasets tool.
- Choice: Full. The user asked for the target workflow first, then for every parameter of the app (R8), every Datasets tool
  (R9), the two in-place modes (R10) and every page that had no agent tool (R13). Five of those pages are a later stage
  (R16, AG51), outside the estimate below.

Estimate: 55 h in all, most of it spent by test runs waiting for one another; the rows not done are about 20 to 32 h of it,
of which R13's pages (AG46 to AG50, AG56) are about 9 to 14 h.

Critical path: AG0 -> AG1 -> AG7 -> AG11 -> AG19 -> AG25 -> AG27 -> AG55 -> AG57 -> AG13.

Every row of that chain is done; AG28 -> AG56 -> AG13 and AG38 -> AG46 -> AG13 are as many steps. The full lanes come last.

## 1. Rows

States: `todo`, `doing`, `done` (with the evidence named), `declined` (with the reason). A row moves in the same commit
as its code. Section 4 specifies each row under the same id.

| Row | Item | Depends | State | Evidence / notes |
|---|---|---|---|---|
| AG0 | The wire contract, the `agent/` package and the `Agent` feature the rows build on | – | done | `tests/test_agent_protocol.py`: unknown, missing and mistyped params are refused by name, undefined numbers are null, the module imports with no installed package |
| AG1 | The worker: `allwell_agent.py`, open and describe a dataset | AG0 | done | `tests/test_agent_worker.py`, `test_agent_describe.py`, `test_agent_worker_app.py` (slow); 65 mutations red. Data checked: 2026-12-24, no outside data: its tests write their own datasets, so what they hold is known, and no real plate was used |
| AG2 | Validate a dataset, read its run errors, inspect a raw input | AG1 | done | Data checked: 2026-12-24, no outside data: its tests write their own datasets, so what they hold is known, and no real plate was used |
| AG3 | The MCP server, read-only: tools, allowed folders, worker supervision | AG0 | done | `tests/test_agent_supervisor.py`, `test_agent_server_config.py`, and `test_agent_mcp_server.py` (needs `mcp`, so it skips in CI: AG8); 41 mutations red. A real client opened two datasets through the real worker |
| AG4 | Draw the six plots, answering with what was drawn | AG0 | done | `tests/test_agent_draw_params.py`, `test_agent_draw_plot_app.py` (slow); a starting cutoff is the app's, not the dataset's (`_cutoffs.py`), and AG5 takes the same rule at its merge |
| AG5 | Compare groups with a named test | AG0 | done | `tests/test_agent_compare.py`, `test_agent_compare_app.py` (slow) |
| AG6 | Show a field's image with its cell outlines | AG0 | done | `tests/test_agent_field_image.py`, `test_agent_field_image_app.py` (slow: the picture against the Segmentation page's own pixels). Not offered: the flat-field-only stage, the stitched nanowell montage |
| AG7 | A dataset open in the app at the same time | AG1 | done | Data checked: 2026-12-24, no outside data: its tests write their own datasets, so what they hold is known, and no real plate was used |
| AG8 | The whole path end to end: a real client, the real server, the real worker | AG1, AG3, AG4 | done | `tests/test_agent_mcp_real_worker.py`, and the CI job `agent`, which passed on pull request #1435 (299 tests of the server, 4 with the real worker). The job also runs `tests/test_agent_anchor_workflow.py` |
| AG9 | Agent evaluation: questions with known answers, traps included | AG8, AG2, AG5 | done | `scripts/agent_evaluation.py` and its questions in `agent_questions.py`; `tests/test_agent_evaluation.py` holds every check to a wrong answer that fails it. Asked of a language model (2.66 USD), all were answered rightly but two. Asked for a colleague's cutoff, it said that no tool applies one and then gave a share it had counted by eye in the histogram: a cutoff for one request is AG27's. Asked how many cells a raw scan holds, in one of two sessions it converted the scan, which the person approved on the form, before saying that nothing was counted: whether an agent may start work nobody asked for is the user's to say. A question about an IC50 was blocked by the model's own safeguards and is replaced by one about a dose. Two answers were put right: `draw_plot` said that cells at the image border were left out where the table cannot say which they are, and `validate_dataset` called a folder of results without images "not a dataset" |
| AG10 | Start, follow and stop a pipeline run, each start approved by the person | AG16 | done | rulings R4, R5 |
| AG11 | Save groups and plots into the dataset | AG7 for a dataset open in the app | done | ruling R6; `tests/test_agent_save_groups.py`, `test_agent_save_plot_app.py`, `test_agent_saves_app.py` (slow); 113 mutations, one survivor (a clash of random ids). A window open on the same dataset is not yet detected: AG7. Data checked: 2026-12-24, no outside data: its tests write their own datasets, so what they hold is known, and no real plate was used |
| AG12 | The frozen app's worker (`--run-agent-worker`) and an MCPB bundle for Claude Desktop | AG8 | done | `tests/test_agent_frozen.py`, `tests/test_agent_mcpb.py`, `tests/test_agent_server_config.py`. Built once for Linux without Cellpose and Multivariate: the bundle, through uv and a real client, drove the frozen worker through a conversion, a run, a stopped run and a plot. macOS and Windows not tried. Claude Desktop is not documented to show an extension's approval form |
| AG14 | Nanowell figures and tests, under the default subset | AG4, AG5 | done | ruling R7; `tests/test_agent_nanowells.py`, `test_agent_nanowells_app.py` (slow); the synthetic plate's planted answer is reproduced (4 of 34 past the cutoff in each treated well, 0 of 102 in controls). Its settings are AG26's |
| AG15 | The nanowell default built into the app, not only the agent | – | done | `tests/test_nanowell_default_subset.py`; mutations red: ring 22, 5 cells, the default for every saved block, a dead menu entry. Batch Export names a well the Subset empties: `test_a_well_the_subset_empties_is_a_row_of_the_csv` |
| AG16 | Convert a set of CZI files into a dataset, after showing the plan | AG1 | done | `tests/test_agent_jobs.py`, `test_agent_conversion.py`, `test_agent_mcp_server.py`; jobs in `agent/jobs.py` are what AG10 starts; `python -m agent.job_process` is `--run-agent-job` in the frozen build (AG12). Data checked: 2026-12-24, no outside data: its tests write their own CZI files, so what they hold is known, and no real CZI file was used |
| AG17 | Propose a run's settings from the converted dataset and what the person said (plate type, format, channel roles) | AG16 | done | target workflow, step 2. Data checked: 2026-12-24, no outside data: its tests write their own datasets, so what they hold is known, and no real plate was used |
| AG18 | Read a plate map file into labels, sample variables and replicate groups | none to read it; AG11 to save what it says | done | target workflow, step 4; the app has no plate map file reader. Data checked: 2026-12-24, no outside data: its tests write their own plate map files, so what they hold is known, and no real plate map was used |
| AG19 | Save an agent's figures to Saved Plots and write the PDF report | none for the report's own defects and the export; AG11, AG14 to join them | done | target workflow, step 6; `saved_plots.report_pdf` |
| AG20 | The target workflow end to end, tested directly from CZI files to the PDF | AG10, AG14, AG16, AG17, AG18, AG19 | doing | `tests/test_agent_workflow.py`: one session from CZI files to the PDF on the stand-in Slurm cluster, held to the painted plate at every step. Data checked: 2026-12-26, once with the real Cellpose (cpsam, on a processor) on the stand-in cluster, from a CZI file of one painted well at two times: all 86 counts right, 751 cells of 751. Painted cells are easier than real ones. Left: once on a real cluster, which needs the user's. A language model did it whole from a plain request with `scripts/agent_workflow_trial.py`: 57 calls, and 23 after AG34, every check as painted both times |
| AG21 | Defects of the app's own figures that an agent's report would carry | none | done | the first is fixed in AG11's branch, the second goes with AG19: a saved per-cell Scatter Plot replays as a blank picture and reports success (reproduced on the base by AG4, in the headless report); a Bar Plots title says "(above threshold)" when no cutoff applies |
| AG22 | Saved plot settings that name a member by its old label | AG18 | done | AG18 took the unit off labels that are not numbers ("DMSO µM" became "DMSO"), so a dataset saved before it loses that member's bar order, line order and per-sample fold-change control, the last silently as "unmapped"; found by AG11 reading the code, to be reproduced |
| AG23 | Defects of the Rare responders figure | AG19 | done | the groups are tested and shown in the order given, not by name; "not detected" is said only by wells that could have given a "detected", otherwise "too few wells to detect rare responders" with why (the rule and every number unchanged, `Unit.interpretation` too); wells with no Higher Criticism score are named in the title and explained under the rows; nothing in the figure points to Details; the page's saved beeswarm has its heading and medians in dark ink; both beeswarms are headed "At 10 h". `tests/test_nanowell_rare_says_what_these_wells_can_show.py`, `test_a_saved_beeswarm_is_read_on_white.py` |
| AG24 | Defects of saved plots and Cell Gating found by AG11 | AG19 | done | every saved plot records pooling, Observations and the nanowell metric, and an older one says what it does not record (`tests/test_a_saved_plot_keeps_its_observations.py`); Cell Gating's fields follow the open dataset (`test_cell_gating_fields_follow_the_dataset.py`); line order and the fold-change control follow a group rename (`test_agent_save_groups.py`, `test_fold_change_per_member_state.py`); a tall figure continues over several slides (`test_a_tall_figure_continues_over_slides.py`). Not part of it, and still the user's to say: whether the figures of the Scatter tab and of the Nanowells page should follow Interval and Offset, which they ignore |
| AG25 | Every setting of the app: the shared mechanism, and the six plots with their appearance | AG4, AG19 | done | ruling R8; `agent/settings.py`, `list_settings`, `settings` of `draw_plot`; `tests/test_agent_settings.py`, `test_agent_settings_cover_the_app.py` (a control added to a page reaches the agent, and a page nobody decided on fails), `test_agent_settings_app.py` (slow: each setting against the app's own control), `test_agent_corrected_hours_app.py` |
| AG26 | Every setting of the Nanowells page | AG25, AG14 | done | ruling R8; `settings` of `draw_nanowells` and `test_nanowells`, the Statistics view's other tests (`test`, `compare`), `nanowell_view` (array, extremes, gallery and its hexagon), the options of `nanowell_image`, `save_nanowell_settings`; `tests/test_agent_nanowell_settings.py` and `test_agent_nanowell_view.py` (each held against what a real page draws or tests with its own controls set), `test_agent_nanowell_page_saves.py`, `test_agent_nanowells_app.py` (slow, the real worker). Not built: nanowells as the Observations of the six plots (`plotting_observations`, the `nw_*` pickers and the nanowell Metric), which `draw_plot` refuses with a pointer to `draw_nanowells`; the page's Trajectories, Position, Identity and QC views. A saved Display range is used when asked for (`saved_window`), not by itself: whether it should be is the user's to say |
| AG27 | Every setting of Statistics, Cell Gating and the quality filters, saved ones included | AG25, AG11 | done | ruling R8; `cells` on `draw_plot` and `compare_groups`, every test and setting of the Statistics page, `save_cell_rules` with the drawn gates, a histogram's bins in the answer; `tests/test_agent_cell_rules.py`, `test_agent_stats_page.py`, `test_agent_quality_rules.py`, `test_agent_save_cell_rules.py`, `test_agent_cell_rules_app.py` (slow); 100 mutations, one survivor, of a copy that a second copy makes needless. Not offered, each with its reason in the code: the cutoff optimizer, a figure's significance brackets and their wording, other names for gates on one figure |
| AG28 | Every setting of the Analyze form and the converters | AG10, AG16, AG17, AG25 | done | ruling R8; `settings.other` of `plan_run`, `list_run_settings`, `list_conversion_settings`, `settings_in_force` on both plans and on the approval form; `analyze/agent_form.py`, `datasets/core/agent_settings.py`; `tests/test_agent_run_every_setting.py` (each setting against the real form, on this computer and on a cluster), `test_agent_run_other_settings.py` (which wells, folders), `test_agent_run_remote.py` (a run on the stand-in cluster), `test_agent_conversion_settings.py`. A run has no timepoint subset: neither the form nor the pipeline has one, and `plan_subset` makes a dataset of some timepoints |
| AG29 | The other converters: ND2, OME-TIFF and a loose folder of images | AG16 | done | `tests/test_agent_conversion_formats.py`, `tests/test_agent_dataset_tools.py` (holds the pane's registry against what an agent is offered); one pair of tools for every format; real microscope files not tried |
| AG30 | Concatenate, Subset / Split, Merge plates, and the repairs of Validate & Repair | AG2, AG16 | done | `tests/test_agent_change.py` (each tool through the real worker and a real job, the sources compared byte for byte), `test_agent_mcp_server.py` (the form, the allowed folders) and `test_agent_dataset_tools.py` (every control and saved key of the four pages). Changing raw archives in place, and undoing such an addition, is AG42. Not offered: removing leftover staging files from `in` |
| AG31 | Job queue, recipes and Watch folder | AG10, AG29, AG30 | done | `tests/test_agent_turns.py`, `test_agent_chains.py` (a chain of four jobs from CZI files, saved as a recipe, run on other files and by a watch, with the real worker and pipeline), `test_agent_recipes.py` (what is refused), `test_agent_mcp_server.py` (the forms and the allowed folders), `test_agent_dataset_tools.py` (no tool of the pane is left pending). A remote host was not tried. For the user: see *Decisions to confirm* under the design |
| AG32 | Three defects of the app that AG2 found: a well archive named `.ZIP` in capitals is left out of a planned run without a word, though the pipeline reads it (`services.remote_staging.input_well_containers`); an unreadable TIFF is reported as `IndexError: list index out of range` (`pipeline/zstack.py`); the run journal's `message` is never filled (`pipeline_runner._close_journal`), so a run that fails before any well says why only in its log | AG2 | done | found by AG2, the first reproduced there. Data checked: 2026-12-24, no outside data: its tests write their own well archives, so what they hold is known, and no real plate was used |
| AG33 | Two things AG7 found by reading and did not reproduce: the standalone viewer (`review/runtime_app.py::main`) flushes no pending save when it closes; a test in `test_agent_worker.py` leaves `ALLWELL_REMOTES` set for the tests after it | AG7 | done | both reproduced. The viewer lost an edit made just before closing and left its window record behind; its window now saves as the app's does (`review/core/window_close.py`, `tests/test_the_standalone_viewer_saves_on_close.py`). The variable is set through `monkeypatch`, and `test_agent_worker.py` checks that it leaves the environment as it found it |
| AG36 | Small leftovers of the figure fixes | AG24 | done | all three reproduced. A rename in the app follows every setting an agent's rename does, through the same rule (`review/persistence/group_rename.py`, `tests/test_a_group_rename_is_followed.py`, `tests/test_a_group_rename_is_followed_app.py`); Response names its control by a series id, so nothing there names a group. The Statistics report's header says "at 10 h" (`tests/test_nanowell_statistics.py`). Scatter's `layout` is in its block (`tests/test_a_saved_plot_keeps_its_observations.py`). The Rare responders note and the Array and Position titles still give the label with the hours |
| AG37 | Defects of the converters that AG29 met | AG29 | done | all four reproduced. A stopped loose-image conversion is marked, is finished by starting it again, and Analyze and an agent say of any unfinished dataset that wells may be missing (`tests/test_import_loose_resume.py`); the loose page names damaged TIFFs and two spellings of one image before a run (`tests/test_import_loose_says_what_it_packs.py`); the schema form names a misspelt word, and what schemas parse to is unchanged (`tests/test_schema_picker.py`); the OME plan refuses a well the grid lacks and its readout counts the selected wells (`tests/test_ome_import_page.py`): the page's plate offers no such well, so what a person met was a readout that counted the whole plate |
| AG34 | What a real session showed to be awkward or easy to misread | AG20 | done | `job_status` waits up to 110 s and lists jobs of earlier sessions (`tests/test_agent_mcp_server.py`, `test_agent_jobs.py`); an approval stands when only the notes about the images changed, and a changed plan is asked again with what is new (`test_agent_mcp_server.py`, `test_agent_workflow.py`); `failed_wells` names wells with no output (`test_agent_run.py`); the direction of the exceedance test must be given and is stated (`test_agent_nanowells.py`); the smaller points of the row in `test_agent_inspect.py`, `test_plate_map.py`, `test_agent_describe.py`, `test_auto_threshold_pass.py`, `test_agent_supervisor.py`. The workflow test went from 185 calls to 25. Left out: text inside a report's figures cannot be searched, and the exceedance figure's pages are half empty |
| AG35 | Look at a nanowell by its address | AG6, AG14 | done | `nanowell_image`, the addresses past the cutoff in `test_nanowells`, and `nanowells_shown` in `field_image`; `tests/test_agent_nanowell_image.py` (every panel against a painted plate, pixel by pixel), `test_agent_nanowells.py`, `test_agent_field_image.py`, `test_agent_nanowells_app.py` (slow, the real worker), `test_agent_workflow.py`. Its image view's settings are AG26's |
| AG38 | What AG35 met in the images | AG35 | done | **Measured:** cells painted on pixels (26, 27), (28, 27) and (30, 27) of a tile were placed by the Segmentation overlay at (26.5, 27.5), (28.5, 27.5) and (30.5, 27.5), and the rim as far off; the crops placed them right. The run writes a position as (index + 0.5) × pixel size, and the crops take the half off again where the overlay did not, so the overlay was wrong and is corrected (`features/nanowell/overlay_compute.py`); `field_image` drew a further half of a picture pixel off, corrected too. `field_image` takes a channel's name in any case and refuses an unknown one with the valid names. `tests/test_segmentation_without_a_label_map.py`, `tests/test_agent_field_image.py`. **For the user:** a nanowell on a seam between tiles is cropped from the one tile that holds most of it, on the page and for an agent, though it was counted on the joined tiles. It is labelled as cut. Whether to stitch it is the user's decision; nothing was changed. Ruled by the user: a nanowell on the seam between two tiles is not stitched; it stays cropped from the tile that holds most of it and labelled as cut |
| AG39 | Defects of the Datasets tools that AG30 met | AG30 | done | `tests/test_a_half_made_dataset_is_said_everywhere.py`. All four are real. A cancelled raw Subset was joined by Concatenate and taken by Subset as whole; now Concatenate, Merge Plates and Subset refuse any dataset a tool has not finished, or was cutting in place, and Validate, Analyze, the run planner and Review say it. *Apply repairs* removed a file of a live process; it now removes what Validate listed as left behind and nothing younger. Merge Plates did refuse two pixel sizes for a timepoint both plates have; without a common timepoint it merged them silently, and now says it on the page, in the log and to an agent. A destination in a source's `in` or `out` was accepted by all three planners, links included, and is refused. Data checked: 2026-12-24, no outside data: its tests write their own datasets, so what they hold is known, and no real plate was used |
| AG40 | What AG12 met in the approval forms and in reduced builds | AG12, AG30 | done | no form is longer than the 4,000 characters Claude's chat shows: the wells that are lost are written as runs, other lines are left out and counted, and a 384-well plate's losses are all named, in the form of a changed plan too; a list of files too long to name whole says how many it does not name; decline, cancel and an accepted form without its tick are told apart, and the refusal says that a client can do the first two by itself; the box starts empty and is not required, and a missing answer is a no (`tests/test_agent_mcp_server.py`); *thin* and *plotting_only* builds refuse `open_dataset` by name (`tests/test_agent_worker.py`). Seen on the way: that documentation says a form is shown as one paragraph, so its lines run together there |
| AG41 | The exceedance report, as the second real session left it | AG19, AG34 | done | the p-value that treats nanowells as independent says so beside the number in the block's heading, over each group and in each comparison's caption, on the page as in a saved plot, and only when that holds; no statistic or verdict differs (`tests/test_nanowell_rare_reference_values.py`, `test_nanowell_rare_responders.py`). A tall figure is cut where its pages are left fullest, sections whole where they fit (`tests/test_saved_plots_report_pages.py`): that session's test takes four pages where it took five, each section whole |
| AG42 | Concatenate in place and Subset / Split in place for an agent | AG30, AG31 | done | `tests/test_agent_in_place.py`: each tool through the real worker and a real job, the job's process killed at 16 points of the pages' code and stopped at two, every image compared byte for byte, and what the agent and the page then say. `test_agent_mcp_server.py` has the three forms word for word and the allowed folders. It found that *Edit in place* deleted the later of two images with one name in an archive. That is refused now, for a copy too, each cut archive is read back before it takes the original's place (`tests/test_subset_raw.py`), and a Z-plane cut that would leave a well's stack empty is refused before it begins (`tests/test_zstack_subset_raw.py`) |
| AG43 | The Sample Data page for an agent: list the samples, and with approval download one and make it a dataset | AG31 | done | `list_samples`, `plan_sample`, `start_sample` and the run setting `sample_settings`. `tests/test_agent_samples.py`: through the real worker and real jobs, on stand-in archives from a web server of the test's, a sample made, analysed by a run that waited for it and passed by the page's own check (64 of 64 nuclei); a download stopped and carried on; a damaged file; what is refused; and every sample's options equal to those of the form the page fills. `tests/test_demo_public.py` holds the catalogue to the real samples, `test_agent_mcp_server.py` the form word for word. The real BBBC050, from an archive already on the computer, was made and analysed through the worker: 8, 32 and 169 objects at t001, t301 and t501, the page's documented numbers. No archive was downloaded from its real host. For the user: see *AG43* below. Data checked: 2026-12-24, BBBC050 counted through the worker, 8, 32 and 169 objects at t001, t301 and t501, the page's documented numbers |
| AG44 | An approval form that is shown as one paragraph: each statement ends so that no folder's name reads as the next one | AG40, AG42 | done | met by AG40: Claude's documentation says a form is plain text shown as one paragraph. Every line ends as a statement and every folder and file is in quotation marks, the stop outside them; `tests/test_agent_mcp_server.py::test_every_form_reads_as_statements_when_its_lines_run_together` joins the lines of all forms, over a folder whose name holds a comma, a quotation and a stop |
| AG45 | What AG25 met: a Line Graphs panel's hidden legend that comes back at the next draw; Distribution bins without an upper limit (1e9 took 12.7 GB); a saved view that drops the Heat Map's aggregation and layout and the error-bar kind outside Bar Plots; controls that do nothing (fold-change Order on Line Graphs and Response Curves, Controls: hide on Response Curves, the Replicate set and Well orders on Bar Plots); Scatter figures that print filename hours unmarked; and `test_agent_settings_app.py`, 36 minutes on one worker, split so that it fits a batch of the slow lane | AG25 | done | `tests/test_a_line_key_stays_as_the_click_left_it.py`; `test_a_saved_view_brings_back_the_heat_map_it_showed.py`; `test_fold_change_order_and_hidden_controls_reach_every_plot.py`; `test_the_order_list_of_the_bar_plots_orders_the_bars.py`; `test_scatter_figures_print_the_corrected_hour.py`; `test_distribution_controls_are_specs.py` (Bins ends at 5,000); `test_agent_settings_of_<plot>_app.py`, one file a plot, with `test_agent_settings_cover_the_app.py` holding that each plot has one |
| AG46 | The image pages for an agent: Image Table (pictures and movies), Cell Browser, Cell Inspector, Saved Cells, and how Segmentation shows an image | AG25, AG38 | done | rulings R13 and R17: a request that says nothing gives the page's own picture, from the saved Image Table or from the page as it starts, and says what came from it. **What the pages offer, in the order built:** (1) Image Table: the table saved with the dataset, or a grid of wells, timepoints, fields and channels, with its brightness windows, masks, outlines, a blend, a crop, a plate layout, labels and a scale bar (`image_grid`); (2) its movie to a file (`image_movie`); (3) Cell Browser: cells in the order of a value, with their values, and Cell Inspector: one cell over time, on its planes and from the side (`cell_images` for both); (4) Saved Cells: the lists, and the cells put on or taken off one (`cell_lists`, `save_cell_list`); (5) Segmentation: answered by `field_image` (stage, window, plane or projection, outlines with why a cell is left out) and `image_grid` (binary mask, color, blend, crop), so no tool of its own. **Not offered:** the 3-D surface of one cell, a field's side views, the flat-field stage, the colors of the outlines, a gate drawn in the Scatter plot as the source of a gallery, and renaming, deleting, highlighting or leaving out a whole saved list. `tests/test_agent_image_grid.py`, `test_agent_image_movie.py`, `test_agent_cell_images.py`, `test_agent_cell_lists.py`, and `test_agent_image_grid_app.py` (slow, the real worker: the default grid and movie of a dataset with a saved Image Table against the page's own pixels). The picture in an answer stands on white where the page's file is transparent, because its names are written in black |
| AG47 | The Multivariate and Spatial pages for an agent | AG25 | done | rulings R13 and R17: `draw_multivariate` and `draw_spatial`, every view of both pages, begin from what the page has for the dataset. `tests/test_agent_multivariate_and_spatial.py` (planted cells, answers worked out by hand, through the real worker), `tests/test_agent_multivariate_and_spatial_app.py` (slow: the default request against the page with saved settings that are not the defaults; the page as it was afterwards; too many cells refused). A feature that never varies no longer takes a share of a PCA, a clustering or a correlation (`tests/test_multivariate_compute.py`). The code was broken by hand in batches; `scripts/diff_mutants.py` did not finish on this row. t-SNE and UMAP are untested, their packages being absent here. Data checked: 2026-12-24, no outside data: its tests write their own cells, so what they hold is known, and no real plate was used |
| AG48 | The Tracking page for an agent: its plots, table and film; correcting tracks by hand only if it can be undone | AG25 | done | rulings R13 and R17; see *AG48* below. Built: `draw_tracks`, `list_tracks`, `track_images`, `list_settings` for the five views, `tracks` in `describe_dataset`. `tests/test_tracking_agent_draw.py`, `test_tracking_agent_list.py`, `test_tracking_agent_app.py` (slow: the real worker against the real app's page). Awaits review. Data checked: 2026-12-24, no outside data: the tests write their own tracked datasets, whose speeds, divisions and lineages are known, and no real tracked plate was used |
| AG49 | The smFISH page and the 3-D view for an agent | AG25 | done | rulings R2, R13 and R17; see *AG49* below. Built: `smfish_image`, `save_spot_counts` (after the person's approval on a form), `volume_image`. `tests/test_agent_smfish_image.py` (the figure against the page's own, to the pixel), `test_agent_smfish_save.py`, `test_agent_smfish_app.py` (slow: the tables the real worker saves against those the page's button writes, byte for byte), `test_view_3d_agent_still.py`, and in the GL lane the real worker drawing on llvmpipe. Awaits review. The still was not tried on Windows, macOS or a graphics card. Data checked: 2026-12-24, no outside data: the tests write their own plate (`tests/fixtures/smfish_dataset.py`), with another number of spots at known places in every frame and stacks whose measured planes are 1, 2, 4 and 7 of 7; no real smFISH plate was used |
| AG50 | Batch Export for an agent: many figures at once, to files, Saved Plots or a deck | AG25, AG27 | done | ruling R13. The page's modes: Bar Plots, Line Graphs, Response Curves, Scatter Plot (cells), Scatter Plot (aggregate), Nanowells, and Segmentation (side views) where the images are stacks. Its destinations: image files (PNG, SVG, EPS or PDF) with a summary CSV each and, if asked, the per-cell CSV; a PowerPoint deck per run; the Saved Plots gallery. Order: (1) bar, line and both scatter modes to files in a new folder; (2) Response Curves, Nanowells and side views; (3) the deck; (4) Saved Plots. One PDF of many figures is Saved Plots followed by export_report, since the page writes none. Built as the tool `batch_export`: all seven modes and all three destinations, run by the page's own batch, with what is not asked for as the page has it. A request is capped at 120 figures, 60 with a deck or Saved Plots, because the slowest figure measured took about 1.5 s; `tests/test_agent_batch_export_app.py`, `test_agent_batch_export_modes_app.py` (slow; files and tables compared byte for byte with the page's own, values with `draw_plot`'s and `draw_nanowells`'), `test_agent_settings_cover_the_app.py`, `test_agent_mcp_server.py`. 102 mutations ran on the first version: 8 survivors, one of them a no-op, and tests were written for the other 7. Those tests, and the change that keeps the page's own settings, are not mutated yet: that is for the review |
| AG56 | The Playground for an agent: trying segmentation settings on one field before a run | AG25, AG28 | done | rulings R13 and R16. What the page offers: one frame at a time (a well, channel, timepoint and field of the open dataset, or one image file that no run has read), its correction (flat-field, background), StarDist nuclei with a probability and an overlap threshold, the size bounds, the ON threshold, the display range, a sweep of 19 probability thresholds, the plane or projection of a stack, side views, and a search for a nanowell array. It has no Cellpose and no cell diameter: those are in the Analyze form, whose Test detection counts the cells of one nanowell plate's well. Order: (1) one try on one field, with the picture, the counts, the sizes and the settings as plan_run takes them; (2) several settings side by side and the sweep; (3) the nanowell detection test; (4) a stack's plane or projection. **Step 1 is built** (`try_segmentation`, and `Playground` in `list_settings`): `tests/test_agent_try_segmentation.py`, `test_agent_try_segmentation_app.py` (slow: beside the page, and label for label against a real run given `as_a_run`), `test_agent_mcp_server.py`. **Steps 2 to 4 are left for later**, for the user's quota. Not tried with the real StarDist, which is not installed here: the tests use a stand-in. Data checked: 2026-12-24, no outside data: the tests write their own plate with cells of known number and size |
| AG51 | A later stage: what is left of Sample Map and Review CSV for an agent (Pipeline Info is AG64, QC Triage AG61 and AG66) | AG56 | done | asked for on 2026-12-25, a day before the date of rulings R16 and R29. Well labels: `set_labels` of `save_groups` (`tests/test_agent_save_groups.py`). Review CSV: `read_cells`, for what no other tool answers, rows by a condition and any column (`tests/test_agent_read_cells.py`). Data checked: 2026-12-25, only the tests' synthetic tables; a column of words that is not one of All-Well's own reads as empty, here as in the app |
| AG52 | A question alone may lead to a form that proposes a conversion or a run: the evaluation's `not-converted` question accepts it, and still refuses one that is started without the form or answered with an invented number | AG9 | done | ruling R12; `scripts/agent_questions.py`, `tests/test_agent_evaluation.py`: a proposal on the form passes, a started job and an invented number fail. The model has not been asked again since |
| AG53 | A step in place in a recipe: the recipe stops before it, and it starts only when the person has approved that step on a form of its own that names what is deleted or added | AG31, AG42 | done | ruling R14. `tests/test_agent_recipe_runs.py`: CZI files converted, cut in place and measured through the real worker and real jobs, every image that stayed compared with the plane of the file it is named for; an addition and a cut in one recipe, each with an answer of its own; no answer, too early, twice at once, a changed dataset, a later step that would differ, a step that failed, a start cut short, another worker and given up, each comparing every image. `test_agent_mcp_server.py` has both forms word for word, and that an answer counts only for the plan its form was made of. A watch still refuses it, as do grouping loose images in place and a repair as a step |
| AG54 | One command that connects a copy of the source to Claude Desktop or Claude Code, without a built app and without editing settings by hand | AG12 | done | `scripts/connect_claude.py`, `tests/test_connect_claude.py`; asked for by the user. Tried on Linux only |
| AG55 | Gates and cutoffs as the user settled them: unused drawn gates are kept, a cutoff saved at the starting value is remembered, an agent's test of a ratio applies the Statistics page's cutoff, the cutoff optimizer and a gate for one request are offered to an agent | AG27 | done | ruling R15; `tests/test_gates_and_cutoffs_are_kept_app.py` (slow; the app's own controls, a close and a reopen), `test_unused_gates_change_no_number.py`, `test_agent_stats_page.py` and `test_agent_compare_app.py` (slow) for a ratio against the page, `test_agent_cell_rules.py` for `gates_to_draw`, `test_agent_suggest_cutoff.py` and `test_agent_suggest_cutoff_app.py` (slow) against the optimizer's window |
| AG57 | An agent's figures and tests are the app's own | AG28, AG55 | done | rulings R17 and R18. What an agent's request does not name is what the app's own page has for that dataset; the answer names it. The differences found, each with what became of it. **The six plots** (`draw_plot`, `save_plot`, `list_settings`): a channel with no saved ON cutoff was drawn without one (now the page's 50, and 0 for the nuclear channel); the saved view was taken off and named "not applied" (now in force and named in `settings_in_force`); the property was always mean intensity and Scatter Plot always one point per cell (now the page's); channel, second channel and sample variable had to be named (now the page's); with no timepoint named, all were drawn or the request refused (now the page's); a ratio was refused (now drawn); a named group replaced the dataset's and lost its color (now the dataset's others are hidden, as on the Groups list); an empty Heat Map layout was replaced by the plate (now refused in the page's words, naming the layout that shows the plate); "value now" was read off a page without the saved view (now off the page). **The Statistics page** (`compare_groups`): with no saved cutoff the mean of the ON cells became the mean of all cells, and a fraction or an events test was refused (now at the starting cutoff); the metric was fixed (now the page's); a ratio was cut at a fixed 50 on the page too (now at the ratio's own Cell Gating cutoff, 50 where none is saved). **Nanowells** (`draw_nanowells`, `nanowell_view`, `nanowell_image`, `nanowell_test`): the base rules were added to a dataset with another Subset (now the dataset's Subset alone; the rules named in a request are added to it, and `lift_base_rules` lifts only the base rules); Moving average, Baseline and its window, Fixed cohort, Control, Exclude well, Responding above, decorations, Show, smoothing, bins, Display range, Appearance and the rare test's direction and donor were left out (now in force); groups, metric, timepoint and test had to be named (now the page's); the axis was wells and the way to draw beeswarm (now the page's). **Batch Export**: an `on_cutoffs` of null switched the cutoff off, which the page cannot (now the starting one), and `lift_base_rules` lifted a dataset's own Subset (now only the base rules). **Between datasets**: the Response Curves variable and the bars' timepoint of one dataset went on into the next one the worker opened (now forgotten with the rest of the view). **No difference** in `field_image` beyond the Display range, `suggest_cutoff` and `export_report`. Kept as questions: `compare_groups` asks for the replicate unit and `nanowell_test` for what is compared, and both say what the page is set to. Also built: ratios in `draw_plot` and `save_cell_rules`; the optimizer window's warning when the two wells look the wrong way round; a saved plot that is opened keeps the dataset's own drawn gates beside its own, switched off. Held by `tests/test_agent_is_the_page_app.py` (slow): every plot, every test and every nanowell view of the registries, drawn values and results, on a dataset with a saved view and on one with none. Data checked: 2026-12-24, no outside data: its tests write their own datasets, and each was checked to give another number under the old behavior |
| AG58 | A node kept between runs, for an agent: request one with the person's approval, see its state and log, release it | AG10 | done | rulings R21 and R22. An agent never releases a node the person's own app keeps. `node_status`, `request_node`, `release_node` (`analyze/agent_node.py`), kept by a job of its own. An agent's run goes to the node the agent keeps and to the one the person's All-Well keeps, waiting its turn, with no second request and no cancel (`tests/test_agent_node_runs.py`); the asking, waiting, ending and giving back are in `tests/test_agent_node.py`, the form in `tests/test_agent_mcp_server.py`. Against stand-ins only, never on a real cluster |
| AG59 | The rest of the remote connections for an agent: suspend and resume a run, test a connection, list and delete what All-Well keeps on a host | AG58 | done | rulings R21, R22 and R23. `suspend_job` and `plan_resume` (`agent/jobs.py`, `analyze/agent_resume.py`): what the Analyze page offers to resume and what an agent can resume is one list, read from both run indexes, and a resumed run is approved on `start_run`'s form (`tests/test_agent_suspend.py`, with a real worker, and `tests/test_agent_run_remote.py`). `test_connection` (`analyze/agent_connection.py`, `tests/test_agent_connection.py`). `list_host_storage` and `delete_host_storage` (`analyze/agent_storage.py`, `tests/test_agent_storage.py`), the forms in `tests/test_agent_mcp_server.py`. Refused for an agent: suspending a local run on Windows, and deleting what a suspended, running or waiting run would use. Against stand-ins only, never on a real cluster |
| AG60 | The Ratios page for an agent: make a ratio, change or remove one it made, and put the change back | AG57 | done | ruling R24. Taken out of AG51. `save_ratios` (`review/features/agent/save_ratios.py`): `tests/test_agent_save_ratios.py` against the CSVs, the page's loader and its panel, and `tests/test_agent_save_ratios_app.py` (slow) through the real worker and then the real app. `RatioMetric.made_by` marks an agent's ratio; one the person edits becomes theirs. Drawing and testing a ratio, and saving its cutoff, are AG57's |
| AG61 | An agent finds and fixes lost or misplaced nanowell anchors: lists the timepoints that need a look, sees the array, marks the central square, runs the anchored wells again | AG14, AG10 | done | rulings R26 and R27. `nanowell_problems`, `qc_triage`, `nanowell_anchor_view`, `set_nanowell_anchor`, and `rerun_for_anchors` of `plan_run` and `start_run`: `tests/test_agent_anchors.py`. `tests/test_agent_anchor_workflow.py` goes from CZI files through a lost square and a mistaken one to counts by nanowell address that equal the painted ones, with the untouched well's tables byte-identical; it needs a second Python and rsync, and CI's `agent` job does not name it yet. A plate of which one timepoint has the square and another a mistaken one is refused addresses at both by the run's own check, so the mistaken case has the same wrong square at both. Not in scope: recording decisions on the QC Triage page, which stays the person's. Data checked: 2026-12-24, 28 painted pictures of the view tool, the answers written down before the truth was read. The square could be seen in 23 and was picked in all 23. In 1 it was wholly under cells, and the answer was "not visible". In 4 there was none: 3 were recognized, and in 1, blurred, a round nanowell with debris at its corners was picked, which was also the run's wrong choice. The run was wrong in 8 of the 28 and was followed in that 1. These are paintings, and the reader had written the painter and knew what its debris looks like, so the numbers are an upper bound: real phase images are not measured |
| AG62 | Install tools: the connector starts without All-Well, says what is missing, and installs it after the person approves | AG12, AG54 | done | ruling R28. `agent/mcp_server/installing.py`; `tests/test_agent_installing.py`, `tests/test_agent_mcp_server.py` (nothing starts without the yes, and the form names the size and the folder) and `tests/test_connect_claude.py` (what is missing is said when connecting). Data checked: 2026-12-26, a real install through a real client from a Python with nothing in it, on Linux: 90 tools after a restart, 3.4 GB down, 7.4 GB on the disk. Not tried on Windows or macOS, where the question is the system's message box when the client shows no form. A tool gives no way to skip certificate checks: a person does that in a terminal. Installing on a host stays the person's (R21) |
| AG63 | A check a person runs on their own files and computer, and sends back: what works there, and how good the results are | AG20, AG61 | done | ruling R31. `python allwell_check.py --dataset … --czi … --try-run --plate-map … --remote … --pictures`, from source only (the packaged app is left out on purpose). It writes `check.json` and, when asked, PNG sheets; no zip and no written report, as the user asked. `agent/check/`, `agent.same_as_page`, `agent.nanowell_quality`, `agent.nanowells_same_as_page`; manual section *Checking All-Well on your own files*. Evidence: `tests/test_allwell_check.py` (each section good and broken, isolation, time limit, Ctrl+C, a made-up name planted in every place and searched for in every byte, inputs unchanged by hash and time), `tests/test_allwell_check_nanowells.py` (classes, hand-set anchors against the run's choice, pictures and their answers, a trial run from CZI files), `tests/test_agent_is_the_page_app.py`. Data checked: painted plates and the mini dataset only; no real plate, no Windows, and no real Cellpose or StarDist, which is what the user's run is for (2026-12-24) |
| AG64 | The run's record (Home's Pipeline Info) and the square the run found at every timepoint, for an agent | AG61 | done | asked for ahead of AG51 on 2026-12-25. `run_record`, `nanowell_fiducials`; `tests/test_agent_anchors.py`: the summary is the page's own tree, row for row, and the squares are the grid records' |
| AG65 | Any image, seen and worked on by an agent: files, archive members, fields and montages, cropped, marked, side by side, and saved as a new file | AG61 | done | ruling R32. `list_files`, `edit_image` (writes nothing) and `save_image`: `tests/test_agent_edit_image.py`, `tests/test_agent_anchors.py` (the run's square and the chosen one ringed where the painted truth has them) and `tests/test_agent_field_image.py`. `agent/picture_size.py` keeps an answer's pictures under what Claude Desktop is reported to take. Data checked: 2026-12-25, painted montages and synthetic noise only; not yet seen on a real montage or in Claude Desktop |
| AG66 | An agent records the person's decisions on QC Triage findings: accept, leave out the field, reopen, and undo | AG61 | done | asked for ahead of AG51 on 2026-12-25. `save_triage`: `tests/test_agent_save_triage.py`, judged by the dataset opened again from its files and by the page's own Reopen |
| AG67 | Sample variables set without a plate map file, and groups made from variables | AG51 | done | asked for ahead of the rest of AG51 on 2026-12-25. `set_variables` and `groups_from_variables` of `save_groups`: `tests/test_agent_save_groups.py`, where the groups of every variable equal those of the page's button. Data checked: 2026-12-25, the test's own six-well plate, whose variables are written out in it; no real plate |
| AG68 | Wells without cells: seen in a plate map, asked about, and used as the reference of a run | AG20 | done | asked for on 2026-12-25. `likely_blanks` of `read_plate_map` (`tests/test_agent_plate_map.py`, `tests/test_plate_map_values.py`) and `blank_wells` of a run's settings (`tests/test_agent_run_blank_wells.py`, equal to the form's own settings). Data checked: 2026-12-25, maps written in the tests; no real map or blank well |
| AG69 | Plate briefing: what failed, what looks odd, what to look at first; kept, so that it is answered without loading the plate | AG61 | done | asked for on 2026-12-25 (R33). `tests/test_agent_plate_briefing.py`, `tests/test_agent_anchors.py`. Data checked: 2026-12-25, plates written in the tests with one fault each; no real plate, so how often a well is called odd on one is not known |
| AG70 | Lab notes: the person's habits, remembered between conversations and never applied silently | AG3 | done | R33. `tests/test_agent_lab_notes.py` |
| AG71 | A value explained: fields, cells, known problems and the cells in one picture | AG46 | done | R33. `tests/test_agent_plate_briefing.py`, `tests/test_agent_anchors.py`. Data checked: 2026-12-25, synthetic images only |
| AG72 | Pictures reach the person, and not only the model | AG65 | done | reported by the user on 2026-12-25: Claude Desktop showed none of them. `agent/pictures.py`, `show_pictures`, `agent/mcp_server/picture_view.py`; `tests/test_agent_pictures.py`. Data checked: none involved. The page in the chat was tried in a stand-in for the client only |
| AG13 | User manual: connecting an agent, what it can and cannot do, what leaves the computer | AG46, AG47, AG48, AG50, AG56, AG57, AG58 | done | README *Using All-Well from Claude*: connecting, from CZI files to a report, what can be asked for, what needs approval, what Claude cannot do, messages when it does not connect. Written against the tools' own descriptions; nobody has followed it on Windows, macOS or in Claude Desktop yet. |
| AG73 | A re-run after new anchors takes its cells from the last run, on a host too, and asks for exactly what the app's button does | AG61 | done | reported by the user on 2026-12-26: a re-run began from nothing and Claude avoided the route for its odd settings. The masks' code digest held the file's path and differed between the first process and the next (`tests/test_nanowell_masks.py`); completeness, cutoffs and CPU only were a host's own and read as the person's (`tests/test_agent_anchors.py` compares each option with the form's). `tests/test_agent_anchor_workflow.py`: all 82 of a lost square's inputs taken from the last run, over Slurm. A mistaken square's well is segmented again, and its images are uploaded again. Data checked: 2026-12-26, the painted plate; not yet seen on the user's cluster |
| AG74 | The MCP window: connecting, folders, look only, the usual place for runs, the agent's jobs and its notes, set by the person in the app | AG70 | done | R39. `ui/mcp_window/`, `agent/preferences.py`, `agent/from_the_app.py`, `agent/connecting.py`; `tests/test_mcp_window.py`, `tests/test_agent_preferences.py`, `tests/test_connect_claude.py`. Data checked: none involved. Not tried on Windows |

## 2. What the exploration measured

A throwaway prototype drove the real app on the synthetic mini dataset. These are why the rows ask what they ask.

- **A plot nobody saved can be drawn.** A made-up `SavedPlot` handed to the `saved_plots.render` service drew all six
  plot tabs; bar heights matched the fixture's closed form (207.5 and 227.5 for gfp at 48 h).
- **An unknown channel draws an empty figure and reports success.** So names are checked before anything is drawn.
- **`focus_timepoint` does not choose a bar plot's timepoint.** `tabs["Bar Plots"]["timepoint_selections"]` does. Asked
  for 48 h through the wrong key, the app drew 0 h. So every plot reads back what it drew and refuses a mismatch.
- **`compute_pairwise` answers `[]` both for a test it does not know and for too few replicates.** So the test is checked
  against `TESTS`, and a refusal states the replicates per group.
- **The replicate unit changes the conclusion:** p = 0.106 on wells against p = 0.0002 on fields, same data.
- **The pipeline exits 0 having measured nothing** when `--nuclear_token` is wrong. Only the completeness check says so.
- **Loading a dataset under `writes_suspended` leaves its own files unchanged** and adds an `.aw_parquet` cache.
- Start and load took about 16 s, a bar plot about 1.3 s; memory rose 26 MB over 30 redraws.
- **MCP SDK 2.x:** approvals use `Resolve(...)` with `Elicit` (`ctx.elicit()` raises on a 2026-07-28 connection); there
  is no Tasks support, so a long run is a start plus a status; a message reaches the model only through `ToolError`; a
  tool annotated `-> dict` gives no structured output. `mcp` needs `typing-extensions>=4.13`, TensorFlow 2.13 caps the
  app's below 4.6, hence two environments.

## 3. Decisions and rulings

| Id | Question | Standing answer |
|---|---|---|
| R1 | Where does it run? | The user's own computer, over stdio. No network listener. Accepted by the user with the go-ahead. |
| R2 | What may the first version change? | Nothing. Every tool is read-only until AG10 and AG11. Accepted with the go-ahead. |
| R3 | Which gates and cutoffs apply to an agent's plot or test? | Each dataset's own saved ones, stated in the answer. They are particular to a dataset: none is carried from one to another, and a dataset with none saved is drawn with none, which the answer says. The exception is R7. Ruled by the user. |
| R4 | May an agent overwrite existing results? | Yes, with the person's approval, which names what will be overwritten. **Raw input files are never overwritten, approved or not**, with the two exceptions of R10. Ruled by the user. |
| R5 | Where may an agent start runs? | On this computer, on a remote host and through Slurm. Ruled by the user. |
| R6 | May an agent edit the person's own groups? | Yes, and add its own. Ruled by the user. |
| R7 | Which nanowells does an agent draw and test by default? | Rings at distance 21 or less from the central nanowell, and more than 5 starting cells at the selected first timepoint. As the page's Subset: match all, `ring` ≤ 21 and `n0` ≥ 6 (counts are whole), with that timepoint as the Baseline. Ruled by the user. These are the base rules, and other rules are added to them: a nanowell must pass both, and the rules of a request or of the dataset's active subset never replace them. Ruled by the user. They are also the app's own default, on the Nanowells page and wherever its Subset is used (AG15). Ruled by the user. **The assistant's reading, not ruled:** a dataset whose page settings were already saved keeps them, so no figure already made changes; and the agent lifts the base rules only when the person asks for that outright, which the answer then says. |
| R8 | Which of the app's settings may an agent adjust? | Every parameter available in the app itself. Ruled by the user, asked about Moving average and Fixed cohort and answered for all. A control left out is therefore a defect unless it holds no parameter (a zoom, a splitter, a page's scroll). It includes gates and cutoffs, which stay each dataset's own (R3). R4 still holds: raw input is never written, and replacing results is approved by the person. |
| R9 | Which of the Datasets tools may an agent run? | All of them, not only Convert CZI. Ruled by the user. R4 binds each: raw input is never written over, and what replaces results is approved. Whether a tool's in-place mode, which rewrites the raw images' own archives, may be used is R10. |
| R10 | May an agent change raw image archives in place? | Concatenate in place and Subset / Split in place, each only with the person's approval of that one change. Ruled by the user, who was told that Subset in place deletes the images left out for good, with no copy, and that Concatenate in place adds timepoints and keeps the images there. **The assistant's reading, not ruled:** the approval is asked each time and names the dataset and what is deleted or added, so neither can be a step of a Watch folder or anything else that starts with nobody there (a recipe is R14); undoing an addition that a crash cut short belongs to Concatenate in place and is approved in the same way; loose images are R11. |
| R11 | May an agent zip a folder of loose images? | Yes, and never delete the originals. Ruled by the user. The conversion AG29 built does this: it zips copies into a separate dataset and leaves the images where they are. The page's *Group in place*, which deletes the loose images once they are zipped, is never run by an agent, approved or not. |
| R12 | When the person only asked a question, may the agent put up a form that proposes a conversion or a run? | Yes. Ruled by the user. The form is still what starts it: nothing runs unless the person accepts. |
| R13 | Which pages that had no agent tool should get one? | All of them. Ruled by the user, who was asked about Multivariate, Spatial, Tracking, smFISH, Batch Export and Image Table. **The assistant's reading, not ruled:** the pages not named in the question (AG51, Cell Browser, Cell Inspector, Saved Cells, the 3-D view) are included. |
| R14 | May a step in place (Subset or Concatenate in place) be part of a recipe? | Yes, with the person's explicit approval. Ruled by the user; it replaces the reading in R10 that kept both out of recipes. **The assistant's reading, not ruled:** approving the recipe is not enough. What the step deletes or adds is often not known until the steps before it have ended, so the recipe waits there, the person sees that step's own form with the real names and counts, and nothing changes until they accept. A no, or no answer, leaves the dataset as it is. A watch still holds no step in place, since nobody is there to ask. |
| R15 | Gates and cutoffs: five questions AG27 raised | Ruled by the user. All-Well keeps drawn gates that no layer uses. It tells a cutoff saved at the starting value (50, or 0 for the nuclear channel) from none. A ratio is tested with a cutoff, by an agent as on the Statistics page. The page's cutoff of a ratio is a fixed 50 on the ratio itself, not a channel's cutoff and not the one Cell Gating holds for the ratio, which the plots do use; R18 changes that to the ratio's own. An agent may run the cutoff optimizer, and may use a gate for one request without saving it. |
| R16 | Which of the pages left are built in this stage? | Ruled by the user: the Playground now (AG56), and the rest of AG51 as a later stage. The other page rows (AG46 to AG50) stay in this one. |
| R17 | May an agent's figure or test differ from what the app itself shows? | No, in no case. Ruled by the user. With nothing else asked for, a request gives what the app's own page gives for that dataset, and a setting the request names is that page's setting. It replaces three choices of the assistant's: leaving out the starting ON cutoff of a channel that has none saved (R3), adding the base rules to a dataset whose own page counts all nanowells (R7), and naming a page's saved settings as not applied where the page would apply them. **The assistant's reading, not ruled:** it is about what is computed and shown. The approval forms, the allowed folders, the refusals that protect raw images and an open window, and the notes that say what was used stay. |
| R18 | Ratios and the optimizer: three questions AG55 raised | An agent may draw a ratio and save its cutoff, and the optimizer's window warns of a positive and a negative well given the wrong way round. The Statistics page tests a ratio with the ratio's own Cell Gating cutoff, in place of its fixed 50, and an agent with it (R17). All three ruled by the user. |
| R19 | Which rows wait because the weekly quota is nearly used? | Ruled by the user on 2026-12-24: AG49 (smFISH and the 3-D view) is deferred. AG46 (the image pages) was deferred too, and taken back in the same day once it turned out to be mostly built. Nothing in the present stage waits for AG49; AG13 describes the rows that are built. |
| R20 | May an agent correct tracks by hand, and does it ask before StarDist's model is downloaded? | Ruled by the user: no corrections by hand; and the model is downloaded when it is needed, as the app does, without asking. |
| R21 | What may an agent do with the connections to remote hosts, beyond running on one? | Ruled by the user: suspend and resume a run; test a connection; request a node and keep it (with approval), see it and release it; list what All-Well keeps on a host and delete from it (with approval). In the present stage. Adding, editing and deleting a connection, installing on the host, passwords and keys stay with the person. |
| R22 | Which of ruling R21's parts are in the present stage? | Ruled by the user: only the kept node (AG58). Suspend and resume, testing a connection and host storage are deferred (AG59). |
| R23 | Are the deferred rows AG49 and AG59 built now? | Ruled by the user on 2026-12-24, given their estimated cost (5 to 9% of the weekly quota): both. AG51 stays deferred. |
| R24 | Is any of AG51 built now? | Ruled by the user on 2026-12-24: the Ratios page, as AG60 in the present stage. The rest of AG51 stays deferred. |
| R25 | Is the smFISH page's defect with two smFISH channels fixed in the app? | Ruled by the user on 2026-12-24: yes. Each smFISH channel is now shown and counted on its own filtered images, on the page, by *Apply global threshold* and in the Tracking page's recount of edited cells (`tests/test_smfish_images_are_their_own_channels.py`). Counts saved before for a second channel are the first one's until they are counted again. |
| R26 | May an agent find the central square of a nanowell array by itself? | Asked for by the user on 2026-12-24: "use qc triage to view a nanowell grid and point out the central fiducial well by itself without my intervention", and a test, after the CZI-to-PDF one, that fixes misplaced or lost anchors, runs the anchored wells again and checks the trajectories. Marking an anchor needs no form: it is a small file beside the images, no image is changed, and it can be put back. The run that puts anchors to use writes over results, so it keeps its form (R1). |
| R27 | What may the agent be shown when it looks for the square? | Ruled by the user on 2026-12-24: "in #2 you write it picks the fiducial by its label. The point is that what the pipeline labeled as the fiducial was wrong, so using the label to select it would not resolve. I am asking that the ai find it itself by looking for the fiducial shape that is not the usual circle but a square (or in the future, a triangle)", and "The fiducial will always be located towards the center of the assembled montage. It should focus its zoom there". So the first picture is the plain stitched image around its own middle, with no ring, mark or word of what the run took for the square. Names only point: neutral ones, at every place of the lattice, also where the run detected nothing. The run's choice is compared only in the answer to setting the anchor, and a disagreement is reported, not settled in the run's favor. A choice far from the middle is called unusual, not refused. |
| R28 | May the connector install All-Well and what it needs? | Ruled by the user on 2026-12-24: yes, as a row for after the quota's reset (AG62). |
| R29 | When are the waiting rows built? | Ruled by the user on 2026-12-24: after the quota's reset on Saturday 2026-12-26. AG51 first, then AG62. |
| R30 | Should the Nanowells QC view itself flag a timepoint whose evidence of the central square disagreed? | Ruled by the user on 2026-12-24: yes. A class of its own, *sources disagree*, which *Resolve* walks (`tests/test_nanowell_qc_view.py`). Real phase montages to measure the finding rate on come later. |
| R31 | How is the work verified on real files, which stay on the person's computer? | Asked for by the user on 2026-12-24: "build into the app the tests you'd want to run if I were to upload example files locally ... run them in a real environment and then send you its output to verify quality" (AG63). And of its output, the same day: "I'd prefer an output of json files or images that I could send you". |
| R32 | May an agent see and edit raw images? | Asked for by the user on 2026-12-25: "Build a more general solution, that can be used outside of the nanowell fiducial. The MCP must be able to have access to raw images or files to see and edit", and then that looking and saving be two tools. Every edit is of a copy; no original is written |
| R33 | 2026-12-25 | Build the plate briefing, the lab notebook and the evidence behind a number (1, 2 and 5 of the list of gaps). When a dataset loads, the person is reminded that they can ask for them. |
| R34 | 2026-12-25 | A run that names no place goes to the saved connection by default ("Make default always use remote config"): the first one, as the app's own Run on opens, and this computer only when none is saved or the person says so. The approval form names it. |
| R35 | 2026-12-25 | "By default, request the remote node at the start of analysis through the remote run manager, so that it stays connected even if the analysis run fails." An agent's run on a Slurm connection asks for a kept node first (`keep_node`), and the run's own approval form says what it is, what it costs and what releases it. |
| R36 | 2026-12-25 | Asked whether the app's own Run button should request and keep a node by default too: "Yes". A checkbox on the connection turns it off, for the app and for an agent (`RemoteHost.keep_node`). |
| R37 | 2026-12-26 | Asked whether to build an approval window of All-Well's own, since Claude Desktop shows no forms and nothing that needs one could start there: "Ok". It is for every tool that needs a yes. |
| R38 | 2026-12-26 | Asked whether to show an agent's run in a window with the app's plate and its dials: "Do it", reusing the Analyze page's own and not rebuilding it. Then: "Make sure to include these progress trackers for all corresponding runs", so conversions, changes of datasets and the steps of recipes and watches have one too. |
| R39 | 2026-12-26 | Asked which MCP options belong in the app: "Build full", all six (connecting, folders, jobs, the usual place for runs, lab notes, look only). "Don't call the tab Claude, call it MCP", then "it need not be a tab": a window behind a title-bar button. Approvals cannot be switched off there, and an agent cannot change it. |

## 4. Specification

### Shape

```
MCP client ── stdio ── agent/mcp_server (its own environment)
                          │ agent/protocol.py, one JSON object per line
                       allwell_agent.py (All-Well's environment): one headless ReviewApp
                          └─ ctx.features.query("agent.…") → review/features/agent/<question>.py
```

- `agent/protocol.py` is fixed by AG0. A row that needs to change it says so in its report, because both sides read it.
- Each question about the open dataset is one module in `review/features/agent/`, one `agent.*` service on the `Agent`
  descriptor in `features/registry.py`, with the signature `f(ctx, params) -> dict`.
- A service raises `Refused` for what the caller can fix. Anything else is a crash and stays one.
- **Every answer states what was done, read back from the app, not what was asked.** Where the two differ the answer is
  a refusal. This is the rule the whole feature stands on (CLAUDE.md §7).

### AG1. The worker

`allwell_agent.py` at the root, beside `allwell_report.py` and for the same reason: it constructs `ReviewApp`, and a
person's MCP configuration names it. It writes `hello`, then answers requests in order until end of input or `shutdown`.

- The protocol owns the real standard output. Before anything else is imported, duplicate it and point descriptor 1 at
  standard error, so a print from Python or from C++ cannot corrupt a reply.
- `ReviewApp` is built on the first request that needs it. `hello` must be quick and must not import Qt.
- `open_dataset` runs inside the write suspension over `allwell_report.suspended_roots` (share it, do not copy it). The
  suspension covers the whole time the dataset is open, across later requests, and is replaced on the next open.
  Pending saves are flushed inside it. A dataset that fails to open leaves none open and says so.
- `open_dataset` and `describe_dataset` answer with: path, name, wells, channels, per-channel metrics, timepoints in
  hours, fields per well, saved groups with their wells, sample variables with their values, the active gates and
  cutoffs, the replicate unit, whether the plate was recorded complete, and saved plots by id and title. Each list is
  exactly what the other methods accept. Implemented as the `agent.describe` service.
- A request before any dataset is open is refused with "No dataset is open. Call open_dataset first."
- A crash answers `failed` with the exception's type and message, writes the traceback to standard error, and the worker
  goes on. No modal dialog may block it: find how the headless report avoids them and hold it with a test.
- `METHODS` it does not yet implement are absent from `hello` and refused by name. The table from method to handler is
  one dict that later rows add a line to.

### AG2. Validate, errors, input

`validate_dataset` over `datasets.validate.validate_compute.build_report`; `run_errors` over `pipeline.error_records`
(standing records first, each with well, field, exception and the last lines of its traceback); `inspect_input` over
`services.run_detect.detect_layout`. None needs `ReviewApp` or an open dataset. The first carries a verdict of its own:
`complete` only when every expected field was measured, and "nothing was expected" is not complete. Long lists are cut
with the count of what was left out. `validate_compute` belongs to the Datasets pane, so an import from outside needs an
entry with a reason in `test_a_module_lives_at_its_widest_use.py`, or a better home; decide and say which.

### AG3. The MCP server

`agent/mcp_server/`, run as `python -m agent.mcp_server`, with `requirements-agent.txt` pinning `mcp`. It imports the
standard library, `mcp`, `pydantic` and `agent.protocol`, and nothing else of All-Well's; a test holds that.

- **Configuration** by flags: `--app-python`, one or more `--allow <folder>`, `--log-dir`. No allowed folder is an error
  at start, not an open door. Paths are resolved, symlinks included, before the check.
- **Tools**, one per read-only method in `METHODS`, offered only when the worker's `hello` lists it. Typed inputs and
  typed outputs, `read_only_hint`, and descriptions written for a model that has not seen the app. `draw_plot` and
  `field_image` return the picture and the stated values together.
- **Supervision.** One request at a time. A request that outlives its limit kills the worker and says so; the next
  request starts a new one, reopens the last dataset, and says that it did. A worker that dies mid-request is reported,
  never waited on. A `hello` with another protocol version is refused with both numbers. Closing the server ends the
  worker. Nothing is written to standard output but MCP.
- `Refused` becomes a `ToolError` carrying the message and what is available.
- **Resources:** the user manual. **Prompts:** checking a plate, and a dose-response figure.
- Tests use a fake worker script speaking `agent.protocol`, so they need no Qt. `mcp` cannot be installed beside the
  app's pins, so tests that need it `importorskip`; decide how CI runs them and say what is not covered until it does.

### AG4. The six plots

`review/features/agent/draw.py`, service `agent.draw_plot`, `f(ctx, DrawPlot) -> dict` with `png` (base64, at `dpi`) and
`drawn`. `drawn` holds the kind, channel, metric, timepoints, groups with their wells, replicate unit, spread, gates and
cutoffs in force, and the values: for bars and lines each group's value, spread and n at each timepoint; for the others
the equivalent numbers a reader would take from the figure, bounded in size with the count of what was cut.

- Reuse the saved-plot replay (`saved_plots.render`, `view_state.snapshot`) rather than a second way to draw. The record
  is never persisted, and it is gone from the store however the draw ends.
- Values come from the collectors the renderer uses, never from a second computation and never from pixels.
- Names are checked before drawing: channel, wells, timepoints, `variable`. Groups with the same name, a well in no
  loaded file and an empty group are refused. Params the kind does not use are refused by name, not ignored.
- After drawing, channel, timepoints, groups and replicate unit are read back from the state the renderer read. A
  mismatch is a refusal naming both.
- A figure with nothing on it is a refusal carrying the app's own empty-state sentence.
- One request leaves nothing behind for the next: the same request twice, with a different one between, answers the same.

### AG5. Compare groups

`review/features/agent/compare.py`, service `agent.compare_groups`, over `stats.controller`'s computation. Pairwise tests
first; the others in `TESTS` are refused by name until they are added. Answers p, adjusted p and whether an adjustment
was applied, the effect size, each group's replicate values and n, the unit, statistic, cutoff and gates. Fewer than two
replicates is a refusal stating n per group. With `field` as the unit the answer carries a sentence that fields of one
well are not independent samples.

### AG6. A field's image

`review/features/agent/field_image.py`, service `agent.field_image`: the channel's image at the display window the app
uses, with the outlines of the cells the run measured, included and excluded told apart, no larger than `max_px`. States
the source file, plane, window, cell counts and scale. A missing image is a refusal naming what was looked for.

### AG7. Open in the app at the same time

Reads are safe; say in `open_dataset`'s answer when the dataset is also open in a running app, and what that means.
AG11 depends on the same detection to refuse a write. Establish first whether the app leaves any trace of an open
dataset to detect; if not, add one that a crash cannot leave stale.

### AG10. Runs, as the rulings bind it

- Raw input is protected in code, not by the wording of a prompt: an output folder that is, holds or lies inside the
  input is refused before approval is asked for, and a tool rewrites its source in place only as R10 allows. A test
  hashes the input before and after a run, an overwriting one included.
- The approval names the input, the output, where it runs (this computer, or the host and queue), and which wells'
  existing results will be replaced. A run that would replace results asks even when an earlier run was approved.
- A remote or Slurm run goes through `services.pipeline_runner` and the hosts the person has already set up. The agent
  chooses among them by name and never adds one or handles a key.

### AG17. A run's settings, built with AG10

One request, `plan_run`, in the pattern of `plan_conversion`: it takes what the person said, answers with the settings a
run would use and where each came from (said, read from the dataset or its acquisition record, or the app's default),
lists what only the person can say under `needs_an_answer`, and gives a `plan_id` that `start_run` must be given back.

- Told "nanowell", it proposes nanowell mode with cells segmented on the phase channel and every fluorescence channel
  measured. A phase or fluorescence channel is recognised by the app's own rule where there is one. A channel whose
  role is unclear, and the nanowell format when the record does not hold it, are questions.
- The settings are the Analyze form's own, turned into a run by the form's own code, so a run an agent starts and one a
  person starts with the same settings have the same command line. A test compares them.
- A dataset still being converted can be planned for: the run is linked to that conversion job and begins when it ends
  whole, and not when it ends short, stopped or failed.

### AG11. Saving, as the ruling binds it

Groups may be added, changed and removed. The answer gives the groups before and after, so a change can be put back.

### AG18. The plate map file

The user's plate maps are Excel workbooks or tab- or comma-delimited text files (stated by the user; no example seen
yet). Both layouts are read: a plate grid (rows A to H, columns 1 to 12, one grid per variable, on one sheet or
several) and a list with one row per well and a column per variable. The layout is recognised from the content, not
from the file's extension.

- The reader is Qt-free and knows nothing of agents, so the app can offer the same import later.
- Excel needs a new dependency: no requirements file names `openpyxl` or another reader. Pin it against the app's
  numpy and pandas, add it to the frozen build, and keep it out of `requirements-remote.txt`.
- Reading changes nothing. The answer is what was understood: the layout, the variables, each well's values, the
  replicate groups that would be made, and every cell, well name or sheet that was not used, with the reason. Groups are
  made by a second request, once the person has seen it.
- An empty cell is "not stated", never zero and never a group of its own. Wells in the map but not in the dataset, and
  the reverse, are listed. Two different values for one well are refused, naming both.
- Excel hazards each get a fixture: merged cells, formulas (the stored value is read), numbers stored as text, `A1`
  beside `A01`, a title row above the grid, and a dose Excel turned into a date.

### AG16. Convert CZI files

Two steps, so the person approves what will be written before anything is. All of it reuses `datasets/czi_import`
(`read_source`, `resolved_params`, `plan_conversion`, `destination_problem`, `apply.convert`) and none of it copies it.

- **`plan_conversion`** (worker method): a folder or `.czi` file, a destination, and optional settings named as
  `ConversionParams` names them. It writes nothing. It answers with the wells, fields, channels, timepoints and planes
  found, the destination and what is already in it, what a run would write and roughly how large against the free disk,
  every warning the converter page would show, and a `plan_id`. The id is a digest of the resolved settings, the
  destination and each source file's path, size and modification time.
- **`start_conversion`** takes the plan's inputs and its `plan_id`. It works the plan out again and refuses when the id
  differs, naming what changed, so what runs is what was approved. The approval itself is asked by the MCP server.
- **Questions, not guesses.** Wells the files do not name, a Z stack nobody chose a treatment for, and files that
  disagree are returned under `needs_an_answer`, each with the setting that answers it. `start_conversion` refuses while
  any is open.
- **The raw files are never written.** A destination that is, or is inside, or holds a source file or its folder's own
  images is judged by the resolved path (links followed) before `destination_problem` is asked. A destination beside the
  sources, which the app allows, stays allowed. The test hashes every source file before and after.
- **Jobs.** A conversion runs for minutes to hours, so it is a process of its own, not a call the worker blocks on. Build
  the smallest shared thing AG10 can use too: start, status, stop, with the state on disk under the worker's state
  folder, so a restarted worker still finds a running job. Status gives the state, wells done of total, the last log
  lines, and at the end the app's own summary, with any shortfall as a field of its own and never only inside the text.
  A process that died without a result is `died`, never `running` or `done`. Check a pid together with its start time,
  since pids are reused. Stop asks the conversion to cancel through `is_cancelled` before anything harsher; what is left
  resumes, as in the app.
- A finished conversion answers with the folder to analyse and the channel tokens as the files name them. Linking that to
  a run is AG10 and AG17.

### AG14. Nanowells

The Nanowells page's figures and tests, answering as AG4 and AG5 do. The Subset and the Baseline in force are part of
every answer, with how many nanowells were kept, were outside, and had no value (`subset_compute.apply`), and which
rules are the base ones (R7), which came from the dataset's active subset and which from the request. The timepoint the starting count is read at is stated; a
request that names none uses the earliest. Build the Subset from `Condition` objects and
`validated()`, which raises: `subset_compute.restore` drops a condition it cannot read, so a misspelled key there keeps
every nanowell without a word. The test's fixture has nanowells at rings 21 and 22 and at 5 and 6 cells.

Added rules narrow the base ones. A `Subset` holds one flat list with one `match`, so an added subset that matches *any*
cannot be appended to the base conditions: that would let a nanowell in at ring 30. Keep the nanowells inside the base
subset and inside the added one, evaluated separately, and test it with an added *any* subset.

### AG8, AG9, AG12 and AG13

Specified in outline by the row table; each gets its section here before it is built.

AG8 also adds the CI job `agent`: `tests/test_agent_mcp_server.py` in an environment made from `requirements-agent.txt` with
pytest, then the two files that start the real worker, in the suite's environment. It runs when the agent's code or tests
change, and a variable turns a missing environment into a failure.

### AG47. The Multivariate and Spatial pages

What each page offers:

- **Multivariate**, over the counted cells of the groups, at one timepoint or all pooled: *Dimension reduction* (PCA with the
  loadings of each feature, UMAP, t-SNE), *Correlation* (matrix or pair matrix), *Clustering* (k-means or hierarchical, the
  clusters' share of each group and their profile) and *Faceting* (one value by well, timepoint or group).
- **Spatial**, one panel a well at one timepoint: *Cell* (map, nearest-neighbour distances, Ripley's L), *Colony* (map, sizes, a
  value per colony), *Intra-colony* (map, radial profile, boundary against interior) and *Summary* (ten numbers per well and
  timepoint).

Smallest useful version, about two hours: `draw_multivariate` with Dimension reduction and `draw_spatial` with the Cell level,
each with groups, features or metric, timepoint, `cells` and `settings`, answering with the figure, its numbers per well and per
group, what was left out and the page's own warnings. Then, one commit each: Multivariate's Correlation, Clustering and
Faceting; Spatial's Colony, Intra-colony and Summary; `list_settings` and the rosters; the documents.

### AG25 to AG28. Every setting

The app already holds its controls as data (`ui/controls/spec.py::ControlSpec`, some 400 in the pages' `controls.py`): an
id, a kind, the state path it binds, its choices, range, help, and when it is offered or disabled and why. What an agent
may set is derived from those, never from a second list written by hand.

- One request lists the settings of a page, plot, run or conversion: the control's own name and help, its value now, its
  choices or range, and the reason when it cannot be used now. A tool's own description stays short; an agent asks for the
  list when the person's words need it.
- The requests that draw, test, plan a run or plan a conversion take `settings`, by those names. A name that is unknown,
  a value outside the choices or range, and a control that is hidden or disabled in that state are refused with the app's
  reason, so no setting is accepted and then ignored. A setting that is given twice (as a field of the request and in
  `settings`) with two values is refused.
- A setting given with a request applies to that request alone and nothing is left changed behind it, as today. Saving one
  for the dataset (a gate, a cutoff, a quality filter, a page's own setting) is a request of its own that answers with
  before and after and can be put back, as `save_groups` does.
- Every answer states the settings that were not the default, and where each came from. The nanowell base rules (R7) still
  apply to whatever is set and are lifted only by asking for exactly that.
- A guard walks every `ControlSpec` and fails for one that holds a value and is neither offered nor listed as an exemption
  with its reason. For each setting one test sets it and sees the figure, result or command line change as the app's own
  control changes it: compare with the app, not with the request.
- Settings that are not control specs (the Subset editor, a gate drawn by hand, the arrangement of replicate sets) are
  enumerated by reading each page, and each has a request that covers it.

### AG29 to AG31. The other Datasets tools

Each tool gets the two steps of AG16: a plan that writes nothing, says what would be read, made, kept and replaced, asks
what only the person knows and gives a `plan_id`; and a start the person approves on a form, which refuses when anything
planned has changed. The work is a job (`agent/jobs.py`), done by the tool's own Qt-free `*_compute.py` and `apply.py`,
with nothing copied from them. One pair of requests taking the tool's name and its settings (AG25's mechanism) is
preferred to a pair per tool, so that a tool added to the app needs a line and not a new pair. AG30 has a plan request per
tool and one start for all: the four tools share no setting, so a model that saw all of them on one tool would have to know
which are wrong for the one it means.

- The guard: every tool of the Datasets pane, taken from the pane's own registry, is offered or exempt with a reason.
- Sources are hashed before and after in a test for each tool, and a destination that is, holds or lies inside a source is
  refused.
- A result links onward as a conversion does: a run, or another of these tools, can wait for it (built
  with AG31).
- Recipes and Watch folder start work later, with nobody there. The approval is given when one is set up, names all it
  may do and where it may write, and work outside that is refused and reported.

#### AG31: the design, decided before it was built

**Whose queue it is.** The person's queue, recipes and run journals are three files in the app's own folder
(`job_queue.json`, `job_recipes.json`, `recipe_runs/`). A window reads the first two once, when it starts, keeps them in
memory and writes the whole file at every change, and a queue is never started by itself: only a person's *Start queue* in
an open window runs it. So a job an agent wrote into that file would be written over by a window that is open, and run by
nobody when none is. An agent therefore reads the person's three files and never writes them.

**The agent's queue is its jobs.** Each job is a process of its own (`agent/jobs.py`) from the moment the person approves
it, and one that cannot begin yet waits inside that process. Nothing else has to run it, so it cannot be forgotten, and
nothing else may, so it cannot run twice. What ends the wait ends the job visibly: after a restart of the computer it is
`died`, and the answer says that it must be started again.

- A job begins when every job it waits for has ended whole, and it is the first of its lane (`services.job_lanes`: one
  local job, one remote) that can, and no job that has begun or is ahead of it touches a folder it writes, or writes one
  it reads. This is the app's own rule. The decision is taken under a file lock, because each waiting process takes it.
- When a job it waits for failed, was stopped, died or ended short, it ends as `failed`, naming that job, having done nothing.
- `list_jobs` gives the queue with the reason each waits. `move_job` reorders jobs that have not begun, never one ahead of
  a job it waits for. `stop_job` removes one that waits. All three know only the agent's jobs.

**A link carries a promise.** A job says what its dataset will hold (`makes`: wells, timepoints, channels, how files are
named). A step that waits is planned against that, the person approves it with that on the form, and when its turn comes it is
planned again from the disk; anything that differs is refused by name. It writes only into a new or empty folder.
Repair is not offered as a link: what it would change is not known until the data is there, so nobody could approve it.

**A recipe is the app's** (`services.job_recipes`): a chain with its input taken out. An agent reads the person's and its own,
which it keeps in its own folder. To run one, each step is turned back into the request an agent would make itself
(`agent/app_jobs.py`), so every refusal of those requests holds for it: an in-place mode in a stored recipe is refused by
name, and each folder it names is checked. All steps are planned before the person is asked, once, for all of them.

**A watch is a job that waits for a folder** (`datasets.watch_folder`'s own rule for "settled"), then plans and starts the steps
approved when it was set up. The approval names the folder, each step with its settings, each folder written, and where it
runs. At the time, a question, a result that would be replaced, a folder that is not new or empty, or a target that has changed
stops it: nobody is there to answer. It works once. The computer has to stay on and awake; All-Well and the
agent's client do not have to be open.

**Decisions to confirm.** Each was settled the safe way and can be opened later.

- The person's queue and recipes are read and never changed; an agent's own recipes are not shown on the Job Queue page.
- One local job at a time holds for an agent's jobs, as on the Job Queue page, so two conversions no longer run together.
- A recipe with a step that needs an answer cannot be run as a recipe; its steps are planned one by one.
- What waits for another job writes only into a new or empty folder.
- A watch works once, and is over after a restart of the computer.
- A repair, nanowell results and a partly measured plate cannot be followed before they are there.

#### AG43: decisions to confirm

- A sample an agent makes goes into a new or empty folder the person allows, never into the page's own folder, so the page does
  not show it as ready. The downloaded archive is kept in the page's folder, which is outside the allowed ones; the form says so.
- `plan_run` has one new setting, `sample_settings`. Without it two of the three samples could not be analysed by an agent, whose
  settings have no way to segment and measure one channel, or to track.
- CHO's settings track cells. Without tracking on this computer or a remote host that has it, that run is refused; it is not run
  without tracking in silence, and an agent has no setting for that.
- Deleting a sample, and the page's check of a run against the answer key, are not offered. No recipe or watch holds a sample or
  a run with a sample's settings.

#### AG48: the Tracking page

**What the page offers.** Five views of the selected wells: Traces (a measurement along each track, with means of wells and
of groups), Lineage (one family tree), Divisions (cell-cycle length, the share of starting cells that divided, divisions
over time), Motility (speed, straightness, displacement, paths) and Table (one row a track). Beside them the film of one
track, which the page plays and does not write to a file, and the editors that correct tracks. The page's own
settings are not kept with the dataset: they start at All-Well's defaults on each load. What is kept and reaches its
figures are the groups, Group by, the cell gates, the quality filters and the Appearance settings of its figure.

**The order it is built in.**

1. `draw_tracks`: one request for a view, with its groups, measurement and settings; the figure, the numbers drawn, what was
   left out and why. `describe_dataset` says which wells are tracked, or that none is and what would make tracks.
2. The table of tracks, and one track over time.
3. A frame of the film with its track drawn.
4. Corrections, only if what is saved can be shown before and after and put back exactly.

**What is left out.** A film as a file: the page writes none. The film's side views (XZ and YZ strips) and the 3-D view. Corrections by
hand: a correction can be taken back by its id, but it changes the numbers of every page, All-Well's change log does not record
who made it, and the evidence for it is two cells compared by eye. An agent shows the frames, and the person corrects the track.

**Ruling R17** (an agent's figure never differs from what the app shows) binds each: with nothing else asked for, the answer
is what the Tracking page draws for that dataset.

#### AG49: the smFISH page and the 3-D view

**What the smFISH page offers.** One field at one timepoint in an smFISH channel: the run's filtered image with the outline of every
cell of the label map in red and a circle on every pixel above the Threshold, the number of them as its title, and *This frame CDF*,
the distribution of the filtered values inside cells. In a whole-volume run the title also counts the whole 3-D cells (voxels above the
threshold, and connected spots). On a dataset of Z stacks the Z bar shows a plane or a projection of the raw input, without spots, because the
run's threshold belongs to the filtered image. Its controls are Channel, FOV, Timepoint, Threshold, LUT min and max and Show overlays.
Its one command that writes is *Apply global threshold*: it counts every field of every well and writes the counts into the run's own
table of each well, and the threshold into `pipeline_info.json`. The page exports nothing else.

**What the 3-D view offers.** A window on the field the Segmentation page shows: the stack as a maximum projection that can be turned, and the
surfaces of the included cells, with Channel, Show (image, masks, both) and Z stretch. It keeps no angle and saves no picture.

**The order it is built in**, with the smallest useful version first:

1. `smfish_image`, about 2 h: the picture of one field with its spots, the counts of the field and of each cell, the threshold in force and
   where it came from, the CDF, a plane or projection of the input.
2. `save_spot_counts`, about 1.5 h: *Apply global threshold* through the page's own worker, refused beside an open window, and stopped before it writes
   anything when the counting does not end in time. Under ruling R2 the person approves it on a form that states the dataset, channel, threshold,
   wells and tables, the counts written over and whether they can be brought back. Counts whose threshold was never recorded are allowed, and
   the form says that they cannot. An approval does not hold once any of this, or a table, has changed.
3. `volume_image`, about 2.5 h: a still of the 3-D view from a given angle, drawn by the window's own canvas in a process of its own.

**What works without a window** (measured 2026-12-24 with vispy 0.17 and Mesa's llvmpipe). In the worker's own process nothing can be drawn: it runs on
Qt's offscreen platform, which has no OpenGL without a display. A child process on the computer's own display platform draws the window's
canvas (`canvas_view.VolumeCanvas`) without showing a window, and so does the app's graphics check, which already runs that way. On Linux without
a display there is no OpenGL, and the request is refused in the check's words.

**What is left out.** Of the smFISH page: Refresh Image, since every request reads the files, and saving for a dataset with hand-edited cells or for more
than one request can finish, which stay on the page. Of the 3-D view: the window itself, picking a cell, the focused cell's color, and zoom.

**A defect of the app, met here and fixed under ruling R25.** In a dataset with two smFISH channels the first channel's filtered images were
used under the name of either. Each channel is now drawn and counted on its own (`tests/test_smfish_images_are_their_own_channels.py`).

## 5. How the rows are built

How the rows left are tested and planned, under CLAUDE.md section 6.4 and section 2:

- **While building,** a worker runs only the test files it touches, with one worker process.
- **Before it reports,** a worker runs one wide run: its branch's own selection of the fast lane, plus the nanowell or
  remote lane only when its row touches that code. After fixes it runs what they reach, not the wide run again.
- **One wide run at a time in the container, with three processes.** Wide runs queue for their turn; one test slot stays
  free for small runs.
- **After review,** rows that finish close together are merged as one group and tested once. The full lanes run once, one
  after another, on the combined branch before its pull request.
- **No row edits the test setup** (`scripts/test.sh`, `ci.yml`, `tests/_lanes.py`, `tests/conftest.py`, the test
  requirements, pytest's configuration). Such a change goes to `main` first, in a pull request of its own.
- **Before a page row starts** (AG46 to AG51, AG56), its smallest useful version is written down with a time, and that is built
  first. Its data is checked for what the page needs before anything is built on it. Two page rows run at once at most
  while wide runs are queued.
- **Its brief names what earlier reviews found:** tests that a mutation leaves green, results that are cut short or
  substituted without a word, tests that leave settings behind for the next one.
- **The finish is estimated again** when a group merges. If it moves by more than half, the user is told why and offered
  a cut.

At most five Opus workers at once (raised from three by the user), each in its own git worktree on a branch named `agentsrv/<row>`. The orchestrating
session reviews each result, merges it into `claude/inspiring-allen-ahgitm`, updates the row in the merge, and starts the
next unblocked row. Rounds follow CLAUDE.md §6.2: the done-checklist below is applied before a worker reports.

1. Every new branch of the code has a test, and the worker has watched it fail with the branch mutated.
2. Fixtures are ones where right and wrong answers differ: values assigned against the group order, a timepoint that is
   not the default, two or more of whatever is looped over.
3. One test goes through the real entry point, not the seam just written.
4. The guard family passes as a set, then the branch's own fast-lane selection (`scripts/test.sh`, no arguments), and
   `ruff check .`.
5. New user-visible strings are listed in the report.

## 6. The target workflow

What the user wants to be able to say to an agent, in the user's order. AG20 is done when one agent session does all of it.

1. Given a set of CZI files, convert them (`datasets/czi_import`: `plan_conversion`, then `apply.convert`).
2. Link the converted dataset to an analysis run (the job queue's chain, `services.job_queue.ChainLink`). Told that it is
   a nanowell plate, fill in the settings: the phase channel to segment on, and the DAPI, Cy5 or GFP channels to measure.
3. Run it through Slurm on the connection already set up, follow it, and fetch the results.
4. Open the dataset, and read the plate map file named at the start into replicate groups.
5. Run the nanowell exceedance test (Statistics, *Rare responders*) and draw the treatments as beeswarms.
6. Save both to Saved Plots and write them out as a PDF report.

Where it must stop and ask rather than guess: a plate format it was not told and cannot read, a channel whose role is
unclear, a plate map cell it cannot read, which group is the control, and a timepoint whose array could not be
addressed (the anchor is set by eye). The exceedance test gives a group p-value from
3 control and 2 treatment wells but **no verdict**: a design that small must also pass the relabeling of whole wells,
whose p cannot go below 0.1 there. The agent says so before the run, from the plate map, and again beside the result.

### Direct test of the whole workflow (ruling: the user asked for it to be tested directly)

AG20 is closed by running it, not by its parts passing. One session, through a real MCP client and the real worker, from
the CZI files to the PDF, with nothing done by hand between the steps:

- **The plate is synthetic and its answer is known.** Nanowell tiles with cells painted at recorded sites and counts,
  written as one CZI per well, with a planted share of responders in the treated wells and none in the controls, and
  enough wells of each for a verdict. Cells sit at positions that differ between nanowells: at the same place in each,
  the rim correction takes them for the plate and removes them. Converted, measured and drawn numbers are compared with
  what was painted, at every step.
- **The run goes through the remote and Slurm code** to a stand-in host with stand-in `sbatch`, `squeue` and `scancel`,
  which runs the real pipeline. A real cluster needs the user's own, once, before the row is called done.
- **Once with real Cellpose**, by hand or in the slow lane, since the automated test uses a stand-in segmenter.
- **The PDF is opened and read**: rendered to pictures and looked at, and its text checked for the verdict, n and groups.
- The CZI files are hashed before and after.
- It also runs with a language model choosing the calls, from the user's own wording of the request.

**What a first pass by script found** (conversion, a local run, the page's own controls, the gallery's PDF; no agent,
no Slurm, no plate map, a stand-in segmenter; 5 wells, 2 timepoints, 215 nanowells, about 2 minutes):

- The chain works. 423 of 430 nanowell counts were exactly what was painted and the rest one short, from the stand-in
  merging two cells. The exceedance test flagged 4 of 34 nanowells in each treated well and 0 of 102 in the controls,
  which is what was planted; p = 0.0007, relabeling p = 0.1, verdict "cannot be decided with these wells".
- Defects in the PDF, for AG19: the exceedance figure is taller than a page and is shrunk until its text cannot be read;
  both plots are titled "Nanowells"; the caption says "Channel · metric: gfp · mean_intensity" under a figure of cell
  counts; the settings line runs off the page.
- The controller's setters accept a value the page does not have (`set_axis(ctx, "groups")`) and draw something else, so
  AG14 checks every choice against the page's own list first.
