"""A8 burn-down — scatter (cells + aggregate) widget handles into the registry.

Both scatter tab builders stashed their Qt widgets (per-axis channel/property
combos, timepoint button/label, layout + colour-by-time controls, PlotCard,
figure/axes/canvas, export dock) plus several legacy ``_*_var`` aliases on the
app god-object. They now register through ``ctx.widgets`` (which stamps
``app._<name>``), so the scatter controllers' legacy ``app._scatter_*`` readers
keep resolving.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QWidget

from review.features.scatter.cells_tab_view import build_scatter_cells_tab
from review.features.scatter.agg_tab_view import build_scatter_agg_tab
from tests.widget_registry_helpers import assert_handles_registered as _check

# The axis pickers are specs of an Axes page built when its row is pressed (``_scatter_axes_btn``), so they are not
# registered by the build: ``tests/test_scatter_controls_are_specs.py`` opens the page and finds them.
_CELLS = (
    "_scatter_axes_btn",
    "_scatter_tp_button", "_scatter_tp_cb", "_scatter_tp_var",
    "_scatter_layout_cb", "_scatter_layout_var", "_scatter_color_by_tp_btn",
    "_scatter_card", "_scatter_fig", "_ax_scatter", "_scatter_canvas",
)

_AGG = (
    "_scatter_agg_axes_btn", "_scatter_agg_stat_x_cb",
    "_scatter_agg_stat_x_var", "_scatter_agg_stat_y_cb", "_scatter_agg_stat_y_var",
    "_scatter_agg_tp_button", "_scatter_agg_card",
    "_scatter_agg_fig", "_ax_scatter_agg", "_scatter_agg_canvas",
)




def test_cells_build_registers_handles(viewer_app, qtbot):
    app = viewer_app
    parent = QWidget()
    qtbot.addWidget(parent)
    build_scatter_cells_tab(app._ctx, parent)
    _check(app, _CELLS)
    assert app._scatter_tp_var is app._scatter_tp_cb


def test_agg_build_registers_handles(viewer_app, qtbot):
    app = viewer_app
    parent = QWidget()
    qtbot.addWidget(parent)
    build_scatter_agg_tab(app._ctx, parent)
    _check(app, _AGG)
    assert app._scatter_agg_stat_x_var is app._scatter_agg_stat_x_cb
