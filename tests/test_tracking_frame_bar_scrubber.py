"""Tracking's frame bar is built on the Z bar's scrubber (``widgets``-level parts shared with ``review.core.z_bar_view``).

These lived in ``tests/test_zstack_bar.py``; they name the Tracking feature, so they live under the feature's own test
glob (``tests/test_tracking_*.py``) and leave the build with it, rather than staying behind in a build without it.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]


def test_tracking_frame_bar_keeps_the_sliders_own_wheel(qtbot):
    """What the frame slider did with a wheel notch before the scrubber: three frames, Qt's signs. Measured on the
    pre-extraction code at frame 5 of 12."""
    from review.features.tracking.editor_frame_bar_view import FrameBar

    def after(x, y, inverted=False):
        fb = FrameBar()
        qtbot.addWidget(fb)
        fb.resize(500, 40)
        fb.show()
        fb.set_position(5, 12, "05h00m")
        chosen: list[int] = []
        fb.positionChosen.connect(chosen.append)
        ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(x, y), Qt.NoButton, Qt.NoModifier,
                         Qt.NoScrollPhase, inverted)
        QApplication.sendEvent(fb.slider, ev)
        return chosen

    assert after(0, 120) == [8]
    assert after(120, 0) == [2]
    assert after(-120, 0) == [8]
    assert after(0, 120, True) == [2]
    assert after(0, 40) == [6]


def test_tracking_frame_bar_still_steps(qtbot):
    from review.features.tracking.editor_frame_bar_view import FrameBar, readout_words

    fb = FrameBar()
    qtbot.addWidget(fb)
    assert fb.back_button is fb.scrubber.back_button and fb.slider is fb.scrubber.slider
    steps, chosen = [], []
    fb.stepRequested.connect(steps.append)
    fb.positionChosen.connect(chosen.append)
    fb.set_position(0, 12, "00h00m")
    assert (fb.back_button.isEnabled(), fb.forward_button.isEnabled()) == (False, True)
    fb.forward_button.click()
    fb.set_position(11, 12, "11h00m")
    assert (fb.back_button.isEnabled(), fb.forward_button.isEnabled()) == (True, False)
    fb.back_button.click()
    fb.slider.setValue(4)
    assert steps == [1, -1] and chosen == [4]
    assert fb.readout_text() == readout_words(11, 12, "11h00m")


def test_the_frame_bar_keeps_no_readout_pinning_of_its_own():
    """The digit-pinning moved into the scrubber; a copy left in Tracking would be two of them."""
    text = (ROOT / "review/features/tracking/editor_frame_bar_view.py").read_text()
    assert "re.sub" not in text
