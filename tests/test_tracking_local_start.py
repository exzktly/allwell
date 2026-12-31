"""Starting, queueing and resuming a tracked run on this computer, from the real ``AnalyzeTab``.

A start is refused at once on what a ``stat`` of the chosen Python can say. A resume keeps its offer until the runner's
worker thread has checked that Python, so a refusal from there leaves the offer. Where the runner itself matters it is
the real one, with ``spawn_pipeline`` replaced and the stand-in interpreters of ``tests/_track_env_stub.py``.
"""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from analyze import tracking_local  # noqa: E402
from services import pipeline_runner as pr  # noqa: E402
from services import run_journal  # noqa: E402
from services.suspend_record import SuspendedRun, load_all, save  # noqa: E402
from tests import _track_env_stub as stub  # noqa: E402
from tests._analyze_tab import tab  # noqa: E402,F401 — a fixture, used by name
from tests._remotes import add_remote  # noqa: E402

NOT_SET_UP = ("Cell tracking cannot start: Local tracking has not been set up on this computer. Open Track cells on "
              "the Analyze form to fix it, choose a remote host, or untick Track cells.")
LOCAL_NOTE = ("[resume] A tracked run cannot add to a well part-way, so this one goes well by well: every well finished "
              "here under these settings is skipped, and every other well is analysed again in full and tracked.\n")


@pytest.fixture(autouse=True)
def _leaves_nothing_running(tmp_path):
    yield
    stub.end_all(tmp_path)


@pytest.fixture(autouse=True)
def _its_own_records(tmp_path, monkeypatch):
    """The suspend records and the run journal's index of this test alone."""
    import services.suspend_record

    monkeypatch.setattr(services.suspend_record, "record_path", lambda: tmp_path / "suspended_runs.json")
    monkeypatch.setattr(run_journal, "index_path", lambda: tmp_path / "run_index.json")


@pytest.fixture
def plate(tmp_path):
    folder = tmp_path / "plate" / "in"
    folder.mkdir(parents=True)
    (folder / "A01.zip").write_bytes(b"")
    return tmp_path / "plate"


@pytest.fixture
def form(tab, plate):  # noqa: F811
    """The form on *plate* with *Track cells* ticked, to run on this computer."""
    tab._input_edit.setText(str(plate / "in"))
    tab._form_state.track_on = True
    tab._form_binder.refresh()
    return tab


@pytest.fixture
def sent(form, monkeypatch) -> list:
    """What the runner was started with, as ``(options, keywords)``; the runner itself does nothing."""
    calls: list = []
    monkeypatch.setattr(form, "_set_running_ui_state", lambda **_k: None)
    monkeypatch.setattr(form._runner, "start", lambda _pipeline, opts, **kw: calls.append((dict(opts), kw)))
    return calls


def _logged(tab, monkeypatch) -> list:
    lines: list = []
    monkeypatch.setattr(tab, "_log_line", lambda text, tag="INFO": lines.append(text))
    return lines


def _with(tab, **opts):
    spec = tab._collect_run_spec()
    return dataclasses.replace(spec, opts={**spec.opts, **opts})


def _a_python(tmp_path) -> str:
    """A file that exists, saved as this computer's tracking Python."""
    path = tmp_path / "track env" / "python"
    path.parent.mkdir(exist_ok=True)
    path.write_text("")
    tracking_local.save_python(str(path))
    return str(path)


# ── refused at once ──────────────────────────────────────────────────────────

def test_a_queued_job_with_nothing_set_up_is_refused_at_once(form, sent, monkeypatch):
    spec = form.collect_spec()
    assert spec["opts"]["track"] == "greedy"
    reset: list = []
    monkeypatch.setattr(form, "_set_running_ui_state", lambda **k: reset.append(k))
    monkeypatch.setattr(form._run_log, "begin", lambda: reset.append("log"))
    finished: list = []
    form.jobFinished.connect(lambda *a: finished.append(a))

    form.start_from_queue(spec)

    assert finished == [(False, NOT_SET_UP, "")]
    assert sent == [] and reset == []


