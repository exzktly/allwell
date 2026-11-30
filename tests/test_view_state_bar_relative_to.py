"""The Bar tab's *Then relative to* is saved, restored and reset by id."""
from __future__ import annotations

import types

from review.features.barplot import view_state_io as bio

from tests.conftest import MockApp, make_agg


def _ctx():
    app = MockApp(per_well_pts={"A01": [make_agg(0.0, 1.0)]}, selections=[])
    ctx = app._ctx
    # The bar block also reads widgets (the timepoint combo, the violin slider);
    # none exist here, which is the headless case it already handles.
    ctx.widgets = types.SimpleNamespace(get_or_none=lambda _n: None)
    return ctx


def test_the_rule_survives_a_save_and_restore_by_id():
    ctx = _ctx()
    bar = ctx.state.feature_slice("bar")
    bar.rel_variable_id, bar.rel_value_id, bar.rel_within = "treat", "veh", ["rna"]
    saved = bio.snapshot_bar(ctx)
    assert saved["relative_to"] == {"variable_id": "treat", "value_id": "veh",
                                    "within": ["rna"]}

    bar.rel_variable_id, bar.rel_value_id, bar.rel_within = "", "", []
    bio.apply_bar(ctx, saved)
    assert (bar.rel_variable_id, bar.rel_value_id, bar.rel_within) == (
        "treat", "veh", ["rna"])


def test_a_view_saved_without_it_restores_as_off():
    ctx = _ctx()
    bar = ctx.state.feature_slice("bar")
    bar.rel_variable_id, bar.rel_value_id = "treat", "veh"
    bio.apply_bar(ctx, {"swarm": False})
    assert not bar.relative_to_on()
    assert "relative_to" not in bio.snapshot_bar(ctx)


def test_reset_turns_it_off():
    ctx = _ctx()
    bar = ctx.state.feature_slice("bar")
    bar.rel_variable_id, bar.rel_value_id, bar.rel_within = "treat", "veh", ["rna"]
    bio.reset_bar(ctx)
    assert (bar.rel_variable_id, bar.rel_value_id, bar.rel_within) == ("", "", [])
