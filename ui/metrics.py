"""Widths that follow the text a widget holds, measured in the widget's own font.

A width written as a number of pixels holds its text at one type size and one
scale only. When the text grows — a larger UI scale, phone layout's touch
scaling, a translated or longer label — the number does not, and the text is
cut; when it shrinks, the number leaves a gap. ``tests/test_hardcoded_tokens.py``
refuses a literal in a size setter, and the tree answered by naming the number
(``_ZOOM_LBL_W = 60``), which still does not follow the text.

These helpers measure instead, in the font the widget will draw with (its
style sheet's included, once it is polished), and add the room the widget's
own chrome takes around its text: a line edit's frame and padding, a spin box's
buttons, a combo box's arrow, a push button's bevel. Each answers "how wide must this widget be to
show *this* text", so the caller states the text it is sized for — the widest
value a field takes, a sample of the longest label — rather than a number.

:func:`keep_columns_fitted` does the same for a table's columns: each is as
wide as its header or its widest cell, again whenever the table's font or
style changes or rows are added, because a fit applied once does not survive a
phone layout that scales the type after the table was built (CLAUDE.md §7.10).
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyle,
    QStyleOptionButton,
    QStyleOptionComboBox,
    QStyleOptionFrame,
    QStyleOptionSpinBox,
    QTableWidget,
    QWidget,
)

#: The character a field sized by count is measured in: a digit, which every face draws at one width.
_DIGIT = "0"


def text_advance(widget: QWidget, *texts: str) -> int:
    """The widest of *texts* (each line of each) in *widget*'s font, in pixels; 0 for no text."""
    widget.ensurePolished()
    fm = widget.fontMetrics()
    lines = [line for text in texts for line in str(text).split("\n")]
    # The ink's box as well as the pen's advance: an italic or a wide last glyph can reach a pixel past the advance,
    # and that box is what a label's own size hint takes.
    return max((max(fm.horizontalAdvance(line), fm.boundingRect(line).width()) for line in lines), default=0)


def text_width(widget: QWidget, *texts: str) -> int:
    """The width *widget* needs to show the widest of *texts* whole: the text's own advance plus the chrome the
    widget draws around it. A label's chrome is its contents margins and indent; a line edit's, spin box's or combo
    box's is what the style adds to a contents rectangle that wide (frame, padding, buttons, arrow)."""
    advance = text_advance(widget, *texts)
    if isinstance(widget, QAbstractSpinBox):
        # A spin box sizes its value with a space after it, the room its cursor takes (Qt's own hint does the same).
        advance = text_advance(widget, *(f"{t} " for t in texts))
    height = widget.fontMetrics().height()
    style = widget.style()
    if isinstance(widget, QAbstractSpinBox):
        opt = QStyleOptionSpinBox()
        opt.initFrom(widget)
        opt.frame = widget.hasFrame()
        opt.buttonSymbols = widget.buttonSymbols()
        if widget.buttonSymbols() != QAbstractSpinBox.NoButtons:
            opt.subControls = (QStyle.SC_SpinBoxFrame | QStyle.SC_SpinBoxUp | QStyle.SC_SpinBoxDown
                               | QStyle.SC_SpinBoxEditField)
        # Two pixels past the text for its cursor, as Qt's own spin box hint takes.
        size = style.sizeFromContents(QStyle.CT_SpinBox, opt, QSize(advance + 2, height), widget)
        return size.width()
    if isinstance(widget, QComboBox):
        opt = QStyleOptionComboBox()
        opt.initFrom(widget)
        opt.editable = widget.isEditable()
        opt.frame = widget.hasFrame()
        size = style.sizeFromContents(QStyle.CT_ComboBox, opt, QSize(advance, height), widget)
        return size.width()
    if isinstance(widget, QLineEdit):
        opt = QStyleOptionFrame()
        opt.initFrom(widget)
        opt.lineWidth = style.pixelMetric(QStyle.PM_DefaultFrameWidth, opt, widget) if widget.hasFrame() else 0
        m = widget.textMargins()
        # Qt's own line edit hint: the text, its margins, the cursor's two pixels, then the style's frame and padding.
        inner = QSize(advance + m.left() + m.right() + 4, height)
        return style.sizeFromContents(QStyle.CT_LineEdit, opt, inner, widget).width()
    if isinstance(widget, QPushButton):
        # Qt's own push button hint: the text's size with its mnemonic shown, then the style's bevel and padding.
        opt = QStyleOptionButton()
        opt.initFrom(widget)
        opt.features = QStyleOptionButton.Flat if widget.isFlat() else QStyleOptionButton.None_
        fm = widget.fontMetrics()
        box = max((fm.size(Qt.TextShowMnemonic, line).width()
                   for text in texts for line in str(text).split("\n")), default=0)
        size = style.sizeFromContents(QStyle.CT_PushButton, opt, QSize(box, height), widget)
        return size.width()
    margins = widget.contentsMargins()
    if isinstance(widget, QLabel):
        # A label measures its text as Qt's own label hint does: the text laid out in a large box with its alignment.
        fm = widget.fontMetrics()
        flags = int(widget.alignment().value) | int(Qt.TextExpandTabs.value)
        box = max((fm.boundingRect(QRect(0, 0, 2000, 2000), flags, line).width()
                   for text in texts for line in str(text).split("\n")), default=0)
        indent = widget.indent() if widget.indent() > 0 else 0
        return max(box, advance) + margins.left() + margins.right() + 2 * widget.margin() + indent
    return advance + margins.left() + margins.right()


