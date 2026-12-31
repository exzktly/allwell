"""A8 state migration (pilot) — bar swarm/violin flags moved to BarPlotState.

The per-cell overlay flags used to live on the god-object as ``app._bar_swarm`` /
``app._bar_violin``. They now live on the typed ``BarPlotState`` slice
(``app._app_state.bar.swarm`` / ``.violin``). This proves the controller toggles,
the mutual-exclusion, and the persistence round-trip all operate on the slice.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.features.barplot import _per_cell_mode as pcm
from review.core import view_state_controller as vs
from review.features.barplot import view_state_io as bio


def test_slice_defaults_false(viewer_app):
    bar = viewer_app._app_state.bar
    assert bar.swarm is False and bar.violin is False
    # The god-object attributes are gone.
    assert not hasattr(viewer_app, "_bar_swarm")
    assert not hasattr(viewer_app, "_bar_violin")


def test_the_per_cell_modes_are_mutually_exclusive_on_the_slice(viewer_app):
    app = viewer_app
    bar = app._app_state.bar
    pcm.set_per_cell_mode(app._ctx, pcm.BEESWARM)               # no redraw: the flags are the subject
    assert (bar.swarm, bar.violin, bar.histogram) == (True, False, False)
    pcm.set_per_cell_mode(app._ctx, pcm.VIOLIN)
    assert (bar.swarm, bar.violin, bar.histogram) == (False, True, False)
    pcm.set_per_cell_mode(app._ctx, pcm.HISTOGRAM)
    assert (bar.swarm, bar.violin, bar.histogram) == (False, False, True)
    pcm.set_per_cell_mode(app._ctx, pcm.BARS)
    assert (bar.swarm, bar.violin, bar.histogram) == (False, False, False)


def test_persistence_round_trip_through_slice(viewer_app):
    app = viewer_app
    app._app_state.bar.swarm = True
    app._app_state.bar.violin = False
    snap = vs.snapshot(app._ctx)
    bar_snap = snap["tabs"]["Bar Plots"]      # per-tab sub-dict
    assert bar_snap["swarm"] is True and bar_snap["violin"] is False

    # Flip the live slice, then apply the saved bar state — the slice must follow.
    app._app_state.bar.swarm = False
    bio.apply_bar(app._ctx, bar_snap)
    assert app._app_state.bar.swarm is True
    assert app._app_state.bar.violin is False
