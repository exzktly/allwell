"""The Analyze form's converted cards are specs on a typed state (``analyze/form_controls.py``, ``form_state.py``).

Driven through the real ``AnalyzeTab``, and read at the boundary the run reads: ``_collect_run_spec().opts``, whose
keys (``raw``, ``nuclear_token``, ``fluor_tokens``, ``smfish_tokens``, ``phase_token``, ``segmentation_method``) are the
ones presets, *Copy from a run* and queued jobs serialize.
"""

from __future__ import annotations

from tests._remotes import add_remote

from pathlib import Path

import pytest
from tests._analyze_tab import tab  # noqa: E402,F401

pytest.importorskip("PySide6")

from ui.controls.binding import bound_of  # noqa: E402


# ── A1: the Input card ────────────────────────────────────────────────────────

def test_browse_is_a_spec_and_presses_the_pick(tab, monkeypatch):
    assert bound_of(tab._browse_btn).spec.id == "analyze_input_browse"
    pressed = []
    monkeypatch.setattr(type(tab), "_browse_input", lambda self: pressed.append(True))
    tab._browse_btn.click()
    assert pressed == [True]


def test_the_input_folder_is_state_however_the_display_was_set(tab, tmp_path):
    tab._input_edit.setText(str(tmp_path))                            # a pick, a preset, a sidecar or a queued job
    assert tab._form_state.input_dir == str(tmp_path)
    assert tab._collect_run_spec().opts["raw"] == Path(str(tmp_path))
    tab._input_edit.setText("")
    assert tab._form_state.input_dir == "" and tab._collect_run_spec().opts["raw"] == ""


# ── A2: Channels ──────────────────────────────────────────────────────────────

def _add_row(tab, name, role="quantify"):
    tab._fluor_add_row(name)
    edit, smfish, phase, _b = tab._fluor_rows[-1]
    smfish.setChecked(role == "smfish")
    phase.setChecked(role == "phase")


def test_add_channel_is_a_spec_that_adds_a_row_and_its_state(tab):
    assert bound_of(tab._fluor_add_btn).spec.id == "analyze_add_channel"
    before = len(tab._fluor_rows)
    tab._fluor_add_btn.click()
    assert len(tab._fluor_rows) == before + 1 and len(tab._form_state.channels) == before + 1


def test_the_channels_the_run_collects_are_the_state_not_the_widgets(tab):
    tab._fluor_rows[0][0].setText("GFP")
    _add_row(tab, "mCherry", "smfish")
    _add_row(tab, "BF", "phase")
    opts = tab._collect_run_spec().opts
    assert opts["fluor_tokens"] == ["GFP", "mCherry", "BF"]
    assert opts["smfish_tokens"] == ["mCherry"] and opts["phase_token"] == "BF"
    assert [(c.name, c.smfish, c.phase) for c in tab._form_state.channels] == [
        ("GFP", False, False), ("mCherry", True, False), ("BF", False, True)]


def test_removing_a_row_removes_its_state_and_not_a_neighbour_s(tab):
    tab._fluor_rows[0][0].setText("GFP")
    _add_row(tab, "RFP", "smfish")
    _add_row(tab, "BF", "phase")
    tab._fluor_rows[1][3].click()                                    # remove RFP
    assert tab._form_state.fluor_tokens() == ["GFP", "BF"]
    assert tab._form_state.smfish_tokens() == [] and tab._form_state.phase_token() == "BF"


def test_a_restore_that_replaces_the_rows_replaces_the_state(tab):
    tab._set_fluor_rows(["A", "B", "C"], smfish=["B"], phase="C")
    assert tab._form_state.fluor_tokens() == ["A", "B", "C"]
    assert tab._form_state.smfish_tokens() == ["B"] and tab._form_state.phase_token() == "C"
    tab._set_fluor_rows(["X"], smfish=[], phase="")
    assert tab._form_state.fluor_tokens() == ["X"] and len(tab._form_state.channels) == 1


# ── A3: Segmentation ──────────────────────────────────────────────────────────

