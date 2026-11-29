"""Bar Plots' Reset order is enabled exactly while a custom order is in force — however the order got there.

It became a quiet command enabled only while there is an order to reset (design language, #1375). The drag and the
button keep it in step, but an order also arrives by a restored view or saved plot (``view_state._apply_bar``) and
leaves by a reset of the plot state; those reach the tab through ``refresh_bar_layout_btn_state``, which must sync
it too, or a restored order stands with Reset order greyed out and no way back but another drag.
"""
from __future__ import annotations

from PySide6.QtWidgets import QWidget, QVBoxLayout


def test_reset_order_follows_an_order_set_without_the_drag(shell_ctx, qtbot):
    from review.features.barplot.controller import refresh_bar_layout_btn_state
    from review.features.barplot.tab_view import build_bar_plots_tab

    ctx, _window = shell_ctx
    parent = QWidget()
    QVBoxLayout(parent)
    qtbot.addWidget(parent)
    build_bar_plots_tab(ctx, parent)
    button = ctx.widgets.get("_bar_reset_order_btn")
    assert ctx.state.plot.bar_order is None and not button.isEnabled()

    ctx.state.plot.bar_order = ["A02", "A01"]          # what a restored view writes
    refresh_bar_layout_btn_state(ctx)
    assert button.isEnabled()

    ctx.state.plot.bar_order = None                    # what a reset of the plot state leaves
    refresh_bar_layout_btn_state(ctx)
    assert not button.isEnabled()


def test_pool_replicates_says_why_it_is_off_even_without_a_reset_button(shell_ctx, qtbot):
    """The pooling switch's tooltip is refreshed by the pool button's own branch. It sat under the reset button's,
    so without that button it was never refreshed, and with the pool button absent it raised (review row E3)."""
    from review.features.barplot.controller import refresh_bar_layout_btn_state
    from review.features.barplot.tab_view import build_bar_plots_tab

    ctx, _window = shell_ctx
    parent = QWidget()
    QVBoxLayout(parent)
    qtbot.addWidget(parent)
    build_bar_plots_tab(ctx, parent)
    pool = ctx.runtime.barplot.pool_reps_btn
    pool.setToolTip("")
    ctx.widgets._widgets.pop("_bar_reset_order_btn")    # a build without the reset command
    assert ctx.widgets.get_or_none("_bar_reset_order_btn") is None
    refresh_bar_layout_btn_state(ctx)
    assert pool.toolTip().startswith("Define replicate groups")
    ctx.runtime.barplot.pool_reps_btn = None
    refresh_bar_layout_btn_state(ctx)                  # no pool button: nothing to refresh, and nothing raises
