"""Toast — a small, auto-dismissing floating notification.

A frameless top-level popup (status dot + message) that fades in near the
bottom-right of a parent window, lingers, then fades out. Token-styled with a
soft drop shadow.

The toast is a window of its own, so nothing lays it out with its host: it is
never wider than the host (a message too long for it wraps), and it places
itself again whenever the host or the host's window is resized or moved while
it shows — entering phone layout shrinks the window under a toast shown at the
desk, which otherwise stayed where the desk window's corner had been, past the
phone window's right edge.

Usage
-----
::

    Toast.show_message(parent_window, "Saved", kind="success")
    Toast.show_message(parent_window, "Export failed", kind="danger", msec=6000)

A toast may offer one action (``action=("Undo", callback)``): a text button after the message that runs the callback
and dismisses the toast. The toast stays its whole time while the pointer is over it is not promised — it is a
moment's offer of the way back, and the way back the action offers must also be on the page.

Lower-level: construct a ``Toast(parent, text, kind)`` and call ``popup()``.
"""

from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import (
    QEasingCurve, QEvent, QPointF, QPropertyAnimation, QTimer, Qt,
)
from collections.abc import Callable

from PySide6.QtWidgets import (
    QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QPushButton, QWidget,
)

from ui import theme
from widgets._support import with_alpha
from widgets.status_dot import StatusDot


_QWIDGETSIZE_MAX = 16_777_215  # Qt's QWIDGETSIZE_MAX


class Toast(QWidget):
    def __init__(self, parent: QWidget | None, text: str, *,
                 kind: str = "success", msec: int = 4000,
                 action: tuple[str, Callable[[], None]] | None = None) -> None:
        super().__init__(parent, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setObjectName("Toast")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self._host = parent
        self._msec = max(800, int(msec))

        card = QWidget(self)
        card.setObjectName("ToastCard")
        card.setAttribute(Qt.WA_StyledBackground, True)
        m = theme.Spacing.md
        outer = QHBoxLayout(self)
        outer.setContentsMargins(theme.Spacing.lg, theme.Spacing.lg,
                                 theme.Spacing.lg, theme.Spacing.lg)  # room for the shadow
        outer.addWidget(card)

        row = QHBoxLayout(card)
        row.setContentsMargins(m, theme.Spacing.sm, m + theme.Spacing.xs, theme.Spacing.sm)
        row.setSpacing(theme.Spacing.sm)
        self._dot = StatusDot(kind, diameter=max(8, round(self.fontMetrics().height() * 0.5)))
        self._label = QLabel(text, card)
        self._label.setObjectName("ToastLabel")
        row.addWidget(self._dot)
        row.addWidget(self._label)
        #: The one action the toast offers, if any: a text button after the message.
        self.action_button: QPushButton | None = None
        if action is not None:
            text, run = action
            self.action_button = QPushButton(text, card)
            self.action_button.setObjectName("ToastAction")
            self.action_button.setFlat(True)
            self.action_button.setCursor(Qt.PointingHandCursor)
            self.action_button.clicked.connect(lambda _=False: self._act(run))
            row.addWidget(self.action_button)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(theme.Spacing.md)
        shadow.setOffset(0, 4)
        shadow.setColor(with_alpha(theme.Colors.ink_dark, 0.35))
        card.setGraphicsEffect(shadow)

        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setEasingCurve(QEasingCurve.InOutCubic)
        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self._fade_out)

    # ── public ───────────────────────────────────────────────────────────
    def popup(self) -> None:
        self._fit()
        self._place()
        if self._host is not None:
            # Follow the host while showing: its own resizes, and its window's moves.
            self._host.installEventFilter(self)
            if self._host.window() is not self._host:
                self._host.window().installEventFilter(self)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self._fade.stop()
        self._fade.setDuration(140)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._dismiss_timer.start(self._msec)

    def hold_opaque(self) -> None:
        """Skip the fade-in and show at full opacity at once — for a toast raised just before the UI thread blocks, when
        no animation frame will run."""
        self._fade.stop()
        self.setWindowOpacity(1.0)

    @classmethod
    def show_message(cls, parent: QWidget | None, text: str, *,
                     kind: str = "success", msec: int = 4000,
                     action: tuple[str, Callable[[], None]] | None = None) -> Toast:
        # A top-level toast is styled by the application sheet like any other widget: no sheet of its own.
        t = cls(parent, text, kind=kind, msec=msec, action=action)
        t.popup()
        return t

    def resizeEvent(self, event) -> None:
        # Whatever sizes it — its layout on show included — the toast is placed for the size it has.
        super().resizeEvent(event)
        if self.isVisible():
            self._place()

    def eventFilter(self, watched, event) -> bool:
        # A show too: a toast raised while its host was hidden was fitted to the screen, and the host's resizes and
        # moves before it appeared reached nobody, so its first show is the toast's only chance to fit it.
        if event.type() in (QEvent.Resize, QEvent.Move, QEvent.Show) and self.isVisible():
            self._fit()
            self._place()
        return False

    # ── internals ────────────────────────────────────────────────────────
    def _room(self) -> int:
        """The widest the toast may be: its host's width (the screen's, with no visible host), less a margin."""
        if self._host is not None and self._host.isVisible():
            width = self._host.width()
        else:
            from PySide6.QtGui import QGuiApplication
            width = QGuiApplication.primaryScreen().availableGeometry().width()
        return max(1, width - 2 * theme.Spacing.lg)

    def _fit(self) -> None:
        """Size to the message on one line, or wrap it to the host's width when one line is wider than that.

        From the layout's own hint rather than ``adjustSize``, which caps a window at two thirds of the screen:
        on the test's 800px offscreen screen a 671px toast was sized 533px wide, placed for that width, and
        then widened by its layout on show — past the host's right edge by the difference."""
        room = self._room()
        self._label.setWordWrap(False)
        self.setMinimumWidth(0)
        self.setMaximumWidth(_QWIDGETSIZE_MAX)
        self.layout().invalidate()
        hint = self.sizeHint()
        # The window's own hint can be a stale one from an earlier fit (a toast raised over a hidden host, fitted to
        # the screen and then to the host once it shows, read 396px for a 1004px line), so the one-line width is
        # measured from the label, which knows its text, plus the layout's margins around it.
        margins = self.layout().contentsMargins()
        one_line = self._label.sizeHint().width() + margins.left() + margins.right()
        if max(hint.width(), one_line) <= room:
            self.resize(max(hint.width(), one_line), hint.height())
            return
        self._label.setWordWrap(True)
        self.setFixedWidth(room)
        self.layout().invalidate()                   # the label's height-for-width changed with its wrap
        self.resize(room, max(self.layout().heightForWidth(room), self.minimumSizeHint().height()))

    def _place(self) -> None:
        margin = theme.Spacing.lg
        if self._host is not None and self._host.isVisible():
            geo = self._host.geometry()
            bottom_right = self._host.mapToGlobal(
                QPointF(geo.width(), geo.height()).toPoint()
            )
            x = max(bottom_right.x() - self.width() - margin,
                    self._host.mapToGlobal(QPointF(0, 0).toPoint()).x() + margin)
            y = bottom_right.y() - self.height() - margin
        else:
            from PySide6.QtGui import QGuiApplication
            scr = QGuiApplication.primaryScreen().availableGeometry()
            x = scr.right() - self.width() - margin
            y = scr.bottom() - self.height() - margin
        self.move(int(x), int(y))

    def _fade_out(self) -> None:
        self._fade.stop()
        self._fade.setDuration(220)
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        # Connect via UniqueConnection so re-invocations don't accumulate
        # duplicate close-on-finished slots, and no disconnect is needed
        # (which would emit a non-fatal RuntimeWarning on first call when
        # nothing is connected yet).
        try:
            self._fade.finished.connect(self.close, Qt.UniqueConnection)
        except (RuntimeError, TypeError):
            # Already connected — Qt raises on duplicate UniqueConnection.
            pass
        self._fade.start()

    def _act(self, run: Callable[[], None]) -> None:
        """The action pressed: dismiss the toast (once — a second press finds nothing to do) and run it."""
        if self.action_button is not None:
            self.action_button.setEnabled(False)
        self._dismiss_timer.stop()
        self._fade_out()
        run()

    def mousePressEvent(self, _event) -> None:
        self._dismiss_timer.stop()
        self._fade_out()



