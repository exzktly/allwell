"""The environment and process flags a Python that is not All-Well's own is started with.

Standard library only, because ``pipeline/`` and the remote worker may import it. The app starts such a Python for
Motile Tracker (``review.features.tracking``) and for the tracking step on this computer; both must be handed an
environment with nothing in it that points at the app's own interpreter, Qt or bundled libraries.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping

__all__ = ["child_environment", "no_window_kwargs"]

#: Variables that would point a foreign Python or its Qt at All-Well's own files.
_DROPPED = frozenset({
    "PYTHONHOME", "PYTHONPATH", "PYTHONEXECUTABLE", "PYTHONNOUSERSITE", "_MEIPASS2",
    "MPLCONFIGDIR", "MPLBACKEND",           # the app sets the first in startup/mpl_bootstrap.py
    "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH", "DYLD_FALLBACK_LIBRARY_PATH",
    "TCL_LIBRARY", "TK_LIBRARY",
    "__PYVENV_LAUNCHER__",                  # a macOS venv's launcher sets it; a child Python would take it for itself
})
#: ``QT_QPA_PLATFORM`` is one of the ``QT_`` names: the test suite sets it to ``offscreen``, on which napari cannot start.
_DROPPED_PREFIXES = ("QT_", "QML", "PYSIDE", "_PYI")
#: All-Well's own settings, dropped unless the child is All-Well's own code and asks to keep them.
_OWN_PREFIX = "ALLWELL_"

#: Whether a child started from here would open a console window of its own unless told not to.
_IS_WINDOWS = os.name == "nt"


def _under(entry: str, root: str) -> bool:
    entry, root = os.path.normpath(entry), os.path.normpath(root)
    return entry == root or entry.startswith(root.rstrip(os.sep) + os.sep)


def child_environment(environ: Mapping[str, str] = os.environ,
                      meipass: str | None = getattr(sys, "_MEIPASS", None),
                      *, keep_allwell: bool = False) -> dict[str, str]:
    """A copy of *environ* fit for another Python: nothing that points it at All-Well's own interpreter or Qt.

    Which variables a frozen build actually sets was not measured; the list is every variable that would. With
    *meipass* set (a frozen app), ``LD_LIBRARY_PATH`` is restored from ``LD_LIBRARY_PATH_ORIG`` (removed when that
    does not exist) and each ``PATH`` entry that is *meipass* or under it is removed. ``PYTHONUNBUFFERED=1`` is added.
    With *keep_allwell*, names starting with ``ALLWELL_`` are kept, for a child that runs All-Well's own code.
    """
    dropped = _DROPPED_PREFIXES if keep_allwell else (*_DROPPED_PREFIXES, _OWN_PREFIX)
    env = {k: v for k, v in environ.items() if k not in _DROPPED and not k.startswith(dropped)}
    if meipass:
        if "LD_LIBRARY_PATH_ORIG" in environ:
            env["LD_LIBRARY_PATH"] = environ["LD_LIBRARY_PATH_ORIG"]
        else:
            env.pop("LD_LIBRARY_PATH", None)
        if "PATH" in env:
            env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not _under(p, meipass))
    env["PYTHONUNBUFFERED"] = "1"
    return env


def no_window_kwargs() -> dict:
    """``Popen`` keywords that keep a console child from flashing a window of its own on Windows; none elsewhere."""
    if not _IS_WINDOWS:
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
