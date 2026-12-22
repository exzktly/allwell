"""The tracking step's launcher watch and file lock, on the Windows branches, with stand-ins for ``kernel32`` and
``msvcrt``.

The platform is changed by patching ``pipeline.launcher_watch._IS_WINDOWS`` and by hiding ``fcntl``, never ``os.name``:
that is the one global ``os``, and with it patched every ``Path(...)`` raises on Linux.
"""

from __future__ import annotations

import ctypes
import errno
import logging
import os
import sys
import threading
import types
from ctypes import wintypes

import pytest

import pipeline.file_lock as file_lock
import pipeline.launcher_watch as watched
import pipeline.tracking as trk
from pipeline.tracking_launch import PARENT_PID_ENV

HANDLE = 4242


class _Kernel32:
    """``OpenProcess`` answers *handle*; ``WaitForSingleObject`` blocks until :attr:`gone` and answers *waited*."""

    def __init__(self, handle: int | None = HANDLE, waited: int = 0):
        self.calls: list[tuple] = []
        self.gone = threading.Event()
        self.waiting = threading.Event()

        def open_process(access, inherit, pid):
            self.calls.append(("open", access, inherit, pid))
            return handle

        def wait(got, milliseconds):
            self.calls.append(("wait", got, milliseconds))
            self.waiting.set()
            self.gone.wait(10)
            return waited

        def close(got):
            self.calls.append(("close", got))
            return 1

        self.OpenProcess, self.WaitForSingleObject, self.CloseHandle = open_process, wait, close


@pytest.fixture
def windows(monkeypatch):
    """The Windows branch of the watch: ``install(kernel32, error)`` plants the stand-ins."""
    def install(kernel32: _Kernel32, error: int = 0) -> list[tuple]:
        loaded: list[tuple] = []
        monkeypatch.setattr(watched, "_IS_WINDOWS", True)
        monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: loaded.append((a, k)) or kernel32, raising=False)
        monkeypatch.setattr(ctypes, "get_last_error", lambda: error, raising=False)
        return loaded
    return install