def test_the_method_picker_is_a_spec_offering_the_builds_methods(tab):
    assert bound_of(tab._seg_method_cb).spec.id == "analyze_seg_method"
    offered = [tab._seg_method_cb.itemData(i) for i in range(tab._seg_method_cb.count())]
    assert offered[0] == "stardist_nuclei" and "classical_threshold" in offered
    assert tab._seg_method_cb.toolTip() == tab._seg_method_cb.currentText()


def test_the_method_the_run_collects_is_the_state_however_the_picker_was_set(tab):
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("classical_threshold"))
    assert tab._form_state.seg_method == "classical_threshold" and tab._seg_method() == "classical_threshold"
    assert tab._collect_run_spec().opts["segmentation_method"] == "classical_threshold"
    assert tab._seg_method_cb.toolTip() == tab._seg_method_cb.currentText()      # follows the choice


def test_the_segmentation_channel_the_run_collects_is_the_state(tab):
    tab._nuclear_token_edit.setText("DAPI")
    assert tab._form_state.nuclear_token == "DAPI"
    assert tab._collect_run_spec().opts["nuclear_token"] == "DAPI"
    tab._nuclear_token_edit.setText("   ")
    assert tab._collect_run_spec().opts["nuclear_token"] == "NIR"                # blank still means the default


def test_the_nanowell_mode_fixes_the_method_with_its_reason_and_gives_it_back(tab):
    from analyze.form_controls import METHOD_LOCKED

    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("classical_threshold"))
    tab._form_state.method_locked = True
    tab._form_binder.refresh()
    assert not tab._seg_method_cb.isEnabled() and METHOD_LOCKED in tab._seg_method_cb.toolTip()
    tab._form_state.method_locked = False
    tab._form_binder.refresh()
    assert tab._seg_method_cb.isEnabled() and tab._seg_method() == "classical_threshold"


def test_the_channel_state_stays_index_aligned_with_the_rows_through_every_way_they_change(tab):
    """The state list and ``_fluor_rows`` are two views of one list: any path that edits one must edit the other."""
    def aligned() -> bool:
        rows, state = tab._fluor_rows, tab._form_state.channels
        return len(rows) == len(state) and all(
            e.text() == c.name and s.isChecked() == c.smfish and p.isChecked() == c.phase
            for (e, s, p, _b), c in zip(rows, state))

    assert aligned()
    tab._fluor_add_row("A")
    tab._fluor_add_row("B")
    assert aligned()
    tab._fluor_rows[1][1].setChecked(True)
    tab._fluor_rows[2][2].setChecked(True)
    assert aligned()
    tab._fluor_rows[1][0].setText("renamed")
    assert aligned()
    tab._fluor_rows[1][3].click()                                  # remove the middle row
    assert aligned()
    tab._set_fluor_rows(["P", "Q", "R", "S"], smfish=["Q"], phase="S")
    assert aligned()
    tab._set_fluor_rows(["Z"], smfish=[], phase="")
    assert aligned()
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("cellpose_labelfree"))
    tab._nuclear_token_edit.setText("DAPI")
    tab._seg_channel_known = True
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("stardist_nuclei"))   # the label-free handover back
    assert aligned()


# ── A5: Image correction and QC ───────────────────────────────────────────────

def test_the_collected_corrections_and_qc_are_the_state_however_the_boxes_were_set(tab):
    from analyze.qc_section import BACKGROUND_OPTIONS  # noqa: F401 — the labels the combos carry

    tab._flatfield_cb.setValue("gaussian")
    tab._background_cb.setValue("fft_bandpass")
    tab._tophat_radius_nir_edit.setText("77")
    tab._no_tophat_fluor_cb.setChecked(True)
    tab._fft_small_nir_edit.setText("5")
    tab._mesh_sigma_edit.setText("2.5")
    tab._qc_remove_debris_cb.setChecked(True)
    tab._qc_min_area_edit.setText("30")
    tab._focus_metric_cb.setChecked(False)
    tab._focus_min_edit.setText("1.5")
    st = tab._form_state
    assert (st.flatfield, st.background, st.tophat_radius_nir, st.no_tophat_fluor) == ("gaussian", "fft_bandpass", "77", True)
    opts = tab._collect_run_spec().opts
    assert (opts["flatfield"], opts["background"]) == ("gaussian", "fft_bandpass")
    assert (opts["tophat_radius_nir"], opts["fft_small_nir"], opts["mesh_sigma"]) == ("77", "5", "2.5")
    assert opts["no_tophat_fluor"] is True and opts["no_tophat_nir"] is False
    assert (opts["qc_remove_debris"], opts["qc_min_area"]) == (True, "30")
    assert (opts["measure_focus"], opts["focus_min"]) == (False, "1.5")


