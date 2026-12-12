"""The Z line follows the wells a figure draws, through the real wiring (row R15b).

A02 and B03 were measured at page 0 by an earlier version. The line on the Plotting band, the note saved with a plot and the
export header say so only for a figure that draws one of them; every test here drives the production seam that carries the
change (the bus signal, the group toggle, the band's refresh, the capture), on the minimal shell.
"""

from __future__ import annotations

import pytest

from tests._scope_shell import shell_ctx as build_shell_ctx

WELLS = ("A01", "A02", "A03", "B03")
Z = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11)), "page0_wells": ["A02", "B03"]}
RERUN = "Measured on: max projection (11 planes)"
ONE_OLD = RERUN + "; 1 well on plane 1 (earlier version)"
ALL_OLD = RERUN + "; 2 wells on plane 1 (earlier version)"


@pytest.fixture
def band(qtbot):
    from review.core.plotting_band import build_z_line
    from widgets.control_band import ControlBand

    ctx = build_shell_ctx(qtbot, wells=WELLS)
    ctx.state.dataset.pipeline_info = {"z": Z}
    holder = ControlBand()
    label = build_z_line(ctx, holder)
    ctx.state.selection.selections = []
    ctx.state.selection.active_solo_wells = set()
    return ctx, label, holder


def _select(ctx, wells):
    ctx.state.selection.selected_wells = set(wells)


def test_a_selection_change_refreshes_the_line(band):
    ctx, label, _holder = band
    from review.core.observation_band import refresh

    refresh(ctx, "Bar Plots")
    _select(ctx, {"A01"})
    ctx.bus.selection_changed.emit(ctx.state.selection)
    assert label.text() == RERUN
    _select(ctx, {"A01", "A02"})
    ctx.bus.selection_changed.emit(ctx.state.selection)
    assert label.text() == ONE_OLD


def test_hiding_the_group_with_the_old_well_refreshes_the_line(band):
    from review.core.observation_band import refresh
    from review.core.selection_controller import note_group_visibility_changed

    ctx, label, _holder = band
    ctx.state.selection.selections = [{"name": "g1", "wells": ["A01", "A03"], "hidden": False},
                                      {"name": "g2", "wells": ["A02"], "hidden": False}]
    refresh(ctx, "Bar Plots")
    assert label.text() == ONE_OLD
    ctx.state.selection.selections[1]["hidden"] = True
    note_group_visibility_changed(ctx)
    assert label.text() == RERUN


def test_the_band_asks_for_the_leaf_it_is_refreshed_for(band):
    from review.core import observation_band as ob

    ctx, label, _holder = band
    _select(ctx, {"A01", "A03"})                  # re-run wells only
    ob.refresh(ctx, "Heat Map")                   # the heat map counts the dataset's wells, whatever is selected
    assert label.text() == ALL_OLD
    ob.refresh(ctx, "Bar Plots")
    assert label.text() == RERUN


def test_the_saved_note_follows_the_tab(band, monkeypatch):
    from review.features.saved_plots import collect

    ctx, _label, _holder = band
    monkeypatch.setattr(collect.view_state, "snapshot", lambda c: {})
    _select(ctx, {"A01", "A03"})
    assert collect.capture_params(ctx, "Nanowells")[0]["z_measured_on"] == ALL_OLD
    assert collect.capture_params(ctx, "Bar Plots")[0]["z_measured_on"] == RERUN


def test_every_dataset_wide_leaf_is_a_registered_feature(shell_ctx):
    from review.core.z_note import DATASET_WIDE_LEAVES

    ctx, _window = shell_ctx
    registered = {d.name for d in ctx.features.all()} if hasattr(ctx.features, "all") else set()
    assert registered, "the registry could not be listed"
    assert DATASET_WIDE_LEAVES <= registered
