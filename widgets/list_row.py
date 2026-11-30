"""A button that opens a page, drawn as a list row: its caption on the left, its value on the right, then ›.

A row that opens a page reads ``Caption: value ›`` (``Fold change: vs DMSO ›``) or ``Caption ›`` when it has no one
value. On a band it is a band button and drawn as one. On a page of the inspector or the phone's Controls sheet the
design draws it as a row of a list instead: no button face, the caption on the left in the page's ink, the current
value on the right in the secondary ink, a › after it, a hairline under it, and the whole row taking the press.

:func:`make_list_row` gives a button that look by painting it — only the painting changes, so ``text()``, every later
``setText`` the page makes, the button's signals and its tooltip all stay as they were, and the next paint follows
them. ``caption=False`` leaves the caption out for a host that draws it in a column of its own (the phone sheet's
form); ``hairline=False`` leaves the line under the row to a host whose rows draw their own. The look is undone by
:func:`undo_list_row`.

No All-Well coupling — a plain reusable widget helper (belongs in ``widgets/``).
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from ui import theme

#: What ends the text of a button that opens a page.
CHEVRON = "›"
#: The property a button carries while it is drawn as a list row.
LIST_ROW_PROPERTY = "listRow"


def split_row_text(text: str) -> tuple[str, str]:
    """``("Fold change", "vs DMSO")`` for ``"Fold change: vs DMSO ›"``, ``("Fit", "")`` for ``"Fit ›"``. A literal
    ampersand, which a button's text doubles, is single again."""
    plain = (text or "").replace("&&", "\0").replace("&", "").replace("\0", "&").strip()
    if plain.endswith(CHEVRON):
        plain = plain[: -len(CHEVRON)].rstrip()
    caption, sep, value = plain.partition(": ")
    return (caption.strip(), value.strip()) if sep else (plain, "")


class ListRowPainter(QObject):
    """Paints its button as a list row (see the module docstring). Installed as the button's event filter."""

    def __init__(self, button: QAbstractButton, *, caption: bool = True, hairline: bool = True) -> None:
        super().__init__(button)
        self._caption = caption
        self._hairline = hairline

    def parts(self, button: QAbstractButton) -> tuple[str, str]:
        """``(caption, value)`` the button is drawn as: the caption empty when the host draws it."""
        caption, value = split_row_text(button.text())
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
        metrics = QFontMetrics(font)
        inner = rect.adjusted(0, 0, -s.xs, 0)
        chevron_w = metrics.horizontalAdvance(CHEVRON)
        p.setPen(QColor(c.text_secondary if enabled else c.text_disabled))
        p.drawText(QRect(inner.right() - chevron_w + 1, inner.top(), chevron_w, inner.height()),
                   int(Qt.AlignVCenter | Qt.AlignRight), CHEVRON)
        room = inner.adjusted(0, 0, -(chevron_w + s.sm), 0)
        value_w = metrics.horizontalAdvance(value) if value else 0
        caption_w = metrics.horizontalAdvance(caption) if caption else 0
        if caption:
            # The caption keeps its whole width while there is room for both; the value gives way first, then both.
            keep = min(caption_w, max(room.width() - min(value_w, room.width() // 2) - s.md, room.width() // 2))
            p.setPen(QColor(c.text_primary if enabled else c.text_disabled))
            p.drawText(QRect(room.left(), room.top(), keep, room.height()), int(Qt.AlignVCenter | Qt.AlignLeft),
                       metrics.elidedText(caption, Qt.ElideRight, keep))
            room.setLeft(room.left() + keep + s.md)
        if value:
            p.setPen(QColor(c.text_secondary if enabled else c.text_disabled))
            p.drawText(room, int(Qt.AlignVCenter | Qt.AlignRight),
                       metrics.elidedText(value, Qt.ElideRight, max(0, room.width())))
        p.end()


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
