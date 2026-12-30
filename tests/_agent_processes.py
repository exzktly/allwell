"""Whether a process a test did not start itself is still running: shared by the agent server's two test files.

Standard library only, because one of the two runs in an environment without the application's packages.
"""

from __future__ import annotations

import os
import time
from pathlib import Path


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # An orphan that has ended stays listed until the container's first process collects it, which may be never.
    stat = Path(f"/proc/{pid}/stat")
    try:
        return stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except ProcessLookupError:
        # Collected between the signal above and this read: Linux fails the read of a vanished process's
        # ``stat`` with ESRCH rather than ENOENT, which reached the test as an error (seen in the fast lane).
        return False
    except FileNotFoundError:
        return not Path("/proc/self/stat").exists()


def gone(pid: int, within_s: float = 5) -> bool:
    deadline = time.monotonic() + within_s
    while alive(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True
