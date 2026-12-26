"""The person's approval, asked in a window of All-Well's own where their client has no form to ask with.

An MCP client that supports elicitation shows the form itself. Claude Desktop, as first used with this server, did not, and
nothing that needs a yes could be started from it. The server runs on the person's computer, so it can ask there: it starts
All-Well once more with ``--ask-the-person`` (``ui/approval_window.py``), which shows the same words with *Approve* and *Cancel*
and prints which was pressed. Nothing an agent sends can answer it, so the rule is as before: only the person approves.

A client may give up on a tool call after a minute, and a person may take longer. So a call waits :data:`WAIT_S` and then says
that the window is still open; the same call later finds that window, or its answer. A yes is for the exact words and the plan
that were shown, counts once, and is forgotten after :data:`GOOD_FOR_S`.

Standard library only, like the supervisor.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import time
from dataclasses import dataclass

from agent.mcp_server.supervisor import REPO, with_conda_folders

#: What starts the window instead of the worker, after the worker's own command.
FLAG = "--ask-the-person"
#: How long one call waits for the person. With the plan that is worked out before it, under the minute some clients allow.
WAIT_S = 30.0
#: How long a yes that no call has fetched yet still counts.
GOOD_FOR_S = 900.0

YES, NO, WAITING, CANNOT = "yes", "no", "waiting", "cannot"


@dataclass
class _Window:
    task: asyncio.Task
    proc: asyncio.subprocess.Process | None = None
    answered_at: float = 0.0


class ApprovalWindows:
    def __init__(self, command: list[str]) -> None:
        self._command = [*command, FLAG]
        #: By the tool and the question.
        self._windows: dict[tuple[str, str], _Window] = {}
        #: Set once a window could not be shown, as on a computer reached without a screen.
        self.cannot = False

    async def ask(self, tool: str, about: str, text: str, yes: str) -> str:
        """Put *text* to the person, or go on waiting for it: :data:`YES`, :data:`NO`, :data:`WAITING` or :data:`CANNOT`.

        *about* names the plan the words were made of, so that a yes is not taken for another that reads the same."""
        key = tool, f"{about}\0{text}"
        window = self._windows.get(key)
        if window is not None and window.answered_at and time.monotonic() - window.answered_at > GOOD_FOR_S:
            del self._windows[key]
            window = None
        if window is None:
            for other in [k for k in self._windows if k[0] == tool]:        # the work was planned anew: the old question is void
                self._close(self._windows.pop(other))
            window = self._windows[key] = _Window(None)                     # type: ignore[arg-type]
            window.task = asyncio.create_task(self._show(window, text, yes))
        await asyncio.wait({window.task}, timeout=WAIT_S)
        if not window.task.done():
            return WAITING
        self._windows.pop(key, None)
        answer = CANNOT if window.task.cancelled() or window.task.exception() else window.task.result()
        self.cannot = answer == CANNOT
        return answer

    async def _show(self, window: _Window, text: str, yes: str) -> str:
        kwargs: dict = {"cwd": REPO}
        if os.name == "posix":
            kwargs["start_new_session"] = True
        else:
            kwargs["env"] = with_conda_folders(self._command[0])
            kwargs["creationflags"] = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                                       | getattr(subprocess, "CREATE_NO_WINDOW", 0))
        window.proc = await asyncio.create_subprocess_exec(
            *self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kwargs)
        # Its input stays open for as long as this server lives: the window closes itself when that ends.
        window.proc.stdin.write(json.dumps({"text": text, "yes": yes}).encode() + b"\n")
        with contextlib.suppress(ConnectionError):
            await window.proc.stdin.drain()
        said = (await window.proc.stdout.readline()).decode("utf-8", "replace").strip()
        window.answered_at = time.monotonic()
        with contextlib.suppress(ConnectionError):
            window.proc.stdin.close()
        await window.proc.wait()
        return said if said in (YES, NO) else CANNOT

    def _close(self, window: _Window) -> None:
        if window.proc is not None and window.proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                window.proc.kill()

    async def close(self) -> None:
        """End every window, since nobody is left to hear its answer."""
        windows, self._windows = list(self._windows.values()), {}
        for window in windows:
            self._close(window)
        await asyncio.gather(*(window.task for window in windows), return_exceptions=True)
