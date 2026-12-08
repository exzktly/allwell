"""Row L6: the round trip's session, driven through the page's real *Correct tracks* menu.

Every case builds the Tracking page with ``tests/_minimal_shell.py::build_page``, presses the real menu action, and
reads what a person reads: the status line, the failure notice, the menu. The outside process is a ``FakeProcess``
assigned to ``RoundTrip.process_factory`` (it records what it was started with and emits the signals the test tells
it to), except in the last two cases, which start a real ``QProcess`` on a stub Python script written to the test's
scratch folder; no test starts Motile Tracker or any window. ``run_off_thread`` is made synchronous, as the feature's
other tests do.

The send action's sentences 5 and 6 (row L5, sentence 5: a session is open; sentence 6: a return is waiting) are
asserted here, where the states they read are made. The notice that offers a return is row L7's, so a return that is
waiting is read here from the state and the status line.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import time

import pytest
from PySide6.QtCore import QObject, QProcess, Signal

from review.features.tracking import _roundtrip_controller as rc
from review.features.tracking._motile_env import VERIFIED_MOTILE_TRACKER, MotileCheck, launcher_path
from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

np = pytest.importorskip("numpy")
tifffile = pytest.importorskip("tifffile")

GOOD = MotileCheck(True, f"Motile Tracker {VERIFIED_MOTILE_TRACKER} found.", {})
SEND = "Correct {} · field {} in Motile Tracker"
PYTHON = "/stub/motile/python"
CANCEL = "Cancel the Motile Tracker session"


class FakeProcess(QObject):
    """What ``QProcess`` is to the controller, minus the process: it records the calls and emits what it is told."""

    started = Signal()
    errorOccurred = Signal(QProcess.ProcessError)      # noqa: N815 — Qt naming
    finished = Signal(int, QProcess.ExitStatus)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.calls: list = []
        self.running = False
        self.stubborn = False                       # ignores terminate(): waitForFinished says it is still running
        self.error_text = ""
        self.env = self.cwd = self.mode = self.output_file = self.start_args = None
        self.bundle_json_when_started = None
        self.status_when_started = None
        self.status_label = None
        self.finished.connect(lambda *_a: setattr(self, "running", False))      # a process that finished is not running

    def setProcessEnvironment(self, env) -> None:      # noqa: N802
        self.env = env

    def setWorkingDirectory(self, path) -> None:      # noqa: N802
        self.cwd = path

    def setProcessChannelMode(self, mode) -> None:    # noqa: N802
        self.mode = mode

    def setStandardOutputFile(self, path) -> None:    # noqa: N802
        self.output_file = path

    def start(self, program, arguments) -> None:
        self.start_args = (program, list(arguments))
        self.bundle_json_when_started = os.path.isfile(os.path.join(self.cwd, "bundle.json"))
        if self.status_label is not None:
            self.status_when_started = self.status_label.text()
        self.running = True

    def terminate(self) -> None:
        self.calls.append("terminate")
        if not self.stubborn:
            self.running = False

    def kill(self) -> None:
        self.calls.append("kill")
        self.running = False

    def state(self):
        return QProcess.Running if self.running else QProcess.NotRunning

    def waitForFinished(self, msecs) -> bool:         # noqa: N802
        self.calls.append(("wait", msecs))
        return not self.running

    def errorString(self) -> str:                      # noqa: N802
        return self.error_text


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    """A synchronous ``run_off_thread``, a fresh tracks memo, and Motile Tracker's Python stubbed to a fixed path."""
    import core.worker_bridge as bridge
    from review.data import track_store

    def run_now(fn, *, on_done, on_failed=None, **_kw):
        try:
            result = fn()
        except Exception as exc:                        # what the real bridge turns into ``on_failed(str(exc))``
            if on_failed is not None:
                on_failed(str(exc))
        else:
            on_done(result)
        return object()

    monkeypatch.setattr(bridge, "run_off_thread", run_now)
    monkeypatch.setattr(rc.RoundTrip, "motile_python", property(lambda self: PYTHON))
    # Preparing a field caps its stacks at half the memory still available (pipeline.tracking.stack_limit_bytes).
    # Read from this machine, that is whatever the other test workers have left: under a parallel run it fell to
    # 0.0 GB and the bundle was refused for a reason no test here is about. Pin it, so every test sees a machine
    # with room for its small fields.
    from pipeline import nanowell_parallel
    monkeypatch.setattr(nanowell_parallel, "memory_available", lambda *a, **k: 64 * 2**30)
    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _page(qtbot, tmp_path, *, selected=("A02",), prebuilt=None, **kwargs):
    kwargs.setdefault("wells", ("A01", "A02", "B01"))
    ds = build_tracked_dataset(tmp_path / "ds", with_images=True, **kwargs)
    if prebuilt is not None:
        prebuilt(ds)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    ctx.state.dataset.in_dir = ds.in_dir                # load_dataset leaves it unset
    ctx.state.selection.selected_wells = set(selected)
    from review.features.tracking._roundtrip_controller import MOTILE, set_editor_preference

    set_editor_preference(MOTILE)                       # these cases are about the Motile Tracker action leading the button
    rt = ctx.widgets.get("_tr_roundtrip")
    rt.check = GOOD
    return ctx, rt, ds


