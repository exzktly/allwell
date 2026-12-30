"""Rows U47 and U48: the inspector's frame summary is the key to the outline colors, and the inspector reads as the Properties
panel does (folded sections summarised on their header, values and counts as numbers at one right edge, relatives and lost
cells as quiet buttons).

Driven through a real editor (``tests.test_tracking_editor_inspector.Rig``, J13's tracked dataset in field 001) and asserted
at the boundary a person sees: the pixels a swatch draws in, the text on a folded header, where a count's right edge lands,
which widget is visible where. The entries' words are written out here from the design, not read off the function.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFontInfo
from PySide6.QtWidgets import QLabel, QWidget

from review.features.tracking import editor_inspector_view as view
from review.features.tracking import editor_legend_compute as lc
from review.features.tracking import inspector_compute as ic
from review.features.tracking import link_state_compute as states
from review.features.tracking import problem_search_compute as psc
from review.features.tracking.viewer_view import link_ink
from tests.test_tracking_editor import _shown
from tests.test_tracking_editor_inspector import CENTRE, Rig, a_real_runs_columns  # noqa: F401 — fixtures
from tests.test_tracking_editor_tools import size_editor, TP, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme

pytest.importorskip("tifffile")


@pytest.fixture
def rig(qtbot, tmp_path):
    return Rig(qtbot, tmp_path)


def _inks(widget) -> set[str]:
    """Every color the widget draws, as ``#RRGGBB``."""
    image = widget.grab().toImage()
    return {QColor(image.pixel(x, y)).name().upper() for x in range(image.width()) for y in range(image.height())}


def _swatch_inks(button) -> set[str]:
    """Every opaque color of *button*'s swatch icon, as ``#RRGGBB``: the icon alone, so the anti-aliased text of a grey
    label cannot pass for the grey Linked swatch."""
    image = button.icon().pixmap(button.iconSize()).toImage()
    return {QColor(image.pixel(x, y)).name().upper() for x in range(image.width()) for y in range(image.height())
            if QColor.fromRgba(image.pixel(x, y)).alpha() > 0}


def _right_edge(widget, host) -> int:
    """Where *widget*'s rectangle ends, in *host*'s coordinates."""
    return widget.mapTo(host, QPoint(widget.width(), 0)).x()


def _ink_right(label, host) -> int:
    """Where *label*'s drawn text ends, in *host*'s coordinates: the last column of its picture holding a pixel of its text
    ink, read off a render of the label alone."""
    label.setAutoFillBackground(False)
    image = label.grab().toImage()
    ground = QColor(image.pixel(0, 0))
    last = max(x for x in range(image.width()) for y in range(image.height()) if QColor(image.pixel(x, y)) != ground)
    return label.mapTo(host, QPoint(round(last * label.width() / image.width()), 0)).x()


# ── U47: what the key names, with no widget ─────────────────────────────────────────────────────────────────


def test_a_frame_with_ghosts_adds_the_lost_entry_and_extras_are_everything_but_the_five_states():
    assert [e.word for e in lc.legend_entries(False, False, ghosts=True)] == [
        "Linked", "No parent", "No daughter", "No parent, no daughter", "Division", "Lost from the previous frame"]
    assert lc.legend_entries(False, False, ghosts=True)[-1].kind == lc.GHOST
    assert [e.word for e in lc.extra_entries(False, False)] == []
    assert [e.word for e in lc.extra_entries(True, True, True)] == [
        "Color is the track", "Previous frame (P held)", "Lost from the previous frame"]


# ── U47: the summary's rows are the key ─────────────────────────────────────────────────────────────────────


def test_each_cells_by_link_state_row_draws_its_states_swatch_in_the_states_ink_even_with_no_cell_in_that_state(rig):
    rig.goto(5)                                                       # 4 linked, 1 with no daughter, none in the other two
    assert isinstance(rig.ready(), ic.SummaryState)
    for state in states.STATES:
        entry = rig.inspector.button(view.COUNT_PREFIX + state)
        assert entry.text() == ic.COUNT_WORDS[state] and entry.property("variant") == "quiet"
        drawn = _swatch_inks(entry)                                       # the swatch only: anti-aliased label text can hold the grey Linked ink
        assert link_ink(state).upper() in drawn                        # the swatch, in the shared link ink
        others = {link_ink(s).upper() for s in states.STATES if s != state}
        assert not drawn & others                                     # and in no other state's
    assert not rig.inspector.button(view.COUNT_PREFIX + states.NO_PARENT).isEnabled()   # none here: still keyed in its ink


