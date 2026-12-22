"""Display units for the Tracking page (tracker H4): micrometres and hours when they are known, else pixels and frames.

The tracking files store every length in pixels (``path_px``, ``net_px``, ``mean_step_px``) and every duration in
frames. A *display* column is made from them on demand, and its label names the unit it was made in, so a table
and a figure name a quantity the same way. A pixel size is used only when the acquisition record states it for
every timepoint and the numbers agree; a frame interval comes from :mod:`review.domain.track_time`. The two are
independent, so micrometres with frames and pixels with hours both occur.

**A whole-volume run** (``make_units(volume=True)``) adds the Z side: the micrometres between two original plane indices
(``um_per_plane_index``, the record's own: the run derived it through ``util.acquisition_record.um_per_plane_index`` and this
module never recomputes it), the sentence that says why distances are in X and Y only when it or the pixel size is missing,
and the sentence that drift is not corrected in Z. They are :attr:`Units.z_notes`, which the page's status line shows, and are
part of :attr:`Units.notes`; a 2-D run has none. When the run recorded both scales the per-track micrometre columns
(``path_um``, ``net_um``, ``mean_step_um``, which ``review.data.track_store`` derives in three dimensions) are what
:func:`to_display` shows, and the pixel columns otherwise. :func:`planes_text` and :func:`z_position_text` are the words of the
table's *Planes* column and the inspector's *Z position* row.

Qt-free.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from pipeline.zstack import plane_number
from pipeline.zstack_cells import measured_centre_plane
from review.domain.track_time import Interval
from util.acquisition_record import PIXEL_SIZE_TOLERANCE, square_pixel_size_um

PIXEL_TOLERANCE = PIXEL_SIZE_TOLERANCE   # relative: every timepoint's size, and x against y, must agree this closely

NO_RECORD = "there is no acquisition record"
CHANGES = "the pixel size changes between timepoints"
NOT_SQUARE = "the pixels are not square"
NO_TIMEPOINTS = "there are no timepoints"
#: What the page says of a whole-volume run whose drift was corrected: Z is never registered.
DRIFT_XY_ONLY = "Drift is corrected in X and Y only."


@dataclass(frozen=True)
class Units:
    """What the page's lengths and durations are shown in, and the notes the page owes the reader."""

    um_per_px: float | None
    hours_per_frame: float | None
    length: str                      # "µm" or "px"
    time: str                        # "h" or "frame"
    notes: tuple[str, ...]
    um_per_plane_index: float | None = None   # a volume run's micrometres between two original plane indices, when stated
    z_notes: tuple[str, ...] = ()             # the part of ``notes`` about a volume run, which the page's status line shows
    # whether the tracking record itself states both scales (``track_store.record_scales``): the derived µm columns are 3-D only
    # then. The page's ``um_per_px`` can be the acquisition record's fallback, which the run's columns were never derived with
    scales_recorded: bool = True

    @property
    def distances_3d(self) -> bool:
        """Whether the page's lengths are three-dimensional: the tracking record stated both scales (so its µm columns are 3-D)
        and the page is in micrometres. A pixel size the page fell back to from the acquisition record does not make them so:
        the path and speed columns are then the XY ones, and the record's own reason (``distances_3d_reason``)
        is what the page says."""
        return self.scales_recorded and self.um_per_plane_index is not None and self.um_per_px is not None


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
    :func:`util.acquisition_record.square_pixel_size_um`'s, the reader the tracking step records ``um_per_px`` with when no
    size was typed; the words below only say which of the conditions failed. This is the **acquisition record's** size: the page
    prefers the one the tracking record states (``collect._well_data``, ``track_store.record_pixel_size``), a typed one included,
    and falls back to this only when the tracking record states none.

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


