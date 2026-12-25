"""What is left of the worker when a library crashes it, and the environment it is started with on Windows."""

from __future__ import annotations

import os
import signal
import subprocess
import sys

import pytest

from agent.mcp_server.supervisor import _with_conda_folders
from tests._repo_scan import REPO_ROOT


@pytest.mark.skipif(os.name == "nt", reason="sends a signal")
def test_a_native_crash_leaves_its_stack_in_the_client_s_log(tmp_path):
    worker = subprocess.Popen([sys.executable, str(REPO_ROOT / "allwell_agent.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env={**os.environ, "ALLWELL_STATE_DIR": str(tmp_path)})
    assert b"methods" in worker.stdout.readline()
    worker.send_signal(signal.SIGSEGV)
    _out, said = worker.communicate(timeout=60)
    assert b"Segmentation fault" in said and b"allwell_agent.py" in said


def test_a_conda_python_finds_the_libraries_of_its_environment(tmp_path):
    python = tmp_path / "python.exe"
    before = {"PATH": "/theirs", "OTHER": "1"}
    assert _with_conda_folders(str(python), before) == before
    (tmp_path / "conda-meta").mkdir()
    env = _with_conda_folders(str(python), before)
    places = env["PATH"].split(os.pathsep)
    assert places[0] == str(tmp_path) and str(tmp_path / "Library/bin") in places and places[-1] == "/theirs"
    assert (env["CONDA_PREFIX"], env["OTHER"]) == (str(tmp_path), "1") and before["PATH"] == "/theirs"
