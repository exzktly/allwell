"""One lock for every ``matplotlib.rc_context`` a save enters, because rcParams belong to the whole process.

A figure is saved under a few format overrides (``svg.fonttype``, ``ps.fonttype``, ``pdf.fonttype``) set by
``matplotlib.rc_context``, which copies **every** rcParam on entry and writes them all back on exit. That is safe on one
thread. Batch Export saves its figures on a worker thread while the window stays usable, so a Save figure or a copy to
the clipboard on the window's thread can enter its own context while the export's is open: whichever leaves last
writes back the copy it took, which holds the other's overrides, and an SVG override then outlives both saves.

:func:`rc_overrides` is ``rc_context`` under one process-wide lock, so two saves' contexts never overlap. Every save
that enters one goes through it (``tests/test_rc_context_is_locked.py`` holds that no other site enters
``rc_context``). The lock is re-entrant, so a save that renders a second time inside its own context (the clipboard's
copy of a figure Batch Export is saving) does not wait for itself.

No All-Well knowledge: a lock and a context manager.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager

#: Held for the length of every save's ``rc_context``.
RC_LOCK = threading.RLock()


@contextmanager
def rc_overrides(overrides: dict | None = None):
    """``matplotlib.rc_context(overrides)``, entered and left under :data:`RC_LOCK`."""
    import matplotlib

    with RC_LOCK, matplotlib.rc_context(overrides or {}):
        yield
