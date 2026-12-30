"""The editor's keys wherever the keyboard focus is inside the Cells view, and the order Tab walks it in (row U55).

The editor's keys are answered by the canvas (``editor_view._Canvas``: ``P`` held to peek, ``T`` and ``V`` for the color and
layout modes, the tools' letters, Enter, Esc, the digits that jump) and by the view itself (← and → step the frame). Once a person
clicked a button (*Jump*, *Copy values*, the *Auto-advance* switch, the notice's *Confirm*) the keyboard focus was on that
button, and the keys stopped working: a button takes the arrow keys to move the focus to its neighbour, and ``T``, ``V`` and
``P`` were the canvas's alone, so the frame moved 0 frames however often → was pressed (the UI review measured it).

:class:`EditorKeys` is an application event filter that answers a key pressed on any widget inside the Cells view, while the
view is on screen, the way the canvas does, before the focused widget sees it: the display keys, then the tools' keys (:meth:`EditorTools.key`), then ← and →. A key
none of those takes goes on to the focused widget as before, so Space and Enter still press a focused button, Tab still moves
the focus, and a widget that takes typed text (a line edit, a spin box, a text box) is left its keys entirely. Esc is always
taken (the tools cancel, disarm, or do nothing), so it never reaches the page around the view (row U53). A key pressed
anywhere else on the page (the view tabs, the band, the inspector) is not the view's. The canvas and the view itself are left
to their own handlers, which are the same keys, so nothing is answered twice.

**Tab order** (:func:`tab_order`) follows the window as it is laid out, not the order its widgets happened to be built in (the
tool buttons were built after the frame bar, so Tab went from the frame bar to the tools): first everything above the
editor's body in reading order (the header and the tool row), then the middle frame's canvas, then the inspector column, then
the band, the frame bar and the jumps in reading order. It is set again whenever the inspector's contents are rebuilt.
"""

from __future__ import annotations

import logging
import os

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit, QWidget,
)

_log = logging.getLogger(__name__)

#: Set to ``1`` to write one log line per key pressed in the editor's window (``key_debug_line``), for a person whose keys do
#: nothing on their machine (a remote-desktop session, say). Read when the editor is built, so set it before starting the app.
KEY_DEBUG_ENV = "ALLWELL_DEBUG_KEYS"


