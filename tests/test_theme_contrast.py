"""Every palette the application offers meets the design language's contrast floors.

Pure arithmetic on the tokens (WCAG 2 relative luminance), for every theme in ``ui.theme.THEMES``: apply it,
read the role tokens, compute each pair. The floors are the design language's
(``_Docs/Markdowns/ARCHITECTURE.md`` §8, *The design language*):

- primary and secondary text at least 4.5 : 1 on the canvas, a card and a control — the WCAG AA floor for
  body text, which a label or a line of help is;
- the disabled ink at least 3.5 : 1 on the same three: it is what a placeholder is drawn in;
- an unset value (*not set*, *not recorded*, *n/a*) at 4.5 : 1, like any other text a reader must read, in the
  ink ``ui.text_roles.UNSET_INK`` names and the sheet's ``[unset="true"]`` rule really draws;
- the label on an accent fill (the primary button) and the text of a selected item at least 4.5 : 1;
- a destructive button's red label at least 4.5 : 1 on the control fill;
- a field's edge at least 3.0 : 1 on a card and on the canvas — the WCAG floor for the boundary of a control
  a person has to find — and a button's resting edge the same, since for a secondary button it is the only
  mark that it is a button;
- a quiet button's label, which has no fill or edge to mark it, in the accent's text ink at 4.5 : 1.

A palette that fails is named with every pair it fails, the measured ratio and the floor.
"""

from __future__ import annotations

import pytest

from ui import theme

SURFACES = ("canvas", "card", "control")

#: (what it is, ink token, ground tokens, floor)
FLOORS = (
    ("primary text", "text_primary", SURFACES, 4.5),
    ("secondary text", "text_secondary", SURFACES, 4.5),
    ("disabled ink (placeholder)", "text_disabled", SURFACES, 3.5),
    ("label on the primary button", "on_accent", ("accent", "accent_hover", "accent_pressed"), 4.5),
    ("accent as text (a link, a kicker, a selected value)", "accent_text", SURFACES, 4.5),
    ("selected item's text", "selected_fg", ("selected",), 4.5),
    ("destructive button's label", "danger", ("control",), 4.5),
    ("field edge", "field_edge", ("card", "canvas"), 3.0),
    ("button edge", "button_edge", ("card", "canvas"), 3.0),
    ("quiet button label", "accent_text", SURFACES, 4.5),
)


