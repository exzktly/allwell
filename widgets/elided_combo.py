"""Draw a combo box's chosen entry shortened with an ellipsis when it is wider than the field.

A ``QComboBox`` clips its current text at the edge of its field, so a combo held narrow writes "Mean Intens" for
*Mean Intensity* — a word cut short that reads as a different word, with nothing to say more is there. Qt elides a
line edit's placeholder and a header's section, but not a combo's label, and a ``QProxyStyle`` cannot add it: under
an application style sheet the combo is drawn by Qt's style-sheet style, which never consults a proxy for that
label. So each combo that can be narrower than its entries takes :func:`elide_text`, which paints the control as
its style would and then the label shortened to the field.

The whole entry is one click away — the open list writes every entry in full — so the combo needs no tooltip, and
it marks itself with the ``elidesText`` property, which the layout checks read as "shortens its text on purpose"
(``tests/_layout_checks.py``).

Qt only: no knowledge of the application.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QComboBox, QStyle, QStyleOptionComboBox, QStylePainter

#: The dynamic property a widget sets when it shortens its own text on purpose (``widgets.elided_label``).
ELIDES = "elidesText"


class _ElidingPainter(QObject):
    """Paints an editable-or-not combo's frame and arrow as its style does, then its label elided to the field."""

    def eventFilter(self, obj, event):          # noqa: N802  (Qt's name)
        if event.type() != QEvent.Paint or not isinstance(obj, QComboBox) or obj.isEditable():
            return False
        opt = QStyleOptionComboBox()
        obj.initStyleOption(opt)
        painter = QStylePainter(obj)
        try:
            painter.drawComplexControl(QStyle.CC_ComboBox, opt)
            field = obj.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, obj)
            opt.currentText = QFontMetrics(obj.font()).elidedText(opt.currentText, Qt.ElideRight, field.width())
            painter.drawControl(QStyle.CE_ComboBoxLabel, opt)
        finally:
            painter.end()
        return True


_PAINTER: _ElidingPainter | None = None


def elide_text(combo: QComboBox) -> QComboBox:
    """Make *combo* draw its chosen entry shortened with an ellipsis when it is wider than the field; returns it.

    Idempotent. An editable combo is left to its line edit, which scrolls its text rather than cutting it."""
    global _PAINTER
    if _PAINTER is None:
        _PAINTER = _ElidingPainter()
    if not combo.property(ELIDES):
        combo.installEventFilter(_PAINTER)
        combo.setProperty(ELIDES, True)
    return combo
