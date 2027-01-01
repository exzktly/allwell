"""The ``subprocess`` keywords of the processes the agent half starts and leaves to run: the worker, a job, a run's
window, the approval window and the server an installation starts again.

A process the caller waits for does not use these: it is not meant to outlive the caller. ``installing.quietly`` hides
the console window such a process would open on Windows. ``check.run`` starts the child it waits for in a group of its
own (``services.subprocess_kill.child_kwargs``), and so ends it itself, with everything it started, through
``services.subprocess_kill.kill_tree`` when the run is over or stopped.

Standard library only: the MCP server and its installer run before anything else is installed, and
``services.subprocess_kill``, which has the same pair, would import the whole of ``services`` with it.
"""

from __future__ import annotations

import os
import subprocess


def detached_kwargs() -> dict:
    """A group of the child's own, so that ending its starter does not end it, and no console window on Windows."""
    if os.name == "posix":
        return {"start_new_session": True}
    return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)}
