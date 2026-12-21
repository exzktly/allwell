"""The threshold-free population store: a byte-bounded, thread-safe LRU.

``StatsCacheState.populations`` (``review/core/stats_cache_state.py``) holds one
of these. A population is what a group statistic is computed from — per well,
the included, gated cells' values grouped by timepoint
(``review/domain/well_population.py``), the per-cell arrays behind a CDF curve,
the per-frame excluded nucleus ids — and building one costs a read of the well,
so the store keeps as many as its byte budget allows, evicting the least
recently used. The budget mirrors the row cache's (``review/data/row_cache.py``):
an environment override in MiB, else a share of physical memory — and, like the row
cache, it evicts beyond that whenever it takes something in while the machine's free
memory is below the floor ``review/data/memory_budget.py`` sets.
"""

from __future__ import annotations

import logging
import os
import threading
from collections import OrderedDict

from review.data.memory_budget import SHARES, note_pressure, pressure_keep_bytes, shortfall_bytes

_logger = logging.getLogger("review")

#: Share of physical memory the population store may hold by default — its row of
#: ``memory_budget.SHARES``. A population is about one float per included cell
#: (about a tenth of the well's parsed frame), so this holds every well of a plate
#: whose frames would need several times the row cache's share.
DEFAULT_SHARE = SHARES["populations"]
#: The budget never defaults below this.
MIN_DEFAULT_BYTES = 256 * 2**20
#: Environment override, in MiB.
BUDGET_ENV = "ALLWELL_POPULATION_CACHE_MB"


def default_budget_bytes() -> int:
    """The environment override, else :data:`DEFAULT_SHARE` of physical memory."""
    from review.data.memory_budget import physical_memory_bytes

    raw = os.environ.get(BUDGET_ENV, "").strip()
    if raw:
        try:
            mib = float(raw)
        except ValueError:
            _logger.warning("%s=%r is not a number of MiB; using the default budget", BUDGET_ENV, raw)
        else:
            if mib > 0:
                return int(mib * 2**20)
            _logger.warning("%s=%r is not positive; using the default budget", BUDGET_ENV, raw)
    total = physical_memory_bytes()
    if not total:
        return MIN_DEFAULT_BYTES
    return max(MIN_DEFAULT_BYTES, int(total * DEFAULT_SHARE))


def _nbytes(value) -> int:
    """What *value* holds: its ``nbytes`` when it reports one, else a nominal 1 KiB."""
    n = getattr(value, "nbytes", None)
    try:
        return int(n) if n is not None else 1024
    except (TypeError, ValueError):
        return 1024


class PopulationStore:
    """Key → threshold-free population, least recently used evicted past a byte budget.

    Thread-safe: the redraws that fill it run on the GUI thread, but batch
    export and the Statistics worker may read it from elsewhere. At least one
    entry is always kept, so a single population larger than the budget is
    still served to the redraw that built it.
    """

    def __init__(self, budget_bytes: int | None = None) -> None:
        self._items: OrderedDict = OrderedDict()
        self._sizes: dict = {}
        self._held = 0
        self._lock = threading.RLock()
        self._budget = budget_bytes
        self.evictions = 0

    @property
    def budget_bytes(self) -> int:
        # Resolved on first use rather than at construction, so an app state
        # built at import time does not read the environment before a test or
        # the launcher has set it.
        if self._budget is None:
            self._budget = default_budget_bytes()
        return self._budget

    def set_budget(self, budget_bytes: int) -> None:
        with self._lock:
            self._budget = int(budget_bytes)
            self._evict(keep=None)

    @property
    def held_bytes(self) -> int:
        with self._lock:
            return self._held

    def get(self, key, default=None):
        with self._lock:
            if key not in self._items:
                return default
            self._items.move_to_end(key)
            return self._items[key]

    def __contains__(self, key) -> bool:
        with self._lock:
            return key in self._items

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def __setitem__(self, key, value) -> None:
        size = _nbytes(value)
        with self._lock:
            if key in self._items:
                self._held -= self._sizes.get(key, 0)
            self._items[key] = value
            self._items.move_to_end(key)
            self._sizes[key] = size
            self._held += size
            self._evict(keep=key)

    def __getitem__(self, key):
        with self._lock:
            value = self._items[key]
            self._items.move_to_end(key)
            return value

    def trim(self) -> int:
        """Drop every population, as the app going idle; return the bytes dropped.

        The same as :meth:`clear` in effect — every entry is rebuilt from the rows
        on next use — but it reports what it freed (``review/core/idle_memory.py``).
        """
        with self._lock:
            freed = self._held
            self._items.clear()
            self._sizes.clear()
            self._held = 0
            return freed

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._sizes.clear()
            self._held = 0

    def _evict(self, keep) -> None:
        budget = self.budget_bytes
        while self._held > budget and len(self._items) > 1:
            victim = next((k for k in self._items if k != keep), None)
            if victim is None:
                break
            del self._items[victim]
            self._held -= self._sizes.pop(victim, 0)
            self.evictions += 1
        wanted = shortfall_bytes()
        keep_bytes = pressure_keep_bytes(budget)
        freed = 0
        # The machine is short of free memory (``memory_budget``): give back more, oldest first, still keeping the
        # entry just stored so the redraw that built it is served, and never below a quarter of the budget.
        while freed < wanted and len(self._items) > 1 and self._held > keep_bytes:
            victim = next((k for k in self._items if k != keep), None)
            if victim is None:
                break
            del self._items[victim]
            size = self._sizes.pop(victim, 0)
            self._held -= size
            freed += size
            self.evictions += 1
        if freed:
            note_pressure("population store", freed, wanted)


class RunPopulationStore(PopulationStore):
    """One Batch Export run's population store: reads what the window's store holds, keeps what the run builds to itself.

    The run draws on a worker thread while the window goes on editing (``review.core.stats_cache_state``). A population
    the worker builds is computed from rows read at some moment of the run, and an edit on the window's thread may
    have cleared the window's store since; stored there, it would be served to every later redraw as current. So a
    store lands here, in a store the run alone sees and drops with the run, and a read looks here first and then in
    the window's store, which holds only what the window built — so a run on a plate the window has already drawn
    reads nothing from disk twice.

    The budget is the window's: the two together are bounded by twice it for the length of one run, at most.
    """

    def __init__(self, shared: PopulationStore) -> None:
        super().__init__(budget_bytes=None)
        self._shared = shared

    @property
    def budget_bytes(self) -> int:
        return self._shared.budget_bytes

    def get(self, key, default=None):
        own = super().get(key, _ABSENT)
        if own is not _ABSENT:
            return own
        return self._shared.get(key, default)

    def __contains__(self, key) -> bool:
        return super().__contains__(key) or key in self._shared

    def __getitem__(self, key):
        try:
            return super().__getitem__(key)
        except KeyError:
            return self._shared[key]


#: A key this store does not hold (``get``'s default may be ``None``, which an entry never is, but say so plainly).
_ABSENT = object()
