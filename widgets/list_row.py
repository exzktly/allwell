"""A button that opens a page, drawn as a list row: its caption on the left, its value on the right, then ›.

A row that opens a page has a caption and a value (``Fold change`` and ``vs DMSO``, or no value), which its producer
records as two fields (``widgets.summary_button.set_summary``) and the painter reads back with ``summary_of``. On a band it is a band button and drawn as one. On a page of the inspector or the phone's Controls sheet the
design draws it as a row of a list instead: no button face, the caption on the left in the page's ink, the current
value on the right in the secondary ink, a › after it, a hairline under it, and the whole row taking the press.

:func:`make_list_row` gives a button that look by painting it — only the painting changes, so ``text()``, every later
``setText`` the page makes, the button's signals and its tooltip all stay as they were, and the next paint follows
them. ``caption=False`` leaves the caption out for a host that draws it in a column of its own (the phone sheet's
form); ``hairline=False`` leaves the line under the row to a host whose rows draw their own. The look is undone by
:func:`undo_list_row`.

:func:`make_two_line_row` draws a button that *acts* rather than opens a page as a two-line row: its name, then a
line in small secondary text saying what it does (a preset and its description), no ›, the whole row pressed.

No All-Well coupling — a plain reusable widget helper (belongs in ``widgets/``).
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from ui import theme

from widgets.summary_button import CHEVRON, literal_ampersands, split_summary_text, summary_of

__all__ = ["CHEVRON", "LIST_ROW_PROPERTY", "literal_ampersands", "split_row_text", "make_list_row", "undo_list_row",
           "make_two_line_row"]

#: The property a button carries while it is drawn as a list row.
LIST_ROW_PROPERTY = "listRow"


def split_row_text(text: str) -> tuple[str, str]:
    """``("Fold change", "vs DMSO")`` for ``"Fold change: vs DMSO ›"``, ``("Fit", "")`` for ``"Fit ›"``: a row's text
    read as caption and value, for a button no producer gave a summary (``widgets.summary_button``)."""
    return split_summary_text(text)


class ListRowPainter(QObject):
    """Paints its button as a list row (see the module docstring). Installed as the button's event filter."""

    def __init__(self, button: QAbstractButton, *, caption: bool = True, hairline: bool = True) -> None:
        super().__init__(button)
        self._caption = caption
        self._hairline = hairline

    def parts(self, button: QAbstractButton) -> tuple[str, str]:
        """``(caption, value)`` the button is drawn as: the caption empty when the host draws it."""
        caption, value = summary_of(button)
        return (caption if self._caption else ""), value

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 - Qt naming
        if not isinstance(ev, QEvent) or ev.type() != QEvent.Paint or not isinstance(obj, QAbstractButton):
            return False
        self.paint(obj)
        return True

    def paint(self, button: QAbstractButton) -> None:
        c, s = theme.Colors, theme.Spacing
        caption, value = self.parts(button)
        enabled = button.isEnabled()
        rect = button.rect()
        p = QPainter(button)
        p.setRenderHint(QPainter.Antialiasing, False)
        if enabled and (button.underMouse() or button.isDown()):
            p.fillRect(rect, QColor(c.hover))
        if self._hairline:
            p.setPen(QPen(QColor(c.border_subtle), theme.Metrics.hairline))
            p.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        # A list row's text is body text (the design language's list rows), not a button's label.
        # The button's own font: the application sheet sets a list row's size and weight (:func:`qss`), so the
        # row follows phone layout's type scale like every other text.
        font = button.font()
        p.setFont(font)
        # Measured with the painter's own metrics, the font it will draw in: ``QFontMetrics(font)`` measured "Layers" at
        # 53 px under phone layout's touch sizes while the painter drew it wider, so the caption was cut to "Laye…" in
        # a 406 px row.
        metrics = p.fontMetrics()
        inner = rect.adjusted(0, 0, -s.xs, 0)
        chevron_w = metrics.horizontalAdvance(CHEVRON)
        p.setPen(QColor(c.text_secondary if enabled else c.text_disabled))
        p.drawText(QRect(inner.right() - chevron_w + 1, inner.top(), chevron_w, inner.height()),
                   int(Qt.AlignVCenter | Qt.AlignRight), CHEVRON)
        room = inner.adjusted(0, 0, -(chevron_w + s.sm), 0)
        if caption:
            keep, shown = caption_fit(p.font(), caption, value, room.width(), s.md)
            p.setPen(QColor(c.text_primary if enabled else c.text_disabled))
            p.drawText(QRect(room.left(), room.top(), keep, room.height()), int(Qt.AlignVCenter | Qt.AlignLeft), shown)
            room.setLeft(room.left() + keep + s.md)
        if value:
            p.setPen(QColor(c.text_secondary if enabled else c.text_disabled))
            p.drawText(room, int(Qt.AlignVCenter | Qt.AlignRight),
                       metrics.elidedText(value, Qt.ElideRight, max(0, room.width())))
        _focus_edge(p, button)
        p.end()