def test_a_saved_python_that_is_gone_is_refused_at_once(form, sent, tmp_path):
    path = str(tmp_path / "no such env" / "python")
    tracking_local.save_python(path)
    assert form.start_run(form._collect_run_spec()) == (
        "Cell tracking cannot start: There is no file at the chosen Python. Open Track cells on the Analyze form to "
        "fix it, choose a remote host, or untick Track cells.")
    assert sent == []


# ── the path stays out of the queue's saved file ─────────────────────────────

#: Each problem whose fact names the path, and what a refused job says of it.
PATH_FACTS = {
    "missing_file": "There is no file at the chosen Python.",
    "no_python_in_folder": "There is no Python in the chosen folder.",
    "could_not_start": "The chosen Python could not be started: said <tracking environment>/lib/x.so.",
    "timeout": "The chosen Python did not answer within 120 seconds.",
    "not_python": "The chosen Python is not a Python program.",
    "check_failed": "The chosen Python stopped before it answered: said <tracking environment>/lib/x.so.",
}
#: A problem that names no path, but whose reason is what the child said.
REASON_FACTS = {
    "import_failed": "torch is installed but could not be loaded: said <tracking environment>/lib/x.so.",
}


def test_every_fact_that_holds_a_path_is_tried():
    from services import tracking_env

    assert {code for code, text in tracking_env._FACTS.items() if "{path}" in text} == set(PATH_FACTS)


def _queued(form, state_dir, qtbot) -> str:
    """Run the form's tracked job through a real queue and return the message its row was left with."""
    from datasets.job_queue.controller import QueueBridge
    from services.job_queue import JobSpec

    state_dir.mkdir()
    bridge = QueueBridge(state_dir=state_dir)
    bridge.register("analyze", form)
    bridge.queue.add(JobSpec(id="a", kind="analyze", label="a", spec=form.collect_spec()))
    bridge.start()
    deadline = time.monotonic() + 20.0
    while bridge.queue.get("a").state in ("pending", "running") and time.monotonic() < deadline:
        form._poll_log()
        qtbot.wait(20)
    return bridge.queue.get("a").message


@pytest.mark.parametrize("code", [*PATH_FACTS, *REASON_FACTS])
def test_a_refused_job_s_saved_file_never_holds_the_path(form, tmp_path, qtbot, monkeypatch, code):
    from services import tracking_env

    env = tmp_path / "SECRET env"
    python = str(env / "bin" / "python")
    Path(python).parent.mkdir(parents=True)
    Path(python).write_text("")
    tracking_local.save_python(python)
    values = {"path": python, "seconds": "120", "package": "torch", "reason": f"said {env}/lib/x.so"}
    if code in REASON_FACTS:
        del values["path"]              # only the runner knows which Python this was
    monkeypatch.setattr(tracking_env, "check_local_tracking",
                        lambda path, **_kw: tracking_env.LocalTracking(path, tracking_env.Problem(code, values)))

    message = _queued(form, tmp_path / "state", qtbot)

    said = {**PATH_FACTS, **REASON_FACTS}[code]
    assert message.strip() == (f"Cell tracking cannot start: {said} Open Track cells on the Analyze form to fix it, "
                               "choose a remote host, or untick Track cells.")
    saved = [path.read_text(encoding="utf-8") for path in (tmp_path / "state").rglob("*") if path.is_file()]
    assert any(said.split(":")[0] in text for text in saved), "the queue saved no file to look in"
    assert not [text for text in saved if "SECRET" in text]


def test_a_job_refused_at_once_saves_no_path_either(form, tmp_path, qtbot):
    tracking_local.save_python(str(tmp_path / "SECRET env" / "python"))
    message = _queued(form, tmp_path / "state", qtbot)
    assert "There is no file at the chosen Python." in message
    assert not [p for p in (tmp_path / "state").rglob("*") if p.is_file() and "SECRET" in p.read_text("utf-8")]


