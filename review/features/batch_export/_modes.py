"""Batch Export's modes: what each is called, in the order the mode bar offers them.

A mode exports a Plotting page's figure for many groups at once, so it is called by that page's name — the name the
rail gives it — and offered in the rail's order. Each mode named its plot twice before, once for the mode bar and
once for its page title, and both copies had drifted from Plotting's: "Bar" and "Line", in the other order, beside
Plotting's *Bar Plots* and *Line Graphs* (UX review row U10). The two Scatter modes are one Plotting page, so each
adds what it draws.

Qt-free.
"""

from __future__ import annotations

#: ``(key, page, qualifier, feature)``: the mode's key, the Plotting page it exports (a feature's name in the
#: registry), what tells two modes of one page apart, and the feature the build must contain for the mode to be
#: offered (``None``: nothing beyond Batch Export itself; ``tab_view._offered_modes``).
MODES: tuple[tuple[str, str, str, str | None], ...] = (
    ("bar", "Bar Plots", "", None),
    ("line", "Line Graphs", "", None),
    ("response", "Response Curves", "", "Response Curves"),
    ("scatter_cells", "Scatter Plot", "cells", None),
    ("scatter_agg", "Scatter Plot", "aggregate", None),
    ("nanowell", "Nanowells", "", "Nanowells"),
    ("side_views", "Segmentation", "side views", "Segmentation"),
)


def label(key: str) -> str:
    """The mode's name: its Plotting page's, with the qualifier in brackets when it has one."""
    for k, page, qualifier, _feature in MODES:
        if k == key:
            return f"{page} ({qualifier})" if qualifier else page
    raise KeyError(f"{key!r} is not a Batch Export mode")
