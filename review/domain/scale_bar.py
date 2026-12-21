"""The one rule for how long a scale bar is: the largest round length that fits.

A bar is drawn at one of :data:`SCALE_BAR_UM` micrometres, the largest the caller's room allows. The Tracking film's bar
fits within a third of its window and the Cell Inspector's surface bar within half of the surface's extent; both ask
:func:`largest_bar` with their own *fits*, so the lengths offered and the rule that picks one are written once. Qt-free.
"""

from __future__ import annotations

from collections.abc import Callable

#: The lengths a scale bar is drawn at, in micrometres, from which the largest one that fits is chosen.
SCALE_BAR_UM = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)


def largest_bar(fits: Callable[[int], bool]) -> int | None:
    """The largest of :data:`SCALE_BAR_UM` for which *fits* is true, or ``None`` when none fits."""
    best = None
    for um in SCALE_BAR_UM:
        if fits(um):
            best = um
    return best


def bar_label(bar_um: int) -> str:
    """A bar's label, ``Scale bar: 5 µm``."""
    return f"Scale bar: {int(bar_um)} µm"
