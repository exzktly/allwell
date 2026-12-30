"""The Analyze form's *Track cells* section (tracker row E1), driven through the real ``AnalyzeTab``.

The controls are set through their widgets (the check box, the pop-ups, the text box), and what is asserted is what
reached the run spec's options and the argument list the runner builds from them
(``services.pipeline_service.build_pipeline_args``), never only that a control was built. A remote is chosen through the
form's own *Run on* pop-up.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests._remotes import add_remote

pytest.importorskip("PySide6")

from analyze import tracking_controls as tc  # noqa: E402
from analyze import tracking_section as ts  # noqa: E402
from services.pipeline_service import build_pipeline_args  # noqa: E402


def _remote(tab, name: str = "bench-box") -> None:
    add_remote(tab, name)
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData(name))


def _argv(tab) -> list[str]:
    return build_pipeline_args(Path("pm.py"), Path("in"), Path("out"), tab._collect_run_spec().opts)


def _value_of(argv: list[str], flag: str) -> str:
    """The element after *flag*, failing as an assertion (not a ValueError) when the flag is absent."""
    assert flag in argv, f"{flag} is not in {argv}"
    return argv[argv.index(flag) + 1]


def _track_args(argv: list[str]) -> list[str]:
    return [a for a in argv if a.startswith("--track")]


def _problems(tab) -> dict[str, str]:
    return {p.section: p.message for p in tab._run_problems() if p.section == "Track cells"}


def test_the_section_is_built_by_the_real_constructor_with_its_widgets(tab):
    assert [tab._track_mode_combo.itemData(i) for i in range(tab._track_mode_combo.count())] == [
        "greedy", "greedy_nodiv", "ilp"]
    assert [tab._track_mode_combo.itemText(i) for i in range(tab._track_mode_combo.count())] == [
        "Greedy", "Greedy, no divisions", "Optimised (ILP)"]
    assert [tab._track_model_combo.itemData(i) for i in range(tab._track_model_combo.count())] == ["general_2d", "ctc"]
    assert [tab._track_model_combo.itemText(i) for i in range(tab._track_model_combo.count())] == [
        "General 2D", "Cell Tracking Challenge"]
    assert tab._track_interval_edit.placeholderText() == "from the data"
    # Nothing is prefilled: off, greedy, general 2D, drift correction on, no interval.
    assert not tab._track_on_cb.isChecked() and tab._track_drift_cb.isChecked()
    assert tab._track_division_filter_cb.isChecked()             # doubtful divisions are dropped unless unticked
    assert tab._track_interval_edit.text() == ""


def test_ticking_track_cells_on_a_remote_sends_the_default_flags(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    argv = _argv(tab)
    assert "--track" in argv, argv
    at = argv.index("--track")
    assert argv[at:at + 4] == ["--track", "greedy", "--track_model", "general_2d"]
    assert "--track_interval_min" not in argv and "--track_no_drift" not in argv
    assert "--track_no_division_filter" not in argv


def test_nothing_is_sent_while_the_box_is_unticked(tab):
    _remote(tab)
    assert _track_args(_argv(tab)) == []
    assert tab._collect_run_options()["track"] == ""


def test_typing_an_interval_unticking_drift_and_choosing_a_mode_reach_the_argument_list(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    tab._track_interval_edit.setText("30")
    assert _value_of(_argv(tab), "--track_interval_min") == "30"
    tab._track_drift_cb.setChecked(False)
    assert "--track_no_drift" in _argv(tab)
    assert "--track_no_division_filter" not in _argv(tab)
    tab._track_division_filter_cb.setChecked(False)
    assert "--track_no_division_filter" in _argv(tab)
    tab._track_mode_combo.setCurrentIndex(tab._track_mode_combo.findData("greedy_nodiv"))
    assert _value_of(_argv(tab), "--track") == "greedy_nodiv"
    tab._track_model_combo.setCurrentIndex(tab._track_model_combo.findData("ctc"))
    assert _value_of(_argv(tab), "--track_model") == "ctc"
    tab._track_mode_combo.setCurrentIndex(tab._track_mode_combo.findData("ilp"))
    assert _value_of(_argv(tab), "--track") == "ilp"


def test_a_blank_interval_is_never_sent_and_a_padded_one_is_trimmed(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    tab._track_interval_edit.setText("  ")
    assert "--track_interval_min" not in _argv(tab)
    tab._track_interval_edit.setText(" 12.5 ")
    assert _value_of(_argv(tab), "--track_interval_min") == "12.5"


def test_with_a_local_target_an_unticked_check_is_disabled_with_its_reason_and_no_track_option_is_sent(tab):
    assert not tab._track_on_cb.isChecked() and not tab._track_on_cb.isEnabled()
    assert tc.UNSET in tab._track_on_cb.toolTip()
    assert tab._collect_run_options()["track"] == ""
    assert _track_args(_argv(tab)) == []


def _go_local(tab) -> None:
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData(None))


def _stuck_free(tab) -> None:
    """The box is ticked, tracking cannot apply, and the person can still clear the problem by clicking the box."""
    assert tab._track_on_cb.isChecked() and tab._track_on_cb.isEnabled()
    assert list(_problems(tab)) == ["Track cells"]
    tab._track_on_cb.click()
    assert not tab._track_on_cb.isChecked()
    assert _problems(tab) == {}
    assert not tab._track_on_cb.isEnabled()          # unticked and still unavailable: greyed again, with its reason


def test_ticking_on_a_remote_then_switching_to_local_leaves_a_box_that_can_be_unticked(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    _go_local(tab)
    assert tab._form_state.remote_name is None
    assert _problems(tab) == {"Track cells": ts.UNSET_PROBLEM}
    assert tab._collect_run_options()["track"] == "greedy"    # the choice stays in the run, which is refused above
    _stuck_free(tab)
    assert tc.UNSET in tab._track_on_cb.toolTip()


def test_ticking_on_a_remote_then_choosing_nanowell_leaves_a_box_that_can_be_unticked(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    tab._nanowell_cb.setChecked(True)
    assert _problems(tab) == {"Track cells": ts.NANOWELL_PROBLEM}
    _stuck_free(tab)
    assert tc.NANOWELL in tab._track_on_cb.toolTip()


def test_a_restored_job_with_tracking_on_and_no_remote_configured_can_be_unticked(tab):
    assert tab._form_state.remotes == []
    tab._apply_pipeline_info({"execution_options": {"track": "greedy"}})
    assert tab._form_state.track_on
    _stuck_free(tab)


def test_the_controls_under_a_ticked_check_stay_greyed_while_tracking_cannot_apply(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    _go_local(tab)
    below = (tab._track_mode_combo, tab._track_model_combo, tab._track_drift_cb, tab._track_division_filter_cb,
             tab._track_interval_edit)
    assert all(not w.isEnabled() and tc.UNSET in w.toolTip() for w in below)


def test_the_five_controls_under_the_check_say_to_tick_it_first_and_wake_when_it_is_ticked(tab):
    _remote(tab)
    below = (tab._track_mode_combo, tab._track_model_combo, tab._track_drift_cb, tab._track_division_filter_cb,
             tab._track_interval_edit)
    assert tab._track_on_cb.isEnabled()
    assert all(not w.isEnabled() and tc.TICK_FIRST in w.toolTip() for w in below)
    tab._track_on_cb.setChecked(True)
    assert all(w.isEnabled() for w in below)


def test_nanowell_mode_sends_nothing_and_greys_everything_under_the_check(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    tab._nanowell_cb.setChecked(True)
    assert not tab._track_mode_combo.isEnabled() and tc.NANOWELL in tab._track_mode_combo.toolTip()
    assert tab._collect_run_options()["track"] == ""
    assert _track_args(_argv(tab)) == []


# ── run problems, from form state (the restored-job case) ────────────────────────────────────────────────────


def test_no_problem_while_tracking_is_unticked_whatever_else_is_set(tab):
    tab._form_state.track_interval_min = "abc"
    assert _problems(tab) == {}


def test_a_ticked_box_on_an_unset_computer_is_the_setup_problem(tab):
    tab._form_state.track_on = True
    assert _problems(tab) == {"Track cells": ts.UNSET_PROBLEM}


def test_a_ticked_box_in_nanowell_mode_is_the_nanowell_problem(tab):
    _remote(tab)
    tab._form_state.track_on = True
    tab._form_state.nanowell_on = True
    assert _problems(tab) == {"Track cells": "Nanowell runs are not tracked. Untick Track cells."}


def test_fill_in_what_is_missing_is_the_incremental_problem_with_a_remote(tab):
    _remote(tab)
    tab._form_state.track_on = True
    tab._form_state.existing_output = "incremental"
    assert _problems(tab) == {"Track cells": (
        "A run that fills in what is missing is not tracked. Choose Redo it under If a well already has output, or "
        "untick Track cells.")}
    tab._form_state.existing_output = None
    assert _problems(tab) == {}


@pytest.mark.parametrize("text", ["abc", "0", "-5", "nan", "inf", "1e999"])
def test_an_interval_that_is_not_a_positive_finite_number_is_a_problem(tab, text):
    _remote(tab)
    tab._form_state.track_on = True
    tab._form_state.track_interval_min = text
    assert _problems(tab) == {"Track cells": "Frame interval (min) must be a number greater than 0, or blank."}


@pytest.mark.parametrize("text", ["", "  ", "30", "0.5", " 7 "])
def test_a_blank_or_positive_interval_is_no_problem(tab, text):
    _remote(tab)
    tab._form_state.track_on = True
    tab._form_state.track_interval_min = text
    assert _problems(tab) == {}


def test_the_computer_s_problem_comes_before_the_interval_one(tab):
    tab._form_state.track_on = True
    tab._form_state.track_interval_min = "abc"
    assert _problems(tab)["Track cells"] == ts.UNSET_PROBLEM


# ── restore, presets, copy from a run ────────────────────────────────────────────────────────────────────────


def test_restoring_a_tracked_run_sets_every_control_and_the_argument_list_round_trips(tab):
    _remote(tab)
    tab._apply_pipeline_info({"execution_options": {
        "track": "ilp", "track_model": "ctc", "track_no_drift": True, "track_no_division_filter": True,
        "track_interval_min": 20.0}})
    state = tab._form_state
    assert (state.track_on, state.track_mode, state.track_model, state.track_drift) == (True, "ilp", "ctc", False)
    assert not state.track_division_filter and not tab._track_division_filter_cb.isChecked()
    assert state.track_interval_min == "20.0"
    assert tab._track_on_cb.isChecked() and tab._track_mode_combo.currentData() == "ilp"
    argv = _argv(tab)
    assert (_value_of(argv, "--track"), _value_of(argv, "--track_model")) == ("ilp", "ctc")
    assert "--track_no_drift" in argv and float(_value_of(argv, "--track_interval_min")) == 20.0
    assert "--track_no_division_filter" in argv


@pytest.mark.parametrize("off", ["", None])
def test_a_dataset_that_was_not_tracked_unticks_the_section(tab, off):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    tab._apply_pipeline_info({"execution_options": {"track": off}})
    assert not tab._form_state.track_on and not tab._track_on_cb.isChecked()


def test_a_sidecar_with_no_track_key_leaves_a_ticked_section_ticked(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    tab._track_mode_combo.setCurrentIndex(tab._track_mode_combo.findData("ilp"))
    tab._apply_pipeline_info({"execution_options": {"segmentation_method": "cellpose"}})
    assert tab._form_state.track_on and tab._form_state.track_mode == "ilp"


def test_an_unknown_mode_is_not_ticked(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    tab._apply_pipeline_info({"execution_options": {"track": "sorcery"}})
    assert not tab._form_state.track_on


def test_a_preset_saved_with_tracking_on_restores_all_four(tab):
    from analyze.domain.presets import PER_RUN_KEYS

    assert not {"track", "track_model", "track_no_drift", "track_interval_min"} & set(PER_RUN_KEYS)
    _remote(tab)
    tab._apply_pipeline_info({"execution_options": {
        "track": "greedy_nodiv", "track_model": "ctc", "track_no_drift": True, "track_interval_min": "45"}})
    saved = {k: v for k, v in tab._collect_run_options().items() if k not in PER_RUN_KEYS}
    assert (saved["track"], saved["track_model"], saved["track_no_drift"], saved["track_interval_min"]) == (
        "greedy_nodiv", "ctc", True, "45")
    tab._apply_pipeline_info({"execution_options": {
        "track": "", "track_model": "general_2d", "track_no_drift": False, "track_interval_min": None}})
    assert not tab._form_state.track_on
    tab._apply_pipeline_info({"execution_options": saved})
    assert (tab._form_state.track_on, tab._form_state.track_mode, tab._form_state.track_model,
            tab._form_state.track_drift, tab._form_state.track_interval_min) == (True, "greedy_nodiv", "ctc", False, "45")


def test_a_queued_job_with_a_tracked_remote_spec_round_trips_whole(tab):
    """``tests/test_analyze_job_edit.py`` carries a nanowell local spec (never tracked); this is the tracked one."""
    _remote(tab)
    spec = copy.deepcopy(tab.collect_spec())
    spec["remote_name"] = "bench-box"
    spec["opts"].update({"track": "ilp", "track_model": "ctc", "track_no_drift": True, "track_interval_min": "20"})
    tab.hydrate_job(spec)
    assert tab.collect_spec() == spec


# ── appearance ───────────────────────────────────────────────────────────────────────────────────────────────


def test_each_label_of_the_section_appears_once(tab):
    from PySide6.QtWidgets import QAbstractButton, QLabel

    body = tab._track_mode_combo.parentWidget()
    while body.objectName() != "CollapsibleSectionBody":
        body = body.parentWidget()
    texts = [w.text() for kind in (QLabel, QAbstractButton) for w in body.findChildren(kind)]
    for text in ("Track cells", "Linking", "Model", "Correct stage drift", "Drop doubtful divisions",
                 "Frame interval (min)"):
        assert texts.count(text) == 1, (text, texts)


def test_the_interval_placeholder_fits_its_field_at_desk_size(tab, qtbot):
    from PySide6.QtCore import QCoreApplication

    tab.show()
    qtbot.waitExposed(tab)
    QCoreApplication.processEvents()
    edit = tab._track_interval_edit
    margins = edit.textMargins()
    available = edit.contentsRect().width() - margins.left() - margins.right()
    needed = edit.fontMetrics().horizontalAdvance(edit.placeholderText())
    assert edit.placeholderText() == "from the data"
    # A ceiling, not a fixed width: a fixed one is what cut the placeholder to "from th…" at the theme's font.
    assert edit.minimumWidth() < edit.maximumWidth()
    assert needed <= available, f"the placeholder needs {needed}px and the field offers {available}px"
