"""What a figure card's toolbar owns: shared by every page that reads a press on a figure.

A page that turns a click on its figure into a selection or a focus must leave the press to the toolbar while Pan or
Zoom is on, or the press that begins a drag is also read as a click, and the redraw it causes throws the pan or zoom
away. Nanowells found this first; Tracking reads presses too, and a page may not import another page's controller.
"""

from __future__ import annotations


def toolbar_owns(event) -> bool:
    """Whether the figure card's toolbar has Pan or Zoom on, so a press or release on the figure is its, not the
    page's. Reported: the Nanowells Statistics figures ignored Pan and Zoom. They did not: each drag panned, and the
    press that began it was also read as a click on empty space, which cleared the selection and drew the figure again
    from scratch, throwing the pan away."""
    toolbar = getattr(getattr(event, "canvas", None), "toolbar", None)
    mode = getattr(toolbar, "mode", "")
    return mode not in ("", None)
