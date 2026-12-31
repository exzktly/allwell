"""The ``subprocess`` keywords of the processes the agent half starts and leaves to run: the worker, a job, a run's
window, the approval window and the server an installation starts again.

A process the caller waits for is not detached, so that ending the caller ends it too; on Windows it only has its
console window hidden (``installing.quietly``), and ``check.run`` kills its child's whole tree through
``services.subprocess_kill``.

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
