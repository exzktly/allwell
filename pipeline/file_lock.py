"""An exclusive lock on a file, shared by the processes of one run.

Two callers, both pool workers of the same node that must take turns:

* :mod:`pipeline.nanowell_tiles` copies a well's archive to the node's own disk one worker at a time, so the workers
  do not all read the shared filesystem at the start of their wells, which is the burst the copy is meant to avoid;
* :mod:`pipeline.tracking_launch` runs the tracking step one well at a time per output folder, because the step
  holds a model on the GPU and two of them beside each other would run it out of memory.

It is a lock between processes (``flock``), not between threads: the real callers are separate worker processes.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

__all__ = ["exclusive_file_lock"]


class exclusive_file_lock:
    """A context manager that holds an exclusive ``flock`` on the file at *path* (created if it is missing).

    With ``give_up=None`` it blocks until the lock is free. With a callable it tries without blocking every *poll_s*
    seconds and stops trying as soon as ``give_up()`` returns true, which is how a run that has been asked to suspend
    stops waiting for a turn it will not use. ``held`` says whether the lock was taken, and the body of the ``with``
    must look at it. Where ``fcntl`` is missing (not POSIX) it does nothing and reports the lock as held, since
    nothing there needs the turn-taking.

    ``fcntl`` is imported inside ``__enter__``, never at module level, so importing this module loads nothing a run
    that never takes a lock would not otherwise load.
    """

    def __init__(self, path: Path | str, *, give_up: Callable[[], bool] | None = None, poll_s: float = 0.5):
        self.path = Path(path)
        self.give_up = give_up
        self.poll_s = poll_s
        self.handle = None
        self.held = False

    def __enter__(self):
        try:
            import fcntl
        except ImportError:
            self.held = True
            return self
        self.handle = open(self.path, "a")
        if self.give_up is None:
            fcntl.flock(self.handle, fcntl.LOCK_EX)
            self.held = True
            return self
        while not self.give_up():
            try:
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                time.sleep(self.poll_s)
                continue
            self.held = True
            break
        return self

    def __exit__(self, *exc):
        if self.handle is not None:
            if self.held:
                import fcntl

                fcntl.flock(self.handle, fcntl.LOCK_UN)
            self.handle.close()
            self.handle = None
        self.held = False