def test_by_track_the_rows_carry_no_swatch_and_the_track_line_keys_the_picture_and_p_adds_the_peek(rig):
    rig.goto(5)
    rig.key(Qt.Key_T)                                                 # outlines by track
    rig.qtbot.waitUntil(lambda: getattr(rig.inspector.state(), "by_track", False), timeout=10000)
    for state in states.STATES:
        assert link_ink(state).upper() not in _swatch_inks(rig.inspector.button(view.COUNT_PREFIX + state))
    key = rig.inspector.findChild(QWidget, view.KEY_PREFIX + lc.TRACK)
    assert key is not None, "by track, the summary names no track line"
    assert "Color is the track" in [lab.text() for lab in key.findChildren(QLabel)]
    assert theme.Colors.trace[1].upper() in _inks(key)
    rig.qtbot.keyPress(rig.canvas, Qt.Key_P)
    rig.qtbot.waitUntil(lambda: any(e.kind == lc.PEEK for e in rig.inspector.state().extras), timeout=10000)
    assert "Previous frame (P held)" in rig.inspector.texts()
    rig.qtbot.keyRelease(rig.canvas, Qt.Key_P)
    rig.qtbot.waitUntil(lambda: not any(e.kind == lc.PEEK for e in rig.inspector.state().extras), timeout=10000)
    rig.key(Qt.Key_T)
    rig.qtbot.waitUntil(lambda: not rig.inspector.state().by_track, timeout=10000)
    assert link_ink(states.NEITHER).upper() in _swatch_inks(rig.inspector.button(view.COUNT_PREFIX + states.NEITHER))


def test_a_lost_cell_is_a_quiet_button_drawn_with_the_ghosts_dashed_swatch(rig):
    rig.goto(6)                                                       # 7 is lost from frame 5
    summary = rig.ready()
    assert summary.lost == (7,) and [e.kind for e in summary.extras] == [lc.GHOST]
    lost = rig.inspector.button(view.LOST_PREFIX + "7")
    assert theme.Colors.warn.upper() in _inks(lost)
    assert lc.GHOST_MEANING in lost.toolTip()
    assert "Lost from the previous frame" not in [lab.text() for lab in rig.inspector.findChildren(QLabel)
                                                   if lab.isVisibleTo(rig.inspector) and lab.objectName() != "CollapsibleSectionTitle"]