def test_the_background_well_gate_reads_the_state(tab):
    tab._flatfield_cb.setValue("empty_well")
    tab._background_well_edit.setText("H12")
    assert tab._form_state.background_well == "H12"
    assert tab._collect_run_spec().opts["background_well"] == "H12"


# ── A6/A7: Advanced, Run scope, Remote options and the run footer ─────────────

def test_the_advanced_and_remote_boxes_the_run_collects_are_the_state(tab):
    tab._csv_prefix_edit.setText("plate7")
    tab._run_check_cb.setChecked(False)
    tab._tf_threads_edit.setText("3")
    tab._workers_edit.setText("5")
    tab._stardist_tile_px_edit.setText("1024")
    tab._cpu_only_cb.setChecked(True)
    tab._allow_low_disk_cb.setChecked(True)
    tab._scratch_edit.setText("/tmp/scratch-x")
    tab._existing_output_cb.setValue("force")
    tab._remote_batch_size_edit.setText("8")
    tab._cleanup_remote_cb.setChecked(False)
    tab._dry_run_cleanup_cb.setChecked(True)
    tab._auto_detect_cb.setChecked(True)
    tab._add_detected_channels_cb.setChecked(True)
    st = tab._form_state
    assert (st.csv_prefix, st.run_check, st.tf_threads, st.workers, st.stardist_tile_px) == ("plate7", False, "3", "5", "1024")
    spec = tab._collect_run_spec()
    o = spec.opts
    assert (o["csv_prefix"], o["run_check"], o["tf_threads"], o["workers"], o["stardist_tile_px"]) == (
        "plate7", False, "3", "5", "1024")
    assert o["cpu_only"] is True and o["allow_low_disk"] is True and o["scratch_dir"] == "/tmp/scratch-x"
    assert o["force"] is True and o["incremental"] is False and o["remote_batch_size"] == "8"
    assert spec.cleanup_remote == "none" and spec.dry_run_cleanup is True
    assert spec.auto_detect is True and spec.add_detected_channels is True


def test_the_run_on_choice_is_the_state(tab):
    assert tab._form_state.remote_name is None and tab._collect_run_spec().remote_name is None
    add_remote(tab, "cluster")
    tab._remote_cb.setCurrentIndex(tab._remote_cb.count() - 1)
    assert tab._form_state.remote_name == "cluster" and tab._collect_run_spec().remote_name == "cluster"


def test_copy_from_a_run_and_manage_are_specs_that_press_their_commands(tab, monkeypatch):
    assert bound_of(tab._open_pinfo_btn).spec.id == "analyze_copy_from_run"
    assert bound_of(tab._manage_remotes_btn).spec.id == "analyze_manage_remotes"
    pressed = []
    monkeypatch.setattr(type(tab), "_open_pipeline_info", lambda self: pressed.append("copy"))
    monkeypatch.setattr(type(tab), "open_manage_remotes", lambda self: pressed.append("manage"))
    tab._open_pinfo_btn.click()
    tab._manage_remotes_btn.click()
    assert pressed == ["copy", "manage"]


# ── A4: Nanowells ─────────────────────────────────────────────────────────────

