"""A segmented control draws as one track under the application's style sheet, whatever its object name.

The control's rules (``widgets.segmented_control.qss``, carried by the application sheet) selected the control by its
object name, ``#SegmentedControl``, which two hosts change: the inspector's tabs are ``InspectorTabs`` and the plot
card's theme toggle is ``PlotCardThemeToggle``. Those two matched no rule and drew their segments as separate
bordered buttons, which is how the phone Controls sheet's *Data · Appearance · Detail* looked. The rules select the
class now, and the chosen segment takes ``Colors.selected``, the fill the design language gives a selected item.

Measured in pixels, as the user sees it: the chosen segment is filled with ``Colors.selected``, an unchosen one shows
the track's fill (no button face of its own), and a renamed control draws exactly what an unrenamed one does.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from ui import theme  # noqa: E402
from widgets.segmented_control import SegmentedControl  # noqa: E402


@pytest.fixture
def styled(qapp):
    host = QWidget()
    host.setStyleSheet(theme.qss())
    QVBoxLayout(host)
    host.resize(320, 80)
    yield host
    host.deleteLater()


def _control(host, name: str | None) -> SegmentedControl:
    ctrl = SegmentedControl(host)
    if name:
        ctrl.setObjectName(name)
    for text in ("Data", "Appearance", "Detail"):
        ctrl.addSegment(text)
    ctrl.setCurrentIndex(0)
    host.layout().addWidget(ctrl)
    return ctrl


def _settle(host) -> None:
    host.show()
    for _ in range(5):
        QApplication.processEvents()


def _fill(ctrl: SegmentedControl, index: int) -> str:
    """The colour drawn just inside the segment's left edge, on its middle row: its face, not its text."""
    seg = ctrl._buttons[index]
    img = ctrl.grab().toImage()
    at = seg.geometry()
    return img.pixelColor(at.left() + 4, at.center().y()).name().lower()


@pytest.mark.parametrize("name", [None, "InspectorTabs", "PlotCardThemeToggle"])
def test_the_chosen_segment_is_filled_and_the_others_lie_on_the_track(styled, name):
    ctrl = _control(styled, name)
    _settle(styled)
    assert _fill(ctrl, 0) == theme.Colors.selected.lower(), "the chosen segment is not drawn selected"
    assert _fill(ctrl, 1) == theme.Colors.card.lower(), (
        "an unchosen segment draws a face of its own instead of the track: it reads as a separate button")


def test_a_renamed_control_draws_what_an_unrenamed_one_does(styled):
    plain = _control(styled, None)
    named = _control(styled, "InspectorTabs")
    _settle(styled)
    assert plain.size() == named.size()
    assert plain.grab().toImage() == named.grab().toImage(), "naming the control changed how it draws"
