"""Which dataset each running All-Well window of this person has open, for another process to ask.

A window keeps its own copy of a dataset's saved groups, plots and settings, and writes it over what the file holds. A
process that would change them, such as an agent's worker, therefore has to know that the window is there. So each window
keeps one record, ``open-datasets/<name>.json`` in the app's own folder (never in the dataset, which may be shared or
read-only): its process, when that process started, and the folders it has open.

**A crash leaves nothing that misleads.** A record counts only while the process it names is the one that wrote it
(``util.process_identity.still_running``), so what a crash leaves behind is the record of nobody. The next window
removes it.

**A window has two datasets while it changes from one to the other**: it reads the new one and still saves the old one. The
record names both until the load has ended (``review/core/load_controller.py``), and is there before anything is read.

What cannot be seen is a window on another computer or of another user, and one whose record could not be written, which
its log says. Where one home folder serves several computers their records meet here; one of another computer names no
process of this one, so it does not count, and it is not removed.

Qt-free.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import socket
from pathlib import Path

from core.safe import swallow
from util.json_write import write_json_atomic
from util.process_identity import process_started, still_running
from util.state_dir import OPEN_DATASETS_SUBDIR, gui_state_dir

_logger = logging.getLogger("allwell.open_datasets")

#: Where the windows' records are, for a process that keeps a state folder of its own (``allwell_agent.py``).
RECORDS_DIR_ENV = "ALLWELL_OPEN_DATASETS_DIR"


def records_dir() -> Path:
    named = os.environ.get(RECORDS_DIR_ENV, "").strip()
    return Path(named) if named else gui_state_dir() / OPEN_DATASETS_SUBDIR


class WindowRecord:
    """This window's own record. Only a window a person works in has one: the agent's worker and the headless report build
    the same Review pane and must not look like a window."""

    def __init__(self) -> None:
        self._started: str | None = None
        #: The files written so far that are still there: one, unless an older one could not be removed.
        self._files: list[Path] = []

    def holds(self, *folders: Path | None) -> None:
        """Record that this window has *folders* open, and no other. Never raises: a dataset opens without it."""
        named = [os.path.abspath(folder) for folder in dict.fromkeys(folders) if folder is not None]
        if not named:
            self.close()
            return
        with swallow(f"recording that this window has {', '.join(named)} open; an AI agent on this computer cannot see that "
                     "it does", level=logging.WARNING, logger=_logger):
            if self._started is None:
                self._started = process_started(os.getpid())
                if self._started is None:
                    raise OSError("this process's own start time could not be read")
                _forget_the_dead()
            # A new file each time, so no reader has open what is being replaced, which Windows would refuse.
            file = records_dir() / f"{os.getpid()}-{secrets.token_hex(4)}.json"
            write_json_atomic(file, {"pid": os.getpid(), "started": self._started, "computer": socket.gethostname(),
                                     "folders": named}, durable=False)
            self._remove_files()
            self._files.append(file)

    def close(self) -> None:
        """This window has no dataset open."""
        self._remove_files()

    def _remove_files(self) -> None:
        for file in list(self._files):
            with swallow(f"removing {file}", level=logging.WARNING, logger=_logger):
                file.unlink(missing_ok=True)
                self._files.remove(file)


def windows_with(*folders: Path) -> int:
    """How many running windows have one of *folders* open, whatever name each of them reached it by."""
    return sum(any(_same(theirs, ours) for theirs in record["folders"] for ours in folders)
               for _file, record in _records() if still_running(record["pid"], record["started"]))


def _records() -> list[tuple[Path, dict]]:
    found = []
    for file in sorted(records_dir().glob("*.json")):
        try:
            found.append((file, json.loads(file.read_text(encoding="utf-8"))))
        except FileNotFoundError:
            continue        # its window moved on just now, and its next record was written first
        except (OSError, ValueError):
            _logger.warning("The record %s of an open window could not be read.", file, exc_info=True)
    return found


def _forget_the_dead() -> None:
    for file, record in _records():
        if record["computer"] == socket.gethostname() and not still_running(record["pid"], record["started"]):
            with swallow(f"removing {file}", logger=_logger):
                file.unlink(missing_ok=True)


def _same(a: str, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        # One of them is not there, or its disk is not: only the names are left to compare.
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
