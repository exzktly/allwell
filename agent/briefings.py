"""A plate's last briefing, kept in the agent's folder, so that a question about a plate need not wait for it to load.

It is given back only while the dataset's results are, file by file, what they were when it was made, by the same version of
All-Well. Anything else is no briefing: a finding that was put right since would be told as if it still stood.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from util.aw_safe import swallowed
from util.json_write import write_json_atomic
from util.state_dir import gui_state_dir
from version import __version__

_logger = logging.getLogger("allwell.agent")
FORMAT = 1
MOST_KEPT = 50


def _folder() -> Path:
    return gui_state_dir() / "briefings"


def _file(out_dir: Path) -> Path:
    return _folder() / f"{hashlib.sha256(str(Path(out_dir).resolve()).encode()).hexdigest()[:24]}.json"


def state_of(out_dir: Path) -> list:
    """What the results in *out_dir* are now: every file a briefing is made from, with its size and when it was written."""
    out_dir = Path(out_dir)
    files = [p for folder in (out_dir, out_dir / "nanowells", out_dir / "errors") if folder.is_dir()
             for p in folder.iterdir() if p.is_file()]
    return [__version__, FORMAT, sorted([str(p.relative_to(out_dir)), s.st_size, s.st_mtime_ns] for p in files for s in [p.stat()])]


def keep(out_dir: Path, state: list, briefing: dict) -> None:
    """Keep *briefing*, made from the results in *state*. A briefing that cannot be kept is given all the same."""
    try:
        _folder().mkdir(parents=True, exist_ok=True)
        write_json_atomic(_file(out_dir), {"state": state, "briefing": briefing})
        for old in sorted(_folder().glob("*.json"), key=lambda p: p.stat().st_mtime_ns)[:-MOST_KEPT]:
            old.unlink()
    except OSError:
        swallowed("a plate briefing was not kept", logger=_logger)


def kept(out_dir: Path) -> tuple[dict | None, bool]:
    """``(the briefing of the results as they are, whether there is one of other results)``."""
    try:
        held = json.loads(_file(out_dir).read_text(encoding="utf-8"))
        state, briefing = held["state"], held["briefing"]
    except FileNotFoundError:
        return None, False
    except (OSError, ValueError, KeyError, TypeError):
        return None, True
    return (briefing, False) if state == json.loads(json.dumps(state_of(out_dir))) else (None, True)