def _fake(rt, ctx):
    """Make the controller's processes ``FakeProcess``es; returns the list of those it has started."""
    made: list[FakeProcess] = []

    def factory(parent):
        proc = FakeProcess(parent)
        proc.status_label = ctx.widgets.get("_tr_status")
        made.append(proc)
        return proc

    rt.process_factory = factory
    return made


def _actions(ctx):
    menu = ctx.widgets.get("_tr_correct_btn").menu()
    menu.aboutToShow.emit()                              # what pressing the button does before the menu is drawn
    return {a.text(): a for a in menu.actions()}


def _press_send(ctx):
    actions = _actions(ctx)
    [text] = [t for t in actions if t.startswith("Correct ") and t.endswith("in Motile Tracker")]
    actions[text].trigger()


def _status(ctx) -> str:
    return ctx.widgets.get("_tr_status").text()


def _bundle(ds, name="A02_001"):
    return ds.out_dir / ".aw_roundtrip" / name


def _write_return(bundle, *, session=None) -> None:
    """What the launcher writes when the user presses *Send back*: ``done.json`` last, repeating the session."""
    sent = json.loads((bundle / "bundle.json").read_text())
    folder = bundle / "returned"
    folder.mkdir(exist_ok=True)
    (folder / "links.csv").write_text("node_id,t,parent_node_id\n")
    rows, cols = sent["shape_px"]
    tifffile.imwrite(folder / "labels.tif", np.zeros((len(sent["timepoints"]), rows, cols), dtype=np.int32))
    (folder / "done.json").write_text(json.dumps({"session": session or sent["session"]}))


def _settle(qtbot, rt, state, timeout_ms=5000):
    """Wait for *rt* to reach *state*, then assert it: a session that does not gets the state it is in in the message,
    not a timeout."""
    waited = 0
    while rt.state != state and waited < timeout_ms:
        qtbot.wait(10)
        waited += 10
    assert rt.state == state


def _open_session(qtbot, tmp_path, **kwargs):
    ctx, rt, ds = _page(qtbot, tmp_path, **kwargs)
    made = _fake(rt, ctx)
    _press_send(ctx)
    [proc] = made
    proc.started.emit()
    return ctx, rt, ds, proc


# --- sending ------------------------------------------------------------------------------------------------


def test_pressing_the_action_starts_the_process_with_the_exact_arguments_after_the_bundle_is_written(qtbot, tmp_path):
    ctx, rt, ds = _page(qtbot, tmp_path)
    made = _fake(rt, ctx)
    _press_send(ctx)
    [proc] = made
    bundle = _bundle(ds)
    assert proc.start_args == (PYTHON, [str(launcher_path()), str(bundle)])
    assert proc.bundle_json_when_started is True            # the bundle was complete when the process was started
    assert proc.cwd == str(bundle)
    assert proc.output_file == str(bundle / "launcher.log")
    assert proc.mode == QProcess.MergedChannels
    assert not proc.env.contains("QT_QPA_PLATFORM")         # the suite runs offscreen; napari cannot
    assert proc.env.value("PYTHONUNBUFFERED") == "1"
    assert sorted(p.name for p in bundle.iterdir()) == ["bundle.json", "labels.tif", "links.csv", "nuclear.tif"]
    assert rt.state == "starting"


def test_the_status_line_says_preparing_while_starting_and_open_once_started(qtbot, tmp_path):
    ctx, rt, _ds = _page(qtbot, tmp_path)
    made = _fake(rt, ctx)
    _press_send(ctx)
    [proc] = made
    assert proc.status_when_started == "Preparing A02 · field 001 for Motile Tracker…"
    assert rt.state == "starting"
    proc.started.emit()
    assert rt.state == "open"
    assert _status(ctx) == ("A02 · field 001 is open in Motile Tracker. "
                            "Press Send back to All-Well there when you are done.")


