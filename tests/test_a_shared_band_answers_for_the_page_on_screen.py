"""On a page change the inspector is filled before the shared Plotting band shows the new leaf's slot, so asking
"is this button on screen?" answered with the last leaf's controls: Line Graphs' Appearance tab showed Bar Plots'
display options and style, and the new leaf's own were still hidden. ``inspector_panels._is_current`` answers by the
slot's page instead (``"<title>"`` or ``"<title>/<mode>"``) whenever the page on screen is one of the band's leaves.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget  # noqa: E402

from review.core import inspector_panels, inspector_service  # noqa: E402
from widgets.control_band import ControlBand  # noqa: E402


def _band(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    band = ControlBand(window)
    QVBoxLayout(window).addWidget(band)
    buttons = {}
    for name in ("Bar Plots", "Line Graphs", "Scatter Plot/cells", "Scatter Plot/aggregate"):
        buttons[name] = band.slot(name).add_action(QPushButton(name))
    window.show()
    ctx = SimpleNamespace(window=window, runtime=SimpleNamespace(split=SimpleNamespace(active=False)))
    return ctx, band, buttons


def test_the_page_on_screen_owns_its_slot_even_before_the_band_shows_it(qtbot, monkeypatch):
    ctx, band, buttons = _band(qtbot)
    band.show_slot("Bar Plots")                         # the band still shows the last leaf …
    monkeypatch.setattr(inspector_service, "current_leaf", lambda _ctx: "Line Graphs")   # … the page has changed
    assert inspector_panels._is_current(ctx, buttons["Line Graphs"])
    assert not inspector_panels._is_current(ctx, buttons["Bar Plots"])


def test_a_page_with_two_modes_is_told_apart_by_the_one_shown(qtbot, monkeypatch):
    ctx, band, buttons = _band(qtbot)
    monkeypatch.setattr(inspector_service, "current_leaf", lambda _ctx: "Scatter Plot")
    band.show_slot("Scatter Plot/aggregate")
    assert inspector_panels._is_current(ctx, buttons["Scatter Plot/aggregate"])
    assert not inspector_panels._is_current(ctx, buttons["Scatter Plot/cells"])
    band.show_slot("Bar Plots")                         # neither mode shown yet: either answers for the page
    assert inspector_panels._is_current(ctx, buttons["Scatter Plot/cells"])
