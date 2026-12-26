"""``util.frozen_io.ensure_std_streams`` rebinds nulled stdio in a frozen build.

A frozen windowed (``console=False``) PyInstaller build leaves ``sys.stdout`` /
``sys.stderr`` set to ``None`` in the pipeline / zipper subprocess even though
the parent piped fd 1 / fd 2. Without a repair every ``print`` is a silent
no-op, so the grouping/processing output the GUI parses never arrives. These
tests simulate that state (streams ``None``, descriptors live) and assert the
streams are restored onto the live descriptors.
"""

import json
import os
import subprocess
import sys

from tests._repo_scan import REPO_ROOT
from util.frozen_io import ensure_std_streams


def test_rebinds_nulled_streams_onto_live_descriptors(tmp_path):
    capture = tmp_path / "piped.txt"
    saved_out, saved_err = sys.stdout, sys.stderr
    saved_fd1, saved_fd2 = os.dup(1), os.dup(2)
    try:
        with open(capture, "wb") as f:
            # Point fd 1 / fd 2 at a real file, then null the Python streams —
            # exactly the frozen-windowed state the shim exists to repair.
            os.dup2(f.fileno(), 1)
            os.dup2(f.fileno(), 2)
            sys.stdout = None
            sys.stderr = None

            ensure_std_streams()

            assert sys.stdout is not None
            assert sys.stderr is not None
            print("hello-stdout")
            print("hello-stderr", file=sys.stderr)
            sys.stdout.flush()
            sys.stderr.flush()
    finally:
        os.dup2(saved_fd1, 1)
        os.dup2(saved_fd2, 2)
        os.close(saved_fd1)
        os.close(saved_fd2)
        sys.stdout, sys.stderr = saved_out, saved_err

    text = capture.read_text()
    assert "hello-stdout" in text
    assert "hello-stderr" in text


def test_stderr_falls_back_to_stdout_when_fd2_dead(tmp_path):
    capture = tmp_path / "merged.txt"
    saved_out, saved_err = sys.stdout, sys.stderr
    saved_fd1, saved_fd2 = os.dup(1), os.dup(2)
    try:
        with open(capture, "wb") as f:
            os.dup2(f.fileno(), 1)
            # Close fd 2 so _fd_ok(2) is False; stderr must alias stdout.
            os.close(2)
            sys.stdout = None
            sys.stderr = None

            ensure_std_streams()

            assert sys.stderr is sys.stdout is not None
            print("only-stream", file=sys.stderr)
            sys.stderr.flush()
    finally:
        os.dup2(saved_fd1, 1)
        os.dup2(saved_fd2, 2)
        os.close(saved_fd1)
        os.close(saved_fd2)
        sys.stdout, sys.stderr = saved_out, saved_err

    assert "only-stream" in capture.read_text()


def test_noop_when_streams_already_writable():
    before_out, before_err = sys.stdout, sys.stderr
    ensure_std_streams()
    # A writable stream is left untouched (identity preserved).
    assert sys.stdout is before_out
    assert sys.stderr is before_err


# ── a computer whose own encoding is not UTF-8 ───────────────────────────────

#: How a Python on Windows writes to a file or a pipe: the first arrow in a log line raised, and ended an agent's run.
WINDOWS = {"PYTHONIOENCODING": "cp1252:strict", "PYTHONUTF8": "0"}


def _on_windows_text(code: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code, *args], capture_output=True, cwd=REPO_ROOT, timeout=60,
                          stdin=subprocess.DEVNULL, env={**os.environ, **WINDOWS})


def test_the_stand_in_for_windows_fails_as_windows_did():
    done = _on_windows_text("print('a \\u2192 b')")
    assert done.returncode == 1 and b"UnicodeEncodeError" in done.stderr


def test_after_speak_utf8_this_process_and_its_children_print_any_character():
    done = _on_windows_text("from util.frozen_io import speak_utf8; speak_utf8(); import subprocess, sys\n"
                            "print('a \\u2192 b', flush=True); print('e \\u2192', file=sys.stderr)\n"
                            "subprocess.run([sys.executable, '-c', 'print(\"c \\u2192 d\")'], check=True)")
    assert done.stdout.decode("utf-8").split("\n")[:2] == ["a → b", "c → d"] and done.stderr.decode("utf-8") == "e →\n"


def test_an_agent_s_job_writes_its_log_in_utf8(tmp_path):
    """Through the real entry point. A kind it does not know is a cheap way to have it print what it was given."""
    folder = tmp_path / "state" / "jobs" / "odd-1"
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({
        "kind": "a → b", "title": "t", "instructions": {}, "lane": "local", "after": [], "reads": [], "writes": None, "created": 1.0}))
    done = subprocess.run([sys.executable, "-u", "-m", "agent.job_process", str(folder)], capture_output=True, cwd=REPO_ROOT,
                          timeout=60, env={**os.environ, **WINDOWS, "ALLWELL_STATE_DIR": str(tmp_path / "state")})
    assert "KeyError: 'a → b'" in done.stderr.decode("utf-8"), done.stderr


def test_an_agent_s_worker_can_print_any_character_beside_its_protocol():
    done = _on_windows_text("import allwell_agent as A; A.claim_streams(); print('a \\u2192 b')")
    assert done.returncode == 0 and "a → b" in done.stderr.decode("utf-8"), done.stderr
