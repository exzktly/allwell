"""The QC debris gate's checkboxes, bounds and focus cut are specs (``review/features/qc/controls.py``).

Built through the shipped ``build_qc_gate_controls`` on the real state and registry (``test_focus_gate._stub_row``), so a
test presses what a user presses. Fast lane: the page is the QC panel alone, not a full app.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.features.qc import controls  # noqa: E402
from tests.test_focus_gate import _frame, _params, _stub_row  # noqa: E402
from ui.controls.binding import bound_of  # noqa: E402

_IDS = {"enable": "qc_enabled", "exclude_flagged_fields": "qc_flagged_fields", "exclude_soft_cells": "qc_soft_cells",
        "exclude_border_cells": "qc_border_cells", "focus_min": "qc_focus_min", "min_area": "qc_min_area",
        "max_area": "qc_max_area", "min_solidity": "qc_min_solidity", "max_region_area": "qc_max_region_area",
        "min_circularity": "qc_min_circularity", "max_circularity": "qc_max_circularity"}


def _panel(qtbot, **params):
    return _stub_row(qtbot, {"A01": _frame([0.3, 0.02])}, _params(**params))


def test_every_gate_control_the_panel_registers_is_bound_to_its_spec(qtbot):
    app = _panel(qtbot, enabled=True, focus_min=0.10)
    w = app._qc_gate_widgets
    for key, spec_id in _IDS.items():
        assert bound_of(w[key]).spec.id == spec_id, key
    assert app._ctx.widgets.get(controls.BINDER).widget("qc_focus_curve").text() == "Distribution…"


def test_the_boxes_show_the_params_and_the_bounds_are_greyed_with_a_reason_while_the_gate_is_off(qtbot):
    on = _panel(qtbot, enabled=True, min_area=40, focus_min=0.10)
    assert on._qc_gate_widgets["min_area"].text() == "40" and on._qc_gate_widgets["min_area"].isEnabled()
    assert on._qc_gate_widgets["focus_min"].text() == "0.1"
    off = _panel(qtbot, enabled=False, min_area=40)
    box = off._qc_gate_widgets["min_area"]
    assert not box.isEnabled() and controls.GATE_OFF in box.toolTip() and controls.AREA_TIP in box.toolTip()
    assert off._qc_gate_widgets["focus_min"].isEnabled(), "the focus cut is not one of the debris bounds"


def test_ticking_the_gate_enables_its_bounds_and_reaches_the_params(qtbot):
    app = _panel(qtbot, enabled=False, min_area=40)
    w = app._qc_gate_widgets
    w["enable"].setChecked(True)
    assert app._app_state.qc.params.enabled is True
    assert w["min_area"].isEnabled(), "the bounds stayed greyed after the gate was switched on"


def test_a_typed_bound_is_kept_in_the_box_and_applies_on_finishing(qtbot):
    app = _panel(qtbot, enabled=True)
    w = app._qc_gate_widgets
    w["max_area"].setText("250.0")
    assert app._app_state.qc.params.max_area is None, "a keystroke applied a half-typed bound"
    w["max_area"].editingFinished.emit()
    assert app._app_state.qc.params.max_area == pytest.approx(250.0)
    assert w["max_area"].text() == "250.0", "the box was rewritten to what is in force"


def test_an_unparseable_focus_cut_is_corrected_to_what_is_in_force(qtbot):
    app = _panel(qtbot, enabled=True, focus_min=0.10)
    w = app._qc_gate_widgets
    w["focus_min"].setText("abc")
    w["focus_min"].editingFinished.emit()
    assert app._app_state.qc.params.focus_min is None
    assert w["focus_min"].text() == ""


def test_a_refill_from_the_state_replaces_a_typed_bound(qtbot):
    from review.features.qc.tab_view import qc_gate_refresh_widgets

    app = _panel(qtbot, enabled=True, min_area=40)
    w = app._qc_gate_widgets
    w["min_area"].setText("7")                                  # typed, never applied
    qc_gate_refresh_widgets(app)
    assert w["min_area"].text() == "40"


def test_a_gate_that_would_exclude_nothing_is_greyed_with_its_reason_unless_already_ticked(qtbot):
    idle = _panel(qtbot, enabled=True)                          # no focus cut: ticking the focus gate drops nothing
    box = idle._qc_gate_widgets["exclude_soft_cells"]
    assert not box.isEnabled() and box.toolTip() == controls.FOCUS_NOTHING
    armed = _panel(qtbot, enabled=True, exclude_soft_cells=True)
    box = armed._qc_gate_widgets["exclude_soft_cells"]
    assert box.isEnabled() and box.toolTip() == controls.FOCUS_NOTHING, "a ticked gate must stay untickable"
    live = _panel(qtbot, enabled=True, focus_min=0.10)
    box = live._qc_gate_widgets["exclude_soft_cells"]
    assert box.isEnabled() and box.toolTip() == controls.FOCUS_TOOLTIP


def test_the_distribution_command_opens_the_selected_wells_curve(qtbot, monkeypatch):
    from review.features.qc import tab_view

    opened: list = []
    monkeypatch.setattr(tab_view, "_show_well_focus_curve", lambda ctx: opened.append(ctx))
    app = _panel(qtbot, enabled=True, focus_min=0.10)
    app._ctx.widgets.get(controls.BINDER).widget("qc_focus_curve").click()
    assert opened == [app._ctx]
