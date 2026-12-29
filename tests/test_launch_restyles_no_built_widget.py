"""A launch applies the application stylesheet before it builds a widget, and never again.

``QApplication.setStyleSheet`` re-polishes every widget alive in the process. Each page's rules join the
application sheet when the page's sheet module is imported (``ui.component_qss.register_pane_sheet``), and a
registration made once the application has a sheet applies the whole sheet again. ``AllWellApp`` registered the
pages' sheets only after building its window, so three late registrations each re-polished the built window —
about 3,200 widgets each time, 11 seconds of a 13-second launch. The registration now runs before the first
application (``allwell.main``) and before the build (``AllWellApp.__init__``).

This drives the real launch in a fresh process, because the bug is an *order*: in a test worker whose earlier
tests have already imported the sheet modules, every registration is already done and nothing could fail.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

_ROOT = Path(__file__).resolve().parent.parent

# Patches ``setStyleSheet`` to record how many widgets exist at each call, makes the event loop quit at once, and
# runs ``allwell.main`` as a launch does.
_PROBE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
sys.argv = ["allwell.py"]
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
real_set = QApplication.setStyleSheet
seen = []
def spy(self, sheet):
    seen.append(len(QApplication.allWidgets()))
    real_set(self, sheet)
QApplication.setStyleSheet = spy
real_exec = QApplication.exec
def quick_exec(*_args):
    QTimer.singleShot(0, QApplication.instance().quit)
    return real_exec()
QApplication.exec = staticmethod(quick_exec)
import allwell
try:
    allwell.main()
except SystemExit:
    pass
print("RESULT " + json.dumps(seen))
"""


def test_the_sheet_is_applied_once_before_any_widget_is_built(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ALLWELL_STATE_DIR=str(tmp_path / "state"),
               MPLCONFIGDIR=str(tmp_path / "mpl"))
    proc = subprocess.run([sys.executable, "-c", _PROBE, str(_ROOT)], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=180)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT ")]
    assert lines, f"the launch did not finish (exit {proc.returncode}):\n{proc.stderr[-3000:]}"
    widget_counts = json.loads(lines[-1][len("RESULT "):])
    assert widget_counts == [0], (
        "QApplication.setStyleSheet ran with widgets alive, each call re-polishing all of them "
        f"(live widgets at each call: {widget_counts})")
