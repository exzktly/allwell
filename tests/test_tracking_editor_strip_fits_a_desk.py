"""Rows U9, U11 and U26: the Cells view given 1368 x 855 (the room the old full-screen window had on a 1440 x 900 desk, and what
the Tracking page gives it on a large desk with the inspector closed) has pictures as large as the room allows and the shape
of the image, measured in geometry.

A layout test, so it is on the local UI lane (``tests/_lanes.py::UI_LANE_FILES``) and not in CI; what the strip does is held by
``tests/test_tracking_editor_strip.py``. The view as the page lays it out on each screen is measured by the every-page tour
(``tests/_page_tour.py`` walks the Tracking page's tabs, Cells among them).
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QAbstractButton, QWidget

from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk, size_editor  # noqa: F401 — fixtures

pytest.importorskip("tifffile")


@pytest.fixture(autouse=True)
def app_sheet():
    """Measure under the application's style sheet, as the app always runs. Without it a tool button takes Qt's own
    padding, and the file passed alone while the editor's Undo was clipped and its middle frame short in the real app
    (seen only when a full-app test had left the sheet applied in the same process)."""
    from PySide6.QtWidgets import QApplication

    from ui import theme

    app = QApplication.instance()
    before = app.styleSheet()
    app.setStyleSheet(theme.qss())
    yield
    app.setStyleSheet(before)


def _on_a_desk(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    size_editor(page.editor, 1368, 855)
    qtbot.waitUntil(lambda: page.editor.pane(sc.NEXT).timepoint() == TP[1], timeout=10000)
    return page


def test_in_1368_by_855_the_view_fits_and_the_pictures_are_large_and_square(qtbot, tmp_path):
    from tests._screens import FakeScreen

    with FakeScreen(QRect(0, 0, 1440, 900)):
        page = _on_a_desk(qtbot, tmp_path)
        editor = page.editor
        size = editor.size()
        assert (size.width(), size.height()) == (1368, 855)           # the room given, the inspector column open
        hint = editor.minimumSizeHint()
        assert hint.width() <= 1440 and hint.height() <= 900
        previous, middle, following = (editor.pane(sc.PREVIOUS).view(), page.canvas, editor.pane(sc.NEXT).view())
        # the middle frame at least 557 px square, the neighbours at least 200 (the review's budget: 624 and 204). It measures 557
        # under the application's sheet (560 without it: the sheet makes the notice 2 px and each side caption 1 px taller): the band is 122 px since the user chose 14 px rows and the time axis at the band's foot (the head line, six rows
        # of 14, the axis); the inspector runs the window's full height with the jumps in its footer, so the frame bar is one row
        # in the strip's column (row U68). The floor was 580, with the notice hidden while nothing was armed (610 then).
        # U69: the notice's slot is kept (the user's choice, made on a predicted 557), so the frame is 557 idle, armed and
        # pending alike.
        for view, least in ((middle, 557), (previous, 200), (following, 200)):
            assert view.width() >= least and view.height() >= least, (view.width(), view.height())
        # no letterbox: a 64 x 64 image in a pane that is the same size within the few pixels fitInView leaves
        for view in (previous, middle, following):
            assert abs(view.width() - view.height()) <= 4, (view.width(), view.height())
        # the middle frame is fitted; the neighbours are drawn at its scale around what is read (row U71), so they are not
        assert abs(64 * middle.transform().m11() - middle.width()) <= 6, (64 * middle.transform().m11(), middle.width())
        assert following.transform().m11() == middle.transform().m11()
        # the neighbours take the room the middle frame leaves, between a third and 0.55 of it (strip_compute.NEIGHBOUR_*)
        assert sc.NEIGHBOUR_MIN - 0.01 <= following.width() / middle.width() <= sc.NEIGHBOUR_MAX + 0.01
        # nothing is wider than the window
        strip = editor.strip()
        assert strip.geometry().right() <= editor.width() and strip.geometry().bottom() <= editor.height()


def test_with_the_inspector_folded_the_pictures_take_its_room_and_stay_square(qtbot, tmp_path):
    from tests._screens import FakeScreen

    with FakeScreen(QRect(0, 0, 1440, 900)):
        page = _on_a_desk(qtbot, tmp_path)
        editor = page.editor
        band = editor.lineage_band()
        opened = (page.canvas.width(), editor.pane(sc.NEXT).view().width())
        try:
            # With the lineage band open the strip is bound by its height on this screen, so the inspector's room goes to the
            # neighbours, which grow, and the middle frame keeps its size.
            editor.cell_inspector.set_open(False)
            qtbot.waitUntil(lambda: editor.pane(sc.NEXT).view().width() > opened[1], timeout=5000)
            assert page.canvas.width() >= opened[0]
            for view in (page.canvas, editor.pane(sc.NEXT).view()):
                assert abs(view.width() - view.height()) <= 4
            # With the band folded too, the height comes back and the middle frame takes the room as well.
            editor.cell_inspector.set_open(True)
            band.set_open(False)
            qtbot.waitUntil(lambda: not band.isVisible(), timeout=5000)
            qtbot.wait(50)
            opened = (page.canvas.width(), editor.pane(sc.NEXT).view().width())
            editor.cell_inspector.set_open(False)
            qtbot.waitUntil(lambda: page.canvas.width() > opened[0], timeout=5000)
            folded = (page.canvas.width(), editor.pane(sc.NEXT).view().width())
            # 679 on this screen under the application's sheet (682 without it): the strip is bound by its height even with the band folded. With the inspector folded its
            # jumps go inline on the frame bar's one row (row U68). The floor was 700, with the notice hidden while nothing was
            # armed (732 then). U69: the notice's slot is kept (the user's choice), so the frame is 679 idle and armed alike.
            assert folded[0] > opened[0] and folded[1] > opened[1] and folded[0] >= 679
            for view in (page.canvas, editor.pane(sc.NEXT).view()):
                assert abs(view.width() - view.height()) <= 4
            assert editor.size().toTuple() == (1368, 855)
        finally:
            editor.cell_inspector.set_open(True)
            band.set_open(True)


def test_every_control_of_the_window_is_inside_it_and_not_clipped(qtbot, tmp_path):
    from tests._screens import FakeScreen

    with FakeScreen(QRect(0, 0, 1440, 900)):
        page = _on_a_desk(qtbot, tmp_path)
        editor = page.editor
        window = editor.rect()
        for button in editor.findChildren(QAbstractButton):
            if button.isHidden() or not button.isVisibleTo(editor):
                continue
            spot = QRect(button.mapTo(editor, button.rect().topLeft()), button.size())
            assert window.contains(spot), f"{button.text() or button.toolTip()!r} at {spot} is outside the window {window}"
            assert button.width() >= button.minimumSizeHint().width() and button.height() >= button.minimumSizeHint().height(), \
                f"{button.text() or button.toolTip()!r} is clipped: {button.size()} < {button.minimumSizeHint()}"
        assert isinstance(editor, QWidget)
