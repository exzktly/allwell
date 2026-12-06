"""One item of a list of on/off choices: its label on the left, a small check box at the right edge.

The design language draws a list of several on/off items (Layers, Timepoints, a multi-select's rows) as rows, each
its label on the left and a small box on the right, under an *All* / *None* pair — not as a column of check boxes
whose boxes lead and whose labels trail off at different lengths. :class:`CheckRow` is a ``QCheckBox`` (so
``isChecked`` / ``setChecked`` / ``toggled`` and the keyboard behave as a check box does) that fills its row's
width, draws its text from the left — cut short with an ellipsis when the row is narrow — and its indicator, styled by the application sheet's ``QCheckBox::indicator`` rules, at the right. A press
anywhere on the row toggles it.

A single on/off setting on its own is a switch (``widgets.toggle_switch.ToggleSwitch`` with ``trailing=True``), not
one of these: a check box on the right is the mark of an item in a list.

No All-Well coupling — a plain reusable widget (belongs in ``widgets/``).
"""

from __future__ import annotations

from contextlib import nullcontext

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QStylePainter, QVBoxLayout, QWidget,
)

from ui import theme
from widgets import touch_glyph

#: How many characters (and the ellipsis) a squeezed row still shows.
_MIN_CHARS = 3


class CheckRow(QCheckBox):
    """A list item: label left, check box right, the whole row pressable."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        #: The host's own tip (an option's description, a greyed reason), kept apart from the name it follows.
        self._host_tip = ""
        super().__init__(text, parent)
        self.setObjectName("CheckRow")
        # Cut short in the middle when the row is narrow, the whole text in the tooltip: a feature's name differs from
        # its neighbours' at its end ("… fold change"), which an ellipsis at the end would take away.
        self.setProperty("elidesText", True)
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    def _indicator(self) -> QSize:
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        style = self.style()
        return QSize(style.pixelMetric(QStyle.PM_IndicatorWidth, opt, self),
                     style.pixelMetric(QStyle.PM_IndicatorHeight, opt, self))

    def _gap(self) -> int:
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        return self.style().pixelMetric(QStyle.PM_CheckBoxLabelSpacing, opt, self)

    def indicatorRect(self) -> QRect:  # noqa: N802 - Qt naming
        """Where the box is drawn: at the right edge, centred down the row."""
        box = self._indicator()
        right = self.contentsRect().right()
        return QRect(right - box.width() + 1, (self.height() - box.height()) // 2, box.width(), box.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        full = self.sizeHint()
        metrics = self.fontMetrics()
        text = metrics.horizontalAdvance(self.text())
        least = metrics.horizontalAdvance(self.text()[:_MIN_CHARS] + "…") if len(self.text()) > _MIN_CHARS else text
        return QSize(full.width() - text + min(text, least), full.height())

    def setText(self, text: str) -> None:  # noqa: N802 - Qt naming
        """Rename the row and lead its tooltip with the new name, the host's own tip still following it: the binder
        writes the tip (description and greyed reason) before it relabels, so a relabel that dropped the tip left a
        row greyed in that same refresh with no reason (``tests/test_a_relabelled_check_row_keeps_its_tooltip.py``)."""
        super().setText(text)
        self._compose_tooltip()

    def setToolTip(self, tip: str) -> None:  # noqa: N802 - Qt naming
        """The whole name always leads the tooltip, since the row may show it cut short; a host's own tip (an
        option's description) follows it as a second paragraph rather than replacing it, and stays through a later
        :meth:`setText`."""
        self._host_tip = "" if not tip or tip == self.text() else tip
        self._compose_tooltip()

    def _compose_tooltip(self) -> None:
        name, tip = self.text(), getattr(self, "_host_tip", "")
        super().setToolTip(f"{name}\n\n{tip}" if tip else name)

    def hitButton(self, pos) -> bool:  # noqa: N802 - Qt naming
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt naming
        painter = QStylePainter(self)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        box = self.indicatorRect()
        indicator = QStyleOptionButton(opt)
        indicator.rect = box
        painter.drawPrimitive(QStyle.PE_IndicatorCheckBox, indicator)
        room = self.contentsRect()
        room.setRight(box.left() - self._gap())
        shown = self.fontMetrics().elidedText(self.text(), Qt.ElideMiddle, max(0, room.width()))
        self.style().drawItemText(painter, room, int(Qt.AlignLeft | Qt.AlignVCenter), self.palette(),
                                  self.isEnabled(), shown, self.foregroundRole())
        if self.hasFocus():
            focus = QStyleOptionButton(opt)
            focus.rect = box
            painter.drawPrimitive(QStyle.PE_FrameFocusRect, focus)


class CheckList(QWidget):
    """A list of :class:`CheckRow` items under an *All* / *None* pair. *All* and *None* tick or clear every row that
    can be changed — a greyed row keeps its tick — each through the row's own ``toggled``, so whatever a row is bound
    to hears it as it would a press. A host that turns each tick into a costly write (a redraw) gives the list a
    batch (:meth:`setBatch`): the rows are ticked inside it, so the host can write them as one change."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: list[CheckRow] = []
        self._batch = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(theme.Spacing.sm)
        bulk = QHBoxLayout()
        bulk.setContentsMargins(0, 0, 0, 0)
        bulk.setSpacing(theme.Spacing.sm)
        self.all_button = touch_glyph.mark(QPushButton("All", self))        # a short word: a thumb wide on a phone
        self.none_button = QPushButton("None", self)
        for button, value in ((self.all_button, True), (self.none_button, False)):
            button.setProperty("variant", "default")
            button.clicked.connect(lambda _=False, v=value: self.setAll(v))
            bulk.addWidget(button, 1)
        outer.addLayout(bulk)
        self._list = QVBoxLayout()
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(0)
        outer.addLayout(self._list)

    def add_row(self, text: str) -> CheckRow:
        """A new row reading *text*, at the end of the list."""
        row = CheckRow(text, self)
        self._list.addWidget(row)
        self._rows.append(row)
        return row

    def rows(self) -> list[CheckRow]:
        return list(self._rows)

    def setBatch(self, batch) -> None:  # noqa: N802 - Qt naming
        """*batch* (a callable returning a context manager, or ``None``) wraps every :meth:`setAll`: the rows' ticks
        are made inside it, for a host that writes them together when it ends (``ui.controls.binding.Binder.batch``)."""
        self._batch = batch

    def setAll(self, value: bool) -> None:  # noqa: N802 - Qt naming
        with self._batch() if self._batch is not None else nullcontext():
            for row in self._rows:
                if row.isEnabled() and not row.isHidden() and row.isChecked() != bool(value):
                    row.setChecked(bool(value))
