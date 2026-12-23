"""How the Scatter figures write a timepoint: the hour the time correction gives it, with the correction said once a figure.

Neither axis of these figures is time, so a timepoint appears only in words: a title, the key of a time-colored cloud, a
gate's percentage per timepoint. Properties ▸ Time (``PlotState``'s interval and offset) changes the hour every other plot
prints, and these print the same one. Each figure says what was done to the hours beside them, as the others do
(``domain/time_rescale.describe``): :func:`note` in its title, or at the foot of a stack of panels, which has no title.
With no correction every function here gives the plain ``24 h``.
"""

from __future__ import annotations

from review.domain.time_rescale import describe, format_scaled, is_active
from util.timepoint import hours_label


def hours(timepoint_h: float, rescale) -> str:
    """*timepoint_h* as the figure prints it: ``24 h``, or its corrected hour."""
    return f"{format_scaled(timepoint_h, rescale)} h" if is_active(rescale) else hours_label(timepoint_h)


def note(rescale, lead: str = "; ") -> str:
    """What was done to the hours beside it, after *lead*; ``""`` when nothing was."""
    return f"{lead}{describe(rescale)}" if is_active(rescale) else ""


def point_name(data: dict, rescale) -> str:
    """One aggregate point in a key: its group and its hour."""
    return f"{data['group_label']} ({hours(data['timepoint'], rescale)})" if is_active(rescale) else data["label"]
