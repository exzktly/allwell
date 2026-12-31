# Cell tracking on this computer — implementation tracker

This is a tracker in the sense of CLAUDE.md §6.1, and it is also the complete
specification of the work: everything needed to implement a row is in this
file, in `CLAUDE.md`, or in the source it names. Today the app offers cell
tracking only when a remote host is chosen under *Run on*. When every row here
is done, a person can set tracking up once on their own computer and then run
it locally from the Analyze form.

The pull request that closes the last row deletes this file and says so in its
body. Counts are derived from the rows; no total is typed anywhere.

File and line references were taken at commit `625a758`. Line numbers drift:
find the **named function** first and treat the number as a hint. When the code
contradicts a claim here, reproduce the claim before building on it, and record
what was measured in the row.

---

## 1. Rows

States: `todo`, `doing`, `done` (with the evidence named), `declined` (with the
reason, here and at the site). Update a row in the same commit as its code.
Section 6 holds the specification of each row, under the same id.

| Row | Item | Needs | State | Evidence / notes |
|---|---|---|---|---|
| LT1 | The interpreter's path stays out of the dataset | – | done | `test_track_pipeline_info.py::test_the_interpreter_s_path_is_not_written_into_the_dataset`; mutation `execution_options=vars(args)` red (the stub's path read back). |
| LT2 | A run suspended during tracking keeps its segmentation locally | LT1 | done | `test_track_launch_lock.py::test_a_local_resume_after_a_suspend_in_tracking_reads_its_saved_fields` (mutation `tracked=False` red: the resume segmented three fields again) and `::test_an_untracked_local_suspend_still_removes_its_staging` (mutation always keep red: a `.done` file left). |
| LT3 | Finished wells without tracks are counted correctly and named locally | LT2 | done | `test_track_finished_wells.py`: `::test_only_a_record_with_a_tracked_field_counts` (mutation "the file exists" red), `::test_a_local_rerun_says_which_finished_wells_are_not_tracked` (mutation: callback after the early return, red), `::test_an_untracked_rerun_says_nothing` (mutation: always pass the callback, red), `::test_the_pool_gives_only_the_skipped_wells_when_others_are_processed` (mutation: callback only when nothing is processed, red); `test_track_finished_note.py::test_a_remote_rerun_names_a_well_whose_host_was_not_ready` (mutation: the old record glob, red). |
| LT4 | One clean environment for another Python (`util/foreign_python.py`) | – | done | `tests/test_track_foreign_python.py`, each seen red: `test_allwell_names_are_kept_only_when_asked` (mutation: ignore `keep_allwell`), `test_the_venv_launcher_name_is_dropped` (remove the name), `test_only_windows_asks_for_no_window` (never return `{}`). The platform is decided by the module constant `_IS_WINDOWS`. Also `util/foreign_python.py` is listed in `USED_ONLY_BY_THE_FEATURE_BUT_STAYS` (`tests/test_track_feature_removable.py`), because today only the feature's `_motile_env` imports it; LT8's import from `pipeline/` makes that entry's liveness check fail, so LT8 removes it. |
| LT5 | The step's launcher watch and file lock work on Windows | – | done | `tests/test_track_windows_step.py`, on stand-ins for `kernel32` and `msvcrt` (nothing was run on Windows: LT19). Seen red: `test_on_windows_the_watch_waits_on_the_launchers_pid_not_the_parent` (use the `getppid` loop), `test_a_launcher_already_gone_ends_it` (treat error 87 like any other), `test_a_launcher_that_cannot_be_opened_does_not_end_the_step` (treat every error like 87), `test_a_wait_that_fails_does_not_end_the_step` (return on `WAIT_FAILED`), `test_the_for_ever_sleep_does_not_return` (sleep once), `test_the_lock_takes_turns_through_msvcrt` (report held at once; no `seek(0)` before locking or unlocking; do not retry `EDEADLK`), `test_a_wait_through_msvcrt_that_is_given_up_holds_nothing` (report held at once), `test_another_msvcrt_error_is_a_folder_that_cannot_lock` (raise), `test_with_neither_module_the_lock_does_nothing_and_says_held` (leave `held` false). Differences from section 6: a `WaitForSingleObject` that does not report the process's end is handled like a failed open; `pipeline/file_lock.py` has no `_IS_WINDOWS` constant, because it chooses its module by which one imports. |
| LT6 | The run headline counts wells that were measured and not tracked | – | done | `tests/test_track_run_words.py`. Seen red: counting `_not_tracked` only (`test_the_headline_counts_every_untracked_well`); no `_errored` subtraction (`test_a_failed_well_is_not_counted_twice`); summing the two sets (`test_a_well_with_both_kinds_of_line_is_counted_once`); suffix dropped (the headline tests); suffix at zero (`test_a_run_that_tracked_everything_says_nothing_of_tracking`); old Review body (`tests/test_tracking_page.py::test_a_dataset_with_no_record_has_no_tracks_and_says_how_they_are_made`). |
| LT7 | A check that works in any Python, and a download that cannot be left half done | LT4, LT5 | done | `tests/test_track_check.py` and `tests/test_track_step.py`. Seen red: `test_a_python_without_numpy_still_answers` (import `pipeline.tracking` at the top), `test_a_broken_package_is_not_called_missing` (catch only `ImportError`; call every `ModuleNotFoundError` missing; do not redirect stdout), `test_installed_versions_are_read`, `test_weights_are_reported_per_model` (report one model for both), `test_a_marker_for_other_versions_is_outdated` (test only that the marker exists), `test_no_marker_or_an_unreadable_one_is_missing` (accept any result), `test_a_truncated_model_is_fetched_again` (skip step 1's load), `test_a_killed_fetch_leaves_no_model_folder` (download into the root; no clearing in the `finally`; do not restore `tempfile.tempdir`), `test_a_failed_download_keeps_the_old_folder` (remove the old folder first), `test_a_download_that_is_incomplete_is_not_moved_into_place` (no staged check), `test_what_an_earlier_fetch_left_in_staging_is_cleared_first` (no clearing at the start), `test_fetch_weights_downloads_into_the_root_and_returns_each_hash` (do not move `tempfile.tempdir`), `test_one_fetch_at_a_time_holds_the_root_s_lock` (no lock), `test_a_weights_root_that_is_the_home_folder_still_fetches` (remove staging entries with the root as their limit: `DeleteRefused`), `test_the_app_s_download_and_test_end_with_their_launcher` (drop either call), `test_the_hint_names_bootstrap_on_a_host_and_the_form_in_the_app` (a constant hint; a constant place), `test_an_app_run_s_missing_package_names_the_form` (each of the three literals), `test_memory_comes_from_psutil_where_proc_is_absent` (drop the fallback). Against the real environment on Linux (Trackastra 0.5.3, Torch 2.4.1): the check answered all six versions, both weights and `passed`; on a copy of the weights with `model.pt` cut to 1000 bytes, `--fetch_weights` downloaded it again, byte for byte the original. The check reports such a truncated model as present, because it only looks. A download that fails leaves the old folder. The staging folder is emptied entry by entry, so a weights root that is the home folder still fetches. `pipeline/tracking.py` left `USED_ONLY_BY_THE_FEATURE_BUT_STAYS`, since `tracking_check` imports it. |
| LT8 | The launcher: clean environment, frozen code folder, local wording | LT3, LT7 | done | `tests/test_track_local_launch.py`, each seen red: `test_an_app_run_gives_the_step_a_clean_environment_and_keeps_its_threads` (never clean; overwrite the parent pid), `test_an_app_run_asked_for_by_name_names_this_process_as_the_app` (do not add the pid), `test_an_empty_environment_given_by_name_is_not_replaced_by_this_process_s` (`environ or os.environ`), `test_a_host_run_s_environment_is_untouched` (always clean), `test_a_frozen_app_runs_the_step_from_tracking_code` (return `CODE_DIR`), `test_the_spec_ships_the_step_s_two_packages_under_tracking_code` (leave out `util`), `test_the_profile_filter_judges_the_second_copy_by_its_path_in_the_repository` (filter by the destination), `test_the_step_imports_nothing_that_is_not_shipped_beside_it` (a lazy `core` import in the step), `test_each_kind_of_run_names_its_own_setup` (swap the warnings; swap the reasons), `test_an_unavailable_step_that_says_nothing_gets_the_fallback_reason` (a constant), `test_a_silent_failure_still_says_why` (log the empty last line), `test_the_local_lines_still_parse` (change a frame), `test_a_conda_python_on_windows_gets_its_library_folders` (drop `Library\bin`; no `conda-meta` check), `test_the_step_is_started_with_no_window_of_its_own` (drop the keywords), `test_an_interpreter_that_cannot_start_is_not_named_in_the_record` (`str(exc)`) and `test_an_interpreter_that_cannot_be_looked_at_is_not_named_in_the_record` (the same in the outer handler). Differences from section 6: the spec's `_pkg_datas` gained `repo_dir`, because it filters by the destination path and would have filtered nothing under `tracking_code`; a failed step that printed nothing records `exit code N` without the trailing colon; `util.foreign_python` is imported inside the functions, because it imports `subprocess`. The exemption of `util/foreign_python.py` is gone. On Linux, from a copy of `pipeline` and `util` alone with the real environment (Trackastra 0.5.3), the check answered and an app run tracked a four-frame movie, with no interpreter path in the record. A traceback the step itself prints named files under its environment in a failed record's reason; LT12's evidence says how an app run now replaces that folder, and what it still does not cover. |
| LT9 | `services/tracking_env.py`: check, facts, commands, download and test | LT8 | done | `tests/test_track_local_env.py` and `tests/test_track_local_install.py`, on stand-in interpreters (`tests/_track_env_stub.py`), each seen red: `test_every_code_has_its_exact_fact` (change a fact), `test_each_failure_gets_its_own_code` (`check_failed` for all), `test_ilp_alone_needs_motile` (require it for every mode), `test_a_volume_asks_for_the_model_that_links_it` (ignore `volume`), `test_untested_versions_are_refused_until_the_self_test_passes` (ignore `self_test`), `test_the_pins_are_the_requirements_files_pins` (change a pin), `test_noise_before_the_answer_is_ignored` (parse the whole output), `test_the_check_runs_where_and_as_the_run_does` (`env=None`; no `cwd`; inherit stdin), `test_a_pasted_folder_finds_its_python_and_keeps_the_symlink` (`.resolve()`; leave a relative path relative), `test_the_install_commands_are_exact` (drop the quoting), `test_an_intel_mac_is_unsupported_and_rosetta_is_not` (`platform.machine()`), `test_cancel_ends_the_whole_tree` (`proc.terminate()`; no `SIGKILL`), `test_cancel_works_while_the_child_is_silent` (iterate over `proc.stdout`), `test_a_failed_download_never_starts_the_test` (ignore the exit code), `test_a_failed_self_test_names_the_mode` (always name greedy), `test_both_windows_flags_are_set` (merge the dicts). Further branches have tests seen red the same way. Against the real environment on Linux (Trackastra 0.5.3, Torch 2.4.1) the check answered ready in 3.7 s with all six versions, both weights and `passed`; `download_and_test` ran on stand-ins only, and nothing ran on Windows or macOS. Differences from section 6: `_stream` also takes `extra_env` (for `TQDM_MININTERVAL`); `normalise_python` makes a relative path absolute, because the children start in another folder, and answers `("", None)` for blank text; an unknown version is written `(unknown version)` in the two version facts; a Mac whose `sysctl` cannot be run is not refused; `kill_tree` signals the group even when its leader has already been reaped, and `_stream` uses it to end what a finished child left holding its output. |
| LT10 | The runner checks before a local tracked run and passes the interpreter | LT9 | done | `tests/test_track_local_run.py`, on the real runner and check with stand-in interpreters, each seen red: `test_a_local_tracked_run_sends_the_path_and_the_journal_never_holds_it` (append before `_open_journal`), `test_an_environment_that_is_not_ready_stops_the_run_before_it_writes` (ignore the problem; a fixed mode, a fixed model, no volume), `test_the_model_left_out_of_the_options_is_the_general_one` (default `ctc`), `test_an_untracked_run_never_checks` (always check), `test_a_remote_run_is_never_given_the_local_path` (append before the remote branch; check a remote run), `test_stop_ends_the_check_at_once` (no `cancel`), `test_a_stop_that_lands_as_the_check_answers_ready_still_ends_the_run` (no stop check), `test_on_checked_runs_after_the_check_and_before_the_journal` (call it after the journal; before the check), `test_a_failing_callback_does_not_stop_the_run` (no `try`), `test_the_next_run_does_not_inherit_the_callback` (keep the old one), `test_the_headline_says_it_is_checking` (no stage event; the tab drops it; give it to the rail), `test_the_failure_headline_holds_the_fact` (remedy first). Difference from section 6: `AnalyzeTab._poll_log` did not pass a queued `stage` event on (they all came from parsed lines), so the runner's two would have been lost; `"stage"` joined its grouping tuple, on an existing line, and `_apply_grouping_event` hands it to `_apply_progress_event`. Until LT12 passes the path, a local run whose options carry `track` is refused as not set up. |
| LT11 | The form's state, reasons and problems on Local | LT9 | done | `tests/test_tracking_local_form.py`, each seen red: `test_each_state_enables_or_explains_every_control` (grey `checking`), `test_a_ticked_box_can_be_unticked_in_every_state` (`_unavailable` for the box), `test_the_nanowell_reason_wins_on_local` (swap the order), `test_the_choice_to_track_survives_an_unready_computer` (restore the remote condition), `test_no_local_state_or_path_reaches_a_spec_or_a_preset` (add the path to the options; `_local_tracking_python` blank), `test_each_problem_has_its_exact_sentence` (P-NOTREADY for all; drop the Intel branch), `test_switching_run_on_keeps_every_choice` (untick on Local), `test_a_choice_problem_has_its_exact_sentence` (ignore `volume`; one text for every code), `test_the_order_of_the_problems` (incremental first), `test_a_remote_is_never_asked_about_this_computer` (drop the remote condition), `test_a_check_s_result_gives_the_state` (always `not_ready`), `test_the_saved_path_is_kept_and_an_empty_one_forgets_it` (store the empty path). Nothing writes `track_local` yet (LT13), so until then every Local form reads as not set up. Until LT10 and LT12 a local job's options carry `track` with no interpreter and no start-time refusal (only the form's run problems stop it), and a resume of such a job logs the remote resume note. `services/tracking_env.py` is listed in `USED_ONLY_BY_THE_FEATURE_BUT_STAYS` (`tests/test_track_feature_removable.py`) until LT10's import from the runner makes that entry's liveness check fail; whoever merges LT10 removes it. |
| LT12 | Starting, queueing and resuming a local tracked run | LT10, LT11 | done | `tests/test_tracking_local_start.py`, on the real tab (and the real runner for the resumes), each seen red: `test_a_queued_job_with_nothing_set_up_is_refused_at_once` (drop the static check), `test_a_local_job_queued_with_both_runs_by_whole_wells` (restore the local exemption; always the remote note; pass no path), `test_a_refused_resume_is_still_offered` (forget right after `start_run`), `test_a_started_resume_is_no_longer_offered` (never set the callback; call `on_checked` after `_open_journal`), `test_a_refused_start_leaves_no_callback_for_the_next_run` (clear it only on success), `test_a_remote_run_is_neither_refused_nor_given_this_computer_s_python` (check a remote run; pass it the path), `test_an_untracked_run_on_this_computer_needs_no_python` (check every run), `test_an_unfinished_run_behind_a_local_tracked_input_is_logged_with_the_local_note` and `test_the_local_resume_headline_says_how_it_goes` (the remote note). The journal entry is read while the pipeline runs, because `close_run` rebuilds the index entry and so clears a dismissal afterwards. A refused run's banner comes back through `_on_run_settled`; removing its `refresh_resume_banner` alone stays green, since `resync_preflight` refreshes it too. When the runner's thread refuses a resume, the form stays filled with the resumed run's settings: only a refusal from `start_run` itself puts the user's form back. Added with this row, for settled decision 1: in an app run, `tracking_launch._environment_hider` replaces the tracking environment's folder with `<tracking environment>` in the step's logged lines (before they are cut to length), in the failed record's reason and in an exception's text; a host's or command line's text is unchanged. In `tests/test_track_local_launch.py`, each seen red: `test_an_app_run_s_record_and_log_name_no_folder_of_the_tracking_environment` (no replacing; lines left as they are; replace after the cut; no name boundaries), `test_a_host_run_s_record_and_log_keep_the_paths` (replace in every run), `test_an_exception_s_text_names_no_folder_of_the_tracking_environment` (either exception site left out), `test_only_the_environment_s_own_folder_is_replaced` (keep `bin`; no shared prefixes; accept a relative path), `test_a_windows_folder_is_matched_with_either_slash` (POSIX pattern; case-sensitive; no root check), `test_a_linked_interpreter_is_not_followed_to_its_target` (resolve the link). The reasons the step writes itself, for a field it skipped or failed, and the tracebacks it prints are replaced by the step (`tracking_launch.environment_hider`, the one implementation, renamed from `_environment_hider`), which also covers `sys.base_prefix`: measured in a virtual environment, a traceback names site-packages under `sys.prefix` and the standard library under the base installation. `tests/test_track_step_hides_environment.py`, through the real step, each seen red with an AssertionError: `test_an_app_run_s_field_reasons_and_tracebacks_name_no_folder` (no replacing of the reason; drop `sys.executable`, `sys.prefix` or `sys.base_prefix`; print the field's traceback as it is), `test_a_fault_outside_a_field_prints_no_folder_in_an_app_run` (print the last handler's traceback, or its message, as it is), `test_through_the_launcher_the_record_log_and_summary_name_no_folder` (the step's own process under the launcher), `test_a_run_that_is_not_the_app_s_keeps_the_paths` (replace in every run); and in `tests/test_track_local_launch.py`, `test_a_folder_given_beside_the_interpreter_is_replaced_whole_and_shared_ones_are_not` (shortest folder first). Not covered: a traceback Python itself prints for an error outside `main`'s handlers is hidden by the launcher only for the interpreter's own folder. |
| LT13 | The card's status line, setup button and background check | LT11 | done | `tests/test_tracking_local_card.py`, on a stand-in `check_local_tracking`, each seen red: `test_the_line_and_button_for_each_state` (leave the old tone; look at `ok` only; choice problem while unticked; volume although the input holds no stacks; no tooltip; untested reads as ready; no nanowell line; line on a remote; no `visible` rule), `test_the_setup_button_opens_the_dialog` (remove the intent; do not delete the dialog), `test_a_ready_environment_stays_ready_while_it_is_checked_again` (always write `checking`), `test_a_new_path_shows_checking` (keep `ready` for any path; no refresh at the start), `test_a_late_answer_for_an_old_path_is_dropped` (drop the counter; do not cancel the older check), `test_nothing_is_checked_when_it_is_not_needed` (check at construction), `test_a_missing_file_is_reported_without_starting_a_process` (skip `static_problem`), `test_a_missing_file_drops_the_check_still_running` (keep the running check), `test_ilp_without_motile_warns_and_greedy_does_not`, `test_the_first_state_is_what_a_stat_says` (always `checking`), `test_the_check_starts_when_the_line_is_first_shown_on_local` (never call back; call on every show), `test_a_switch_to_local_with_no_result_starts_one_check` (no in-flight test; check although there is a result), `test_a_switch_of_run_on_checks_a_form_not_yet_shown` (no notice of the switch), `test_leaving_nanowell_mode_starts_the_check_the_first_showing_skipped` (check in nanowell mode), `test_the_dialog_closing_checks_again_only_when_something_changed` (always; never), `test_a_check_after_the_dialog_supersedes_one_still_running` (skip while one runs), `test_a_deleted_form_ends_its_check` (no `destroyed` connection), `test_a_check_that_raises_is_reported` (no `on_failed`), `test_the_line_is_under_the_box_and_the_button_under_the_line`. Differences from section 6: "a switch to Local" also covers leaving nanowell mode, which would otherwise leave the line at *Checking* for good; the line, button label and button visibility come from one function, `analyze.tracking_local.local_row`, which reads the volume choice from the form's state; a check that is superseded or whose form is deleted is also cancelled. Until LT14 the button raises `ModuleNotFoundError` when pressed. A check running when the app quits is not cancelled. A long path in the line is LT16's. |
| LT14 | The *Local tracking* dialog: install and choose the Python | LT13 | done | `tests/test_tracking_env_dialog.py`, on a stand-in `check_local_tracking` (one test runs the real check against a sleeping stand-in Python), each seen red: `test_copy_puts_the_exact_commands_on_the_clipboard` (copy one line; do not restart the two-second timer), `test_a_pasted_folder_is_checked_and_saved_unresolved` (`realpath`), `test_a_bad_path_does_not_replace_a_working_one` (save first), `test_a_python_without_the_packages_is_saved` (save only when ready), `test_clearing_the_path_forgets_it` (ignore an empty field), `test_enter_in_the_path_does_not_start_the_download` (no key handling), `test_browse_keeps_symlinks` (drop the option; start at home), `test_every_code_has_its_hint` (delete an entry), `test_the_same_path_is_checked_again_only_when_it_could_not_be_used` (always check; never), `test_leaving_the_field_does_not_check_again` (re-check on leaving), `test_every_way_of_closing_ends_the_check` (no `drop` in `done()`; no `destroyed` connection), `test_closing_the_dialog_ends_the_check_s_process` (no `drop` in `done()`), `test_changed_says_when_the_form_should_look_again` (ignore the answer; any answer), `test_a_saved_python_is_checked_when_the_dialog_opens` (no check on opening), `test_the_texts_of_each_platform` and `test_the_status_line_of_each_answer` (one platform; one tone). Additions to section 6: the saved path is checked when the dialog opens; committing the path already committed starts nothing, except Enter on a Python that could not be used; `changed` is also true when the check answers differently from what the form last heard, as after running the commands again for the same path. The status line's colour is the builder's choice: green ready, amber not tested or untested versions, red otherwise, plain for the rest. |
| LT15 | The dialog: download and test | LT14 | done | `tests/test_tracking_env_dialog.py`, on a stand-in `download_and_test` that does what the test tells it on the worker thread, each seen red: `test_download_and_test_shows_each_stage` (ignore `on_stage`; drop the lines; keep the last log; leave the path unlocked), `test_the_elapsed_time_counts_by_the_clock` (count from the first stage; no clock), `test_cancel_esc_and_close_all_stop_it` (no cancel in `done()`; none on deletion; let a late result through), `test_closing_does_not_wait_for_the_child` (join the thread), `test_a_failure_is_said_and_the_python_checked_again` (no re-check; forget the failure; keep it past a new path; one code for both stages of a raise), `test_a_check_that_raises_after_the_test_is_only_checked_again`, `test_a_failed_test_names_the_linking_and_leaves_tracking_available` (mark the Python unready; a download does not count as a change), `test_each_reason_the_button_is_off` (drop each rule), `test_a_run_on_this_computer_holds_the_button_and_a_remote_one_does_not` (count a remote run; do not look on the tick; do not look on the press). The layout, seen red: monospaced boxes, the command box as tall as its text, focus on the path, headings that wrap, the window growing and never past the screen, the progress scrolled into view and the log's end kept. Differences from section 6: while locked, the path, *Browse…* and *Testing…* give the running stage's status text as their reason; a download or test that raises is said as `download_failed` or `selftest_failed`; the three cards scroll between the title and the foot, because with a log they are taller than a laptop's screen; Enter on the path field asks again only for a Python that could not be used, and leaving the field asks nothing (Qt reports a field finished each time the focus leaves it). Not tried: a real download, Windows, macOS. |
| LT16 | The card and the dialog fit a phone | LT15 | done | `tests/test_tracking_local_phone.py` (UI lane), `tests/test_breaking_label.py` and one test added to `tests/test_tracking_env_dialog.py`, each mutation seen red: `test_the_card_fits_a_phone_in_every_state` (word wrap off; no break points), `test_the_card_s_long_path_is_broken_for_display_only` (no break points), `test_a_ticked_choice_problem_fits_a_phone` (word wrap off), `test_the_dialog_fits_a_phone` (500 px minimum on the path field; no registration; the dialog registered instead of its scroll area, which squeezes the foot by 12 px and cuts both buttons; no break points), `test_a_turned_phone_still_has_one_scroll_area`, `test_a_download_is_brought_into_view_by_the_scroll_area_around_it` (scroll the inner area), `test_back_at_the_desk_the_dialog_s_own_area_scrolls_again` (keep the minimum height), `test_a_gap_parts_the_commands_and_not_the_lines_of_one` (no margin; a blank line), `test_what_is_selected_from_the_commands_is_the_three_lines_alone` (blank line; Qt's rich copy), the `BreakingLabel` and `PageScrollArea` tests (no key override; copy keeps the spaces; X11 selection not cleaned; `text()` keeps them; no empty-selection guard; no follow on layout or on resize). `test_the_box_follows_a_change_of_type_size` (no fit on resize). Measured before: the dialog's cards scrolled inside the phone window, 278 px of a 428 px screen sideways; a 200-character Windows path made the card 1221 px wide, at the desk too. Also breaks after `_`, which section 6 did not ask for. Not run here: the every-page render test (the coordinator's). |
| LT17 | End to end through the real runner | LT12 | done | `tests/test_track_local_end_to_end.py`, on the real runner and pipeline with the stand-in linker: `test_a_local_run_from_the_runner_tracks_its_wells` (remove the append in `_run_pipeline_thread`, red) and `test_stop_during_tracking_leaves_no_step_running` (`_signal_run` signals nothing, red: the step was alive 15 s after Stop). `make_interpreter` gained `delay_s`. By hand, 2026-12-22, on Linux (4 CPUs, no GPU) with Trackastra 0.5.3 and Torch 2.4.1: the real Analyze form offscreen, settings in a temporary folder, the interpreter saved as the local Python; the background check said ready 3.7 s and, on a second start, 4.5 s after the form was shown, with the line *Ready on this computer. Linking can be slow without an NVIDIA graphics card, so time one well before a whole plate.*; *Track cells* ticked, classical segmentation, nuclear token DAPI, greedy linking. A two-field, five-timepoint rendered movie (3 discs a field): headline *Checking local tracking…* (3.6 s), then *Complete — 1 well(s) processed*, 11.2 s in all; both fields `tracked`, 3 tracks and 15 cells each; tracking took about 5 s (10:00:40 to 10:00:44 in the run log). A search of all 14 files of the output folder, the run log, `.gz` and `.zip` members included, found neither the environment's folder, its base installation's, nor `--track_python`. Seen on the way: Trackastra's own lines, tqdm bars included, go into the run log, and one of them names the weights folder. |
| LT18 | The manual, ARCHITECTURE.md and the remaining wording | LT1–LT17 | done | Manual: a new *Tracking cells over time (this computer)* section beside the remote one, *11. Track cells*, the Review section, and the Windows hard stop under *Run / Suspend / Stop / Log*. ARCHITECTURE.md §3 and §6.2m: the second interpreter, this computer's form state, card and dialog moved there from *Tracking is removable*, a duplicated readiness paragraph merged, and what the bundle carries (§10.3). `profiles/full.toml`'s comment names what stays. The new manual heading joined `scripts/profile_build.py`'s `README_H4_FEATURES`, so a build without Tracking drops it: `tests/test_profile_build.py::test_the_shipped_manual_drops_every_cell_tracking_section_with_the_feature` (mutation: remove that entry, red). The docs lane, every test file that reads these documents or the profile, and the guard family: 5416 passed, 3 skipped. The search also found the header comment of `requirements-remote-tracking.txt`, which now names both ways it is installed; the other hits outside tests and design records are still true. Nothing was tried on Windows or macOS (LT19). |
| LT21 | Review findings in the dialog, the card and the form | LT16, LT20 | done | Started before LT20 merged: the two share no file. Every item was reproduced by its new test failing without the fix. Tests in `tests/test_tracking_env_dialog.py`, `tests/test_tracking_local_start.py` and `tests/test_track_form_removable.py`, each seen red. (1) A window that ends during a check saves the path: `test_closing_during_the_check_keeps_the_path`, `test_a_close_that_commits_the_typed_text_keeps_it` (no save), `test_closing_keeps_nothing_that_is_no_file_or_was_already_answered` (save whenever a stat passes), `test_cancel_during_a_download_leaves_the_saved_path` (save during a stage). (2) A pause of 600 ms commits a path that is a file: `test_a_pasted_path_is_checked_after_a_moment` (no timer; no pause; write the field), `test_the_commit_of_a_pause_leaves_the_text_and_the_cursor` (write the field), `test_text_that_names_no_file_waits_for_enter` (commit any text; never say Press Enter), `test_emptying_the_field_takes_the_press_enter_line_away` (say it for an empty field), `test_typing_on_keeps_the_check_until_a_new_path_replaces_it` (drop the check on a pause), `test_text_that_is_already_committed_is_not_checked_again` and `test_enter_or_leaving_after_a_paste_starts_no_second_check` (force a commit of the committed path), `test_nothing_is_committed_after_the_window_has_ended` (commit after `done()`; leave the timer running), `test_a_press_during_the_pause_starts_no_download_and_no_second_check`. Found on the way: hiding the window makes a focused field report that it lost the focus, so *Esc* over typed text started a check after `done()`; the window now commits nothing once it has ended. (3) `test_a_saved_python_that_cannot_be_used_makes_the_form_look` and `test_a_saved_python_that_is_gone_makes_the_form_look` (do not note it), `test_a_bad_path_that_is_not_the_saved_one_changes_nothing` (note any path). (4) `test_a_run_the_check_refuses_updates_the_card`, from Run and from the queue (no re-check), `test_the_card_stops_saying_ready_as_soon_as_the_run_is_refused` (keep the answer on screen), `test_a_refusal_at_once_updates_the_card` (none for a refusal from `start_run`), `test_a_run_that_ends_for_another_reason_starts_no_check` (ignore the phase; ignore a Stop). The refusal is recognised by the run phase the runner announces (`check_tracking` with no `check_done`), not by its words, so nothing in `services/` changed. (5) `test_a_queued_or_resumed_tracked_job_is_told_what_this_build_can_do`, in a thin-profile process through the real hook, and `test_the_stand_in_does_nothing_and_says_so` (the real sentence). The hook has two more methods, `_recheck_local_tracking` and `_refuse_local_tracking`. Differences from the text below: closing while the *saved* path is being checked again saves nothing new, so it is not by itself a change; a refusal at once (from a `stat`) checks again too. |
| LT19 | Checked by hand on Windows and on an Apple Silicon Mac | LT18, LT20, LT21 | todo | needs those computers; no container can close it |
| LT20 | Review findings in the services and the pipeline | LT17 | done | Each item seen red without its fix (mutations named). 1: `test_track_step.py::test_a_complete_weights_folder_that_cannot_be_written_is_fetched_from` (lock always), `::test_an_incomplete_folder_that_cannot_be_written_says_so_with_its_name` (re-raise), `::test_an_error_that_is_not_about_the_weights_folder_keeps_its_own_words` (rename every `OSError`), `::test_a_fetch_that_waits_looks_again_before_it_downloads` (no second look); the read-only stand-in raises `EROFS`, and a real read-only bind mount printed both hashes and exited 0. New sentence: `the models cannot be downloaded into {root}, which cannot be written ({why})`. 2: `test_tracking_local_start.py::test_a_refused_job_s_saved_file_never_holds_the_path` and `::test_a_job_refused_at_once_saves_no_path_either` (say the fact as it is; leave reasons; keep the environment folder; runner passes no path; drop the folder sentence). `no_python_in_folder` reads `There is no Python in the chosen folder.`, because *the chosen Python* does not fit it. 3: `test_track_foreign_python.py` (not restored on a raise; no lock; not only frozen Windows; either start unwrapped; wrong order). Nothing was run on Windows (LT19). 4: `test_track_local_run.py::test_a_stop_while_the_input_is_resolved_ends_the_run_as_stopped`, `::test_stop_ends_the_check_at_once`, `test_tracking_local_start.py::test_a_job_stopped_during_the_check_is_cancelled_and_the_dashboard_says_stopped` (no event; either site), `::test_a_suspend_during_the_check_is_not_reported_as_a_stop` (send it for a Suspend too). Not changed: a Suspend before launch sends no event, and a Stop between the journal opening and the spawn logs `Run cancelled before launch` and sends none. 5: `test_track_check.py::test_the_check_ends_with_its_launcher_while_an_import_hangs`, `::test_the_check_watches_its_launcher_before_it_imports_anything` (no watch; watch after the imports). The watch is now `pipeline/launcher_watch.py`. An import that hangs without releasing the interpreter lock would still not be ended. 6: `test_track_step.py::test_a_file_cut_short_after_the_fetch_makes_the_model_missing_until_it_is_fetched_again` (no size check), `::test_a_model_fetched_before_another_failed_has_its_record`, `::test_a_folder_with_no_record_is_taken_as_it_is_and_gets_one_when_it_loads`, `::test_a_record_that_cannot_be_read_leaves_the_folder_as_it_was`, `::test_the_record_is_no_part_of_the_hash` (each its own mutation). New sentence end: `(the folder {f} holds a {file} that is not whole; delete it)`. With the real interpreter and a copy of the real weights the check said ready in 4.8 s, and `model_missing` once `model.pt` was cut. 7: declined. `resolve_input_output` groups and converts nothing (it refuses loose images and names Datasets → Zip loose folder): measured on 384 loose images and on a 96-well `in/`, 10 ms and 6 ms, the tree unchanged. The steps before the check write only the undo of a crashed append, which must happen anyway. A tracked run whose wells are all finished is checked, and refused when this computer cannot track, today and unchanged. 8: `test_track_step.py::test_a_second_fetch_says_that_it_waits_and_then_fetches` (say nothing), `::test_a_free_lock_says_nothing` (always say it). New sentence: `Another download is going: waiting for it to finish.` |

**Order.** One worker takes the rows from top to bottom. With several workers,
these groups share no file and may run side by side: {LT1 → LT2 → LT3}, LT4,
LT5 and LT6; later LT10 and LT11; later LT12 and {LT13 → LT14 → LT15}. LT7, LT8
and LT9 go one after another, because they share files.

LT1, LT2 and LT3 repair defects that exist without the rest of this work, and
may ship in a pull request of their own. LT3 also repairs remote runs.

---

## 2. Background

### 2.1 Why tracking needs a second Python

StarDist's TensorFlow 2.13 requires `typing-extensions` below 4.6. Trackastra,
which links the cells, requires 4.12.2 or later through `geff`. No single
environment satisfies both; a resolver was run on the merged requirements and
reported them unsatisfiable. So tracking runs in its own environment, built
from `requirements-remote-tracking.txt` (Python 3.10, `torch==2.4.1`,
`trackastra[ilp]==0.5.3`, `motile==0.4.0`). That file holds a relative
`-c requirements-remote-cellpose.txt`, so the two files must stay in one folder.

### 2.2 What exists already

The pipeline already starts tracking as a separate process. After a well is
measured, `pipeline/tracking_launch.py` runs `<track_python> -m
pipeline.tracking …`. `--track_python` names the interpreter, and a remote run
fills it in. Without it, wells are measured, the step is skipped with a
warning, and the run exits 0. Called by hand on Linux with such an environment,
`--track greedy` and `--track ilp` both tracked a small synthetic movie locally
(4 cells, 4 timepoints, 4 tracks). What is missing is setup, checking, app
wiring, and the defects below.

- `analyze/tracking_controls.py` holds the control specs and the rule that greys
  them (`_unavailable`).
- `analyze/tracking_section.py` holds the card, its run options, its problems
  and its restore. It ships only with the removable Tracking feature.
- `analyze/tracking_hook.py` supplies `NoTrackingSection` where that feature is
  absent.
- `services/pipeline_service.py::_emit_tracking_flags` turns options into flags.
- `services/pipeline_service.py` (`spawn_pipeline`) sets `ALLWELL_PARENT_PID`
  for local runs the app starts, and for no other run. `pipeline.suspend.PARENT_ENV`
  is that name. In this document "an app run" means that variable is set.

### 2.3 Defects a local tracked run meets today

Items 1 and 5 were reproduced with stand-ins; items 2, 3, 4, 6 and 9 were
reproduced as they are; items 7, 8 and 10 were read in the source.

1. The step kills itself when the named Python is a redirector that starts the
   real one as a child: `pipeline/tracking.py::exit_with_launcher` loops
   `while os.getppid() == parent`. Every well then reports `tracking failed ()`.
   A Windows venv's `python.exe` is believed to be such a redirector.
2. A local suspend during tracking discards the finished segmentation, while
   the log says it is kept. `pipeline/fov_checkpoint.py::release_staging` keeps
   checkpoints only when `ALLWELL_SUSPEND_FILE` is set, which only remote runs do.
3. A plate run once without a working environment stays untracked in silence.
   The re-run says only `SKIP well A01 — output already exists`, and
   `services/remote_finished_wells.py::untracked_finished_wells` counts any
   `*_record.json` as tracked, including the launcher's own `not_tracked` record.
4. `pipeline_info.json` records the interpreter's full path
   (`execution_options=vars(args)` in `process_microscopy.py`).
5. In a frozen app the step's working directory and `PYTHONPATH` are the bundle,
   whose third-party packages would shadow the tracking environment's.
6. `--track` with `--incremental` is a parser error locally (exit 2), and
   `analyze/run_spec.py::_tracked_remote_resume_by_well` repairs the pair only
   for a remote.
7. `pipeline/file_lock.py` does nothing where `fcntl` is missing (Windows), so
   several steps would run at once.
8. Off Linux, `pipeline/tracking.py::stack_limit_bytes` cannot read the real
   memory and allows a flat 8 GB.
9. `python -m pipeline.tracking` cannot report a missing package in a Python
   without numpy: the module imports numpy and pandas at its top and dies there.
10. `analyze/suspend.py::_resume_suspended` drops the resume offer as soon as
    `start_run` returns `None`. A refusal from the runner's thread seconds later
    would leave the user with no offer and nothing run.

---

## 3. Settled decisions

Do not reopen these while implementing. Section 8 lists the ones the user was
asked about and confirmed.

1. **The interpreter's path is a setting of the computer.** It lives in
   `core.app_settings.app_settings()` under `tracking/local_python`. It never
   enters the run options, a `RunSpec`, the form's state, a preset, a queued job,
   the run journal, the provenance log, the run's log or the sidecar. The runner appends
   `--track_python` at the last moment.
2. **A tracked run is never turned into an untracked one in silence.** The
   options carry `track` whenever the box is ticked and the form is not in
   nanowell mode. If this computer cannot track, the run is refused before
   anything is written. The command line keeps its present behaviour.
3. **Two refusals, one sentence.** `start_run` refuses what a file `stat` can
   settle. The runner's worker thread does the real check. Both use
   `services.tracking_env.refusal`.
4. **The check imports the real packages** in the chosen Python. Finding a
   package on disk is not enough, because a broken DLL passes that.
5. **Ready** means the packages import, at least one linking model is present,
   and either every version is the tested one or this environment's own self-test
   has passed with the versions it has now. On the tested versions a missing
   self-test is advice only.
6. **Problems have two levels.** A *base* problem greys the section. A *choice*
   problem (this linking, this model) does not, because the user fixes it by
   choosing another option.
7. **Precedence** for reasons: nanowell mode, then a chosen remote, then the
   state of this computer.
8. **A ticked box can always be unticked.** Switching *Run on* never changes a
   tracking choice.
9. **Nothing is downloaded or installed unasked.** The user runs the install
   commands. A button downloads the models and runs the self-test.
10. **The setup is a dialog** opened from an ordinary button on the card. The
    card is about 396 px wide at the desk, too narrow for commands and a log.
11. **No text promises a speed.** Only a four-cell movie has been timed.
12. **Intel Macs are unsupported** (no Torch build). Apple Silicon tracks on the
    CPU: the step never selects the Mac's GPU.
13. **Existing texts for remote runs stay byte for byte as they are**, apart
    from the form's own card and the run headline suffix of LT6.
14. **Wells already analysed are not tracked by a later run.** The log says how
    many, and how to redo them. A track-only pass is out of scope.

---

## 4. Rules for whoever implements a row

Read `CLAUDE.md` §2, §4, §5 and §7.6–§7.8 first. In short:

- Run tests only through `scripts/test.sh <files>`. Never run bare `pytest`.
- Every test named in a row has a **mutation**: an edit to the code under test
  that must turn that test red. Make the edit, see an `AssertionError` for the
  stated reason, undo it, and record that in the row.
- Assert exact values and exact sentences, not "something was shown".
- Drive real widgets and real constructors for anything a person touches.
- No slow or file-tree work on the UI thread. A worker reaches the UI only
  through a queued Qt signal or `core.worker_bridge.run_off_thread`.
- Every `except` reports through `core.safe` (GUI side) or `util.aw_safe`
  (`pipeline/`, `services/`, `util/`).
- Never hardcode a colour or a pixel size; use `ui.theme` and `ui.text_roles`.
- **Line budgets.** `analyze/tab.py` has 2 lines free: do not add to it.
  `process_microscopy.py` has about 120 free. Never raise a budget.
- A test of a module that stays in every build is named `tests/test_track_*.py`.
  A test that needs the removable section is named `tests/test_tracking_*.py`,
  because `profiles/full.toml` removes those with the feature.
- A new `analyze/tracking_*.py` file goes into `profiles/full.toml`, under
  `Tracking`, `paths`, in the commit that creates it.
- A new file that `pipeline/` or `process_microscopy.py` imports goes into
  `_REQUIRED_REMOTE_FILES` in `services/remote_manifest.py`.
- Never touch `util/settings_digest.py` or `services/remote_run_id.py` here:
  both already leave `track_python` out of their keys.

**Before reporting a row done:** the row's tests are green and each mutation was
seen red; the guard family of `CLAUDE.md` §2 is green; `ruff check .` is clean;
`scripts/test.sh` with no file names is green; every new sentence a user can see
is taken from section 5 unchanged; the row is updated in the same commit.

Guards most likely to object here: `test_remote_manifest`,
`test_spec_ships_every_first_party_module`, `test_profile_build`,
`test_track_feature_removable`, `test_track_form_removable`,
`test_subprocess_timeouts_return_on_windows`,
`test_spawned_processes_lead_their_own_group`,
`test_a_module_lives_at_its_widest_use`, `test_architecture_contracts`,
`test_complexity_ratchet`, `test_monolith_budgets`, `test_no_silent_except`,
`test_reuse_is_keyed_completely`, `test_track_digest`, `test_track_remote_guard`.

---

## 5. Shared interfaces and texts

Rows refer to this section by number. Copy the texts exactly. `…` is one
character (U+2026).

### 5.1 `services/tracking_env.py` (LT9), Qt-free

```python
@dataclass(frozen=True)
class Problem:
    code: str
    values: dict[str, str] = field(default_factory=dict)

@dataclass(frozen=True)
class LocalTracking:
    path: str = ""
    problem: Problem | None = None        # the base problem; None means ready
    python: str = ""                      # "3.10.14"
    versions: dict[str, str] = field(default_factory=dict)
    broken: dict[str, str] = field(default_factory=dict)   # package -> import error, one line
    missing: tuple[str, ...] = ()                          # packages not installed
    weights: dict[str, bool] = field(default_factory=dict) # model -> present
    self_test: str = "missing"            # "passed" | "missing" | "outdated"

    @property
    def ok(self) -> bool: ...             # problem is None
    def problem_for(self, mode: str, model: str, *, volume: bool = False) -> Problem | None: ...

@dataclass(frozen=True)
class SetupResult:
    problem: Problem | None = None        # download_failed | selftest_failed | test_timeout | cancelled
    status: LocalTracking | None = None   # the check that follows a success; None otherwise

def fact(problem: Problem) -> str                    # table 5.3, the only code -> text map
def refusal(problem: Problem) -> str                 # table 5.4
def supported() -> bool                              # False on an Intel Mac
def static_problem(path: str) -> Problem | None      # stat only; safe on the UI thread
def normalise_python(text: str) -> tuple[str, Problem | None]
def install_commands() -> tuple[str, ...]
def check_local_tracking(path: str, *, cancel: threading.Event | None = None,
                         timeout_s: float = 120.0) -> LocalTracking
def download_and_test(path: str, *, on_stage: Callable[[str], None],
                      on_line: Callable[[str], None], cancel: threading.Event,
                      download_timeout_s: float = 3600.0,
                      test_timeout_s: float = 600.0) -> SetupResult
```

`problem_for` returns the base problem when there is one, then the first choice
problem, then `None`.

### 5.2 The form's state (LT11)

`AnalyzeFormState` gains two transient fields. They describe this computer, are
not settings, and are never collected into a spec or a preset.

- `track_local: str = "unset"`, one of `unset`, `checking`, `ready`,
  `not_ready`, `unsupported`.
- `track_local_result: Any = None`, a `LocalTracking` or `None`.

From a result: code `unsupported` gives `unsupported`; code `unset` gives
`unset`; any other base problem gives `not_ready`; no problem gives `ready`.

"Grey: X" means disabled with the reason X. The box column is for an unticked
box: **a ticked box is always enabled**. The four controls are Linking, Model,
Correct stage drift and Frame interval. Where tracking is available and the box
is unticked, the four controls are grey with the existing `Tick Track cells first`.

| Situation | Track cells, unticked | Four controls, box ticked | Status line | Tone | Button | Problem when ticked |
|---|---|---|---|---|---|---|
| nanowell mode, any target | grey: R-NANO | grey: R-NANO | S-NANO | none | hidden | `NANOWELL_PROBLEM` |
| a remote is chosen | on | on | hidden | – | hidden | none |
| `unset` | grey: R-UNSET | grey: R-UNSET | S-UNSET | none | B-SETUP | P-UNSET |
| `checking` | on | on | S-CHECK | none | B-SETTINGS | none |
| `ready`, self-test passed | on | on | S-READY | none | B-SETTINGS | none |
| `ready`, self-test missing or outdated | on | on | S-READY-UNTESTED | none | B-SETTINGS | none |
| `ready`, box ticked, choice problem | on | on | the choice's fact | `ATTENTION` | B-FIX | P-CHOICE-* |
| `not_ready` | grey: R-NOTREADY | grey: R-NOTREADY | the base fact | `FAILURE` | B-FIX | P-NOTREADY |
| `unsupported` | grey: R-INTEL | grey: R-INTEL | S-INTEL | none | hidden | P-INTEL |

A choice problem takes the line before the two self-test lines.

### 5.3 Codes and facts (in `services/tracking_env.py`)

Values are substituted into one line of at most 200 characters, with any
trailing full stop removed. `{reason}` is the last useful line of output.
Codes are listed in the order they are tested; the first match is the problem.

| Code | Level | Fact |
|---|---|---|
| `unsupported` | base | `Tracking cannot run on an Intel Mac.` |
| `unset` | base | `Local tracking has not been set up on this computer.` |
| `missing_file` | base | `There is no file at {path}.` |
| `no_python_in_folder` | base | `There is no Python in the folder {path}.` |
| `could_not_start` | base | `{path} could not be started: {reason}.` |
| `timeout` | base | `{path} did not answer within {seconds} seconds.` |
| `not_python` | base | `{path} is not a Python program.` |
| `wrong_arch` | base | `This Python was built for Intel Macs, so tracking cannot run in it.` |
| `wrong_version` | base | `This is Python {found}, and the tracking software needs Python 3.10 or later.` |
| `check_failed` | base | `{path} stopped before it answered: {reason}.` |
| `package_missing` | base | `{package} is not installed in the Python chosen for local tracking.` |
| `import_failed` | base | `{package} is installed but could not be loaded: {reason}.` |
| `package_version` | base | `{package} {found} is installed, and tracking was tested with {wanted}.` |
| `weights_missing` | base | `The linking models have not been downloaded.` |
| `ilp_missing` | choice | `Optimised (ILP) linking is not installed in the Python chosen for local tracking.` |
| `ilp_failed` | choice | `Optimised (ILP) linking is installed but could not be loaded: {reason}.` |
| `ilp_version` | choice | `Optimised (ILP) linking uses motile {found}, and tracking was tested with {wanted}.` |
| `volume_model_missing` | choice | `A whole volume is linked with the Cell Tracking Challenge model, which has not been downloaded.` |
| `model_missing` | choice | `The {model} model has not been downloaded.` |
| `download_failed` | action | `The models could not be downloaded: {reason}.` |
| `selftest_failed` | action | `The test did not pass ({mode}: {reason}).` |
| `test_timeout` | action | `The test did not finish within {minutes} minutes.` |
| `cancelled` | action | `Cancelled.` |

How they are decided:

- `package_missing` for any package comes before `import_failed` for any other.
  Both cover `numpy`, `pandas`, `tifffile`,
  `torch` and `trackastra`, in that order. `motile` gives the `ilp_*` codes, and
  only for mode `ilp`.
- `package_version` applies only while `self_test` is not `passed`: Python other
  than 3.10 (`{package}` = `Python`, `{wanted}` = `3.10`), `torch` other than
  2.4.1, `trackastra` other than 0.5.3. `ilp_version` applies the same rule to
  `motile` other than 0.4.0. Torch is compared without its local suffix
  (`2.4.1+cu121` is 2.4.1).
- `weights_missing` means no model is present. For a whole volume ask only about
  `util.track_models.model_for_volume(model)` and report `volume_model_missing`,
  never `model_missing`: the volume is not linked with the model that was chosen. `{model}` is the label from
  `util.track_models.MODEL_LABELS`.
- Which failure is which: `Popen` raising `OSError` is `could_not_start`. The
  first snippet exiting non-zero, or printing no JSON object, is `not_python`.
  The snippet answering, but `pipeline.tracking_check` exiting non-zero or
  printing no JSON object, is `check_failed`. Either passing the deadline is
  `timeout`.
- The self-test's marker needs all three modes to pass, so an environment without
  motile stays "not tested", and on untested versions it is refused. That is
  accepted: the install commands always install motile.
- `{mode}` is `Greedy`, `Optimised (ILP)`, or `whole volume`; when the
  self-test ended before naming one, `the test itself`.
- `wrong_arch`: this Mac is Apple Silicon and the chosen Python reports `x86_64`.

### 5.4 Texts on the Analyze form

| Id | Text |
|---|---|
| R-NANO | `Nanowell runs are not tracked` (existing `NANOWELL`) |
| R-UNSET | `Local tracking is not set up` |
| R-NOTREADY | `Local tracking is not working` |
| R-INTEL | `Tracking cannot run on an Intel Mac` |
| S-NANO | `Nanowell runs are not tracked.` |
| S-UNSET | `Not set up on this computer. Set it up once to track cells here, or choose a remote host under Run on.` |
| S-CHECK | `Checking local tracking…` |
| S-READY | `Ready on this computer. Linking can be slow without an NVIDIA graphics card, so time one well before a whole plate.` |
| S-READY-UNTESTED | `Ready on this computer, but not tested since it was installed. Open the settings and press Download and test.` |
| S-INTEL | `Tracking cannot run on an Intel Mac. Choose a remote host under Run on.` |
| B-SETUP | `Set up local tracking…` |
| B-SETTINGS | `Local tracking settings…` |
| B-FIX | `Fix local tracking…` |
| button tooltip | `Install, choose and test the software that links cells on this computer.` |
| `TRACK_ON` tooltip | `Link each cell to the same cell at the next timepoint, after a well is analysed.` |
| section info | `Follow each cell through the timepoints of a well. Tracking runs after a well is analysed, on this computer or on a remote host, and writes its tracks beside the well's other results.` |
| P-UNSET | `Local tracking is not set up. Set it up under Track cells, choose a remote under Run on, or untick Track cells.` |
| P-NOTREADY | `Local tracking is not working. {fact} Fix it under Track cells, choose a remote under Run on, or untick Track cells.` |
| P-CHOICE-ILP (`ilp_*`) | `{fact} Choose another Linking, or fix local tracking under Track cells.` |
| P-CHOICE-MODEL (`model_missing`) | `{fact} Choose another Model, or fix local tracking under Track cells.` |
| P-CHOICE-VOLUME (`volume_model_missing`) | `{fact} Fix local tracking under Track cells, or untick Track cells.` |
| P-INTEL | `Tracking cannot run on an Intel Mac. Choose a remote under Run on, or untick Track cells.` |
| refusal | `Cell tracking cannot start: {fact} Open Track cells on the Analyze form to fix it, choose a remote host, or untick Track cells.` |
| refusal, `unsupported` | `Cell tracking cannot start: Tracking cannot run on an Intel Mac. Choose a remote host, or untick Track cells.` |

`NANOWELL_PROBLEM`, `INCREMENTAL_PROBLEM` and `INTERVAL_PROBLEM` are unchanged.
The order of problems is nanowell, this computer's state, the chosen option,
incremental, interval. The refusal puts the fact in its first sentence on
purpose: `analyze/log_pane.py::_headline_of` shows only that sentence.

### 5.5 Texts of the *Local tracking* dialog

| Place | Text |
|---|---|
| window title | `Local tracking` |
| intro | `Linking cells needs software that cannot share All-Well's own Python, so it is installed separately, once per computer.` |
| card 1 | `1. Install the tracking software` |
| card 1 help, Windows | `Install Miniforge (conda-forge.org/download) if you do not have it. Open Miniforge Prompt from the Start menu, paste these commands and press Enter. The download is large.` |
| card 1 help, macOS and Linux | `Install Miniforge (conda-forge.org/download) if you do not have it. Open Terminal, paste these commands and press Enter. The download is large.` |
| copy button | `Copy commands`, then `Copied` for 2 seconds |
| card 2 | `2. Choose its Python` |
| card 2 help | `The last command prints a path. Paste it here, or choose the file or the allwell-tracking folder.` |
| field label | `Python` |
| placeholder, Windows | `C:\Users\you\miniforge3\envs\allwell-tracking\python.exe` |
| placeholder, macOS and Linux | `~/miniforge3/envs/allwell-tracking/bin/python` |
| browse button; its file window | `Browse…`; `Choose the Python for local tracking` |
| card 3 | `3. Download the models and test` |
| card 3 help | `Downloads two linking models (about 140 MB) and links a small made-up example.` |
| status: no path | `Choose the Python in step 2.` |
| status: checking | `Checking this Python…` |
| status: packages present, no models | `This Python has the tracking software. Press Download and test.` |
| status: downloading | `Downloading the models… {m:ss}` |
| status: testing | `Testing… {m:ss}` |
| status: ready, tested | `Local tracking is ready.` |
| status: ready, not tested | `Local tracking is ready, but has not been tested. Press Download and test.` |
| status: any other problem | the fact, a space, then the hint below |
| footer | `Close`, reading `Cancel` during a download or test; `Download and test` (primary), reading `Testing…` meanwhile |

| Codes | Hint |
|---|---|
| `package_missing`, `import_failed`, `ilp_missing`, `ilp_failed`, `wrong_version` | `Run the commands in step 1 again, then choose the Python they print.` |
| `package_version`, `ilp_version` | `Press Download and test to find out whether it works.` |
| `weights_missing`, `model_missing`, `volume_model_missing` | `Press Download and test.` |
| `wrong_arch` | `Install the Apple Silicon version of Miniforge, then repeat step 1.` |
| `missing_file`, `no_python_in_folder`, `not_python`, `could_not_start`, `timeout`, `check_failed` | `Choose another Python in step 2.` |
| `download_failed` | `Check the internet connection, then try again.` |
| `selftest_failed`, `test_timeout`, `cancelled` | `Press Download and test to try again.` |
| `unset`, `unsupported` | no hint: `unset` has its own status line, and the dialog cannot be opened when unsupported |

| Why *Download and test* is off (first match) | Reason |
|---|---|
| a local run is going | `A run is going on this computer` |
| no path | `Choose the Python in step 2 first` |
| the check is running | `This Python is being checked` |
| `package_missing`, `import_failed`, `wrong_version` | `Run the commands in step 1 first` |
| `missing_file`, `no_python_in_folder`, `not_python`, `could_not_start`, `timeout`, `check_failed`, `wrong_arch` | `Choose another Python in step 2` |

It is on for `weights_missing`, for `package_version`, and when ready.

### 5.6 Texts in the log, in the records and in Review

| Where | Text |
|---|---|
| runner, before the check | `Checking local tracking…` |
| headline while checking, then after | `Checking local tracking…`, then `Ready — starting the pipeline…` |
| launcher warning, once per process, app run | `Tracking is not available on this computer: wells are measured and not tracked. Set it up under Track cells on the Analyze form.` |
| not-ready reason, app run | `cell tracking is not ready on this computer` |
| missing weights, app run | `weights for {model} are not on this computer: set it up under Track cells on the Analyze form` |
| a package that does not import, app run | `the tracking environment cannot import {name}: set it up under Track cells on the Analyze form` |
| finished wells, any run of the pipeline with `--track` | `Tracking: {n} well(s) are already analysed and will not be tracked. To track them, choose Redo it under If a well already has output, or name them under Force these wells.` |
| resume note, local | `[resume] A tracked run cannot add to a well part-way, so this one goes well by well: every well finished here under these settings is skipped, and every other well is analysed again in full and tracked.` |
| end-of-run headline suffix | `; {n} measured, not tracked` |
| Review, a dataset without tracks (body; the heading is unchanged) | `Tracks are made by a run with Track cells ticked on the Analyze form, on this computer or on a remote host. Nanowell runs are not tracked.` |

The two frames `Well {w}: not tracked ({reason}).` and `Well {w}: tracking
failed ({reason}). Measurements are complete.` are parsed by regular expressions
in `services/pipeline_runner.py` (`_RE_TRACK_FAILED`, `_RE_TRACK_SKIPPED`).
Change only what is inside the brackets.

---

## 6. Row specifications

### LT1. The interpreter's path stays out of the dataset

**Files:** `process_microscopy.py`, `pipeline/cli_args.py`,
`tests/test_track_pipeline_info.py`.

- Where the sidecar is written, replace `execution_options=vars(args)` with
  `execution_options={**vars(args), "track_python": ""}`. This applies to remote
  runs too, which record the host's path by the same line.
- In `pipeline/cli_args.py`, the *Tracking* group says "Remote runs only". Say
  instead that the step runs in its own interpreter, `--track_python`, the
  Python of an environment that holds the tracking packages; that a remote
  launch supplies it; and that a run without one is measured and not tracked.

**Test:** `test_the_interpreter_s_path_is_not_written_into_the_dataset`, through
`tests/_pipeline_plate.py::run_main` with a stub interpreter:
`execution_options["track_python"] == ""`, and the stub's path appears nowhere
in the text of `pipeline_info.json`. *Mutation:* restore `vars(args)`.

### LT2. A run suspended during tracking keeps its segmentation locally

**Files:** `pipeline/fov_checkpoint.py`, `process_microscopy.py`,
`tests/test_track_launch_lock.py`.

- `release_staging(output_dir, well_label, tmp_images, *, tracked: bool = False)`.
  The condition `os.environ.get(suspend.REQUEST_FILE_ENV)` becomes
  `(os.environ.get(suspend.REQUEST_FILE_ENV) or tracked)`. The rest stays.
  Rewrite the docstring: a tracked local run resumes by whole wells, not
  incrementally, so it does read these checkpoints.
- `process_microscopy.py` passes
  `tracked=shared_kwargs_template.get("_track") is not None` at its call.

**Tests:**
- `test_a_local_resume_after_a_suspend_in_tracking_reads_its_saved_fields`: the
  shape of `test_a_resume_after_a_suspend_in_tracking_tracks_the_well_without_segmenting_it_again`
  in the same file, with `remote=False` in both `run_main` calls (that is what
  leaves `ALLWELL_SUSPEND_FILE` unset). `second == []`, and the record exists.
  *Mutation:* pass `tracked=False`.
- `test_an_untracked_local_suspend_still_removes_its_staging`: with
  `remote=False` and `suspend_after=1`, no `.fov_*.done` file is left under the
  scratch folder. *Mutation:* always keep.

### LT3. Finished wells without tracks are counted correctly and named locally

**Files:** `pipeline/tracking_launch.py`, `services/remote_finished_wells.py`,
`process_microscopy.py`, `tests/test_track_finished_note.py`, new
`tests/test_track_finished_wells.py`.

- `tracking_launch.wells_without_tracks(output_dir: Path, wells: Iterable[str])
  -> list[str]`: the wells, in the order given, with no usable tracks. A well has
  tracks when its record parses as an object, has no `not_tracked` key, and has at
  least one field whose `status` is `tracked`. Find records by globbing
  `<output_dir>/tracks/*_record.json` and comparing canonical labels, as
  `untracked_finished_wells` does now, so `A1` answers for `A01`. An unreadable record means no tracks. Standard library
  and `util` only: this module may not import pandas.
- `untracked_finished_wells` keeps its `--only_wells` scoping and delegates the
  record question to it. This repairs remote runs.
- `process_microscopy._run_well_worker_pool` gains
  `on_skipped: Callable[[list[str]], None] | None = None`. Collect the skipped
  labels and call it once when there are any, **before** the early return that
  logs `All wells already complete.` Its one caller, `process_well_zips`, passes one
  when `_track` is not `None`: it logs the finished-wells sentence of 5.6 at INFO when
  `wells_without_tracks` is not empty.
- Known limit, to state in the docstring: a well whose every field was skipped
  because it was too large, or that has no cells and so was never tracked, is also
  counted, although *Redo it* would not help.

**Existing test to change:** `_a_record` in `tests/test_track_finished_note.py`
writes `"fields": {}`; give it one field with `"status": "tracked"`.

**Tests:**
- `test_only_a_record_with_a_tracked_field_counts`: four wells with a tracked
  field, a `not_tracked` record, only `failed` fields, and no record; the result
  is the last three in order. *Mutation:* test only that the file exists.
- `test_a_local_rerun_says_which_finished_wells_are_not_tracked`: `run_main`
  twice, first with `--track_python /nowhere`, then with a working stub
  (`make_stub` in `tests/test_track_launch.py`) and `serial_pool=False`, since
  the skip happens in the real pool. The exact sentence, once, with `n` = 1.
  *Mutation:* call `on_skipped` after the early return.
- `test_an_untracked_rerun_says_nothing`. *Mutation:* always pass the callback.
- `test_a_remote_rerun_names_a_well_whose_host_was_not_ready`: through
  `untracked_finished_wells` with a `not_tracked` record. *Mutation:* restore the
  old glob.

### LT4. One clean environment for another Python

**Files:** new `util/foreign_python.py`, `review/features/tracking/_motile_env.py`,
`services/remote_manifest.py`, new `tests/test_track_foreign_python.py`.

- Move `_DROPPED`, `_DROPPED_PREFIXES`, `_under` and `child_environment` from
  `_motile_env.py`, which then imports `child_environment` so its callers and
  tests keep working.
- `child_environment(environ=os.environ, meipass=getattr(sys, "_MEIPASS", None),
  *, keep_allwell: bool = False) -> dict[str, str]`. With `keep_allwell=True`,
  names starting with `ALLWELL_` are kept; every other rule applies as before.
- Add `__PYVENV_LAUNCHER__` to `_DROPPED`.
- `no_window_kwargs() -> dict`:
  `{"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}` when
  `os.name == "nt"`, else `{}`.
- Standard library only. Add the file to `_REQUIRED_REMOTE_FILES`.

**Tests:**
- `test_allwell_names_are_kept_only_when_asked`: from
  `{"ALLWELL_TRACK_WEIGHTS": "/w", "QT_X": "1", "PYTHONHOME": "/p",
  "OMP_NUM_THREADS": "3"}`, keeping gives exactly `{"ALLWELL_TRACK_WEIGHTS":
  "/w", "OMP_NUM_THREADS": "3", "PYTHONUNBUFFERED": "1"}`; not keeping gives the
  same without the first. *Mutation:* ignore `keep_allwell`.
- `test_the_venv_launcher_name_is_dropped`. *Mutation:* remove it.

### LT5. The step's launcher watch and file lock work on Windows

**Files:** `pipeline/tracking.py`, `pipeline/file_lock.py`, new
`tests/test_track_windows_step.py`.

- Split `exit_with_launcher`'s loop into `_wait_for_launcher(pid: int, poll_s:
  float) -> None`, after which the watch thread calls
  `os._exit(ORPHAN_EXIT_CODE)`.
  - POSIX: today's loop, unchanged. A POSIX shell wrapper used as the
    interpreter must `exec` Python; say so in the docstring.
  - Windows: through `ctypes`, `OpenProcess(0x00100000, False, pid)`
    (`SYNCHRONIZE`), `WaitForSingleObject(handle, 0xFFFFFFFF)`, `CloseHandle`.
    Load it with `ctypes.WinDLL("kernel32", use_last_error=True)`, read errors
    with `ctypes.get_last_error()`, and set `argtypes` and `restype` from
    `ctypes.wintypes` (a handle does not fit the default `int`). A null handle with error 87 means the launcher is already gone,
    so return. Any other error is logged and the function then sleeps for ever:
    failing to look must not end a healthy step.
- `pipeline/file_lock.py`: where `fcntl` is missing, use `msvcrt`. Open with
  `"a+b"`, `seek(0)`, `msvcrt.locking(fd, LK_NBLCK, 1)`; on `OSError` with errno
  `EACCES` or `EDEADLK`, retry every `poll_s`, for ever when `give_up` is `None`
  (the `fcntl` branch blocks in the kernel there) and until it answers true
  otherwise. Any other errno is treated as the present code treats a folder that
  cannot be locked.
  Release with `seek(0)` and `LK_UNLCK`. With neither module, keep today's
  behaviour. `pipeline/nanowell_tiles.py` uses the same lock and gains it too;
  say so in the pull request.

In both modules decide the platform with a module constant,
`_IS_WINDOWS = os.name == "nt"`, as `util/bounded_run.py` does with `WINDOWS`.

**Tests** patch that constant, never `os.name`: that is the one global `os`, and
with it patched every `Path(...)` raises on Linux. `ctypes.WinDLL` and
`ctypes.get_last_error` do not exist on Linux, so set the fakes with
`raising=False`:
- `test_on_windows_the_watch_waits_on_the_launchers_pid_not_the_parent`:
  `PARENT_PID_ENV` holds a pid that is not `getppid()`. `OpenProcess` receives
  it; `os._exit` is not called while the fake wait blocks, and is called with 4
  once it is released. *Mutation:* use the `getppid` loop.
- `test_a_launcher_that_cannot_be_opened_does_not_end_the_step` (error 5) and
  `test_a_launcher_already_gone_ends_it` (error 87). *Mutation:* treat both alike.
- `test_the_lock_takes_turns_through_msvcrt`: hide `fcntl`; the fake raises
  `EACCES` twice, then succeeds. Three `LK_NBLCK` calls, held, one `LK_UNLCK`.
  *Mutation:* report held at once.

### LT6. The run headline counts wells that were measured and not tracked

**Files:** `widgets/run_dashboard.py`, `analyze/progress.py`,
`review/features/tracking/controller.py`, `tests/test_tracking_page.py`, new
`tests/test_track_run_words.py`.

- `RunDashboard.untracked_count() -> int`: the size of the union of the keys of
  `_not_tracked` and `_untracked`, minus `_errored`. The first holds wells whose
  step could not run; the second holds wells whose step ran and tracked none of
  their fields. A well with some fields tracked is in neither.
- `_partial_note` appends the suffix of 5.6 after the existing partial part, when
  the count is not zero. It applies to local and remote runs alike.
- Review's body text for a dataset without tracks becomes the one in 5.6, in
  `controller.py` (the `EmptyReason` "This dataset has no tracks") and in the
  test that quotes it.

**Test:** `test_the_headline_counts_every_untracked_well`: feed the runner's real
line parser one well that failed to track, one skipped, one `tracked 0 of 2
fields`, one `tracked 1 of 2 fields`, one fully tracked and one partial. The
ending is exactly `; 1 partial or unfinished (marked ! on the plate); 3 measured,
not tracked`. *Mutation:* count `_not_tracked` only.

**Test:** `test_a_failed_well_is_not_counted_twice`: a well in `_not_tracked` that
then errored is not in the count. *Mutation:* drop the subtraction.

### LT7. A check that works in any Python, and a download that cannot be left half done

**Files:** new `pipeline/tracking_check.py`, `pipeline/tracking.py`,
`util/track_models.py`, `services/remote_manifest.py`, `tests/test_track_step.py`,
new `tests/test_track_check.py`.

**`pipeline/tracking_check.py`**, run as `python -m pipeline.tracking_check`.
Only the standard library at module scope. It tries each of `numpy`, `pandas`,
`tifffile`, `torch`, `trackastra.model` and `motile`, catching `Exception` (a
broken DLL is an `OSError`), and prints one JSON object as its **last** line,
then exits 0 whatever it found:

```python
{"format": 1,
 "python": "3.10.14",
 "versions": {"torch": "2.4.1", ...},      # importlib.metadata; "" when unknown
 "missing": ["motile"],                    # ModuleNotFoundError naming that package itself
 "broken": {"torch": "one line"},          # any other failure
 "weights": {"general_2d": true, "ctc": false},   # {} when pipeline.tracking cannot be imported
 "self_test": "passed"}                    # or "missing", "outdated"
```

Package keys are the distribution names (`trackastra`, not `trackastra.model`).
Weights come from `pipeline.tracking.weights_path`, imported inside a `try` and
only when numpy and pandas imported. The self-test is read from
`Path(sys.prefix) / pipeline.tracking.SELFTEST_MARKER_NAME`, in the format of
`write_selftest_marker`; recorded versions that differ from the installed ones
mean `outdated`. Add the module to `_REQUIRED_REMOTE_FILES`.

**`fetch_weights` in `pipeline/tracking.py`.** Trackastra moves a finished
download into place, and across two disks that move is a copy, so an
interruption can leave a truncated `model.pt`. Today such a folder counts as
downloaded for ever. For each model:

1. If `weights_path` accepts the folder, load it once with
   `Trackastra.from_pretrained(name, device="cpu", download_dir=str(root))`.
   If that succeeds, keep it.
2. Otherwise download into `root / f".incoming-{socket.gethostname()}"`, with
   `tempfile.tempdir` pointing there for the call and restored afterwards.
   `from_pretrained` loads what it fetched, so a bad file fails here.
3. Check the staged folder by the rule `weights_path` applies to a real one
   (split that rule out so both use it). If it fails, raise `TrackingUnavailable`
   with `weights_path`'s own message, naming the model as it does today.
4. Only then remove the old folder (`safe_rmtree(..., inside=root)`, and
   `unlink` for a symlink, as today) and `os.replace` the new one into place.

Hold `exclusive_file_lock(root / ".fetch.lock")` throughout. Clear the staging
folder at the start and in a `finally`. Keep the `from_pretrained` calls inside
`fetch_weights` itself: `test_only_fetch_weights_may_download` checks where they
are. In `main`, call `exit_with_launcher()` before `--fetch_weights` and
`--self_test` too; it does nothing unless the launcher's variable is set, so
Bootstrap is unaffected.

**Wording.** `util/track_models.py` gains two functions of the environment, true
for an app run (`ALLWELL_PARENT_PID` present; spell the name out, with a test
holding it equal to `pipeline.suspend.PARENT_ENV`):
- `setup_hint(environ=os.environ) -> str`: `set it up under Track cells on the
  Analyze form`, else `run Bootstrap`.
- `place_name(environ=os.environ) -> str`: `this computer`, else `this host`.

Use `setup_hint` in the four messages of `pipeline/tracking.py` that say `run
Bootstrap` (weights, torch, trackastra, motile), and `place_name` in the weights
message, the only one of the four that says `this host`. `{model}` stays the raw
name (`general_2d`), and the motile message keeps its `(needed for mode ilp)`.

**Memory.** In `stack_limit_bytes`, when `memory_available()` is `None`, use
`psutil.virtual_memory().available` if psutil imports (Trackastra requires it),
else behave as today.

**Existing tests** in `tests/test_track_step.py`:
- The Trackastra stand-in records every call and overwrites the model's file. Make
  it write only when the folder is absent, as the real one does.
- `test_a_complete_model_is_not_downloaded_again` and its neighbours assert which
  models were *called*. A complete model is now loaded once, so it appears in the
  calls; assert instead that its file still holds `b"already here"` and that its
  call named the root, while a missing model's call named the staging folder.
- `test_fetch_weights_says_so_when_a_model_is_still_missing` and the command's
  version of it stay as they are, and hold step 3.
- `test_the_limit_is_the_smaller…` expects 8 GiB when the memory is unknown: set
  `sys.modules["psutil"] = None` in it, since a machine may have psutil.

**Tests:**
- `test_a_python_without_numpy_still_answers`: run the module in a subprocess
  with a `sitecustomize` that blocks `numpy`; exit 0, `"numpy"` in `missing`,
  `weights == {}`. *Mutation:* import `pipeline.tracking` at the top.
- `test_a_broken_package_is_not_called_missing`: a stub `torch` that raises
  `OSError`; it is in `broken` and not in `missing`. *Mutation:* catch only
  `ImportError`.
- `test_weights_are_reported_per_model`. *Mutation:* report one for both.
- `test_a_marker_for_other_versions_is_outdated`. *Mutation:* test only that the
  file exists.
- `test_a_truncated_model_is_fetched_again`. *Mutation:* skip step 1's load.
- `test_a_killed_fetch_leaves_no_model_folder`: the stand-in writes part of a
  file and raises; `root / name` does not exist and no staging folder is left.
  *Mutation:* download straight into the root.
- `test_the_hint_names_bootstrap_on_a_host_and_the_form_in_the_app`: the exact
  sentence from `weights_path`, both ways. *Mutation:* a constant.
- `test_memory_comes_from_psutil_where_proc_is_absent`: 4 GiB available gives
  `2 * 2**30`. *Mutation:* drop the fallback.

### LT8. The launcher: clean environment, frozen code folder, local wording

**Files:** `pipeline/tracking_launch.py`, `_Docs/_Installation/all_well.spec`,
`tests/test_track_launch.py` (its stub only), new
`tests/test_track_local_launch.py`.

- `step_code_dir() -> Path`: `Path(sys._MEIPASS) / "tracking_code"` when that
  folder exists in a frozen app, else `CODE_DIR`. It is the step's `cwd` and the
  head of its `PYTHONPATH`.
- `step_environ(environ=None, *, python: str = "", app_run: bool | None = None)
  -> dict[str, str]`. `environ=None` means `os.environ`; `app_run=None` means
  "`suspend.PARENT_ENV` is set in it".
  - An app run starts from `child_environment(environ, keep_allwell=True)`; sets
    `PYTHONPATH` to `step_code_dir()` alone, `PYTHONDONTWRITEBYTECODE=1`,
    `PYTHONNOUSERSITE=1`, and `PARENT_ENV` to this pid when absent. On Windows,
    when `conda-meta` sits beside *python*, prepend that folder, its
    `Library\bin` and its `Scripts` to `PATH`: a conda Python that was not
    activated may otherwise fail to load its SSL library. Decide the platform
    with a module constant `_IS_WINDOWS` and build these with `ntpath.join` and
    `;`, so a test on Linux can patch the constant.
  - Any other run gets exactly what `_step_env` gives today.
  - Both set `PYTHONUNBUFFERED=1` and `PARENT_PID_ENV`. Keep `_step_env()` as a
    one-line wrapper; a test calls it.
- `_run_step` uses both and passes `**no_window_kwargs()` to `Popen`.
- Replace the constant `NOT_READY_REASON` by `not_ready_reason() -> str`: the
  present remote text, or the app-run text of 5.6. `_skip`'s warning is split
  the same way. Its per-well line falls back to `the tracking environment is not
  ready` when it is given no reason; in an app run it uses `not_ready_reason()`.
  Search the tree for `NOT_READY_REASON` afterwards; ARCHITECTURE.md quotes it.
- `_fail`: when `last_line` is empty, log the first line of `reason`, so the log
  never reads `tracking failed ()`. Where the reason comes from an `OSError` that
  names the interpreter, use the error's `strerror`: the reason is written into
  the dataset, and the path must not be.
- `all_well.spec`: ship `pipeline` and `util` a second time, to
  `tracking_code/pipeline` and `tracking_code/util`, through the same profile
  filter (`_pkg_datas`) as the package loop. Nothing else goes in that folder,
  so nothing in it can shadow the tracking environment.

**Tests** use `make_stub` and `launch` from `tests/test_track_launch.py`. Extend
the stub first: its report gains `env` (the whole environment), and
`make_stub(..., quiet=True)` prints nothing. It now always prints a progress
line, so without that the silent-failure test cannot fail.
- `test_an_app_run_gives_the_step_a_clean_environment_and_keeps_its_threads`:
  with `ALLWELL_PARENT_PID`, `QT_QPA_PLATFORM`, `PYTHONPATH=/x`,
  `OMP_NUM_THREADS=3` and `ALLWELL_TRACK_WEIGHTS=/w`, the stub reports no `QT_`
  name, `PYTHONPATH == str(CODE_DIR)`, and the last two kept. *Mutation:* always
  use `os.environ`.
- `test_a_host_run_s_environment_is_untouched`: without the pid,
  `LD_LIBRARY_PATH` and `/x` survive. *Mutation:* always clean.
- `test_a_frozen_app_runs_the_step_from_tracking_code`. *Mutation:* return
  `CODE_DIR`.
- `test_the_spec_ships_the_step_s_two_packages_under_tracking_code`, read
  through `tests/_repo_scan.parse_source`. *Mutation:* remove one.
- `test_each_kind_of_run_names_its_own_setup`: exact warning and reason, both
  ways. *Mutation:* swap them.
- `test_a_silent_failure_still_says_why`: a `quiet` stub that exits 4; the
  log holds `exit code 4`. *Mutation:* restore the empty last line.
- `test_the_local_lines_still_parse`: the lines `_skip` and `_fail` log in an app
  run each give one not-tracked event from
  `services.pipeline_runner._tracking_events`. *Mutation:* change a frame.
- `test_a_conda_python_on_windows_gets_its_library_folders`: patched
  `_IS_WINDOWS`. *Mutation:* drop `Library\bin`.
- `test_an_interpreter_that_cannot_start_is_not_named_in_the_record`. *Mutation:*
  use `str(exc)`.

### LT9. `services/tracking_env.py`

**Files:** new `services/tracking_env.py`, `services/subprocess_kill.py`, new
`tests/test_track_local_env.py`, new `tests/test_track_local_install.py`.
The interface is 5.1, the codes and facts are 5.3, the refusal is in 5.4.

- `supported()`: always `True` off macOS. On macOS, ask the hardware with
  `sysctl -n hw.optional.arm64` through `util.bounded_run.run_bounded`, and
  cache the answer (a module variable that a test can reset); `1` is supported.
  It takes milliseconds, so `static_problem` may call it on the UI thread. Do not use `platform.machine()`: an Intel
  build of the app reports `x86_64` on Apple Silicon.
- `static_problem(path)`: `unsupported`, `unset`, `missing_file`, or `None`.
- `normalise_python(text)`: strip space and one pair of surrounding quotes,
  expand `~`. For a folder, take the first that exists of `bin/python`,
  `python.exe`, `Scripts/python.exe`, else `no_python_in_folder`. Never resolve a
  symlink: a venv's `python` is one, and resolving it loses the environment.
- `install_commands()`: exactly these three. `{req}` is the absolute path of
  `requirements-remote-tracking.txt` in the repository root, or in `_MEIPASS`
  when frozen (the spec already bundles both files there), quoted with
  `shlex.quote`, or with double quotes on Windows:

  ```
  conda create -n allwell-tracking python=3.10.14 -c conda-forge -y
  conda run -n allwell-tracking --no-capture-output python -s -m pip install -r {req}
  conda run -n allwell-tracking python -c "import sys; print(sys.executable)"
  ```

  `-s` matters: without it pip counts packages in the user's own site folder as
  installed, and the step does not see that folder.
- `_stream(argv, *, python, on_line, cancel, timeout_s) -> tuple[int | None, str,
  list[str]]`: exit code, then `""`, `"cancelled"` or `"timeout"`, then the last
  20 lines. `Popen` with `stdin=DEVNULL`, stderr merged into a piped stdout,
  UTF-8 with `errors="replace"`, `cwd=step_code_dir()`,
  `env=step_environ(python=python, app_run=True)` and `**child_kwargs()`. A
  daemon thread fills a queue and the caller polls every 0.1 s, so cancelling
  works while the child is silent. An `OSError` from `Popen` propagates to the
  caller, which turns it into a code.
- `services/subprocess_kill.py` gains:
  - `child_kwargs() -> dict`: `own_process_group_kwargs()` and
    `no_window_kwargs()` combined. On Windows both return `creationflags`, so OR
    the two values: merging the dicts loses one.
  - `kill_tree(proc, *, grace_s: float = 5.0) -> None`: blocks, never raises. On
    POSIX, read the group id first and refuse this process's own group; `SIGTERM`
    to the group, wait up to `grace_s`, then always `SIGKILL` to the group,
    because a grandchild can outlive the leader. On Windows, `taskkill /PID
    <pid> /T /F` through `run_bounded` with a 10 s timeout, then `proc.kill()`.
- `check_local_tracking`: `static_problem` first. Then a small `-c` snippet that
  prints the version, `platform.machine()` and `sys.platform` as JSON, which
  tells `could_not_start`, `not_python`, `wrong_arch` and `wrong_version` apart.
  Then `-m pipeline.tracking_check`, taking the last line that parses as an
  object with a `format` key: with stderr merged, a late warning may follow it. Both go through `_stream` under one deadline. A
  cancelled check returns the problem `cancelled`.
- `download_and_test`: `on_stage("download")` and `-m pipeline.tracking
  --fetch_weights`; `on_stage("test")` and `--self_test`; `on_stage("check")` and
  `check_local_tracking`. The first failure ends it. A download that times out is
  `download_failed` with the reason `no answer in time`. The self-test prints
  `self-test {mode}: {result}` per mode; name the first result that is not `ok`.
  Set `TQDM_MININTERVAL=1` for the download, or every refresh of the progress bar
  becomes a log line. Callbacks run on the calling thread.
- Pins: take `trackastra` and `motile` from
  `services.remote_bootstrap.TRACKING_VERSION_PINS`; hold `torch` here.

**Tests in `test_track_local_env.py`** (stub interpreters of its own, small
scripts that report their environment and print what the test wants):
- `test_every_code_has_its_exact_fact`: the whole of 5.3. *Mutation:* change one.
- `test_each_failure_gets_its_own_code`: one case for each base code that a stub
  can produce. *Mutation:* return `check_failed` for all.
- `test_ilp_alone_needs_motile`. *Mutation:* require it for every mode.
- `test_a_volume_asks_for_the_model_that_links_it`: only `general_2d` present;
  with `volume=True` the code is `volume_model_missing`, without it `None`. Only
  `ctc` present, `general_2d` chosen: with `volume=True` it is `None`.
  *Mutation:* ignore `volume`.
- `test_untested_versions_are_refused_until_the_self_test_passes`: `torch` 2.5.0
  gives `package_version`; the same with `self_test="passed"` gives `None`;
  `2.4.1+cu121` gives `None`. *Mutation:* ignore `self_test`.
- `test_the_pins_are_the_requirements_files_pins`. *Mutation:* change a pin.
- `test_noise_before_the_answer_is_ignored`. *Mutation:* parse the whole output.
- `test_the_check_runs_where_and_as_the_run_does`: the stub reports its working
  directory and environment. *Mutation:* `env=None`.
- `test_a_pasted_folder_finds_its_python_and_keeps_the_symlink`. *Mutation:*
  `.resolve()`.
- `test_the_install_commands_are_exact`, with a code folder that holds a space.
  *Mutation:* drop the quoting.
- `test_an_intel_mac_is_unsupported_and_rosetta_is_not`: patched platform and
  `sysctl`. *Mutation:* use `platform.machine()`.

**Tests in `test_track_local_install.py`:**
- `test_cancel_ends_the_whole_tree`: a stub that starts a sleeping child; neither
  pid is left. *Mutation:* `proc.terminate()`.
- `test_cancel_works_while_the_child_is_silent`. *Mutation:* iterate over
  `proc.stdout`.
- `test_a_failed_download_never_starts_the_test`. *Mutation:* ignore the exit code.
- `test_a_failed_self_test_names_the_mode`. *Mutation:* always name greedy.
- `test_both_windows_flags_are_set`. *Mutation:* merge the dicts.

### LT10. The runner checks before a local tracked run and passes the interpreter

**Files:** `services/pipeline_runner.py`, `analyze/progress.py`, new
`tests/test_track_local_run.py`.

- `PipelineRunner.start(..., local_track_python: str = "", on_checked:
  Callable[[], None] | None = None)`, both stored for the run.
- In `_run_pipeline_thread`, after `build_pipeline_args` and before the output
  folder is created, when there is no remote and `opts["track"]` is not blank,
  call a helper method (the thread function must stay under the complexity
  limit):
  1. Enqueue the line `Checking local tracking…` and `("stage",
     "check_tracking")`.
  2. `check_local_tracking(self._local_track_python, cancel=self._stop_requested)`
     and `problem_for(track, track_model, volume=opts.get("z_handling") ==
     "volume")`.
  3. If Stop was pressed, enqueue the existing `[stopped] Cancelled before
     pipeline launch.` line and end.
  4. On a problem, `_enqueue_error(refusal(problem) + "\n")` and end. Nothing has
     been written.
  5. Enqueue `("stage", "check_done")`.
- Immediately before `self._open_journal(...)`, for every run, call `on_checked`
  if there is one, as `try: on_checked()` / `except Exception: swallowed(...)`. It must come before the journal
  opens: it dismisses the *previous* run's entry, and afterwards it would dismiss
  the new one.
- On the local branch only, and only for a tracked run, append the pair in the
  call that starts the subprocess: `[*args, "--track_python",
  self._local_track_python]`. That is after `_open_journal(...)` **and after the
  `$ …` line has been enqueued**: the Analyze page saves every log line under
  `<output>/logs/`, so a path printed there would land in the dataset.
- Import the module (`from services import tracking_env`) and call
  `tracking_env.check_local_tracking(...)`, here and in LT13, so that a test
  patching the module attribute reaches it.
- `analyze/progress.py::_apply_progress_event`, kind `stage`: handle the two new
  names before `set_active_stage`, which knows nothing of them. A new phase
  constant renders `Checking local tracking…`; `check_done` returns to the
  existing phase that renders `Ready — starting the pipeline…` (see the headline
  function near line 280 of that file).

**Tests**, with `spawn_pipeline` patched to record its arguments and a real
temporary plate:
- `test_a_local_tracked_run_sends_the_path_and_the_journal_never_holds_it`: the
  arguments end with the pair; no file under the output folder and no enqueued
  log line contains the path. *Mutation:* append before `_open_journal`.
- `test_an_environment_that_is_not_ready_stops_the_run_before_it_writes`: no
  spawn, no output folder, the exact refusal. *Mutation:* ignore the problem.
- `test_an_untracked_run_never_checks`. *Mutation:* always check.
- `test_a_remote_run_is_never_given_the_local_path`. *Mutation:* append before
  the remote branch.
- `test_stop_ends_the_check_at_once`: a stub that sleeps; the thread ends within
  3 s, nothing is spawned. *Mutation:* do not pass `cancel`.
- `test_on_checked_runs_after_the_check_and_before_the_journal`: record the order
  of the three; and it is not called after a refusal. *Mutation:* move it.
- `test_the_headline_says_it_is_checking`: both headlines, in order. *Mutation:*
  remove the stage event.
- `test_the_failure_headline_holds_the_fact`: `_headline_of(refusal(...))` holds
  the fact. *Mutation:* put the remedy first.

### LT11. The form's state, reasons and problems on Local

**Files:** `analyze/form_state.py`, `analyze/tracking_controls.py`,
`analyze/tracking_section.py`, `analyze/tracking_hook.py`, new
`analyze/tracking_local.py`, `profiles/full.toml`,
`tests/test_tracking_analyze_form.py`, `tests/test_track_form_removable.py`,
`tests/test_tracking_is_wired_everywhere.py`, new
`tests/test_tracking_local_form.py`.

- Add the two fields of 5.2 beside the `track_*` fields. Say in their comment
  that they describe this computer and are not settings.
- `analyze/tracking_local.py`: `saved_python() -> str` and
  `save_python(path: str) -> None` (an empty path removes the key). Import
  `core.app_settings` **inside** the functions: `tests/conftest.py` patches the
  module attribute, and a name imported at the top would read the real settings.
  Also `state_of(result: LocalTracking) -> str`, the mapping in 5.2.
- `tests/test_tracking_is_wired_everywhere.py` holds the exact `paths` list of
  `profiles/full.toml`: add the new file to both. In
  `tests/test_track_form_removable.py` add it to the lists of removed modules
  (`_REMOVABLE`, the blocked imports and `REMOVED`).
- `_unavailable(store)` follows 5.2: nanowell first, then a chosen remote gives
  `None`, then the local state. `checking` and `ready` give `None`.
- Delete `NO_REMOTE` and `NO_REMOTE_PROBLEM`; search for other users.
- `_tracking_option_values`: `on = state.track_on and not state.nanowell_on`.
  Update its docstring.
- `_tracking_validation_error`: the order and texts of 5.4. The choice problem is
  asked of `track_local_result.problem_for(...)` only in state `ready` with no
  remote, with `volume` read from `self._z_option_values()` as
  `_sync_track_volume_note` reads it.
- `_local_tracking_python(self) -> str` on both mixins: `saved_python()` on the
  real one, `""` on `NoTrackingSection`. The hook's docstring and its test speak
  of "four methods"; correct both here and in LT13.
- Take the `TRACK_ON` tooltip and the section info from 5.4, and rewrite the two
  module docstrings that say tracking runs only on a remote.

**Existing tests to rewrite** in `tests/test_tracking_analyze_form.py`: those
that quote `NO_REMOTE` or `NO_REMOTE_PROBLEM`, and
`test_ticking_on_a_remote_then_switching_to_local_…`. They encode the old rule:
after a switch to Local the option `track` is now the chosen mode and not `""`.

**Tests** (the `tab` fixture; write the state, then
`tab._form_binder.refresh()`):
- `test_each_state_enables_or_explains_every_control`: every row of the table in
  5.2, box ticked and unticked, all five controls: `isEnabled()` and the exact
  reason. *Mutation:* grey `checking`.
- `test_a_ticked_box_can_be_unticked_in_every_state`, by a real click.
  *Mutation:* use `_unavailable` for the box.
- `test_the_nanowell_reason_wins_on_local`. *Mutation:* swap the order.
- `test_the_choice_to_track_survives_an_unready_computer`: `unset`, ticked, mode
  `ilp`; `opts["track"] == "ilp"`. *Mutation:* restore the remote condition.
- `test_no_local_state_or_path_reaches_a_spec_or_a_preset`: the JSON of each holds
  neither `track_local` nor the saved path. *Mutation:* add the path to the
  options.
- `test_each_problem_has_its_exact_sentence`: every P- text, and none while
  `checking`. *Mutation:* return P-NOTREADY for all.
- `test_switching_run_on_keeps_every_choice`: the real *Run on* box, both ways,
  with five values that are not the defaults. *Mutation:* untick on Local.

### LT12. Starting, queueing and resuming a local tracked run

**Files:** `analyze/run_spec.py`, `analyze/suspend.py`,
`services/remote_run_state.py` and `services/remote_finished_wells.py` (names in
docstrings only), `tests/test_track_resume.py`, new
`tests/test_tracking_local_start.py`.

- `start_run`: after `spec.resolve_remote()` and before `self._run_log.begin()`
  (the first change to what the pane shows), when there is no remote and
  `opts["track"]` is not blank, return `refusal(p)` if
  `static_problem(self._local_tracking_python())` finds one. Do not run the real
  check here: this is the UI thread.
- Pass `local_track_python=self._local_tracking_python() if remote is None else
  ""` to `self._runner.start`.
- Rename `_tracked_remote_resume_by_well` to `_tracked_resume_by_well` and drop
  its exemption for a local run. Replace the constant `TRACKED_RESUME_NOTE` by
  `tracked_resume_note(remote: bool) -> str`; the remote text is unchanged, the
  local one is in 5.6, both end in a newline. `resume_aware_spec` and
  `_resume_suspended` choose by whether the spec names a remote: read the field
  that `spec.resolve_remote()` reads, without resolving it. Rewrite the
  docstring's last sentence, which says the form offers tracking on a remote only.
  Search the tree for both old names.
- `_resume_suspended` no longer calls `_forget_resumable(offer)` after
  `start_run`. It sets `self._on_run_checked = lambda:
  self._forget_resumable(offer)` before the call (a class attribute that defaults
  to `None`, like `_starting_from_queue`), and keeps its own call of
  `refresh_resume_banner()`; `start_run` takes and clears
  that attribute on **every** path, including each refusal, and passes it to the
  runner as `on_checked`. It touches only files, so the runner's thread may run
  it. Find the other caller of `_forget_resumable` (Discard) and leave it alone.
  When a run ends, confirm that `refresh_resume_banner` is called for a refused
  run too, so the offer comes back on screen.

**Tests:**
- in `tests/test_track_resume.py`, the case with no remote now becomes a run by
  whole wells with the local note.
- `test_a_queued_job_with_nothing_set_up_is_refused_at_once`: through
  `start_from_queue`; `jobFinished` carries `False` and the exact refusal, the
  runner was not started, the dashboard was not reset. *Mutation:* drop the
  static check.
- `test_a_local_job_queued_with_both_runs_by_whole_wells`: through `start_run`
  with a recording runner; `opts["incremental"] is False` and the path was
  passed. *Mutation:* restore the exemption.
- `test_a_refused_resume_is_still_offered`: the real runner with a patched failing
  check and a saved path to a file that exists (or the static check refuses
  first), through `_resume_suspended`; the suspend record exists and `_resumable()`
  returns the offer. *Mutation:* forget right after `start_run`.
- `test_a_started_resume_is_no_longer_offered`, and the new run's journal entry is
  not dismissed. *Mutation:* call `on_checked` after `_open_journal`.
- `test_a_refused_start_leaves_no_callback_for_the_next_run`. *Mutation:* clear
  it only on success.

### LT13. The card's status line, setup button and background check

**Files:** `analyze/tracking_controls.py`, `analyze/tracking_section.py`,
`analyze/tracking_local.py`, `analyze/form_controls.py`,
`analyze/tracking_hook.py`, `tests/test_track_form_removable.py`,
`tests/_spec_pages.py`, new `tests/test_tracking_local_card.py`.

- A control spec `LOCAL_SETUP` in `tracking_controls.py`: id
  `analyze_track_local_setup`, `kind=k.ACTION`, `button=k.QUIET`, `place=_TRACK`,
  a callable `label` and a callable `visible` following 5.2, and `on_press=lambda
  s: s.press("set_up_local_tracking")`. Register that intent in
  `form_controls.make_form_binder`, calling `open_local_tracking_setup`. It has
  no menu, so it takes no arrow.
- `tests/test_every_spec_module_is_walked.py` objects to a module that builds a
  `ControlSpec` directly. Add `analyze.tracking_controls` to `WALK_EXEMPT` in
  `tests/_spec_pages.py`, naming the test that presses the button, and drop the
  entry where the feature is absent with that file's
  `_drop_the_entries_of_a_feature_that_is_not_in_the_build`.
- Directly under the check box: `_track_local_status`, a small `QLabel` subclass
  with the help role and word wrap, then `_track_local_btn`. The subclass exists
  for its `showEvent`, which calls back once; no other "first shown" hook exists.
- `_sync_local_tracking_row`, registered with `self._after_form_refresh` like
  `_sync_track_volume_note`, sets text, visibility and tone from 5.2 with
  `ui.text_roles.set_role`, passing `tone=None` to clear one. The raw import
  error goes in the tooltip. It runs inside a binder refresh, so it must not start another.
- The background check, `LocalTrackingCheck` in `tracking_local.py`, runs
  `check_local_tracking` through `run_off_thread` (keep the returned bridge) and
  applies only the newest request's result, using a counter. It starts when the
  line is first shown with Local chosen, on a switch to Local with no result yet
  (which `_sync_local_tracking_row` notices, asking for the check through
  `QTimer.singleShot(0, …)`), and after the dialog closes. It writes the state
  and then calls `self._form_binder.refresh()`, at the start and at the result. It does not start at construction: the check loads
  Torch, which took about 9 s here, and the Analyze page is built at every start.
- When the section is built, set the first state without a process: from
  `static_problem(saved_python())`, or `checking` when it finds nothing wrong.
- Before each check apply `static_problem` on the UI thread; when it finds one, set the state
  and start no process. A re-check of the same path keeps `ready` or `not_ready`
  on screen; only a new path shows `checking`.
- `open_local_tracking_setup()` in the section's mixin, not in `tab.py`: import
  `analyze.tracking_env_dialog.LocalTrackingDialog` lazily, construct it with the
  form as parent, `exec()`, read its `changed: bool` property (the path or the
  test result changed), `deleteLater()`, and re-check when it is true. Until LT14
  exists the test puts a stand-in module in `sys.modules`.
- `NoTrackingSection` gains `open_local_tracking_setup` as a no-op, with the
  docstrings and the count in the test corrected.

**Tests** (patch `services.tracking_env.check_local_tracking`):
- `test_the_line_and_button_for_each_state`: exact text, visibility, tone and
  label for every row of 5.2. *Mutation:* leave the old tone.
- `test_the_setup_button_opens_the_dialog`: a real click while the box is grey.
  *Mutation:* remove the intent.
- `test_a_ready_environment_stays_ready_while_it_is_checked_again`. *Mutation:*
  always write `checking`.
- `test_a_late_answer_for_an_old_path_is_dropped`. *Mutation:* drop the counter.
- `test_nothing_is_checked_when_it_is_not_needed`: no call at construction, with
  no path, or with a remote chosen. *Mutation:* check at construction.
- `test_a_missing_file_is_reported_without_starting_a_process`. *Mutation:* skip
  `static_problem`.
- `test_ilp_without_motile_warns_and_greedy_does_not`: through the real Linking
  box. *Mutation:* look at `ok` only.

### LT14. The *Local tracking* dialog: install and choose the Python

**Files:** new `analyze/tracking_env_dialog.py`, new
`analyze/tracking_env_controls.py`, `profiles/full.toml`,
`tests/test_tracking_is_wired_everywhere.py`,
`tests/test_track_form_removable.py`, `tests/_spec_pages.py`, new
`tests/test_tracking_env_dialog.py`. Copy the construction of
`analyze/zstack_measure_dialog.py`: `dialog_chrome.frame`, `Card`, a `Binder`
over `dc.DialogStore`, `render_foot`, `ResultText`, a `_Bridge` of queued
signals, and a one-second clock. The texts are 5.5.

- The class is `LocalTrackingDialog(parent)`, with the `changed` property LT13
  reads. The hints of 5.5 are `HINTS: dict[str, str]` in the dialog's module.
  Both new files join the lists named in LT11, and the controls module takes the
  same `WALK_EXEMPT` entry and drop as in LT13.
- Give it a layout and a normal frame, and parent it to the form: the phone shell
  then presents it as a full-screen form.
- Control ids: `loctrack_copy`, `loctrack_path` (text, `commit="finish"`),
  `loctrack_browse`, `loctrack_test` (primary, whose
  intent does nothing until LT15), `loctrack_close`.
- The commands are shown in a read-only monospaced box; *Copy commands* puts
  exactly `"\n".join(install_commands())` on the clipboard.
- Committing the path runs `normalise_python`, then the check off the UI thread.
  Save the path only when the result's code is none of `missing_file`,
  `no_python_in_folder`, `not_python`, `could_not_start`, `timeout`,
  `check_failed`, `wrong_arch`, `wrong_version`, `cancelled`: a bad path never
  replaces a saved one, and one that only lacks packages is saved, because the
  user is about to install them. Committing an empty field clears the setting.
- *Browse…* passes `QFileDialog.Option.DontResolveSymlinks`. It starts in the
  current path's folder, else the home folder. The filter is `Python
  (python.exe)` on Windows and `All files (*)` elsewhere.
- Enter in the path field commits and does not press the primary button.

**Tests:**
- `test_copy_puts_the_exact_commands_on_the_clipboard`. *Mutation:* copy one line.
- `test_a_pasted_folder_is_checked_and_saved_unresolved`: quoted, with a
  symlinked `bin/python`. *Mutation:* `.resolve()`.
- `test_a_bad_path_does_not_replace_a_working_one`: the setting is unchanged and
  the exact fact and hint are shown. *Mutation:* save first.
- `test_a_python_without_the_packages_is_saved`. *Mutation:* save only when ready.
- `test_clearing_the_path_forgets_it`. *Mutation:* ignore an empty field.
- `test_enter_in_the_path_does_not_start_the_download`: press Enter in a path
  that is already checked and unchanged, with the primary button **enabled**
  (`weights_missing`), and spy on its intent. With the button disabled the test
  would pass without the key handling. *Mutation:* remove the
  key handling.
- `test_browse_keeps_symlinks`: the option reaches the stubbed file window.
  *Mutation:* drop it.
- `test_every_code_has_its_hint`: each code of 5.3 against `HINTS`.
  *Mutation:* delete an entry.

### LT15. The dialog: download and test

**Files:** as LT14.

- *Download and test* runs `download_and_test` on a worker thread. Stages set the
  status line, with the elapsed time from the clock (`download`, `test`, then
  `Checking this Python…` for `check`); lines go to the log box.
- While it runs, the path, *Browse…* and the primary button are locked, and
  *Close* reads *Cancel*.
- Cancel, Esc and closing the window all go through `done()`, which **sets the
  cancel event and returns**: waiting there would freeze the window. The worker
  ends the child. A result that arrives after the dialog closed is dropped.
- On success apply `SetupResult.status`. After a failure show the fact and hint
  and run the check again, so the state stays true. A failed self-test on the
  tested versions leaves tracking available.
- The primary button's state and reasons follow 5.5. "A local run is going"
  is the form's `_running` without `_run_progress.remote`: the run that is going, not the
  present choice under *Run on*. The clock runs while the dialog is open and
  refreshes the rule, because the queue can start or end a run meanwhile.
- After success the box on the form becomes available. It is not ticked.

**Tests:**
- `test_download_and_test_shows_each_stage`: the exact sequence of status lines, ending
  with `Local tracking is ready.`
  *Mutation:* ignore `on_stage`.
- `test_cancel_esc_and_close_all_stop_it`: the event is set and no worker is left.
  *Mutation:* remove it from `done()`.
- `test_closing_does_not_wait_for_the_child`: `done()` returns while the patched
  function is still blocked. *Mutation:* join the thread.
- `test_a_failed_test_names_the_linking_and_leaves_tracking_available`.
  *Mutation:* set `not_ready`.
- `test_each_reason_the_button_is_off`: the table of 5.5. *Mutation:* drop a rule.

### LT16. The card and the dialog fit a phone

**Files:** new `tests/test_tracking_local_phone.py`, `tests/_lanes.py`
(`UI_LANE_FILES`, with its reason), and whatever the tests find.

- `test_the_card_fits_a_phone_in_every_state`: the harness of
  `tests/test_zstack_card_phone.py`, with a fact that holds a 200-character path;
  the card is no wider than its viewport. A path has no break points, so insert
  zero-width spaces after `/` and `\` for display only, never in a value.
  *Mutation:* turn word wrap off.
- `test_the_dialog_fits_a_phone`, upright and sideways: the fixtures of
  `tests/test_phone_windows.py`; every button can be reached, *Close* is on
  screen, and the body is no wider than its viewport, with a long result showing.
  *Mutation:* a 500 px minimum width on the path field.
- The card is taller on Local than it was, so also run `scripts/test.sh
  tests/test_every_page_renders.py -m ""` once. It measures every page of every
  dataset together and takes about 87 minutes; run it in the background as
  `CLAUDE.md` §2 describes.

### LT17. End to end through the real runner

**Files:** new `tests/test_track_local_end_to_end.py`, `tests/_track_e2e.py`
(`make_interpreter` gains `delay_s: float = 0.0`, a sleep before linking).

A real `PipelineRunner` runs a small plate locally (`render_plate` and
`make_interpreter` in `tests/_track_e2e.py`, whose interpreter runs the real step
with a stand-in linker). `check_local_tracking` is patched to ready, because the
stand-in has no weights.

- `test_a_local_run_from_the_runner_tracks_its_wells`: `tracks/<well>_record.json`
  has a field with status `tracked`; `execution_options.track_python` is `""`; a
  second run logs nothing about untracked wells. *Mutation:* remove the append in
  LT10.
- `test_stop_during_tracking_leaves_no_step_running`: `delay_s=120`; within 15 s
  of Stop the step's pid is gone. *Mutation:* make Stop signal nothing. Signalling
  only the pipeline would not turn it red: the workers and the step each watch
  their own parent and end by themselves.

Where a tracking environment is available, also set `ALLWELL_TRACK_PYTHON` as the
public-data tests do and run the whole flow once by hand from the Analyze form;
record the result in the row.

### LT18. The manual, ARCHITECTURE.md and the remaining wording

**Files:** `_Docs/Markdowns/README_WellViewer.md`,
`_Docs/Markdowns/ARCHITECTURE.md`, `profiles/full.toml` (its comment), and what
the search finds.

- The manual: how to set local tracking up (the three steps, the commands), that
  it is once per computer, what the card says in each state, that wells already
  analysed are not tracked, that Intel Macs cannot track, that Apple Silicon
  tracks on the CPU, that nanowell runs are not tracked, and that Suspend on
  Windows is a hard stop. Correct the passages that say tracking needs a remote.
- ARCHITECTURE.md, in the sections that cover tracking, the environments, the
  Analyze form and the bundle: the second interpreter, the module map of 5.1, the
  refusals and `on_checked`, `tracking_code/`, and the staged download. Present
  tense, with no version and no "now also".
- Then search the whole tree for `remote host`, `remote run`, `run Bootstrap`,
  `on this host`, `NO_REMOTE`, `NOT_READY_REASON`, `TRACKED_RESUME_NOTE`,
  `_tracked_remote_resume_by_well` and `four methods` near tracking, and correct
  what is no longer true.

The evidence is the docs lane of `scripts/test.sh`, green, and the search result
read line by line.

### LT19. Checked by hand on Windows and on an Apple Silicon Mac

On each, once from source and once from a built app:

1. Follow the dialog's three steps exactly as written. The `conda run` lines have
   never been run on Windows; the last one, with its quotes, is the likeliest to
   need a change. `conda env list` is the fallback, and the field accepts the
   folder it prints.
2. *Download and test* ends with `Local tracking is ready.` Cancel it once half
   way, confirm no `pipeline.tracking` process is left, and run it again.
3. Run a small tracked movie and open its Tracking page.
4. Press Stop during tracking; no `pipeline.tracking` process is left. Kill the
   app during tracking; the same.
5. Run the plate again; the log says how many finished wells are not tracked.
6. Time one well of a real, dense movie and record it here.
7. On the Mac, confirm the built app still passes its signature check after a
   tracked run, and that `tracking_code/` is where `step_code_dir()` looks.
8. In the built Windows app, confirm the readiness check and a tracked run load
   Torch from the tracking environment and no DLL from the app's own folder (LT20,
   item 3); Process Explorer lists the DLLs of `python.exe`.
9. On an Apple Silicon Mac, start the app's Python under Rosetta if one is at hand
   and see whether a universal Python is wrongly refused as `wrong_arch`. This was
   raised by the review from reading alone.

### LT20. Review findings in the services and the pipeline

An independent review of `625a758..762d070` found these. Reproduce each one first,
then fix it with a test seen red without the fix. Each item gets its own sentence
in the row's evidence, and an item that proves to be no defect is recorded as
declined with what was measured.

1. **A complete, read-only weights folder must work.** `--fetch_weights`
   (`pipeline/tracking.py`, the lock taken around the fetch) fails with
   `OSError [Errno 30] … .fetch.lock` where commit `625a758` printed both hashes and
   exited 0; the remote bootstrap runs the same command. Look at what is present
   first and take the lock only when a model has to be fetched, looking again once
   it is held. A folder that is incomplete and cannot be written still fails, with
   a sentence naming the folder. The printed lines of a complete folder stay byte
   for byte what `625a758` printed.
2. **The interpreter's path stays out of the queue's saved file.** A refusal's
   message is stored in `job_queue.json`, and several facts in
   `services/tracking_env.py` contain `{path}`. The refusal of a run says the same
   fact without the path (*the chosen Python* in its place); the card and the
   dialog keep the path, which is where it helps. Test every problem code whose
   fact holds a path, through the queue's saved file.
3. **A frozen Windows app must not lend its DLL folder.** PyInstaller's bootloader
   calls `SetDllDirectoryW(<app folder>)` and child processes inherit it. Around
   the start of the other Python, in both the check (`_stream`) and the step
   (`_run_step`), call `kernel32.SetDllDirectoryW(None)` and put the app's folder
   back afterwards, whatever happens, under one lock shared by all callers. One
   helper in `util/foreign_python.py`, a no-op unless frozen and on Windows; tested
   on a stand-in `kernel32`, for the order of the calls, a start that raises, and
   two threads.
4. **A run stopped during the check ends as stopped.** The runner logs `[stopped]`
   but sends no `stopped` event, so the dashboard keeps *Checking local tracking…*.
   Send the event the other stops send, here and in the same shape just above it,
   for a stop while the input is being resolved.
5. **The check ends with the app.** `pipeline/tracking_check.py` never watches its
   launcher as the step does (`exit_with_launcher`), so an import that hangs stays
   for good once the app has gone. Give the check the launcher's process id and the
   same watch. Its output protocol does not change.
6. **A truncated model is not ready.** `check_local_tracking` answers from the
   files' existence. Compare each file with the size, or whatever the staged fetch
   records, that says it is whole, without loading it or hashing it; a model that
   does not match is not present, so the existing *Download and test* path repairs
   it. If nothing recorded says how large a file should be, record it at the fetch,
   and a folder without such a record is taken as it is today.
7. **A run is refused before its input is worked on.** The runner's check comes
   after input resolution, which can group a whole folder of loose TIFs into zips.
   Move the check ahead of it if nothing it needs comes from that work; if something
   does, leave the order and write down here what it is. A run that has nothing to
   do must not become a refused one: check what happens today and keep it.
8. **Waiting for another download is said.** A fetch that has to wait for the lock
   prints one line saying that another download is going, then waits.

Declined by the coordinator: checking once for several queued jobs. The Python can
change between jobs, and four seconds a job is small beside a tracked run.

### LT21. Review findings in the dialog, the card and the form

The same rules as LT20.

1. **Closing during a check keeps the path.** The path is saved when its check
   answers, so *Close* during the check, or a *Close* that itself commits typed
   text, loses it without a word. When the dialog ends while a path that passed
   `static_problem` is still being checked, save it; `changed` is then true and the
   form's own check says what is wrong with it. *Cancel* during a download changes
   nothing about this.
2. **A pasted path is noticed.** The field commits only on Enter or on leaving it,
   so after a paste the dialog still says *Choose the Python in step 2.* When the
   text has been still for 600 ms and names something that passes `static_problem`,
   commit it. When it does not, commit nothing, so that no error appears while
   somebody types, and let the status line read `Press Enter to check this Python.`
   Enter and leaving the field behave as they do now. A commit of this kind must
   not move the cursor or change the text under it.
3. **The card follows what the dialog found.** When a check in the dialog finds that
   the path already saved cannot be used, whatever the code and static problems
   included, `changed` is true and the form checks again.
4. **The card follows a refused run.** When the runner refuses a run because of the
   local tracking check, the form checks this computer again, so that *Track cells*
   does not say *Ready on this computer* beside a refusal that sends the person
   there.
5. **A build without the Tracking feature gives advice it can take.** A queued or
   resumed tracked job there is refused with a sentence naming *Track cells*, which
   that build does not have. It says `This build of All-Well cannot track cells on
   this computer. Choose a remote host.` instead.

---

## 7. What has not been verified

- Everything about Windows, macOS and frozen builds. The design for them comes
  from documentation and from stand-ins run on Linux.
- Speed and memory at realistic cell numbers. The only local runs had 4 cells
  over 4 timepoints.
- Tracking on a local NVIDIA card.
- An interrupted download across two disks. A truncated `model.pt` made by hand
  was confirmed to be accepted as complete and to fail when loaded.
- A *Suspend* pressed while the readiness check is running ends the run before anything
  is launched, and the dashboard keeps its last headline (*Checking local tracking…*).
  The same holds for a Suspend while the input is being resolved, which predates this
  work. The existing suspended event would also write a record offering to resume a run
  that never started, so closing this needs an event and a sentence of its own.

## 8. Decisions the user has made

The user was asked these four questions and confirmed each answer, which is what
the rows are written for.

| Question | Answer |
|---|---|
| Local tracking is not ready when Run is pressed | Refuse the run and say why. The alternative measures the wells without tracks, which then need *Redo it*. |
| A button that downloads the models and tests them | Included. The user still installs the environment by hand. |
| Must the self-test pass before tracking is offered? | Only when the installed versions differ from the tested ones. |
| Track wells that are already analysed, without segmenting them again | Not included. It is feasible locally and would be a separate piece of work. |