def test_the_launcher_attribute_is_what_the_process_is_started_with(qtbot, tmp_path):
    ctx, rt, ds = _page(qtbot, tmp_path)
    made = _fake(rt, ctx)
    rt.launcher = tmp_path / "other_launcher.py"
    _press_send(ctx)
    assert made[0].start_args == (PYTHON, [str(tmp_path / "other_launcher.py"), str(_bundle(ds))])


def test_a_stale_bundle_folder_is_emptied_before_the_new_bundle_is_written(qtbot, tmp_path):
    def stale(ds):
        folder = _bundle(ds)
        folder.mkdir(parents=True)
        (folder / "old.txt").write_text("left by an earlier session")
        (folder / "returned").mkdir()
        (folder / "returned" / "links.csv").write_text("partial")        # a return with no done.json is not one

    ctx, rt, ds = _page(qtbot, tmp_path, prebuilt=stale)
    _fake(rt, ctx)
    _press_send(ctx)
    assert sorted(p.name for p in _bundle(ds).iterdir()) == ["bundle.json", "labels.tif", "links.csv", "nuclear.tif"]
    assert rt.state == "starting"


def test_a_second_press_while_the_session_is_open_starts_nothing(qtbot, tmp_path):
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    made = []
    rt.process_factory = lambda parent: made.append(parent)       # would be called by a second start
    before = (sorted(_bundle(ds).iterdir()), (_bundle(ds) / "bundle.json").read_bytes())
    rt.send_field("A02", "001")                                    # the slot, past the menu's own disabling
    _press_send(ctx)                                               # the real action, which is disabled
    assert made == []
    assert (sorted(_bundle(ds).iterdir()), (_bundle(ds) / "bundle.json").read_bytes()) == before
    assert rt.state == "open" and proc.calls == []


def test_a_return_waiting_in_the_folder_is_offered_again_and_nothing_is_written(qtbot, tmp_path):
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    _write_return(_bundle(ds))
    proc.finished.emit(0, QProcess.NormalExit)
    assert rt.state == "returned"
    rt.state = "idle"                                                # as the apply or discard of row L7 will leave it
    made = _fake(rt, ctx)
    listing = sorted(str(p.relative_to(_bundle(ds))) for p in _bundle(ds).rglob("*"))
    manifest = (_bundle(ds) / "bundle.json").read_bytes()
    _press_send(ctx)
    assert made == []                                                # no process
    assert sorted(str(p.relative_to(_bundle(ds))) for p in _bundle(ds).rglob("*")) == listing
    assert (_bundle(ds) / "bundle.json").read_bytes() == manifest
    assert rt.state == "returned"
    assert _status(ctx) == "Corrections for A02 · field 001 came back from Motile Tracker."


# --- failing ------------------------------------------------------------------------------------------------


def _notice(ctx):
    return ctx.widgets.get("_tr_session_notice")


def _expect_failed(ctx, rt, lead, text):
    assert rt.state == "failed"
    notice = _notice(ctx)
    assert not notice.isHidden()
    assert (notice.severity(), notice.lead(), notice.text()) == ("failure", lead, text)
    assert notice.close_button() is not None and notice.close_button().toolTip() == "Dismiss"


def test_a_bundle_the_writer_refuses_fails_with_the_writers_sentence_and_starts_nothing(qtbot, tmp_path):
    def no_token(ds):
        path = ds.out_dir / "tracks" / "A02_record.json"
        record = json.loads(path.read_text())
        del record["provenance"]["nuclear_token"]
        path.write_text(json.dumps(record))

    ctx, rt, _ds = _page(qtbot, tmp_path, prebuilt=no_token)
    made = _fake(rt, ctx)
    _press_send(ctx)
    assert made == []
    _expect_failed(ctx, rt, "The field could not be prepared for Motile Tracker.",
                   "The tracking record of A02 does not say how its images are named, so the field cannot be sent.")


def test_a_process_that_cannot_start_fails_with_its_path_and_the_systems_reason(qtbot, tmp_path):
    ctx, rt, _ds = _page(qtbot, tmp_path)
    made = _fake(rt, ctx)
    _press_send(ctx)
    [proc] = made
    proc.error_text = "No such file or directory"
    proc.errorOccurred.emit(QProcess.FailedToStart)
    _expect_failed(ctx, rt, "Motile Tracker could not be started.", f"{PYTHON}: No such file or directory")


