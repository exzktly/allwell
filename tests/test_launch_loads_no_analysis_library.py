"""Launching the app imports none of the analysis libraries.

scipy and scikit-image are needed when a pipeline runs or an image is analysed, never to show the window. Imported
at launch they brought about 90 compiled extensions with them (73 from scipy, 16 from scikit-image, of 176 in all).
Each is a DLL load, which Windows Defender scans on every launch, and a launch from source on Windows took 66 s,
23 s of it before the window began to be built. Four modules the window imports — ``pipeline/background.py``,
``pipeline/io.py``, ``pipeline/stardist.py`` and ``datasets/demo_data/synthetic_compute.py`` — imported them at module
scope; they now import them inside the functions that use them.

This drives the real launch in a fresh process: in a test worker, an earlier test has usually imported scipy
already, and nothing could fail.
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

#: Top-level packages a launch must not import, each with what it is for.
NOT_AT_LAUNCH = {
    "scipy": "image filters and interpolation for the pipeline and analysis",
    "skimage": "segmentation, thresholds and morphology for the pipeline",
    "imageio": "writing PNG files from the pipeline",
}

_PROBE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
sys.argv = ["allwell.py"]
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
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
print("RESULT " + json.dumps(sorted({name.split(".")[0] for name in sys.modules})))
"""


def test_the_launch_imports_no_analysis_library(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", ALLWELL_STATE_DIR=str(tmp_path / "state"),
               MPLCONFIGDIR=str(tmp_path / "mpl"))
    proc = subprocess.run([sys.executable, "-c", _PROBE, str(_ROOT)], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=180)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT ")]
    assert lines, f"the launch did not finish (exit {proc.returncode}):\n{proc.stderr[-3000:]}"
    loaded = set(json.loads(lines[-1][len("RESULT "):]))
    assert "allwell" in loaded and "PySide6" in loaded, f"the probe did not launch the app: {sorted(loaded)}"
    found = sorted(loaded & set(NOT_AT_LAUNCH))
    assert found == [], (
        "the launch imported " + ", ".join(f"{name} ({NOT_AT_LAUNCH[name]})" for name in found)
        + "; import it inside the function that uses it")
