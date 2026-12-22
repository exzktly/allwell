"""A scroll area that can hand its scrolling to the one around it.

A window whose whole content is put inside another scroll area (a small screen) would have two scroll areas one
inside the other, the inner one showing only a slice. :meth:`PageScrollArea.set_unscrolled` makes this one as tall as
its content, so the outer one scrolls everything; :meth:`PageScrollArea.scroller` is whichever does the scrolling.
Which layout asks for that is the caller's business.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QScrollArea, QWidget


class PageScrollArea(QScrollArea):
    """A ``QScrollArea`` with a resizable widget, which can stop scrolling."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._unscrolled = False
        self.setWidgetResizable(True)

    def set_unscrolled(self, on: bool) -> None:
        self._unscrolled = bool(on)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if on else Qt.ScrollBarAsNeeded)
        if on:
            self._take_content_height()
        else:
            self.setMinimumHeight(0)

    def scroller(self) -> QScrollArea:
        """The scroll area that moves this one's content: itself, or the nearest one around it while unscrolled."""
        widget = self.parentWidget() if self._unscrolled else None
        while widget is not None:
            if isinstance(widget, QScrollArea):
                return widget
            widget = widget.parentWidget()
        return self

    def _take_content_height(self) -> None:
        content = self.widget()
        if content is None or content.layout() is None:
            return
        layout = content.layout()
        # ``totalHeightForWidth`` answers -1 for content whose height does not follow its width.
        height = (layout.totalHeightForWidth(self.viewport().width()) if layout.hasHeightForWidth()
                  else layout.totalSizeHint().height())
        wanted = height + 2 * self.frameWidth()
        if wanted != self.minimumHeight():
            self.setMinimumHeight(wanted)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt's name
        handled = super().eventFilter(obj, event)
        # The content says its layout changed: a line wrapped onto two, a box was shown.
        if obj is self.widget() and event.type() == QEvent.LayoutRequest and self._unscrolled:
            self._take_content_height()
        return handled

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if self._unscrolled:
            self._take_content_height()
