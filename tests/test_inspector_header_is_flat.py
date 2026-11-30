"""The inspector's Back and Close draw no button face: a chevron and a ✕ on the header, as the design's sheet draws them.

On a phone the header showed a boxed ‹ and a tall boxed ✕ (PHONE_SHEET_TRACKER.md row P5). Close is an
``IconButton``, flat by the rules that select its own object name, and it was renamed ``InspectorClose``, which
matched none of them; Back is a plain ``QToolButton`` the generic button rule boxed. Measured in pixels under the
application sheet, at the desk and with phone layout's touch sizes: a point inside each button, clear of its glyph,
shows the header's own background.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

from ui import theme  # noqa: E402
from widgets.inspector import Inspector  # noqa: E402


def _settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def _face(button, header) -> tuple[str, str]:
    """The colour just inside the button's top-left corner, and the header's colour just left of the button."""
    img = header.grab().toImage()
    at = button.geometry()
    inside = img.pixelColor(at.left() + 3, at.top() + 3).name().lower()
    beside = img.pixelColor(max(0, at.left() - 2), at.top() + 3).name().lower()
    return inside, beside


@pytest.mark.parametrize("touch", [None, 2.0], ids=["desk", "phone"])
def test_back_and_close_draw_no_face(qapp, touch):
    theme.set_touch_unit(touch)
    try:
        insp = Inspector()
        insp.setStyleSheet(theme.qss())
        insp.setTabs([("data", "Data")])
        root = QWidget()
        insp.setTabWidget("data", root)
        insp.showTab("data")
        insp.pushPage("p", "Fold change", QLabel("page"))
        insp.resize(432, 600)
        insp.show()
        _settle()
        # Away from the header: the offscreen pointer starts at the window's corner, over Back, and reads as hover.
        QTest.mouseMove(insp, insp.rect().center())
        for b in (insp.back_button, insp.close_button):
            b.setAttribute(Qt.WA_UnderMouse, False)
            b.update()
        _settle()
        header = insp._head
        assert insp.back_button.isVisible(), "premise: a pushed page shows Back"
        for name, button in (("Back", insp.back_button), ("Close", insp.close_button)):
            inside, beside = _face(button, header)
            assert inside == beside, f"{name} draws a button face ({inside}) on the header ({beside})"
        insp.deleteLater()
    finally:
        theme.set_touch_unit(None)
