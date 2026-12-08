"""Time on the Tracking page: the hours of each timepoint of a well, and the lengths of time the page's controls hold.

Qt-free. Every length of time the user enters is stored as a whole number of *steps*, so a setting means the same
thing on a movie whose interval is known and on one whose interval is not. A step is a frame for a track's or a cycle's
length (a track that spans N frames is N long, as its cell cycle is) and a frame interval elapsed for a lag
(``max_lag_steps``). A box shows hours when the interval is known and steps otherwise, and a stored ``None`` means "the default for this movie".

:func:`well_hours` gives each timepoint's hours from the same source ``review.domain.track_time.frame_interval`` chose,
so the axis and the interval can never come from two clocks.
"""

from __future__ import annotations

from review.domain.track_time import SOURCE_ACQUISITION, SOURCE_FORM, SOURCE_TIMEPOINTS, Interval

#: The default of each stored length, in hours (used when the movie's interval is known) and in steps (when it is not).
DEFAULT_HOURS = {"min_steps": 2.0, "msd_min_steps": 5.0, "max_lag_steps": 10.0, "min_cycle_steps": 4.0}
DEFAULT_STEPS = {"min_steps": 4, "msd_min_steps": 10, "max_lag_steps": 20, "min_cycle_steps": 8}


def steps_from_hours(hours: float, interval_hours: float) -> int:
    """How many frame intervals *hours* is, to the nearest whole step and never below zero."""
    return max(0, round(hours / interval_hours))


def frames_seen(steps: int) -> int:
    """How many frames a track of *steps* (last timepoint index minus first) spans, first to last inclusive: ``steps + 1``.

    This is the length ``span_frames`` stores and the length a cell cycle's ``cycle_frames`` is, so a track and a
    cycle seen in the same N frames are N long, and the *Shortest track* and *Shortest cycle counted* boxes compare
    the same quantity against the same number."""
    return steps + 1


def resolve_steps(stored: int | None, key: str, interval: Interval | None) -> int:
    """*stored* when the user has chosen a length, else the default of *key* for this movie's interval."""
    if stored is not None:
        return stored
    if interval is not None:
        return steps_from_hours(DEFAULT_HOURS[key], interval.hours)
    return DEFAULT_STEPS[key]


def well_hours(timepoints, *, recorded, labels, interval: Interval | None) -> list[float] | None:
    """The hours since the well's first timepoint of each of *timepoints*, in order, or ``None`` when no clock says.

    The source is the one *interval* names: the acquisition record's own clock (*recorded*), the hours parsed from the
    timepoint tokens (*labels*), or the typed frame interval times the timepoint's index. Without an interval the page
    works in frames.
    """
    tokens = list(timepoints)
    if interval is None or not tokens:
        return None
    if interval.source == SOURCE_ACQUISITION:
        table = recorded
    elif interval.source == SOURCE_TIMEPOINTS:
        table = labels
    elif interval.source == SOURCE_FORM:
        return [index * interval.hours for index in range(len(tokens))]
    else:
        return None
    first = table[tokens[0]]
    return [float(table[token]) - float(first) for token in tokens]
