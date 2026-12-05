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

from collections.abc import Callable

from PySide6.QtCore import SIGNAL, QEvent, QObject, QRect, QSize, Qt, QTimer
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

#: The characters a field sized by count is measured in. The app's face (Inter) draws its digits at different
#: widths, so a count is measured in the widest of them.
_DIGITS = "0123456789"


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
        # Qt's own line edit hint: the text, its margins, the cursor's two pixels, then the style's frame and padding —
        # and the cursor's own width past the last glyph, without which a field holding exactly its text scrolls it by
        # a pixel once the cursor reaches the end.
        cursor = style.pixelMetric(QStyle.PM_TextCursorWidth, opt, widget)
        inner = QSize(advance + m.left() + m.right() + 4 + cursor, height)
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
    """The width *widget* needs to show any *n* digits whole (the widest of each digit *n* times): a numeric field
    sized by how many digits its values take."""
    count = max(0, int(n))
    # Each digit repeated, not the widest single digit: a run's kerning and rounding differ from one glyph's.
    return text_width(widget, *(digit * count for digit in _DIGITS))


#: The property marking a widget whose fixed width :func:`hold_text_width` / :func:`hold_chars_width` keep measured.
#: ``ui.phone_shell`` leaves such a width alone rather than scaling it: it takes a fixed width set while a scale is
#: in force for a desk literal, which a width measured in the phone's type is not.
MEASURES_ITSELF = "_awMeasuresItself"


class _HeldWidth(QObject):
    """Keeps a widget's fixed width at what its measure answers, again whenever its font or style changes."""

    _REMEASURE_ON = frozenset({QEvent.FontChange, QEvent.StyleChange, QEvent.PolishRequest, QEvent.Polish})

    def __init__(self, widget: QWidget) -> None:
        super().__init__(widget)
        self._widget = widget
        self.measure: Callable[[QWidget], int] = lambda w: w.width()
        widget.installEventFilter(self)
        widget.setProperty(MEASURES_ITSELF, True)

    def apply(self) -> None:
        try:
            w = self._widget
            width = self.measure(w)
            if w.minimumWidth() != width or w.maximumWidth() != width:
                w.setFixedWidth(width)
        except RuntimeError:
            return                              # the widget was deleted before the turn came

    def eventFilter(self, watched, event) -> bool:  # Qt naming
        if event.type() in self._REMEASURE_ON:
            QTimer.singleShot(0, self.apply)
        return False


def _held(widget: QWidget) -> _HeldWidth:
    keeper = getattr(widget, "_aw_held_width", None)
    if keeper is None:
        keeper = widget._aw_held_width = _HeldWidth(widget)
    return keeper


def hold_text_width(widget: QWidget, *texts: str) -> None:
    """Fix *widget*'s width at :func:`text_width` of *texts* now, and measure it again whenever its font or style
    changes — phone layout scales the type after a widget is built, and the widget may be built in either type.
    Called again, the new texts replace the old."""
    hold_width(widget, lambda w: text_width(w, *texts))


def hold_chars_width(widget: QWidget, n: int) -> None:
    """:func:`hold_text_width` for a field sized by *n* digits (:func:`chars_width`)."""
    hold_width(widget, lambda w: chars_width(w, n))


def hold_width(widget: QWidget, measure: Callable[[QWidget], int]) -> None:
    """Fix *widget*'s width at ``measure(widget)`` now and again whenever its font or style changes: the general
    form of :func:`hold_text_width`, for a width that follows something other than the widget's own text (a column
    caption as wide as the fields under it). Called again, the new measure replaces the old."""
    keeper = _held(widget)
    keeper.measure = measure
    keeper.apply()


#: The property a table's cell widget carries to be sized for a sample text rather than its size hint.
_FIT_TEXT = "_awFitText"


def size_cell_for(widget: QWidget, *texts: str) -> None:
    """Have :func:`fit_columns` size *widget*'s column for the widest of *texts* (in the widget's font at each fit)
    rather than for its size hint or its minimum width — a spin box hints, and ``widgets.spin_box`` holds its minimum
    at, the width of the largest value its range allows. A spin box is told to hold its width for the same texts
    (``hold_width_for``): a cell widget is never drawn narrower than its minimum width, so one held at its range's
    widest value ran past the column sized for the texts."""
    widget.setProperty(_FIT_TEXT, list(texts))
    hold = getattr(widget, "hold_width_for", None)
    if callable(hold):
        hold(*texts)


