"""What the Review pane saves as the window that holds it closes.

Two windows hold it: All-Well's own (``allwell.AllWellApp``) and the pane in a window of its own
(``review.runtime_app.main``). Both call this from their ``closeEvent``, while the pane's widgets are still there to be
read: what is typed and not yet committed is only in them.
"""

from __future__ import annotations

from core.safe import swallowed
from review.core.ui_helpers import commit_focused_notes, commit_pending_qc_bounds


def save_before_close(review) -> None:
    """Write everything *review* holds unsaved.

    Every step that folds an in-progress edit into state must run **before** the drain, and that order is the whole of
    what this guards. A step that fails is logged and stops none of the others.
    """
    try:
        review._persistence.save("view_state")
    except Exception:
        swallowed()
    try:
        # An in-progress notes edit reaches the queue only on
        # focus-out, and closing a window does not move focus.
        # ``commit_focused_notes`` folds the text on screen into the
        # state slice *and* queues it, which is why it runs before the
        # drain below rather than after: draining first would write
        # everything except the thing the user was typing.
        commit_focused_notes(review._ctx)
    except Exception:
        swallowed()
    try:
        # The same for a Cell Gating QC bound typed and not yet committed:
        # it applies on focus-out or a typing pause, neither of which comes
        # before the drain below.
        commit_pending_qc_bounds(review._ctx)
    except Exception:
        swallowed()
    try:
        # Everything else the user edited is behind a 500 ms debounce
        # timer that will never fire now. Only ``view_state`` had a
        # force-save here, so an edit to a ratio, a heat-map layout, a
        # cell override, a line order, a plot group, a note, a sample
        # definition, a QC parameter or a crop made just before the
        # window closed was dropped without a word.
        review._persistence.flush_all()
    except Exception:
        swallowed()