def test_on_windows_the_watch_waits_on_the_launchers_pid_not_the_parent(windows, monkeypatch):
    launcher = os.getppid() + 1
    kernel32 = _Kernel32()
    loaded = windows(kernel32)
    exits: list[int] = []
    monkeypatch.setattr(os, "_exit", exits.append)
    monkeypatch.setenv(PARENT_PID_ENV, str(launcher))
    started: list[threading.Thread] = []

    class Recorded(threading.Thread):
        def start(self):
            started.append(self)
            super().start()

    monkeypatch.setattr(threading, "Thread", Recorded)
    assert trk.exit_with_launcher(poll_s=0.01) is True
    watch, = started
    assert watch.name == "aw-exit-with-launcher" and watch.daemon
    try:
        kernel32.waiting.wait(5)
        watch.join(0.2)
        assert exits == [], "the step ended while its launcher was still there"
    finally:
        kernel32.gone.set()
        watch.join(5)          # before the stand-in for os._exit is taken away
    assert not watch.is_alive()
    assert exits == [4]
    assert kernel32.calls == [("open", 0x00100000, False, launcher), ("wait", HANDLE, 0xFFFFFFFF), ("close", HANDLE)]
    assert loaded == [(("kernel32",), {"use_last_error": True})]
    # A handle does not fit the default ``int``.
    assert kernel32.OpenProcess.restype is wintypes.HANDLE
    assert kernel32.OpenProcess.argtypes == (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    assert kernel32.WaitForSingleObject.argtypes == (wintypes.HANDLE, wintypes.DWORD)
    assert kernel32.CloseHandle.argtypes == (wintypes.HANDLE,)


@pytest.fixture
def slept(monkeypatch) -> list[float]:
    """Records the for-ever sleep instead of taking it."""
    calls: list[float] = []
    monkeypatch.setattr(watched, "_sleep_for_ever", calls.append)
    return calls


def test_a_launcher_that_cannot_be_opened_does_not_end_the_step(windows, slept, caplog):
    windows(_Kernel32(handle=None), error=5)
    with caplog.at_level(logging.WARNING):
        watched._wait_for_launcher(77, 0.25)
    assert slept == [0.25]
    assert [r.getMessage() for r in caplog.records] == [
        "Cannot watch the process that started this step (pid 77, Windows error 5): the step will not end by itself "
        "if that process is killed."]


def test_a_launcher_already_gone_ends_it(windows, slept, caplog):
    windows(_Kernel32(handle=None), error=87)
    with caplog.at_level(logging.WARNING):
        watched._wait_for_launcher(77, 0.25)
    assert slept == [] and caplog.records == []


def test_a_wait_that_fails_does_not_end_the_step(windows, slept):
    kernel32 = _Kernel32(waited=0xFFFFFFFF)          # WAIT_FAILED
    kernel32.gone.set()
    windows(kernel32, error=6)
    watched._wait_for_launcher(77, 0.25)
    assert slept == [0.25] and kernel32.calls[-1] == ("close", HANDLE)


def test_the_for_ever_sleep_does_not_return(monkeypatch):
    import time

    class Enough(Exception):
        pass

    naps: list[float] = []

    def nap(seconds):
        naps.append(seconds)
        if len(naps) == 3:
            raise Enough

    monkeypatch.setattr(time, "sleep", nap)
    with pytest.raises(Enough):
        watched._sleep_for_ever(0.25)
    assert naps == [0.25, 0.25, 0.25]


# -- the lock -----------------------------------------------------------------------------------------------------------


class _Msvcrt(types.ModuleType):
    """``locking`` raises the next of *errnos* for each ``LK_NBLCK`` call, then succeeds."""

    LK_UNLCK, LK_NBLCK = 0, 2

    def __init__(self, *errnos: int):
        super().__init__("msvcrt")
        self.errnos = list(errnos)
        self.calls: list[tuple[int, int, int]] = []          # mode, byte count, file position

    def locking(self, fd, mode, nbytes):
        self.calls.append((mode, nbytes, os.lseek(fd, 0, os.SEEK_CUR)))
        if mode == self.LK_NBLCK and self.errnos:
            code = self.errnos.pop(0)
            raise OSError(code, os.strerror(code))


@pytest.fixture
def msvcrt(monkeypatch):
    """Hides ``fcntl`` and plants the stand-in ``msvcrt``."""
    monkeypatch.setattr(file_lock, "_warned_unavailable", False)
    monkeypatch.setitem(sys.modules, "fcntl", None)

    def install(*errnos: int) -> _Msvcrt:
        fake = _Msvcrt(*errnos)
        monkeypatch.setitem(sys.modules, "msvcrt", fake)
        return fake
    return install


def _lock_file(tmp_path):
    path = tmp_path / "a folder" / "x.lock"
    path.parent.mkdir()
    path.write_bytes(b"left over")          # so that a position that was not rewound shows
    return path


@pytest.mark.parametrize("give_up", [None, lambda: False])
@pytest.mark.parametrize("code", [errno.EACCES, errno.EDEADLK])
def test_the_lock_takes_turns_through_msvcrt(tmp_path, msvcrt, give_up, code):
    fake = msvcrt(code, code)
    with file_lock.exclusive_file_lock(_lock_file(tmp_path), give_up=give_up, poll_s=0.01) as lock:
        assert lock.held
        assert fake.calls == [(fake.LK_NBLCK, 1, 0)] * 3, "held before the lock was really taken"
    assert fake.calls == [(fake.LK_NBLCK, 1, 0)] * 3 + [(fake.LK_UNLCK, 1, 0)]
    assert not lock.held and lock.handle is None


def test_a_wait_through_msvcrt_that_is_given_up_holds_nothing(tmp_path, msvcrt):
    fake = msvcrt(*[errno.EACCES] * 10)
    asked: list[int] = []
    with file_lock.exclusive_file_lock(_lock_file(tmp_path), give_up=lambda: asked.append(1) or len(asked) > 2,
                                       poll_s=0.01) as lock:
        assert not lock.held
    assert [mode for mode, _n, _at in fake.calls] == [fake.LK_NBLCK] * 2          # and no unlock


def test_another_msvcrt_error_is_a_folder_that_cannot_lock(tmp_path, msvcrt, caplog):
    fake = msvcrt(errno.EINVAL, errno.EIO)
    path = _lock_file(tmp_path)
    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            with file_lock.exclusive_file_lock(path) as lock:
                assert lock.held
    assert [mode for mode, _n, _at in fake.calls] == [fake.LK_NBLCK] * 2          # nothing to unlock
    warnings = [r for r in caplog.records if r.name == "pipeline.file_lock"]
    assert len(warnings) == 1 and "not available" in warnings[0].getMessage()


def test_with_neither_module_the_lock_does_nothing_and_says_held(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "fcntl", None)
    monkeypatch.setitem(sys.modules, "msvcrt", None)
    path = tmp_path / "x.lock"
    with file_lock.exclusive_file_lock(path) as lock:
        assert lock.held
    assert not path.exists()
