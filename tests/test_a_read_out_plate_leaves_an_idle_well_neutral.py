"""A plate that only reports leaves an idle well a neutral recess.

Tracker row P8 (``_Docs/Markdowns/DESIGN_CRITIQUE_TRACKER.md``). The Analyze run
plate enables every well so that each can carry its run state, and an enabled
well with no colour of its own was painted as a recess tinted with the accent —
the cue that says *this well can be picked*. On a plate nobody picks from, that
cue read as a state: every idle well came out a dark blue that matched no entry
in the run legend and sat close to *Processed*.

A plate set report-only (``set_report_only``, which ``apply_plate_geometry`` does
for ``role="status"``) now paints idle wells as a neutral recess; a plate wells
can be picked from keeps the accent tint. Measured from pixels, because the
tint is decided inside ``_paint_well`` and no token says what reached the screen.
"""
from __future__ import annotations

import pytest

from widgets.run_dashboard import RunDashboard

pytestmark = pytest.mark.qt


def _well_rgb(dashboard, row: int, col: int):
    grid = dashboard._plate._grid
    image = grid.grab().toImage()
    return image.pixelColor(grid._well_rect(row, col).center().toPoint()).getRgb()[:3]


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def dashboard(qapp):
    from ui import theme
    from ui.palette_setting import apply_startup_palette

    apply_startup_palette()
    d = RunDashboard()
    d.resize(1100, 400)
    d.show()
    qapp.processEvents()
    try:
        yield d
    finally:
        d.close()
        # ``apply_startup_palette`` put the shipped grey palette onto the token classes, process-wide; the next
        # file on this worker (``test_tracking_editor_canvas.py`` reads ``Colors.canvas`` as the blue baseline)
        # read grey. Every other file that applies a palette puts the blue baseline back the same way.
        theme.apply_theme("blue")


def test_an_idle_well_on_the_run_plate_carries_no_accent_tint(dashboard):
    r, g, b = _well_rgb(dashboard, 3, 5)
    # The accent-tinted recess measured (30, 56, 82): blue 52 above red. A
    # neutral recess keeps its channels within a few levels of one another.
    assert b - r < 12, f"idle run-plate well painted {(r, g, b)}, tinted toward the accent"


def test_the_same_well_on_a_plate_that_can_be_picked_from_is_tinted(dashboard, qapp):
    dashboard._plate.setReportOnly(False)
    qapp.processEvents()
    r, g, b = _well_rgb(dashboard, 3, 5)
    assert b - r >= 30, f"pickable well painted {(r, g, b)}, the accent cue is gone"
