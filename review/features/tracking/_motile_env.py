"""Where Motile Tracker is, whether it works, and the environment its process is started with (tracker rows L9, L5).

Qt-free. The launcher itself, ``_motile_launcher.py``, is run by path with Motile Tracker's own Python and is never
imported by the app; this module says where it is on disk, checks the interpreter that will run it, and builds the
environment that interpreter is given.

:func:`check_motile_python` starts a subprocess and may take up to its timeout: it is called off the GUI thread
(``core.worker_bridge.run_off_thread``), never from a slot.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from util.bounded_run import run_bounded

#: The Motile Tracker version the round trip was checked with; another version is allowed, with a warning.
VERIFIED_MOTILE_TRACKER = "5.0.1"

#: The QSettings key holding the chosen Python, a path; empty (or absent) when unset. There is no settings dialog.
SETTING_KEY = "tracking/motile_python"

#: The distributions whose versions are read, and the modules whose presence is looked up, in the Python that is checked.
_DISTRIBUTIONS = ("motile-tracker", "funtracks", "geff", "napari")
_MODULES = ("motile_tracker", "funtracks", "geff", "napari")

#: Run by ``<python> -c``. It prints one JSON object and imports none of the four packages: napari takes seconds to
#: import, and ``motile_tracker`` has no ``__version__`` (its ``__init__`` exports only ``StartupWidget``).
CHECK_SNIPPET = """\
import importlib.metadata as m, importlib.util as u, json
versions = {}
for name in %(distributions)r:
    try:
        versions[name] = m.version(name)
    except m.PackageNotFoundError:
        pass
found = {name: u.find_spec(name) is not None for name in %(modules)r}
print(json.dumps({"versions": versions, "found": found}))
""" % {"distributions": _DISTRIBUTIONS, "modules": _MODULES}


@dataclass(frozen=True)
class MotileCheck:
    """What :func:`check_motile_python` found: whether the button may send, the sentence the page shows, and the
    versions of the packages that were found."""

    ok: bool
    message: str
    versions: dict[str, str] = field(default_factory=dict)


def _not_installed(path: str) -> MotileCheck:
    return MotileCheck(False, f"Motile Tracker is not installed in {path}. "
                              f"Install it there with: {path} -m pip install motile-tracker")


def _read_found(stdout: str) -> dict[str, str] | None:
    """The versions the snippet printed, or ``None`` when its output is not the JSON or a package is missing."""
    try:
        data = json.loads(stdout)
        versions, found = data["versions"], data["found"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(versions, dict) or not isinstance(found, dict):
        return None
    if not all(found.get(name) is True for name in _MODULES) or "motile-tracker" not in versions:
        return None
    return {str(k): str(v) for k, v in versions.items()}


def check_motile_python(path: str, *, timeout_s: float = 60.0) -> MotileCheck:
    """Whether *path* is a Python with Motile Tracker installed; the tracker's row L5 lists each message."""
    if not path:
        return MotileCheck(False, "Motile Tracker is not set up. Choose its Python with Set Motile Tracker location…")
    if not Path(path).is_file():
        return MotileCheck(False, f"There is no file at {path}.")
    try:
        done = run_bounded([path, "-c", CHECK_SNIPPET], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout_s, env=child_environment())
    except subprocess.TimeoutExpired:
        return MotileCheck(False, f"{path} did not answer within {timeout_s:g} s.")
    except OSError:
        return _not_installed(path)         # a file that cannot be run is not a Python with the package in it
    versions = _read_found(done.stdout) if done.returncode == 0 else None
    if versions is None:
        return _not_installed(path)
    version = versions["motile-tracker"]
    if version == VERIFIED_MOTILE_TRACKER:
        return MotileCheck(True, f"Motile Tracker {version} found.", versions)
    return MotileCheck(True, f"Motile Tracker {version} found. The round trip was checked with "
                             f"{VERIFIED_MOTILE_TRACKER}; if a session fails, install that version.", versions)


# --- The child's environment ----------------------------------------------------------------------------------

#: Variables that would point a foreign Python or its Qt at All-Well's own files.
_DROPPED = frozenset({
    "PYTHONHOME", "PYTHONPATH", "PYTHONEXECUTABLE", "PYTHONNOUSERSITE", "_MEIPASS2",
    "MPLCONFIGDIR", "MPLBACKEND",           # the app sets the first in startup/mpl_bootstrap.py
    "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH", "DYLD_FALLBACK_LIBRARY_PATH",
    "TCL_LIBRARY", "TK_LIBRARY",
})
#: ``QT_QPA_PLATFORM`` is one of the ``QT_`` names: the test suite sets it to ``offscreen``, on which napari cannot start.
_DROPPED_PREFIXES = ("QT_", "QML", "PYSIDE", "_PYI", "ALLWELL_")


def _under(entry: str, root: str) -> bool:
    entry, root = os.path.normpath(entry), os.path.normpath(root)
    return entry == root or entry.startswith(root.rstrip(os.sep) + os.sep)


def child_environment(environ: Mapping[str, str] = os.environ,
                      meipass: str | None = getattr(sys, "_MEIPASS", None)) -> dict[str, str]:
    """A copy of *environ* fit for another Python: nothing that points it at All-Well's own interpreter or Qt.

    Which variables a frozen build actually sets was not measured; the list is every variable that would. With
    *meipass* set (a frozen app), ``LD_LIBRARY_PATH`` is restored from ``LD_LIBRARY_PATH_ORIG`` (removed when that
    does not exist) and each ``PATH`` entry that is *meipass* or under it is removed. ``PYTHONUNBUFFERED=1`` is added.
    """
    env = {k: v for k, v in environ.items() if k not in _DROPPED and not k.startswith(_DROPPED_PREFIXES)}
    if meipass:
        if "LD_LIBRARY_PATH_ORIG" in environ:
            env["LD_LIBRARY_PATH"] = environ["LD_LIBRARY_PATH_ORIG"]
        else:
            env.pop("LD_LIBRARY_PATH", None)
        if "PATH" in env:
            env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not _under(p, meipass))
    env["PYTHONUNBUFFERED"] = "1"
    return env


def launcher_path() -> Path:
    """The launcher script, from source and in a frozen app.

    ``__file__`` of a module loaded from a frozen archive is no promise about where data files sit; ``_MEIPASS`` is
    (the rule ``startup/app_fonts.py`` and ``core/profile.py`` follow). The spec ships the whole ``review`` package
    as files, so the script is at ``<bundle root>/review/features/tracking/`` in a frozen build.
    """
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    return base / "review" / "features" / "tracking" / "_motile_launcher.py"
