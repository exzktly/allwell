"""Shared helpers for the ``widgets`` package.

Importing this module also makes the repo root importable so ``import theme``
resolves whether a widget module is imported normally or run directly as
``__main__``.
"""

from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from ui import theme  # after the sys.path fix above
from PySide6.QtGui import QColor

__all__ = [
    "theme", "lerp_color", "with_alpha", "run_demo",
    "set_variant",
]


def set_variant(widget, variant: str) -> None:
    """Change *widget*'s ``variant`` dynamic property at runtime and force a
    QSS repolish, so a property-selector rule (``QPushButton[variant=...]``)
    picks up the new value immediately.

    Changing ``setProperty("variant", ...)`` alone does nothing visible —
    Qt's stylesheet cache only re-evaluates property selectors on an
    explicit repolish. ``review.core.plot_toggles.refresh_fov_btn_state``
    is the precedent this generalises (a QPushButton's checked-state variant
    flips live the same way); kept here rather than duplicated per call site.
    """
    widget.setProperty("variant", variant)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def lerp_color(a, b, t: float) -> QColor:
    """Linear-interpolate between two colors (any QColor-constructible input)."""
    a, b = QColor(a), QColor(b)
    t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
    return QColor(
        round(a.red()   + (b.red()   - a.red())   * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue()  + (b.blue()  - a.blue())  * t),
        round(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def with_alpha(color, alpha: float) -> QColor:
    """Return *color* with its alpha set to *alpha* (0.0–1.0)."""
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def run_demo(factory, title: str, *, size=(380, 320)) -> None:
    """Open a small standalone window hosting ``factory()`` with the v2 theme."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())
    w = factory()
    w.setWindowTitle(title)
    if size:
        w.resize(*size)
    w.show()
    app.exec()
