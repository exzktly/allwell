"""The Review pane in a window of its own (``python -m review.runtime_app``) keeps an edit made just before it is closed.

Everything a person edits there reaches the disk through a half-second timer, and the last window closing ends the event
loop the timer needs. The whole window is run here, in a process of its own, and closed in the same moment as the edit.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from tests._repo_scan import REPO_ROOT
from tests.fixtures.mini_dataset import build_mini_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

_CHILD = """
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from core.open_datasets import records_dir
from review import runtime_app
from review.core.headless_session import settle

data = sys.argv[1]
q = QApplication([])
built, loaded = [], []

class Seen(runtime_app.ReviewApp):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        built.append(self)

    def _load_path(self, path):
        super()._load_path(path)
        loaded.append(path)

runtime_app.ReviewApp = Seen

def edit_and_close():
    # A load runs the event loop itself, and would outlast the save's timer: the edit waits until it is over.
    if not loaded:
        return QTimer.singleShot(200, edit_and_close)
    app = built[0]
    settle(app._ctx)
    app._app_state.plot.line_order_rsets = ["kept"]
    app._persistence.schedule_save("line_order")
    print("records while open", len(list(records_dir().glob("*.json"))))
    app.window().close()

QTimer.singleShot(0, edit_and_close)
sys.argv = ["viewer", "--data_dir", data]
runtime_app.main()
print("records after", len(list(records_dir().glob("*.json"))))
"""


def test_an_edit_made_as_the_window_closes_is_on_the_disk(tmp_path):
    data = build_mini_dataset(tmp_path / "data")
    ran = subprocess.run(
        [sys.executable, "-c", _CHILD, str(data)], cwd=REPO_ROOT, capture_output=True, text=True, timeout=240,
        env={**os.environ, "ALLWELL_OPEN_DATASETS_DIR": str(tmp_path / "windows")})
    assert ran.returncode == 0 and "records while open 1" in ran.stdout, ran.stdout + ran.stderr
    saved = data / "persistence.json"
    assert saved.exists(), "nothing was saved"
    assert json.loads(saved.read_text())["line_order"]["rsets"] == ["kept"]
    assert "records after 0" in ran.stdout, "the closed window still counts as holding the dataset"
