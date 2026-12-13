"""R14: a vertical drag on the image of a Z-bar page is a scroll of the page, never a step of the plane.

Behaviour, so it is outside the UI roster (``tests/_lanes.py::UI_LANE_FILES``, which CI never runs): the pages are built by
their real builders and held at the phone's size by ``tests/_zstack_phone_pages.py``, shared with ``test_zstack_bar_phone.py``.
"""

from __future__ import annotations

from tests._zstack_phone_pages import _step, phone_page  # noqa: F401  (phone_page is a fixture)


def test_a_vertical_drag_on_the_image_does_not_change_the_plane(phone_page, qapp):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from review.domain.z_view import ZView

    _step(phone_page, qapp)
    image = phone_page.image
    before = (phone_page.bar.scrubber.readout.text(), phone_page.ctx.state.image_view.z_view)
    assert before == (phone_page.expect, ZView("plane", 1)), before
    start = image.rect().center()
    QTest.mousePress(image, Qt.LeftButton, Qt.NoModifier, start)
    for dy in (20, 60, 120):
        QTest.mouseMove(image, start + QPoint(0, dy))
    QTest.mouseRelease(image, Qt.LeftButton, Qt.NoModifier, start + QPoint(0, 120))
    phone_page.bar.flush()
    qapp.processEvents()
    after = (phone_page.bar.scrubber.readout.text(), phone_page.ctx.state.image_view.z_view)
    assert after == before, f"{phone_page.name}: a vertical drag moved the plane from {before} to {after}"
