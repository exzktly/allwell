"""Following the Image Browser's page by looking at it.

A view that shows something read at the page's settings (the cell inspector card, the 3-D view window) has to notice when those
settings move. The Stage and the channels' brightness windows have many writers and none of them announces a change, so such a
view compares what it was read at with the page on a timer, while it is shown, and reads again only when something moved. The
interval is shared, so every view that follows the page catches up with it at the same pace.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer

#: How often, in milliseconds, a shown view compares the page with what it was read at (a few small values, no read unless one
#: moved).
FOLLOW_MS = 400


def follow_timer(owner, compare) -> QTimer:
    """A timer owned by *owner* (so it goes with it) that calls *compare* every :data:`FOLLOW_MS` once started. The owner starts
    it when shown and stops it when hidden."""
    timer = QTimer(owner)
    timer.setInterval(FOLLOW_MS)
    timer.timeout.connect(compare)
    return timer
