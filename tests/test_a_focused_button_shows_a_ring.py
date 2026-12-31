"""A button with keyboard focus looks different from one without: it shows the focus ring.

Measured before the ring existed: giving any ``QPushButton`` or ``QToolButton`` focus changed 0 pixels. The
application sheet styled ``:focus`` only on fields and combos, and ``* { outline: 0 }`` switches off Qt's own focus
rectangle, so a keyboard user could not see where Tab had gone. The ring recolours the button's own edge (the shared
``QPushButton:focus`` rule in ``ui.theme.qss``, the per-kind rules in ``ui.buttons.qss`` and the named-button rules
from ``ui.theme.FOCUS_RING_NAMED``), so a focused button is exactly the size it was.

Measured on the rendered pixels, with the application sheet installed: the edge pixel in the middle of the button's
left side must be the ring's colour when focused and something else when not, and the size hint must not move. A
rule that is present but outranked (a kind's or an object name's own edge rule) renders nothing, which is what the
pixels catch and a reading of the sheet would not.

The roster test holds the other half: every object-name button rule that draws an edge is either ringed or named in
:data:`NO_RING` with the reason, so a new named button cannot quietly go without a ring.
"""

from __future__ import annotations

import re

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QToolButton, QVBoxLayout, QWidget

from ui import buttons, theme
from widgets.chip_group import ChipGroup
from widgets.segmented_control import SegmentedControl

#: Object-name button rules that draw an edge and get no ring, each with its reason. A name here that no rule in the
#: sheet carries any more fails :func:`test_every_named_button_with_an_edge_is_ringed_or_says_why_not`.
NO_RING = {
    "WellButton": "a legacy plate-well rule no widget carries; the plate is painted by widgets.well_plate_selector",
    "StepperUp": "a stepper arrow: no edge of its own but a divider; the stepper's frame shows its focus",
    "StepperDown": "a stepper arrow: no edge of its own but a divider; the stepper's frame shows its focus",
    "StepperMinus": "a stepper arrow: no edge of its own but a divider; the stepper's frame shows its focus",
    "StepperPlus": "a stepper arrow: no edge of its own but a divider; the stepper's frame shows its focus",
    "EmptyStateAction": "ringed by its own widget sheet (widgets.empty_state), which outranks the application's",
}


#: The rows ``ui.theme.link_row_qss`` styles, which carries its own ring.
LINK_ROWS = {"HomeRecentTile", "EmptyStateEntry"}


def _host(button) -> tuple[QWidget, QLineEdit]:
    """*button* in a window beside a field that holds the focus first: shown alone, a button takes the focus on
    show, and the unfocused picture would then be a focused one."""
    host = QWidget()
    lay = QVBoxLayout(host)
    sink = QLineEdit()
    lay.addWidget(sink)
    lay.addWidget(button)
    host.resize(200, 90)
    host.show()
    host.activateWindow()
    sink.setFocus()
    QApplication.processEvents()
    return host, sink


