"""Catch a Qt widget being called from a thread other than the GUI thread.

Qt widgets are for the GUI thread alone, and a call from a worker usually does not fail: it reads a stale value or
corrupts something much later. ``watching_widgets()`` wraps every public method of the widget classes the export's
controls are built from, for the length of the ``with`` block, and records each call made on another thread. It sees
Python-side calls, which is every call app code makes; Qt's own C++ internals are not Python and not its subject.

Used by the tests that run a Batch Export mode on its worker (``test_batch_export_runs_off_the_gui_thread*``): a mode
that reads a combo or sets a label inside its figure code is a defect whether or not it crashed on this machine.
"""

from __future__ import annotations

import functools
import threading
from contextlib import contextmanager

#: The widget classes whose methods are watched. The base ``QWidget`` covers everything that inherits without
#: overriding; the rest are the ones that define their own accessors.
_CLASS_NAMES = ("QWidget", "QAbstractButton", "QComboBox", "QLineEdit", "QLabel", "QAbstractItemView", "QListWidget",
                "QProgressBar", "QSpinBox", "QDoubleSpinBox", "QTextEdit", "QPlainTextEdit", "QTabWidget", "QTabBar",
                "QStackedWidget", "QAbstractSlider", "QAbstractScrollArea", "QGroupBox", "QFrame", "QAbstractSpinBox")
#: Methods that are safe from any thread (or that the test machinery itself needs).
_SAFE = frozenset({"thread", "deleteLater", "metaObject", "objectName", "property", "destroyed", "staticMetaObject",
                   "sender", "receivers", "isSignalConnected", "connect", "disconnect", "emit", "blockSignals",
                   "signalsBlocked", "parent", "children", "isWidgetType", "moveToThread", "findChild", "findChildren"})


@contextmanager
def watching_widgets():
    """Yield the list of ``(class, method, thread name)`` calls made off the GUI thread inside the block."""
    from PySide6 import QtWidgets

    main = threading.main_thread()
    seen: list[tuple[str, str, str]] = []
    patched: list[tuple[type, str, object]] = []

    def make(cls_name: str, name: str, original):
        @functools.wraps(original)
        def watched(*args, **kwargs):
            if threading.current_thread() is not main:
                seen.append((cls_name, name, threading.current_thread().name))
            return original(*args, **kwargs)

        return watched

    for cls_name in _CLASS_NAMES:
        cls = getattr(QtWidgets, cls_name)
        for name, attr in list(vars(cls).items()):
            if name.startswith("_") or name in _SAFE or isinstance(attr, type):
                continue
            # A method, not a signal, a property or a constant.
            if type(attr).__name__ not in ("method_descriptor", "builtin_function_or_method", "function"):
                continue
            try:
                setattr(cls, name, make(cls_name, name, attr))
            except (TypeError, AttributeError):
                continue
            patched.append((cls, name, attr))
    try:
        yield seen
    finally:
        for cls, name, original in reversed(patched):
            setattr(cls, name, original)
