"""The ``subprocess`` keywords every process the agent half starts is started with.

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