def chars_width(widget: QWidget, n: int) -> int:
    """The width *widget* needs to show *n* digits whole (:func:`text_width` of ``"0" * n``): a numeric field sized
    by how many digits its values take."""
    return text_width(widget, _DIGIT * max(0, int(n)))


def fit_columns(table: QTableWidget) -> None:
    """Size each of *table*'s columns to the wider of its header and its widest cell — an item's text or a cell
    widget's size hint — in the fonts they draw with now."""
    # Every row, not Qt's ``sizeHintForColumn``: on a table that is showing, that reads only the rows in view, so a
    # long name further down was cut once scrolled to.
    header, model = table.horizontalHeader(), table.model()
    grid = 1 if table.showGrid() else 0
    for col in range(table.columnCount()):
        need = header.sectionSizeHint(col)
        for row in range(table.rowCount()):
            cell = table.cellWidget(row, col)
            if cell is not None:
                need = max(need, cell.sizeHint().width(), cell.minimumSizeHint().width(), cell.minimumWidth())
            else:
                need = max(need, table.sizeHintForIndex(model.index(row, col)).width() + grid)
        if need > 0 and table.columnWidth(col) != need:
            table.setColumnWidth(col, need)


class _KeepFitted(QObject):
    """Fits a table's columns again when what they are measured in changes (once per turn of the event loop)."""

    _REFIT_ON = frozenset({QEvent.Show, QEvent.FontChange, QEvent.StyleChange, QEvent.PolishRequest})

    def __init__(self, table: QTableWidget) -> None:
        super().__init__(table)
        self._table = table
        self._pending = False
        table.installEventFilter(self)
        table.horizontalHeader().installEventFilter(self)
        model = table.model()
        model.rowsInserted.connect(self.schedule)
        model.headerDataChanged.connect(self.schedule)

    def schedule(self, *_args) -> None:
        if self._pending:
            return
        self._pending = True
        QTimer.singleShot(0, self._fit)

    def _fit(self) -> None:
        self._pending = False
        try:
            fit_columns(self._table)
        except RuntimeError:
            return                              # the table was deleted before the turn came

    def eventFilter(self, watched, event) -> bool:  # Qt naming
        if event.type() in self._REFIT_ON:
            self.schedule()
        return False


def keep_columns_fitted(table: QTableWidget) -> None:
    """Fit *table*'s columns now (:func:`fit_columns`) and again whenever it is shown, its font or style changes,
    a row is added or a header relabelled — phone layout scales the type after the table is built. A column
    the user drags keeps its width until the next of those. Once per table."""
    if getattr(table, "_aw_columns_fitted", None) is not None:
        return
    table._aw_columns_fitted = _KeepFitted(table)
    fit_columns(table)