def test_with_the_inspector_folded_the_key_is_a_caption_line_on_the_band_s_head_line_and_open_it_is_hidden(rig):
    editor, legend, band = rig.editor, rig.editor.legend(), rig.editor.lineage_band()
    assert rig.inspector.is_open() and not legend.isVisibleTo(editor)    # open: the summary is the key
    rig.inspector.set_open(False)
    size_editor(editor, 1368, 855)                                          # a 1440 x 900 desk's window
    rig.qtbot.waitUntil(lambda: editor.width() == 1368, timeout=5000)
    rig.qtbot.wait(20)
    assert legend.isVisibleTo(editor)
    # on the band's head line, from Spacing.lg past the band's own key to the band's right edge (rows U38, U47)
    assert legend.parent() is band and legend.geometry() == band.head_widget_rect()
    assert legend.x() >= band.key_end() + theme.Spacing.lg and legend.geometry().bottom() < band.head_height()
    assert [e.word for e in legend.shown_entries()] == [e.word for e in legend.entries()] == [states.WORDS[s] for s in states.STATES]
    rig.goto(6)                                                       # a frame with a ghost: the line keys it too
    rig.ready()
    assert [e.kind for e in legend.entries()][-1] == lc.GHOST
    assert len(legend.entries()) == 6
    words = [lab for lab in legend.findChildren(QLabel) if lab.text()]
    left_off = [e for e in legend.entries() if e not in legend.shown_entries()]
    assert all(e.word in legend.toolTip() for e in left_off)                # what does not fit is named in the tooltip, never lost
    if QFontInfo(words[0].font()).family() == "Inter":
        # In the app's own font (Inter, bundled) all six (the five states and the ghost) fit at 1368
        assert legend.shown_entries() == legend.entries()
    labels = [lab for lab in legend.findChildren(QLabel) if lab.text() and lab.isVisibleTo(legend)]
    assert labels
    assert len({lab.mapTo(legend, QPoint(0, lab.height() // 2)).y() for lab in labels}) == 1   # one line
    assert all(lab.property("textRole") == "help" for lab in labels)
    band.set_open(False)                                              # the band folded: the line goes to the frame bar's row
    bar = editor.frame_bar()
    assert legend.parent() is bar and bar.frame_row().indexOf(legend) > bar.frame_row().indexOf(bar.scrubber)
    assert legend.isVisibleTo(editor)
    band.set_open(True)
    assert legend.parent() is band and bar.layout().indexOf(legend) == -1 and legend.isVisibleTo(editor)
    rig.inspector.set_open(True)
    assert not legend.isVisibleTo(editor)


# ── U48: Properties parity ──────────────────────────────────────────────────────────────────────────────────


def test_a_folded_section_shows_what_it_holds_on_its_header_and_an_open_one_does_not(rig):
    state = rig.pick(3, 7)
    sections = {s.titleText(): s for s in rig.inspector.sections()}
    lineage = sections["Lineage"]
    preview = lineage.findChild(QLabel, view.SUMMARY_VALUE_NAME)
    assert preview is not None, "a folded section carries no summary on its header"
    assert not preview.isVisibleTo(lineage)
    rig.qtbot.mouseClick(lineage.header(), Qt.LeftButton)
    assert preview.isVisibleTo(lineage) and preview.text() == f"track {state.track_id}"
    more = sections[view.MORE_TITLE]                                   # folded from the start
    more_preview = more.findChild(QLabel, view.SUMMARY_VALUE_NAME)
    assert more_preview.isVisibleTo(more) and more_preview.text() == f"{len(state.more)} values"
    assert ic.section_summaries(state)["Measurements"] == f"{len(state.measures)} values"


def test_values_are_numbers_at_the_cards_right_edge(rig):
    rig.pick(3, 7)
    area = rig.inspector.value_label("Area (px)")
    assert area.property("textRole") == "number" and area.alignment() & Qt.AlignRight
    card = [s for s in rig.inspector.sections() if s.titleText() == "Measurements"][0]
    body = card.body()
    assert abs(_right_edge(area, body) - body.contentsRect().right() - 1) <= body.layout().contentsMargins().right() + 1


def test_every_count_of_every_section_ends_at_one_right_edge(rig):
    rig.goto(5)
    rig.ready()
    counts = [rig.inspector.value_label(f"count:{s}") for s in states.STATES]
    problems = [rig.inspector.value_label(f"problem:{k}") for k in psc.KINDS]
    for label in (*counts, *problems):
        assert label.property("textRole") == "number" and label.alignment() & Qt.AlignRight
    edges = {_ink_right(label, rig.inspector) for label in (*counts, *problems)}
    assert max(edges) - min(edges) <= 1, edges                        # the digits' ink ends in one column


def test_relatives_are_quiet_buttons_on_one_line_under_their_label(rig):
    rig.pick(3, 7)                                                    # 3 divides into 5 and 6 in the next frame
    state = rig.inspector.state()
    assert len(state.daughters) == 2
    daughters = [rig.inspector.button(view.CHIP_PREFIX + c.text) for c in state.daughters]
    assert all(b.property("variant") == "quiet" for b in daughters)
    host = rig.inspector
    # Positions are read once the section's layout has placed the chips: a geometry read before the layout's pending
    # pass sees both chips at their shared starting point (CI once read x = 20 for both).
    def placed() -> bool:
        return daughters[0].mapTo(host, QPoint(0, 0)) != daughters[1].mapTo(host, QPoint(0, 0))
    rig.qtbot.waitUntil(placed, timeout=2000)
    assert daughters[0].mapTo(host, QPoint(0, 0)).y() == daughters[1].mapTo(host, QPoint(0, 0)).y()
    assert daughters[0].mapTo(host, QPoint(0, 0)).x() < daughters[1].mapTo(host, QPoint(0, 0)).x()
    lineage = [s for s in rig.inspector.sections() if s.titleText() == "Lineage"][0]
    (caption,) = [lab for lab in lineage.body().findChildren(QLabel) if lab.text() == "Daughters"]
    assert caption.mapTo(host, QPoint(0, caption.height())).y() <= daughters[0].mapTo(host, QPoint(0, 0)).y()   # above them
    assert caption.mapTo(host, QPoint(0, 0)).x() <= daughters[0].mapTo(host, QPoint(0, 0)).x()


def test_next_and_frame_summary_are_quiet_buttons(rig):
    rig.goto(5)
    rig.ready()
    rig.press(view.COUNT_PREFIX + states.NEITHER)
    rig.ready()
    for name in (view.NEXT_NAME, view.SUMMARY_NAME):
        assert rig.inspector.button(name).property("variant") == "quiet"
    _shown(rig.qtbot, rig.editor, TP[5])
