"""A question to the person in the system's own message box, for when All-Well's packages, Qt among them, are not there yet.

Speaks as ``ui/approval_window.py`` does: one JSON line in, ``yes`` or ``no`` out, and it goes when its input closes. It answers nothing
where the system has no box, which :class:`agent.mcp_server.approval_windows.ApprovalWindows` takes as "cannot"."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading

TITLE = "All-Well: approve this?"
_MAC = ('on run argv\nactivate\ndisplay dialog (item 1 of argv) with title (item 2 of argv) buttons {"Cancel", "Approve"} '
        'default button "Cancel" cancel button "Cancel"\nend run')


def ask(text: str, yes: str) -> bool | None:
    """Whether the person agreed, or ``None`` where they cannot be asked."""
    if sys.platform == "win32":
        import ctypes

        # Yes or No with No as the default, a question mark, in front of the other windows.
        box = ctypes.windll.user32.MessageBoxW(None, f"{text}\n\n{yes}?", TITLE, 0x4 | 0x20 | 0x100 | 0x10000 | 0x40000)
        return None if box == 0 else box == 6
    if sys.platform == "darwin":
        done = subprocess.run(["osascript", "-e", _MAC, text, TITLE], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL)
        return True if done.returncode == 0 else False if "-128" in done.stderr else None        # -128: they pressed Cancel
    return None


def main() -> int:
    asked = json.loads(sys.stdin.readline())
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
    said = ask(asked["text"], asked["yes"])
    if said is not None:
        print("yes" if said else "no", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
