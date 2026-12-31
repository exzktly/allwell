"""A8 state migration — heat-map scale/repset/log flags moved to HeatmapState.

The colour-scale mode and the two display toggles used to live on the
god-object as ``app._heatmap_scale_mode`` / ``_heatmap_repset_avg`` /
``_heatmap_log_scale``. They now live on the typed ``HeatmapState`` slice
(``app._app_state.heatmap.*``). This proves the slice defaults, that the
god-object attributes are gone, and that the per-layout persistence
round-trips through the slice.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QWidget

from review.features.heatmap.tab_view import build_heatmap_tab
from review.features.heatmap import _saved_settings
from review.persistence import heatmap_layouts as hl


def test_slice_defaults(viewer_app):
    hm = viewer_app._app_state.heatmap
    assert hm.scale_mode == "Auto"
    assert hm.repset_avg is False
    assert hm.log_scale is False
    # The god-object attributes are gone.
    assert not hasattr(viewer_app, "_heatmap_scale_mode")
    assert not hasattr(viewer_app, "_heatmap_repset_avg")
    assert not hasattr(viewer_app, "_heatmap_log_scale")


def test_settings_collect_reads_the_slice(viewer_app, qtbot):
    """The collector reads ``HeatmapState``, not the old god-object attributes.

    The tab is built first because ``_collect_settings`` declines to read the
    slice at all when it has not been: with no Heat Map widgets in the session
    every typed field is still at its dataclass default, and reading them there
    is what overwrote a saved settings block with defaults on the next save of
    any section. Setting the slice by hand without a tab is a state the app
    never reaches, so asserting the collector's answer in it would pin the
    defect rather than the migration this file is about.
    """
    app = viewer_app
    parent = QWidget()
    qtbot.addWidget(parent)
    build_heatmap_tab(app._ctx, parent)

    app._app_state.heatmap.scale_mode = "Fixed"
    app._app_state.heatmap.repset_avg = True
    app._app_state.heatmap.log_scale = True
    settings = hl._collect_settings(app)
    assert settings["scale_mode"] == "Fixed"
    assert settings["repset_avg"] is True
    assert settings["log_scale"] is True

    # The builder ends in a redraw serviced by a queued ``draw_idle``; let it
    # settle while the canvas is alive. Same reason as the sibling below.
    qtbot.wait(1)


def test_persistence_round_trip_through_slice(viewer_app, qtbot):
    app = viewer_app
    parent = QWidget()
    qtbot.addWidget(parent)
    build_heatmap_tab(app._ctx, parent)

    app._app_state.heatmap.scale_mode = "Fixed"
    app._app_state.heatmap.repset_avg = True
    app._app_state.heatmap.log_scale = True
    settings = hl._collect_settings(app)

    # Flip the live slice back to defaults, then restore through the real apply
    # path (which reads ctx.state.heatmap.persisted_settings) — the slice must
    # follow.
    app._app_state.heatmap.scale_mode = "Auto"
    app._app_state.heatmap.repset_avg = False
    app._app_state.heatmap.log_scale = False
    app._app_state.heatmap.persisted_settings = settings
    _saved_settings.apply_persisted_settings(app._ctx)
    assert app._app_state.heatmap.scale_mode == "Fixed"
    assert app._app_state.heatmap.repset_avg is True
    assert app._app_state.heatmap.log_scale is True

    # Both the builder and apply_persisted_settings end in a redraw, which
    # matplotlib's Qt backend services through ``draw_idle`` — a *queued* draw.
    # That leaves work outstanding when the test body returns, and pytest-qt's
    # post-test ``_process_events`` then runs it after the canvas's C++ object is
    # gone ("Internal C++ object (FigureCanvasQTAgg) already deleted"). Let the
    # queued draw settle while the canvas is still alive. ``canvas.draw()`` is
    # not enough — it renders but does not cancel the pending timer.
    qtbot.wait(1)
