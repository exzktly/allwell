"""Rows U57, U58, U66 and U68: the editor's minimum size and the strip's centring, a key hint, a tool's key letter and Undo / Redo
that look disabled when they are, the band's chip and rows, and the inspector column's height, through the real editor on J13's tracked dataset
(``tests/test_tracking_editor_tools.py`` has the script of the cells).

Cell 3 at ``02h30m`` (index 5) is on track 6, which divides at index 8 into 5 and 6: a divided track, whose chip used to sit
over the gutter's ids of the tracks around it.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import QPushButton, QWidget

from review.features.tracking.editor_lineage_view import PITCH
from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_overlays import _ready
from tests.test_tracking_editor_tools import size_editor, TP, Page, clean_memo, desk  # noqa: F401
from ui import theme

pytest.importorskip("tifffile")


def _bottom(page, widget: QWidget) -> int:
    return widget.mapTo(page.editor, widget.rect().bottomLeft()).y()


# ── U57: the minimum size and the strip's centring ──────────────────────────────────────────────────────────────────────


def test_the_strip_is_centred_across_its_width():
    """1000 x 300, square images, no caption, 10 px gaps: the height limits the middle frame to 300, the neighbours to 0.55 of
    it (165), so the three take 165 + 10 + 300 + 10 + 165 = 650 and the 350 left over is shared, 175 each side."""
    layout = sc.strip_geometry(1000, 300, 1.0, 0, 10)
    assert layout.previous == (175, 67, 165, 165)
    assert layout.current == (350, 0, 300, 300)
    assert layout.following == (660, 67, 165, 165)


def test_the_smallest_strip_keeps_the_middle_frame():
    """A 300 px middle frame needs neighbours of a third of it (100), two 8 px gaps, and 40 px above it: 516 x 340."""
    assert sc.minimum_strip(300, 40, 8) == (516, 340)


def test_shrinking_the_window_never_takes_the_middle_frame_below_its_minimum(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    _ready(page, 4)
    size_editor(page.editor, 320, 320)
    qtbot.wait(100)
    floor = 300                                                   # theme.Metrics.editor_min_frame, the row's figure
    canvas = page.canvas
    assert canvas.width() >= floor - 2 and canvas.height() >= floor - 2, (canvas.width(), canvas.height())


# ── U58: a key hint and Undo / Redo that look disabled ──────────────────────────────────────────────────────────────────


def test_a_key_hint_follows_its_button(qtbot):
    from widgets.kbd_hint import KbdHint

    button = QPushButton("Division")
    host = KbdHint.attach(button, "3")
    qtbot.addWidget(host)
    hint = host.findChild(KbdHint)
    assert hint.isEnabled()
    button.setEnabled(False)
    assert not hint.isEnabled()
    button.setEnabled(True)
    assert hint.isEnabled()


def _ink(icon: QIcon, mode, side: int) -> str:
    image = icon.pixmap(QSize(side, side), 1.0, mode).toImage()
    best = None
    for y in range(image.height()):
        for x in range(image.width()):
            colour = image.pixelColor(x, y)
            if colour.alpha() == 255:
                best = colour
    assert best is not None
    return best.name().upper()


def test_a_disabled_undo_is_drawn_in_the_quiet_ink(qtbot, tmp_path):
    """Read after the window is shown, because the toolbar's icon buttons draw their glyph again on every show (the merge of
    U58 with U65's ``IconButton`` lost the quiet inks exactly there); at the button's own icon size."""
    page = Page(qtbot, tmp_path)
    _ready(page, 4)
    for name in ("Undo", "Redo"):
        button = page.tools.button(name)
        assert not button.isEnabled()                                   # nothing done yet
        side = button.iconSize().width()
        assert _ink(button.icon(), QIcon.Disabled, side) == QColor(theme.Colors.border_strong).name().upper(), name
        assert _ink(button.icon(), QIcon.Normal, side) == QColor(theme.Colors.text_primary).name().upper(), name


def test_a_disabled_tool_s_key_letter_dims_with_it(qtbot, tmp_path, qapp):
    """Row U58 for the key letters drawn inside the segments (U44): with the mask tools disabled (no raw images), each one's
    letter is drawn in ``border_strong``, quieter than its own disabled name, while an enabled tool's is ``text_disabled``."""
    from review.features.tracking import editor_toolbar_view as tv

    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    try:
        page = Page(qtbot, tmp_path)
        size_editor(page.editor, 1368, 855)
        _ready(page, 4)
        tools = page.tools
        tools.mask_reason = "The raw images are not on this machine."
        tools._sync_buttons()
        qtbot.wait(20)
        for name, enabled in (("Draw", False), ("Link", True)):
            segment = tools.button(name)
            assert segment.isEnabled() is enabled
            image = segment.grab().toImage()
            box = segment.key_rect()
            dpr = image.devicePixelRatio()
            inked = [image.pixelColor(int(x * dpr), int(y * dpr)) for x in range(int(box.left()), int(box.right()))
                     for y in range(segment.height())]
            ground = image.pixelColor(1, int(segment.height() * dpr / 2))
            far = max(inked, key=lambda c: abs(c.lightness() - ground.lightness()))
            want = QColor(tv.key_ink(enabled))
            assert max(abs(far.red() - want.red()), abs(far.green() - want.green()), abs(far.blue() - want.blue())) <= 24, \
                (name, far.name(), want.name())
        assert tv.key_ink(False) == theme.Colors.border_strong and tv.key_ink(True) == theme.Colors.text_disabled
    finally:
        qapp.setStyleSheet(before)


