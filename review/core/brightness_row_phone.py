"""On a phone held sideways, a viewer's picture and its brightness row stand side by side (:class:`SidewaysPair`).

The Controls sheet shows about 225 px there. The row at the touch size is 136 px, so under the row the picture could be
some 80 px at most: too small to judge a brightness by. Beside it the picture is as tall as the sheet allows. The sheet
is "sideways" when the scroll area the viewer is in shows more width than height, so this follows the phone turning, the
inspector being pinned and phone layout being left.

The picture must offer ``hold(side) -> height``: take *side* px of width, or its own sizes again for ``None``.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QAbstractScrollArea, QBoxLayout, QSizePolicy, QWidget

from core import phone_layout
from ui import theme


class SidewaysPair(QObject):
    """Keeps *picture* and *row*, two items of *viewer*'s column, side by side while the sheet is sideways and where the
    column had them otherwise. *least* is the smallest picture worth pairing; *changed()* is called after a move."""

    def __init__(self, viewer: QWidget, picture: QWidget, row, *, least: int,
                 changed: Callable[[], None] | None = None) -> None:
        super().__init__(viewer)
        self._viewer, self._picture, self._row = viewer, picture, row
        self._least, self._changed = least, changed
        self._pair: _Pair | None = None
        self._places: list[tuple[int, int, QWidget]] = []
        self._area: QAbstractScrollArea | None = None
        viewer.installEventFilter(self)
        phone_layout.follow(self, lambda _on: self.later())
        self.later()

    def paired(self) -> bool:
        return self._pair is not None

    def later(self) -> None:
        """Look again once the event in hand is done: a widget is not moved from inside its own resize."""
        QTimer.singleShot(0, self, self.update)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 — Qt naming
        if event.type() in (QEvent.Resize, QEvent.Show, QEvent.ParentChange):
            self.later()
        return False

    def _find_area(self) -> QAbstractScrollArea | None:
        widget = self._viewer.parentWidget()
        while widget is not None and not isinstance(widget, QAbstractScrollArea):
            widget = widget.parentWidget()
        return widget

    def update(self) -> None:
        area = self._find_area()
        if area is not self._area:
            self._area = area
            if area is not None:
                area.viewport().installEventFilter(self)
        room = None if area is None else area.viewport().size()
        if phone_layout.is_on() and room is not None and room.width() > room.height():
            self._join()
            self._pair.fit(room.height())
        else:
            self.release()

    def _join(self) -> None:
        if self._pair is not None:
            return
        column: QBoxLayout = self._viewer.layout()
        self._places = sorted((column.indexOf(w), column.stretch(column.indexOf(w)), w)
                              for w in (self._picture, self._row))
        pair = _Pair(self._viewer, self._picture, self._row, self._least)
        self._move(lambda: (column.insertWidget(self._places[0][0], pair),
                            self._picture.setParent(pair), self._row.setParent(pair)))
        self._pair = pair
        self._row.set_controls_first(True)
        self._picture.show()
        self._row.show()
        pair.show()
        self._tell()

    def release(self) -> None:
        """Put both back where the column had them, at their own sizes."""
        pair, self._pair = self._pair, None
        if pair is None:
            return
        pair.fit(0)                       # it lays nothing out any more: the two are leaving it
        column: QBoxLayout = self._viewer.layout()
        column.removeWidget(pair)
        self._picture.hold(None)
        self._row.set_controls_first(False)
        self._move(lambda: [column.insertWidget(index, widget, stretch) for index, stretch, widget in self._places])
        self._picture.show()
        self._row.show()
        pair.hide()
        pair.deleteLater()
        self._tell()

    def _move(self, move: Callable[[], object]) -> None:
        """Run *move*, keeping the row's place in the Tab order: a widget given a new parent goes to the chain's end."""
        row = self._row
        stops = [row.slider, row.low, row.high, row.auto_button]

        def _outside(widget: QWidget, step) -> QWidget:
            # The nearest stop that stays put: Qt ignores a neighbour that takes no focus.
            widget = step(widget)
            while row.isAncestorOf(widget) or widget is row or widget.focusPolicy() == Qt.NoFocus:
                widget = step(widget)
            return widget

        before = _outside(stops[0], QWidget.previousInFocusChain)
        after = _outside(stops[-1], QWidget.nextInFocusChain)
        move()
        chain = [before, *stops, after]
        for first, then in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, then)

    def _tell(self) -> None:
        if self._changed is not None:
            self._changed()


class _Pair(QWidget):
    """The picture at the left, as large as leaves the row whole within *tall* px, and the row at its right."""

    def __init__(self, parent: QWidget, picture: QWidget, row, least: int) -> None:
        super().__init__(parent)
        self._picture, self._row, self._least = picture, row, least
        self._tall = 0
        policy = self.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Ignored)        # it takes the column's width and never widens it
        self.setSizePolicy(policy)

    def fit(self, tall: int) -> None:
        self._tall = tall
        self._lay_out()

    def event(self, event) -> bool:  # noqa: N802 — Qt naming
        # No layout of its own: a child that changes its size (a longer sentence, a new figure) asks here.
        if event.type() in (QEvent.Resize, QEvent.LayoutRequest):
            self._lay_out()
        return super().event(event)

    def _lay_out(self) -> None:
        if not self._tall:
            return
        gap, row = theme.Spacing.sm, self._row
        room = self.width() - gap
        widest = min(self._tall - gap, room - row.narrowest())
        side = max(self._least, widest)
        # Smaller until the sentence is in sight too; a sentence too long for that leaves the picture at its largest.
        for smaller in range(widest, self._least - 1, -gap):
            if row.layout().totalHeightForWidth(room - smaller) <= self._tall:
                side = smaller
                break
        height = self._picture.hold(side)
        self._picture.setGeometry(0, 0, side, height)
        column = self.width() - side - gap
        row_height = row.layout().totalHeightForWidth(column)
        row.setGeometry(side + gap, 0, column, row_height)
        if self.height() != max(height, row_height) or self.minimumHeight() != self.maximumHeight():
            self.setFixedHeight(max(height, row_height))
