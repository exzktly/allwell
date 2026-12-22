"""Cross-platform subprocess kill helper.

Sends SIGTERM to a subprocess's whole session/group, then escalates to
SIGKILL five seconds later if it's still alive. Honors the existing
contract used by ``PipelineRunner`` since v5.0.0 — extracted here so
the bootstrap-from-GUI dialog (v5.1.0) and any future runner share one
copy instead of forking the implementation.

POSIX: ``os.killpg`` against the captured pgid.
Windows: ``CTRL_BREAK_EVENT`` to the process group.

**A process this module signals must be started in a group of its own**, which
is what :func:`own_process_group_kwargs` gives ``Popen``. On Windows the
``CTRL_BREAK_EVENT`` goes to a console *process group*, and a child that was not
created with ``CREATE_NEW_PROCESS_GROUP`` leads no group: the event then reaches
every process attached to the console, the app included. The app has no
handler for it, so Windows ends it on the spot with ``STATUS_CONTROL_C_EXIT`` —
no traceback, nothing in the boot log. That is how Stop on a remote run closed
the app on Windows when launched from a terminal: both ``ssh`` spawns passed
``start_new_session`` for POSIX and nothing for Windows.
``tests/test_spawned_processes_lead_their_own_group.py`` holds the rule.

:func:`child_kwargs` and :func:`kill_tree` are the pair for a console child whose whole tree is ended at once, with
no escalation left running behind the caller: what ``services.tracking_env`` uses.

The pgid is captured **up front** before SIGTERM is sent — without that,
a 5-second escalation window could SIGKILL an unrelated process whose
PID got recycled. (Real bug we saw in v5.0.0 testing on a busy host.)
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading

from util.aw_safe import swallowed
from util.bounded_run import run_bounded
from util.foreign_python import no_window_kwargs


def own_process_group_kwargs() -> dict:
    """``Popen`` keyword arguments that start the child in a group of its own.

    A new session on POSIX, so :func:`signal_subprocess` can ``killpg`` the
    whole tree without reaching the GUI's group; ``CREATE_NEW_PROCESS_GROUP``
    on Windows, so its ``CTRL_BREAK_EVENT`` reaches this child and not every
    process on the console (see the module docstring).
    """
    if os.name == "posix":
        return {"start_new_session": True}
    return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}


def child_kwargs() -> dict:
    """``Popen`` keyword arguments for a console child that is ended with :func:`kill_tree`: a group of its own, and
    no window. On Windows both are ``creationflags``, so the two values are combined; merging the dicts loses one."""
    group, window = own_process_group_kwargs(), no_window_kwargs()
    both = {**group, **window}
    if "creationflags" in group and "creationflags" in window:
        both["creationflags"] = group["creationflags"] | window["creationflags"]
    return both


def kill_tree(proc: subprocess.Popen, *, grace_s: float = 5.0) -> None:
    """End *proc* and everything it started, and return once it has been reaped. Blocks; never raises.

    *proc* must have been started with :func:`child_kwargs`. On POSIX the group gets ``SIGTERM``, *proc* is waited for
    up to *grace_s*, and then the group is always sent ``SIGKILL``, because a grandchild can outlive its parent. A
    group that is this process's own is never signalled. On Windows ``taskkill`` ends the tree.
    """
    if os.name == "posix":
        _kill_group(proc, grace_s)
    else:
        try:
            run_bounded(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=10.0,
                        **no_window_kwargs())
        except Exception:
            swallowed("taskkill could not end the process tree")
        try:
            proc.kill()
        except Exception:
            swallowed("the process could not be killed")
    try:
        proc.wait(timeout=grace_s)
    except Exception:
        swallowed("the killed process could not be waited for")


def _kill_group(proc: subprocess.Popen, grace_s: float) -> None:
    try:
        pgid = os.getpgid(proc.pid)
    except ProcessLookupError:
        pgid = proc.pid          # reaped already; what it started is still in the group it led
    except Exception:
        swallowed("the process's group could not be read")
        pgid = None
    if pgid is not None and pgid == os.getpgrp():
        pgid = None

    def _signal(sig: int) -> None:
        try:
            if pgid is not None:
                os.killpg(pgid, sig)
            else:
                proc.send_signal(sig)
        except ProcessLookupError:
            swallowed("nothing is left to signal")
        except Exception:
            swallowed("the process could not be signalled")

    _signal(signal.SIGTERM)
    try:
        proc.wait(timeout=grace_s)
    except Exception:
        swallowed("the process did not leave within its grace period")
    _signal(signal.SIGKILL)


def signal_subprocess(proc: subprocess.Popen | None, *,
                      escalate: bool = True) -> None:
    """Terminate ``proc`` and its whole process group.

    Safe to call when ``proc`` is None or already exited — both no-op.
    Schedules a SIGKILL escalation 5 seconds later in case the
    subprocess ignores SIGTERM (rare in practice, but
    multiprocessing-spawned workers occasionally do this during
    shutdown).

    ``escalate=False`` sends the SIGTERM and stops there. That is for a
    *cooperative* stop, where the subprocess catches the signal and is expected
    to take a while winding down — a well finishing the FOV-group it is on can
    easily outlast five seconds, and the SIGKILL would destroy exactly the work
    the caller is trying to keep. The caller owns the fallback: a second,
    escalating call is still available if the process really is stuck.

    This is a **best-effort** kill and must never raise: it runs from the
    GUI's Stop handler, and an unhandled exception escaping a Qt slot
    aborts the whole application (PySide6 ≥ 6.5 calls ``qFatal``). Inputs
    can be a real ``Popen`` or a Popen-compatible remote wrapper whose
    ``poll()`` / ``pid`` may behave unexpectedly (network I/O, non-int
    pid), so every step is guarded.
    """
    try:
        if proc is None or proc.poll() is not None:
            return
    except Exception:
        # A wrapper whose poll() itself fails → nothing we can safely signal.
        return

    pgid: int | None = None
    if os.name == "posix":
        try:
            pid = proc.pid
            if isinstance(pid, int) and pid > 0:
                pgid = os.getpgid(pid)
        except Exception:
            pgid = None
        # CRITICAL: never signal our OWN process group. A subprocess that
        # wasn't started in a new session (e.g. a local rsync/ssh sub-step of an
        # incremental remote run) shares the GUI's process group, so os.killpg
        # against it would SIGTERM/SIGKILL the GUI itself — the "Stop quit the
        # whole app" bug. In that case fall back (pgid=None) to terminating just
        # the single process below.
        try:
            if pgid is not None and pgid == os.getpgrp():
                pgid = None
        except Exception:
            pgid = None

    try:
        if os.name == "posix":
            if pgid is not None:
                os.killpg(pgid, signal.SIGTERM)
            else:
                proc.terminate()
        else:
            proc.send_signal(signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined]
    except Exception:
        try:
            proc.terminate()
        except Exception:
            swallowed()  # best-effort: the process may already be gone

    def _force_kill_if_alive() -> None:
        # Re-check the live process handle, not just the cached pgid —
        # if the process exited cleanly within the 5 s window, the OS
        # may have re-used the PID for an unrelated process.
        try:
            if proc.poll() is not None:
                return
        except Exception:
            return
        try:
            if os.name == "posix" and pgid is not None:
                os.killpg(pgid, signal.SIGKILL)
            else:
                proc.kill()
        except Exception:
            swallowed()

    if not escalate:
        return
    try:
        threading.Timer(5.0, _force_kill_if_alive).start()
    except Exception:
        swallowed()