def test_a_window_closed_with_exit_code_0_and_no_return_says_nothing_was_sent(qtbot, tmp_path):
    ctx, rt, _ds, proc = _open_session(qtbot, tmp_path)
    proc.finished.emit(0, QProcess.NormalExit)
    _expect_failed(ctx, rt, "Motile Tracker was closed without sending anything back.", "Nothing was changed.")


def test_another_exit_shows_the_launchers_own_error_and_the_log_path(qtbot, tmp_path):
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    bundle = _bundle(ds)
    (bundle / "launcher_error.json").write_text(json.dumps(
        {"stage": "import", "message": "napari could not be imported", "traceback": "Traceback ..."}))
    (bundle / "launcher.log").write_text("a line of the log that must not be shown\n")
    proc.finished.emit(3, QProcess.NormalExit)
    _expect_failed(ctx, rt, "The Motile Tracker session failed.",
                   f"napari could not be imported\nThe full log is {bundle / 'launcher.log'}.")


def test_with_no_error_file_the_notice_holds_the_last_ten_lines_of_the_log_and_not_the_first_two(qtbot, tmp_path):
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    bundle = _bundle(ds)
    (bundle / "launcher.log").write_text("".join(f"log line {i}\n" for i in range(1, 13)))
    proc.finished.emit(1, QProcess.NormalExit)
    tail = "\n".join(f"log line {i}" for i in range(3, 13))
    _expect_failed(ctx, rt, "The Motile Tracker session failed.", f"{tail}\nThe full log is {bundle / 'launcher.log'}.")
    assert "log line 1\n" not in _notice(ctx).text() and "log line 2\n" not in _notice(ctx).text()


def test_a_process_that_crashes_is_a_failure_even_when_its_code_reads_0(qtbot, tmp_path):
    ctx, rt, _ds, proc = _open_session(qtbot, tmp_path)
    proc.finished.emit(0, QProcess.CrashExit)
    assert rt.state == "failed"
    assert _notice(ctx).lead() == "The Motile Tracker session failed."


def test_a_return_of_another_session_fails_with_the_readers_sentence(qtbot, tmp_path):
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    _write_return(_bundle(ds), session="0" * 32)
    proc.finished.emit(0, QProcess.NormalExit)
    _expect_failed(ctx, rt, "The corrections could not be read.",
                   "The returned files do not belong to this bundle and were not read.")


def test_dismissing_the_failure_returns_to_idle_and_leaves_the_folder(qtbot, tmp_path):
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    proc.finished.emit(0, QProcess.NormalExit)
    assert rt.state == "failed"
    _notice(ctx).close_button().click()
    assert rt.state == "idle"
    assert _notice(ctx).isHidden()
    assert (_bundle(ds) / "bundle.json").is_file()
    assert list(_actions(ctx)) == [SEND.format("A02", "001"), "Correct A02 · field 001 in All-Well…",
                                   "Set Motile Tracker location…", "Default editor: All-Well", "Default editor: Motile Tracker"]


# --- the return ---------------------------------------------------------------------------------------------


def test_a_return_written_while_the_process_runs_is_found_by_the_timer_with_no_finished(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "POLL_INTERVAL_MS", 10)
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    assert rt.state == "open"
    _write_return(_bundle(ds))
    _settle(qtbot, rt, "returned")
    assert proc.calls == []
    assert _status(ctx) == "Corrections for A02 · field 001 came back from Motile Tracker."


def test_a_return_is_found_when_the_process_finishes_before_the_timer_ticks(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "POLL_INTERVAL_MS", 600_000)
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    _write_return(_bundle(ds))
    proc.finished.emit(0, QProcess.NormalExit)
    assert rt.state == "returned"


# --- cancelling, quitting, changing dataset ------------------------------------------------------------------


def test_cancel_terminates_then_kills_a_process_that_stays_and_keeps_the_folder(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "KILL_AFTER_MS", 10)
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    proc.stubborn = True
    _actions(ctx)[CANCEL].trigger()
    assert proc.calls == ["terminate"]
    assert rt.state == "idle"
    assert _status(ctx) == "The Motile Tracker session for A02 · field 001 was cancelled. Nothing was changed."
    qtbot.wait(100)
    assert proc.calls == ["terminate", "kill"]
    assert (_bundle(ds) / "bundle.json").is_file()
    proc.finished.emit(0, QProcess.NormalExit)                     # a late exit of the cancelled process changes nothing
    assert rt.state == "idle"
    assert ctx.widgets.get_or_none("_tr_session_notice") is None