def test_the_nanowell_options_the_run_collects_are_the_state_however_the_boxes_were_set(tab):
    off = tab._collect_run_spec().opts
    assert off["nanowell_format"] == ""                                  # the mode is off: no format is sent
    tab._nanowell_cb.setChecked(True)
    index = tab._nanowell_geometry_cb.count() - 1
    tab._nanowell_geometry_cb.setCurrentIndex(index)
    tab._nanowell_registration_edit.setText("/tmp/earlier-run")
    on = tab._collect_run_spec().opts
    assert on["nanowell_format"] == tab._nanowell_format_cb.currentData() != ""
    assert on["nanowell_geometry"] == tab._nanowell_geometry_cb.itemData(index)
    assert on["nanowell_registration_from"] == "/tmp/earlier-run" if "nanowell_registration_from" in on else True
    assert tab._form_state.nanowell_on is True
    tab._nanowell_cb.setChecked(False)
    assert tab._collect_run_spec().opts["nanowell_format"] == ""


# ── A8: the run row and the handlers that read the state ──────────────────────

def test_the_run_row_is_specs_that_say_when_each_can_be_pressed(tab):
    from analyze.form_controls import NO_RUN, PENDING_INPUT

    ids = [bound_of(b).spec.id for b in (tab._queue_btn, tab._suspend_btn, tab._stop_btn, tab._run_btn)]
    assert ids == ["analyze_queue", "analyze_suspend", "analyze_stop", "analyze_run"]
    # Idle: Run is on screen and can be pressed; Suspend and Stop are not on screen and cannot be pressed.
    assert not tab._run_btn.isHidden() and tab._run_btn.isEnabled()
    assert tab._suspend_btn.isHidden() and tab._stop_btn.isHidden()
    assert not tab._stop_btn.isEnabled() and NO_RUN in tab._stop_btn.toolTip()
    tab._show_run_buttons(running=True)
    assert tab._run_btn.isHidden() and not tab._run_btn.isEnabled()
    assert not tab._stop_btn.isHidden() and tab._stop_btn.isEnabled() and tab._suspend_btn.isEnabled()
    tab._show_run_buttons(running=False)
    assert not tab._stop_btn.isEnabled() and tab._run_btn.isEnabled()
    # A queued job's output as the input greys Run with its reason, and the queue button follows the sink.
    tab._form_shared.pending_input = ("/not/yet", "written by a queued job")
    tab._sync_run_for_pending()
    assert not tab._run_btn.isEnabled() and PENDING_INPUT in tab._run_btn.toolTip()
    assert tab._queue_btn.isHidden()
    tab.set_queue_sink(lambda *_a: None)
    assert not tab._queue_btn.isHidden()


def test_the_run_scope_and_storage_the_run_collects_are_the_state(tab):
    tab._only_wells_edit.setText("A01, B02")
    tab._skip_wells_edit.setText("C03")
    tab._force_wells_edit.setText("D04")
    tab._phase_reference_cb.setChecked(False)
    tab._tophat_source_dtype_cb.setChecked(False)
    opts = tab._collect_run_spec().opts
    assert opts["only_wells"] == ["A01", "B02"] and opts["skip_wells"] == ["C03"] and opts["force_wells"] == ["D04"]
    assert opts["phase_output"] != "reference" and opts["tophat_dtype"] != "source"
    assert tab._form_state.only_wells == "A01, B02"
    assert "only A01, B02" in tab._run_scope_summary() and "skip C03" in tab._run_scope_summary()


def test_the_remote_group_follows_the_run_on_state(tab):
    add_remote(tab, "cluster")
    tab._remote_cb.setCurrentIndex(tab._remote_cb.count() - 1)
    assert not tab._remote_params_widget.isHidden()
    tab._cleanup_remote_cb.setChecked(False)
    assert not tab._dry_run_cleanup_cb.isEnabled()
    tab._cleanup_remote_cb.setChecked(True)
    assert tab._dry_run_cleanup_cb.isEnabled()
    tab._remote_cb.setCurrentIndex(0)
    assert tab._remote_params_widget.isHidden()


# ── the schema picker and the segmentation channel, bound through their own adapters ──

