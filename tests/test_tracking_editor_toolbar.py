"""Rows U42, U43, U44, U46, U49, U50, U51, U52 and U65: the editor's one toolbar row, its two fold handles and its control
family, measured on the real editor (``Page`` opens it through the page's own *Correct tracks* menu).

The user's verdict that drives this: two rows of buttons, one merging with the application's own icons in the window's
top-right corner, "a UX atrocity". So the one-row claim is measured, not read: every control of the toolbar is placed on one
line, nothing but the View button's row end is in the top-right corner, and no control sits between the toolbar and the
strip. What is asserted elsewhere is what a person sees and presses: the pixels of an armed tool, the key letter drawn inside
its button, the View menu's entries choosing the layout and the color (and the choice kept), the handles folding the
inspector and the band, the gutter, the heights, the type sizes, the saved dot settling, the chips' round ends.
"""

from __future__ import annotations

import contextlib

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget
from pytestqt.exceptions import TimeoutError as QtWaitTimeout

from review.features.tracking import editor_header_compute as hc
from review.features.tracking import editor_toolbar_view as tv
from review.features.tracking import inspector_compute as ic
from review.features.tracking import link_state_compute as states
from tests.test_tracking_editor_overlays import _ready
from tests.test_tracking_editor_tools import size_editor, TP, Page, clean_memo, desk  # noqa: F401 — fixtures
from ui import theme

pytest.importorskip("tifffile")

TOOL_ORDER = ["Draw", "Redraw", "Erase cell", "Merge", "Link", "Cut", "Remove from tracks", "Swap parents"]


@pytest.fixture
def page(qtbot, tmp_path):
    return Page(qtbot, tmp_path)


@pytest.fixture
def themed(qapp):
    """The application's sheet, as the app runs: the pixels of the controls are the theme's."""
    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    yield
    qapp.setStyleSheet(before)


def _shown(page, width=1368, height=855):
    size_editor(page.editor, width, height)
    _ready(page)
    page.qtbot.wait(50)


def _until(page, check, ms=5000) -> None:
    """Wait for *check* to hold; the caller then asserts it, so a miss fails as an assertion naming what was seen."""
    with contextlib.suppress(QtWaitTimeout):
        page.qtbot.waitUntil(check, timeout=ms)


def _rect(widget, editor) -> QRect:
    return QRect(widget.mapTo(editor, QPoint(0, 0)), widget.size())


def _visible_buttons(editor) -> list[QAbstractButton]:
    return [b for b in editor.findChildren(QAbstractButton) if b.isVisibleTo(editor)]


# ── U65: one row ────────────────────────────────────────────────────────────────────────────────────────────


def test_the_toolbar_is_one_row_and_nothing_but_the_edit_switch_and_the_view_button_are_in_the_top_right_corner(page):
    _shown(page)
    editor, header = page.editor, page.editor.header()
    row = _rect(header, editor)
    assert row.height() == theme.Metrics.control_h == 26              # the row is one control tall
    controls = ([header._heading, header.frame_chip(), header.save_chip(), header.undo_button, header.redo_button,
                 header.edit_button(), header.view_button()] + [page.tools.button(t) for t in TOOL_ORDER])
    centre = row.center().y()
    for widget in controls:
        rect = _rect(widget, editor)
        assert row.top() <= rect.top() and rect.bottom() <= row.bottom(), (widget.objectName(), rect, row)
        assert abs(rect.center().y() - centre) <= 1, (widget.objectName() or widget.text(), rect.center().y(), centre)
    lefts = [_rect(w, editor).left() for w in controls[:3] + [page.tools.button(t) for t in TOOL_ORDER]
             + [header.undo_button, header.redo_button, header.edit_button(), header.view_button()]]
    assert lefts == sorted(lefts)                                     # field, time, saved, Mask, Links, Undo, Redo, Edit, View
    # The top-right corner: right of Redo and above the strip, only the Edit switch and the View button.
    corner = QRect(QPoint(_rect(header.redo_button, editor).right() + 1, 0),
                   QPoint(editor.width() - 1, _rect(editor.body(), editor).top() - 1))
    in_corner = [b for b in _visible_buttons(editor) if _rect(b, editor).intersects(corner)]
    assert sorted(in_corner, key=lambda b: _rect(b, editor).left()) == [header.edit_button(), header.view_button()], \
        [b.objectName() or b.toolTip() for b in in_corner]
    assert _rect(header.view_button(), editor).right() == editor.width() - 1 - theme.Spacing.lg
    # No second row: no visible control between the toolbar and the body (the message line holds no button while idle).
    between = [b for b in _visible_buttons(editor)
               if row.bottom() < _rect(b, editor).top() < _rect(editor.body(), editor).top()]
    assert between == []
    for gone in ("TrackEditorHeaderInspectorToggle", "TrackEditorHeaderLineageToggle", "TrackEditorLayoutMode",
                 "TrackEditorColorMode"):
        assert editor.findChild(QWidget, gone) is None


