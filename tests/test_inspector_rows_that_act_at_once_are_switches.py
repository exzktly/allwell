"""A setting in an inspector row that takes effect at once is a switch, not a checkbox (design language, choosing a
control). Distribution's log axes (Appearance) and Pool replicates (Data) were checkboxes; found by the design-language reconciliation."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")



def _pool_switch(ctx):
    """The Pool switch, on the Replicates panel the inspector builds when the panel opens
    (``inspector_panels.make_spec_panel``): pressed open, as a user does, before it is read."""
    from review.core import inspector_panels
    from review.core import inspector_service

    if not inspector_service.is_showing(ctx, inspector_panels.panel_of(
            ctx.widgets.get("_distribution_replicates_btn")).content):
        inspector_panels.press(ctx.widgets.get("_distribution_replicates_btn"))
    return ctx.widgets.get("_distribution_pool_cb")

def test_distribution_s_inspector_rows_are_switches_named_for_what_is_true(qtbot, mini_dataset):
    from tests._minimal_shell import build_page
    from widgets.toggle_switch import ToggleSwitch

    ctx, _window, _frame, _bands = build_page(qtbot, "Distribution", mini_dataset)
    _pool_switch(ctx)                  # the Replicates panel, built when it opens
    for name, text in (("_distribution_log_x_cb", "Log x axis"), ("_distribution_log_y_cb", "Log y axis"),
                       ("_distribution_pool_cb", "Pool replicates")):
        switch = ctx.widgets.get(name)
        assert isinstance(switch, ToggleSwitch) and switch.text() == text


def _pixels(widget):
    from PySide6.QtGui import QImage

    # At the widget's own size: a switch on an inspector page is a trailing one, its track at the row's right edge,
    # which an image of the size hint (the caption's width) would leave out.
    image = QImage(widget.size(), QImage.Format_ARGB32)
    image.fill(0)
    widget.render(image)
    return image


def test_a_switch_synced_with_its_signals_blocked_paints_its_state(qtbot, mini_dataset):
    """Distribution syncs Log x axis to a log turned on elsewhere (the Properties sidebar) with its signals blocked,
    and the switch must then look on. It painted off — the knob moved only on ``toggled`` — so pressing it to turn
    log on turned it off (#1385 review row F1)."""
    from review.features.distribution import controller as dc
    from tests._minimal_shell import build_page
    ctx, _window, _frame, _bands = build_page(qtbot, "Distribution", mini_dataset)
    switch = ctx.widgets.get("_distribution_log_x_cb")
    assert not switch.isChecked()
    # A row's width, fixed for the measurement: the page holding the switch is not on show, so nothing lays it out.
    switch.setFixedSize(switch.sizeHint().width() + 60, switch.sizeHint().height())
    dc.set_distribution_axis_log(ctx, "x", True)       # the Properties sidebar's X log, elsewhere
    dc.refresh_controls(ctx)                           # the binder re-reads it, its signals blocked
    synced = _pixels(switch)
    switch._set_knob_position(1.0)          # the knob where an on switch draws it
    assert switch.isChecked() and synced == _pixels(switch), "the synced switch does not look on"
    switch._set_knob_position(0.0)
    assert synced != _pixels(switch), "on and off render alike, so this measures nothing"


def test_pressing_a_switch_turns_its_setting_on(qtbot, mini_dataset):
    """The press reaches the state: Log y axis turns the figure's log y on, and Pool replicates the pooling."""
    from PySide6.QtCore import Qt

    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Distribution", mini_dataset)
    _pool_switch(ctx)                  # the Replicates panel, built when it opens
    st = ctx.state.distribution
    before = (st.log_y, st.pool_replicates)
    for name in ("_distribution_log_y_cb", "_distribution_pool_cb"):
        switch = ctx.widgets.get(name)
        switch.setEnabled(True)
        switch.resize(switch.sizeHint())
        qtbot.mouseClick(switch, Qt.LeftButton, pos=switch.rect().center())
    assert (st.log_y, st.pool_replicates) == (not before[0], not before[1])
