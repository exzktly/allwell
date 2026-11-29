"""Saved Plots' Clear all is a spec (``review/features/saved_plots/controls.py``), built through the page's real builder:
greyed, saying why, while nothing is saved, and it asks before it clears once something is.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QWidget

from review.core.app_runtime import AppRuntime
from review.core.widget_registry import WidgetRegistry
from review.features.saved_plots import tab_view
from review.features.saved_plots.controls import NOTHING_SAVED
from review.features.saved_plots.state import get_store
from tests.test_saved_plots_tab import _app, _rec

pytestmark = pytest.mark.qt


def test_clear_all_is_greyed_until_a_plot_is_saved_then_asks_before_clearing(qapp, tmp_path, monkeypatch):
    app = _app(tmp_path)
    parent = QWidget()
    ctx = SimpleNamespace(app=app, state=app._app_state, widgets=WidgetRegistry(app), runtime=AppRuntime(app))
    asked: list = []
    monkeypatch.setattr(tab_view, "_confirm_clear", lambda c: asked.append(c))
    tab_view.build_saved_plots_tab(ctx, parent)
    button = ctx.widgets.get_or_none("_saved_plots_binder").widget("clear_all")
    assert not button.isEnabled() and button.toolTip().endswith(NOTHING_SAVED)

    get_store(ctx).add(ctx, _rec(), b"not-a-real-png")
    tab_view.populate_saved_plots_grid(ctx)
    assert button.isEnabled()
    button.click()
    assert asked == [ctx]
