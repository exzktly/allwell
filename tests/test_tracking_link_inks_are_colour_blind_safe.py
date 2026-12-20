"""The four outlines of the track viewer and editor stay apart under colour-vision deficiency, and read on the crop's ground.

A cell is outlined in ``track_linked`` (linked both ways), ``track_no_parent``, ``track_no_daughter``,
``track_no_parent_no_daughter`` or ``track_division`` (a mother where she divides and her daughters where they appear, row
U78). Measured as the run plate's guard measures (``tests/test_run_plate_is_colour_blind_safe.py``):
CIEDE2000 between every pair under normal vision, the four red/green simulations and tritanopia. The outline is one pixel
wide over a grey crop, so each ink is also held to WCAG's 3:1 for graphical objects against black, the crop's background. The
words in the legend and on the cell's card carry the state as well, so this is the second signal, not the only one.

Linked is the healthy majority of every frame, so it is a quiet neutral and the three problem states are saturated (row U41,
the user's choice): measured as CIELAB chroma. Linked and no daughter are also held apart from what else the editor draws
over a frame (the peek white, the ghost's amber, the pick accent, the success green) and from the app's focused-cell yellow,
which ``track_no_daughter`` used to share, in every theme; so is the division's magenta, which has the narrowest room of the
five. :data:`DIVISION_CONTRAST` holds it at WCAG's 4.5:1 on black (row U83: it measures 4.52, CIEDE2000 18.2 at its worst; the
plum it replaced was 3.12:1 and the magenta after that 3.44:1). A magenta that light fits only beside a light Linked grey and a
violet off the saturated #B040FF, so :func:`test_the_link_inks_are_the_measured_palette` pins the three together. The violet
is held to the strip's inks too, all but the pick accent (:data:`VIOLET_EXEMPT`, row U85): a picked cell is told from it by
the ring's shape, which ``tests/test_tracking_pick_ring_shape.py`` measures.
"""

from __future__ import annotations

import itertools
import math

import pytest

from tests._ciede import VISIONS, contrast, de2000, lab, rgb, seen
from ui import theme

INKS = ("track_linked", "track_no_parent", "track_no_daughter", "track_no_parent_no_daughter", "track_division")
SATURATED_INKS = INKS[1:]       # the problem states and the division
MIN_APART = 18.0          # measured worst pair: 18.2 (track_linked against track_division, deuteranopia)
MIN_CONTRAST = 3.0        # measured weakest: track_no_daughter, 3.36
DIVISION_CONTRAST = 4.5   # row U83: the division's magenta measures 4.52; #A23884 before it 3.44, the plum #98347C 3.12
GROUNDS = {"black": "#000000"}      # a crop is windowed to its 1st-99.9th percentile, so its background is dark; no ink can read on every grey
#: What else is drawn over a frame in the editor, and the app's focused-cell mark.
STRIP = ("peek_outline", "warn", "accent", "success", "focused_cell")
MIN_FROM_STRIP = 18.0     # measured worst: track_division against the grey theme's accent, 18.06 (deuteranopia)
QUIET = 5.0               # CIELAB chroma at most: a neutral (track_linked measures 0.0)
SATURATED = 40.0          # CIELAB chroma at least (the weakest problem ink, track_no_parent, measures 44.5)


def _hex(name):
    return getattr(theme.Colors, name)


def _chroma(hex_colour: str) -> float:
    _l, a, b = lab(rgb(hex_colour))
    return math.hypot(a, b)


def _worst(ink: str, names) -> tuple[float, str, str]:
    return min((de2000(lab(seen(ink, v)), lab(seen(_hex(n), v))), n, v) for n in names for v in VISIONS)


@pytest.mark.parametrize("vision", VISIONS)
def test_every_pair_of_outlines_stays_apart(vision):
    d, a, b = min((de2000(lab(seen(_hex(a), vision)), lab(seen(_hex(b), vision))), a, b)
                  for a, b in itertools.combinations(INKS, 2))
    assert d >= MIN_APART, f"under {vision}, {a} and {b} are only CIEDE2000 {d:.1f} apart (need {MIN_APART})"


@pytest.mark.parametrize("vision", VISIONS)
def test_the_off_plane_mark_stays_apart_from_every_link_ink(vision):
    """The film marks where a cell is on a plane its object does not occupy in ``track_off_plane`` (§6.14). The blue-grey it
    replaced, #6F86A0, was CIEDE2000 4.7 from the division's magenta under deuteranopia; a mark that reads as a link state says
    something false, so it is held to the same floor as the link inks are to each other."""
    d, other = min((de2000(lab(seen(_hex("track_off_plane"), vision)), lab(seen(_hex(n), vision))), n) for n in INKS)
    assert d >= MIN_APART, f"under {vision}, track_off_plane is only CIEDE2000 {d:.1f} from {other} (need {MIN_APART})"


def test_the_off_plane_mark_reads_on_the_crop_s_ground_and_is_not_the_old_blue_grey():
    ink = _hex("track_off_plane")
    assert contrast(ink, GROUNDS["black"]) >= MIN_CONTRAST, f"{ink}: {contrast(ink, GROUNDS['black']):.2f}:1 on black"
    assert ink.upper() == "#F0C060"
    assert min(de2000(lab(seen("#6F86A0", v)), lab(seen(_hex("track_division"), v))) for v in VISIONS) < MIN_APART


@pytest.mark.parametrize("ground", sorted(GROUNDS))
def test_every_outline_reads_on_the_crop_s_ground(ground):
    weak = {n: round(contrast(_hex(n), GROUNDS[ground]), 2) for n in INKS if contrast(_hex(n), GROUNDS[ground]) < MIN_CONTRAST}
    assert not weak, f"under {MIN_CONTRAST}:1 on {ground}: {weak}"


