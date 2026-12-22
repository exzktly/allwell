"""``util.foreign_python``: the one clean environment another Python is started with, and its window flags."""

from __future__ import annotations

import subprocess
import sys
import threading

import pytest

import util.foreign_python as fp

_FROM = {"ALLWELL_TRACK_WEIGHTS": "/w", "QT_X": "1", "PYTHONHOME": "/p", "OMP_NUM_THREADS": "3"}


def test_allwell_names_are_kept_only_when_asked():
    kept = fp.child_environment(dict(_FROM), None, keep_allwell=True)
    assert kept == {"ALLWELL_TRACK_WEIGHTS": "/w", "OMP_NUM_THREADS": "3", "PYTHONUNBUFFERED": "1"}
    assert fp.child_environment(dict(_FROM), None) == {"OMP_NUM_THREADS": "3", "PYTHONUNBUFFERED": "1"}


def test_the_venv_launcher_name_is_dropped():
    for keep in (False, True):
        got = fp.child_environment({"__PYVENV_LAUNCHER__": "/venv/bin/python", "HOME": "/h"}, None, keep_allwell=keep)
        assert got == {"HOME": "/h", "PYTHONUNBUFFERED": "1"}


def test_only_windows_asks_for_no_window(monkeypatch):
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(fp, "_IS_WINDOWS", True)
    assert fp.no_window_kwargs() == {"creationflags": 0x08000000}
    monkeypatch.setattr(fp, "_IS_WINDOWS", False)
    assert fp.no_window_kwargs() == {}


# ── a frozen Windows app does not lend its DLL folder ────────────────────────

class _Kernel32:
    def __init__(self):
        self.calls: list = []

    def SetDllDirectoryW(self, folder):
        self.calls.append(("set", folder))
        return 1


@pytest.fixture
def frozen_windows(monkeypatch):
    kernel32 = _Kernel32()
    monkeypatch.setattr(fp, "_IS_WINDOWS", True)
    monkeypatch.setattr(fp.sys, "_MEIPASS", "C:\\app folder", raising=False)
    monkeypatch.setattr(fp, "_kernel32", lambda: kernel32)
    return kernel32


def test_the_folder_is_taken_away_for_the_start_and_put_back(frozen_windows):
    with fp.without_app_dll_folder():
        frozen_windows.calls.append(("start",))
    assert frozen_windows.calls == [("set", None), ("start",), ("set", "C:\\app folder")]


def test_a_start_that_raises_still_gets_the_folder_back(frozen_windows):
    with pytest.raises(OSError, match="no such file"), fp.without_app_dll_folder():
        raise OSError("no such file")
    assert frozen_windows.calls == [("set", None), ("set", "C:\\app folder")]
    with fp.without_app_dll_folder():          # and the lock was given back
        pass
    assert len(frozen_windows.calls) == 4


def test_two_threads_start_one_at_a_time(frozen_windows):
    inside, second_started = threading.Event(), threading.Event()

    def first():
        with fp.without_app_dll_folder():
            inside.set()
            second_started.wait(0.5)           # a second start would land here if nothing held it back
            frozen_windows.calls.append(("start", 1))

    def second():
        inside.wait(5.0)
        with fp.without_app_dll_folder():
            second_started.set()
            frozen_windows.calls.append(("start", 2))

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10.0)
    folder = ("set", "C:\\app folder")
    assert frozen_windows.calls == [("set", None), ("start", 1), folder, ("set", None), ("start", 2), folder]


@pytest.mark.parametrize("windows, frozen", [(False, True), (True, False), (False, False)])
def test_nothing_is_touched_unless_frozen_and_on_windows(frozen_windows, monkeypatch, windows, frozen):
    monkeypatch.setattr(fp, "_IS_WINDOWS", windows)
    if not frozen:
        monkeypatch.delattr(fp.sys, "_MEIPASS")
    with fp.without_app_dll_folder():
        pass
    assert frozen_windows.calls == []


@pytest.mark.parametrize("who", ["check", "step"])
def test_both_starts_of_the_other_python_are_inside_it(frozen_windows, monkeypatch, tmp_path, who):
    """The check and the step each start the child while the folder is away."""
    import logging
    import subprocess

    from pipeline import tracking_launch
    from services import tracking_env

    real = subprocess.Popen

    def popen(*args, **kwargs):
        frozen_windows.calls.append(("start",))
        return real(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", popen)
    # A frozen app's own code folder is looked for under the stand-in ``_MEIPASS``, which does not exist.
    argv = [sys.executable, "-c", "pass"]
    if who == "check":
        tracking_env._stream(argv, python=sys.executable, on_line=lambda _line: None, cancel=None, timeout_s=30.0)
    else:
        tracking_launch._run_step(argv, logging.getLogger("dll"))
    assert frozen_windows.calls[:3] == [("set", None), ("start",), ("set", "C:\\app folder")]
