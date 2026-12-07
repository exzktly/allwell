"""The frame interval of a tracked movie: how many hours one timepoint step is.

Tracking reports speeds and durations in hours when the interval is known and in frames when it is not
(``review/features/tracking/units_compute.py``). The interval is read from, in this order:

1. ``recorded`` -- hours since the earliest start, from the acquisition record's own clock;
2. ``labels`` -- hours parsed from the timepoint tokens;
3. ``typed_min`` -- the value typed on the Analyze form, which the tracking record stores as
   ``provenance["frame_interval_min"]``.

The measured clock is preferred to the label, as the Nanowells page already does, and the typed value is the
fallback for data that says nothing. A bare number token such as ``1``, ``2``, ``3`` parses as hours under
All-Well's existing convention; that is accepted here, and the acquisition clock overrides it when there is one.

Qt-free. This module is owned by the Tracking feature (it leaves with it, tracker section 5.11): shared code
does not import it, only the tracking feature does. It imports nothing from a feature.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

UNEVEN_TOLERANCE = 0.10          # a step this far (relative to the median step) from the median makes the movie uneven

SOURCE_ACQUISITION = "acquisition"
SOURCE_TIMEPOINTS = "timepoints"
SOURCE_FORM = "form"


@dataclass(frozen=True)
class Interval:
    """One timepoint step in hours, where it came from, and whether the steps are unevenly spaced."""

    hours: float
    source: str
    uneven: bool


def _steps(timepoints, hours_by_token) -> list[float] | None:
    """The steps between consecutive timepoints when *hours_by_token* is usable, else ``None``.

    Usable means: a finite value for every token, at least two tokens, strictly increasing in token order.
    """
    if not hours_by_token or len(timepoints) < 2:
        return None
    values = []
    for token in timepoints:
        value = hours_by_token.get(token)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        values.append(float(value))
    steps = [b - a for a, b in zip(values, values[1:])]
    if any(step <= 0 for step in steps):
        return None
    return steps


def _from_steps(steps: list[float], source: str) -> Interval:
    median = statistics.median(steps)
    uneven = any(abs(step - median) > UNEVEN_TOLERANCE * median for step in steps)
    return Interval(hours=median, source=source, uneven=uneven)


def frame_interval(timepoints, *, recorded=None, labels=None, typed_min=None) -> Interval | None:
    """The movie's frame interval, or ``None`` when nothing says (the page then works in frames).

    *timepoints* is the well's ordered token list; *recorded* and *labels* are ``token -> hours`` dicts as
    ``review.domain.acquisition_time.recorded_hours`` and ``label_hours`` return them; *typed_min* is the
    tracking record's typed interval in minutes, or ``None``.
    """
    tokens = list(timepoints)
    for hours_by_token, source in ((recorded, SOURCE_ACQUISITION), (labels, SOURCE_TIMEPOINTS)):
        steps = _steps(tokens, hours_by_token)
        if steps is not None:
            return _from_steps(steps, source)
    if (isinstance(typed_min, (int, float)) and not isinstance(typed_min, bool)
            and math.isfinite(typed_min) and typed_min > 0):
        return Interval(hours=float(typed_min) / 60.0, source=SOURCE_FORM, uneven=False)
    return None
