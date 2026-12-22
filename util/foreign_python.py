"""The environment and process flags a Python that is not All-Well's own is started with.

Standard library only, because ``pipeline/`` and the remote worker may import it. The app starts such a Python for
Motile Tracker (``review.features.tracking``) and for the tracking step on this computer; both must be handed an
environment with nothing in it that points at the app's own interpreter, Qt or bundled libraries.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import threading
from collections.abc import Iterator, Mapping

__all__ = ["child_environment", "no_window_kwargs", "without_app_dll_folder"]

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


#: One start at a time: the DLL folder is a setting of the whole process, and a child takes it when it is started.
_DLL_FOLDER_LOCK = threading.Lock()


def _kernel32():
    import ctypes

    return ctypes.WinDLL("kernel32", use_last_error=True)


@contextlib.contextmanager
def without_app_dll_folder() -> Iterator[None]:
    """Hold around starting another Python, so that it does not load DLLs from a frozen Windows app's folder.

    PyInstaller's bootloader calls ``SetDllDirectoryW(<app folder>)`` and a child process inherits that, which
    ``PATH`` does not show. The folder is taken away for the start and put back afterwards, whatever happens. Does
    nothing unless the app is frozen and this is Windows.
    """
    folder = getattr(sys, "_MEIPASS", None)
    if not (_IS_WINDOWS and folder):
        yield
        return
    with _DLL_FOLDER_LOCK:
        kernel32 = _kernel32()
        kernel32.SetDllDirectoryW(None)
        try:
            yield
        finally:
            kernel32.SetDllDirectoryW(folder)


def no_window_kwargs() -> dict:
    """``Popen`` keywords that keep a console child from flashing a window of its own on Windows; none elsewhere."""
    if not _IS_WINDOWS:
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
