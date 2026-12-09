"""Row U24: the hold-to-peek outline is told apart from every link-state ink and from the pick, success and warning inks.

Measured the way ``tests/test_tracking_link_inks_are_colour_blind_safe.py`` measures the link inks (CIEDE2000 under normal vision, the
four red/green simulations and tritanopia, and WCAG contrast against the black the picture is drawn on). The peek was ``accent2``, a
violet that sat on the "no parent and no daughter" violet; the bar must reject that, and the new ink must meet it in every palette.
"""

from __future__ import annotations

import inspect

import pytest

from review.features.tracking import editor_view
from review.features.tracking.viewer_view import LINK_INKS
from tests._ciede import VISIONS, contrast, de2000, lab, seen
from ui import theme

MIN_APART = 14.0              # measured worst pair for the white peek ink: 15.2 (protanopia, against "no parent")
MIN_CONTRAST = 3.0
OTHERS = ("accent", "success", "warn")      # what else is outlined in the strip: the pick, a target, a cut


def _hex(name: str) -> str:
    return getattr(theme.Colors, name)


def worst(ink: str, names) -> tuple[float, str, str]:
    return min((de2000(lab(seen(ink, v)), lab(seen(_hex(n), v))), n, v) for n in names for v in VISIONS)


@pytest.mark.parametrize("name", theme.available_themes())
def test_the_peek_ink_stands_apart_from_every_link_ink_and_the_strip_s_other_inks(name):
    theme.apply_theme(name)
    try:
        apart, other, vision = worst(theme.Colors.peek_outline, (*LINK_INKS.values(), *OTHERS))
        assert apart >= MIN_APART, f"{name}: the peek ink is only CIEDE2000 {apart:.1f} from {other} under {vision}"
        assert contrast(theme.Colors.peek_outline, "#000000") >= MIN_CONTRAST
    finally:
        theme.apply_theme("blue")


def test_the_old_peek_ink_would_be_rejected():
    """The bar bites: ``accent2`` (the violet the peek was drawn in) is under it from a link-state ink."""
    apart, other, _vision = worst(theme.Colors.accent2, (*LINK_INKS.values(), *OTHERS))
    assert apart < MIN_APART, f"accent2 is {apart:.1f} from {other}: the bar does not reject it"


def test_the_editor_draws_the_peek_in_that_token():
    assert "peek_outline" in inspect.getsource(editor_view.TrackEditor._show_onion)
