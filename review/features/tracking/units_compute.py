"""Display units for the Tracking page (tracker H4): micrometres and hours when they are known, else pixels and frames.

The tracking files store every length in pixels (``path_px``, ``net_px``, ``mean_step_px``) and every duration in
frames. A *display* column is made from them on demand, and its label names the unit it was made in, so a table
and a figure name a quantity the same way. A pixel size is used only when the acquisition record states it for
every timepoint and the numbers agree; a frame interval comes from :mod:`review.domain.track_time`. The two are
independent, so micrometres with frames and pixels with hours both occur.

Qt-free.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from review.domain.track_time import Interval
from util.acquisition_record import PIXEL_SIZE_TOLERANCE, square_pixel_size_um

PIXEL_TOLERANCE = PIXEL_SIZE_TOLERANCE   # relative: every timepoint's size, and x against y, must agree this closely

NO_RECORD = "there is no acquisition record"
CHANGES = "the pixel size changes between timepoints"
NOT_SQUARE = "the pixels are not square"
NO_TIMEPOINTS = "there are no timepoints"


@dataclass(frozen=True)
class Units:
    """What the page's lengths and durations are shown in, and the notes the page owes the reader."""

    um_per_px: float | None
    hours_per_frame: float | None
    length: str                      # "µm" or "px"
    time: str                        # "h" or "frame"
    notes: tuple[str, ...]


def _positive(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return None
    return float(value)


def _agree(a: float, b: float) -> bool:
    return abs(a - b) <= PIXEL_TOLERANCE * max(abs(a), abs(b))


def pixel_size_um(record, timepoints, *, record_why: str = "") -> tuple[float | None, str]:
    """``(micrometres per pixel, "")`` when the record gives one size for the whole movie, else ``(None, why)``.

    Every timepoint must state a finite ``x`` and ``y`` above zero, all timepoints must agree within a relative
    0.1%, and ``x`` and ``y`` must agree within 0.1%; the size is then the first timepoint's ``x``. The number is
    :func:`util.acquisition_record.square_pixel_size_um`'s, the reader the tracking step records ``um_per_px`` with; the
    words below only say which of the conditions failed.

    *record_why* is the reason ``review.domain.acquisition_time.read_acquisition_record`` gave for returning no
    record; a record that exists but could not be read is thereby told apart from one that is absent, and the
    reader is told (``make_units`` puts the reason in its notes).
    """
    if record is None:
        return None, record_why or NO_RECORD
    if not timepoints:
        return None, NO_TIMEPOINTS
    size = square_pixel_size_um(record, timepoints, tolerance=PIXEL_TOLERANCE)
    if size is not None:
        return size, ""
    entries = record.get("timepoints") or {}
    sizes: list[tuple[float, float]] = []
    for token in timepoints:
        pixel = (entries.get(token) or {}).get("pixel_size_um")
        pixel = pixel if isinstance(pixel, dict) else {}
        x, y = _positive(pixel.get("x")), _positive(pixel.get("y"))
        if x is None or y is None:
            return None, f"the acquisition record has no pixel size for timepoint {token}"
        sizes.append((x, y))
    first_x, first_y = sizes[0]
    if any(not _agree(x, first_x) or not _agree(y, first_y) for x, y in sizes):
        return None, CHANGES
    return None, NOT_SQUARE


def make_units(pixel: float | None, pixel_why: str, interval: Interval | None) -> Units:
    """The units from a pixel size (``pixel_size_um``'s answer) and a frame interval (``frame_interval``'s)."""
    notes: list[str] = []
    if pixel is None and pixel_why and pixel_why != NO_RECORD:
        notes.append(f"Lengths are in pixels: {pixel_why}.")
    if interval is not None and interval.uneven:
        notes.append(f"Frames are unevenly spaced; times use the median interval of {interval.hours * 60:g} min.")
    return Units(
        um_per_px=pixel,
        hours_per_frame=None if interval is None else interval.hours,
        length="µm" if pixel is not None else "px",
        time="h" if interval is not None else "frame",
        notes=tuple(notes),
    )


def header_unit(units: Units, kind: str) -> str:
    """The unit a table header or caption puts in brackets: *kind* is ``"length"``, ``"time"`` or ``"speed"``."""
    if kind == "length":
        return units.length
    if kind == "time":
        return units.time
    if kind == "speed":
        return f"{units.length}/{units.time}"
    raise ValueError(f"unknown unit kind {kind!r}")


def _factor(units: Units, *, length: bool, time: bool) -> float:
    """What a stored value (pixels, frames) is multiplied by to be shown in *units*."""
    factor = 1.0
    if length and units.um_per_px is not None:
        factor *= units.um_per_px
    if time and units.hours_per_frame is not None:
        factor *= units.hours_per_frame
    return factor


def _duration_word(units: Units) -> str:
    """``h`` or ``frames``: the plural a label uses, where a header's bracket (:func:`header_unit`) says ``frame``."""
    return "h" if units.hours_per_frame is not None else "frames"


def to_display(table: pd.DataFrame, units: Units) -> tuple[pd.DataFrame, dict[str, str]]:
    """A copy of the per-track *table* with display columns added, and the label of each. Stored columns are untouched.

    ``path``, ``net`` and ``speed`` are lengths (speed per time) and ``span`` and ``cycle`` are durations; a
    display column is added only when its source column is in the table. ``straightness`` is a ratio and is not
    converted.
    """
    out = table.copy()
    length, time = header_unit(units, "length"), _duration_word(units)
    labels: dict[str, str] = {}
    length_columns = (("path", "path_px", "Path"), ("net", "net_px", "Net displacement"))
    for name, source, title in length_columns:
        if source in out.columns:
            out[name] = out[source].astype("float64") * _factor(units, length=True, time=False)
            labels[name] = f"{title} ({length})"
    if "mean_step_px" in out.columns:
        scale = units.um_per_px if units.um_per_px is not None else 1.0
        out["speed"] = out["mean_step_px"].astype("float64") * scale
        if units.hours_per_frame is not None:
            out["speed"] = out["speed"] / units.hours_per_frame
        labels["speed"] = f"Speed ({header_unit(units, 'speed')})"
    for name, source, title in (("span", "span_frames", "Track length"), ("cycle", "cycle_frames", "Cell cycle")):
        if source in out.columns:
            out[name] = out[source].astype("float64") * _factor(units, length=False, time=True)
            labels[name] = f"{title} ({time})"
    return out, labels


def msd_label(units: Units) -> str:
    return f"MSD ({units.length}²)"


def lag_label(units: Units) -> str:
    return f"Lag ({_duration_word(units)})"


def scale_msd(values, units: Units) -> np.ndarray:
    """Mean squared displacements in pixels squared, in the page's length unit squared."""
    scale = units.um_per_px if units.um_per_px is not None else 1.0
    return np.asarray(values, dtype="float64") * scale * scale


def scale_lag(lags, units: Units) -> np.ndarray:
    """Lags in frames, in the page's time unit."""
    return np.asarray(lags, dtype="float64") * _factor(units, length=False, time=True)