def _luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    assert len(h) == 6, f"{hex_colour!r} is not a #RRGGBB colour"

    def channel(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_arithmetic_matches_known_wcag_ratios():
    """The measuring stick, checked on pairs with published values before it measures anything."""
    assert contrast("#FFFFFF", "#000000") == pytest.approx(21.0)
    assert contrast("#777777", "#FFFFFF") == pytest.approx(4.48, abs=0.01)
    assert contrast("#767676", "#FFFFFF") == pytest.approx(4.54, abs=0.01)


def failures(name: str) -> list[str]:
    theme.apply_theme(name)
    try:
        c = theme.Colors
        out = []
        for what, ink, grounds, floor in FLOORS:
            for ground in grounds:
                ratio = contrast(getattr(c, ink), getattr(c, ground))
                if ratio < floor:
                    out.append(f"{what} ({ink} {getattr(c, ink)}) on {ground} {getattr(c, ground)}: "
                               f"{ratio:.2f} : 1, floor {floor}")
        return out
    finally:
        theme.apply_theme("blue")


@pytest.mark.parametrize("name", theme.available_themes())
def test_every_palette_meets_the_contrast_floors(name):
    bad = failures(name)
    assert not bad, f"the {name} palette fails:\n  " + "\n  ".join(bad)


def test_a_failing_palette_is_named_with_the_pair_it_fails(monkeypatch):
    """The check can fail: a palette with the white label the grey primary button once carried is caught."""
    monkeypatch.setitem(theme.THEMES, "probe", {"Colors": {**theme.THEMES["grey"]["Colors"],
                                                           "on_accent": "#FFFFFF"}})
    bad = failures("probe")
    assert bad[0] == "label on the primary button (on_accent #FFFFFF) on accent #2D8CEB: 3.46 : 1, floor 4.5"
    assert [line.split(" on ")[2].split(" ")[0] for line in bad] == ["accent", "accent_hover", "accent_pressed"]


@pytest.mark.parametrize("name", theme.available_themes())
def test_a_selected_well_s_edge_stands_off_its_fill(name):
    """The selected well's edge is a non-text mark on the accent fill: at least 3 : 1 against it. It was the accent's
    pressed shade, which a pressed-state contrast fix brought to 1.2 : 1 in grey (#1385 review row G9)."""
    import re

    theme.apply_theme(name)
    try:
        sheet, c = theme.qss(), theme.Colors
        for state in ("selected", "active"):
            rule = re.search(r'QPushButton#WellButton\[state="%s"\]\s*\{[^}]*\}' % state, sheet).group(0)
            fill = re.search(r"background-color:\s*(#[0-9A-Fa-f]{6})", rule).group(1)
            edge = re.search(r"border:\s*1px solid\s*(#[0-9A-Fa-f]{6})", rule).group(1)
            assert fill.upper() == c.accent.upper()
            assert contrast(edge, fill) >= 3.0, f"{name}: the {state} well's edge {edge} on {fill}: {contrast(edge, fill):.2f}"
    finally:
        theme.apply_theme("blue")


@pytest.mark.parametrize("name", theme.available_themes())
def test_an_unset_value_is_drawn_in_an_ink_that_meets_the_text_floor(name):
    """Design tracker P9: "not set" was drawn in the disabled ink, 4.0 : 1 on a card, under the 4.5 : 1 its 12-13 px
    text needs. The ink is read off the application sheet's own rule, so a sheet that went back to the disabled ink
    fails here whatever ``UNSET_INK`` says."""
    import re

    from ui import text_roles

    theme.apply_theme(name)
    try:
        sheet, c = theme.qss(), theme.Colors
        rule = re.search(r'QLabel\[unset="true"\]\s*\{\s*color:\s*(#[0-9A-Fa-f]{6});', sheet)
        assert rule, "the application sheet has no rule for an unset value"
        ink = rule.group(1)
        assert ink.upper() == getattr(c, text_roles.UNSET_INK).upper()
        low = {g: round(contrast(ink, getattr(c, g)), 2) for g in SURFACES if contrast(ink, getattr(c, g)) < 4.5}
        assert not low, f"{name}: not set in {ink} falls under 4.5 : 1 on {low}"
    finally:
        theme.apply_theme("blue")


@pytest.mark.parametrize("name", theme.available_themes())
def test_a_secondary_button_s_edge_and_a_quiet_button_s_ink_are_the_measured_tokens(name):
    """Design tracker P10. The floors above measure tokens; this reads the button rules the sheet really applies, so
    a rule that went back to a dimmer token, or a quiet button back to the secondary ink, fails here."""
    import re

    theme.apply_theme(name)
    try:
        sheet, c = theme.qss(), theme.Colors

        def rule(kind: str) -> str:
            return re.search(r'QPushButton\[variant="%s"\], QToolButton\[variant="%s"\]\s*\{[^}]*\}'
                             % (kind, kind), sheet).group(0)

        edge = re.search(r"border-color:\s*(#[0-9A-Fa-f]{6})", rule("default")).group(1)
        ink = re.search(r"[^-]color:\s*(#[0-9A-Fa-f]{6})", rule("quiet")).group(1)
        assert edge.upper() == c.button_edge.upper()
        assert ink.upper() == c.accent_text.upper()
        low = {g: round(contrast(edge, getattr(c, g)), 2) for g in ("card", "canvas")
               if contrast(edge, getattr(c, g)) < 3.0}
        assert not low, f"{name}: a secondary button's edge {edge} is under 3 : 1 on {low}"
    finally:
        theme.apply_theme("blue")