def key_debug_enabled() -> bool:
    """Whether :data:`KEY_DEBUG_ENV` asks for the key log."""
    return os.environ.get(KEY_DEBUG_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def key_debug_line(widget, event, tool) -> str:
    """One key press as the log records it: the widget it reached, what Qt read (code, text, modifiers, the native key) and
    the armed tool before the editor answers it."""
    mods = int(event.modifiers().value) if hasattr(event.modifiers(), "value") else int(event.modifiers())
    return (f"editor key: to={type(widget).__name__} key=0x{event.key():x} text={event.text()!r} letter={letter_of(event)!r} "
            f"modifiers=0x{mods:x} held={held_words(modifiers_of(event)) or 'none'} vk=0x{event.nativeVirtualKey():x} "
            f"scan=0x{event.nativeScanCode():x} repeat={event.isAutoRepeat()} tool={tool}")


#: The arrow keys that step the frame, and the step each makes.
STEPS = {Qt.Key_Left: -1, Qt.Key_Right: 1}

#: Modifier flags that say nothing about what the person held: the keypad flag, and the layout-group flag a keyboard layout or
#: a remote-desktop session can set on a bare letter. A letter key carrying only these is still the bare letter.
IGNORED_MODIFIERS = Qt.KeypadModifier | Qt.GroupSwitchModifier

#: Words for the modifiers a person can hold, in the order a notice names them.
MODIFIER_WORDS = ((Qt.ControlModifier, "Ctrl"), (Qt.AltModifier, "Alt"), (Qt.MetaModifier, "Meta"), (Qt.ShiftModifier, "Shift"))


def modifiers_of(event) -> Qt.KeyboardModifier:
    """The modifiers held for *event*, without :data:`IGNORED_MODIFIERS`."""
    return event.modifiers() & ~IGNORED_MODIFIERS


def letter_of(event) -> str:
    """The letter key of *event* (``"M"``), or ``""``. Read from the key code, else from the text the key typed: a remote
    session can deliver a key whose code Qt cannot name (``Key_unknown``) while its text is the letter."""
    key = event.key()
    if Qt.Key_A <= key <= Qt.Key_Z:
        return chr(key)
    text = event.text()
    return text.upper() if len(text) == 1 and text.isascii() and text.isalpha() else ""


def held_words(mods) -> str:
    """The modifiers in *mods* as a person reads them: ``"Ctrl"``, ``"Ctrl+Alt"``."""
    return "+".join(word for flag, word in MODIFIER_WORDS if mods & flag)


def takes_text(widget: QWidget) -> bool:
    """Whether *widget* is one a person types into, which keeps every key it is given."""
    if isinstance(widget, (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit)):
        return True
    return isinstance(widget, QComboBox) and widget.isEditable()


def answer(editor, event) -> bool:
    """Answer the key *event* as the editor's canvas and window would: ``True`` when one of the editor's keys took it."""
    key, mods = event.key(), modifiers_of(event)
    canvas = editor.canvas()
    if not mods and key in (canvas.PEEK, canvas.COLOUR, canvas.LAYOUT):
        if not event.isAutoRepeat():
            if key == canvas.PEEK:
                editor.set_peek(True)
            elif key == canvas.LAYOUT:
                editor.set_equal_frames(not editor.equal_frames())
            else:
                editor.set_colour_by_track(not editor.colour_by_track())
        return True
    if editor.tools().key(event):
        return True
    if not mods and key in STEPS:
        editor.step(STEPS[key])
        return True
    return key == Qt.Key_Escape                    # never on to the page around the view


class EditorKeys(QObject):
    """See the module docstring. Owned by the editor, so it leaves the application's filters when the editor goes."""

    def __init__(self, editor) -> None:
        super().__init__(editor)
        self._editor = editor
        self._ordering = False
        self._debug = key_debug_enabled()
        if self._debug:
            _log.info("editor key log on (%s=1): one line per key pressed in the Cells view", KEY_DEBUG_ENV)
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 — Qt naming
        kind = event.type()
        if kind not in (QEvent.KeyPress, QEvent.KeyRelease) or not isinstance(watched, QWidget):
            return False
        editor = self._editor
        inside = editor.isVisible() and editor.isAncestorOf(watched)
        if self._debug and kind == QEvent.KeyPress and (inside or watched is editor):
            _log.info(key_debug_line(watched, event, editor.tools().tool))
        if watched is editor or watched is editor.canvas() or not inside or takes_text(watched):
            return False
        if kind == QEvent.KeyRelease:
            if event.key() == editor.canvas().PEEK and not event.isAutoRepeat():
                editor.set_peek(False)
                return True
            return False
        return answer(editor, event)

    def order_soon(self) -> None:
        """Set the tab order once the view has laid itself out (coalesced: many calls in one turn order once)."""
        if not self._ordering:
            self._ordering = True
            QTimer.singleShot(0, self._order)

    def _order(self) -> None:
        self._ordering = False
        import shiboken6

        if shiboken6.isValid(self._editor):
            set_tab_order(self._editor)


def _focusable(widget: QWidget, window: QWidget) -> bool:
    return bool(widget.focusPolicy() & Qt.TabFocus) and widget.isVisibleTo(window) and widget.isEnabled() \
        and widget.focusProxy() is None


def tab_order(editor) -> list[QWidget]:
    """The widgets Tab visits, in order (see the module docstring): by region, then in reading order within it, a row being
    the widgets whose middles lie within the first one's height."""
    body, canvas = editor.body(), editor.canvas()
    column = editor.inspector_slot().parentWidget()
    strip = editor.strip()

    def region(widget: QWidget) -> int:
        if not body.isAncestorOf(widget):
            return 0
        if widget is canvas or strip.isAncestorOf(widget):
            return 1
        if column.isAncestorOf(widget):
            return 2
        return 3

    def box(widget: QWidget) -> tuple[int, int, int]:
        top = widget.mapTo(editor, QPoint(0, 0))
        return top.y(), top.y() + widget.height(), top.x()

    order: list[QWidget] = []
    found = [w for w in editor.findChildren(QWidget) if _focusable(w, editor)]
    for part in range(4):
        members = sorted((w for w in found if region(w) == part), key=lambda w: (box(w)[0] + box(w)[1], box(w)[2]))
        while members:
            top, bottom, _x = box(members[0])
            row = [w for w in members if top <= (box(w)[0] + box(w)[1]) / 2.0 <= bottom]
            order += sorted(row, key=lambda w: box(w)[2])
            members = [w for w in members if w not in row]
    return order


def set_tab_order(editor) -> list[QWidget]:
    """Chain the editor's focusable widgets in :func:`tab_order`'s order; returns the order."""
    order = tab_order(editor)
    for first, second in zip(order, order[1:]):
        QWidget.setTabOrder(first, second)
    return order
