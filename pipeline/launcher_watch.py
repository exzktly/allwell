"""End this process when the process that launched it is gone: the watch of every child run for tracking.

Standard library only, at import and when it runs, because ``pipeline.tracking_check`` starts it before it imports any
package, and an import that hangs is one of the things it must outlive. The step (``pipeline.tracking``) starts it too.
So the variable it reads is defined here and ``pipeline.tracking_launch`` takes it from here, never the other way round
(``tests/test_track_check.py`` holds that it imports no other module of the app).
"""

from __future__ import annotations

import logging
import os

__all__ = ["ORPHAN_EXIT_CODE", "PARENT_PID_ENV", "exit_with_launcher"]

#: Set for the step to the pid of the process that launched it (``pipeline.tracking_launch`` sets it). A launcher killed
#: outright (the OOM killer picks the largest worker) cannot stop its step, so the step watches for its parent to change
#: and ends itself. A parent watch and not ``PR_SET_PDEATHSIG``: the latter fires when the *thread* that spawned the
#: child ends, and the launcher runs inside a worker with threads; ``preexec_fn`` is also unsafe to use from a threaded
#: process.
PARENT_PID_ENV = "ALLWELL_TRACK_PARENT_PID"

def exit_with_launcher(poll_s: float = 1.0) -> bool:
    """End this process when the process that launched it is gone; ``False`` when it was not launched by one.

    ``pipeline.tracking_launch`` sets :data:`PARENT_PID_ENV` to its own pid. A launcher
    killed outright cannot stop its step, and a step left running would write files over those of a resumed run, so
    a daemon thread waits for it to go (:func:`_wait_for_launcher`) and ends the process with ``os._exit``: nothing
    is left to report to, and what it was writing is staging that the next launch removes.
    """
    import threading

    raw = os.environ.get(PARENT_PID_ENV, "")
    if not raw.isdigit() or not hasattr(os, "getppid"):
        return False
    parent = int(raw)

    def _watch() -> None:
        _wait_for_launcher(parent, poll_s)
        os._exit(ORPHAN_EXIT_CODE)

    threading.Thread(target=_watch, name="aw-exit-with-launcher", daemon=True).start()
    return True


#: Whether the launcher is watched through a Windows process handle instead of this process's parent.
_IS_WINDOWS = os.name == "nt"


def _wait_for_launcher(pid: int, poll_s: float) -> None:
    """Return once the process *pid*, which launched this one, is gone.

    POSIX re-parents an orphan, so this polls until the parent is no longer *pid*. A POSIX shell wrapper used as the
    interpreter must therefore ``exec`` Python; one that starts Python as its child is not the launcher's pid, and the
    step would end at once. Windows does not re-parent, and a virtual environment's ``python.exe`` may start the real
    interpreter as its child, so there the launcher's own process is opened and waited for by pid.
    """
    import time

    if not _IS_WINDOWS:
        while os.getppid() == pid:
            time.sleep(poll_s)
        return
    _wait_for_windows_process(pid, poll_s)


def _wait_for_windows_process(pid: int, poll_s: float) -> None:
    """:func:`_wait_for_launcher` on Windows. A launcher that cannot be looked at never ends the step: this then does
    not return, because failing to look must not end a healthy step."""
    import ctypes
    from ctypes import wintypes

    synchronize, infinite, wait_object_0, invalid_parameter = 0x00100000, 0xFFFFFFFF, 0, 87
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(synchronize, False, pid)
    if handle:
        waited = kernel32.WaitForSingleObject(handle, infinite)
        error = ctypes.get_last_error()        # before CloseHandle, which sets its own
        kernel32.CloseHandle(handle)
        if waited == wait_object_0:
            return
    else:
        error = ctypes.get_last_error()
        if error == invalid_parameter:         # there is no process with that pid: the launcher is already gone
            return
    logging.getLogger(__name__).warning(
        "Cannot watch the process that started this step (pid %d, Windows error %d): the step will not end by itself "
        "if that process is killed.", pid, error)
    _sleep_for_ever(poll_s)


def _sleep_for_ever(poll_s: float) -> None:
    import time

    while True:
        time.sleep(poll_s)


#: The exit status of a step that ended because its launcher had.
ORPHAN_EXIT_CODE = 4
