"""What Home's plate actually paints, sampled from the rendered widget.

``test_home_plate_colors.py`` measures the tokens; this measures pixels, because
the two can disagree. The tokens were never the whole story: the plate dimmed
three states through ``QColor.darker`` on the way to the screen, so a table of
readable-looking greys arrived as three near-black wells and a legend whose
swatches showed colours no well on the plate carried.

Sampling the widget is the only way to assert the thing the reader sees.
"""
from __future__ import annotations

import pytest

from PySide6.QtGui import QColor, QImage

from ui import theme
from review.features.home import collect as hc
from review.features.home.plate_panel import (
    NEUTRAL_STATES,
    STATE_TOKENS,
    build_home_plate,
    paint_plate,
)

pytestmark = pytest.mark.qt

#: Derived from the renderer's own two rosters rather than restated. A
#: hand-written list here is a third place a new cell state has to be
#: remembered, and the one that fails as a `KeyError` deep inside a fixture
#: rather than as a message naming what was forgotten — which is what happened
#: when `csv_only` was added.
ALL_STATES = tuple(dict.fromkeys((*STATE_TOKENS, *NEUTRAL_STATES)))


def _relative_luminance(c: QColor) -> float:
    def channel(v: float) -> float:
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return (0.2126 * channel(c.red()) + 0.7152 * channel(c.green())
            + 0.0722 * channel(c.blue()))


def _contrast(a: QColor, b: QColor) -> float:
    la, lb = _relative_luminance(a), _relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _render(qapp) -> dict:
    """One well per state, rendered, sampled at each well's centre pixel."""
    wells = [f"A{i + 1:02d}" for i in range(len(ALL_STATES))]
    cells = dict(zip(wells, ALL_STATES))

    plate = build_home_plate(None)
    plate.show()
    plate.resize(900, 600)
    for _ in range(3):
        qapp.processEvents()
    plate.setEnabledWells(sorted(cells))
    paint_plate(plate, cells, {})
    for _ in range(3):
        qapp.processEvents()

    grid = plate._grid
    image = QImage(grid.size(), QImage.Format_ARGB32)
    image.fill(QColor(theme.Colors.card))
    grid.render(image)
    # The harness must not be able to pass by rendering nothing: a plate that
    # never painted returns the fill colour for every well, which would make
    # every "these two differ" assertion below trivially true in the wrong
    # direction and every "this is not the background" assertion fail loudly.
    assert image.size().width() > 0 and image.size().height() > 0

    out = {}
    for index, well in enumerate(wells):
        centre = grid._well_rect(0, index).center()
        out[cells[well]] = QColor(image.pixel(int(centre.x()), int(centre.y())))
    plate.deleteLater()
    return out


@pytest.fixture
def painted(qapp):
    return _render(qapp)


@pytest.fixture(params=theme.available_themes())
def painted_in_each_theme(request, qapp):
    """The same render under every registered theme, then the baseline back."""
    theme.apply_theme(request.param)
    try:
        yield request.param, _render(qapp)
    finally:
        theme.apply_theme("blue")


def test_the_plate_actually_painted(painted):
    """Guards every other assertion in this file: at least the four unmistakable
    status states must have landed as their own hues — and a failed well as the
    white no other state takes."""
    assert painted[hc.CELL_COMPLETE].green() > painted[hc.CELL_COMPLETE].red()
    assert min(painted[hc.CELL_FAILED].getRgb()[:3]) > 230
    assert painted[hc.CELL_NO_MEASUREMENTS].blue() > painted[hc.CELL_NO_MEASUREMENTS].red()
    assert painted[hc.CELL_PARTIAL].red() > painted[hc.CELL_PARTIAL].blue()


def test_no_coloured_well_is_painted_black(painted):
    """The report that started this: wells arriving as near-black cells against
    a near-black panel. Every state that carries a colour must be visible on the
    card it sits on."""
    panel = QColor(theme.Colors.card)
    dark = {
        state: (painted[state].name(), round(_contrast(painted[state], panel), 2))
        for state in STATE_TOKENS
        if _contrast(painted[state], panel) < 2.5
    }
    assert not dark, f"states painted into the background: {dark}"


