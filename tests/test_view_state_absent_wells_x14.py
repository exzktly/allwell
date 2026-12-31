"""Audit X14 — a subset load must not prune saved wells from other plates.

``restore`` narrows ``selected_wells`` / ``solo_wells`` to the current dataset
before applying them; ``snapshot`` used to persist only that narrowed set, so
loading a subset and saving irreversibly dropped every well the current dataset
didn't contain. ``restore`` now stashes the absent (out-of-dataset) wells and
``snapshot`` unions them back.
"""
from __future__ import annotations

from review.core import view_state_controller as vs


def test_absent_wells_preserved_across_subset_load(loaded_app):
    # mini dataset contains A01, A02, B01, B02. The saved state references wells
    # from a plate that isn't currently loaded (Z99 selected, Y88 solo).
    app = loaded_app
    vs.restore(app._ctx, {
        "selected_wells": ["A01", "Z99"],
        "selection_visibility": {"solo_wells": ["B01", "Y88"]},
    })

    # The live selection only holds the wells the dataset actually has.
    assert "Z99" not in (app._app_state.selection.selected_wells or set())

    snap = vs.snapshot(app._ctx)
    # …but the persisted snapshot preserves the out-of-dataset wells.
    assert "Z99" in snap["selected_wells"]
    assert "A01" in snap["selected_wells"]
    assert "Y88" in snap["selection_visibility"]["solo_wells"]
    assert "B01" in snap["selection_visibility"]["solo_wells"]


def test_no_absent_wells_when_all_present(loaded_app):
    app = loaded_app
    vs.restore(app._ctx, {"selected_wells": ["A01", "A02"]})
    snap = vs.snapshot(app._ctx)
    # Nothing spurious added; only real dataset wells.
    assert set(snap["selected_wells"]) <= {"A01", "A02", "B01", "B02"}


def test_a_view_saved_with_nothing_selected_takes_the_selection_off(loaded_app):
    """Heat Map outlines the selected wells, so a plot saved with none was redrawn with the outlines of the moment."""
    ctx = loaded_app._ctx
    for state, left in (({}, {"A01"}), ({"selected_wells": ["Z99"]}, {"A01"}), ({"selected_wells": []}, set())):
        vs.restore(ctx, {"selected_wells": ["A01"]})
        vs.restore(ctx, state)
        assert ctx.state.selection.selected_wells == left, state
