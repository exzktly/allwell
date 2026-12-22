"""``services.tracking_env``'s children: the download and self-test, and ending a whole tree of processes.

The interpreters here are the stand-ins of ``tests/_track_env_stub.py``: nothing is downloaded, installed or linked,
and no self-test marker is written anywhere.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time

import pytest

import services.subprocess_kill as sk
import services.tracking_env as te
from services.tracking_env import Problem, SetupResult
from tests._track_env_stub import alive, calls, end_all, gone, make_python, pids

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in interpreter is a shell script")


@pytest.fixture(autouse=True)
def _leaves_nothing_running(tmp_path):
    yield
    end_all(tmp_path)
    assert [t for t in threading.enumerate() if t.name == "tracking-env-output"] == []


@pytest.fixture(autouse=True)
def _not_a_mac(monkeypatch):
    monkeypatch.setattr(te, "_IS_MACOS", False)


def _when_printed(word: str):
    """``(cancel, on_line)``: the event is set as soon as *word* has been printed."""
    cancel = threading.Event()

    def _on_line(line: str) -> None:
        if line == word:
            cancel.set()

    return cancel, _on_line


def _run(path: str, *, on_line=None, cancel=None, **timeouts) -> tuple[SetupResult, list, list]:
    stages: list[str] = []
    lines: list[str] = []
    threads = set()

    def _line(line: str) -> None:
        lines.append(line)
        threads.add(threading.get_ident())
        if on_line:
            on_line(line)

    result = te.download_and_test(path, on_stage=stages.append, on_line=_line,
                                  cancel=cancel or threading.Event(), **timeouts)
    assert threads <= {threading.get_ident()}                  # callbacks run on the calling thread
    return result, stages, lines


# ── Download, test, check ────────────────────────────────────────────────────

def test_a_good_setup_runs_the_three_stages_and_reports_the_check(tmp_path):
    path = make_python(tmp_path / "an env", fetch={"print": ["weights folder: /w"]},
                       selftest={"print": ["self-test greedy: ok", "self-test ilp: ok", "self-test volume: ok"]})
    result, stages, lines = _run(path)
    assert stages == ["download", "test", "check"]
    assert result.problem is None and result.status.ok and result.status.path == path
    assert lines[:2] == ["weights folder: /w", "self-test greedy: ok"]
    seen = calls(tmp_path / "an env")
    assert [c["args"][-1] for c in seen[:2]] == ["--fetch_weights", "--self_test"]
    assert seen[0]["args"] == ["-m", "pipeline.tracking", "--fetch_weights"]
    assert seen[0]["env"]["TQDM_MININTERVAL"] == "1"
    assert "TQDM_MININTERVAL" not in seen[1]["env"]


def test_a_failed_download_never_starts_the_test(tmp_path):
    path = make_python(tmp_path / "env", fetch={"print": ["trying"], "stderr": "URLError: no route.", "code": 1})
    result, stages, _lines = _run(path)
    assert result == SetupResult(Problem("download_failed", {"reason": "URLError: no route."}))
    assert stages == ["download"]
    assert [c["step"] for c in calls(tmp_path / "env")] == ["fetch"]
    assert te.fact(result.problem) == "The models could not be downloaded: URLError: no route."


def test_a_download_that_takes_too_long_says_so(tmp_path):
    path = make_python(tmp_path / "env", fetch={"sleep": 30})
    result, stages, _lines = _run(path, download_timeout_s=1.0)
    assert result == SetupResult(Problem("download_failed", {"reason": "no answer in time"}))
    assert stages == ["download"]


@pytest.mark.parametrize("printed, mode, reason", [
    (["self-test greedy: ok", "self-test ilp: ModuleNotFoundError: motile", "self-test volume: wrong pairing: []"],
     "Optimised (ILP)", "ModuleNotFoundError: motile"),
    (["self-test greedy: wrong pairing: [(0, 1)]"], "Greedy", "wrong pairing: [(0, 1)]"),
    (["self-test greedy: ok", "self-test ilp: ok", "self-test volume: RuntimeError: x"], "whole volume",
     "RuntimeError: x"),
    (["Traceback (most recent call last):", "ImportError: torch"], "the test itself", "ImportError: torch"),
    (["self-test greedy: ok", "PermissionError: the marker"], "the test itself", "PermissionError: the marker"),
    ([], "the test itself", "exit code 1"),
])
def test_a_failed_self_test_names_the_mode(tmp_path, printed, mode, reason):
    path = make_python(tmp_path / "env", selftest={"print": printed, "code": 1})
    result, stages, _lines = _run(path)
    assert result == SetupResult(Problem("selftest_failed", {"mode": mode, "reason": reason}))
    assert stages == ["download", "test"]


def test_a_test_that_takes_too_long_says_the_minutes(tmp_path):
    path = make_python(tmp_path / "env", selftest={"sleep": 30})
    result, _stages, _lines = _run(path, test_timeout_s=1.2)
    assert result == SetupResult(Problem("test_timeout", {"minutes": "0.02"}))
    assert te._FACTS["test_timeout"].format(minutes=f"{600.0 / 60:g}") == "The test did not finish within 10 minutes."


@pytest.mark.parametrize("step, stages_seen", [("fetch", ["download"]), ("selftest", ["download", "test"]),
                                               ("who", ["download", "test", "check"])])
def test_cancel_at_any_stage_ends_it(tmp_path, step, stages_seen):
    path = make_python(tmp_path / "env", **{step: {"print": ["ready to be cancelled"], "sleep": 30}})
    cancel, on_line = _when_printed("ready to be cancelled")
    if step == "who":                        # the check's lines are not handed out, so a timer presses Cancel
        timer = threading.Timer(1.5, cancel.set)
        timer.start()
    began = time.monotonic()
    result, stages, _lines = _run(path, on_line=on_line, cancel=cancel)
    if step == "who":
        timer.join()
    assert result == SetupResult(Problem("cancelled"))
    assert stages == stages_seen
    assert time.monotonic() - began < 15.0


def test_a_python_that_is_not_there_is_a_failed_download(tmp_path):
    result, stages, _lines = _run(str(tmp_path / "gone" / "python"))
    assert result == SetupResult(Problem("download_failed", {"reason": "No such file or directory"}))
    assert stages == ["download"]


def test_a_python_removed_before_the_test_fails_the_test(tmp_path):
    path = make_python(tmp_path / "env", fetch={"print": ["fetched"]})
    result, _stages, _lines = _run(path, on_line=lambda line: os.path.exists(path) and os.remove(path))
    assert result == SetupResult(Problem("selftest_failed",
                                         {"mode": "the test itself", "reason": "No such file or directory"}))


# ── Ending the tree ──────────────────────────────────────────────────────────

def _stream(path: str, *, on_line=lambda line: None, cancel=None, timeout_s=30.0):
    return te._stream([path, "-m", "pipeline.tracking", "--fetch_weights"], python=path, on_line=on_line,
                      cancel=cancel, timeout_s=timeout_s)


@pytest.mark.parametrize("grandchild", [True, "stubborn"])
def test_cancel_ends_the_whole_tree(tmp_path, grandchild):
    path = make_python(tmp_path / "env", fetch={"grandchild": grandchild, "sleep": 60})
    cancel, on_line = _when_printed("started")
    code, why, lines = _stream(path, on_line=on_line, cancel=cancel)
    assert (code, why) == (None, "cancelled") and "started" in lines
    started = pids(tmp_path / "env")
    assert len(started) == 2
    assert [gone(pid) for pid in started] == [True, True]


def test_cancel_works_while_the_child_is_silent(tmp_path):
    path = make_python(tmp_path / "env", fetch={"sleep": 20})
    cancel = threading.Event()
    timer = threading.Timer(0.5, cancel.set)
    timer.start()
    began = time.monotonic()
    code, why, lines = _stream(path, cancel=cancel)
    timer.join()
    assert (code, why, lines) == (None, "cancelled", [])
    assert time.monotonic() - began < 8.0


def test_a_child_that_leaves_something_holding_its_output_does_not_hang_the_caller(tmp_path):
    path = make_python(tmp_path / "env", fetch={"grandchild": True, "code": 7})
    began = time.monotonic()
    code, why, lines = _stream(path)
    assert (code, why, lines) == (7, "", ["started"])
    assert time.monotonic() - began < 15.0
    assert [gone(pid) for pid in pids(tmp_path / "env")] == [True, True]


def test_cancel_after_the_child_has_gone_still_ends_what_it_left(tmp_path):
    path = make_python(tmp_path / "env", fetch={"grandchild": True})
    cancel = threading.Event()
    timer = threading.Timer(1.0, cancel.set)          # the child is gone and its output is still held open
    timer.start()
    code, why, _lines = _stream(path, cancel=cancel)
    timer.join()
    assert why == "cancelled"
    assert [gone(pid) for pid in pids(tmp_path / "env")] == [True, True]


def test_only_the_last_twenty_lines_are_returned(tmp_path):
    path = make_python(tmp_path / "env", fetch={"print": [f"line {i}" for i in range(30)]})
    handed: list[str] = []
    code, why, lines = _stream(path, on_line=handed.append)
    assert (code, why) == (0, "")
    assert handed == [f"line {i}" for i in range(30)] and lines == handed[-20:]


def test_a_callback_that_raises_ends_the_child(tmp_path):
    path = make_python(tmp_path / "env", fetch={"print": ["one"], "sleep": 30})

    def _raise(line: str) -> None:
        raise KeyError(line)

    with pytest.raises(KeyError):
        _stream(path, on_line=_raise)
    assert [gone(pid) for pid in pids(tmp_path / "env")] == [True]


def test_a_child_that_ignores_sigterm_is_killed(tmp_path):
    proc = subprocess.Popen([sys.executable, "-S", "-c",
                             "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(flush=True); "
                             "time.sleep(60)"], stdout=subprocess.PIPE, **sk.child_kwargs())
    try:
        proc.stdout.readline()
        sk.kill_tree(proc, grace_s=0.3)
        assert proc.returncode == -signal.SIGKILL
    finally:
        proc.stdout.close()
        if alive(proc.pid):
            proc.kill()
        proc.wait()


def test_this_process_s_own_group_is_never_signalled(monkeypatch):
    monkeypatch.setattr(sk.os, "killpg", lambda *a: pytest.fail(f"killpg{a}"))
    proc = subprocess.Popen([sys.executable, "-S", "-c", "import time; time.sleep(60)"])    # in this group
    try:
        sk.kill_tree(proc, grace_s=2.0)
        assert proc.returncode == -signal.SIGTERM
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_windows_uses_taskkill_on_the_whole_tree(monkeypatch):
    done: list = []

    class _Proc:
        pid = 4242

        def kill(self):
            done.append("kill")
            raise OSError("already gone")

        def wait(self, timeout=None):
            done.append(("wait", timeout))

    def _run(cmd, **kw):
        done.append((cmd, kw["timeout"]))
        raise OSError("no taskkill")

    monkeypatch.setattr(sk, "run_bounded", _run)
    with monkeypatch.context() as m:
        m.setattr(sk.os, "name", "nt")
        sk.kill_tree(_Proc(), grace_s=1.0)
    assert done == [(["taskkill", "/PID", "4242", "/T", "/F"], 10.0), "kill", ("wait", 1.0)]


def test_both_windows_flags_are_set(monkeypatch):
    import util.foreign_python as fp

    monkeypatch.setattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(fp, "_IS_WINDOWS", True)
    with monkeypatch.context() as m:
        m.setattr(sk.os, "name", "nt")
        flags = sk.child_kwargs()
    assert flags == {"creationflags": 0x08000200}
    monkeypatch.setattr(fp, "_IS_WINDOWS", False)
    assert sk.child_kwargs() == {"start_new_session": True}
