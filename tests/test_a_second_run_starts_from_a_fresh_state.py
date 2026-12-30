"""What belongs to one run of ``PipelineRunner`` is replaced whole when the next one starts.

Every per-run field is on one dataclass, so this dirties all of them, whatever they are, and starts again: a field
added later is covered without naming it here.
"""

from __future__ import annotations

from dataclasses import fields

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
