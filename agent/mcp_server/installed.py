"""An installed All-Well: where it is found, what it is, and the command that starts its worker.

The packaged app is a program and no Python, so its worker is that program with :data:`WORKER_FLAG` first, which
``all_well_launcher.py`` hands to ``allwell_agent.main``. An app built before that flag existed would open its window
instead, so what is about to be started is looked at first: every build carries All-Well's own source beside the program,
and one that lacks this file is too old.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

#: The launcher's word for the worker. ``tests/test_agent_frozen.py`` holds the launcher to it.
WORKER_FLAG = "--run-agent-worker"
#: The first start of an app after it was installed reads all of it from the disk, past a virus scanner or macOS's own
#: check of a new program.
HELLO_LIMIT_S = 90.0

_VERSION = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)


@dataclass(frozen=True)
class Installed:
    program: Path
    version: str
    #: The feature profile it was built with, or "" for the whole app.
    profile: str
    #: Whether it can work for an agent at all.
    has_worker: bool

    @property
    def command(self) -> list[str]:
        return [str(self.program), WORKER_FLAG]

    def __str__(self) -> str:
        return f"All-Well {self.version}{f' ({self.profile})' if self.profile else ''} at {self.program}"


def _program_in(given: Path) -> Path:
    """The program *given* means: itself, the one inside a macOS app, or the one in a folder that was unpacked."""
    for inside in ("Contents/MacOS/AllWell", "AllWell.exe", "AllWell"):
        if (given / inside).is_file():
            return given / inside
    return given


def look_at(given: str | Path) -> Installed | None:
    """The All-Well at *given*, or ``None`` when there is none there."""
    # Links are followed: what identifies the app lies beside the program and not beside a link to it.
    program = _program_in(Path(given).expanduser()).resolve()
    if not program.is_file() or not os.access(program, os.X_OK):
        return None
    folder = program.parent
    for contents in (folder / "_internal", folder.parent / "Resources", folder.parent / "Frameworks", folder):
        try:
            version = _VERSION.search((contents / "version.py").read_text(encoding="utf-8"))
        except OSError:
            continue
        if version is None:
            continue
        marker = contents / "active_profile.txt"
        return Installed(program, version[1], marker.read_text(encoding="utf-8").strip() if marker.is_file() else "",
                         (contents / "agent" / "mcp_server" / "installed.py").is_file())
    return None


def usual_places(platform: str = sys.platform, env: Mapping[str, str] = os.environ) -> list[Path]:
    """The folders an app is put in. Downloads and the Desktop are not among them: macOS asks the person before a
    program may look there, and they would not know why the question came."""
    home = Path.home()
    if platform == "darwin":
        return [Path("/Applications"), home / "Applications"]
    if platform == "win32":
        named = [env.get("LOCALAPPDATA") and Path(env["LOCALAPPDATA"]) / "Programs", env.get("ProgramFiles"),
                 env.get("ProgramFiles(x86)")]
        return [*(Path(p) for p in named if p), home]
    return [Path("/opt"), home / ".local" / "opt", home / "Applications", home]


def find(places: list[Path]) -> list[Installed]:
    """Every All-Well in *places*, the one to use first: able to work for an agent, whole before reduced, then newest."""
    found = {}
    for place in places:
        for path in _named_allwell(place):
            # Windows unpacks AllWell-1.2.3.zip into a folder of that name, with the zip's own folder inside.
            for candidate in (path, *_named_allwell(path)):
                app = look_at(candidate)
                if app is not None:
                    found[app.program] = app
    return sorted(found.values(), key=lambda a: (not a.has_worker, bool(a.profile), [-n for n in _numbers(a.version)],
                                                 str(a.program)))


def _named_allwell(folder: Path) -> list[Path]:
    try:
        return [p for p in folder.iterdir() if p.name.lower().startswith("allwell")]
    except OSError:         # not there, no folder, or not ours to read
        return []


def _numbers(version: str) -> list[int]:
    return [int(n) for n in re.findall(r"\d+", version)]
