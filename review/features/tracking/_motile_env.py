"""Where the Motile Tracker launcher script is (tracker rows L9 and, later, L5).

Qt-free. The launcher itself, ``_motile_launcher.py``, is run by path with Motile Tracker's own Python and is never
imported by the app; this module only says where it is on disk.
"""

from __future__ import annotations

import sys
from pathlib import Path


def launcher_path() -> Path:
    """The launcher script, from source and in a frozen app.

    ``__file__`` of a module loaded from a frozen archive is no promise about where data files sit; ``_MEIPASS`` is
    (the rule ``startup/app_fonts.py`` and ``core/profile.py`` follow). The spec ships the whole ``review`` package
    as files, so the script is at ``<bundle root>/review/features/tracking/`` in a frozen build.
    """
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    return base / "review" / "features" / "tracking" / "_motile_launcher.py"
