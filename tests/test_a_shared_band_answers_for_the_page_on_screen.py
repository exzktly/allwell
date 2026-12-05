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
    monkeypatch.setattr(inspector_panels, "_page_modes", {})   # no page has declared its mode here
    band.show_slot("Bar Plots")                         # the band still shows the last leaf …
    monkeypatch.setattr(inspector_service, "current_leaf", lambda _ctx: "Line Graphs")   # … the page has changed
    assert inspector_panels._is_current(ctx, buttons["Line Graphs"])
    assert not inspector_panels._is_current(ctx, buttons["Bar Plots"])


def test_a_page_with_two_modes_is_told_apart_by_the_one_shown(qtbot, monkeypatch):
    ctx, band, buttons = _band(qtbot)
    monkeypatch.setattr(inspector_panels, "_page_modes", {})   # no page has declared its mode here
    monkeypatch.setattr(inspector_service, "current_leaf", lambda _ctx: "Scatter Plot")
    band.show_slot("Scatter Plot/aggregate")
    assert inspector_panels._is_current(ctx, buttons["Scatter Plot/aggregate"])
    assert not inspector_panels._is_current(ctx, buttons["Scatter Plot/cells"])
    band.show_slot("Bar Plots")                         # neither mode shown yet: either answers for the page
    assert inspector_panels._is_current(ctx, buttons["Scatter Plot/cells"])


def test_a_page_that_says_its_mode_is_answered_by_its_mode_before_the_band_shows_it(qtbot, monkeypatch):
    """Arriving on Scatter in One-per-well mode, the inspector is filled while the band still shows the last page,
    so neither mode's slot is shown and the visibility rule above lets both answer: the Cells page's Appearance
    was the one shown (#1385 review row C2). A page that declares its mode is answered by its mode."""
    ctx, band, buttons = _band(qtbot)
    ctx.state = SimpleNamespace(scatter=SimpleNamespace(mode="aggregate"))
    monkeypatch.setattr(inspector_panels, "_page_modes", {"Scatter Plot": lambda c: c.state.scatter.mode})
    monkeypatch.setattr(inspector_service, "current_leaf", lambda _ctx: "Scatter Plot")
    band.show_slot("Bar Plots")                         # the band still shows the last page
    assert inspector_panels._is_current(ctx, buttons["Scatter Plot/aggregate"])
    assert not inspector_panels._is_current(ctx, buttons["Scatter Plot/cells"])
    ctx.state.scatter.mode = "cells"
    assert inspector_panels._is_current(ctx, buttons["Scatter Plot/cells"])
    assert not inspector_panels._is_current(ctx, buttons["Scatter Plot/aggregate"])