def test_the_division_is_the_lighter_magenta():
    """Rows U80 and U83: the plum read dark on a dark frame (3.12:1); the division reaches 4.5:1."""
    ink = _hex("track_division")
    assert contrast(ink, GROUNDS["black"]) >= DIVISION_CONTRAST, f"track_division {ink}: {contrast(ink, GROUNDS['black']):.2f}:1"
    assert contrast("#98347C", GROUNDS["black"]) < DIVISION_CONTRAST
    assert contrast("#A23884", GROUNDS["black"]) < DIVISION_CONTRAST


def test_the_link_inks_are_the_measured_palette():
    """Row U83: the division reaches 4.5:1 only because Linked and the violet moved with it. A search of the RGB cube found no
    magenta of 4.3:1 or more that keeps the bars beside the grey #8C8C8C (it closes on it and on the grey theme's accent under
    deuteranopia), nor one at 4.5:1 beside the violet #B040FF (protanopia, tritanopia). The three are a set; changing one alone
    either fails the bars above or gives up the division's lightness, so a change here is a new search, not an edit."""
    assert {n: _hex(n).upper() for n in INKS} == {
        "track_linked": "#AAAAAA",
        "track_no_parent": "#00E5FF",
        "track_no_daughter": "#C40014",
        "track_no_parent_no_daughter": "#BA66FC",
        "track_division": "#B45190",
    }


def test_linked_is_a_quiet_neutral_and_every_problem_state_is_saturated():
    assert _chroma(_hex("track_linked")) <= QUIET, f"track_linked {_hex('track_linked')} is chroma {_chroma(_hex('track_linked')):.1f}"
    dull = {n: round(_chroma(_hex(n)), 1) for n in SATURATED_INKS if _chroma(_hex(n)) < SATURATED}
    assert not dull, f"problem inks under chroma {SATURATED}: {dull}"


@pytest.mark.parametrize("name", theme.available_themes())
@pytest.mark.parametrize("ink", ("track_linked", "track_no_daughter", "track_division"))
def test_linked_and_no_daughter_stand_apart_from_the_editor_s_other_inks_and_the_focused_cell(name, ink):
    theme.apply_theme(name)
    try:
        apart, other, vision = _worst(_hex(ink), STRIP)
        assert apart >= MIN_FROM_STRIP, f"{name}: {ink} is only CIEDE2000 {apart:.1f} from {other} under {vision}"
    finally:
        theme.apply_theme("blue")


#: The strip's inks the violet is not held to, each with its reason (row U85). The pick accent is close to the violet under
#: deuteranopia (CIEDE2000 1.4 from the blue theme's, 4.5 from the grey theme's) and no violet clears 18 from it while keeping
#: every other bar (the row's search of the RGB cube found none; the best, #6C00F9, reached 13.7). What keeps a picked cell
#: and a violet cell apart is the ring's shape: every accent ring over a cell is a double line and every state outline one
#: band, measured with colour ignored by ``tests/test_tracking_pick_ring_shape.py``.
VIOLET_EXEMPT = {"accent": "the pick ring is told from a state outline by its shape (tests/test_tracking_pick_ring_shape.py)"}


@pytest.mark.parametrize("name", theme.available_themes())
def test_the_violet_stands_apart_from_the_editor_s_other_inks_but_the_pick_accent(name):
    theme.apply_theme(name)
    try:
        held = tuple(s for s in STRIP if s not in VIOLET_EXEMPT)
        apart, other, vision = _worst(_hex("track_no_parent_no_daughter"), held)
        assert apart >= MIN_FROM_STRIP, f"{name}: track_no_parent_no_daughter is only CIEDE2000 {apart:.1f} from {other} under {vision}"
    finally:
        theme.apply_theme("blue")


def test_the_violet_s_exemption_still_describes_a_real_closeness():
    """The exemption is live: were the violet 18 from the accent in every theme, it would be hiding nothing and should go."""
    worst = []
    for name in theme.available_themes():
        theme.apply_theme(name)
        try:
            worst.append(_worst(_hex("track_no_parent_no_daughter"), tuple(VIOLET_EXEMPT))[0])
        finally:
            theme.apply_theme("blue")
    assert min(worst) < MIN_FROM_STRIP, worst


def test_no_daughter_and_the_focused_cell_are_different_colours_and_linked_is_not_the_app_s_cell_outline():
    """``track_no_daughter`` shared ``focused_cell``'s yellow; Linked has its own token, so ``cell_outline`` (the app-wide
    boundary ink, Scatter's cell popup and Segmentation's kept cells) keeps its red."""
    assert _hex("track_no_daughter").upper() != _hex("focused_cell").upper()
    assert _hex("track_linked").upper() != _hex("cell_outline").upper()


def test_the_viewer_draws_with_exactly_these_tokens():
    from review.features.tracking import link_state_compute as ls
    from review.features.tracking.viewer_view import LINK_INKS

    assert [LINK_INKS[s] for s in ls.STATES] == list(INKS)


def test_a_palette_with_the_new_inks_close_together_is_rejected():
    """The bar bites: cyan against a light blue merges under every vision."""
    assert de2000(lab(seen("#00E5FF", "normal")), lab(seen("#4AE0F5", "normal"))) < MIN_APART


def test_the_old_inks_would_be_rejected():
    """The bars bite on what this replaced: the red Linked is no neutral, and the yellow no daughter was the focused cell's
    own value, CIEDE2000 0 from it."""
    assert _chroma("#FF4040") > QUIET
    assert _worst("#FFE640", STRIP)[0] < MIN_FROM_STRIP
