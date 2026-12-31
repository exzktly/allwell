"""What belongs to one run of ``PipelineRunner`` is replaced whole when the next one starts.

Every per-run field is on one dataclass, so this dirties all of them, whatever they are, and starts again: a field
added later is covered without naming it here.
"""

from __future__ import annotations

from dataclasses import fields
from types import SimpleNamespace

import services.pipeline_runner as pr


def _start(runner, **kw):
    runner.start(pr.Path("pm.py"), {}, resolve_dirs=lambda *a: None, **kw)
    runner._thread.join(timeout=30)


def test_a_second_run_starts_with_every_per_run_field_at_its_default(monkeypatch):
    monkeypatch.setattr(pr.PipelineRunner, "_run_pipeline_thread", lambda self, *a: None)
    monkeypatch.setattr(pr.time, "monotonic", lambda: 42.0)
    runner = pr.PipelineRunner()
    _start(runner)
    first = runner._run
    dirt = object()
    for f in fields(pr._RunState):
        setattr(first, f.name, dirt)

    _start(runner, journal_spec={"a": 1}, queued=True, output_filter="light", cleanup_remote="run",
           dry_run_cleanup=True, selective_channels=False, local_track_python="/py", keep_node=True)

    second = runner._run
    given = {"journal_spec": {"a": 1}, "journal_queued": True, "output_filter": "light", "cleanup_remote": "run",
             "dry_run_cleanup": True, "selective_channels": False, "local_track_python": "/py", "keep_node": True,
             "last_output_at": 42.0}
    default = pr._RunState()
    for f in fields(pr._RunState):
        got = getattr(second, f.name)
        assert got is not dirt, f.name
        if f.name in given:
            assert got == given[f.name], f.name
        elif f.name in ("stop_requested", "suspend_requested"):
            assert not got.is_set() and got is not getattr(default, f.name), f.name
        elif f.name == "evidence":
            assert type(got) is pr.RunEvidence and vars(got) == vars(pr.RunEvidence()), f.name
        else:
            assert got == getattr(default, f.name), f.name


def test_a_stop_pressed_before_the_worker_runs_is_kept(monkeypatch):
    seen = []
    monkeypatch.setattr(pr.threading.Thread, "start", lambda self: seen.append(self))
    runner = pr.PipelineRunner()
    runner.start(pr.Path("pm.py"), {}, resolve_dirs=lambda *a: None)
    runner.stop()
    assert seen and runner.was_stopped


def test_the_queue_tells_the_runner_of_an_error_from_any_writer():
    got = []
    q = pr.RunEventQueue(maxsize=2, on_error=got.append)
    q.put(("line", "x"))
    q.put_nowait(("error", "boom"))
    assert got == ["boom"]


class _FakeRemoteRunner:
    can_request_suspend = True

    def __init__(self, host):
        self.host = host


def test_a_remote_run_holds_its_host_its_runner_its_note_and_its_check_callback(monkeypatch):
    monkeypatch.setattr(pr.PipelineRunner, "_run_pipeline_thread", lambda self, *a: None)
    monkeypatch.setattr(pr, "RemoteRunner", _FakeRemoteRunner)
    monkeypatch.setattr(pr, "resolve_batch_size", lambda opts, host: (3, "3 wells a batch"))
    host, checked = object(), lambda: None
    runner = pr.PipelineRunner()

    _start(runner, remote=host, on_checked=checked)

    state = runner._run
    assert state.remote is host
    assert type(state.remote_runner) is _FakeRemoteRunner and state.remote_runner.host is host
    assert state.batch_note == "3 wells a batch"
    assert state.on_checked is checked


def test_an_earlier_run_s_late_suspend_answer_does_not_clear_this_run_s_suspend(monkeypatch):
    monkeypatch.setattr(pr.PipelineRunner, "_run_pipeline_thread", lambda self, *a: None)
    runner = pr.PipelineRunner()
    _start(runner)
    earlier_seq, earlier_generation = runner._suspend_seq, runner._run_generation
    _start(runner)
    runner._run.suspend_requested.set()
    asked_the_host = SimpleNamespace(request_suspend=lambda proc, log_fn: False)

    runner._ask_remote_to_suspend(asked_the_host, earlier_seq, earlier_generation)

    assert runner._run.suspend_requested.is_set()
