"""A saved plot may state *Observations* and whether a group's wells are pooled, which no view snapshot holds.

An agent's figure of cells, replayed in a window showing nanowells, would otherwise be drawn of nanowells.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from review.core.plot_state import PlotState
from review.core.view_state_controller import _restore_what_a_member_is


@pytest.mark.parametrize("stated, then", [
    ({"observations": "cells", "pool_replicates": True}, ("cells", True)),
    ({"observations": "cells"}, ("cells", False)),
    ({"pool_replicates": True}, ("nanowells", True)),
    ({}, ("nanowells", False)),
    ({"observations": "fields", "pool_replicates": "yes"}, ("nanowells", False)),
])
def test_only_what_is_stated_is_applied(stated, then, monkeypatch):
    monkeypatch.setattr("review.core.observation_band.refresh_current", lambda ctx: None)   # no page here to refresh
    plot = PlotState()
    plot.observations, plot.bar_pool_replicates = "nanowells", False
    _restore_what_a_member_is(SimpleNamespace(state=SimpleNamespace(plot=plot)), stated)
    assert (plot.observations, plot.bar_pool_replicates) == then