def test_an_untracked_run_on_this_computer_needs_no_python(form, sent):
    assert form.start_run(_with(form, track="")) is None
    assert len(sent) == 1 and sent[0][0]["track"] == ""


def test_a_remote_run_is_neither_refused_nor_given_this_computer_s_python(form, sent, tmp_path, monkeypatch):
    import services.remote_config as remote_config

    add_remote(form, "bench-box")
    form._remote_cb.setCurrentIndex(form._remote_cb.findData("bench-box"))
    monkeypatch.setattr(remote_config, "get_remote", lambda name: remote_config.RemoteHost(name=name, ssh_alias=name))
    assert form.start_run(form._collect_run_spec()) is None, "refused for want of a local Python"
    _a_python(tmp_path)
    assert form.start_run(form._collect_run_spec()) is None
    assert [kw["local_track_python"] for _opts, kw in sent] == ["", ""]


# ── a queued job with both boxes ─────────────────────────────────────────────

def test_a_local_job_queued_with_both_runs_by_whole_wells(form, sent, tmp_path, monkeypatch):
    path = _a_python(tmp_path)
    logged = _logged(form, monkeypatch)

    assert form.start_run(_with(form, incremental=True)) is None

    opts, kw = sent[0]
    assert opts["incremental"] is False and opts["track"] == "greedy"
    assert kw["local_track_python"] == path and kw["on_checked"] is None
    assert logged.count(LOCAL_NOTE) == 1


def test_an_unfinished_run_behind_a_local_tracked_input_is_logged_with_the_local_note(form, monkeypatch):
    logged = _logged(form, monkeypatch)
    monkeypatch.setattr(type(form), "_input_has_unfinished_work", lambda self, raw: "an unfinished run")
    monkeypatch.setattr(type(form), "_unfinished_output_dirs", lambda self, raw: [])

    out = form.resume_aware_spec(form._collect_run_spec())

    assert not out.opts.get("incremental")
    assert logged == ["[resume] This input has an unfinished run behind it. " + LOCAL_NOTE[len("[resume] "):]]


# ── resuming ─────────────────────────────────────────────────────────────────

class _Proc:
    """A pipeline that ran, said nothing and failed, so its journal entry stays unfinished."""

    pid = 1
    returncode = 1
    stdout: tuple = ()

    def wait(self, timeout=None):
        return 1

    def poll(self):
        return 1


def _suspended(tab, plate) -> None:
    save(SuspendedRun(spec=tab.collect_spec(), input_dir=str(plate / "in"), output_dir=str(plate / "out"),
                      suspended_at=time.time()))
    tab.refresh_resume_banner()
    assert not tab._resume_banner.isHidden()


def _resume_to_the_end(tab, monkeypatch) -> list:
    """Resume through the real runner; return, for each pipeline it started, ``(arguments, suspend records left, the
    unfinished journal entries as (folder, dismissed))`` read while that pipeline was going."""
    spawned: list = []

    def _spawn(args):
        entries = [(e["output_dir"], bool(e.get("dismissed"))) for e in run_journal.unfinished_runs()]
        spawned.append((list(args), load_all(), entries))
        return _Proc()

    monkeypatch.setattr(pr, "spawn_pipeline", _spawn)
    tab._resume_suspended()
    assert tab._runner._thread is not None, "the run was not started"
    tab._runner._thread.join(30)
    assert not tab._runner._thread.is_alive()
    tab._poll_log()
    assert not tab._running
    return spawned


def test_a_refused_resume_is_still_offered(form, plate, tmp_path, monkeypatch):
    tracking_local.save_python(stub.checked(tmp_path / "track env", missing=["torch"]))
    _suspended(form, plate)

    assert _resume_to_the_end(form, monkeypatch) == []

    assert form._run_progress.error.startswith("Cell tracking cannot start: torch is not installed")
    assert [r.output_dir for r in load_all()] == [str(plate / "out")]
    offer = form._resumable()
    assert offer is not None and not offer.from_journal and offer.output_dir == str(plate / "out")
    assert not form._resume_banner.isHidden(), "the offer did not come back on screen"


