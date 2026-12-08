"""An exclusive lock on a file, shared by the processes of one run.

Two callers, both pool workers of the same node that must take turns:

* :mod:`pipeline.nanowell_tiles` copies a well's archive to the node's own disk one worker at a time, so the workers
  do not all read the shared filesystem at the start of their wells, which is the burst the copy is meant to avoid;
* :mod:`pipeline.tracking_launch` runs the tracking step one well at a time per node, because the step holds a model
  on the GPU and two of them beside each other would run it out of memory.

It is a lock between processes (``flock``), not between threads: the real callers are separate worker processes.

A filesystem that cannot lock (NFS without its lock daemon, some Lustre and FUSE mounts) answers ``flock`` with
``ENOLCK``, ``ENOSYS``, ``EOPNOTSUPP`` or ``EINVAL``. That is not a reason to stop the work the lock only orders:
the lock then reports itself held, logs one warning per process, and the workers go without taking turns.
"""

from __future__ import annotations

import errno
import logging
import time
from collections.abc import Callable
from pathlib import Path

__all__ = ["LOCKING_UNAVAILABLE", "exclusive_file_lock"]

#: The ``errno`` values with which a filesystem says it cannot lock at all.
LOCKING_UNAVAILABLE = frozenset({errno.ENOLCK, errno.ENOSYS, errno.EOPNOTSUPP, errno.EINVAL})

_log = logging.getLogger(__name__)
_warned_unavailable = False


def _locking_is_unavailable(exc: OSError, path: Path) -> bool:
    """Whether *exc* says this filesystem cannot lock; the first time in a process, warn that turns are not taken."""
    global _warned_unavailable
    if exc.errno not in LOCKING_UNAVAILABLE:
        return False
    if not _warned_unavailable:
        _warned_unavailable = True
        _log.warning("File locking is not available where %s is (%s): the workers on this node will not take turns "
                     "for the work that lock orders.", path, exc)
    return True


class exclusive_file_lock:
    """A context manager that holds an exclusive ``flock`` on the file at *path* (created if it is missing).

    With ``give_up=None`` it blocks until the lock is free. With a callable it tries without blocking every *poll_s*
    seconds and stops trying as soon as ``give_up()`` returns true, which is how a run that has been asked to suspend
    stops waiting for a turn it will not use. ``held`` says whether the lock was taken, and the body of the ``with``
    must look at it. Where ``fcntl`` is missing (not POSIX), or the filesystem cannot lock
    (:data:`LOCKING_UNAVAILABLE`), it does nothing and reports the lock as held, since nothing there can take turns.

    ``fcntl`` is imported inside ``__enter__``, never at module level, so importing this module loads nothing a run
    that never takes a lock would not otherwise load.
    """

    def __init__(self, path: Path | str, *, give_up: Callable[[], bool] | None = None, poll_s: float = 0.5):
        self.path = Path(path)
        self.give_up = give_up
        self.poll_s = poll_s
        self.handle = None
        self.held = False
        self._locked = False          # a lock was really taken, and has to be released

    def __enter__(self):
        try:
            import fcntl
        except ImportError:
            self.held = True
            return self
        self.handle = open(self.path, "a")
        try:
            self._acquire(fcntl)
        except OSError as exc:
            if not _locking_is_unavailable(exc, self.path):
                self._close()
                raise
            self.held = True
        return self

    def _acquire(self, fcntl) -> None:
        if self.give_up is None:
            fcntl.flock(self.handle, fcntl.LOCK_EX)
            self.held = self._locked = True
            return
        while not self.give_up():
            try:
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                time.sleep(self.poll_s)
                continue
            self.held = self._locked = True
            return

    def _close(self) -> None:
        if self.handle is not None:
            self.handle.close()
            self.handle = None

    def __exit__(self, *exc):
        if self.handle is not None and self._locked:
            import fcntl

            fcntl.flock(self.handle, fcntl.LOCK_UN)
        self._close()
        self.held = self._locked = False
