"""An item view's rows as two-line list rows: the item's text, then a detail line in small secondary text beneath.

The design's list row for an item with a second fact worth reading at a glance — a remote server's name and its
address, a staged folder's project and its kind, size and expiry. Set on a ``QListView`` / ``QListWidget`` for every
row, or on one column of a tree (``setItemDelegateForColumn``) whose other columns are hidden on a phone. The detail is
the item's data under :data:`DETAIL_ROLE`; a row without one is drawn on one line.

The detail's font is the help-text role's, read from a label styled by the application sheet
(``ui.text_roles.help_text``), so the delegate sets no font of its own (``tests/test_text_has_a_role.py``).
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ui import theme

#: The item data role the detail line is read from.
DETAIL_ROLE = Qt.UserRole + 41


def _help_font() -> QFont:
    """The help-text role's font as the application sheet draws it."""
    from ui import text_roles

    label = text_roles.help_text("")
    label.ensurePolished()
    font = QFont(label.font())
    label.deleteLater()
    return font


class TwoLineDelegate(QStyledItemDelegate):
    """Paints each row's text on its first line and :data:`DETAIL_ROLE` beneath it, both cut short with an ellipsis
    rather than wrapped; the row's hover and selection fill are the view's own."""

    _detail_font: QFont | None = None

    def _fonts(self, option: QStyleOptionViewItem) -> tuple[QFont, QFont]:
        if self._detail_font is None:
            self._detail_font = _help_font()             # read once: a label per paint would be built for every row
        return QFont(option.font), self._detail_font

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 — Qt naming
        hint = super().sizeHint(option, index)
        detail = index.data(DETAIL_ROLE)
        if not detail:
            return hint
        name_font, detail_font = self._fonts(option)
        pad = theme.Spacing.sm
        height = QFontMetrics(name_font).height() + QFontMetrics(detail_font).height() + 2 * pad + theme.Spacing.xs
        return QSize(hint.width(), max(hint.height(), height))

    def paint(self, painter, option, index) -> None:
        detail = index.data(DETAIL_ROLE)
        if not detail:
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text, opt.text = opt.text, ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)      # the fill, hover and selection
        name_font, detail_font = self._fonts(option)
        pad = theme.Spacing.sm
        rect = opt.rect.adjusted(pad, pad, -pad, -pad)
        name_h = QFontMetrics(name_font).height()
        enabled = bool(opt.state & QStyle.State_Enabled)
        painter.save()
        painter.setFont(name_font)
        painter.setPen(QColor(theme.Colors.text_primary if enabled else theme.Colors.text_disabled))
        painter.drawText(QRect(rect.left(), rect.top(), rect.width(), name_h), int(Qt.AlignLeft | Qt.AlignVCenter),
                         painter.fontMetrics().elidedText(text, Qt.ElideRight, rect.width()))
        painter.setFont(detail_font)
        painter.setPen(QColor(theme.Colors.text_secondary if enabled else theme.Colors.text_disabled))
        top = rect.top() + name_h + theme.Spacing.xs
        painter.drawText(QRect(rect.left(), top, rect.width(), rect.bottom() - top + 1),
                         int(Qt.AlignLeft | Qt.AlignTop),
                         painter.fontMetrics().elidedText(str(detail), Qt.ElideRight, rect.width()))
        painter.restore()
