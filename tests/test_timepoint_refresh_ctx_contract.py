"""Regression: the plotting tabs' timepoint-refresh handlers take ``ctx``.

A8-teardown T3 flipped ``refresh_distribution_timepoints`` and
``refresh_heatmap_timepoints`` to take ``ctx`` (combo via ``ctx.widgets``,
timepoints via the ctx leaves, split-mode via ``ctx.runtime.split``). Their
channel-change callers in ``features/registry.py`` pass ``app._ctx``. Those
callers wrap the refresh in a broad ``except Exception`` and only log — so a
bare-``app`` argument would raise ``AttributeError`` on ``app.widgets`` and be
silently swallowed, leaving the timepoint dropdown quietly un-refreshed on
every channel change. These tests call the handlers with a real ``ctx``
(empty dataset → no data access, no Qt render) and assert they populate the
widgets, locking the ctx contract so a regression fails loudly.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")



def test_refresh_distribution_timepoints_takes_ctx(qtbot):
    """Distribution's timepoints are a control spec now: the refresh re-reads the page's binder, so the contract is
    held through the real page (``build_page``) with no dataset — its Timepoint reads *not set*, greyed, saying why."""
    from review.features.distribution.controls import NO_TIMEPOINT
    from review.features.distribution.tab_view import refresh_distribution_timepoints
    from tests._minimal_shell import build_page
    from ui.text_roles import NOT_SET

    ctx, _window, _frame, _bands = build_page(qtbot, "Distribution")
    refresh_distribution_timepoints(ctx)  # must not raise
    cb = ctx.widgets.get("_distribution_tp_cb")
    assert cb.count() == 1 and cb.itemText(0) == NOT_SET
    assert not cb.isEnabled() and cb.toolTip().endswith(NO_TIMEPOINT)


def test_refresh_heatmap_timepoints_takes_ctx(qtbot):
    """Heat Map's timepoints are a control spec too: the refresh re-reads the page's binder, so the contract is held
    through the real page (``build_page``) with no dataset — its Timepoint reads *not set*, greyed, saying why."""
    from review.features.heatmap.controls import NO_TIMEPOINT
    from review.features.heatmap.tab_view import refresh_heatmap_timepoints
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Heat Map")
    refresh_heatmap_timepoints(ctx)  # must not raise
    cb = ctx.widgets.get("_heatmap_tp_cb")
    # Empty dataset → the "no timepoints" placeholder.
    assert cb.count() == 1
    assert cb.itemText(0) == "—"
    assert not cb.isEnabled() and cb.toolTip().endswith(NO_TIMEPOINT)
    # The timepoint-value cache lives on the typed Heat Map state slice
    # (moved off the runtime namespace so persistence can read it via ctx.state).
    assert ctx.state.heatmap.tp_values == []