def _focus_edge(p: QPainter, button: QAbstractButton) -> None:
    """The focus ring of a painted row: a hairline in the accent just inside the row's rectangle, so nothing moves.
    The style sheet's ring (``QPushButton:focus``) never shows, the row being painted here."""
    if button.hasFocus():
        p.setPen(QPen(QColor(theme.Colors.accent), theme.Metrics.hairline))
        p.drawRect(button.rect().adjusted(0, 0, -1, -1))


def text_width(font: QFont, text: str) -> int:
    """*text*'s width in *font* in whole pixels, rounded up. ``QFontMetrics.horizontalAdvance`` rounds down, while
    ``elidedText`` measures the fractional width: a text given exactly its rounded-down width is always cut short
    ("Layers" drawn "Laye…" in a 406 px row under phone layout's touch sizes)."""
    return math.ceil(QFontMetricsF(font).horizontalAdvance(text)) if text else 0


def caption_fit(font: QFont, caption: str, value: str, room: int, gap: int) -> tuple[int, str]:
    """``(width, text)`` a list row draws its *caption* in, beside *value*, in *room* px: the caption keeps its whole
    width while there is room for both, the value giving way first, then both."""
    metrics = QFontMetrics(font)
    value_w = metrics.horizontalAdvance(value) if value else 0
    keep = min(text_width(font, caption), max(room - min(value_w, room // 2) - gap, room // 2))
    return keep, metrics.elidedText(caption, Qt.ElideRight, keep)


def painter_of(button: QAbstractButton) -> ListRowPainter | None:
    """The list-row painter on *button*, or ``None`` when it is drawn as a button."""
    return next((o for o in button.children() if isinstance(o, ListRowPainter)), None)


def make_list_row(button: QAbstractButton, *, caption: bool = True, hairline: bool = True) -> QAbstractButton:
    """Draw *button* as a list row from now on: it fills its row's width, and is painted rather than styled. Returns
    the button. A second call replaces the first's look."""
    undo_list_row(button)
    painter = ListRowPainter(button, caption=caption, hairline=hairline)
    button.installEventFilter(painter)
    button.setAttribute(Qt.WA_Hover, True)
    button.setSizePolicy(QSizePolicy.Expanding, button.sizePolicy().verticalPolicy())
    button.setProperty(LIST_ROW_PROPERTY, True)
    _restyle(button)
    return button


def undo_list_row(button: QAbstractButton) -> None:
    """Draw *button* as a button again (its size policy is the caller's to give back)."""
    painter = painter_of(button)
    if painter is None:
        return
    button.removeEventFilter(painter)
    painter.setParent(None)
    painter.deleteLater()
    button.setProperty(LIST_ROW_PROPERTY, None)
    _restyle(button)


def _restyle(button: QAbstractButton) -> None:
    """Re-read the style sheet for the property just set: the list row's font rule (:func:`qss`) applies from now."""
    button.style().unpolish(button)
    button.style().polish(button)
    button.update()


def qss() -> str:
    """A list row's text: body size, regular weight, as the design's sheet rows read (carried by the application
    sheet, ``ui.component_qss.WIDGET_SHEETS``)."""
    t = theme.Typography
    return f"""
    QPushButton[{LIST_ROW_PROPERTY}="true"], QToolButton[{LIST_ROW_PROPERTY}="true"] {{
        font-size: {t.body_size}px;
        font-weight: {t.regular};
    }}
    """


class TwoLineRowPainter(QObject):
    """Paints its button as a two-line list row: its text (the name) in the page's ink, and under it *detail*, a
    label in the help-text role (``ui.text_roles.help_text``), so both lines take their size from the application
    sheet and follow phone layout's type scale. A hairline under the row, no button face and no ›, since pressing it
    acts rather than opening a page. The label lets every press through to the button. Installed as the button's
    event filter by :func:`make_two_line_row`."""

    def __init__(self, button: QAbstractButton, detail: str, *, hairline: bool = True) -> None:
        super().__init__(button)
        from ui import text_roles

        self.detail = detail
        self._hairline = hairline
        self.label = text_roles.help_text(detail, button) if detail else None
        if self.label is not None:
            self.label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.label.setWordWrap(False)
            # The label lives on the button; it goes with the painter, or a replaced look would leave it drawn.
            self.destroyed.connect(self.label.deleteLater)

    def _name_height(self, button: QAbstractButton) -> int:
        return QFontMetrics(button.font()).height()

    def height_for(self, button: QAbstractButton) -> int:
        """The row's height: both lines and the row's padding above and below."""
        detail = self.label.sizeHint().height() if self.label is not None else 0
        return self._name_height(button) + detail + 2 * theme.Spacing.sm

    def _place(self, button: QAbstractButton) -> None:
        if self.label is None:
            return
        s = theme.Spacing
        top = s.sm + self._name_height(button)
        self.label.setGeometry(0, top, max(0, button.width() - s.xs), self.label.sizeHint().height())
        metrics = QFontMetrics(self.label.font())
        self.label.setText(metrics.elidedText(self.detail, Qt.ElideRight, self.label.width()))
        self.label.setToolTip(self.detail if self.label.text() != self.detail else "")
        self.label.show()

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 - Qt naming
        if not isinstance(ev, QEvent) or not isinstance(obj, QAbstractButton):
            return False
        if ev.type() in (QEvent.Polish, QEvent.StyleChange, QEvent.FontChange):
            # After the style sheet's own polish, which sets a button's minimum height from its rule: the row keeps
            # room for both lines.
            obj.setMinimumHeight(self.height_for(obj))
            self._place(obj)
            return False
        if ev.type() in (QEvent.Resize, QEvent.Show):
            self._place(obj)
            return False
        if ev.type() != QEvent.Paint:
            return False
        self.paint(obj)
        return True

    def paint(self, button: QAbstractButton) -> None:
        c, s = theme.Colors, theme.Spacing
        enabled = button.isEnabled()
        rect = button.rect()
        p = QPainter(button)
        p.setRenderHint(QPainter.Antialiasing, False)
        if enabled and (button.underMouse() or button.isDown()):
            p.fillRect(rect, QColor(c.hover))
        if self._hairline:
            p.setPen(QPen(QColor(c.border_subtle), theme.Metrics.hairline))
            p.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        metrics = QFontMetrics(button.font())
        inner = rect.adjusted(0, s.sm, -s.xs, -s.sm)
        name = split_row_text(button.text())[0]
        p.setFont(button.font())
        p.setPen(QColor(c.text_primary if enabled else c.text_disabled))
        top = QRect(inner.left(), inner.top(), inner.width(), metrics.height())
        p.drawText(top, int(Qt.AlignVCenter | Qt.AlignLeft), metrics.elidedText(name, Qt.ElideRight, inner.width()))
        _focus_edge(p, button)
        p.end()


def two_line_painter_of(button: QAbstractButton) -> TwoLineRowPainter | None:
    """The two-line row painter on *button*, or ``None``."""
    return next((o for o in button.children() if isinstance(o, TwoLineRowPainter)), None)


def make_two_line_row(button: QAbstractButton, detail: str, *, hairline: bool = True) -> QAbstractButton:
    """Draw *button* as a two-line list row — its text, then *detail* in small secondary text beneath — pressed as a
    whole: a preset with a line saying what it shows. It fills its row's width and is as tall as its two lines. Only
    the painting and the height change; the button's text, signals and tooltip are its own. Returns the button."""
    undo_list_row(button)
    old = two_line_painter_of(button)
    if old is not None:
        button.removeEventFilter(old)
        old.setParent(None)
        old.deleteLater()
    painter = TwoLineRowPainter(button, detail, hairline=hairline)
    button.installEventFilter(painter)
    button.setAttribute(Qt.WA_Hover, True)
    button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    button.setProperty(LIST_ROW_PROPERTY, True)
    _restyle(button)
    button.setMinimumHeight(painter.height_for(button))
    return button
