"""A toast raised just before the UI thread blocks shows at full opacity at once: no animation frame runs until the
work is over, so a fade-in left running would leave it unseen for all of it."""

from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation
from PySide6.QtWidgets import QWidget

from widgets.toast import Toast


def test_a_held_toast_is_fully_opaque_and_no_fade_is_left_to_dim_it(qapp):
    host = QWidget()
    host.resize(600, 400)
    host.show()
    toast = Toast.show_message(host, "Stopping the run…", kind="warn", msec=60_000)
    assert toast.windowOpacity() < 1.0, "premise: a toast starts faded and fades in"

    toast.hold_opaque()
    assert toast.windowOpacity() == 1.0
    assert toast._fade.state() == QAbstractAnimation.Stopped
    qapp.processEvents()
    assert toast.windowOpacity() == 1.0
    toast.close()
    host.close()
