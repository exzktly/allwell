"""The one reader of a field's planes for a side-views surface: off the GUI thread, newest request first, with its failures remembered.

A field's stack is 90 MB a channel and the Playground's corrected stack takes seconds to make (3 s to 40 s on an 11 x 2048² stack,
by the correction), so every surface that draws side views (the Segmentation page, the Playground, the Tracking film) reads through
:class:`StackReader`, and nothing else starts a read of its own. It holds, each under a *key*:

* the results read, up to ``keep`` of them (one for a page that shows one field; the film keeps the windows of the frames either side
  of the one on show), the least recently used dropped first;
* **at most one read under way, and at most one waiting behind it.** A request for a key that is neither held nor under way, while
  another read runs, *replaces* the waiting one rather than starting a thread: a user stepping a scrubber across twenty frames, or a
  radius box through ten values, starts two reads, not twenty, and the last one asked for is the one that is read next;
* the keys whose read failed (not read again until :meth:`clear`).

**Only the newest request may land.** ``wanted`` is the key most recently asked for. A read that ends for any other key is dropped,
neither shown nor kept, and the waiting request (if any) starts. A job that loops (the Playground's per-plane correction) can ask
:meth:`superseded` between its steps and give up early by returning :data:`SUPERSEDED`; that is not a failure.

**The key is every input that makes the result different** (CLAUDE.md §7.7 #3). The caller builds it; this class only compares it.
"""

from __future__ import annotations

import logging
import time
import weakref
from collections import OrderedDict
from collections.abc import Callable

from core.worker_bridge import run_off_thread
from review.domain import side_views as sv

_logger = logging.getLogger("review")

#: What a job returns when it noticed it is no longer wanted and stopped: dropped, and not remembered as a failure.
SUPERSEDED = object()


def weakly(obj):
    """A callable returning *obj* while it lives: a weak reference, or *obj* itself for an object that cannot be weakly referred to
    (a test's ``SimpleNamespace`` context; the app's ``ViewerContext`` can).

    What a side-views surface's callbacks hold their context by (the Segmentation page's and the Playground's), so a stack read
    finishing after its page was closed keeps nothing alive.
    """
    try:
        return weakref.ref(obj)
    except TypeError:
        return lambda: obj


class StackReader:
    """The planes of the field (or fields) a surface shows, read off the GUI thread.

    ``get(key, job, on_landed)`` returns the result tuple when the key's result is held, else the sentence that says why not
    (:data:`~review.domain.side_views.READING` while a read is under way, waiting, or has just been started;
    :data:`~review.domain.side_views.UNREADABLE` when the last read of that key failed). *job* runs on the worker and returns the
    result tuple, ``None`` when the planes do not decode, or :data:`SUPERSEDED`; *on_landed* runs on the GUI thread once a read
    that was wanted has ended (to redraw)."""

    def __init__(self, keep: int = 1) -> None:
        self.keep = max(1, int(keep))
        self.held: OrderedDict = OrderedDict()   # key -> result tuple, least recently used first
        self.running: object = None              # the key of the read under way (``None`` once cleared, even while it still runs)
        self.inflight: int | None = None         # the generation of the job on a worker now, cleared or not (``None``: no job runs)
        self.queued: tuple | None = None         # (key, job, on_landed): the one request waiting behind it
        self.wanted: object = None               # the key most recently asked for
        self.failed: set = set()
        self.generation = 0
        self.started = 0                         # how many reads were ever started (what a test counts)
        self.bridges: list = []

    # ── what the surfaces and tests read ────────────────────────────────────────────────────────────────────────────

    @property
    def data(self) -> tuple | None:
        """``(key, *result)`` of the result used most recently, or ``None`` when nothing is held."""
        if not self.held:
            return None
        key = next(reversed(self.held))
        return (key, *self.held[key])

    @property
    def loading(self) -> object:
        """The key of the read under way (``None`` when none is)."""
        return self.running

    def superseded(self, key) -> bool:
        """Whether the job running now (there is at most one) is no longer wanted: another key is asked for, or the reader was cleared
        after the job started, even if the same key was asked for again since (that request waits for this job to end and starts
        afresh). Safe to ask from the worker: attribute reads."""
        return self.wanted != key or self.inflight != self.generation

    # ── the reader ──────────────────────────────────────────────────────────────────────────────────────────────────

    def clear(self) -> None:
        """Forget everything (the dataset changed, or the surface's side views were switched off). A read under way lands, finds
        that its generation is gone, and is dropped; the waiting request is dropped with it. It is still the one job on a worker until it
        lands (a looping job stops at its next :meth:`superseded`), so a request made before then waits behind it rather than
        starting a second job beside it."""
        self.generation += 1
        self.held.clear()
        self.failed.clear()
        self.running = None
        self.queued = None
        self.wanted = None

    def get(self, key, job: Callable[[], object], on_landed: Callable[[], None]) -> tuple | str:
        self.wanted = key
        if key in self.held:
            self.held.move_to_end(key)
            return self.held[key]
        if key in self.failed:
            return sv.UNREADABLE
        if self.running == key:
            self.queued = None                        # the newest request is the one under way: nothing waits behind it
            return sv.READING
        if self.running is not None or self.inflight is not None:
            self.queued = (key, job, on_landed)       # replaces any earlier waiting request (and waits behind a cleared job too)
            return sv.READING
        self._start(key, job, on_landed)
        return sv.READING

    def _start(self, key, job, on_landed) -> None:
        self.running = key
        self.started += 1
        generation = self.generation
        self.inflight = generation
        bridge = None

        def landed(result=None) -> None:
            if bridge in self.bridges:
                self.bridges.remove(bridge)
            self.inflight = None
            if generation != self.generation:
                # Cleared while it ran: nothing of it is kept. A request made after the clear waited behind it, and starts now.
                waiting, self.queued = self.queued, None
                if waiting is not None and waiting[0] not in self.held:
                    self._start(*waiting)
                return
            self.running = None
            wanted = key == self.wanted
            if result is SUPERSEDED or not wanted:
                pass                                   # another key is wanted now: this one is neither shown nor kept
            elif isinstance(result, tuple):
                self.held[key] = result
                self.held.move_to_end(key)
                while len(self.held) > self.keep:
                    self.held.popitem(last=False)
            else:
                if isinstance(result, str):
                    _logger.warning("Side views: reading the planes failed: %s", result)
                self.failed.add(key)                   # not read again until the reader is cleared
            waiting, self.queued = self.queued, None
            if waiting is not None and waiting[0] not in self.held:
                self._start(*waiting)
            if wanted:
                on_landed()

        bridge = run_off_thread(job, on_done=landed, on_failed=landed)
        self.bridges.append(bridge)

    def wait(self, timeout_s: float = 10.0) -> None:
        """Let the reads under way land (a read that outlives its surface reads files that are gone). For a teardown."""
        from PySide6.QtWidgets import QApplication

        end = time.monotonic() + timeout_s
        while self.bridges and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.01)
