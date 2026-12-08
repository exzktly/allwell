"""The four outlines of the track viewer stay apart under colour-vision deficiency, and read on the crop's ground.

The viewer outlines a cell in ``cell_outline`` (linked), ``track_no_parent``, ``track_no_daughter`` or
``track_no_parent_no_daughter``. Measured as the run plate's guard measures (``tests/test_run_plate_is_colour_blind_safe.py``):
CIEDE2000 between every pair under normal vision, the four red/green simulations and tritanopia. The outline is one pixel
wide over a grey crop, so each ink is also held to WCAG's 3:1 for graphical objects against black, the crop's background. The words
in the legend and on the cell's card carry the state as well, so this is the second signal, not the only one.
"""

from __future__ import annotations

import itertools

import pytest

from tests._ciede import VISIONS, contrast, de2000, lab, seen
from ui import theme

INKS = ("cell_outline", "track_no_parent", "track_no_daughter", "track_no_parent_no_daughter")
MIN_APART = 18.0          # measured worst pair: 21.5 (deuteranopia)
MIN_CONTRAST = 3.0
GROUNDS = {"black": "#000000"}      # a crop is windowed to its 1st-99.9th percentile, so its background is dark; no ink can read on every grey


def _hex(name):
    return getattr(theme.Colors, name)


@pytest.mark.parametrize("vision", VISIONS)
def test_every_pair_of_outlines_stays_apart(vision):
    d, a, b = min((de2000(lab(seen(_hex(a), vision)), lab(seen(_hex(b), vision))), a, b)
                  for a, b in itertools.combinations(INKS, 2))
    assert d >= MIN_APART, f"under {vision}, {a} and {b} are only CIEDE2000 {d:.1f} apart (need {MIN_APART})"


@pytest.mark.parametrize("ground", sorted(GROUNDS))
def test_every_outline_reads_on_the_crop_s_ground(ground):
    weak = {n: round(contrast(_hex(n), GROUNDS[ground]), 2) for n in INKS if contrast(_hex(n), GROUNDS[ground]) < MIN_CONTRAST}
    assert not weak, f"under {MIN_CONTRAST}:1 on {ground}: {weak}"


def test_the_viewer_draws_with_exactly_these_tokens():
    from review.features.tracking import link_state_compute as ls
    from review.features.tracking.viewer_view import LINK_INKS

    assert [LINK_INKS[s] for s in ls.STATES] == list(INKS)


def test_a_palette_with_the_new_inks_close_together_is_rejected():
    """The bar bites: cyan against a light blue merges under every vision."""
    assert de2000(lab(seen("#00E5FF", "normal")), lab(seen("#4AE0F5", "normal"))) < MIN_APART