def test_cancel_does_not_kill_a_process_that_ended_when_asked(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "KILL_AFTER_MS", 10)
    ctx, rt, _ds, proc = _open_session(qtbot, tmp_path)
    rt.cancel()
    qtbot.wait(100)
    assert proc.calls == ["terminate"]


def test_cancel_before_the_process_exists_ends_the_session_and_drops_the_bundle_that_lands(qtbot, tmp_path, monkeypatch):
    import core.worker_bridge as bridge

    landing = {}
    monkeypatch.setattr(bridge, "run_off_thread", lambda fn, *, on_done, on_failed=None, **kw:
                        landing.update(done=on_done, job=fn) or object())
    ctx, rt, _ds = _page(qtbot, tmp_path)
    made = _fake(rt, ctx)
    _press_send(ctx)
    assert rt.state == "starting"
    _actions(ctx)[CANCEL].trigger()
    assert rt.state == "idle"
    landing["done"](landing["job"]())                              # the writer finishes after the cancel
    assert made == [] and rt.state == "idle"


def test_a_dataset_change_with_a_running_process_terminates_and_waits_for_it(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    controller.tr_on_dataset_loaded(ctx)
    assert proc.calls == ["terminate", ("wait", rc.SHUTDOWN_WAIT_MS)]
    assert rt.state == "idle"
    assert (_bundle(ds) / "bundle.json").is_file()


def test_shutdown_kills_a_process_that_does_not_end_in_time(qtbot, tmp_path):
    _ctx, rt, _ds, proc = _open_session(qtbot, tmp_path)
    proc.stubborn = True
    rt.shutdown()
    assert proc.calls == ["terminate", ("wait", rc.SHUTDOWN_WAIT_MS), "kill", ("wait", rc.SHUTDOWN_WAIT_MS)]


def test_quitting_the_application_shuts_the_session_down(qtbot, tmp_path):
    """``shutdown`` is connected to ``aboutToQuit`` (asserted by disconnecting it: the shared application is not made
    to quit), and what it does is terminate and wait."""
    from PySide6.QtWidgets import QApplication

    _ctx, rt, _ds, proc = _open_session(qtbot, tmp_path)
    try:
        connected = QApplication.instance().aboutToQuit.disconnect(rt.shutdown)
    except (RuntimeError, TypeError):
        connected = False
    assert connected is True
    rt.shutdown()
    assert proc.calls[:1] == ["terminate"]


# --- a return found again ------------------------------------------------------------------------------------


def _leave_a_return(ds, name="A02_001", well="A02", fov="001"):
    folder = ds.out_dir / ".aw_roundtrip" / name
    (folder / "returned").mkdir(parents=True)
    (folder / "bundle.json").write_text(json.dumps({"well": well, "fov": fov, "session": "a" * 32}))
    (folder / "returned" / "done.json").write_text(json.dumps({"session": "a" * 32}))


def test_a_page_built_on_a_dataset_that_holds_a_return_enters_returned_without_a_press(qtbot, tmp_path):
    ctx, rt, ds = _page(qtbot, tmp_path, prebuilt=_leave_a_return)
    assert (rt.state, rt.well, rt.fov, rt.bundle) == ("returned", "A02", "001", _bundle(ds))
    assert _status(ctx) == "Corrections for A02 · field 001 came back from Motile Tracker."


def test_the_first_return_in_name_order_is_offered_and_a_folder_with_none_is_left_alone(qtbot, tmp_path):
    def several(ds):
        _leave_a_return(ds, "B01_001", "B01", "001")
        _leave_a_return(ds, "A02_002", "A02", "002")
        (ds.out_dir / ".aw_roundtrip" / "A01_001").mkdir()           # sent and never returned: nothing to offer

    _ctx, rt, ds = _page(qtbot, tmp_path, prebuilt=several)
    assert (rt.well, rt.fov) == ("A02", "002")
    assert (ds.out_dir / ".aw_roundtrip" / "A01_001").is_dir()


def test_a_return_that_arrives_after_the_page_was_built_is_found_when_a_dataset_is_loaded(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, rt, ds = _page(qtbot, tmp_path)
    assert rt.state == "idle"
    _leave_a_return(ds)
    controller.tr_on_dataset_loaded(ctx)
    assert (rt.state, rt.well, rt.fov) == ("returned", "A02", "001")


def test_a_return_that_names_no_field_is_not_offered(qtbot, tmp_path):
    def nameless(ds):
        _leave_a_return(ds)
        (ds.out_dir / ".aw_roundtrip" / "A02_001" / "bundle.json").write_text("not json")

    _ctx, rt, _ds = _page(qtbot, tmp_path, prebuilt=nameless)
    assert rt.state == "idle"


# --- the send action's sentences 5 and 6 --------------------------------------------------------------------


def _disabled_with(ctx, sentence):
    send = [a for t, a in _actions(ctx).items() if t.startswith("Correct ") and t.endswith("in Motile Tracker")][0]
    assert not send.isEnabled()
    assert send.toolTip() == sentence
    assert ctx.widgets.get("_tr_correct_btn").toolTip() == sentence


def test_sentence_5_names_the_open_field_whichever_field_is_the_target(qtbot, tmp_path):
    from review.data import track_join

    ctx, rt, _ds, _proc = _open_session(qtbot, tmp_path, selected=("A02", "B01"))
    sentence = "A02 · field 001 is open in Motile Tracker. Send it back from there, or cancel the session."
    _disabled_with(ctx, sentence)
    table = track_join.load_for(ctx, "B01").table
    ctx.state.feature_slice("tracking").focus = (
        "B01", int(table.loc[table["fov"].astype(str) == "002", "track_id"].iloc[0]))
    assert [t for t in _actions(ctx) if t.startswith("Correct ") and t.endswith("in Motile Tracker")] == [SEND.format("B01", "002")]
    _disabled_with(ctx, sentence)
    assert rt.state == "open"


def test_sentence_5_also_holds_while_the_bundle_is_being_prepared(qtbot, tmp_path):
    ctx, rt, _ds = _page(qtbot, tmp_path)
    _fake(rt, ctx)
    _press_send(ctx)
    assert rt.state == "starting"
    _disabled_with(ctx, "A02 · field 001 is open in Motile Tracker. Send it back from there, or cancel the session.")


def test_sentence_6_names_the_field_whose_corrections_are_waiting(qtbot, tmp_path):
    ctx, rt, _ds = _page(qtbot, tmp_path, prebuilt=_leave_a_return)
    assert rt.state == "returned"
    _disabled_with(ctx, "Corrections for A02 · field 001 came back and are waiting. Apply or discard them first.")


def test_a_failed_session_does_not_disable_sending_again(qtbot, tmp_path):
    ctx, rt, _ds, proc = _open_session(qtbot, tmp_path)
    proc.finished.emit(0, QProcess.NormalExit)
    assert rt.state == "failed"
    send = [a for t, a in _actions(ctx).items() if t.startswith("Correct ") and t.endswith("in Motile Tracker")][0]
    assert send.isEnabled()


# --- the real QProcess --------------------------------------------------------------------------------------

_STUB = '''\
import json, sys
from pathlib import Path
import numpy as np
import tifffile

bundle = Path(sys.argv[1])
sent = json.loads((bundle / "bundle.json").read_text())
print("stub launcher ran on " + bundle.name, flush=True)
out = bundle / "returned"
out.mkdir()
(out / "links.csv").write_text("node_id,t,parent_node_id\\n")
rows, cols = sent["shape_px"]
tifffile.imwrite(out / "labels.tif", np.zeros((len(sent["timepoints"]), rows, cols), dtype=np.int32))
(out / "done.json").write_text(json.dumps({"session": sent["session"]}))
'''


@pytest.mark.skipif(sys.platform == "win32", reason="the stub is run by path with the test's own interpreter")
def test_a_real_process_that_sends_a_return_reaches_returned_and_its_output_is_in_the_log(qtbot, tmp_path, monkeypatch):
    stub = tmp_path / "stub_launcher.py"
    stub.write_text(_STUB)
    monkeypatch.setattr(rc.RoundTrip, "motile_python", property(lambda self: sys.executable))
    monkeypatch.setattr(rc, "POLL_INTERVAL_MS", 20)
    ctx, rt, ds = _page(qtbot, tmp_path)
    rt.launcher = stub
    _press_send(ctx)
    _settle(qtbot, rt, "returned", timeout_ms=20_000)
    assert "stub launcher ran on A02_001" in (_bundle(ds) / "launcher.log").read_text()
    assert _status(ctx) == "Corrections for A02 · field 001 came back from Motile Tracker."


@pytest.mark.skipif(sys.platform == "win32", reason="the stub is a shell script")
def test_a_real_process_that_exits_1_fails_and_names_what_it_printed(qtbot, tmp_path, monkeypatch):
    stub = tmp_path / "failing_python"
    stub.write_text("#!/bin/sh\necho 'napari is not here'\nexit 1\n")
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(rc.RoundTrip, "motile_python", property(lambda self: str(stub)))
    ctx, rt, ds = _page(qtbot, tmp_path)
    _press_send(ctx)
    _settle(qtbot, rt, "failed", timeout_ms=20_000)
    assert _notice(ctx).text() == f"napari is not here\nThe full log is {_bundle(ds) / 'launcher.log'}."


def test_a_real_process_that_cannot_start_fails_with_the_systems_reason(qtbot, tmp_path, monkeypatch):
    missing = str(tmp_path / "no" / "python")
    monkeypatch.setattr(rc.RoundTrip, "motile_python", property(lambda self: missing))
    ctx, rt, _ds = _page(qtbot, tmp_path)
    _press_send(ctx)
    _settle(qtbot, rt, "failed")
    assert _notice(ctx).lead() == "Motile Tracker could not be started."
    assert _notice(ctx).text().startswith(f"{missing}: ") and len(_notice(ctx).text()) > len(missing) + 2


# --- a session that ends badly leaves nothing running ------------------------------------------------------------

_SLEEPER = """\
import json, sys, time
from pathlib import Path
out = Path(sys.argv[1]) / "returned"
out.mkdir()
(out / "done.json").write_text(json.dumps({"session": "0" * 32}))      # not this bundle's session
time.sleep(30)
"""

_SLEEP_ONLY = "import time\ntime.sleep(30)\n"


def _recording_qprocess(rt):
    made = []

    def factory(parent):
        proc = QProcess(parent)
        made.append(proc)
        return proc

    rt.process_factory = factory
    return made


def _wait_until(qtbot, predicate, timeout_ms=10_000):
    waited = 0
    while not predicate() and waited < timeout_ms:
        qtbot.wait(20)
        waited += 20


def _ended(proc) -> bool:
    import shiboken6

    return not shiboken6.isValid(proc) or proc.state() == QProcess.NotRunning


def _pid_gone(pid) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


@pytest.mark.skipif(sys.platform == "win32", reason="the stub is run by path with the test's own interpreter")
def test_a_return_rejected_during_a_live_session_ends_the_process_that_is_still_running(qtbot, tmp_path, monkeypatch):
    stub = tmp_path / "sleeper.py"
    stub.write_text(_SLEEPER)
    monkeypatch.setattr(rc.RoundTrip, "motile_python", property(lambda self: sys.executable))
    monkeypatch.setattr(rc, "POLL_INTERVAL_MS", 20)
    ctx, rt, _ds = _page(qtbot, tmp_path)
    rt.launcher = stub
    made = _recording_qprocess(rt)
    _press_send(ctx)
    try:
        _settle(qtbot, rt, "failed", timeout_ms=20_000)
        assert _notice(ctx).text() == "The returned files do not belong to this bundle and were not read."
        _wait_until(qtbot, lambda: _ended(made[0]))
        assert _ended(made[0])
    finally:
        if made and not _ended(made[0]):
            made[0].kill()
            made[0].waitForFinished(3000)


def test_pressing_again_while_a_cancelled_process_still_runs_starts_nothing(qtbot, tmp_path):
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    proc.stubborn = True
    rt.cancel()
    assert rt.state == "idle" and proc.running
    made = _fake(rt, ctx)
    _press_send(ctx)
    rt.send_field("A02", "001")
    assert made == []
    assert _status(ctx) == rc.STILL_CLOSING
    _disabled_with(ctx, rc.STILL_CLOSING)
    proc.kill()                                                    # once it has ended, sending is allowed again
    _press_send(ctx)
    assert len(made) == 1


def test_a_return_that_lands_between_the_press_and_the_bundle_job_is_not_removed(qtbot, tmp_path, monkeypatch):
    import core.worker_bridge as bridge

    landing = {}
    monkeypatch.setattr(bridge, "run_off_thread", lambda fn, *, on_done, on_failed=None, **kw:
                        landing.update(done=on_done, job=fn) or object())
    ctx, rt, ds = _page(qtbot, tmp_path)
    made = _fake(rt, ctx)
    _press_send(ctx)
    assert rt.state == "starting" and len(rt._jobs) == 1            # the job's bridge is held while it runs
    (_bundle(ds) / "returned").mkdir(parents=True)
    (_bundle(ds) / "returned" / "done.json").write_text(json.dumps({"session": "a" * 32}))
    landing["done"](landing["job"]())                              # the worker runs now, after the return arrived
    assert (_bundle(ds) / "returned" / "done.json").is_file()
    assert made == []
    assert rt.state == "returned"


def test_the_bridge_of_a_job_is_dropped_when_its_result_lands(qtbot, tmp_path, monkeypatch):
    import core.worker_bridge as bridge

    class Bridge:
        pass

    held = []

    def deferred(fn, *, on_done, on_failed=None, **kw):
        held.append((fn, on_done))
        return Bridge()

    ctx, rt, _ds = _page(qtbot, tmp_path)
    _fake(rt, ctx)
    monkeypatch.setattr(bridge, "run_off_thread", deferred)
    _press_send(ctx)
    assert len(rt._jobs) == 1
    fn, on_done = held[0]
    on_done(fn())
    assert rt._jobs == []


def test_a_return_that_is_gone_when_read_after_the_process_ended_fails_and_does_not_poll_a_dead_process(
        qtbot, tmp_path, monkeypatch):
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    _write_return(_bundle(ds))
    monkeypatch.setattr(rc.bundle_compute, "read_returned", lambda _bundle: None)
    proc.finished.emit(0, QProcess.NormalExit)
    _expect_failed(ctx, rt, "Motile Tracker was closed without sending anything back.", "Nothing was changed.")
    assert not rt._poll.isActive()


def test_the_return_a_live_session_read_is_kept_for_the_comparison(qtbot, tmp_path):
    ctx, rt, ds, proc = _open_session(qtbot, tmp_path)
    _write_return(_bundle(ds))
    proc.finished.emit(0, QProcess.NormalExit)
    assert rt.state == "returned"
    assert rt.returned is not None
    sent = json.loads((_bundle(ds) / "bundle.json").read_text())
    assert rt.returned.done == {"session": sent["session"]}
    assert rt.returned.labels.shape == (len(sent["timepoints"]), *sent["shape_px"])


def test_the_next_waiting_return_is_offered_when_the_first_is_gone(qtbot, tmp_path):
    def two(ds):
        _leave_a_return(ds, "A02_001", "A02", "001")
        _leave_a_return(ds, "B01_001", "B01", "001")

    _ctx, rt, ds = _page(qtbot, tmp_path, prebuilt=two)
    assert (rt.well, rt.fov) == ("A02", "001")
    (_bundle(ds) / "returned" / "done.json").unlink()
    rt.state = "idle"
    assert rt.offer_waiting_return() is True
    assert (rt.state, rt.well, rt.fov) == ("returned", "B01", "001")
    (_bundle(ds, "B01_001") / "returned" / "done.json").unlink()
    rt.state = "idle"
    assert rt.offer_waiting_return() is False


# --- the status line has one owner ---------------------------------------------------------------------------


def test_the_status_line_joins_the_pages_summary_with_the_sessions_sentence_and_keeps_both(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, rt, _ds, proc = _open_session(qtbot, tmp_path)
    st = ctx.state.feature_slice("tracking")
    opened = "A02 · field 001 is open in Motile Tracker. Press Send back to All-Well there when you are done."
    assert _status(ctx) == opened and st.summary == ""
    st.summary = "1 well in 1 group"
    controller.refresh_status(ctx)
    assert _status(ctx) == f"1 well in 1 group · {opened}"
    st.summary = "2 wells in 1 group"                              # the page redraws: the session's sentence stays
    controller.refresh_status(ctx)
    assert _status(ctx) == f"2 wells in 1 group · {opened}"
    proc.finished.emit(0, QProcess.NormalExit)                     # a failure takes the session's sentence, not the page's
    assert rt.state == "failed"
    assert _status(ctx) == "2 wells in 1 group"
    st.summary = ""
    controller.refresh_status(ctx)
    assert _status(ctx) == ""


# --- the page is destroyed with a process running -------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="the stub is run by path with the test's own interpreter")
def test_deleting_the_page_with_a_live_process_raises_nothing_and_ends_the_process(qtbot, tmp_path, monkeypatch):
    import shiboken6

    stub = tmp_path / "sleep_only.py"
    stub.write_text(_SLEEP_ONLY)
    monkeypatch.setattr(rc.RoundTrip, "motile_python", property(lambda self: sys.executable))
    ctx, rt, _ds = _page(qtbot, tmp_path)
    rt.launcher = stub
    made = _recording_qprocess(rt)
    _press_send(ctx)
    _settle(qtbot, rt, "open", timeout_ms=20_000)
    pid = made[0].processId()
    assert pid > 0 and not _pid_gone(pid)
    with qtbot.capture_exceptions() as exceptions:
        shiboken6.delete(rt.page)
        qtbot.wait(200)
    assert exceptions == []
    deadline = time.monotonic() + 5
    while not _pid_gone(pid) and time.monotonic() < deadline:
        qtbot.wait(20)
    assert _pid_gone(pid)
