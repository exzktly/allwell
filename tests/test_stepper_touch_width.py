"""A stepper given its full width gives its edit at least the edit's own least width.

``Stepper._full_width`` once added a fixed 16 px of padding to the widest value and a fixed 26 px for the arrow
column. Phone layout's touch padding is wider, so in the Image Table's Controls sheet on a 1280 × 720 tablet the
stepper's edit was laid out at 53 px of the 60 it needs (``SMALL_SCREEN_FIT_TRACKER.md`` F18); and under the app's own
stylesheet the arrows are 29 px and the frame has a border, so even at the desk the edit came out 74 px of 79. Wrong
implementations: any width that reads the desk's padding, a fixed arrow column, or a width a button was last laid out
at, instead of what the edit and buttons need now.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ui import theme  # noqa: E402
from widgets.stepper import Stepper  # noqa: E402


@pytest.fixture(params=[False, True], ids=["bare", "app-sheet"])
def app_sheet(request, qapp):
    before = qapp.styleSheet()
    if request.param:
        qapp.setStyleSheet(theme.qss())
    yield
    qapp.setStyleSheet(before)


@pytest.mark.parametrize("touch", [False, True])
def test_a_stepper_at_its_full_width_never_lays_its_edit_out_under_its_least(qtbot, app_sheet, touch):
    s = Stepper(minimum=0, maximum=9)
    qtbot.addWidget(s)
    s._edit.setStyleSheet("padding: 0 20px;")          # touch-sized padding, well past the desk's 8 + 8
    s.setTouchMode(touch)
    s.show()
    QApplication.processEvents()
    s.setFixedWidth(s._full_width())                   # what pinWidth and a phone's Controls sheet give it
    QApplication.processEvents()
    assert s._edit.width() >= s._edit.minimumSizeHint().width()
