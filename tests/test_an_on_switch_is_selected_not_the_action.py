"""An on switch draws in the selected fill, never the accent (design tracker P11).

The accent fill is the page's one primary button (design rules 3 and 4). Switches that were on were filled with the
same accent, so on Image Table *Generate* sat beside three accent switches. An on switch is a selected state: the
selected fill, an accent edge, and a knob in the selected item's text ink. Sampled from the pixels it paints, in
every palette, on the side of the track the knob has left.
"""

from __future__ import annotations

import pytest


@pytest.mark.parametrize("palette", ["grey", "blue"])
def test_an_on_switch_fills_its_track_with_the_selected_fill(qtbot, palette):
    from PySide6.QtGui import QColor

    from ui import theme
    from widgets.toggle_switch import ToggleSwitch

    theme.apply_theme(palette)
    try:
        sw = ToggleSwitch()
        qtbot.addWidget(sw)
        sw.resize(sw.sizeHint())
        sw.setChecked(True)
        sw._pos = 1.0                     # past the animation, where it settles
        img = sw.grab().toImage()
        track = sw.trackRect()
        inside = img.pixelColor(int(track.x() + track.height() * 0.5), int(track.center().y())).name().upper()
        assert inside == QColor(theme.Colors.selected).name().upper(), (palette, inside)
        assert inside != QColor(theme.Colors.accent).name().upper()
    finally:
        theme.apply_theme("blue")
