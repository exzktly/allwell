"""The Analyze form's Advanced, Run scope, Auto-threshold and run-time detection boxes are specs (tracker A6).

Driven through the real ``AnalyzeTab``, read at the boundary the run reads (``_collect_run_spec()``) and in both
directions: a box set from code reaches the state through its change signal, and a state written through the binder
reaches the box.
"""

from __future__ import annotations

from tests._remotes import add_remote

import pytest

pytest.importorskip("PySide6")

from analyze import advanced_controls as adv  # noqa: E402
from ui.controls.binding import bound_of  # noqa: E402


@pytest.fixture
def tab(qtbot, monkeypatch):
    import analyze.run_footer
    from analyze.tab import AnalyzeTab

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    t = AnalyzeTab(parent=None)
    qtbot.addWidget(t)
    return t


def _boxes(tab):
    return [
        (tab._csv_prefix_edit, adv.CSV_PREFIX), (tab._run_check_cb, adv.RUN_CHECK),
        (tab._phase_reference_cb, adv.PHASE_REFERENCE), (tab._tophat_source_dtype_cb, adv.TOPHAT_SOURCE_DTYPE),
        (tab._tf_threads_edit, adv.TF_THREADS), (tab._workers_edit, adv.WORKERS),
        (tab._stardist_tile_px_edit, adv.STARDIST_TILE_PX), (tab._cpu_only_cb, adv.CPU_ONLY),
        (tab._allow_low_disk_cb, adv.ALLOW_LOW_DISK), (tab._scratch_browse_btn, adv.SCRATCH_BROWSE),
        (tab._existing_output_cb, adv.EXISTING_OUTPUT), (tab._only_wells_edit, adv.ONLY_WELLS),
        (tab._skip_wells_edit, adv.SKIP_WELLS), (tab._force_wells_edit, adv.FORCE_WELLS),
        (tab._auto_threshold_cb, adv.AUTO_THRESHOLD), (tab._auto_threshold_method_cb, adv.AUTO_THRESHOLD_METHOD),
        (tab._pos_control_well_edit, adv.POS_CONTROL_WELL), (tab._neg_control_well_edit, adv.NEG_CONTROL_WELL),
        (tab._auto_detect_cb, adv.AUTO_DETECT), (tab._add_detected_channels_cb, adv.ADD_DETECTED_CHANNELS),
        (tab._remote_batch_size_edit, adv.BATCH_SIZE), (tab._remote_upload_ahead_cb, adv.UPLOAD_AHEAD),
        (tab._cleanup_remote_cb, adv.CLEANUP_REMOTE), (tab._dry_run_cleanup_cb, adv.DRY_RUN_CLEANUP)]


def test_every_box_of_the_sections_is_rendered_from_its_spec(tab):
    for box, spec in _boxes(tab):
        bound = bound_of(box)
        assert bound is not None and bound.spec.id == spec.id, spec.id
    assert {s.id for s in adv.SPECS} == {spec.id for _box, spec in _boxes(tab)}
    assert bound_of(tab._scratch_edit).spec.id == "analyze_scratch_dir"


def test_a_fresh_form_collects_its_defaults_from_the_state(tab):
    spec = tab._collect_run_spec()
    o = spec.opts
    assert (o["csv_prefix"], o["run_check"], o["tf_threads"], o["workers"], o["stardist_tile_px"]) == (
        "measurements", True, "0", "0", "0")
    assert (o["cpu_only"], o["allow_low_disk"], o["scratch_dir"]) == (False, False, None)
    assert (o["force"], o["incremental"], o["only_wells"], o["skip_wells"], o["force_wells"]) == (
        False, False, [], [], [])
    assert (o["phase_output"], o["tophat_dtype"]) == ("reference", "source")
    assert (o["auto_threshold"], o["auto_threshold_method"]) == (True, "otsu")
    assert spec.auto_detect is False and spec.add_detected_channels is False


