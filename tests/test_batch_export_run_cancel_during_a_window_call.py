"""A Batch Export run's calls to the GUI thread (``_run.RunControl.gui`` / ``ExportRun._call_gui``): a cancel that lands
while one is queued, running or just ended, and which calls see the run's thread-scoped state.

``begin`` creates the run's staging folder inside the output folder. A cancel the worker saw while ``begin`` was already
running used to let the worker stop waiting with no staging folder to discard, and ``begin`` then made one: the output
folder kept a ``.batch_export_tmp_*`` directory while the label said nothing was kept. ``_GuiCall`` now decides under a
lock whether the call never runs, is undone by the GUI thread when it ends, or is undone by the worker.

``begin`` and the Side views question may open a dialog, whose nested event loop runs the window's handlers; made with
the run's statistics stores adopted, an invalidation among those handlers cleared the run's private cache and left the
window's stale. They are made without adoption (``adopt=False``).

Driven on :class:`ExportRun` itself with stand-in callbacks, because what is under test is the run's protocol.
"""
from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("PySide6")

from review.features.batch_export import _run  # noqa: E402
from review.features.batch_export._run import ExportRun, _CancelledDuringCall, _GuiCall  # noqa: E402
from review.features.batch_export.service import discard_staging, new_staging_dir  # noqa: E402


def _run_of(begin, *, discarded=None, finished=None, scope=None, prepare=None) -> ExportRun:
    discarded = [] if discarded is None else discarded
    finished = [] if finished is None else finished
    return ExportRun(jobs=[1, 2], progress_text=lambda *a: "", run_job=lambda job, staging: None, prepare=prepare,
                     begin=begin, commit=lambda staging: None,
                     discard=lambda staging: (discarded.append(staging), discard_staging(staging)),
                     finish=finished.append, on_progress=lambda *a: None, scope=scope)


@pytest.fixture
def threaded(monkeypatch):
    monkeypatch.delenv("ALLWELL_EXPORT_INLINE", raising=False)


def test_a_cancel_while_begin_is_running_leaves_no_staging_folder(qtbot, tmp_path, threaded):
    out = tmp_path / "export"
    discarded: list = []
    finished: list = []
    holder: dict = {}

    def begin():
        # The Cancel click lands while ``begin`` is running on the GUI thread (persisting the groups, reading the Axes
        # fields: anything longer than the worker's 50 ms poll). The worker sees it and gives up waiting; ``begin``
        # goes on to make the staging folder all the same.
        run = holder["run"]
        run.cancel()
        run._thread.join(5)
        assert not run._thread.is_alive(), "the worker waited on a GUI thread that cannot answer until it returns"
        return new_staging_dir(out)

    run = holder["run"] = _run_of(begin, discarded=discarded, finished=finished)
    run.start()
    qtbot.waitUntil(lambda: bool(finished), timeout=10000)

    assert finished[0].cancelled and not finished[0].committed
    assert len(discarded) == 1, "the staging folder begin made was discarded once"
    assert [p.name for p in out.iterdir()] == [], "the output folder holds nothing of a cancelled run"


def test_a_cancel_seen_as_begin_ends_is_discarded_by_the_run(tmp_path):
    """The worker's wait timed out just before ``begin`` ended and saw the cancel just after: ``give_up`` hands it the
    staging folder, and ``_body`` discards it with the run."""
    out = tmp_path / "export"
    staging = new_staging_dir(out)
    discarded: list = []
    run = _run_of(lambda: None, discarded=discarded)

    def cancelled_as_begin_ended(fn, **_kw):
        raise _CancelledDuringCall(staging)

    run._call_gui = cancelled_as_begin_ended
    outcome = run._body()

    assert outcome.cancelled and discarded == [staging]
    assert [p.name for p in out.iterdir()] == []


