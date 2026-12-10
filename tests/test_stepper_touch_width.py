"""A stepper pinned to its full width gives its edit at least the edit's own least width.

``Stepper._full_width`` once added a fixed 16 px of padding to the widest value. Phone layout's touch padding is wider,
so in the Image Table's Controls sheet on a 1280 × 720 tablet the stepper's edit was laid out at 53 px of the 60 it
needs (``SMALL_SCREEN_FIT_TRACKER.md`` F18). Wrong implementation: any width that reads the desk's padding instead of
the edit's own.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from widgets.stepper import Stepper  # noqa: E402


@pytest.mark.parametrize("touch", [False, True])
def test_a_wide_padded_edit_is_never_laid_out_under_its_least(qtbot, touch):
    s = Stepper(minimum=0, maximum=9)
    qtbot.addWidget(s)
    s._edit.setStyleSheet("padding: 0 20px;")          # touch-sized padding, well past the desk's 8 + 8
    s.setTouchMode(touch)
    s.show()
    QApplication.processEvents()
    assert s._edit.width() >= s._edit.minimumSizeHint().width()