def test_a_started_resume_is_no_longer_offered(form, plate, tmp_path, monkeypatch):
    python = stub.checked(tmp_path / "track env")
    tracking_local.save_python(python)
    _suspended(form, plate)

    spawned = _resume_to_the_end(form, monkeypatch)

    assert len(spawned) == 1
    args, suspended, entries = spawned[0]
    assert args[-2:] == ["--track_python", python]
    assert suspended == [] and load_all() == [], "the suspended run is still on offer"
    # The resumed run's own journal entry: an app killed now must still offer it, so it is not dismissed.
    assert entries == [(str(plate / "out"), False)]
    assert form._resumable().from_journal        # it failed, so it is offered in its turn


def test_a_resume_refused_at_once_keeps_its_offer(form, plate, sent, monkeypatch):
    import analyze.suspend

    said: list = []
    monkeypatch.setattr(analyze.suspend.QMessageBox, "critical", lambda _p, title, text: said.append((title, text)))
    _suspended(form, plate)

    form._resume_suspended()

    assert said == [("Could not resume", NOT_SET_UP)] and sent == []
    assert len(load_all()) == 1 and form._on_run_checked is None


def test_the_local_resume_headline_says_how_it_goes(form, plate, sent, tmp_path, monkeypatch):
    _a_python(tmp_path)
    _suspended(form, plate)
    logged = _logged(form, monkeypatch)

    form._resume_suspended()

    headline = [line for line in logged if line.startswith("\n[Resuming] ")]
    assert len(headline) == 1 and headline[0].endswith(LOCAL_NOTE[len("[resume] "):].strip() + "\n"), headline
    assert callable(sent[0][1]["on_checked"])
    assert len(load_all()) == 1, "forgotten before the runner said the run was going ahead"


@pytest.mark.parametrize("why", ["no tracking python", "busy", "input gone"])
def test_a_refused_start_leaves_no_callback_for_the_next_run(form, sent, tmp_path, monkeypatch, why):
    spec = form._collect_run_spec()
    called: list = []
    form._on_run_checked = lambda: called.append(True)
    with monkeypatch.context() as patch:
        if why != "no tracking python":
            _a_python(tmp_path)
        if why == "busy":
            patch.setattr(type(form._runner), "is_busy", property(lambda self: True))
        if why == "input gone":
            spec = _with(form, raw="")
        assert form.start_run(spec) is not None
    _a_python(tmp_path)

    assert form.start_run(form._collect_run_spec()) is None

    assert sent[-1][1]["on_checked"] is None and called == []


def test_a_job_stopped_during_the_check_is_cancelled_and_the_dashboard_says_stopped(form, tmp_path, qtbot, monkeypatch):
    from datasets.job_queue.controller import QueueBridge
    from services.job_queue import JobSpec, JobState

    python = stub.make_python(tmp_path / "track env", who={"sleep": 60})
    tracking_local.save_python(python)
    (tmp_path / "state").mkdir()
    bridge = QueueBridge(state_dir=tmp_path / "state")
    bridge.register("analyze", form)
    bridge.queue.add(JobSpec(id="a", kind="analyze", label="a", spec=form.collect_spec()))
    bridge.start()
    deadline = time.monotonic() + 10.0
    while not stub.pids(tmp_path / "track env") and time.monotonic() < deadline:
        form._poll_log()
        qtbot.wait(20)
    form._runner.stop()
    deadline = time.monotonic() + 20.0
    while bridge.queue.get("a").state in (JobState.PENDING, JobState.RUNNING) and time.monotonic() < deadline:
        form._poll_log()
        qtbot.wait(20)

    assert bridge.queue.get("a").state == JobState.CANCELLED
    assert form._dashboard.headline_text() == "Cancelled — stopped"