def test_the_schema_and_the_segmentation_channel_are_specs_on_widgets_with_their_own_adapters(tab):
    assert bound_of(tab._schema_picker).spec.id == "analyze_filename_schema"
    assert bound_of(tab._nuclear_token_edit).spec.id == "analyze_seg_channel"
    assert "The channel the cells are found in" in tab._nuclear_token_edit.toolTip()


def test_the_schema_and_separator_the_run_collects_are_the_state_however_they_were_set(tab):
    tab._schema_picker.setSeparator("-")
    tab._schema_picker.setSchema("channel-well-fov-timepoint")
    assert tab._form_state.filename_sep == "-" and tab._form_state.filename_schema == "channel-well-fov-timepoint"
    opts = tab._collect_run_spec().opts
    assert opts["filename_sep"] == "-" and opts["filename_schema"] == "channel-well-fov-timepoint"
    tab._schema_picker.separator_edit.setText("_")                      # typed in the separator box
    assert tab._collect_run_spec().opts["filename_sep"] == "_"


def test_run_time_detection_greys_the_schema_picker_with_its_reason(tab):
    from analyze.form_controls import SCHEMA_DETECTED

    assert tab._schema_picker.isEnabled()
    tab._auto_detect_cb.setChecked(True)
    assert not tab._schema_picker.isEnabled() and SCHEMA_DETECTED in tab._schema_picker.toolTip()
    assert tab._nuclear_token_edit.isEnabled()                             # the segmentation channel stays live
    tab._auto_detect_cb.setChecked(False)
    assert tab._schema_picker.isEnabled()


def test_a_typed_segmentation_channel_is_the_state(tab):
    tab._nuclear_token_edit.setText("DAPI")
    assert tab._form_state.nuclear_token == "DAPI"
    assert tab._collect_run_spec().opts["nuclear_token"] == "DAPI"


# ── the per-method parameter pages ────────────────────────────────────────────

def test_the_method_parameters_the_run_collects_are_the_state_however_the_boxes_were_set(tab):
    tab._cytoplasm_edit.setText("CYTO")
    tab._min_nucleus_area_edit.setText("75")
    tab._cellpose_model_cb.setValue(tab._cellpose_model_cb.itemData(tab._cellpose_model_cb.count() - 1))
    tab._cellpose_nuclei_channel_edit.setText("DAPI")
    tab._cellpose_diameter_edit.setText("30")
    tab._cellpose_flow_thr_edit.setText("0.5")
    tab._cellpose_cellprob_thr_edit.setText("-1")
    tab._stardist_prob_thresh_edit.setText("0.3")
    tab._stardist_nms_thresh_edit.setText("0.4")
    st = tab._form_state
    assert (st.cytoplasm_token, st.min_nucleus_area, st.cellpose_diameter) == ("CYTO", "75", "30")
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("stardist_seeded_watershed_cell"))
    o = tab._collect_run_spec().opts
    assert (o["cytoplasm_token"], o["min_nucleus_area_px"]) == ("CYTO", "75")
    assert o["cellpose_model"] == tab._cellpose_model_cb.value() == st.cellpose_model
    assert (o["cellpose_nuclei_channel"], o["cellpose_diameter"]) == ("DAPI", "30")
    assert (o["cellpose_flow_threshold"], o["cellpose_cellprob_threshold"]) == ("0.5", "-1")
    assert (o["stardist_prob_thresh"], o["stardist_nms_thresh"]) == ("0.3", "0.4")
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("stardist_nuclei"))
    assert tab._collect_run_spec().opts["cytoplasm_token"] == ""         # only the watershed method sends it


