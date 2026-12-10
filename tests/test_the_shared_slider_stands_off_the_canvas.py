"""The shared slider's handle and its groove are seen against the canvas in every palette.

``widgets.styled_slider.StyledSlider`` paints itself. Its handle took the control fill and its groove
``border_subtle``; measured in the grey palette the application starts in, the handle was 1.37 : 1 on the canvas and
the groove past the handle 1.03 : 1, so the track was invisible and the value hard to find. A slider's handle and
track are the boundary of a control a person has to find and move, so they take the WCAG floor for one: 3 : 1.

Two halves. The arithmetic checks the colours the slider asks for (``handle_color`` / ``groove_color``) on the
canvas and on a card, the two surfaces a slider sits on, in every palette ``ui.theme`` offers. The pixel test checks
that those colours are what the slider actually paints at the handle's centre and on the groove past it, in every
palette, so a paint call that stops reading them is caught as well.
"""

from __future__ import annotations

import pytest

from ui import theme

pytest.importorskip("PySide6")

from tests.test_theme_contrast import contrast  # noqa: E402
from widgets.styled_slider import StyledSlider, groove_color, handle_color  # noqa: E402

FLOOR = 3.0


def _ratios(name: str) -> dict[str, float]:
    theme.apply_theme(name)
    try:
        c = theme.Colors
        return {f"{part} on {ground}": contrast(colour, getattr(c, ground))
                for part, colour in (("handle", handle_color()), ("groove", groove_color()))
                for ground in ("canvas", "card")}
    finally:
        theme.apply_theme("blue")


@pytest.mark.parametrize("name", theme.available_themes())
def test_the_handle_and_the_groove_reach_three_to_one_on_the_canvas_and_a_card(name):
    ratios = _ratios(name)
    low = {k: round(v, 2) for k, v in ratios.items() if v < FLOOR}
    assert not low, f"the {name} palette's slider falls below {FLOOR} : 1: {low}"


@pytest.mark.parametrize("name", theme.available_themes())
def test_the_slider_paints_the_handle_and_groove_colours(qtbot, name):
    theme.apply_theme(name)
    try:
        slider = StyledSlider()
        qtbot.addWidget(slider)
        slider.setRange(0, 100)
        slider.setValue(20)
        slider.resize(300, slider.sizeHint().height())
        image = slider.grab().toImage()
        cy = slider.height() // 2
        handle_x = round(slider.value_x(20))
        lo, hi = slider._track_bounds()
        past_x = round((handle_x + slider._handle_d() / 2 + hi) / 2)
        assert image.pixelColor(handle_x, cy).name() == handle_color().lower()
        assert image.pixelColor(past_x, cy).name() == groove_color().lower()
    finally:
        theme.apply_theme("blue")
