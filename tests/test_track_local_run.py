"""A local tracked run is checked before it writes anything, and is the only run given this computer's Python.

The real ``PipelineRunner`` runs on its own thread with ``spawn_pipeline`` recorded rather than started, against the
stand-in interpreters of ``tests/_track_env_stub.py``, so ``check_local_tracking`` is the real one.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from analyze.log_pane import _headline_of
from services import pipeline_runner as pr
from services import tracking_env
from tests import _track_env_stub as stub


class _Proc:
    """A pipeline that ran and said nothing."""

    pid = 1
    returncode = 0
    stdout: tuple = ()

    def wait(self, timeout=None):
        return 0

    def poll(self):
        return 0


@pytest.fixture(autouse=True)
def _leaves_nothing_running(tmp_path):
    yield
    stub.end_all(tmp_path)


@pytest.fixture
def spawned(monkeypatch) -> list:
    """The argument lists the runner started a pipeline with."""
    calls: list = []

    def _spawn(args):
        calls.append(list(args))
        return _Proc()

    monkeypatch.setattr(pr, "spawn_pipeline", _spawn)
    return calls


@pytest.fixture
def checks(monkeypatch) -> list:
    """The interpreters that were checked; the check itself is the real one."""
    asked: list = []
    real = tracking_env.check_local_tracking

    def _check(path, **kw):
        asked.append(path)
        return real(path, **kw)

    monkeypatch.setattr(tracking_env, "check_local_tracking", _check)
    return asked


STOPPED = "Pipeline stopped: the wells that finished are kept; the rest were not processed.\n"


@pytest.fixture
def plate(tmp_path):
    folder = tmp_path / "plate" / "in"
    folder.mkdir(parents=True)
    (folder / "A01.zip").write_bytes(b"")
    return tmp_path / "plate"


def _python(tmp_path, **changes) -> str:
    return stub.checked(tmp_path / "track env", **changes)


def _opts(plate, **extra) -> dict:
    return {"raw": str(plate / "in"), "nuclear_token": "DAPI", "fluor_tokens": ["GFP"], "csv_prefix": "measurements",
            "filename_schema": "well_fov_channel", "filename_sep": "_", **extra}


def _start(runner, plate, opts, **kw) -> None:
    runner.start(plate / "process_microscopy.py", opts,
                 resolve_dirs=lambda _opts, _q: (plate / "in", plate / "out"), **kw)


def _finish(runner, within: float = 30.0) -> list:
    runner._thread.join(within)
    assert not runner._thread.is_alive(), "the run thread did not end"
    events = []
    while not runner.log_q.empty():
        events.append(runner.log_q.get_nowait())
    return events


def _run(plate, opts, **kw) -> list:
    runner = pr.PipelineRunner()
    _start(runner, plate, opts, **kw)
    return _finish(runner)


def _of(events, kind) -> list:
    return [payload for k, payload in events if k == kind]


def test_a_local_tracked_run_sends_the_path_and_the_journal_never_holds_it(tmp_path, plate, spawned, checks):
    python = _python(tmp_path)
    events = _run(plate, _opts(plate, track="greedy"), local_track_python=python)

    assert checks == [python]
    assert len(spawned) == 1 and spawned[0][-2:] == ["--track_python", python]
    assert spawned[0].count("--track_python") == 1
    assert not [text for text in _of(events, "line") if "track env" in text or "--track_python" in text]
    written = [path for path in (plate / "out").rglob("*") if path.is_file()]
    assert written, "the run wrote no journal to look in"
    for path in written:
        assert b"track env" not in path.read_bytes(), path
    assert _of(events, "stage") == ["check_tracking", "check_done"]
    assert "Checking local tracking…\n" in _of(events, "line")
    assert _of(events, "done")


@pytest.mark.parametrize("opts, changes, problem", [
    ({"track": "greedy"}, {"missing": ["torch"]}, tracking_env.Problem("package_missing", {"package": "torch"})),
    ({"track": "ilp"}, {"missing": ["motile"]}, tracking_env.Problem("ilp_missing")),
    ({"track": "greedy", "z_handling": "volume"}, {"weights": {"general_2d": True, "ctc": False}},
     tracking_env.Problem("volume_model_missing")),
    ({"track": "greedy", "track_model": "ctc"}, {"weights": {"general_2d": True, "ctc": False}},
     tracking_env.Problem("model_missing", {"model": "Cell Tracking Challenge"})),
])
def test_an_environment_that_is_not_ready_stops_the_run_before_it_writes(tmp_path, plate, spawned, opts, changes,
                                                                         problem):
    hooked: list = []
    events = _run(plate, _opts(plate, **opts), local_track_python=_python(tmp_path, **changes),
                  on_checked=lambda: hooked.append(True))

    assert _of(events, "error") == [tracking_env.refusal(problem) + "\n"]
    assert spawned == [] and hooked == []
    assert not (plate / "out").exists()
    assert _of(events, "stage") == ["check_tracking"]
    assert events[-1] == ("finished", None)


def test_the_model_left_out_of_the_options_is_the_general_one(tmp_path, plate, spawned):
    events = _run(plate, _opts(plate, track="greedy"),
                  local_track_python=_python(tmp_path, weights={"general_2d": True, "ctc": False}))

    assert not _of(events, "error") and len(spawned) == 1


@pytest.mark.parametrize("extra", [{}, {"track": ""}, {"track": "  "}, {"track": None}])
def test_an_untracked_run_never_checks(tmp_path, plate, spawned, checks, extra):
    hooked: list = []
    events = _run(plate, _opts(plate, **extra), local_track_python=_python(tmp_path),
                  on_checked=lambda: hooked.append(True))

    assert checks == [] and hooked == [True]
    assert len(spawned) == 1 and "--track_python" not in spawned[0]
    assert _of(events, "stage") == [] and _of(events, "done")


def test_a_remote_run_is_never_given_the_local_path(tmp_path, plate, spawned, checks, monkeypatch):
    sent: list = []
    monkeypatch.setattr(pr, "RemoteRunner", lambda remote: SimpleNamespace())
    monkeypatch.setattr(pr.PipelineRunner, "_run_pipeline_remote",
                        lambda self, input_dir, output_dir, args, opts: sent.append(list(args)))
    monkeypatch.setattr(pr.PipelineRunner, "_settle_remote_job", lambda self: None)
    hooked: list = []
    events = _run(plate, _opts(plate, track="greedy"), local_track_python=_python(tmp_path),
                  remote=SimpleNamespace(name="cluster"), on_checked=lambda: hooked.append(True))

    assert checks == [] and spawned == [] and hooked == [True]
    assert len(sent) == 1 and "--track" in sent[0] and "--track_python" not in sent[0]
    assert not _of(events, "error")


def test_stop_ends_the_check_at_once(tmp_path, plate, spawned):
    folder = tmp_path / "track env"
    python = stub.make_python(folder, who={"sleep": 60})
    runner = pr.PipelineRunner()
    _start(runner, plate, _opts(plate, track="greedy"), local_track_python=python)
    deadline = time.monotonic() + 10.0
    while not stub.pids(folder):
        assert time.monotonic() < deadline, "the check never started"
        time.sleep(0.02)

    runner.stop()
    events = _finish(runner, within=3.0)

    assert "[stopped] Cancelled before pipeline launch.\n" in _of(events, "line")
    assert _of(events, "error") == [STOPPED]
    assert runner.cancel_state_at_failure == (True, False)
    assert spawned == [] and not (plate / "out").exists()
    assert all(stub.gone(pid) for pid in stub.pids(folder))


def test_a_stop_that_lands_as_the_check_answers_ready_still_ends_the_run(tmp_path, plate, spawned, monkeypatch):
    runner = pr.PipelineRunner()

    def _check(path, **kw):
        runner.stop()
        return tracking_env.LocalTracking(path=path, weights={"general_2d": True})

    monkeypatch.setattr(tracking_env, "check_local_tracking", _check)
    _start(runner, plate, _opts(plate, track="greedy"), local_track_python="/some/python")
    events = _finish(runner)

    assert "[stopped] Cancelled before pipeline launch.\n" in _of(events, "line")
    assert _of(events, "error") == [STOPPED]
    assert spawned == [] and not (plate / "out").exists()


@pytest.mark.parametrize("remote, said", [(None, STOPPED), ("cluster", STOPPED.replace("Pipeline", "Remote run"))])
def test_a_stop_while_the_input_is_resolved_ends_the_run_as_stopped(tmp_path, plate, spawned, monkeypatch, remote,
                                                                    said):
    monkeypatch.setattr(pr, "RemoteRunner", lambda _remote: SimpleNamespace())
    monkeypatch.setattr(pr.PipelineRunner, "_settle_remote_job", lambda self: None)
    runner = pr.PipelineRunner()

    def _resolve(_opts, _q):
        runner.stop()
        return plate / "in", plate / "out"

    runner.start(plate / "process_microscopy.py", _opts(plate), resolve_dirs=_resolve,
                 remote=None if remote is None else SimpleNamespace(name=remote))
    events = _finish(runner)

    assert "[stopped] Cancelled before pipeline launch.\n" in _of(events, "line")
    assert _of(events, "error") == [said]
    assert spawned == []


def test_a_suspend_during_the_check_is_not_reported_as_a_stop(tmp_path, plate, spawned, monkeypatch):
    runner = pr.PipelineRunner()

    def _check(path, **kw):
        runner.suspend()
        return tracking_env.LocalTracking(path=path, weights={"general_2d": True})

    monkeypatch.setattr(tracking_env, "check_local_tracking", _check)
    _start(runner, plate, _opts(plate, track="greedy"), local_track_python="/some/python")
    events = _finish(runner)

    assert not _of(events, "error") and runner.was_suspended
    assert spawned == []


def test_on_checked_runs_after_the_check_and_before_the_journal(tmp_path, plate, spawned, monkeypatch):
    order: list = []
    real_check, real_open = tracking_env.check_local_tracking, pr.run_journal.open_run

    def _check(path, **kw):
        order.append("check")
        return real_check(path, **kw)

    def _open(*args, **kw):
        order.append("journal")
        return real_open(*args, **kw)

    monkeypatch.setattr(tracking_env, "check_local_tracking", _check)
    monkeypatch.setattr(pr.run_journal, "open_run", _open)
    _run(plate, _opts(plate, track="greedy"), local_track_python=_python(tmp_path),
         on_checked=lambda: order.append("on_checked"))

    assert order == ["check", "on_checked", "journal"]


def test_a_failing_callback_does_not_stop_the_run(plate, spawned):
    def _fail():
        raise RuntimeError("no offer to dismiss")

    events = _run(plate, _opts(plate), on_checked=_fail)

    assert len(spawned) == 1 and _of(events, "done") and not _of(events, "error")


def test_the_next_run_does_not_inherit_the_callback(plate, spawned):
    hooked: list = []
    runner = pr.PipelineRunner()
    _start(runner, plate, _opts(plate), on_checked=lambda: hooked.append(True))
    _finish(runner)
    _start(runner, plate, _opts(plate))
    _finish(runner)

    assert hooked == [True]


def test_the_headline_says_it_is_checking(tmp_path, plate, spawned, qtbot, monkeypatch):
    """The runner's own events through the tab's own poll, which is what a stage event has to get through."""
    import analyze.run_footer
    from analyze.tab import AnalyzeTab

    events = _run(plate, _opts(plate, track="greedy"), local_track_python=_python(tmp_path))
    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    tab = AnalyzeTab(parent=None)
    qtbot.addWidget(tab)
    tab._set_running_ui_state(tracking=True)
    seen: list = []
    try:
        for event in events[: [k for k, _ in events].index("done")]:
            tab._log_q.put(event)
            tab._poll_log()
            headline = tab._dashboard.headline_text()
            if not seen or seen[-1] != headline:
                seen.append(headline)
        stage = tab._dashboard._active_stage
    finally:
        tab._alive = False

    assert seen[-2:] == ["Checking local tracking…", "Ready — starting the pipeline…"], seen
    assert stage not in ("check_tracking", "check_done"), "the rail was given a stage it has no row for"


def test_the_failure_headline_holds_the_fact():
    problem = tracking_env.Problem("unset")

    assert _headline_of(tracking_env.refusal(problem)) == (
        "Cell tracking cannot start: Local tracking has not been set up on this computer.")