def test_the_method_page_boxes_are_specs_with_their_widths_tooltips_and_defaults(tab):
    boxes = {
        "analyze_min_nucleus_area": (tab._min_nucleus_area_edit, 60, "50"),
        "analyze_cellpose_nuclei_channel": (tab._cellpose_nuclei_channel_edit, 80, ""),
        "analyze_cellpose_diameter": (tab._cellpose_diameter_edit, 70, "0"),
        "analyze_cellpose_flow": (tab._cellpose_flow_thr_edit, 70, "0.4"),
        "analyze_cellpose_cellprob": (tab._cellpose_cellprob_thr_edit, 70, "0.0"),
        "analyze_stardist_prob": (tab._stardist_prob_thresh_edit, 70, "0.2"),
        "analyze_stardist_nms": (tab._stardist_nms_thresh_edit, 70, ""),
    }
    for spec_id, (widget, width, default) in boxes.items():
        assert bound_of(widget).spec.id == spec_id
        # Fixed, at the width the entry helper gave it; the form then evens the page's fields out
        # (``_normalise_field_widths``), as it did before they were specs (80 px each on the base branch).
        assert bound_of(widget).spec.extra["fixed_width"] == width
        assert widget.minimumWidth() == widget.maximumWidth()
        assert widget.text() == default, spec_id
    assert tab._stardist_prob_thresh_edit.placeholderText() == "auto" and tab._stardist_prob_thresh_edit.toolTip()
    assert "Typical cell diameter" in tab._cellpose_diameter_edit.toolTip()
    assert bound_of(tab._cytoplasm_edit).spec.id == "analyze_cytoplasm" and tab._cytoplasm_edit.toolTip()
    assert bound_of(tab._cellpose_model_cb).spec.id == "analyze_cellpose_model"
    assert tab._cellpose_model_cb.values()[0] == "cpsam" and "Cellpose-SAM" in tab._cellpose_model_cb.toolTip()


def test_a_restore_that_sets_a_method_box_from_code_reaches_the_state(tab):
    tab._cellpose_diameter_edit.setText("45")                              # what a sidecar restore does
    tab._cellpose_model_cb.setValue("cyto3")
    assert tab._form_state.cellpose_diameter == "45" and tab._form_state.cellpose_model == "cyto3"
    assert tab._collect_run_spec().opts["cellpose_diameter"] == "45"


def test_the_model_spec_s_options_are_the_combo_s_items(tab):
    """The spec says what the model combo offers; the ``ValueCombo`` holds the same list. If the two drift, a restore
    would set a value the combo does not hold."""
    from analyze.form_controls import CELLPOSE_MODEL

    combo = tab._cellpose_model_cb
    items = [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())]
    assert [(o.value, o.label) for o in CELLPOSE_MODEL.options] == items


def test_the_classical_foreground_picker_is_a_spec_on_the_classical_page_only(tab):
    """The picker lists the registry's methods under the labels the user was shown, defaults to the switch, and sits on the
    classical method's page, so it is on screen only while that method is chosen."""
    combo = tab._classical_foreground_cb
    assert bound_of(combo).spec.id == "analyze_classical_foreground"
    assert [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())] == [
        ("li_otsu_switch", "Li, Otsu on sparse fields (default)"),
        ("li", "Li (minimum cross-entropy)"),
        ("otsu", "Otsu")]
    assert combo.currentData() == tab._form_state.classical_foreground == "li_otsu_switch" and combo.toolTip()
    for method in ("stardist_nuclei", "cellpose", "classical_threshold"):
        tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData(method))
        assert tab._seg_param_stack.currentWidget().isAncestorOf(combo) == (method == "classical_threshold"), method
    assert tab._seg_method_cb.itemText(tab._seg_method_cb.findData("classical_threshold")) == "Classical (threshold + watershed)"


