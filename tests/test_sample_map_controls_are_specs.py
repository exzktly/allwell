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
