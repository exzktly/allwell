"""The Analyze form's **Track cells** section on *Local*: what each state of this computer enables, says and refuses.

The real ``AnalyzeTab`` with its state written the way the background check will write it (``track_local`` and
``track_local_result``), then refreshed through the form's binder.
"""

from __future__ import annotations

import json

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests._remotes import add_remote

pytest.importorskip("PySide6")

from analyze import tracking_local  # noqa: E402
from analyze import tracking_section as ts  # noqa: E402
from services.tracking_env import LocalTracking, Problem  # noqa: E402
from ui.controls.binding import REASON_PROPERTY  # noqa: E402

PY = "/opt/my envs/allwell-tracking/bin/python"
_GOOD = {"general_2d": True, "ctc": True}


def _ready(**over) -> LocalTracking:
    return LocalTracking(**{"path": PY, "versions": {"motile": "0.4.0"}, "weights": dict(_GOOD),
                            "self_test": "passed", **over})


def _not_ready() -> LocalTracking:
    return _ready(problem=Problem("weights_missing"), weights={})


#: This computer's state -> (the result it is written with, the reason an unticked box is greyed with).
_STATES = {
    "unset": (None, "Local tracking is not set up"),
    "checking": (None, None),
    "ready": (_ready(), None),
    "untested": (_ready(self_test="missing"), None),
    "ready_without_motile": (_ready(missing=("motile",)), None),
    "not_ready": (_not_ready(), "Local tracking is not working"),
    "unsupported": (None, "Tracking cannot run on an Intel Mac"),
}


def _set(tab, state: str, **fields) -> None:
    form = tab._form_state
    form.track_local = "ready" if state in ("ready", "untested", "ready_without_motile") else state
    form.track_local_result = _STATES[state][0]
    for name, value in fields.items():
        setattr(form, name, value)
    tab._form_binder.refresh()


def _controls(tab):
    return (tab._track_on_cb, tab._track_mode_combo, tab._track_model_combo, tab._track_drift_cb,
            tab._track_interval_edit)


def _shown(tab) -> list[tuple[bool, str]]:
    return [(w.isEnabled(), w.property(REASON_PROPERTY)) for w in _controls(tab)]


def _problem(tab) -> str | None:
    return tab._tracking_validation_error(check_input=False)


def _remote(tab) -> None:
    add_remote(tab, "bench-box")
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData("bench-box"))


@pytest.mark.parametrize("remote", [False, True])
@pytest.mark.parametrize("nanowell", [False, True])
@pytest.mark.parametrize("state", list(_STATES))
def test_each_state_enables_or_explains_every_control(tab, state, nanowell, remote):
    if remote:
        _remote(tab)
    reason = "Nanowell runs are not tracked" if nanowell else None if remote else _STATES[state][1]
    for ticked in (False, True):
        _set(tab, state, track_on=ticked, nanowell_on=nanowell)
        under = (reason is None and ticked, "" if reason is None and ticked else reason or "Tick Track cells first")
        box = (True, "") if ticked or reason is None else (False, reason)
        assert _shown(tab) == [box, under, under, under, under], ticked


@pytest.mark.parametrize("nanowell", [False, True])
@pytest.mark.parametrize("state", list(_STATES))
def test_a_ticked_box_can_be_unticked_in_every_state(tab, state, nanowell):
    _set(tab, state, track_on=True, nanowell_on=nanowell)
    tab._track_on_cb.click()
    assert not tab._form_state.track_on and not tab._track_on_cb.isChecked()


def test_the_nanowell_reason_wins_on_local(tab):
    _set(tab, "unset", track_on=True, nanowell_on=True)
    assert tab._track_mode_combo.property(REASON_PROPERTY) == "Nanowell runs are not tracked"
    assert _problem(tab) == "Nanowell runs are not tracked. Untick Track cells."


@pytest.mark.parametrize("state", list(_STATES))
def test_the_choice_to_track_survives_an_unready_computer(tab, state):
    _set(tab, state, track_on=True, track_mode="ilp")
    assert tab._collect_run_options()["track"] == "ilp"


def test_no_local_state_or_path_reaches_a_spec_or_a_preset(tab):
    from analyze.domain.presets import PER_RUN_KEYS

    tracking_local.save_python(PY)
    assert tab._local_tracking_python() == PY
    _set(tab, "ready", track_on=True)
    spec = json.dumps(tab.collect_spec())
    preset = json.dumps({k: v for k, v in tab._collect_run_options().items() if k not in PER_RUN_KEYS})
    for text in (spec, preset):
        assert "track_local" not in text and PY not in text and "allwell-tracking" not in text


def test_the_saved_path_is_kept_and_an_empty_one_forgets_it():
    from core.app_settings import app_settings

    assert tracking_local.saved_python() == ""
    path = r"C:\Users\A, B\mini forge3\envs\allwell-tracking\python.exe"
    tracking_local.save_python(path)
    assert tracking_local.saved_python() == path
    assert app_settings().value("tracking/local_python") == path
    tracking_local.save_python("")
    assert tracking_local.saved_python() == "" and not app_settings().contains("tracking/local_python")