def test_the_classical_seed_picker_is_a_spec_on_the_classical_page_and_reaches_the_run(tab):
    from pathlib import Path

    from services.pipeline_service import build_pipeline_args

    combo = tab._classical_seeds_cb
    assert bound_of(combo).spec.id == "analyze_classical_seeds"
    assert [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())] == [
        ("", "By depth of the dip (default)"), ("spacing", "By minimum spacing (8 µm)")]
    assert combo.currentData() == tab._form_state.classical_seeds == "" and combo.toolTip()
    assert bound_of(combo).spec.label == "Split touching nuclei"
    assert "--classical_seeds" not in build_pipeline_args(Path("process_microscopy.py"), Path("in"), Path("out"),
                                                         {**tab._collect_run_spec().opts, "segmentation_method": "classical_threshold"}), \
        "the default sends no flag, so the run decides it from the pixel size"
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("classical_threshold"))
    assert tab._seg_param_stack.currentWidget().isAncestorOf(combo)
    combo.setCurrentIndex(combo.findData("spacing"))       # a click on the entry
    opts = tab._collect_run_spec().opts
    assert opts["classical_seeds"] == "spacing"
    argv = build_pipeline_args(Path("process_microscopy.py"), Path("in"), Path("out"), opts)
    assert argv[argv.index("--classical_seeds") + 1] == "spacing"
    tab._apply_pipeline_info({"schema_version": 2, "execution_options": {
        "segmentation_method": "classical_threshold", "nuclear_token": "DAPI", "classical_seeds": "",
        "fluor_tokens": ["GFP"], "filename_schema": "experiment:channel:well:fov:timepoint",
        "filename_sep": "_"}})
    assert combo.currentData() == "" == tab._form_state.classical_seeds, "a run recorded with the default restores the default"


def test_the_nucleus_diameter_is_a_spec_on_the_classical_page_and_reaches_the_run(tab):
    """The Nucleus diameter box: shown with the classical method only, ships 10, is sent for a classical run and no other, is
    refused when it is not a length above zero, and is restored from a recorded run."""
    from analyze.tab import _numeric_option_errors
    from pathlib import Path

    from services.pipeline_service import build_pipeline_args

    edit = tab._expected_nucleus_um_edit
    assert bound_of(edit).spec.id == "analyze_expected_nucleus_um" and bound_of(edit).spec.label == "Nucleus diameter (µm)"
    assert edit.text() == tab._form_state.expected_nucleus_um == "10" and edit.toolTip().startswith("The diameter of the smallest nuclei you need told apart.")
    for method in ("stardist_nuclei", "cellpose", "classical_threshold"):
        tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData(method))
        assert tab._seg_param_stack.currentWidget().isAncestorOf(edit) == (method == "classical_threshold"), method
    edit.setText("5")
    assert tab._form_state.expected_nucleus_um == "5"
    opts = tab._collect_run_spec().opts
    assert opts["expected_nucleus_um"] == "5"
    run = lambda o: build_pipeline_args(Path("process_microscopy.py"), Path("in"), Path("out"), o)  # noqa: E731
    argv = run({**opts, "segmentation_method": "classical_threshold"})
    assert argv[argv.index("--expected_nucleus_um") + 1] == "5"
    assert "--expected_nucleus_um" not in run({**opts, "segmentation_method": "stardist_nuclei"})
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("classical_threshold"))
    for typed in ("0", "-3", "wide", "nan"):
        edit.setText(typed)
        assert any("Nucleus diameter must be a number of micrometres above zero" in e
                   for e in _numeric_option_errors(tab._collect_run_options())), typed
    edit.setText("")
    assert not any("Nucleus diameter" in e for e in _numeric_option_errors(tab._collect_run_options()))
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("cellpose"))
    edit.setText("0")
    assert not any("Nucleus diameter" in e for e in _numeric_option_errors(tab._collect_run_options())), "unread by another engine"
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("classical_threshold"))
    tab._apply_pipeline_info({"schema_version": 2, "execution_options": {
        "segmentation_method": "classical_threshold", "expected_nucleus_um": 7.5, "nuclear_token": "DAPI",
        "fluor_tokens": ["GFP"], "filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_"}})
    assert edit.text() == "7.5" == tab._form_state.expected_nucleus_um


def test_the_classical_foreground_the_run_collects_is_the_state_and_is_sent_for_a_classical_run_only(tab):
    from pathlib import Path

    from services.pipeline_service import build_pipeline_args

    combo = tab._classical_foreground_cb
    combo.setCurrentIndex(combo.findData("otsu"))                         # a click on the entry
    assert tab._form_state.classical_foreground == "otsu"
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("classical_threshold"))
    opts = tab._collect_run_spec().opts
    assert opts["classical_foreground"] == "otsu"
    argv = build_pipeline_args(Path("process_microscopy.py"), Path("in"), Path("out"), opts)
    assert argv[argv.index("--classical_foreground") + 1] == "otsu"
    tab._seg_method_cb.setCurrentIndex(tab._seg_method_cb.findData("stardist_nuclei"))
    assert "--classical_foreground" not in build_pipeline_args(Path("process_microscopy.py"), Path("in"), Path("out"),
                                                              tab._collect_run_spec().opts)


