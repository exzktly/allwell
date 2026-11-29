"""A setting in an inspector row that takes effect at once is a switch, not a checkbox (design language, choosing a
control). Distribution's log axes (Appearance) and Pool replicates (Data) were checkboxes; found by the design-language reconciliation."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def test_distribution_s_inspector_rows_are_switches_named_for_what_is_true(qtbot, mini_dataset):
    from tests._minimal_shell import build_page
    from widgets.toggle_switch import ToggleSwitch

    ctx, _window, _frame, _bands = build_page(qtbot, "Distribution", mini_dataset)
    for name, text in (("_distribution_log_x_cb", "Log x axis"), ("_distribution_log_y_cb", "Log y axis"),
                       ("_distribution_pool_cb", "Pool replicates")):
        switch = ctx.widgets.get(name)
        assert isinstance(switch, ToggleSwitch) and switch.text() == text