@pytest.mark.parametrize("problem, state", [
    (None, "ready"), (Problem("unsupported"), "unsupported"), (Problem("unset"), "unset"),
    (Problem("weights_missing"), "not_ready"), (Problem("timeout", {"path": PY, "seconds": "120"}), "not_ready"),
])
def test_a_check_s_result_gives_the_state(problem, state):
    assert tracking_local.state_of(_ready(problem=problem)) == state


_UNSET = ("Local tracking is not set up. Set it up under Track cells, choose a remote under Run on, or untick "
          "Track cells.")


def test_each_problem_has_its_exact_sentence(tab):
    form = tab._form_state
    form.track_on = True
    assert _problem(tab) == _UNSET
    _set(tab, "checking")
    assert _problem(tab) is None
    _set(tab, "unsupported")
    assert _problem(tab) == "Tracking cannot run on an Intel Mac. Choose a remote under Run on, or untick Track cells."
    _set(tab, "not_ready")
    assert _problem(tab) == (
        "Local tracking is not working. The linking models have not been downloaded. Fix it under Track cells, choose "
        "a remote under Run on, or untick Track cells.")
    _set(tab, "ready")
    assert _problem(tab) is None
    _set(tab, "untested")
    assert _problem(tab) is None


@pytest.mark.parametrize("result, fields, expected", [
    (_ready(missing=("motile",)), {"track_mode": "ilp"},
     "Optimised (ILP) linking is not installed in the Python chosen for local tracking. Choose another Linking, or "
     "fix local tracking under Track cells."),
    (_ready(broken={"motile": "no solver."}), {"track_mode": "ilp"},
     "Optimised (ILP) linking is installed but could not be loaded: no solver. Choose another Linking, or fix local "
     "tracking under Track cells."),
    (_ready(versions={"motile": "0.3.0"}, self_test="missing"), {"track_mode": "ilp"},
     "Optimised (ILP) linking uses motile 0.3.0, and tracking was tested with 0.4.0. Choose another Linking, or fix "
     "local tracking under Track cells."),
    (_ready(weights={"general_2d": True}), {"track_model": "ctc"},
     "The Cell Tracking Challenge model has not been downloaded. Choose another Model, or fix local tracking under "
     "Track cells."),
    (_ready(weights={"general_2d": True}), {"z_handling": "volume"},
     "A whole volume is linked with the Cell Tracking Challenge model, which has not been downloaded. Fix local "
     "tracking under Track cells, or untick Track cells."),
    # the volume is linked with another model than the chosen one, so a missing chosen model is no problem
    (_ready(weights={"ctc": True}), {"z_handling": "volume"}, None),
    (_ready(missing=("motile",)), {"track_mode": "greedy"}, None),
])
def test_a_choice_problem_has_its_exact_sentence(tab, result, fields, expected):
    form = tab._form_state
    form.track_on, form.track_local, form.track_local_result = True, "ready", result
    for name, value in fields.items():
        setattr(form, name, value)
    assert _problem(tab) == expected


def test_the_order_of_the_problems(tab):
    form = tab._form_state
    form.track_on, form.track_interval_min, form.existing_output = True, "abc", "incremental"
    assert _problem(tab) == _UNSET                      # this computer before incremental and the interval
    form.track_local, form.track_local_result = "ready", _ready(weights={"ctc": True})
    assert _problem(tab).startswith("The General 2D model")   # the chosen option before incremental
    form.track_local_result = _ready()
    assert _problem(tab) == ts.INCREMENTAL_PROBLEM
    form.existing_output = None
    assert _problem(tab) == ts.INTERVAL_PROBLEM


@pytest.mark.parametrize("state", list(_STATES))
def test_a_remote_is_never_asked_about_this_computer(tab, state):
    _remote(tab)
    _set(tab, state, track_on=True, track_mode="ilp")
    assert _problem(tab) is None


def test_switching_run_on_keeps_every_choice(tab):
    _remote(tab)
    tab._track_on_cb.setChecked(True)
    tab._track_mode_combo.setCurrentIndex(tab._track_mode_combo.findData("ilp"))
    tab._track_model_combo.setCurrentIndex(tab._track_model_combo.findData("ctc"))
    tab._track_drift_cb.setChecked(False)
    tab._track_interval_edit.setText("30")
    for name in (None, "bench-box", None):
        tab._remote_cb.setCurrentIndex(tab._remote_cb.findData(name))
        assert tab._form_state.remote_name == name
        form = tab._form_state
        assert (form.track_on, form.track_mode, form.track_model, form.track_drift, form.track_interval_min) == (
            True, "ilp", "ctc", False, "30"), name
        assert (tab._track_on_cb.isChecked(), tab._track_mode_combo.currentData(),
                tab._track_model_combo.currentData(), tab._track_drift_cb.isChecked(),
                tab._track_interval_edit.text()) == (True, "ilp", "ctc", False, "30"), name


def test_the_tooltip_and_section_info_speak_of_both_places(tab):
    from PySide6.QtWidgets import QWidget

    _remote(tab)
    assert tab._track_on_cb.toolTip() == "Link each cell to the same cell at the next timepoint, after a well is analysed."
    info = ("Follow each cell through the timepoints of a well. Tracking runs after a well is analysed, on this "
            "computer or on a remote host, and writes its tracks beside the well's other results.")
    assert any(w.toolTip() == info for w in tab.findChildren(QWidget))