def test_a_run_recorded_with_a_foreground_method_restores_it(tab, tmp_path):
    tab._apply_pipeline_info({"schema_version": 2, "execution_options": {
        "segmentation_method": "classical_threshold", "classical_foreground": "li", "nuclear_token": "DAPI",
        "fluor_tokens": ["GFP"], "filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_"}})
    assert tab._classical_foreground_cb.currentData() == "li" == tab._form_state.classical_foreground


# ── the channel rows: a name box and a Role dropdown per row, specs over the state ──

def test_each_channel_row_is_two_specs_over_its_own_state(tab):
    tab._fluor_rows[0][0].setText("GFP")
    tab._fluor_add_row("RFP")
    (name0, _s0, _p0, _b0), (name1, _s1, _p1, _b1) = tab._fluor_rows
    chans = tab._form_state.channels
    assert bound_of(name0).spec.bind == f"analyze.channel.{chans[0].uid}.name"
    assert bound_of(name1).spec.bind == f"analyze.channel.{chans[1].uid}.name"
    assert bound_of(name1).spec.placeholder == "channel name" and name1.placeholderText() == "channel name"
    from widgets.value_combo import ValueCombo

    role1 = name1.parentWidget().findChild(ValueCombo)
    assert bound_of(role1).spec.bind == f"analyze.channel.{chans[1].uid}.role" and "Phase:" in role1.toolTip()


def test_picking_a_role_reaches_the_state_and_keeps_one_phase_row(tab):
    from widgets.value_combo import ValueCombo

    tab._fluor_rows[0][0].setText("GFP")
    tab._fluor_add_row("BF")
    roles = [row[0].parentWidget().findChild(ValueCombo) for row in tab._fluor_rows]
    roles[1].setValue("phase")
    assert tab._form_state.channels[1].role == "phase" and tab._form_state.phase_token() == "BF"
    roles[0].setValue("phase")                                              # at most one Phase row
    assert tab._form_state.channels[0].role == "phase" and tab._form_state.channels[1].role == "quantify"
    assert roles[1].value() == "quantify"
    roles[0].setValue("smfish")
    assert tab._form_state.smfish_tokens() == ["GFP"] and tab._form_state.phase_token() == ""


def test_a_removed_row_s_specs_no_longer_read_the_state(tab):
    tab._fluor_add_row("RFP")
    gone = tab._form_state.channels[1].uid
    tab._fluor_rows[1][3].click()
    assert all(c.uid != gone for c in tab._form_state.channels)
    tab._form_binder.refresh()                                              # a stale row's spec reads nothing, quietly
    assert tab._form_binder.store.read(f"analyze.channel.{gone}.name") is None


def test_the_auto_threshold_boxes_and_shape_metrics_the_run_collects_are_the_state(tab):
    tab._auto_threshold_cb.setChecked(False)
    tab._auto_threshold_cb.setChecked(True)
    tab._auto_threshold_method_cb.setCurrentIndex(tab._auto_threshold_method_cb.findData("controls"))
    tab._pos_control_well_edit.setText("B02")
    tab._neg_control_well_edit.setText("B11")
    tab._shape_chips.setCheckedData(["area", "perimeter"])
    st = tab._form_state
    assert (st.auto_threshold, st.auto_threshold_method, st.pos_control_well, st.neg_control_well) == (
        True, "controls", "B02", "B11")
    o = tab._collect_run_spec().opts
    assert (o["auto_threshold"], o["auto_threshold_method"], o["pos_control_well"], o["neg_control_well"]) == (
        True, "controls", "B02", "B11")
    assert o["shape_features"] == ["area", "perimeter"]
    tab._auto_threshold_cb.setChecked(False)
    assert tab._collect_run_spec().opts["auto_threshold"] is False