def test_a_value_written_to_the_state_is_what_every_box_shows(tab):
    write = tab._form_binder.write
    write("analyze.csv_prefix", "plate9")
    write("analyze.run_check", False)
    write("analyze.workers", "6")
    write("analyze.cpu_only", True)
    write("analyze.scratch_dir", "/fast/scratch")
    write("analyze.existing_output", "incremental")
    write("analyze.only_wells", "A01:A03")
    write("analyze.phase_reference", False)
    write("analyze.auto_threshold_method", "controls")
    write("analyze.pos_control_well", "B02")
    write("analyze.auto_detect", True)
    assert tab._csv_prefix_edit.text() == "plate9" and not tab._run_check_cb.isChecked()
    assert tab._workers_edit.text() == "6" and tab._cpu_only_cb.isChecked()
    assert tab._scratch_edit.text() == "/fast/scratch"
    assert tab._existing_output_cb.value() == "incremental" and tab._only_wells_edit.text() == "A01:A03"
    assert not tab._phase_reference_cb.isChecked()
    assert tab._auto_threshold_method_cb.currentData() == "controls" and tab._pos_control_well_edit.text() == "B02"
    assert tab._auto_detect_cb.isChecked()
    o = tab._collect_run_spec().opts
    assert (o["csv_prefix"], o["run_check"], o["workers"], o["incremental"]) == ("plate9", False, "6", True)
    assert o["only_wells"] == ["A01", "A02", "A03"] and o["phase_output"] == "copy"


def test_a_box_set_from_code_reaches_the_state_and_the_run(tab):
    tab._skip_wells_edit.setText("B02")
    tab._force_wells_edit.setText("A1:A2")
    tab._tophat_source_dtype_cb.setChecked(False)
    tab._add_detected_channels_cb.setChecked(True)
    tab._existing_output_cb.setValue("force")
    st = tab._form_state
    assert (st.skip_wells, st.force_wells, st.tophat_source_dtype, st.add_detected_channels, st.existing_output) == (
        "B02", "A1:A2", False, True, "force")
    spec = tab._collect_run_spec()
    assert spec.opts["skip_wells"] == ["B02"] and spec.opts["force_wells"] == ["A01", "A02"]
    assert spec.opts["tophat_dtype"] == "float32" and spec.opts["force"] is True and spec.add_detected_channels is True


def test_the_auto_threshold_rows_are_offered_by_the_switch_and_the_method(tab):
    def hidden() -> tuple[bool, list[bool]]:
        return tab._auto_threshold_method_row.isHidden(), [r.isHidden() for r in tab._auto_threshold_rows]

    assert hidden() == (False, [True, True])                        # on, Otsu: the method, no control wells
    tab._form_binder.write("analyze.auto_threshold_method", "controls")
    assert hidden() == (False, [False, False])
    tab._pos_control_well_edit.setText("B02")
    tab._form_binder.write("analyze.auto_threshold", False)
    assert hidden() == (True, [True, True])
    assert tab._form_state.pos_control_well == "B02"                # a hidden row keeps what was typed in it
    tab._form_binder.write("analyze.auto_threshold", True)
    assert hidden() == (False, [False, False]) and tab._pos_control_well_edit.text() == "B02"


def test_a_run_time_detection_tick_greys_the_schema_picker_through_the_state_the_binder_holds(tab):
    from analyze.form_controls import SCHEMA_DETECTED

    tab._auto_detect_cb.setChecked(True)
    assert tab._form_state.auto_detect is True and not tab._schema_picker.isEnabled()
    assert SCHEMA_DETECTED in tab._schema_picker.toolTip()
    tab._auto_detect_cb.setChecked(False)
    assert tab._schema_picker.isEnabled()


def test_the_scratch_browse_is_a_spec_that_presses_the_pick_and_pins_the_value(tab, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: "/picked/scratch"))
    assert tab._scratch_user_set is False
    tab._scratch_browse_btn.click()
    assert tab._scratch_edit.text() == "/picked/scratch" and tab._form_state.scratch_dir == "/picked/scratch"
    assert tab._scratch_user_set is True
    assert tab._collect_run_spec().opts["scratch_dir"] == "/picked/scratch"