# ── standalone visual test ──────────────────────────────────────────────────
if __name__ == "__main__":
    from PySide6.QtWidgets import (
        QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget as _QW,
    )

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())

    host = _QW()
    host.setWindowTitle("Toast — demo")
    pad = theme.Spacing.lg
    lay = QVBoxLayout(host)
    lay.setContentsMargins(pad, pad, pad, pad)
    lay.setSpacing(theme.Spacing.md)
    title = QLabel("Toast")
    title.setProperty("textRole", "pageTitle")
    lay.addWidget(title)
    row = QHBoxLayout()
    b_ok = QPushButton("Success")
    b_ok.setProperty("variant", "primary")
    b_warn = QPushButton("Warning")
    b_err = QPushButton("Error")
    b_err.setProperty("variant", "destructive")
    row.addWidget(b_ok)
    row.addWidget(b_warn)
    row.addWidget(b_err)
    row.addStretch(1)
    lay.addLayout(row)
    lay.addStretch(1)

    b_ok.clicked.connect(lambda: Toast.show_message(host, "Saved layout.awd", kind="success"))
    b_warn.clicked.connect(lambda: Toast.show_message(host, "Some wells had no data", kind="warn", msec=5000))
    b_err.clicked.connect(lambda: Toast.show_message(host, "Export failed: disk full", kind="danger", msec=6000))

    host.resize(480, 280)
    host.show()
    _sys.exit(app.exec())


def qss() -> str:
    c, t, r = theme.Colors, theme.Typography, theme.Radii
    return f"""
    #Toast {{ background: transparent; }}
    #ToastCard {{
        background-color: {c.card};
        border: 1px solid {c.button_edge};
        border-radius: {r.lg}px;
    }}
    QPushButton#ToastAction {{
        color: {c.accent_text};
        font-size: {t.body_size}px;
        font-weight: 600;
        background: transparent;
        border: none;
        padding: 0 {theme.Spacing.xs}px;
    }}
    QLabel#ToastLabel {{
        color: {c.text_primary};
        font-size: {t.body_size}px;
        background: transparent;
    }}
    """
