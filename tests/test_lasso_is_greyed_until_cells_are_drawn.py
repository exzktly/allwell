"""*Lasso cells* is greyed, saying why, while its plot draws no cells (design tracker P21).

Multivariate with no feature chosen drew an empty figure beside an enabled *Lasso cells*; pressing it only put
"This plot draws no individual cells to lasso." in the status line. The button now follows each draw of its figure:
greyed with that reason (tooltip, and a tap on a phone) while no axes carries cells, enabled once one does.

Built through the real Multivariate page (``build_page``), as the app builds it; the cells are attached the way a
projection attaches them (``core/cell_picking.attach_cells``) and the canvas drawn.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtWidgets import QApplication, QToolButton

from review.core.cell_lasso_view import NO_CELLS_DRAWN
from review.core.cell_picking import PlottedCells, attach_cells
from tests._minimal_shell import build_page
from ui.controls.binding import REASON_PROPERTY


def _lasso(frame) -> QToolButton:
    found = [b for b in frame.findChildren(QToolButton) if b.text() == "Lasso cells"]
    assert len(found) == 1, len(found)
    return found[0]


def _cells(n: int = 3) -> PlottedCells:
    return PlottedCells(xs=np.arange(n, dtype=float), ys=np.arange(n, dtype=float),
                        wells=np.array(["A01"] * n), fovs=np.array(["F001"] * n),
                        tps=np.array(["0"] * n), nids=np.arange(1, n + 1))


def test_lasso_follows_whether_the_figure_draws_cells(qtbot, mini_dataset):
    ctx, window, frame, _bands = build_page(qtbot, "Multivariate", mini_dataset)
    window.show()
    QApplication.processEvents()
    lasso = _lasso(frame)
    canvas = ctx.widgets.get("_mv_canvas")

    # No feature chosen: the figure draws no cells.
    canvas.draw()
    assert not lasso.isEnabled(), "Lasso cells is enabled over a plot that draws no cells"
    assert lasso.toolTip().endswith("\n\n" + NO_CELLS_DRAWN)
    assert lasso.property(REASON_PROPERTY) == NO_CELLS_DRAWN

    # A projection draws cells: enabled, and the reason goes.
    fig = canvas.figure
    ax = fig.axes[0] if fig.axes else fig.add_subplot(111)
    attach_cells(ax, _cells())
    canvas.draw()
    assert lasso.isEnabled()
    assert NO_CELLS_DRAWN not in lasso.toolTip() and not lasso.property(REASON_PROPERTY)

    # The figure is cleared (a feature removed): greyed again.
    fig.clear()
    canvas.draw()
    assert not lasso.isEnabled()
