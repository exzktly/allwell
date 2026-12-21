"""The grey dataset button at the head of Review's rail and the blue selected page row under it are one width.

Reported: "width of the grey pill naming the currently open dataset is a different width than the blue bar showing the
name of the current page open". Measured on the real window, both drew from x = 8, but the dataset button stopped at
321 and the selected row at 325: ``QToolButton#DatasetButton`` insets its sides by ``Spacing.sm`` (8 px) while
``QFrame#RailNavRowBody`` had a hand-written 4 px on its right. Two rules, each with its own number, so nothing tied one
to the other.

The widths are read from pixels, not from geometry: both rules draw inside a QSS margin, so the widgets' own rectangles
are the same width whether or not the fills are. Each fill is measured on its own row of the rail's grab, from the
first pixel that differs from the rail's ground to the last. Run at the desk and in phone layout, and in whatever
font the run has (the container's Inter, or CI's DejaVu Sans through a fontconfig that leaves the Inter preference out).
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from core import phone_layout


def _fill_extent(image, y: int) -> tuple[int, int]:
    """First and one-past-last x on row *y* that differ from the pixel at x = 0 (the rail's ground)."""
    ground = image.pixel(0, y)
    xs = [x for x in range(image.width()) if image.pixel(x, y) != ground]
    assert xs, f"nothing is drawn on row {y}: the fill was not found"
    return xs[0], xs[-1] + 1


@pytest.mark.parametrize("phone", [False, True], ids=["desk", "phone"])
def test_the_dataset_button_and_the_selected_row_share_their_left_and_right_edges(loaded_app, qapp, phone):
    app = loaded_app
    app.resize(1400, 900)
    app.show()
    phone_layout.set_on(phone)
    try:
        for _ in range(3):
            QApplication.processEvents()
        rail, button, nav = app._sidebar_root, app._dataset_btn, app._section_nav
        selected = nav._rows[nav.currentKey()]
        assert selected.property("active") is True and button.isVisible() and selected.isVisible()
        image = rail.grab().toImage()
        y_button = button.mapTo(rail, QPoint(0, button.height() // 2)).y()
        # Read a line near the row's top: the body fill only, no label or icon on it.
        y_row = selected.mapTo(rail, QPoint(0, 3)).y()
        grey, blue = _fill_extent(image, y_button), _fill_extent(image, y_row)
        assert grey[1] - grey[0] > 100, f"the dataset button's fill is implausibly narrow: {grey}"
        assert grey == blue, (
            f"the dataset button fills x {grey[0]}..{grey[1]} ({grey[1] - grey[0]} px) and the selected page row "
            f"x {blue[0]}..{blue[1]} ({blue[1] - blue[0]} px) of a {rail.width()} px rail")
    finally:
        phone_layout.set_on(False)
