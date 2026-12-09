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
five. It is the lightest magenta that keeps every bar here (row U80: CIEDE2000 18.2 at its worst, 3.44:1 on black), so
:data:`DIVISION_CONTRAST` holds it at that lightness: the plum it replaced was 3.12:1.
"""

from __future__ import annotations

import itertools
import math

import pytest

from tests._ciede import VISIONS, contrast, de2000, lab, rgb, seen
from ui import theme

INKS = ("track_linked", "track_no_parent", "track_no_daughter", "track_no_parent_no_daughter", "track_division")
SATURATED_INKS = INKS[1:]       # the problem states and the division
MIN_APART = 18.0          # measured worst pair: 22.0 (track_linked against the violet)
MIN_CONTRAST = 3.0        # measured weakest: track_no_daughter, 3.36
DIVISION_CONTRAST = 3.4   # row U80: the division's magenta measures 3.44; the plum before it, #98347C, 3.12
GROUNDS = {"black": "#000000"}      # a crop is windowed to its 1st-99.9th percentile, so its background is dark; no ink can read on every grey
#: What else is drawn over a frame in the editor, and the app's focused-cell mark.
STRIP = ("peek_outline", "warn", "accent", "success", "focused_cell")
MIN_FROM_STRIP = 18.0     # measured worst: track_no_daughter against the grey theme's success, 18.4 (deuteranopia)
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


@pytest.mark.parametrize("ground", sorted(GROUNDS))
def test_every_outline_reads_on_the_crop_s_ground(ground):
    weak = {n: round(contrast(_hex(n), GROUNDS[ground]), 2) for n in INKS if contrast(_hex(n), GROUNDS[ground]) < MIN_CONTRAST}
    assert not weak, f"under {MIN_CONTRAST}:1 on {ground}: {weak}"


def test_the_division_is_the_lighter_magenta():
    """Row U80: the plum read dark on a dark frame (3.12:1); the division is as light as the bars above allow."""
    ink = _hex("track_division")
    assert contrast(ink, GROUNDS["black"]) >= DIVISION_CONTRAST, f"track_division {ink}: {contrast(ink, GROUNDS['black']):.2f}:1"
    assert contrast("#98347C", GROUNDS["black"]) < DIVISION_CONTRAST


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
