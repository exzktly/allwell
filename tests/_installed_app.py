"""A stand-in for the packaged All-Well: a folder laid out as PyInstaller leaves it, whose program is the real launcher.

What only a built app has cannot be had here: its program is a script that hands ``all_well_launcher.py`` to this Python.
So what the launcher does with its arguments is real, and ``sys.frozen`` is not set.
"""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

from tests._repo_scan import REPO_ROOT


def installed_app(folder: Path, version: str = "9.8.7", *, contents: str = "_internal", program: str = "AllWell",
                  profile: str = "", worker: bool = True, runs: str | None = None) -> Path:
    """Make one at *folder* and answer its program. *runs* is the script's body in place of the launcher."""
    inside, exe = folder / contents, folder / program
    inside.mkdir(parents=True)
    exe.parent.mkdir(parents=True, exist_ok=True)
    (inside / "version.py").write_text(f'"""The version."""\n__version__ = "{version}"\n')
    if profile:
        (inside / "active_profile.txt").write_text(profile)
    if worker:
        (inside / "agent" / "mcp_server").mkdir(parents=True)
        (inside / "agent" / "mcp_server" / "installed.py").touch()
    launcher = shlex.join([sys.executable, str(REPO_ROOT / "all_well_launcher.py")])
    exe.write_text(f'#!/bin/sh\n{runs or f"""exec {launcher} "$@" """}\n')
    exe.chmod(0o755)
    return exe
