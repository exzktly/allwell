"""Whether the process a file names is still the one that wrote it.

A record left on disk names its writer by process id, and the system gives that number to another process once the
first has gone. So the id is recorded with when that process started, and both are compared. Used by the in-place
append's journal (``util.zip_append``) and the agent server's jobs (``agent.jobs``). Standard library only.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from util.bounded_run import run_bounded


def process_started(pid: int) -> str | None:
    """When process *pid* started, as an opaque token, or ``None`` when unknown.

    Recorded beside the pid so that a pid the system has since given to another
    process is recognised as a dead run rather than a live one.
    """
    if sys.platform.startswith("linux"):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            return None
        fields = stat.rsplit(")", 1)[-1].split()
        return f"linux:{fields[19]}" if len(fields) > 19 else None
    if os.name == "nt":  # pragma: no cover - exercised on Windows only
        return _windows_started(pid)
    # ``ps`` prints the start time in the caller's timezone and locale, so two
    # windows (or one window either side of a timezone change) read different
    # text for the same process. Fixed here, the token is the same everywhere.
    env = {"PATH": os.environ.get("PATH", "/bin:/usr/bin"), "LC_ALL": "C", "TZ": "UTC0"}
    try:
        out = run_bounded(["ps", "-o", "lstart=", "-p", str(pid)], env=env,
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return f"ps-utc:{out}" if out else None


def _windows_started(pid: int) -> str | None:  # pragma: no cover - exercised on Windows only
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, pid)       # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        times = [ctypes.c_ulonglong() for _ in range(4)]    # created, exited, kernel, user
        if not kernel32.GetProcessTimes(handle, *map(ctypes.byref, times)):
            return None
        return f"win:{times[0].value}"
    finally:
        kernel32.CloseHandle(handle)


def pid_alive(pid: int) -> bool:
    """Whether process *pid* exists on this host. Unknown → ``True`` (never undo a live run)."""
    if pid <= 0:
        return False
    if os.name == "nt":  # pragma: no cover - exercised on Windows only
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel32.GetLastError() == 5             # ERROR_ACCESS_DENIED: it exists
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259                        # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def still_running(pid: int, started: str | None) -> bool:
    """Whether process *pid* is running and is the one that started at *started* (:func:`process_started`).

    A process that has ended but was not collected by its parent keeps its number and its start time. In a container
    that can be for good, so on Linux it is told apart by its state. An unknown start time is no match: the caller asks
    whether its own process is there, and "perhaps" would read as running for ever.
    """
    if not started or not pid_alive(pid) or process_started(pid) != started:
        return False
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[-1].split()[0] != "Z"
    except OSError:
        return not Path("/proc/self/stat").exists()     # it ended just now, or this system has no /proc