# ── a refused run and the card ───────────────────────────────────────────────

def _card_is_ready(tab, qtbot, python) -> None:
    """The card saying *Ready* for *python*, as a check found it earlier."""
    tracking_local.save_python(python)
    tab._check_local_tracking()
    qtbot.waitUntil(lambda: tab._form_state.track_local == "ready", timeout=10000)


def _to_the_end(tab) -> None:
    tab._runner._thread.join(30)
    assert not tab._runner._thread.is_alive()
    tab._poll_log()
    assert not tab._running


def _checks(monkeypatch) -> list:
    """Count the card's own checks, which still run."""
    real, started = tracking_local.LocalTrackingCheck.start, []

    def start(self, path):
        started.append(path)
        real(self, path)

    monkeypatch.setattr(tracking_local.LocalTrackingCheck, "start", start)
    return started


@pytest.mark.parametrize("queued", [False, True])
def test_a_run_the_check_refuses_updates_the_card(form, qtbot, tmp_path, monkeypatch, queued):
    python = stub.checked(tmp_path / "track env")
    _card_is_ready(form, qtbot, python)
    stub.checked(tmp_path / "track env", missing=["torch"])         # removed since
    started = _checks(monkeypatch)
    if queued:
        form.start_from_queue(form.collect_spec())
    else:
        assert form.start_run(form._collect_run_spec()) is None

    _to_the_end(form)

    assert form._run_progress.error.startswith("Cell tracking cannot start: torch is not installed")
    assert started == [python]
    qtbot.waitUntil(lambda: not form._local_check.running, timeout=10000)
    assert form._form_state.track_local == "not_ready"
    assert form._track_local_status.text() == "torch is not installed in the Python chosen for local tracking."


def test_the_card_stops_saying_ready_as_soon_as_the_run_is_refused(form, qtbot, tmp_path, monkeypatch):
    _card_is_ready(form, qtbot, stub.checked(tmp_path / "track env"))
    stub.checked(tmp_path / "track env", missing=["torch"])
    monkeypatch.setattr(tracking_local.LocalTrackingCheck, "start", lambda self, path: None)     # no answer yet
    assert form.start_run(form._collect_run_spec()) is None
    form._runner._thread.join(30)
    form._poll_log()
    assert form._form_state.track_local == "checking"
    assert form._track_local_status.text() == "Checking local tracking…"


def test_a_refusal_at_once_updates_the_card(form, qtbot, tmp_path):
    python = stub.checked(tmp_path / "track env")
    _card_is_ready(form, qtbot, python)
    gone = str(tmp_path / "gone" / "python")
    tracking_local.save_python(gone)
    assert form.start_run(form._collect_run_spec()) is not None
    assert form._form_state.track_local == "not_ready"
    assert form._track_local_status.text() == f"There is no file at {gone}."


@pytest.mark.parametrize("why", ["failed after the check", "untracked", "stopped during the check"])
def test_a_run_that_ends_for_another_reason_starts_no_check(form, qtbot, tmp_path, monkeypatch, why):
    env = tmp_path / "track env"
    _card_is_ready(form, qtbot, stub.checked(env))
    monkeypatch.setattr(pr, "spawn_pipeline", lambda _args: _Proc())
    started = _checks(monkeypatch)
    spec = _with(form, track="") if why == "untracked" else form._collect_run_spec()
    if why == "stopped during the check":
        stub.make_python(env, check={"sleep": 60, "print": []})
    before = len(stub.pids(env))
    assert form.start_run(spec) is None
    if why == "stopped during the check":
        qtbot.waitUntil(lambda: len(stub.pids(env)) > before, timeout=10000)       # the runner's check is going
        form._runner.stop()

    _to_the_end(form)

    assert not form._run_progress.ok
    assert started == [] and form._form_state.track_local == "ready"
