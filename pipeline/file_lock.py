"""An exclusive lock on a file, shared by the processes of one run.

Two callers, both pool workers of the same node that must take turns:

* :mod:`pipeline.nanowell_tiles` copies a well's archive to the node's own disk one worker at a time, so the workers
  do not all read the shared filesystem at the start of their wells, which is the burst the copy is meant to avoid;
* :mod:`pipeline.tracking_launch` runs the tracking step one well at a time per node, because the step holds a model
  on the GPU and two of them beside each other would run it out of memory.

It is a lock between processes (``flock``; on Windows ``msvcrt.locking`` on the file's first byte), not between
threads: the real callers are separate worker processes.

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


#: The ``errno`` values with which ``msvcrt.locking`` says another process holds the lock.
_HELD_BY_ANOTHER = frozenset({errno.EACCES, errno.EDEADLK})


def _warn_unavailable(exc: OSError, path: Path) -> None:
    """The first time in a process, warn that turns are not taken."""
    global _warned_unavailable
    if not _warned_unavailable:
        _warned_unavailable = True
        _log.warning("File locking is not available where %s is (%s): the workers on this node will not take turns "
                     "for the work that lock orders.", path, exc)


class exclusive_file_lock:
    """A context manager that holds an exclusive lock on the file at *path* (created if it is missing).

    With ``give_up=None`` it waits until the lock is free. With a callable it tries without blocking every *poll_s*
    seconds and stops trying as soon as ``give_up()`` returns true, which is how a run that has been asked to suspend
    stops waiting for a turn it will not use. ``held`` says whether the lock was taken, and the body of the ``with``
    must look at it. *on_wait*, when given, is called once, the first time the lock is found held by another, before
    waiting for it. The lock is ``flock``; where ``fcntl`` is missing (Windows) it is ``msvcrt.locking``. Where
    neither module exists, or the filesystem cannot lock (:data:`LOCKING_UNAVAILABLE` from ``flock``; from
    ``msvcrt.locking`` any error other than the two that mean the lock is taken), it does nothing and reports the lock
    as held, since nothing there can take turns.

    ``fcntl`` and ``msvcrt`` are imported inside ``__enter__``, never at module level, so importing this module loads
    nothing a run that never takes a lock would not otherwise load.
    """

    def __init__(self, path: Path | str, *, give_up: Callable[[], bool] | None = None, poll_s: float = 0.5,
                 on_wait: Callable[[], None] | None = None):
        self.path = Path(path)
        self.give_up = give_up
        self.poll_s = poll_s
        self.on_wait = on_wait
        self.handle = None
        self.held = False
        self._release: Callable[[], None] | None = None     # set when a lock was really taken

    def __enter__(self):
        try:
            import fcntl
        except ImportError:
            return self._enter_windows()
        self.handle = open(self.path, "a")
        try:
            self._acquire(fcntl)
        except OSError as exc:
            if exc.errno not in LOCKING_UNAVAILABLE:
                self._close()
                raise
            _warn_unavailable(exc, self.path)
            self.held = True
        return self

    def _enter_windows(self):
        try:
            import msvcrt
        except ImportError:
            self.held = True
            return self
        self.handle = open(self.path, "a+b")
        try:
            self._acquire_byte(msvcrt)
        except OSError as exc:
            _warn_unavailable(exc, self.path)
            self.held = True
        return self

    def _acquire(self, fcntl) -> None:
        if self.give_up is None:
            if self.on_wait is not None:
                try:
                    fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    self._say_waiting()
                    fcntl.flock(self.handle, fcntl.LOCK_EX)
            else:
                fcntl.flock(self.handle, fcntl.LOCK_EX)
            self._taken(lambda: fcntl.flock(self.handle, fcntl.LOCK_UN))
            return
        while not self.give_up():
            try:
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self._say_waiting()
                time.sleep(self.poll_s)
                continue
            self._taken(lambda: fcntl.flock(self.handle, fcntl.LOCK_UN))
            return

    def _acquire_byte(self, msvcrt) -> None:
        # Always the non-blocking call: the blocking one (``LK_LOCK``) gives up by itself after ten seconds.
        def release() -> None:
            self.handle.seek(0)
            msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)

        while self.give_up is None or not self.give_up():
            self.handle.seek(0)                        # the byte locked is the one at the file's position
            try:
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                if exc.errno not in _HELD_BY_ANOTHER:
                    raise
                self._say_waiting()
                time.sleep(self.poll_s)
                continue
            self._taken(release)
            return

    def _say_waiting(self) -> None:
        said, self.on_wait = self.on_wait, None
        if said is not None:
            said()

    def _taken(self, release: Callable[[], None]) -> None:
        self.held = True
        self._release = release

    def _close(self) -> None:
        if self.handle is not None:
            self.handle.close()
            self.handle = None

    def __exit__(self, *exc):
        if self.handle is not None and self._release is not None:
            self._release()
        self._release = None
        self._close()
        self.held = False