def test_a_window_call_is_run_or_undone_exactly_once_whenever_the_cancel_comes():
    calls: list[str] = []
    undone: list = []

    # Abandoned before it started: it never runs.
    call = _GuiCall(lambda: calls.append("ran") or "made", None, undone.append)
    assert call.give_up() is None and call.abandoned
    call.run()
    assert calls == [] and undone == [] and not call.done.is_set()

    # Given up while it ran: the GUI thread undoes what it made when it ends, and the worker gets nothing.
    holder: dict = {}

    def running():
        holder["given"] = holder["call"].give_up()
        return "made while running"

    call = holder["call"] = _GuiCall(running, None, undone.append)
    call.run()
    assert holder["given"] is None and call.orphaned and undone == ["made while running"]

    # Given up after it ended: the worker gets what it made, and the GUI thread undoes nothing.
    call = _GuiCall(lambda: "made before", None, undone.append)
    call.run()
    assert call.give_up() == "made before" and undone == ["made while running"]

    # A call that raised has made nothing to undo, wherever the cancel came.
    def raises():
        holder["call2"].give_up()
        raise RuntimeError("the folder could not be made")

    call = holder["call2"] = _GuiCall(raises, None, undone.append)
    call.run()
    assert isinstance(call.error, RuntimeError) and undone == ["made while running"]


def _nested_question(store):
    """A dialog's event loop on the GUI thread with the window's invalidation handled inside it."""
    from PySide6.QtCore import QEventLoop, QTimer

    QTimer.singleShot(0, store.invalidate)
    loop = QEventLoop()
    QTimer.singleShot(100, loop.quit)
    loop.exec()


def _isolated(store):
    from review.domain import thread_scoped
    from review.data.population_store import RunPopulationStore

    return lambda: thread_scoped.scoped(store, cache={}, populations=RunPopulationStore(store.populations))


def test_begin_runs_with_the_window_s_statistics_stores(qtbot, tmp_path, threaded):
    """``begin`` can show a dialog (the output folder could not be made); the window's handlers inside it see the
    window's stores."""
    from review.core.stats_cache_state import StatsCacheState

    store = StatsCacheState()
    store.cache["window-result"] = "made stale by the edit"
    finished: list = []

    def begin():
        _nested_question(store)
        return new_staging_dir(tmp_path / "export")

    run = _run_of(begin, finished=finished, scope=_isolated(store))
    run.start()
    qtbot.waitUntil(lambda: bool(finished), timeout=10000)

    assert finished[0].committed
    assert "window-result" not in store.cache, "the window's invalidation cleared the run's cache, not the window's"


def test_a_call_made_for_the_worker_still_sees_the_run_s_stores_and_one_made_without_adoption_does_not(
        qtbot, tmp_path, threaded):
    """``adopt`` is the switch, both ways: the gallery capture (adopted) must read what the worker reads."""
    from review.core.stats_cache_state import StatsCacheState

    store = StatsCacheState()
    store.cache["window-result"] = "the window's"
    seen: dict = {}

    def prepare(ctl):
        seen["adopted"] = ctl.gui(lambda: dict(store.cache))
        seen["not adopted"] = ctl.gui(lambda: dict(store.cache), adopt=False)
        seen["worker"] = threading.current_thread() is not threading.main_thread()
        return None

    finished: list = []
    run = _run_of(lambda: new_staging_dir(tmp_path / "export"), finished=finished, scope=_isolated(store),
                  prepare=prepare)
    run.start()
    qtbot.waitUntil(lambda: bool(finished), timeout=10000)

    assert seen == {"adopted": {}, "not adopted": {"window-result": "the window's"}, "worker": True}


def test_a_queued_call_the_worker_gave_up_on_never_runs(qtbot, tmp_path, threaded, monkeypatch):
    """Cancelled before the GUI thread reached the queued ``begin``: it never runs, so nothing is made."""
    monkeypatch.setattr(_run, "_POLL_S", 0.01)
    began: list = []
    finished: list = []
    run = _run_of(lambda: began.append(1) or new_staging_dir(tmp_path / "export"), finished=finished)
    run.start()
    time.sleep(0.2)                                  # the worker has queued begin; this thread has not run it
    run.cancel()
    time.sleep(0.2)                                  # the worker has seen the cancel and given up
    qtbot.waitUntil(lambda: bool(finished), timeout=10000)

    assert began == [] and finished[0].cancelled
    assert not (tmp_path / "export").exists()
