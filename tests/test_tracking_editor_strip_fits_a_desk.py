"""Rows U9, U11 and U26: the editor on a 1440 x 900 desk screen takes nearly all of it and its pictures are as large as the room
allows and the shape of the image, measured in geometry.

A layout test, so it is on the local UI lane (``tests/_lanes.py::UI_LANE_FILES``) and not in CI; what the strip does is held by
``tests/test_tracking_editor_strip.py``. The editor is a dialog, not a page, so ``tests/_page_tour.py`` does not reach it.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QAbstractButton, QWidget

from review.features.tracking import strip_compute as sc
from tests.test_tracking_editor_tools import TP, Page, clean_memo, desk  # noqa: F401 — fixtures

pytest.importorskip("tifffile")


def _on_a_desk(qtbot, tmp_path):
    page = Page(qtbot, tmp_path)
    page.editor.show()
    qtbot.waitUntil(lambda: page.editor.pane(sc.NEXT).timepoint() == TP[1], timeout=10000)
    return page


def test_on_a_1440_by_900_desk_the_window_fits_the_screen_and_the_pictures_are_large_and_square(qtbot, tmp_path):
    from tests._screens import FakeScreen

    with FakeScreen(QRect(0, 0, 1440, 900)):
        page = _on_a_desk(qtbot, tmp_path)
        editor = page.editor
        size = editor.size()
        assert (size.width(), size.height()) == (1368, 855)           # 0.95 of the available width and height, the inspector open
        hint = editor.minimumSizeHint()
        assert hint.width() <= 1440 and hint.height() <= 900
        previous, middle, following = (editor.pane(sc.PREVIOUS).view(), page.canvas, editor.pane(sc.NEXT).view())
        # the middle frame at least 550 px square, the neighbours at least 200 (the review's budget: 624 and 204). It is 554
        # here: the frame bar is one row beside the inspector's jumps (611 with the band as it was, 96 px); the band is
        # 122 px since the user chose 14 px rows and the time axis at the band's foot over the slider (the head line, six
        # rows of 14, the axis), which took it to 585; and the notice is two lines over the middle frame since the user
        # chose a notice of fixed height there (row U45), 48 px where the one-line message row was 16, which took it to 554.
        # The floor moved from 600 to 580 and then to 550 for those choices, not for a layout that grew by itself.
        for view, least in ((middle, 550), (previous, 200), (following, 200)):
            assert view.width() >= least and view.height() >= least, (view.width(), view.height())
        # no letterbox: a 64 x 64 image in a pane that is the same size within the few pixels fitInView leaves
        for view in (previous, middle, following):
            assert abs(view.width() - view.height()) <= 4, (view.width(), view.height())
        for view in (middle, following):                               # the first frame has no previous: its pane is empty
            assert abs(64 * view.transform().m11() - view.width()) <= 6, (64 * view.transform().m11(), view.width())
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
            # 680 and 302 on this screen: the strip is bound by its height even with the band folded. The frame bar is one row
            # here (with neither the inspector nor the band beside it, its jumps go on the bar's own row: editor_layout_view);
            # the two-line notice over the middle frame (row U45) costs the 31 px the floor gives back, 700 to 670.
            assert folded[0] > opened[0] and folded[1] > opened[1] and folded[0] >= 670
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
