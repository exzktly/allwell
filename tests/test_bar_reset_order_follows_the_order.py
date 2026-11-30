"""Bar Plots' Reset order is enabled exactly while a custom order is in force — however the order got there.

It became a quiet command enabled only while there is an order to reset (design language, #1375). The drag and the
button keep it in step, but an order also arrives by a restored view or saved plot (``barplot.view_state_io.apply_bar``) and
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


def test_pool_replicates_is_greyed_without_a_replicate_set_and_says_why(shell_ctx, qtbot):
    """The pooling switch is a spec: with no replicate set on the plate it is greyed and its tooltip ends with the
    reason, whether or not the page has any other control (the reset command, here, is gone)."""
    from review.features.barplot.controller import refresh_bar_layout_btn_state
    from review.features.barplot.controls import NO_REPLICATE_SET
    from review.features.barplot.tab_view import build_bar_plots_tab

    ctx, _window = shell_ctx
    parent = QWidget()
    QVBoxLayout(parent)
    qtbot.addWidget(parent)
    build_bar_plots_tab(ctx, parent)
    # The pooling switch is on the Statistics page, built for the inspector when its row opens; the minimal shell has
    # no inspector, so render its spec as the page does.
    from PySide6.QtWidgets import QWidget as _Host
    from review.features.barplot import controls
    from ui.controls.build import ColumnRows, render_rows

    host = _Host()
    qtbot.addWidget(host)
    render_rows(ColumnRows(host, QVBoxLayout(host)), controls.placed("data", "Statistics"),
                controls.binder_for(ctx), registry=ctx.widgets)
    pool = ctx.widgets.get("_bar_pool_reps_btn")
    pool.setToolTip("")
    ctx.widgets._widgets.pop("_bar_reset_order_btn")    # a build without the reset command
    refresh_bar_layout_btn_state(ctx)
    assert not pool.isEnabled() and pool.toolTip().endswith(NO_REPLICATE_SET)