def test_the_tools_sit_in_two_joined_clusters_mask_then_links_with_titles_and_no_key_boxes(page):
    from widgets.kbd_hint import KbdHint

    _shown(page)
    editor = page.editor
    mask = editor.findChild(tv.ToolCluster, tv.CLUSTER_PREFIX + "Mask")
    links = editor.findChild(tv.ToolCluster, tv.CLUSTER_PREFIX + "Links")
    assert [s.text() for s in mask.segments()] == TOOL_ORDER[:4]
    assert [s.text() for s in links.segments()] == TOOL_ORDER[4:]
    for cluster in (mask, links):
        segments = cluster.segments()
        for left, right in zip(segments, segments[1:]):                 # joined: each segment 2 px after the last
            assert right.geometry().left() - left.geometry().right() - 1 == theme.Spacing.xs // 2
        assert cluster.height() == 26
    assert [t.text() for t in editor.header().cluster_titles()] == ["MASK", "LINKS"]
    assert editor.findChildren(KbdHint) == []


def test_on_a_narrow_screen_the_cluster_titles_go_first_then_the_key_letters_and_both_come_back_when_there_is_room(page):
    """Widths from the row's own parts, so the steps hold in any font: the row with neither titles nor letters, then the
    letters' room, then the titles'."""
    _shown(page)
    editor, header = page.editor, page.editor.header()
    margins = editor.width() - header.width()
    bare = header.minimumSizeHint().width()
    keys = sum(s.key_saving() for s in header.segments())
    titles = sum(t.sizeHint().width() + theme.Spacing.sm for t in header.cluster_titles())
    # Room for everything, measured in this font: the window opens at 0.95 of a 1440 px screen, which holds the whole
    # row in the bundled faces but not in a wider font (CI's runner), where the titles are rightly left out on opening.
    roomy = max(1368, bare + keys + titles + margins)
    size_editor(editor, roomy, 855)
    _until(page, lambda: all(t.isVisible() for t in header.cluster_titles()))
    assert all(t.isVisible() for t in header.cluster_titles()) and all(s.key_shown() for s in header.segments())
    assert editor.minimumSizeHint().width() == bare + margins         # the row, not the pictures, sets the narrowest window
    size_editor(editor, bare + keys + margins, 855)                         # room for the letters, not for the titles
    _until(page, lambda: not any(t.isVisible() for t in header.cluster_titles()))
    assert [t.isVisible() for t in header.cluster_titles()] == [False, False]
    assert [s.key_shown() for s in header.segments()] == [True] * 8  # the letters stay while there is room for them
    assert _rect(header.view_button(), editor).right() <= editor.width() - theme.Spacing.lg
    narrowest = bare + margins
    size_editor(editor, narrowest, 855)                                     # narrower: the letters go, the tooltips keep them
    _until(page, lambda: editor.width() == narrowest and not any(s.key_shown() for s in header.segments()))
    assert (editor.width(), [s.key_shown() for s in header.segments()]) == (narrowest, [False] * 8)
    assert all(f"Key: {s.key()}." in s.toolTip() for s in header.segments())
    assert _rect(header.view_button(), editor).right() <= editor.width() - theme.Spacing.lg
    size_editor(editor, roomy, 855)
    _until(page, lambda: all(t.isVisible() for t in header.cluster_titles()))
    assert [t.isVisible() for t in header.cluster_titles()] == [True, True]
    assert all(s.key_shown() for s in header.segments())