# ── U66: the band's chip and rows, and the inspector's foot ─────────────────────────────────────────────────────────────


def test_a_divided_track_s_chip_covers_no_other_track_s_id(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
    _ready(page, 5)
    page.tools.nav.go_to(TP[5], 3, "")
    band = page.editor.lineage_band()
    qtbot.waitUntil(lambda: band.picked_track() == 6, timeout=10000)
    band.repaint()
    chip = band.chip()
    assert chip is not None
    ids = band.id_places()
    # 6 divides into 8 and 9 (their rows either side of its branch): both keep their ids in the gutter, and the chip sits on
    # 6's own branch, over no other track's id
    assert {8, 9} <= set(ids), sorted(ids)
    covered = [track for track, place in ids.items() if track != 6 and chip.intersects(place)]
    assert covered == []


def test_the_band_scrolls_by_whole_rows(qtbot, tmp_path):
    """Picking a cell whose track is below the band's six rows scrolls the band to it by whole rows, so the bottom row's edit
    ring is not cut by the rows' edge; a drag of the scroll bar lands on a whole row too."""
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
    _ready(page, 4)
    band = page.editor.lineage_band()
    bar = band.scroll_bar()
    page.tools.nav.go_to(TP[3], 9, "")                            # cell 9 at index 3, track 5: the band's seventh, lowest row
    qtbot.waitUntil(lambda: band.picked_track() is not None, timeout=10000)
    assert bar.value() > 0 and bar.value() % PITCH == 0, (bar.value(), PITCH)
    bar.setValue(5)                                               # a drag that stops five pixels into the first row
    assert bar.value() % PITCH == 0, (bar.value(), PITCH)


def test_the_inspector_column_runs_the_full_height_of_the_body(qtbot, tmp_path):
    """Row U68 reverses U66's "the inspector ends with the strip": the column runs from the strip's top to the frame bar's
    bottom, as the Properties sidebar runs its window's height."""
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
    _ready(page, 5)
    page.tools.nav.go_to(TP[5], 3, "")
    qtbot.wait(100)
    column = page.editor.inspector_slot().parentWidget()
    assert _bottom(page, column) == _bottom(page, page.editor.frame_bar())
    assert column.mapTo(page.editor, column.rect().topLeft()).y() == page.editor.strip().mapTo(page.editor,
                                                                                                page.editor.strip().rect().topLeft()).y()
