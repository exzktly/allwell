"""A short field at least as wide as what it shows.

A short ``QLineEdit`` — a well count, a step, a field that reads *auto* until it is given a number — is given a
fixed width so a row of them lines up. Fixed, it cannot grow with its text: at a larger UI scale the converters'
48-pixel fields held 22 pixels of room for a placeholder needing 41, and *auto* read *a…* (#1385 review row F10). The
width is the larger of the one asked for and the one its widest text needs, asked of the style that paints the
field after it is polished, so the application sheet's font is the one measured.
"""

from __future__ import annotations

from PySide6.QtWidgets import QLineEdit, QStyle, QStyleOptionFrame


def width_for(edit: QLineEdit, *texts: str) -> int:
    """The width *edit* needs to show the widest of *texts* (its placeholder and text when none are given)."""
    edit.ensurePolished()
    shown = [t for t in (texts or (edit.placeholderText(), edit.text())) if t]
    if not shown:
        return 0
    opt = QStyleOptionFrame()
    edit.initStyleOption(opt)
    contents = edit.style().subElementRect(QStyle.SE_LineEditContents, opt, edit)
    margins = edit.textMargins()
    chrome = opt.rect.width() - contents.width() + margins.left() + margins.right()
    # Two pixels for the cursor a QLineEdit keeps beside its text.
    return chrome + max(edit.fontMetrics().horizontalAdvance(t) for t in shown) + 2


def fit_field_width(edit: QLineEdit, width: int) -> int:
    """Fix *edit*'s width at *width*, or at what its placeholder and text need when that is more. Returns it."""
    fitted = max(int(width), width_for(edit))
    edit.setFixedWidth(fitted)
    return fitted
