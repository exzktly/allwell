"""Draw the Tracking figure again when the way it is laid out changes.

A figure is laid out stacked in one column when it is narrower than ``renderer.NARROW_IN`` or phone layout is on, and side
by side otherwise; the controller decides that when it draws (``controller.narrow_figure``) and the renderer reads no
global state. So the drawing is right for the width and the phone state it had when it was drawn, and wrong once either
changes without anything asking for a redraw: a window dragged across ``NARROW_IN``, or phone layout switched on or off
under an open page. :class:`NarrowWatch` asks.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer

from core import phone_layout
from core.safe import swallow


class NarrowWatch(QObject):
    """Watches *canvas* for a resize and phone layout for a switch, and calls *redraw* when the answer of *narrow* is
    no longer the one the last drawing was made with (``drawn()``)."""

    def __init__(self, canvas, *, narrow, drawn, redraw) -> None:
        super().__init__(canvas)
        self._narrow, self._drawn, self._redraw = narrow, drawn, redraw
        canvas.installEventFilter(self)
        phone_layout.follow(canvas, lambda _on: self.ask())

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 — Qt naming
        if event.type() == QEvent.Resize:
            self.ask()
        return False

    def ask(self) -> None:
        """Queue the check: the canvas has its new size, and the figure its new width, once the event has been handled."""
        QTimer.singleShot(0, self.check)

    def check(self) -> None:
        with swallow("the narrow watch's check"):           # the page may have been deleted before the turn came
            drawn = self._drawn()
            if drawn is not None and self._narrow() != drawn:
                self._redraw()