def make_units(
    pixel: float | None, pixel_why: str, interval: Interval | None, *, volume: bool = False,
    um_per_plane_index: float | None = None, distances_3d_reason: str | None = None,
    drift_axes: Sequence[str] | None = None, scales_recorded: bool = True,
) -> Units:
    """The units from a pixel size (``pixel_size_um``'s answer) and a frame interval (``frame_interval``'s).

    For a whole-volume run (*volume*), *um_per_plane_index* and *distances_3d_reason* are the tracking record's own (``None``
    each when it states none) and *drift_axes* the axes the run corrected drift in (``None``: it corrected none). The reason is
    said as the record wrote it; the drift sentence is said when Z is not among the axes. A 2-D run says neither, whatever it is
    given. *scales_recorded* is whether the tracking record states both of its scales (``track_store.record_scales``); without
    them its lengths are not 3-D whatever pixel size the page found (:attr:`Units.distances_3d`)."""
    notes: list[str] = []
    if pixel is None and pixel_why and pixel_why != NO_RECORD:
        notes.append(f"Lengths are in pixels: {pixel_why}.")
    if interval is not None and interval.uneven:
        notes.append(f"Frames are unevenly spaced; times use the median interval of {interval.hours * 60:g} min.")
    z_notes: list[str] = []
    if volume:
        if distances_3d_reason:
            z_notes.append(distances_3d_reason)
        if drift_axes is not None and "z" not in drift_axes:
            z_notes.append(DRIFT_XY_ONLY)
    notes.extend(z_notes)
    return Units(
        um_per_px=pixel,
        hours_per_frame=None if interval is None else interval.hours,
        length="µm" if pixel is not None else "px",
        time="h" if interval is not None else "frame",
        notes=tuple(notes),
        um_per_plane_index=um_per_plane_index if volume else None,
        z_notes=tuple(z_notes),
        scales_recorded=bool(scales_recorded),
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
    use_3d = units.distances_3d
    length_columns = (("path", "path_px", "path_um", "Path"), ("net", "net_px", "net_um", "Net displacement"))
    for name, source, source_um, title in length_columns:
        if use_3d and source_um in out.columns:
            out[name] = out[source_um].astype("float64")          # already micrometres, in three dimensions
            labels[name] = f"{title} ({length})"
        elif source in out.columns:
            out[name] = out[source].astype("float64") * _factor(units, length=True, time=False)
            labels[name] = f"{title} ({length})"
    if use_3d and "mean_step_um" in out.columns:
        out["speed"] = out["mean_step_um"].astype("float64")
        labels["speed"] = f"Speed ({header_unit(units, 'speed')})"
        if units.hours_per_frame is not None:
            out["speed"] = out["speed"] / units.hours_per_frame
    elif "mean_step_px" in out.columns:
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


# --- the words of a volume run's Z position ------------------------------------------------------------------------


def plane_number_of(z_index: float) -> int:
    """The plane number (one-based, ``pipeline.zstack.plane_number``) a Z position in original plane indices lies on: a voxel
    mean is fractional on an uneven cut, and it is rounded half up to the plane it is nearest."""
    return plane_number(measured_centre_plane(float(z_index)))


def planes_text(z_first: float, z_last: float) -> str:
    """The table's *Planes* words for a track whose Z positions run from *z_first* to *z_last* (original plane indices):
    ``6`` for one plane, ``4 to 8`` for a range, in plane numbers."""
    first, last = plane_number_of(z_first), plane_number_of(z_last)
    return f"{first}" if first == last else f"{first} to {last}"


def z_position_text(z_index: float, um_per_plane_index: float | None, depth: int | None) -> str:
    """The inspector's *Z position*: ``12.5 µm (plane 6 of 11)`` when the run stated the Z scale, ``plane 6 of 11 · Z step not
    recorded`` when not. *depth* is the planes the dataset was acquired with (the Z bar's ``of 11``); with none known the
    ``of 11`` is left out rather than guessed."""
    where = f"plane {plane_number_of(z_index)}" + (f" of {depth}" if depth else "")
    if um_per_plane_index is None:
        return f"{where} · Z step not recorded"
    return f"{float(z_index) * um_per_plane_index:.1f} µm ({where})"
