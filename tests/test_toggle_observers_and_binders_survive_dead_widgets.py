"""One closed panel must not freeze the SEM / FOV settings.

Two lists outlive the panels that join them. ``ctx.runtime.sem.observers`` and ``fov.observers`` are append-only
callables (the Properties sidebar listens there), and ``ctx.runtime.sem.binders`` holds the binders whose Statistics
controls follow the settings (``review.core.statistics_specs.follow``). Once a panel is closed an observer closing over
its widgets raises ``RuntimeError: Internal C++ object already deleted`` on every toggle, and a binder over a deleted
panel must not stop the live ones from being re-read, nor keep the closed panel alive.

The wrong implementations: a dead observer that aborts ``toggle_sem`` part-way (the live ones after it never hear, the
repaint never runs, and the plots keep the old error band), an observer list that keeps growing, and a binder list that
holds a closed Batch Export panel's binder for the rest of the session.
"""

from __future__ import annotations

import gc
import types

import pytest

from review.core import plot_toggles, statistics_specs


class _DeadObserver:
    """An observer closing over a deleted widget."""

    def __call__(self, _value):
        raise RuntimeError("Internal C++ object (QToolButton) already deleted.")


class _Binder:
    """Enough of a binder for the fan-out: it is refreshed, or it raises as a binder over a deleted page does."""

    def __init__(self, *, raises: bool = False):
        self.refreshes = 0
        self.raises = raises

    def refresh(self):
        self.refreshes += 1
        if self.raises:
            raise RuntimeError("Internal C++ object (QWidget) already deleted.")


def _ctx(*, use_fov=False, use_sem=True, sem_observers=None, fov_observers=None):
    calls: list[str] = []

    class _Plot:
        use_fov_replicates = use_fov

        def toggle_sem(self):
            calls.append("toggle_sem")
            return use_sem

    sem = types.SimpleNamespace(observers=sem_observers if sem_observers is not None else [], binders=None)
    fov = types.SimpleNamespace(observers=fov_observers if fov_observers is not None else [])
    return types.SimpleNamespace(state=types.SimpleNamespace(plot=_Plot()),
                                 runtime=types.SimpleNamespace(sem=sem, fov=fov), _calls=calls)


@pytest.fixture()
def no_side_effects(monkeypatch):
    """Stub what the toggles do *besides* telling their listeners.

    The repaint is one call — ``plot_orchestrator.redraw_every_scope`` — so it is stubbed as a whole. The tests below
    still assert that it ran: the failure this file exists for is a dead widget aborting the toggle part-way, which
    shows up as the repaint never happening."""
    monkeypatch.setattr(plot_toggles, "invalidate_threshold_results", lambda _c: None)
    monkeypatch.setattr(plot_toggles, "redraw_every_scope", lambda _c: _c._calls.append("redraw"))


def test_a_binder_over_a_deleted_page_does_not_stop_the_live_ones_from_being_read(no_side_effects):
    live_before, dead, live_after = _Binder(), _Binder(raises=True), _Binder()
    ctx = _ctx()
    for binder in (live_before, dead, live_after):
        statistics_specs.follow(ctx, binder)

    plot_toggles.toggle_sem(ctx)

    assert live_before.refreshes == 1 and dead.refreshes == 1
    assert live_after.refreshes == 1, "the binder behind the dead one never got the new state"
    assert "redraw" in ctx._calls, "toggle_sem returned before redrawing"


def test_the_fov_refresh_reads_every_followed_binder(no_side_effects):
    first, second = _Binder(), _Binder()
    ctx = _ctx(use_fov=True)
    statistics_specs.follow(ctx, first)
    statistics_specs.follow(ctx, second)

    plot_toggles.refresh_fov_btn_state(ctx)

    assert (first.refreshes, second.refreshes) == (1, 1)


def test_a_closed_panels_binder_is_not_kept_alive_by_the_fan_out(no_side_effects):
    """The followed binders are held weakly: a Batch Export panel that was closed leaves nothing behind."""
    ctx = _ctx()
    gone = _Binder()
    statistics_specs.follow(ctx, gone)
    assert len(ctx.runtime.sem.binders) == 1
    del gone
    gc.collect()
    assert len(ctx.runtime.sem.binders) == 0, "the fan-out holds a closed panel's binder"


# ── the observer banks ──────────────────────────────────────────────────────

def test_a_dead_observer_is_dropped_and_the_live_ones_still_fire(no_side_effects):
    """An unpruned observer raises on every toggle for the rest of the session."""
    seen: list[bool] = []
    observers = [seen.append, _DeadObserver(), seen.append]
    ctx = _ctx(sem_observers=observers)

    plot_toggles.toggle_sem(ctx)

    assert seen == [True, True], "the observer behind the dead one never fired"
    assert len(observers) == 2, f"the dead observer is still in the bank: {observers}"
    assert "redraw" in ctx._calls


def test_an_observer_that_raises_for_its_own_reasons_is_kept(no_side_effects):
    """Only a RuntimeError means a dead widget. Dropping anything else would silently unsubscribe a live listener
    over its own bug."""
    calls: list[int] = []

    def _buggy(_value):
        calls.append(1)
        raise ValueError("my own bug")

    observers = [_buggy]
    ctx = _ctx(sem_observers=observers)

    plot_toggles.toggle_sem(ctx)
    plot_toggles.toggle_sem(ctx)

    assert len(calls) == 2, "a buggy observer was unsubscribed"
    assert observers == [_buggy]


def test_the_fov_observers_are_pruned_the_same_way(no_side_effects):
    seen: list[bool] = []
    observers = [_DeadObserver(), seen.append]
    ctx = _ctx(use_fov=True, fov_observers=observers)

    plot_toggles.refresh_fov_btn_state(ctx)

    assert seen == [True]
    assert len(observers) == 1
