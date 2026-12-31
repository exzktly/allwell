"""The inspector viewers' brightness row (``review.core.brightness_row``) under real key and mouse events, and the
side-by-side arrangement a phone held sideways gives it (``review.core.brightness_row_phone``)."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget  # noqa: E402

from review.core.brightness_row import BrightnessRow  # noqa: E402
from tests._screens import pump  # noqa: E402


def _row(qtbot, decimals=1) -> tuple[BrightnessRow, list]:
    row = BrightnessRow(None, decimals=decimals, slider_tip="drag it", auto_tip="forget it")
    qtbot.addWidget(row)
    row.resize(360, 200)
    row.show()
    row.set_extent((0.0, 1000.0))
    row.show_range((100.0, 900.0))
    row.activateWindow()                                  # a box takes the keyboard only in the active window
    qtbot.waitUntil(row.isActiveWindow)
    row.slider.setFocus()
    said: list = []
    for name in ("dragged", "committed"):
        getattr(row, name).connect(lambda lo, hi, name=name: said.append((name, lo, hi)))
    for name in ("refused", "auto"):
        getattr(row, name).connect(lambda name=name: said.append((name,)))
    return row, said


def _type(edit, text: str, key=Qt.Key_Return) -> None:
    edit.setFocus()
    edit.selectAll()
    QTest.keyClicks(edit, text)
    QTest.keyClick(edit, key)


def _boxes(row) -> tuple[str, str]:
    return row.low.text(), row.high.text()


@pytest.mark.parametrize(("decimals", "shown"), ((0, ("100", "900")), (1, ("100.0", "900.0"))))
def test_the_range_in_force_is_written_with_the_viewers_decimals(qtbot, decimals, shown):
    row, _said = _row(qtbot, decimals)
    assert _boxes(row) == shown and row.slider.values() == (100.0, 900.0) and row.slider.extent() == (0.0, 1000.0)
    assert (row.slider.toolTip(), row.auto_button.toolTip()) == ("drag it", "forget it")
    assert (row.low.accessibleName(), row.high.accessibleName()) == ("Display minimum", "Display maximum")


def test_enter_and_leaving_the_box_both_commit_what_was_typed(qtbot):
    row, said = _row(qtbot)
    _type(row.high, "700")
    assert said == [("committed", 100.0, 700.0)]
    said.clear()
    _type(row.low, "200", Qt.Key_Tab)
    assert said == [("committed", 200.0, 700.0)] and row.high.hasFocus()


@pytest.mark.parametrize("text", ("abc", "900", "950", "nan", "inf", "-inf", "1,200"))
def test_what_is_no_range_puts_the_range_in_force_back(qtbot, text):
    row, said = _row(qtbot)
    edit = row.high if text == "inf" else row.low
    _type(edit, text)
    assert said == [("refused",)] and _boxes(row) == ("100.0", "900.0")


def test_auto_says_so_and_changes_nothing_itself(qtbot):
    row, said = _row(qtbot)
    QTest.mouseClick(row.auto_button, Qt.LeftButton)
    assert said == [("auto",)] and _boxes(row) == ("100.0", "900.0")


def test_a_drag_says_dragged_while_it_moves_and_committed_when_let_go(qtbot):
    row, said = _row(qtbot)
    slider = row.slider
    at = lambda value: QPoint(round(slider._x_of(value)), slider.height() // 2)  # noqa: E731
    QTest.mousePress(slider, Qt.LeftButton, pos=at(900.0))
    QTest.mouseMove(slider, at(600.0))
    assert said and {s[0] for s in said} == {"dragged"}
    moved = said[-1]
    QTest.mouseRelease(slider, Qt.LeftButton, pos=at(600.0))
    assert said[-1] == ("committed", moved[1], moved[2]) and abs(moved[2] - 600.0) < 20


def test_handles_let_go_on_top_of_each_other_are_no_range(qtbot):
    row, said = _row(qtbot)
    slider = row.slider
    at = lambda value: QPoint(round(slider._x_of(value)), slider.height() // 2)  # noqa: E731
    QTest.mousePress(slider, Qt.LeftButton, pos=at(900.0))
    QTest.mouseMove(slider, at(0.0))                       # the upper handle stops at the lower one
    QTest.mouseRelease(slider, Qt.LeftButton, pos=at(0.0))
    assert slider.values() == (100.0, 100.0)
    assert said[-1] == ("refused",) and "committed" not in [s[0] for s in said], said


def test_a_box_being_typed_in_is_left_alone_only_when_asked(qtbot):
    row, _said = _row(qtbot)
    row.low.setFocus()
    row.low.setText("12")
    row.show_range((200.0, 800.0), keep_typing=True)
    assert _boxes(row) == ("12", "800.0")
    row.show_range((200.0, 800.0))
    assert _boxes(row) == ("200.0", "800.0")


def test_no_range_leaves_the_boxes_and_refusing_then_empties_them(qtbot):
    row, said = _row(qtbot)
    row.show_range(None)
    assert _boxes(row) == ("100.0", "900.0")
    _type(row.low, "abc")
    assert _boxes(row) == ("", "") and said == [("refused",)]


def test_cleared_the_row_is_greyed_until_a_range_is_shown(qtbot):
    row, _said = _row(qtbot)
    row.clear("Nothing to read.")
    assert row.sentence() == "Nothing to read." and _boxes(row) == ("", "")
    parts = (row.low, row.high, row.auto_button, row.slider)
    assert not any(w.isEnabled() for w in parts)
    row.set_extent((0.0, 10.0))
    row.show_range((1.0, 2.0))
    assert all(w.isEnabled() for w in parts)
    row.set_extent(None)
    assert not row.slider.isEnabled()


def test_a_long_word_in_the_sentence_does_not_widen_the_row(qtbot):
    row, _said = _row(qtbot)
    before = row.minimumSizeHint().width()
    row.say("x" * 400)
    assert row.minimumSizeHint().width() == before


# ── beside the picture, on a phone held sideways ───────────────────────────────────────────────────────────────


class _Square(QLabel):
    def hold(self, side):
        self.setMinimumSize(side or 240, side or 240)
        return side or 0


@pytest.fixture
def phone():
    from core import phone_layout

    phone_layout.set_on(True)
    yield phone_layout
    phone_layout.set_on(False)


def _viewer(qtbot, size=(420, 260), least=120):
    """A column as a viewer has it (a title, the picture with a stretch, the row, a button) inside a scroll area."""
    from review.core.brightness_row_phone import SidewaysPair

    window = QWidget()
    qtbot.addWidget(window)
    outer = QVBoxLayout(window)
    outer.setContentsMargins(0, 0, 0, 0)
    area = QScrollArea(window)
    area.setWidgetResizable(True)
    outer.addWidget(area)
    viewer = QWidget()
    column = QVBoxLayout(viewer)
    title, picture = QPushButton("before", viewer), _Square(viewer)
    row = BrightnessRow(viewer, decimals=0, slider_tip="", auto_tip="")     # built in the order seen: Tab's order
    after = QPushButton("after", viewer)
    row.say("One range for the whole track, so a brighter frame is a brighter cell.")
    picture.hold(None)
    for w, stretch in ((title, 0), (picture, 1), (row, 0), (after, 0)):
        column.addWidget(w, stretch)
    area.setWidget(viewer)
    told: list = []
    pair = SidewaysPair(viewer, picture, row, least=least, changed=lambda: told.append(pair.paired()))
    window.resize(*size)
    window.show()
    pump(QApplication.instance(), 10, 60)
    return window, area, viewer, (title, picture, row, after), pair, told


def _stops(start, count):
    w, found = start, []
    while len(found) < count:
        w = w.nextInFocusChain()
        if w.focusPolicy() & Qt.TabFocus and w.isVisible() and w.focusProxy() is None:
            found.append(w)
    return found


def _column(viewer):
    lay = viewer.layout()
    return [(lay.itemAt(i).widget(), lay.stretch(i)) for i in range(lay.count())]


def test_a_sheet_wider_than_tall_stands_them_side_by_side_and_turning_puts_them_back(qtbot, phone):
    window, area, viewer, (title, picture, row, after), pair, told = _viewer(qtbot)
    assert pair.paired() and told == [True]
    assert row.x() > picture.geometry().right() and row.y() == picture.y()
    assert picture.width() == picture.height() >= 120 and picture.isVisible() and row.isVisible()
    assert max(picture.height(), row.height()) <= area.viewport().height()
    assert row.note.y() > row.auto_button.parentWidget().y()           # the controls first, then the sentence
    assert viewer.width() <= area.viewport().width()
    order = [row.slider, row.low, row.high, row.auto_button, after]
    assert _stops(title, 5) == order

    window.resize(420, 700)
    pump(QApplication.instance(), 10, 60)
    assert not pair.paired() and told == [True, False]
    assert [w for w, _s in _column(viewer)] == [title, picture, row, after]
    assert [s for _w, s in _column(viewer)] == [0, 1, 0, 0]
    assert picture.minimumWidth() == 240 and row.note.y() < row.slider.y()
    assert picture.isVisible() and row.isVisible() and _stops(title, 5) == order


def test_leaving_phone_layout_puts_them_back_and_entering_it_pairs_them(qtbot, phone):
    _window, _area, viewer, (title, picture, row, after), pair, _told = _viewer(qtbot)
    phone.set_on(False)
    pump(QApplication.instance(), 10, 60)
    assert not pair.paired() and [w for w, _s in _column(viewer)] == [title, picture, row, after]
    phone.set_on(True)
    pump(QApplication.instance(), 10, 60)
    assert pair.paired()


def test_a_longer_sentence_makes_the_picture_smaller_so_the_row_stays_whole(qtbot, phone):
    _window, area, _viewer_, (_t, picture, row, _a), _pair, _told = _viewer(qtbot, size=(420, 200))
    before = picture.width()
    row.say("One range for the whole track, so a brighter frame is a brighter cell. " * 4)
    pump(QApplication.instance(), 10, 60)
    assert picture.width() < before and row.height() <= area.viewport().height()


def test_a_sentence_no_width_can_hold_leaves_the_picture_at_its_largest(qtbot, phone):
    _window, area, viewer, (_t, picture, row, _a), _pair, _told = _viewer(qtbot)
    row.say("word " * 600)
    pump(QApplication.instance(), 10, 60)
    assert picture.width() == min(area.viewport().height() - 8, viewer.layout().contentsRect().width() - 8 - row.narrowest())
    assert picture.parentWidget().height() == row.height() > area.viewport().height()        # it scrolls, whole


def test_a_very_short_sheet_keeps_the_picture_at_the_least_useful_size(qtbot, phone):
    _window, _area, _viewer_, (_t, picture, _r, _a), _pair, _told = _viewer(qtbot, size=(420, 90))
    assert picture.width() == 120


def test_the_track_viewer_stands_its_frame_beside_the_brightness_on_a_sideways_phone(qtbot, qapp, tmp_path, phone):
    controller = pytest.importorskip("review.features.tracking.controller", reason="the Tracking feature is not in this build")
    from review.core import inspector_service as svc
    from tests.test_tracking_fits_a_phone import _phone

    with _phone(qtbot, qapp, tmp_path, "sideways", wells=("A01",)) as page:
        controller.set_focus(page.ctx, "A01", 1)
        viewer = page.ctx.widgets.get("_tr_viewer")
        qtbot.waitUntil(lambda: viewer.loaded_count() == 12, timeout=10000)
        inspector = svc.inspector(page.ctx)
        page.sheet.open_inspector()
        inspector.showTab("detail")
        pump(qapp, 30, 150)
        slot = inspector.tabSlot("detail")
        content, frame, row = slot.widget(), viewer._frame, viewer._brightness
        assert viewer._pair_up.paired()
        top = frame.mapTo(content, QPoint(0, 0))
        assert row.mapTo(content, QPoint(0, 0)).y() == top.y() and row.x() > frame.geometry().right()
        assert max(frame.height(), row.height()) <= slot.viewport().height()
        assert frame.width() == frame.height() >= 120
        from tests.test_scatter_cell_popup import _layout_requests
        assert _layout_requests(row.parentWidget()) == 0, "the pair goes on laying itself out"
        assert frame.picture_box().width() == frame.width() and frame._image.width() >= frame.width()
        assert viewer.width() <= slot.viewport().width()
        # Tab follows what is seen: the brightness is beside the frame, so before the player under it.
        stops = _stops(viewer._clear_btn, 8)
        assert stops == [row.slider, row.low, row.high, row.auto_button, viewer._back_btn, viewer._play_btn,
                         viewer._fwd_btn, viewer._slider]
        phone.set_on(False)
        pump(qapp, 30, 150)
        assert not viewer._pair_up.paired() and row.parentWidget() is viewer
        layout = viewer.layout()
        assert layout.indexOf(row) == layout.indexOf(viewer._legend) + 1 == layout.indexOf(frame) + 2
        assert frame.minimumWidth() == 240 and row.isVisibleTo(viewer)
