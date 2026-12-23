"""A real All-Well window in a process of its own, for tests of what it shares with another process.

The window is the one ``python allwell.py`` builds, offscreen, with nothing of it replaced. It takes one command per line:
``load <folder>``, ``close``. Each is answered with a line of JSON once it is done.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

from tests._repo_scan import REPO_ROOT

_SCRIPT = """
import json, os, sys, threading, traceback
from pathlib import Path
said = os.fdopen(os.dup(1), "w")
os.dup2(2, 1)
import allwell
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMessageBox
for name in ("question", "warning", "information", "critical"):      # they would wait for a person
    setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
show = allwell.AllWellApp.show
class Commands(QObject):
    came = Signal(str)
def answer(**what):
    said.write(json.dumps(what) + "\\n"); said.flush()
def shown(win):
    show(win)
    win._commands = commands = Commands()
    def do(line):
        verb, _, folder = line.strip().partition(" ")
        try:
            if verb == "load":
                win._review._load_path(Path(folder))
                win._review._ctx.persistence.flush_all()
                answer(open=str(win._review._app_state.dataset.data_dir))
            elif verb == "close":
                answer(closed=win.close())
                allwell.QApplication.instance().quit()
        except Exception:
            answer(error=traceback.format_exc())
    commands.came.connect(do)
    def read():
        for line in sys.stdin:
            commands.came.emit(line)
    threading.Thread(target=read, daemon=True).start()
    answer(ready=os.getpid())
allwell.AllWellApp.show = shown
sys.argv = ["allwell.py"]
allwell.main()
"""


class WindowProcess:
    """The window, sharing the state folder of ``tests._agent_worker.AgentProcess`` for the same *tmp_path*."""

    def __init__(self, tmp_path, name: str = "window") -> None:
        self.log, self.state = tmp_path / f"{name}-stderr.txt", tmp_path / "state"
        self.state.mkdir(exist_ok=True)
        env = dict(os.environ, ALLWELL_STATE_DIR=str(self.state), QT_QPA_PLATFORM="offscreen",
                   PYTHONPATH=str(REPO_ROOT))
        with self.log.open("w") as log:
            self.proc = subprocess.Popen([sys.executable, "-c", _SCRIPT], cwd=tmp_path, env=env, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=log, text=True)
        self.pid = self._read()["ready"]

    def _read(self) -> dict:
        line = self.proc.stdout.readline()
        assert line, f"the window ended: {self.log.read_text()[-3000:]}"
        said = json.loads(line)
        assert "error" not in said, said
        return said

    def load(self, folder) -> dict:
        return self._ask(f"load {folder}")

    def close(self) -> None:
        assert self._ask("close") == {"closed": True}
        assert self.proc.wait(60) == 0

    def _ask(self, line: str) -> dict:
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        return self._read()

    def __enter__(self) -> WindowProcess:
        return self

    def __exit__(self, *_exc) -> None:
        self.proc.kill()
        self.proc.wait(60)
        self.proc.stdin.close()
        self.proc.stdout.close()
