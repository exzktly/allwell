"""One reader of a field's stack for a side-views surface: off the GUI thread, once per key, with its failures remembered.

A stack is 90 MB a channel, so the surfaces that draw side views (the Playground; the Segmentation page has the same logic in its
own module) read it on a worker and keep the result for as long as the field is shown. :class:`StackReader` is that, and nothing
else: it holds **one** result, **one** read under way and **one** failure, each under a *key*, and a read is started only for a
key that is none of the three, so a redraw (which asks again, many times a second while the pointer moves) starts nothing.

**The key is every input that makes the stack different** (CLAUDE.md §7.7 #3): the member (path and stamp), the label member and
the corrections laid over it, the well, field and timepoint, the flat-field. A key that left one out would answer a question about
another picture with the last one read. The caller builds it; this class only compares it.

A read that lands for a key that is no longer wanted (the field changed while it ran) is dropped: it is neither shown nor kept.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from core.worker_bridge import run_off_thread
from review.domain import side_views as sv

_logger = logging.getLogger("review")


class StackReader:
    """The stack of the one field a surface shows, read off the GUI thread.

    ``get(key, job, on_landed)`` returns ``(stack, labels, ids)`` when the key's result is held, else the sentence that says why not
    (:data:`~review.domain.side_views.READING` while a read is under way or has just been started,
    :data:`~review.domain.side_views.UNREADABLE` when the last read of that key failed). *job* runs on the worker and returns the
    result tuple, or ``None`` when the stack does not decode; *on_landed* runs on the GUI thread once a read has ended (to redraw)."""

    def __init__(self) -> None:
        self.data: tuple | None = None          # (key, stack, labels, ids)
        self.loading: object = None
        self.failed: object = None
        self.bridges: list = []

    def clear(self) -> None:
        """Forget what is held (the dataset changed). A read under way for the old key lands, finds it is not wanted, and is dropped."""
        self.data = None
        self.loading = None
        self.failed = None

    def get(self, key, job: Callable[[], tuple | None], on_landed: Callable[[], None]) -> tuple | str:
        if self.data is not None and self.data[0] == key:
            return self.data[1], self.data[2], self.data[3]
        if self.failed == key:
            return sv.UNREADABLE
        if self.loading == key:
            return sv.READING
        self.loading = key
        bridge = None

        def landed(result=None) -> None:
            if bridge in self.bridges:
                self.bridges.remove(bridge)
            if self.loading != key:
                return                                      # another field is shown now: this one is not drawn
            self.loading = None
            if isinstance(result, tuple):
                self.data = (key, result[0], result[1], result[2])
            else:
                if isinstance(result, str):
                    _logger.warning("Side views: reading the stack failed: %s", result)
                self.failed = key                           # not read again until the field (the key) changes
            on_landed()

        bridge = run_off_thread(job, on_done=landed, on_failed=landed)
        self.bridges.append(bridge)
        return sv.READING

    def wait(self, timeout_s: float = 10.0) -> None:
        """Let the reads under way land (a read that outlives its surface reads files that are gone). For a teardown."""
        from PySide6.QtWidgets import QApplication

        end = time.monotonic() + timeout_s
        while self.bridges and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.01)
