"""The plain Fold change controls (operators, Order, render choice) are specs on the shared plot state.

Built through the real installer on the same stand-in context ``test_fold_change_editor_opens`` uses: each control is
driven as a user drives it and the state the plots read is asserted, not the widget.
"""

from __future__ import annotations

from tests.test_fold_change_editor_opens import installed, shown  # noqa: F401  (the fixtures)


def _combo(ctx, name):
    widget = ctx.widgets.get_or_none(name)
    assert widget is not None, name
    return widget


def test_the_operators_and_the_order_write_the_plot_state(installed):  # noqa: F811
    ctx, _parent = installed
    plot = ctx.state.plot
    op_ctrl, op_t0, order = (_combo(ctx, f"_fc_{n}_combo_bar") for n in ("op_ctrl", "op_t0", "order"))
    assert (op_ctrl.currentText(), op_t0.currentText(), order.currentText()) == (
        "Ratio (÷)", "Ratio (÷)", "Control first")
    op_ctrl.setCurrentIndex(op_ctrl.findData("subtract"))
    assert (plot.fc_op_ctrl, plot.fc_op_t0) == ("subtract", "ratio"), "each axis has its own operator"
    op_t0.setCurrentIndex(op_t0.findData("subtract"))
    order.setCurrentIndex(order.findData("t0_first"))
    assert (plot.fc_op_t0, plot.fc_order) == ("subtract", "t0_first")
    assert order.currentText() == "Baseline first"


def test_a_state_set_elsewhere_reaches_the_combos_through_the_sync(installed):  # noqa: F811
    from review.core.fold_change_controls_view import _sync_widgets_to_state
    from review.core.scope_registry import register_default_scopes
    from review.features.registry import build_feature_registry

    register_default_scopes(features=build_feature_registry())     # 'bar' is the feature's own scope
    ctx, _parent = installed
    ctx.state.plot.fc_op_t0, ctx.state.plot.fc_order = "subtract", "t0_first"
    _sync_widgets_to_state(ctx)
    assert _combo(ctx, "_fc_op_t0_combo_bar").currentText() == "Subtract (−)"
    assert _combo(ctx, "_fc_order_combo_bar").currentText() == "Baseline first"


def test_the_render_choice_appears_with_per_sample_mode_and_writes_the_state(installed):  # noqa: F811
    from review.core.fold_change_controls_view import set_fold_change_state
    from review.core.scope_registry import register_default_scopes
    from review.features.registry import build_feature_registry

    register_default_scopes(features=build_feature_registry())     # 'bar' is the feature's own scope
    ctx, parent = installed
    parent.show()
    render = _combo(ctx, "_fc_render_combo_bar")
    assert not render.isVisibleTo(parent), "hidden until per-sample controls are on"
    set_fold_change_state(ctx, vs_control_on=True, control_mode="per_member", initiating_scope="")
    assert render.isVisibleTo(parent)
    render.setCurrentIndex(render.findData("hidden"))
    assert ctx.state.plot.fc_control_render == "hidden"