def test_every_coloured_state_is_distinguishable_from_every_other(painted):
    """Pixel-level version of the token check: after the widget's own gradient
    and highlight, the states must still be told apart."""
    states = sorted(STATE_TOKENS)
    clashes = []
    for i, a in enumerate(states):
        for b in states[i + 1:]:
            ca, cb = painted[a], painted[b]
            steps = sum(abs(x - y) for x, y in
                        zip(ca.getRgb()[:3], cb.getRgb()[:3]))
            if steps < 60:
                clashes.append((a, b, ca.name(), cb.name(), steps))
    assert not clashes, f"indistinguishable once painted: {clashes}"


def test_the_absence_states_are_painted_as_plain_uncoloured_wells(painted):
    """Both leave the cell as the plate's own neutral well — and they cannot be
    confused with each other, because a plate holds one or the other, never
    both (``collect.plate_cells``)."""
    tones = {painted[state].name() for state in NEUTRAL_STATES}
    assert len(tones) == 1, f"absence states drew different cells: {tones}"
    for state in STATE_TOKENS:
        assert painted[state].name() not in tones


#: The least CIEDE2000 between the centre pixels of two states as *drawn*,
#: under every simulated vision. Lower than the token guard's 13
#: (``test_home_plate_is_colour_blind_safe.py``) because the sphere shading
#: blends the centre of every lit well toward white, which compresses every pair
#: toward each other — the run plate's own complete / queued pair, which Home
#: shares, is 11.5 here under deuteranopia. The palette this replaced drew
#: complete and failed 3.6 apart under deuteranopia in the grey theme.
_MIN_DRAWN_APART = 10.0


def test_every_state_is_told_apart_as_drawn_under_colour_blindness(painted_in_each_theme):
    """What the reader with colour-vision deficiency actually sees: the rendered
    pixels, simulated (Machado et al. 2009), including the uncoloured cell the
    two absence states share — which must not be mistaken for any painted
    state either."""
    from tests._ciede import VISIONS, de2000, lab, seen

    theme_name, px = painted_in_each_theme
    looks = {s: c.name() for s, c in px.items()}
    close = []
    for i, a in enumerate(ALL_STATES):
        for b in ALL_STATES[i + 1:]:
            if a in NEUTRAL_STATES and b in NEUTRAL_STATES:
                continue
            for vision in VISIONS:
                d = de2000(lab(seen(looks[a], vision)), lab(seen(looks[b], vision)))
                if d < _MIN_DRAWN_APART:
                    close.append((a, b, vision, round(d, 1)))
    assert not close, f"{theme_name} theme: states drawn too alike: {close}"


def test_a_selected_well_keeps_the_colour_of_its_state(qapp):
    """Selection is said by a rim, never by the fill, because the fill is the well's state.

    Without the rim a selected well is lit in its palette colour, and the palette's first colours are this legend's:
    the four wells of an unchecked dataset, all selected, drew blue, orange, teal and yellow beside a legend reading
    "Images, no measurements", "Partial" … with every count 0.
    """
    from review.features.home.collect import CELL_UNCHECKED

    wells = ["A01", "A02", "A03", "A04"]
    plate = build_home_plate(None)
    plate.show()
    plate.resize(900, 600)
    plate.setEnabledWells(wells)
    paint_plate(plate, {w: CELL_UNCHECKED for w in wells}, {})
    plate.setSelectedWellIds(["A01", "A02", "A03"])
    for _ in range(3):
        qapp.processEvents()
    grid = plate._grid
    image = QImage(grid.size(), QImage.Format_ARGB32)
    image.fill(QColor(theme.Colors.card))
    grid.render(image)
    centres = [QColor(image.pixel(int(c.x()), int(c.y())))
               for c in (grid._well_rect(0, i).center() for i in range(4))]
    plate.deleteLater()
    unselected = centres[3].name()
    assert [c.name() for c in centres[:3]] == [unselected] * 3
