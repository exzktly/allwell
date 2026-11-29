"""Home › Sample Map's layer switch is a spec (``review/features/home/sample_map/controls.py``) bound to the layer on typed
state, driven through the real tab builder: a press switches the layer, and a layer set elsewhere moves the switch.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.features.home.sample_map.controller import LAYERS, SWITCH_KEY, current_layer  # noqa: E402
from tests.test_one_plate_on_the_sample_map import _press, tab  # noqa: E402,F401


def test_a_press_writes_the_layer_through_the_spec(tab):  # noqa: F811
    binder = tab.ctx.widgets.get_or_none("_sample_map_binder")
    assert binder.widget("layer") is tab.ctx.widgets.get_or_none(SWITCH_KEY)
    _press(tab.ctx, LAYERS[2])
    assert current_layer(tab.ctx) == LAYERS[2]
    assert binder.store.read("sample_map.layer") == LAYERS[2]


def test_a_layer_set_on_the_state_is_the_one_the_switch_shows_after_a_refresh(tab):  # noqa: F811
    state = tab.ctx.state.feature_slice("home")
    state.sample_map_layer = LAYERS[1]
    binder = tab.ctx.widgets.get_or_none("_sample_map_binder")
    binder.refresh()
    assert tab.ctx.widgets.get_or_none(SWITCH_KEY).currentData() == LAYERS[1]


# ── the Variables layer's definition rail ───────────────────────────────────────────────────────────────────


def _variables(tab):
    _press(tab.ctx, "Variables")
    return tab.ctx.widgets.get_or_none, tab.ctx.state.selection


def test_add_name_type_and_unit_write_the_variable_through_the_specs(tab):  # noqa: F811
    from review.domain.sample_variables import NUMBER

    w, selection = _variables(tab)
    binder = w("_variables_binder")
    assert binder.widget("var_name") is w("_var_name"), "the form is the spec's, under its old registry name"
    w("_var_add").click()
    (variable,) = selection.variables.variables
    assert w("_var_name").text() == variable.name == "Variable"
    w("_var_name").setText("Dose")
    w("_var_name").editingFinished.emit()
    assert selection.variables.by_id(variable.id).name == "Dose"
    w("_var_kind").setCurrentIndex(w("_var_kind").findData(NUMBER))
    assert selection.variables.by_id(variable.id).kind == NUMBER
    w("_var_unit").setText("µM")
    w("_var_unit").editingFinished.emit()
    assert selection.variables.by_id(variable.id).unit == "µM"


def test_unit_is_greyed_with_its_reason_on_a_text_variable(tab):  # noqa: F811
    from review.domain.sample_variables import NUMBER
    from review.features.home.variables.controls import NOT_NUMBER

    w, _selection = _variables(tab)
    w("_var_add").click()
    assert not w("_var_unit").isEnabled() and w("_var_unit").toolTip().endswith(NOT_NUMBER)
    w("_var_kind").setCurrentIndex(w("_var_kind").findData(NUMBER))
    assert w("_var_unit").isEnabled()


def test_the_value_commands_say_why_they_are_greyed_and_act_on_the_selected_value(tab):  # noqa: F811
    from review.features.home.variables.controls import FIRST_VALUE, LAST_VALUE, NO_VALUE

    w, selection = _variables(tab)
    w("_var_add").click()
    w("_var_value_entry").setText("a, b, c")
    w("_var_value_add").click()
    values = w("_var_values")
    values.setCurrentRow(0)
    assert not w("_var_value_up").isEnabled() and w("_var_value_up").toolTip().endswith(FIRST_VALUE)
    assert w("_var_value_down").isEnabled() and w("_var_value_remove").isEnabled()
    w("_var_value_down").click()
    variable = selection.variables.variables[0]
    assert [v.label for v in variable.values] == ["b", "a", "c"]
    values.setCurrentRow(2)
    assert not w("_var_value_down").isEnabled() and w("_var_value_down").toolTip().endswith(LAST_VALUE)
    values.setCurrentRow(-1)
    assert not w("_var_value_remove").isEnabled() and w("_var_value_remove").toolTip().endswith(NO_VALUE)