def test_a_refresh_leaves_each_boxs_tooltip_placeholder_and_choices_as_the_spec_set_them(tab):
    tab._form_binder.refresh()
    assert tab._run_check_cb.toolTip() == adv.RUN_CHECK.tooltip
    assert tab._phase_reference_cb.toolTip() == adv.PHASE_REFERENCE_TIP
    assert tab._allow_low_disk_cb.toolTip() == adv.LOW_DISK_TIP
    assert tab._existing_output_cb.toolTip() == adv.EXISTING_OUTPUT_TIP
    assert tab._auto_detect_cb.toolTip() == adv.AUTO_DETECT.tooltip
    assert tab._add_detected_channels_cb.toolTip() == adv.ADD_DETECTED_TIP
    assert tab._only_wells_edit.placeholderText() == "all wells" and tab._skip_wells_edit.placeholderText() == "not set"
    assert tab._pos_control_well_edit.placeholderText() == "e.g. B02"
    assert tab._scratch_edit.placeholderText().startswith("(defaults to ")
    assert [tab._existing_output_cb.itemText(i) for i in range(tab._existing_output_cb.count())] == [
        "Skip it", "Fill in what's missing", "Redo it"]
    assert [tab._auto_threshold_method_cb.itemText(i) for i in range(tab._auto_threshold_method_cb.count())] == [
        "Otsu (whole dataset)", "Positive / negative controls"]


def test_the_remote_options_are_specs_and_the_run_reads_their_state(tab):
    from services.remote_batch_step import DEFAULT_UPLOAD_AHEAD

    assert tab._form_state.remote_upload_ahead == DEFAULT_UPLOAD_AHEAD == tab._remote_upload_ahead_cb.value()
    tab._form_binder.write("analyze.remote_upload_ahead", "none")
    assert tab._remote_upload_ahead_cb.value() == "none"
    assert tab._collect_run_spec().opts["remote_upload_ahead"] == "none"
    tab._form_binder.write("analyze.remote_batch_size", "12")
    tab._form_binder.write("analyze.cleanup_remote", False)
    tab._form_binder.write("analyze.dry_run_cleanup", True)
    assert tab._remote_batch_size_edit.text() == "12" and not tab._cleanup_remote_cb.isChecked()
    assert tab._dry_run_cleanup_cb.isChecked()
    spec = tab._collect_run_spec()
    assert spec.opts["remote_batch_size"] == "12" and spec.cleanup_remote == "none" and spec.dry_run_cleanup is True


def test_dry_run_cleanup_is_greyed_until_a_remote_is_chosen_with_auto_delete_on(tab):
    """Both halves of the rule are the state's: the run-on choice (written through the binder by the picker) and the
    auto-delete box."""
    assert not tab._dry_run_cleanup_cb.isEnabled()                               # Local
    add_remote(tab, "cluster")
    tab._remote_cb.setCurrentIndex(tab._remote_cb.count() - 1)
    assert tab._form_state.remote_name == "cluster" and tab._dry_run_cleanup_cb.isEnabled()
    tab._form_binder.write("analyze.cleanup_remote", False)
    assert not tab._dry_run_cleanup_cb.isEnabled()
    tab._remote_cb.setCurrentIndex(0)
    tab._form_binder.write("analyze.cleanup_remote", True)
    assert not tab._dry_run_cleanup_cb.isEnabled()


def test_a_greyed_dry_run_says_which_box_to_turn_on(tab):
    from ui.controls.binding import REASON_PROPERTY

    add_remote(tab, "cluster")
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData("cluster"))
    tab._form_binder.write("analyze.cleanup_remote", False)
    reason = "Turn on Auto-delete remote files when done to dry-run it"
    box = tab._dry_run_cleanup_cb
    assert not box.isEnabled() and box.property(REASON_PROPERTY) == reason and box.toolTip().endswith(reason)
    tab._form_binder.write("analyze.cleanup_remote", True)
    assert box.isEnabled() and box.property(REASON_PROPERTY) == "" and reason not in box.toolTip()