# ── U44 and U43: the key inside the button, the armed look ───────────────────────────────────────────────────


def test_each_tool_draws_its_key_letter_inside_its_own_right_padding_in_the_disabled_ink(page, themed):
    _shown(page)
    for tool, key in zip(TOOL_ORDER, "DREMLCXS"):
        segment = page.tools.button(tool)
        assert segment.key() == key
        box = segment.key_rect()
        assert box.right() == segment.width() - theme.Spacing.sm and box.left() > segment.text_rect().right()
        image = segment.grab().toImage()
        # The glyph is antialiased over the track: its most inked pixel is the disabled ink, within a few levels.
        brightest = max((image.pixelColor(x, y) for x in range(int(box.left()), int(box.right()))
                         for y in range(segment.height())), key=lambda c: c.lightness())
        want = QColor(theme.Colors.text_disabled)
        assert max(abs(brightest.red() - want.red()), abs(brightest.green() - want.green()),
                   abs(brightest.blue() - want.blue())) <= 24, (tool, brightest.name(), want.name())


def test_an_armed_tool_takes_the_selected_fill_with_an_accent_edge_not_a_solid_accent_fill(page, themed):
    _shown(page)
    segment = page.tools.button("Link")
    page.qtbot.mouseClick(segment, Qt.LeftButton)
    assert page.tools.tool == "Link"
    image = segment.grab().toImage()
    inside = image.pixelColor(image.width() // 2, 3).name().upper()            # above the label, in the fill
    edge = image.pixelColor(0, image.height() // 2).name().upper()             # the left edge, mid-height
    assert inside == theme.Colors.selected.upper() and edge == theme.Colors.accent.upper()
    page.qtbot.mouseClick(segment, Qt.LeftButton)
    image = segment.grab().toImage()
    assert image.pixelColor(image.width() // 2, 3).name().upper() != theme.Colors.selected.upper()


# ── the View menu ───────────────────────────────────────────────────────────────────────────────────────────


def test_the_view_menu_draws_one_arrow_and_holds_a_layout_and_a_color_section_with_their_keys(page, themed):
    from review.features.tracking import editor_header_view as hv
    from tests._layout_checks import draws_menu_indicator

    _shown(page)
    header = page.editor.header()
    button, menu = header.view_button(), header.view_menu()
    assert button.text().count("▾") == 1 and not draws_menu_indicator(button)
    entries = [(hv.words_of(a), a.isSeparator(), hv.key_of(a)) for a in menu.actions()]
    assert entries == [("Layout", False, ""), ("Middle large", False, "V"), ("All equal", False, "V"), ("", True, ""),
                       ("Color", False, ""), ("Link state", False, "T"), ("Track", False, "T")]
    # the titles are drawn: the app's style draws a QMenu section as a bare line, so each is a label of its own
    menu.popup(button.mapToGlobal(button.rect().bottomLeft()))
    try:
        page.qtbot.waitUntil(menu.isVisible, timeout=5000)
        titles = [lab for lab in menu.findChildren(QLabel, hv.VIEW_SECTION_NAME) if lab.isVisible()]
        assert [lab.text() for lab in titles] == ["LAYOUT", "COLOR"]
        assert all(lab.height() > 0 and lab.property("textRole") == "eyebrow" for lab in titles)
    finally:
        menu.hide()
    assert not any(a.isCheckable() for a in menu.actions())               # commands, the current one marked bold


def test_the_view_menu_chooses_the_layout_and_the_color_marks_the_current_entry_and_keeps_the_layout(page, themed):
    from review.features.tracking import editor_layout_view as lv
    from widgets.menu_marks import is_current

    _shown(page)
    editor, header = page.editor, page.editor.header()
    middle, equal = header.layout_actions()
    by_state, by_track = header.color_actions()
    try:
        assert is_current(middle) and not is_current(equal) and is_current(by_state)
        equal.trigger()
        widths = [part.width() for part in editor.strip()._parts]
        assert editor.equal_frames() and lv.equal_frames_chosen() is True and widths[0] == widths[1] == widths[2] > 0
        assert is_current(equal) and not is_current(middle)
        page.key(Qt.Key_V)                                                 # the key does what the entry does, and the menu follows
        assert not editor.equal_frames() and is_current(middle) and lv.equal_frames_chosen() is False
        by_track.trigger()
        assert editor.colour_by_track() and is_current(by_track) and not is_current(by_state)
        page.key(Qt.Key_T)
        assert not editor.colour_by_track() and is_current(by_state)
        assert editor.outline_ink_at(6, 14) == theme.Colors.track_linked.upper()
    finally:
        lv.set_equal_frames_chosen(False)


# ── the fold handles ────────────────────────────────────────────────────────────────────────────────────────


def test_the_inspector_folds_from_the_handle_on_its_left_edge_and_opens_from_it_again(page):
    from review.features.tracking import editor_inspector_view as iv

    _shown(page)
    editor, inspector = page.editor, page.editor.cell_inspector
    handle = editor.findChild(tv.FoldHandle, tv.INSPECTOR_HANDLE_NAME)
    try:
        assert handle.edge() == "left" and handle.is_open() and handle.glyph() == "chevron-right"
        assert _rect(handle, editor).right() + 1 == _rect(inspector, editor).left()          # on the inspector's left edge
        assert _rect(handle, editor).height() == _rect(inspector, editor).height()
        page.qtbot.mouseClick(handle, Qt.LeftButton)
        _until(page, lambda: inspector.width() == 0)
        assert inspector.width() == 0, "the handle's press did not fold the inspector"
        assert not inspector.is_open() and iv.inspector_open() is False and handle.glyph() == "chevron-left"
        # Folded, the handle is what is left, at the window's right gutter (the body places it once the column asks).
        edge = editor.width() - 1 - theme.Spacing.lg
        _until(page, lambda: _rect(handle, editor).right() == edge)
        assert _rect(handle, editor).right() == edge
        assert handle.width() == theme.Spacing.sm and editor.inspector_slot().parentWidget().width() == theme.Spacing.sm
        page.qtbot.mouseClick(handle, Qt.LeftButton)
        _until(page, lambda: inspector.width() == theme.Metrics.cell_inspector_w)
        assert inspector.width() == theme.Metrics.cell_inspector_w, "the handle's second press did not open it again"
        assert inspector.is_open() and iv.inspector_open() is True and handle.is_open()
    finally:
        iv.set_inspector_open(True)


def test_the_band_folds_from_the_handle_on_its_top_edge_which_stays_over_the_bar(page):
    from review.features.tracking import editor_lineage_view as bv

    _shown(page)
    editor, band, bar = page.editor, page.editor.lineage_band(), page.editor.frame_bar()
    handle = editor.findChild(tv.FoldHandle, tv.BAND_HANDLE_NAME)
    try:
        assert handle.edge() == "top" and handle.glyph() == "chevron-down"
        assert _rect(handle, editor).bottom() + 1 == _rect(band, editor).top()          # on the band's top edge
        assert _rect(handle, editor).width() == _rect(band, editor).width()
        page.qtbot.mouseClick(handle, Qt.LeftButton)
        page.qtbot.waitUntil(lambda: not band.isVisible(), timeout=5000)
        assert bv.band_open() is False and handle.glyph() == "chevron-up" and handle.isVisible()
        assert _rect(handle, editor).bottom() + 1 + theme.Spacing.xs == _rect(bar, editor).top()   # now over the bar
        page.qtbot.mouseClick(handle, Qt.LeftButton)
        page.qtbot.waitUntil(band.isVisible, timeout=5000)
        assert bv.band_open() is True and _rect(handle, editor).bottom() + 1 == _rect(band, editor).top()
    finally:
        bv.set_band_open(True)


# ── U46: the time and the frame said once ───────────────────────────────────────────────────────────────────


def test_the_frame_chip_and_the_bar_s_readout_say_the_time_and_the_frame_once_in_the_number_role(page):
    _shown(page)
    editor = page.editor
    assert hc.frame_words("02h00m", 4, 12) == "02h00m · 5 / 12" and hc.frame_chip(None) == "No frame"
    assert editor.header().frame_text() == "02h00m · 5 / 12" == editor.position_text()
    chip_label = editor.header().frame_chip()._label
    assert chip_label.property("textRole") == "number" == editor.frame_bar()._readout.property("textRole")
    page.goto(6)
    assert editor.header().frame_text() == "03h00m · 7 / 12" == editor.position_text()


def test_the_inspector_s_frame_summary_is_headed_this_frame_and_its_lost_cells_lost_after_their_frame(page):
    _shown(page)
    inspector = page.editor.cell_inspector
    page.qtbot.waitUntil(lambda: isinstance(inspector.state(), ic.SummaryState), timeout=5000)
    assert inspector.heading_text() == "This frame"
    state = inspector.state()
    assert ic.lost_title(state) == f"Lost after {TP[3]}"                    # frame 4's previous frame, 01h30m
    assert ic.lost_title(state) in [s.titleText() for s in inspector.sections()]


# ── U49: one gutter, and the inspector's title on the captions' line ─────────────────────────────────────────


def test_one_outer_gutter_holds_the_toolbar_the_strip_the_band_and_the_bar(page):
    _shown(page)
    editor, g = page.editor, theme.Spacing.lg
    assert g == 16
    parts = [editor.header(), editor.strip(), editor.lineage_band(), editor.frame_bar()]
    assert [_rect(w, editor).left() for w in parts] == [g] * 4
    assert _rect(editor.header(), editor).top() == g
    assert _rect(editor.header(), editor).right() == editor.width() - 1 - g
    assert _rect(editor.body(), editor).right() == editor.width() - 1 - g
    assert _rect(editor.body(), editor).bottom() == editor.height() - 1 - g


def test_the_inspector_s_title_starts_at_the_column_s_top_margin_in_every_state(page, themed):
    """Row U74: no empty band over the inspector's title. Its heading's top is the header's own ``Spacing.sm`` margin below the
    inspector's top, and the inspector's top is the body's, with nothing picked, a cell read and a Merge waiting (the
    notice over the middle frame is two lines tall in each, which is what the title used to be lowered to)."""
    _shown(page)
    editor, inspector = page.editor, page.editor.cell_inspector
    heading = inspector._heading

    def heading_top() -> int:
        return heading.mapTo(editor.body(), QPoint(0, 0)).y() + heading.contentsRect().top()

    states_seen = []
    for step in ("idle", "read", "merge"):
        if step == "read":
            page.cell(20, 12)                                     # cell 3 at index 4
        if step == "merge":
            page.key(Qt.Key_Escape)
            page.tool("Merge")
            page.cell(20, 12)
            page.cell(30, 12)
        page.qtbot.wait(50)
        states_seen.append((step, inspector.mapTo(editor.body(), QPoint(0, 0)).y(), heading_top()))
    assert all(top == 0 for _s, top, _h in states_seen), states_seen
    assert all(h <= theme.Spacing.sm + 1 for _s, _t, h in states_seen), states_seen


# ── U51: one control family ─────────────────────────────────────────────────────────────────────────────────


def test_every_control_of_the_row_and_the_bar_is_26_px_and_the_chips_are_centred_at_their_own_height(page, themed):
    _shown(page)
    editor, header, bar = page.editor, page.editor.header(), page.editor.frame_bar()
    controls = [header.undo_button, header.redo_button, header.view_button(), bar.back_button, bar.forward_button,
                *(editor.findChild(tv.ToolCluster, tv.CLUSTER_PREFIX + g) for g in ("Mask", "Links"))]
    assert {w.height() for w in controls} == {26}
    centre = _rect(header, editor).center().y()
    for chip in (header.frame_chip(), header.save_chip()):
        assert chip.height() < 26 and abs(_rect(chip, editor).center().y() - centre) <= 1


def test_the_editor_s_text_uses_four_sizes_from_the_theme(page, themed):
    _shown(page)
    t = theme.Typography
    scale = {t.caption_size, t.body_size, t.h3_size, t.h2_size}
    assert len(scale) == 4
    sizes = {}
    for widget in page.editor.findChildren(QWidget):
        if isinstance(widget, (QLabel, QAbstractButton)) and widget.isVisibleTo(page.editor) and widget.text():
            sizes.setdefault(widget.font().pixelSize(), []).append(widget.text()[:20])
    for segment in page.editor.findChildren(tv.ToolSegment):
        sizes.setdefault(segment._font.pixelSize(), []).append(segment.text())
    assert set(sizes) <= scale, {k: v[:4] for k, v in sizes.items() if k not in scale}


# ── U52: the finishing touches ──────────────────────────────────────────────────────────────────────────────


def test_the_saved_dot_is_green_after_a_save_and_settles_to_the_disabled_ink(page, themed):
    from review.features.tracking import editor_header_view as hv

    _shown(page)
    header = page.editor.header()
    page.tool("Cut")
    page.cell(20, 12)
    assert (header.save_text(), header.save_tone()) == ("1 edit saved", "done")
    _until(page, lambda: header.save_tone() == "settled", hv.SETTLE_MS + 2000)
    assert header.save_tone() == "settled", "the saved dot never settled"
    chip = header.save_chip()
    dot = chip._dot
    image = chip.grab().toImage()
    centre = dot.geometry().center()
    assert image.pixelColor(centre.x(), centre.y()).name().upper() == theme.Colors.text_disabled.upper()
    assert header.save_text() == "1 edit saved"
    page.tools._sync_buttons()                                     # a refresh with nothing new saved stays settled
    assert header.save_tone() == "settled"


def test_undo_and_redo_are_the_app_s_undo_and_redo_glyphs_at_the_title_bar_s_size(page):
    from widgets.icon_button import IconButton

    header = page.editor.header()
    assert isinstance(header.undo_button, IconButton) and isinstance(header.redo_button, IconButton)
    assert (header.undo_button.iconName(), header.redo_button.iconName()) == ("undo-2", "redo-2")
    assert header.undo_button.iconSize() == IconButton("info").iconSize()            # the title bar's icon buttons


def test_the_words_of_the_finishing_touches():
    assert states.WORDS[states.BOTH] == "No parent, no daughter"
    assert ic.lost_title(ic.SummaryState(None, 0, 0, 0, (), (), (), 0, "", lost_timepoint="01h30m")) == "Lost after 01h30m"


def test_a_lost_cell_s_swatch_is_a_dashed_square_in_the_warning_ink(qapp):
    from review.features.tracking import editor_legend_compute as lc
    from review.features.tracking.editor_legend_view import entry_swatches

    pixmap = entry_swatches(lc.Entry(lc.GHOST, "ghost", lc.GHOST_WORD, lc.GHOST_MEANING), 24, 1.0)[0]
    image = pixmap.toImage()
    top = [image.pixelColor(x, 1) for x in range(image.width())]
    inked = [c.alpha() > 200 and c.name().upper() == theme.Colors.warn.upper() for c in top]
    assert any(inked) and not all(inked[2:-2])                    # the warning ink, with gaps along the edge: dashed


# ── U42: the chips' round ends ──────────────────────────────────────────────────────────────────────────────


def test_a_status_chip_draws_round_ends_its_radius_half_its_height(page, themed):
    _shown(page)
    chip = page.editor.header().save_chip()
    assert chip.radius() == chip.height() / 2
    image = chip.grab().toImage()
    assert image.pixelColor(0, 0).name().upper() != theme.Colors.control.upper()       # the corner is outside the pill
    assert image.pixelColor(chip.width() // 2, 1).name().upper() == theme.Colors.control.upper()
