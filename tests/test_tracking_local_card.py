"""The *Track cells* card's status line, setup button and background check of this computer.

The real ``AnalyzeTab``; ``services.tracking_env.check_local_tracking`` is a stand-in that answers when the test says,
so no other Python is started. Every check thread the stand-in holds is released, and waited for, before a test ends.
"""

from __future__ import annotations

import sys
import threading
import types

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests._remotes import add_remote

pytest.importorskip("PySide6")

import shiboken6  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402

from analyze import tracking_local  # noqa: E402
from services import tracking_env  # noqa: E402
from services.tracking_env import LocalTracking, Problem  # noqa: E402

_GOOD = {"general_2d": True, "ctc": True}
CHECK_THREAD_WAIT_S = 10.0


class _Check:
    """``check_local_tracking``'s stand-in. Each call records its path and waits for :meth:`answer`."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, path, *, cancel=None, timeout_s=120.0):
        call = {"path": path, "cancel": cancel, "go": threading.Event(), "result": None,
                "thread": threading.current_thread()}
        self.calls.append(call)
        assert call["go"].wait(CHECK_THREAD_WAIT_S), "the test never answered this check"
        if isinstance(call["result"], Exception):
            raise call["result"]
        return call["result"]

    def answer(self, index: int, result) -> None:
        call = self.calls[index]
        call["result"] = result
        call["go"].set()
        call["thread"].join(CHECK_THREAD_WAIT_S)
        assert not call["thread"].is_alive()

    def close(self) -> None:
        for call in self.calls:
            if not call["go"].is_set():
                call["result"] = LocalTracking(call["path"], Problem("cancelled"))
                call["go"].set()
            call["thread"].join(CHECK_THREAD_WAIT_S)
            assert not call["thread"].is_alive()


@pytest.fixture
def check(monkeypatch):
    stand_in = _Check()
    monkeypatch.setattr(tracking_env, "check_local_tracking", stand_in)
    yield stand_in
    stand_in.close()


def _python(tmp_path, name="my env") -> str:
    """A file that passes the ``stat`` check, in a folder with a space."""
    path = tmp_path / name / "python"
    path.parent.mkdir()
    path.write_text("")
    return str(path)


def _ready(path, **over) -> LocalTracking:
    return LocalTracking(**{"path": path, "versions": {"motile": "0.4.0"}, "weights": dict(_GOOD),
                            "self_test": "passed", **over})


def _pump(qtbot) -> None:
    """Let what was posted to the event loop run: the deferred check and a delivered result."""
    for _ in range(5):
        qtbot.wait(2)


def _show(qtbot, tab) -> None:
    tab.resize(1100, 900)
    tab.show()
    qtbot.waitExposed(tab)
    _pump(qtbot)


def _set(tab, state: str, result=None, **fields) -> None:
    form = tab._form_state
    form.track_local, form.track_local_result = state, result
    for name, value in fields.items():
        setattr(form, name, value)
    tab._form_binder.refresh()


def _remote(tab, name: str | None = "bench-box") -> None:
    if name and tab._remote_cb.findData(name) < 0:
        add_remote(tab, name)
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData(name))


def _card(tab) -> tuple:
    """``(line, shown, tone, tooltip, button label, button shown)``."""
    line, button = tab._track_local_status, tab._track_local_btn
    return (line.text(), not line.isHidden(), line.property("textTone"), line.toolTip(),
            None if button.isHidden() else button.text(), not button.isHidden())


def _row(line, tone="", button=None, tip=""):
    return (line, True, tone, tip, button, button is not None)


UNSET = "Not set up on this computer. Set it up once to track cells here, or choose a remote host under Run on."
CHECKING = "Checking local tracking…"
READY = ("Ready on this computer. Linking can be slow without an NVIDIA graphics card, so time one well before a whole "
         "plate.")
UNTESTED = ("Ready on this computer, but not tested since it was installed. Open the settings and press Download and "
            "test.")
SETUP, SETTINGS, FIX = "Set up local tracking…", "Local tracking settings…", "Fix local tracking…"


def test_the_line_and_button_for_each_state(tab):
    error = "ImportError: libmkl.so: cannot open shared object file"
    broken = _ready("p", broken={"torch": error},
                    problem=Problem("import_failed", {"package": "torch", "reason": error}))
    cases = [
        ("unset", None, {}, _row(UNSET, button=SETUP)),
        # after a failure, so a tone that is left behind shows
        ("not_ready", broken, {}, _row("torch is installed but could not be loaded: " + error + ".", "failure", FIX,
                                       error)),
        ("checking", None, {}, _row(CHECKING, button=SETTINGS)),
        ("ready", _ready("p"), {}, _row(READY, button=SETTINGS)),
        ("ready", _ready("p", self_test="missing"), {}, _row(UNTESTED, button=SETTINGS)),
        ("ready", _ready("p", self_test="outdated"), {}, _row(UNTESTED, button=SETTINGS)),
        # a choice problem: only while the box is ticked, and before the self-test lines
        ("ready", _ready("p", self_test="missing", broken={"motile": "no solver"}),
         {"track_on": True, "track_mode": "ilp"},
         _row("Optimised (ILP) linking is installed but could not be loaded: no solver.", "attention", FIX,
              "no solver")),
        ("ready", _ready("p", broken={"motile": "no solver"}), {"track_on": False, "track_mode": "ilp"},
         _row(READY, button=SETTINGS)),
        ("ready", _ready("p", weights={"general_2d": True}),
         {"track_on": True, "track_mode": "greedy", "track_model": "general_2d", "z_handling": "volume"},
         _row("A whole volume is linked with the Cell Tracking Challenge model, which has not been downloaded.",
              "attention", FIX)),
        # an input the scan found to hold no stacks links no volume
        ("ready", _ready("p", weights={"general_2d": True}), {"z_handling": "volume", "z_stacks": 1},
         _row(READY, button=SETTINGS)),
        ("unsupported", None, {}, _row("Tracking cannot run on an Intel Mac. Choose a remote host under Run on.")),
    ]
    for state, result, fields, expected in cases:
        _set(tab, state, result, **fields)
        assert _card(tab) == expected, (state, fields)
    assert tab._track_local_btn.toolTip() == "Install, choose and test the software that links cells on this computer."

    _set(tab, "not_ready", broken, nanowell_on=True)
    assert _card(tab) == _row("Nanowell runs are not tracked.")
    _set(tab, "not_ready", broken, nanowell_on=False)
    _remote(tab)
    assert not tab._form_state.nanowell_on
    assert (tab._track_local_status.isHidden(), tab._track_local_btn.isHidden()) == (True, True)


def test_the_line_is_under_the_box_and_the_button_under_the_line(tab):
    layout = tab._track_on_cb.parentWidget().layout()
    at = layout.indexOf(tab._track_on_cb)
    assert (layout.indexOf(tab._track_local_status), layout.indexOf(tab._track_local_btn)) == (at + 1, at + 2)
    assert tab._track_local_status.wordWrap() and tab._track_local_status.property("textRole") == "help"


def _stand_in_dialog(monkeypatch, *, changed: bool, on_exec=lambda: None) -> list:
    built = []

    class LocalTrackingDialog:
        def __init__(self, parent):
            self.parent, self.ran, self.deleted, self.changed = parent, False, False, False
            built.append(self)

        def exec(self):
            self.ran, self.changed = True, changed
            on_exec()
            return 0

        def deleteLater(self):
            self.deleted = True

    module = types.ModuleType("analyze.tracking_env_dialog")
    module.LocalTrackingDialog = LocalTrackingDialog
    monkeypatch.setitem(sys.modules, "analyze.tracking_env_dialog", module)
    return built


def test_the_setup_button_opens_the_dialog(tab, qtbot, monkeypatch, check, tmp_path):
    built = _stand_in_dialog(monkeypatch, changed=False)
    _set(tab, "unset")
    _show(qtbot, tab)
    assert not tab._track_on_cb.isEnabled() and tab._track_local_btn.isEnabled()
    qtbot.mouseClick(tab._track_local_btn, Qt.LeftButton)
    assert [(d.parent, d.ran, d.deleted) for d in built] == [(tab, True, True)]
    assert check.calls == []


@pytest.mark.parametrize("changed", [True, False])
def test_the_dialog_closing_checks_again_only_when_something_changed(tab, qtbot, monkeypatch, check, tmp_path,
                                                                     changed):
    path = _python(tmp_path)
    _stand_in_dialog(monkeypatch, changed=changed, on_exec=lambda: tracking_local.save_python(path))
    _set(tab, "unset")
    tab.open_local_tracking_setup()
    _pump(qtbot)
    assert [c["path"] for c in check.calls] == ([path] if changed else [])
    if changed:
        assert tab._form_state.track_local == "checking"
        check.answer(0, _ready(path))
        _pump(qtbot)
        assert _card(tab) == _row(READY, button=SETTINGS)


def test_a_check_after_the_dialog_supersedes_one_still_running(tab, qtbot, monkeypatch, check, tmp_path):
    """The dialog may have installed something: a check begun before it opened is not the answer."""
    path = _python(tmp_path)
    tracking_local.save_python(path)
    _stand_in_dialog(monkeypatch, changed=True)
    tab._check_local_tracking()
    qtbot.waitUntil(lambda: len(check.calls) == 1)
    tab.open_local_tracking_setup()
    qtbot.waitUntil(lambda: len(check.calls) == 2)
    assert check.calls[0]["cancel"].is_set() and not check.calls[1]["cancel"].is_set()
    check.answer(1, _ready(path))
    _pump(qtbot)
    check.answer(0, _ready(path, problem=Problem("weights_missing")))
    _pump(qtbot)
    assert tab._form_state.track_local == "ready"


def test_the_check_starts_when_the_line_is_first_shown_on_local(tab, qtbot, check, tmp_path):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    _set(tab, "checking")
    _pump(qtbot)
    assert check.calls == []
    _show(qtbot, tab)
    assert [c["path"] for c in check.calls] == [path]
    check.answer(0, _ready(path))
    _pump(qtbot)
    assert _card(tab) == _row(READY, button=SETTINGS)
    assert tab._form_state.track_local_result == _ready(path)
    tab.hide()
    _show(qtbot, tab)
    assert len(check.calls) == 1          # first shown, not every time


def test_a_switch_to_local_with_no_result_starts_one_check(tab, qtbot, check, tmp_path):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    _set(tab, "checking")
    _remote(tab)
    _show(qtbot, tab)                     # the line is hidden, so nothing is first shown
    assert check.calls == []
    _remote(tab, None)                    # both the switch and the first showing ask: one check
    _pump(qtbot)
    assert [c["path"] for c in check.calls] == [path]
    check.answer(0, _ready(path))
    _pump(qtbot)
    _remote(tab)
    _remote(tab, None)
    _pump(qtbot)
    assert len(check.calls) == 1          # there is a result now


def test_a_switch_of_run_on_checks_a_form_not_yet_shown(tab, qtbot, check, tmp_path):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    _set(tab, "checking")
    _remote(tab)
    _pump(qtbot)
    _remote(tab, None)
    _pump(qtbot)
    assert [c["path"] for c in check.calls] == [path]


def test_leaving_nanowell_mode_starts_the_check_the_first_showing_skipped(tab, qtbot, check, tmp_path):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    _set(tab, "checking", nanowell_on=True)
    _show(qtbot, tab)
    assert check.calls == []
    tab._form_state.nanowell_on = False
    tab._form_binder.refresh()
    _pump(qtbot)
    assert [c["path"] for c in check.calls] == [path]


def test_a_ready_environment_stays_ready_while_it_is_checked_again(tab, qtbot, check, tmp_path):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    for state, result, row in (("ready", _ready(path), _row(READY, button=SETTINGS)),
                               ("not_ready", _ready(path, problem=Problem("weights_missing")),
                                _row("The linking models have not been downloaded.", "failure", FIX))):
        _set(tab, state, result)
        tab._check_local_tracking()
        assert (tab._form_state.track_local, _card(tab)) == (state, row)
    qtbot.waitUntil(lambda: len(check.calls) == 2)


def test_a_new_path_shows_checking(tab, qtbot, check, tmp_path):
    old, new = _python(tmp_path, "old"), _python(tmp_path, "new")
    tracking_local.save_python(new)
    _set(tab, "ready", _ready(old))
    tab._check_local_tracking()
    assert _card(tab) == _row(CHECKING, button=SETTINGS)
    assert tab._form_state.track_local_result is None


def test_a_late_answer_for_an_old_path_is_dropped(tab, qtbot, check, tmp_path):
    old, new = _python(tmp_path, "old"), _python(tmp_path, "new")
    tracking_local.save_python(old)
    tab._check_local_tracking()
    qtbot.waitUntil(lambda: len(check.calls) == 1)
    tracking_local.save_python(new)
    tab._check_local_tracking()
    qtbot.waitUntil(lambda: len(check.calls) == 2)
    assert check.calls[0]["cancel"].is_set()
    check.answer(1, _ready(new))
    _pump(qtbot)
    check.answer(0, _ready(old, problem=Problem("weights_missing")))
    _pump(qtbot)
    assert (tab._form_state.track_local, tab._form_state.track_local_result) == ("ready", _ready(new))


def test_a_check_that_raises_is_reported(tab, qtbot, check, tmp_path):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    tab._check_local_tracking()
    qtbot.waitUntil(lambda: len(check.calls) == 1)
    check.answer(0, RuntimeError("boom"))
    _pump(qtbot)
    assert _card(tab) == _row(f"{path} stopped before it answered: boom.", "failure", FIX)
    assert not tab._local_check.running


def test_nothing_is_checked_when_it_is_not_needed(tab, qtbot, monkeypatch, check, tmp_path):
    # at construction, with a path that would pass the stat
    path = _python(tmp_path)
    tracking_local.save_python(path)
    from analyze.tab import AnalyzeTab

    built = AnalyzeTab()
    qtbot.addWidget(built)
    _pump(qtbot)
    assert check.calls == [] and built._form_state.track_local == "checking"
    # with a remote chosen
    _remote(built)
    _show(qtbot, built)
    assert check.calls == []
    # with no path
    tracking_local.save_python("")
    unset = AnalyzeTab()
    qtbot.addWidget(unset)
    _show(qtbot, unset)
    assert check.calls == [] and unset._form_state.track_local == "unset"


@pytest.mark.parametrize("saved, state", [("", "unset"), ("/no such/python", "not_ready")])
def test_the_first_state_is_what_a_stat_says(qtbot, monkeypatch, check, saved, state):
    import analyze.run_footer
    from analyze.tab import AnalyzeTab

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    tracking_local.save_python(saved)
    built = AnalyzeTab()
    qtbot.addWidget(built)
    assert built._form_state.track_local == state
    assert built._form_state.track_local_result.path == saved
    assert check.calls == []


def test_a_missing_file_is_reported_without_starting_a_process(tab, qtbot, check, tmp_path):
    path = str(tmp_path / "gone dir" / "python")
    tracking_local.save_python(path)
    running = _python(tmp_path)
    _set(tab, "ready", _ready(running))
    tab._check_local_tracking()
    _pump(qtbot)
    assert check.calls == []
    assert _card(tab) == _row(f"There is no file at {path}.", "failure", FIX)


def test_a_missing_file_drops_the_check_still_running(tab, qtbot, check, tmp_path):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    tab._check_local_tracking()
    qtbot.waitUntil(lambda: len(check.calls) == 1)
    tracking_local.save_python("")
    tab._check_local_tracking()
    check.answer(0, _ready(path))
    _pump(qtbot)
    assert tab._form_state.track_local == "unset" and check.calls[0]["cancel"].is_set()


def test_a_deleted_form_ends_its_check(qtbot, monkeypatch, check, tmp_path):
    import analyze.run_footer
    from analyze.tab import AnalyzeTab

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    path = _python(tmp_path)
    tracking_local.save_python(path)
    built = AnalyzeTab()
    built._check_local_tracking()
    qtbot.waitUntil(lambda: len(check.calls) == 1)
    shiboken6.delete(built)
    assert check.calls[0]["cancel"].is_set()
    check.answer(0, _ready(path))
    _pump(qtbot)


@pytest.mark.parametrize("mode, expected", [
    ("ilp", ("Optimised (ILP) linking is not installed in the Python chosen for local tracking.", "attention", FIX)),
    ("greedy", (READY, "", SETTINGS)),
])
def test_ilp_without_motile_warns_and_greedy_does_not(tab, mode, expected):
    other = "greedy" if mode == "ilp" else "ilp"
    _set(tab, "ready", _ready("p", versions={}, missing=("motile",)), track_on=True, track_mode=other)
    tab._track_mode_combo.setCurrentIndex(tab._track_mode_combo.findData(mode))
    line, tone, button = expected
    assert _card(tab) == _row(line, tone, button)
