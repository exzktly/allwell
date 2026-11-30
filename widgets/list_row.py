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

:func:`make_two_line_row` draws a button that *acts* rather than opens a page as a two-line row: its name, then a
line in small secondary text saying what it does (a preset and its description), no ›, the whole row pressed.

No All-Well coupling — a plain reusable widget helper (belongs in ``widgets/``).
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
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
        font = QFont(button.font())
        font.setPixelSize(theme.Typography.body_size)
        font.setWeight(QFont.Weight(theme.Typography.regular))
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
    button.update()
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
    button.update()


class TwoLineRowPainter(QObject):
    """Paints its button as a two-line list row: its text (the name) on the first line in the page's ink, *detail* on
    the second in the small secondary ink, a hairline under it, no button face and no ›, since pressing it acts rather
    than opening a page. Installed as the button's event filter by :func:`make_two_line_row`."""

    def __init__(self, button: QAbstractButton, detail: str, *, hairline: bool = True) -> None:
        super().__init__(button)
        self.detail = detail
        self._hairline = hairline

    @staticmethod
    def fonts(button: QAbstractButton) -> tuple[QFont, QFont]:
        """``(name font, detail font)``: body text, and the small size beneath it."""
        name = QFont(button.font())
        name.setPixelSize(theme.Typography.body_size)
        name.setWeight(QFont.Weight(theme.Typography.regular))
        detail = QFont(name)
        detail.setPixelSize(theme.Typography.small_size)
        return name, detail

    def height_for(self, button: QAbstractButton) -> int:
        """The row's height: both lines and the row's padding above and below."""
        name, detail = self.fonts(button)
        lines = QFontMetrics(name).height() + (QFontMetrics(detail).height() if self.detail else 0)
        return lines + 2 * theme.Spacing.sm

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 - Qt naming
        if not isinstance(ev, QEvent) or not isinstance(obj, QAbstractButton):
            return False
        if ev.type() in (QEvent.Polish, QEvent.StyleChange, QEvent.FontChange):
            # After the style sheet's own polish, which sets a button's minimum height from its rule: the row keeps
            # room for both lines.
            obj.setMinimumHeight(self.height_for(obj))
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
        name_font, detail_font = self.fonts(button)
        name_metrics, detail_metrics = QFontMetrics(name_font), QFontMetrics(detail_font)
        inner = rect.adjusted(0, s.sm, -s.xs, -s.sm)
        name = split_row_text(button.text())[0]
        p.setFont(name_font)
        p.setPen(QColor(c.text_primary if enabled else c.text_disabled))
        top = QRect(inner.left(), inner.top(), inner.width(), name_metrics.height())
        p.drawText(top, int(Qt.AlignVCenter | Qt.AlignLeft), name_metrics.elidedText(name, Qt.ElideRight, inner.width()))
        if self.detail:
            p.setFont(detail_font)
            p.setPen(QColor(c.text_secondary if enabled else c.text_disabled))
            under = QRect(inner.left(), top.bottom() + 1, inner.width(), detail_metrics.height())
            p.drawText(under, int(Qt.AlignVCenter | Qt.AlignLeft),
                       detail_metrics.elidedText(self.detail, Qt.ElideRight, inner.width()))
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
    button.setMinimumHeight(painter.height_for(button))
    button.setProperty(LIST_ROW_PROPERTY, True)
    button.update()
    return button