def _left_edge(image) -> str:
    return image.pixelColor(0, image.height() // 2).name()


def _measure(widget, focus_target=None):
    """``(unfocused image, focused image, size hint before, size hint after, host)`` of *focus_target* (by default
    *widget* itself), with *widget* shown in a window."""
    host, _sink = _host(widget)
    target = focus_target or widget
    before_hint = target.sizeHint()
    before = target.grab().toImage()
    target.setFocus(Qt.TabFocusReason)
    QApplication.processEvents()
    assert target.hasFocus(), "the measurement needs the button to hold the focus"
    after = target.grab().toImage()
    return before, after, before_hint, target.sizeHint(), host


def _plain_push():
    return QPushButton("Export")


def _plain_tool():
    b = QToolButton()
    b.setText("More")
    b.setFocusPolicy(Qt.StrongFocus)
    return b


def _kind(kind, cls):
    def make():
        b = buttons.button("Run", kind) if cls is QPushButton else buttons.tool_button(kind=kind)
        if cls is QToolButton:
            b.setText("Run")
            b.setFocusPolicy(Qt.StrongFocus)
        return b
    return make


def _mode_tool(armed_fill: bool):
    def make():
        b = buttons.mode_tool("Delete cell")
        if armed_fill:
            b.setProperty("armedFill", True)
        b.setFocusPolicy(Qt.StrongFocus)
        b.setChecked(True)
        return b
    return make


def _named_checked(name: str):
    def make():
        b = QToolButton()
        b.setObjectName(name)
        b.setText("Aa")
        b.setCheckable(True)
        b.setChecked(True)
        b.setFocusPolicy(Qt.StrongFocus)
        return b
    return make


#: (case, factory, the token the focused edge is drawn in)
CASES = (
    ("plain push button", _plain_push, "accent"),
    ("plain tool button", _plain_tool, "accent"),
    *((f"{k} push button", _kind(k, QPushButton), "on_accent" if k == "primary" else "accent") for k in buttons.KINDS),
    *((f"{k} tool button", _kind(k, QToolButton), "on_accent" if k == "primary" else "accent") for k in buttons.KINDS),
    ("tool pressed in (selected fill)", _mode_tool(False), "selected_fg"),
    ("tool pressed in (accent fill)", _mode_tool(True), "on_accent"),
    ("checked icon button (accent edge)", _named_checked("IconButton"), "selected_fg"),
    ("checked phone text-size button (accent fill)", _named_checked("PhoneTextSizeButton"), "on_accent"),
)


@pytest.fixture(params=theme.available_themes())
def palette(request):
    theme.apply_theme(request.param)
    QApplication.instance().setStyleSheet(theme.qss())
    yield request.param
    theme.apply_theme("blue")
    QApplication.instance().setStyleSheet(theme.qss())


@pytest.mark.parametrize("case, factory, token", CASES, ids=[c[0] for c in CASES])
def test_a_focused_button_draws_its_edge_in_the_ring_colour_and_keeps_its_size(qtbot, palette, case, factory, token):
    button = factory()
    before, after, hint_before, hint_after, _host_widget = _measure(button)
    ring = getattr(theme.Colors, token).lower()
    assert _left_edge(after) == ring, (
        f"{palette}: a focused {case} draws its edge {_left_edge(after)}, not the ring's {token} {ring}")
    assert _left_edge(before) != ring, f"{palette}: an unfocused {case} already draws the ring colour {ring}"
    assert hint_after == hint_before, f"{palette}: focusing a {case} moved its size hint {hint_before} -> {hint_after}"
    assert before.size() == after.size()


def test_a_segment_and_a_chip_are_ringed_too(qtbot, palette):
    """Two named buttons whose own rules outrank the shared one, through their real widgets."""
    seg = SegmentedControl()
    seg.addSegment("Grid")
    seg.addSegment("List")
    seg.setCurrentIndex(0)
    unchecked = [b for b in seg.findChildren(QToolButton) if not b.isChecked()][0]
    unchecked.setFocusPolicy(Qt.StrongFocus)
    _b, after, hint_b, hint_a, _h = _measure(seg, focus_target=unchecked)
    assert _left_edge(after) == theme.Colors.accent.lower()
    assert hint_a == hint_b

    chips = ChipGroup()
    chips.addChip("A01")
    chips.addChip("A02")
    chip = [b for b in chips.findChildren(QToolButton) if not b.isChecked()][0]
    chip.setFocusPolicy(Qt.StrongFocus)
    before, after, hint_b, hint_a, _h = _measure(chips, focus_target=chip)
    assert _left_edge(after) == theme.Colors.accent.lower()
    assert _left_edge(before) != theme.Colors.accent.lower()
    assert hint_a == hint_b


def test_a_push_button_takes_the_ring_by_a_click_and_a_tool_button_only_by_tab(qapp):
    """What the row's "where Qt allows" comes to: Qt has no keyboard-only focus state, so the ring follows the
    focus policy. A push button takes focus by a click (``StrongFocus``), a tool button only by Tab (``TabFocus``)."""
    assert QPushButton().focusPolicy() == Qt.StrongFocus
    assert QToolButton().focusPolicy() == Qt.TabFocus


def _named_button_rules_with_an_edge(sheet: str) -> set[str]:
    sheet = re.sub(r"/\*.*?\*/", "", sheet, flags=re.S)
    names = set()
    for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", sheet):
        edges = [d for d in body.split(";") if re.match(r"\s*border(-color|-top|-left|-right|-bottom)?\s*:", d)]
        if not edges or all(re.search(r":\s*(none|0|0px)\s*$", d) for d in edges):
            continue
        for part in sel.split(","):
            m = re.search(r"Q(?:Push|Tool)Button#(\w+)[^\s]*$", part.strip())
            if m:
                names.add(m.group(1))
    return names


def test_every_named_button_with_an_edge_is_ringed_or_says_why_not():
    # A pane's sheet joins the application sheet when its module is imported; import the ones that carry named buttons,
    # so the answer does not depend on which tests ran before this one in the same process.
    import review.features.image_browser.image_table._shelf_qss  # noqa: F401
    ringed = {re.search(r"#(\w+)$", re.split(r"[:\[]", sel.split()[-1])[0]).group(1)
              for sel in (*theme.FOCUS_RING_NAMED, *theme.FOCUS_RING_ON_ACCENT_FILL)}
    # ``link_row_qss`` carries its own ring, so the rows it styles are ringed wherever they are drawn.
    ringed |= LINK_ROWS
    named = _named_button_rules_with_an_edge(theme.qss())
    missing = sorted(named - ringed - set(NO_RING))
    assert not missing, (
        f"named buttons draw an edge and get no focus ring: {missing}. Add each to ui.theme.FOCUS_RING_NAMED, or to "
        "NO_RING here with the reason")
    stale = sorted(set(NO_RING) - named)
    assert not stale, f"NO_RING names buttons no rule in the sheet draws an edge for any more: {stale}"
    not_named = sorted(ringed - named - LINK_ROWS)
    assert not not_named, f"FOCUS_RING_NAMED names buttons no rule gives an edge: {not_named}"