def _cell_need(cell: QWidget) -> int:
    sample = cell.property(_FIT_TEXT)
    if sample:
        # The text the caller sized it for decides, not the widget's hint: a spin box's hint is the widest value of its
        # range, and ``size_cell_for`` has the box hold its minimum at the same text. Never narrower than that minimum,
        # though: a table cannot draw a widget below it, so a column narrower than its widget's minimum is one the
        # widget runs past (a spin box whose field its style made short of the text grows by that much).
        return max(min(text_width(cell, *sample), cell.maximumWidth()), cell.minimumWidth())
    hint = max(cell.sizeHint().width(), cell.minimumSizeHint().width())
    return max(min(hint, cell.maximumWidth()), cell.minimumWidth())


def fit_columns(table: QTableWidget) -> None:
    """Size each of *table*'s columns to the wider of its header and its widest cell — an item's text, or a cell
    widget's size hint or the sample text it names (:func:`size_cell_for`) — in the fonts they draw with now."""
    # Every row, not Qt's ``sizeHintForColumn``: on a table that is showing, that reads only the rows in view, so a
    # long name further down was cut once scrolled to.
    header, model = table.horizontalHeader(), table.model()
    grid = 1 if table.showGrid() else 0
    for col in range(table.columnCount()):
        need = header.sectionSizeHint(col)
        for row in range(table.rowCount()):
            cell = table.cellWidget(row, col)
            if cell is not None:
                need = max(need, _cell_need(cell))
            else:
                need = max(need, table.sizeHintForIndex(model.index(row, col)).width() + grid)
        if need > 0 and table.columnWidth(col) != need:
            table.setColumnWidth(col, need)


class _KeepFitted(QObject):
    """Fits a table's columns again when what they are measured in changes (once per turn of the event loop).

    A show refits only when the fonts differ from the last fit's: the type may have been scaled while the table was
    hidden, but a column the user dragged should survive switching to another tab and back."""

    _REFIT_ON = frozenset({QEvent.FontChange, QEvent.StyleChange, QEvent.PolishRequest})

    def __init__(self, table: QTableWidget) -> None:
        super().__init__(table)
        self._table = table
        self._pending = False
        self._fonts = None
        table.installEventFilter(self)
        table.horizontalHeader().installEventFilter(self)
        # The string-signature form, not ``model.rowsInserted.connect``: the model is the table's own C++ child, and
        # PySide6 (6.7) caches a signal instance on the wrapper of a C++-created object the first time one of its
        # signals is read, a reference cycle the collector cannot see. The wrapper then outlives the table and the
        # window it was in (``tests/test_a_closed_review_app_is_freed.py``; ``widgets/spin_box.py`` has the same).
        model = table.model()
        QObject.connect(model, SIGNAL("rowsInserted(QModelIndex,int,int)"), lambda *_a: self.schedule())
        QObject.connect(model, SIGNAL("headerDataChanged(Qt::Orientation,int,int)"), lambda *_a: self.schedule())

    def schedule(self, *_args) -> None:
        if self._pending:
            return
        self._pending = True
        QTimer.singleShot(0, self._fit)

    def _fit(self) -> None:
        self._pending = False
        try:
            fit_columns(self._table)
            self._fonts = self._fonts_now()
        except RuntimeError:
            return                              # the table was deleted before the turn came

    def _fonts_now(self) -> tuple[str, str]:
        return self._table.font().toString(), self._table.horizontalHeader().font().toString()

    def eventFilter(self, watched, event) -> bool:  # Qt naming
        kind = event.type()
        if kind in self._REFIT_ON or (kind == QEvent.Show and self._fonts_now() != self._fonts):
            self.schedule()
        return False


def keep_columns_fitted(table: QTableWidget) -> None:
    """Fit *table*'s columns now (:func:`fit_columns`) and again whenever its font or style changes, it is shown
    in fonts other than the last fit's, a row is added or a header relabelled — phone layout scales the type after
    the table is built. A column the user drags keeps its width until the next of those. Once per table."""
    if getattr(table, "_aw_columns_fitted", None) is not None:
        return
    keeper = table._aw_columns_fitted = _KeepFitted(table)
    keeper._fit()
