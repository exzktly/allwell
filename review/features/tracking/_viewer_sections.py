"""The track viewer's three folding parts, *Frames*, *Relatives* and *Go to*.

The heading, facts, channel choice, picture, legend, brightness, player and side views are always shown; the rest folds
under these three. Which of them are folded is ``TrackingState.film_folded``: it outlasts the viewer's track, its pop-out
window and the loading of another dataset, and is never written to disk.
"""

from __future__ import annotations

from ui import theme
from widgets.collapsible_section import GROUP, CollapsibleSection

#: The parts' names in ``_viewer_phone``'s orders, and the words of their headers.
FRAMES, RELATIVES, GO_TO = "frames", "relatives", "goto"
TITLES = {FRAMES: "Frames", RELATIVES: "Relatives", GO_TO: "Go to"}


def build(viewer, name: str) -> CollapsibleSection:
    """The section *name* of *viewer*, open unless it was folded earlier, whose header Tab reaches and which records each
    fold. Not animated: the filmstrip is measured as soon as it opens."""
    folded = viewer.ctx.state.feature_slice("tracking").film_folded
    section = CollapsibleSection(TITLES[name], viewer, expanded=name not in folded, animated=False, level=GROUP)
    section.takeKeyboard()
    gap = theme.Spacing.xs
    section.contentLayout().setContentsMargins(gap, gap, gap, gap)      # a narrow sheet has no width to spare
    section.contentLayout().setSpacing(gap)
    section.toggled.connect(lambda on: folded.discard(name) if on else folded.add(name))
    return section
