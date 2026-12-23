"""Versioned acquisition geometry and clock metadata, without pixel imports.

The dataset's record lives at ``in/acquisition.json``. It records the exact
filename field/timepoint tokens, never inferred cadence or missing positions
as zero. The schema uses micrometres for pixel scale and stage positions,
pixels for tile size and mosaic positions, and percent for declared overlap.
Missing metadata is JSON null, including a missing individual scale axis.
"""

from __future__ import annotations

import json
import math
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from util.image_exts import is_run_input_member
from util.json_write import write_json_atomic
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP, parse_schema, validate_schema
from util.well_token import canonical_well_label, well_archives
from util.z_words import plane_list, planes_phrase

FORMAT_VERSION = 1
RECORD_FILENAME = "acquisition.json"


class AcquisitionRecordError(ValueError):
    """A record cannot be interpreted without inventing or losing information."""


@dataclass(frozen=True)
class AcquisitionValidation:
    issues: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.issues


def record_path(dataset_dir: str | Path) -> Path:
    return Path(dataset_dir) / "in" / RECORD_FILENAME


def new_record(*, source_files=()) -> dict:
    """An empty, valid record; producers fill only metadata they actually read."""
    return {
        "format_version": FORMAT_VERSION,
        "source_files": list(source_files),
        "timepoints": {},
        "tiles": [],
    }


def new_timepoint(*, started_at=None) -> dict:
    """Calibration and one shared acquisition clock for a filename token."""
    return {
        "started_at": started_at,
        "start_reason": None,
        "tiles_without_time": 0,
        "source_timepoint_index": None,
        "pixel_size_um": {"x": None, "y": None},
        "tile_size_px": {"x": None, "y": None},
        # The spacing between adjacent planes of a stack, in micrometres, and how many planes the source
        # holds per image; ``None`` is "not stated" (or, for the depth, "tiles disagree"), never zero.
        "z_step_um": None,
        "z_planes": None,
        # What the conversion did to Z: ``"kept"`` (every stored image is a stack), ``"max_projection"`` (each
        # stack was collapsed to one plane) or ``None`` (no Z stack was seen, which is also what every record
        # written before this field reads as). ``z_planes`` is always the *acquired* depth, so a projected
        # plate still says how deep the stacks it came from were.
        "z_import": None,
        # The original 0-based indices of the planes kept after a stride or a cut, ascending; ``None`` is all.
        "z_plane_indices_kept": None,
        # Why ``z_step_um`` is ``None`` when the kept planes are unevenly spaced; set only beside a ``null`` step.
        "z_step_reason": None,
        # The source's own spacing, kept so a later cut can recompute the effective step.
        "z_step_acquired_um": None,
        "objective": None,
        "declared_overlap_percent": {"x": None, "y": None},
    }


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:
        return False


def _axes(payload, name, predicate, issues):
    values = payload.get(name)
    if not isinstance(values, dict) or set(values) != {"x", "y"}:
        issues.append(f"{name} must contain x and y, with null for missing axes")
        return
    for axis, value in values.items():
        if value is not None and not predicate(value):
            issues.append(f"Invalid {name}.{axis}: {value!r}")


def _position(value):
    return value is None or (isinstance(value, (list, tuple)) and len(value) == 2
                             and all(_number(v) for v in value))


Z_IMPORT_VALUES = (None, "kept", "max_projection")


def _z_issues(metadata) -> list[str]:
    """What is wrong with a timepoint's Z keys (every one optional, so an older record reads clean)."""
    issues = []
    z_import = metadata.get("z_import")
    if z_import not in Z_IMPORT_VALUES or (z_import is not None and type(z_import) is not str):
        issues.append(f"Invalid z_import: {z_import!r}")
    planes = metadata.get("z_planes")
    kept = metadata.get("z_plane_indices_kept")
    if kept is not None:
        ok = (isinstance(kept, list) and all(type(i) is int and i >= 0 for i in kept)
              and all(a < b for a, b in zip(kept, kept[1:])))
        if ok and type(planes) is int:
            ok = all(i < planes for i in kept)
        if not ok:
            issues.append(f"Invalid z_plane_indices_kept: {kept!r}")
    reason = metadata.get("z_step_reason")
    if reason is not None:
        if not _text(reason):
            issues.append(f"Invalid z_step_reason: {reason!r}")
        elif metadata.get("z_step_um") is not None:
            issues.append("z_step_reason is set beside a z_step_um number; it explains a null step only")
    acquired = metadata.get("z_step_acquired_um")
    if acquired is not None and not (_number(acquired) and acquired > 0):
        issues.append(f"Invalid z_step_acquired_um: {acquired!r}")
    by_channel = metadata.get("z_planes_by_channel")
    if by_channel is not None and not (
            isinstance(by_channel, dict) and by_channel
            and all(_text(k) and type(v) is int and v >= 1 for k, v in by_channel.items())):
        issues.append(f"Invalid z_planes_by_channel: {by_channel!r}")
    return issues


#: Why a record's Z step is null when no cut made it so: every tile or file of the source states none.
NO_Z_STEP = "the source states no Z step"

#: The reason a merged record gives for a null step when the two plates did not state one step between them.
MERGED_Z_STEP_REASON = "the merged plates do not state one Z step"


def _different_z_steps(noun: str) -> str:
    return f"the {noun} do not all state the same Z step"


def source_z_step(steps, noun: str = "tiles") -> "tuple[float | None, str | None]":
    """``(step, reason)`` for the source's own Z spacing, from what each of its *noun* (tiles, files) states.

    *steps* is the step each tile or file states, ``None`` for one that states none. The one agreed value is the step
    (``reason`` ``None``); ``None`` when every one states none (:data:`NO_Z_STEP`); and ``None`` when they do not
    all state the same (``"the tiles do not all state the same Z step"``), which is not the same thing to fix as a source
    that says nothing. The one rule for ``pipeline.converter_record`` and ``pipeline.czi_acquisition``, whose records
    pass the reason to :func:`record_plane_cut` as *unstated*.
    """
    values = set(steps)
    if len(values) == 1:
        value = next(iter(values))
        return (value, None) if value is not None else (None, NO_Z_STEP)
    return None, _different_z_steps(noun)


def _is_unstated_reason(reason) -> bool:
    return reason == NO_Z_STEP or (isinstance(reason, str) and reason.startswith("the ")
                                   and reason.endswith(" do not all state the same Z step"))


#: How the reason of a cut whose kept planes have no one spacing begins (the planes follow in brackets).
UNEVEN_KEPT_PLANES = "the kept planes are not evenly spaced"


def effective_z_step(acquired_um, kept, *, unstated: str | None = None) -> "tuple[float | None, str | None]":
    """``(step, reason)``: the spacing between adjacent **stored** planes once only *kept* are stored.

    *acquired_um* is the source's own spacing between adjacent planes (``None`` when it states none) and *kept*
    the original 0-based indices of the planes that were kept, ascending (``None`` or all of them: no cut). The
    step is ``acquired x d`` when the kept indices are evenly spaced by ``d`` planes. Otherwise it is ``None``
    and the reason says why, so a reader can tell "the source never said" from "the kept planes have no one
    spacing": a pick of planes 1, 2 and 5 is spaced 1 and then 3, and either number would be wrong for part of
    the stack. A single kept plane has no spacing at all. A source that states no step has the reason *unstated*
    (default :data:`NO_Z_STEP`; a source whose tiles disagree passes :func:`source_z_step`'s) whether or not any
    plane was cut. The one rule for the converters' record (``pipeline.converter_record``,
    ``pipeline.czi_acquisition``) and for a later cut of a converted dataset.
    """
    if acquired_um is None:
        return None, unstated or NO_Z_STEP
    indices = None if kept is None else [int(i) for i in kept]
    if indices is None:
        return acquired_um, None
    if len(indices) <= 1:
        return None, "one plane kept"
    gaps = {b - a for a, b in zip(indices, indices[1:])}
    if len(gaps) != 1:
        return None, f"{UNEVEN_KEPT_PLANES} ({plane_list(i + 1 for i in indices)})"
    # Rounded, so that 0.3 µm kept every 3rd plane reads 0.9 and not 0.8999999999999999 in the JSON.
    return round(float(acquired_um) * gaps.pop(), 9), None


def record_plane_cut(metadata: dict, kept, *, z_import, unstated: str | None = None) -> None:
    """Write a timepoint's plane cut into *metadata*: the kept indices, and for a kept stack the effective step.

    *metadata* already holds ``z_step_um`` as the source's own spacing and ``z_step_acquired_um`` beside it.
    *kept* is the original indices that were kept, ``None`` when every plane was. A cut that projects (*z_import*
    ``"max_projection"``) records which planes were projected and leaves the step alone: the image stored is one
    plane, and the spacing it was projected over is still the source's. A cut that keeps the planes replaces
    ``z_step_um`` with the effective step, or with ``None`` and a ``z_step_reason`` when there is none. A stack
    kept whole (*kept* ``None``) goes through the same rule, so a source that states no Z step records the same
    reason whether or not planes were cut: the record says why the step is null, never only that it is.
    *unstated* is the reason a source with no step gives (:func:`source_z_step`); left out, a reason the record
    already holds for that (a cut of an earlier record) is kept, else :data:`NO_Z_STEP`.
    """
    metadata["z_plane_indices_kept"] = None if kept is None else [int(i) for i in kept]
    if z_import != "kept":
        return
    if unstated is None and _is_unstated_reason(metadata.get("z_step_reason")):
        unstated = metadata["z_step_reason"]
    step, reason = effective_z_step(metadata.get("z_step_acquired_um"), kept, unstated=unstated)
    metadata["z_step_um"] = step
    metadata["z_step_reason"] = reason


def normalised_kept(value) -> tuple[int, ...] | None:
    """The one reading of a record's ``z_plane_indices_kept``: a non-empty list of non-negative ints as a tuple, else
    ``None`` (every plane kept, absent, empty or malformed). Nothing outside this module normalises the key."""
    if isinstance(value, (list, tuple)) and value and all(type(i) is int and i >= 0 for i in value):
        return tuple(value)
    return None


def _held_depth(kept, z_planes):
    """The depth a stack holds: the kept planes' count when cut, else the acquired depth (``None`` when unstated)."""
    return len(kept) if kept else z_planes


def held_planes(kept, depth: int) -> list[int]:
    """The acquisition indices a stack of acquired *depth* holds: the kept ones below *depth*, else every plane."""
    return [i for i in kept if i < depth] if kept else list(range(depth))


def timepoint_depth(metadata, channel: str | None = None) -> int | None:
    """How many planes one timepoint's *channel* images hold, from that timepoint's own entry; ``None`` when it states no
    depth. A channel named in ``z_planes_by_channel`` (case and surrounding space ignored) has that depth, any other
    channel (or none asked for) has ``z_planes``; a stack a cut left with only some planes holds those below its depth."""
    if not isinstance(metadata, dict):
        return None
    depth = None
    by_channel = metadata.get("z_planes_by_channel")
    if channel is not None and isinstance(by_channel, dict) and by_channel:
        depth = {str(name).strip().lower(): n for name, n in by_channel.items()}.get(channel.strip().lower())
    if depth is None:
        depth = metadata.get("z_planes")
    if type(depth) is not int or depth < 1:
        return None
    kept = normalised_kept(metadata.get("z_plane_indices_kept"))
    return len(held_planes(kept, depth)) if kept and depth > 1 else depth


def dataset_z_step_reason(record) -> str | None:
    """Why the record's Z step is null, as every timepoint states it; ``None`` when none does or two disagree.

    Apart from :func:`dataset_z` (whose result is compared whole by its callers) and read only where a null step is
    worded, since a reason beside a number is invalid (:func:`_z_issues`)."""
    timepoints = [m for m in ((record or {}).get("timepoints") or {}).values() if isinstance(m, dict)]
    reasons = {m.get("z_step_reason") for m in timepoints}
    return next(iter(reasons)) if len(reasons) == 1 and None not in reasons else None


def dataset_z(record) -> dict:
    """The dataset-level reading of a record's Z, for every consumer of it.

    Each of ``z_import``, ``z_planes``, ``z_step_um`` and ``z_planes_by_channel`` (``None`` when absent: every channel
    has the one depth) is the value every timepoint states, or ``None`` where they disagree; ``agreed`` is ``False``
    then. A record that predates the Z keys (or has no timepoints) reads as ``z_import=None`` and agreed, which is
    "no Z stack was seen".

    The kept planes are read once, here, and nobody else normalises them: ``kept`` is the acquisition index of each page
    a cut left in every file (:func:`normalised_kept`, a tuple), ``None`` when no timepoint was cut or the timepoints
    keep different planes; ``kept_differs`` is true for that last case (some timepoint is cut, and no single list
    describes the dataset); ``kept_depth`` is the depth the files hold, the kept planes' count when cut, else
    ``z_planes`` (``None`` when unstated). The kept list is judged apart from ``z_planes``: timepoints that keep the
    same planes but state different acquired depths have a ``kept`` and no ``z_planes``.
    """
    timepoints = [m for m in ((record or {}).get("timepoints") or {}).values() if isinstance(m, dict)]
    out: dict = {}
    agreed = True
    for key in ("z_import", "z_planes", "z_step_um"):
        values = {json.dumps(m.get(key)) for m in timepoints}
        if len(values) > 1:
            out[key] = None
            agreed = False
        else:
            out[key] = timepoints[0].get(key) if timepoints else None
    kept_values = {json.dumps(m.get("z_plane_indices_kept")) for m in timepoints}
    if len(kept_values) > 1:
        out["kept"] = None
        out["kept_differs"] = any(normalised_kept(m.get("z_plane_indices_kept")) for m in timepoints)
        agreed = False
    else:
        out["kept"] = normalised_kept(timepoints[0].get("z_plane_indices_kept")) if timepoints else None
        out["kept_differs"] = False
    by_channel = {json.dumps(m.get("z_planes_by_channel"), sort_keys=True) for m in timepoints}
    if len(by_channel) > 1:
        out["z_planes_by_channel"] = None
        agreed = False
    else:
        out["z_planes_by_channel"] = timepoints[0].get("z_planes_by_channel") if timepoints else None
    out["kept_depth"] = _held_depth(out["kept"], out["z_planes"])
    out["agreed"] = agreed
    return out


#: Two calibrations (a pixel size, a Z step) this far apart, relative to the larger, are different: different
#: magnifications, or a step typed that the record does not state.
SCALE_TOLERANCE = 0.01


def scales_differ(a, b) -> bool:
    """Whether two stated calibrations *a* and *b* differ by more than :data:`SCALE_TOLERANCE` of the larger. ``False`` when
    either is ``None``: a value nobody stated differs from nothing. The one comparison Concatenate's join warnings and a
    whole-volume run's entered Z step share."""
    return a is not None and b is not None and abs(a - b) > SCALE_TOLERANCE * max(a, b)


def pixel_size_difference(axis: str, a: float, b: float) -> str:
    """The sentence for two datasets imaged at the pixel sizes *a* and *b*: Concatenate's and Merge Plates' alike."""
    return (f"The two datasets were imaged at different pixel sizes ({axis}: {a:g} and {b:g} µm per pixel). Their positions are "
            "kept as recorded, but intensities taken at different magnifications may not be comparable.")


def records_pixel_size_difference(first, second) -> str:
    """:func:`pixel_size_difference` for two whole records, or ``""``: every size one states against every size of the other.

    A size that is not stated differs from nothing, so a record without one says nothing here."""
    for axis in ("x", "y"):
        one, two = (sorted({s for s in _stated_pixel_sizes(record, axis, None) if s is not None}) for record in (first, second))
        for a in one:
            for b in two:
                if scales_differ(a, b):
                    return pixel_size_difference(axis, a, b)
    return ""


#: How closely the timepoints' pixel sizes, and a pixel's two sides, must agree for a reader that judges them for one
#: movie (relative to the larger): the Tracking page's units and the tracking step's record read the size with it.
PIXEL_SIZE_TOLERANCE = 0.001


def _stated_pixel_sizes(record, axis: str, timepoints) -> list:
    """The pixel size on *axis* that each timepoint states, ``None`` for one that states no usable size.

    *timepoints* ``None`` reads every timepoint the record holds; a list reads those tokens, in that order, and a token the
    record does not hold states nothing."""
    entries = (record or {}).get("timepoints") or {}
    chosen = (
        [m for m in entries.values() if isinstance(m, dict)]
        if timepoints is None
        else [entries.get(str(t)) if isinstance(entries.get(str(t)), dict) else None for t in timepoints]
    )
    sizes: list = []
    for metadata in chosen:
        pixel = (metadata or {}).get("pixel_size_um")
        value = pixel.get(axis) if isinstance(pixel, dict) else None
        usable = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
        sizes.append(float(value) if usable else None)
    return sizes


def dataset_pixel_size_um(record, timepoints=None, *, tolerance: float = 0.0) -> dict:
    """The dataset-level XY pixel size in micrometres, ``{"x": ..., "y": ...}``: for each axis the value every timepoint states,
    or ``None`` where none does, where a timepoint states none, or where they disagree. The one reader of the record's
    calibration for a run (the whole-volume path's anisotropy) and for the readers that follow it, so that
    "the pixel size of this dataset" has one meaning. A record with no timepoints reads as ``None`` on both axes.

    *timepoints* limits the reading to those tokens (every one of them must state a size); *tolerance* is how far apart,
    relative to the larger, two timepoints' sizes may be and still agree (0: exactly equal). The answer is the first
    timepoint's size."""
    out: dict = {}
    for axis in ("x", "y"):
        sizes = _stated_pixel_sizes(record, axis, timepoints)
        agree = bool(sizes) and None not in sizes and all(
            abs(size - sizes[0]) <= tolerance * max(size, sizes[0]) for size in sizes
        )
        out[axis] = sizes[0] if agree else None
    return out


def square_pixel_size_um(record, timepoints=None, *, tolerance: float = 0.0) -> float | None:
    """The one XY pixel size of a movie, in micrometres: :func:`dataset_pixel_size_um`'s ``x`` when ``y`` is stated and agrees
    with it within *tolerance*, else ``None`` (a pixel that is not square has no one size). What the Tracking page's
    units' **fallback** reads (:func:`review.features.tracking.units_compute.pixel_size_um`), for a tracking record that states no
    size: the Tracking page prefers the pixel size the tracking record states (``track_store.record_pixel_size``). A run's own size
    is :func:`recorded_pixel_size_um`, which is looser (no tolerance, no square requirement)."""
    both = dataset_pixel_size_um(record, timepoints, tolerance=tolerance)
    x, y = both["x"], both["y"]
    if x is None or y is None or abs(x - y) > tolerance * max(x, y):
        return None
    return x


def recorded_pixel_size_um(record, timepoints=None) -> float | None:
    """The XY pixel size the acquisition *record* states, as a run reads it: :func:`dataset_pixel_size_um`'s ``x`` (exactly equal
    over every timepoint of *timepoints*, or of the record when ``None``), ``None`` when the record is absent or states none. No
    tolerance and no check against ``y``. The one reader of the record's size for a run (``pipeline.zstack_volume.stated_scale``,
    the image browser's and the QC section's radius hints, the Spatial page's calibration) and for the tracking step
    (``pipeline.tracking.well_scales``, over the well's timepoints), so the step is scaled with the size the run was."""
    return None if record is None else dataset_pixel_size_um(record, timepoints)["x"]


def pixel_size_um_in_force(entered: float | None, recorded: float | None) -> float | None:
    """The XY pixel size a run uses: the typed ``--pixel_size_um`` when there is one, else the size the acquisition record
    holds (*recorded*, :func:`recorded_pixel_size_um`), ``None`` when neither states one. The one rule for the run's own
    measurements (``pipeline.zstack_volume.stated_scale``) and for the tracking step's scale (``pipeline.tracking.well_scales``), so
    the two cannot use different pixel sizes, and the Tracking page reads the size the step recorded. Unlike the Z step, a typed
    pixel size **wins** over the record (the Analyze field's tooltip: "Blank uses the one the acquisition record holds."). A typed
    value that is not a positive finite number counts as none."""
    usable = isinstance(entered, (int, float)) and not isinstance(entered, bool) and math.isfinite(entered) and entered > 0
    return float(entered) if usable else recorded


def timepoint_acquired_step(metadata):
    """The spacing between adjacent **acquired** planes one timepoint's entry states: ``z_step_acquired_um``, else, for an
    entry whose cut was never recorded (no ``z_plane_indices_kept``), ``z_step_um``, since a stack with no dropped plane
    stores the acquired spacing. The value as the entry holds it (``None`` when it states none, not validated): the one
    reading :func:`filter_record_to_planes` and :func:`um_per_plane_index` both start from."""
    step = metadata.get("z_step_acquired_um")
    if step is None and metadata.get("z_plane_indices_kept") is None:
        step = metadata.get("z_step_um")
    return step


def _acquired_z_step_um(record) -> float | None:
    """The spacing between adjacent **acquired** planes that every timepoint states (:func:`timepoint_acquired_step`), ``None``
    where one states none or they disagree."""
    timepoints = [m for m in ((record or {}).get("timepoints") or {}).values() if isinstance(m, dict)]
    values = set()
    for metadata in timepoints:
        step = timepoint_acquired_step(metadata)
        usable = isinstance(step, (int, float)) and not isinstance(step, bool) and math.isfinite(step) and step > 0
        values.add(float(step) if usable else None)
    return next(iter(values)) if len(values) == 1 and None not in values else None


def _stored_z_step_um(record) -> float | None:
    """The stored-plane step the record states (``dataset_z``'s ``z_step_um``), ``None`` when none is stated, the timepoints
    disagree or it is not a positive number (an uneven cut states none)."""
    step = dataset_z(record)["z_step_um"]
    return float(step) if isinstance(step, (int, float)) and not isinstance(step, bool) and math.isfinite(step) and step > 0 else None


def um_per_plane_index(record, entered: float | None = None) -> float | None:
    """Micrometres between two **original** plane indices, the one conversion every Z distance in the app is made with (the
    cell table's Z position, the 3-D segmentation's anisotropy and the track tables' distances), or ``None`` when neither
    the record nor *entered* says.

    The acquisition record always wins: its acquired step (``z_step_acquired_um``, :func:`timepoint_acquired_step`) is per
    original plane index whatever was cut, so an uneven cut gets micrometres too. *entered* (a typed ``--z_step_um``, the
    spacing between adjacent **stored** planes, as the Analyze field has always meant it) is used only when the record states
    no Z step at all, divided by the gap between the kept planes (``None`` when they are not evenly spaced: no one number
    is then the spacing). ``None`` too where the timepoints disagree about any Z key (:func:`dataset_z` says not
    ``agreed``), as far as the record's own step goes."""
    z = dataset_z(record)
    if z["agreed"]:
        acquired = _acquired_z_step_um(record)
        if acquired is not None:
            return acquired
    stored = _stored_z_step_um(record)
    stored = entered if stored is None else stored
    if stored is None:
        return None
    gap, _ = effective_z_step(1.0, z["kept"])
    return None if gap is None else stored / gap


#: Said when a typed Z step is not the one the record states; the record's is used (``{entered}`` and ``{recorded}``
#: are ``:g``-formatted micrometres).
ENTERED_Z_STEP_NOTE = "Z step {entered:g} µm entered; the acquisition record says {recorded:g} µm, which is used."


def entered_z_step_note(record, entered: float | None) -> str:
    """:data:`ENTERED_Z_STEP_NOTE` when *entered* differs (:func:`scales_differ`) from the Z step the record states (its stored
    step, else its acquired one, the figure the Analyze field is filled with), else ``""``."""
    recorded = _stored_z_step_um(record)
    recorded = um_per_plane_index(record) if recorded is None else recorded
    if entered is None or recorded is None or not scales_differ(entered, recorded):
        return ""
    return ENTERED_Z_STEP_NOTE.format(entered=entered, recorded=recorded)


def _timepoints(payload, issues):
    timepoints = payload.get("timepoints")
    if not isinstance(timepoints, dict):
        issues.append("timepoints must be an object keyed by exact filename tokens")
        return {}
    for token, metadata in timepoints.items():
        if not _text(token) or not isinstance(metadata, dict) or "started_at" not in metadata:
            issues.append(f"Invalid timepoint {token!r}: expected started_at or null")
            continue
        local_issues = []
        _axes(metadata, "pixel_size_um", lambda v: _number(v) and v > 0, local_issues)
        _axes(metadata, "tile_size_px", lambda v: type(v) is int and v > 0, local_issues)
        _axes(metadata, "declared_overlap_percent", lambda v: _number(v) and 0 <= v <= 100, local_issues)
        if metadata.get("z_step_um") is not None and not (_number(metadata["z_step_um"]) and metadata["z_step_um"] > 0):
            local_issues.append(f"Invalid z_step_um: {metadata['z_step_um']!r}")
        if metadata.get("z_planes") is not None and (type(metadata["z_planes"]) is not int or metadata["z_planes"] < 1):
            local_issues.append(f"Invalid z_planes: {metadata['z_planes']!r}")
        local_issues.extend(_z_issues(metadata))
        if "objective" not in metadata or (metadata["objective"] is not None and not _text(metadata["objective"])):
            local_issues.append("objective must be a nonempty name or null")
        if "start_reason" not in metadata or (metadata["start_reason"] is not None and not _text(metadata["start_reason"])):
            local_issues.append("start_reason must be a nonempty reason or null")
        missing = metadata.get("tiles_without_time")
        if type(missing) is not int or missing < 0:
            local_issues.append("tiles_without_time must be a nonnegative integer")
        source_index = metadata.get("source_timepoint_index")
        if source_index is not None and (type(source_index) is not int or source_index < 0):
            local_issues.append("source_timepoint_index must be a nonnegative integer or null")
        issues.extend(f"Timepoint {token!r}: {issue}" for issue in local_issues)
        start = metadata["started_at"]
        if start is None:
            continue
        try:
            if not isinstance(start, str) or "T" not in start:
                raise ValueError("An ISO 8601 datetime is required")
            datetime.fromisoformat(start.replace("Z", "+00:00"))
        except ValueError:
            issues.append(f"Invalid absolute acquisition start for {token!r}: {start!r}")
    return timepoints


def _tiles(payload, sources, timepoints, issues):
    tiles = payload.get("tiles")
    if not isinstance(tiles, list):
        issues.append("tiles must be a list of well/field/timepoint positions")
        return
    seen = set()
    used_times = set()
    required = {"well", "field", "timepoint", "mosaic_xy_px", "stage_xy_um"}
    for index, tile in enumerate(tiles):
        if not isinstance(tile, dict) or not required <= set(tile):
            issues.append(f"Tile {index} is missing its identity or nullable positions")
            continue
        well, field, token = (tile[key] for key in ("well", "field", "timepoint"))
        if not all(_text(v) for v in (well, field, token)):
            issues.append(f"Tile {index} requires nonempty well/field/timepoint tokens")
            continue
        if canonical_well_label(well) != well:
            issues.append(f"Tile {index} well {well!r} must be a canonical plate label")
        key = well, field, token
        if "acquired_at" in tile or "started_at" in tile:
            issues.append(f"Tile {key!r} must use its timepoint's shared acquisition time")
        if key in seen:
            issues.append(f"Duplicate tile identity {key!r}")
        seen.add(key)
        used_times.add(token)
        if token not in timepoints:
            issues.append(f"Tile {key!r} names an undeclared timepoint")
        for position in ("mosaic_xy_px", "stage_xy_um"):
            if not _position(tile[position]):
                issues.append(f"Tile {key!r} has an invalid {position}")
        source = tile.get("source_file")
        if source is not None and (not _text(source) or source not in sources):
            issues.append(f"Tile {key!r} names an undeclared source_file")
    for token in set(timepoints) - used_times:
        issues.append(f"Timepoint {token!r} has no recorded tiles")


def validate_record(payload) -> AcquisitionValidation:
    """Validate schema and units; unsupported versions are not read as version 1.

    ISO timestamps retain their offset or lack of one. A missing timezone is
    not converted into UTC; consumers must establish clock comparability.
    Additional provenance keys survive round trips without being discarded.
    """
    issues = []
    if not isinstance(payload, dict):
        return AcquisitionValidation(("The acquisition record must be a JSON object",))
    version = payload.get("format_version")
    if type(version) is not int or version != FORMAT_VERSION:
        issues.append(f"Unsupported acquisition format_version {version!r}; expected {FORMAT_VERSION}")
    sources = payload.get("source_files")
    if not isinstance(sources, list) or not all(_text(v) for v in sources):
        issues.append("source_files must be a list of nonempty names")
        sources = []
    elif len(set(sources)) != len(sources):
        issues.append("source_files contains duplicate names")
    if any(key in payload for key in ("pixel_size_um", "tile_size_px", "objective", "declared_overlap_percent")):
        issues.append("Calibration belongs to each timepoint, not the dataset")
    timepoints = _timepoints(payload, issues)
    _tiles(payload, sources, timepoints, issues)
    return AcquisitionValidation(tuple(issues))


def _require_valid(payload):
    validation = validate_record(payload)
    if not validation.ok:
        raise AcquisitionRecordError("; ".join(validation.issues))


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AcquisitionRecordError(f"Duplicate JSON key {key!r}")
        result[key] = value
    return result


def read_record(dataset_dir: str | Path) -> dict | None:
    """Return absent as None; corrupt or unsupported metadata is an explicit error."""
    return read_record_file(record_path(dataset_dir))


def publication_marker(path: str | Path) -> Path:
    return Path(path).with_name("acquisition.pending.json")


def parse_record_text(text: str, *, source="record") -> dict:
    """Parse and validate record text strictly (duplicate keys, malformed JSON and invalid
    content all raise :class:`AcquisitionRecordError`), without the publication-marker check.

    A resumed conversion reads the record its interrupted predecessor left, while the
    marker is still present, so it cannot go through :func:`read_record_file`; it must
    still be as strict as that is.
    """
    try:
        payload = json.loads(text, object_pairs_hook=_json_object)
    except ValueError as error:
        raise AcquisitionRecordError(f"Cannot read {source}: {error}") from error
    _require_valid(payload)
    return payload


def read_record_file(path: str | Path) -> dict | None:
    """Explicit-file API; incomplete publication is never read as absent."""
    path = Path(path)
    if publication_marker(path).exists():
        raise AcquisitionRecordError(f"Acquisition publication is incomplete in {path.parent}; resume the conversion")
    try:
        with path.open(encoding="utf-8") as stream:
            payload = json.load(stream, object_pairs_hook=_json_object)
    except FileNotFoundError:
        return None
    except (ValueError, OSError) as error:
        raise AcquisitionRecordError(f"Cannot read {path}: {error}") from error
    _require_valid(payload)
    return payload


def write_record(dataset_dir: str | Path, payload) -> None:
    """Validate before the atomic replacement; failures preserve the old record."""
    write_record_file(record_path(dataset_dir), payload)


def write_record_file(path: str | Path, payload) -> None:
    """Explicit-file writer; the publisher clears its guard only after this."""
    _require_valid(payload)
    write_json_atomic(Path(path), payload)


def _archive_tiles(path, well, fields, sep, issues) -> set[tuple[str, str, str]] | None:
    actual = set()
    try:
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if not is_run_input_member(name):
                    continue
                tokens = Path(name).stem.split(sep)
                if len(tokens) != len(fields):
                    issues.append(f"{path.name}: image {name!r} does not match the filename schema")
                    continue
                identity = dict(zip(fields, tokens))
                if canonical_well_label(identity["well"]) != well:
                    issues.append(f"{path.name}: image {name!r} names a different well")
                    continue
                actual.add((well, identity["fov"], identity["timepoint"]))
    except (zipfile.BadZipFile, OSError) as error:
        issues.append(f"Cannot inspect archive {path.name}: {error}")
        return None
    return actual


def validate_against_archives(dataset_dir: str | Path, payload, *,
                              schema=DEFAULT_SCHEMA, sep=DEFAULT_SEP) -> AcquisitionValidation:
    """Compare full well/field/timepoint coverage using ZIP headers, never pixels.

    Channel planes share a tile identity. Opaque field/timepoint tokens retain
    exact spelling; metadata-only members and macOS sidecars are ignored using
    the pipeline's input-member predicate. Unreadable archives are reported and
    their field coverage is not fabricated as an empty set.
    """
    return validate_record_paths(well_archives(Path(dataset_dir) / "in"), payload,
                                 schema=schema, sep=sep)


def validate_record_paths(paths, payload, *, schema=DEFAULT_SCHEMA, sep=DEFAULT_SEP):
    validation = validate_record(payload)
    if not validation.ok:
        return validation
    fields = parse_schema(schema)
    schema_errors = validate_schema(fields, required=("well", "fov", "timepoint"))
    if schema_errors or not _text(sep):
        return AcquisitionValidation(tuple(schema_errors or ["Filename separator must be nonempty"]))
    issues = []
    actual = set()
    archive_wells = set()
    unreadable = set()
    for path in sorted(paths):
        well = canonical_well_label(path.stem)
        if well is None:
            issues.append(f"Archive {path.name!r} does not name a plate well")
            continue
        if well in archive_wells:
            issues.append(f"Multiple archives name well {well}")
        archive_wells.add(well)
        sites = _archive_tiles(path, well, fields, sep, issues)
        if sites is None:
            unreadable.add(well)
        else:
            actual.update(sites)
    recorded = {(tile["well"], tile["field"], tile["timepoint"]) for tile in payload["tiles"]}
    recorded_wells = {site[0] for site in recorded}
    for well in sorted(recorded_wells - archive_wells):
        issues.append(f"Record names absent well archive {well}")
    for well in sorted(archive_wells - recorded_wells):
        issues.append(f"Record is missing well archive {well}")
    for key in sorted(recorded - actual):
        if key[0] not in unreadable:
            issues.append(f"Record names absent tile {key!r}")
    for key in sorted(actual - recorded):
        issues.append(f"Record is missing tile {key!r}")
    return AcquisitionValidation(tuple(issues))


def filter_record_to_archives(dataset_dir, payload, *, schema=DEFAULT_SCHEMA, sep=DEFAULT_SEP):
    """Keep exact published identities; retain the acquisition's shared clock."""
    return filter_record_to_paths(well_archives(Path(dataset_dir) / "in"), payload,
                                  schema=schema, sep=sep)


def filter_record_to_paths(paths, payload, *, schema=DEFAULT_SCHEMA, sep=DEFAULT_SEP):
    paths = tuple(paths)
    import copy
    fields = parse_schema(schema)
    actual = set()
    issues = []
    for path in sorted(paths):
        well = canonical_well_label(path.stem)
        sites = _archive_tiles(path, well, fields, sep, issues)
        if sites is not None:
            actual.update(sites)
    if issues:
        raise AcquisitionRecordError("; ".join(issues))
    result = copy.deepcopy(payload)
    result["tiles"] = [tile for tile in result["tiles"]
                       if (tile["well"], tile["field"], tile["timepoint"]) in actual]
    tokens = {tile["timepoint"] for tile in result["tiles"]}
    result["timepoints"] = {token: data for token, data in result["timepoints"].items()
                            if token in tokens}
    sources = {tile["source_file"] for tile in result["tiles"] if "source_file" in tile}
    result["source_files"] = [name for name in result["source_files"] if name in sources]
    if "source_file_stats" in result:
        result["source_file_stats"] = {name: data for name, data in result["source_file_stats"].items()
                                       if name in sources}
    validation = validate_record_paths(paths, result, schema=schema, sep=sep)
    if not validation.ok:
        raise AcquisitionRecordError("; ".join(validation.issues))
    return result


def filter_record_to_planes(record, kept) -> dict:
    """*record* cut to the Z-planes *kept* (original 0-based indices), as a copy.

    Only a timepoint whose stacks are stored as stacks (``z_import`` ``"kept"``) holds planes to cut; a
    projected one holds one image per field whatever was cut, and one with no Z is untouched. For each such
    timepoint ``z_plane_indices_kept`` becomes the intersection of what it held (``None`` is every plane,
    ``range(z_planes)``; the deepest channel's depth when ``z_planes`` is not stated) with *kept*, and the step is
    recomputed by :func:`record_plane_cut` from ``z_step_acquired_um``, the source's own spacing, which the cut
    leaves alone. Because *kept* and what a timepoint held are both original indices, cutting a cut record again
    composes: the second cut removes only what is still held, and a cut that removes nothing changes nothing
    (``None`` stays ``None``). A cut that leaves a timepoint no plane is refused. A timepoint whose depth cannot
    be known at all keeps no claim about its step: ``z_step_um`` is ``None`` and says why.
    """
    import copy
    wanted = {int(i) for i in kept}
    result = copy.deepcopy(record)
    for token, metadata in (result.get("timepoints") or {}).items():
        if metadata.get("z_import") != "kept":
            continue
        held = metadata.get("z_plane_indices_kept")
        if held is None:
            depth = metadata.get("z_planes")
            if type(depth) is not int:
                depths = list((metadata.get("z_planes_by_channel") or {}).values())
                depth = max(depths) if depths else None
            if depth is None:
                # The depth is not uniform and no channel states one: what was held cannot be intersected.
                metadata["z_step_um"] = None
                metadata["z_step_reason"] = "the stacks' depth was not uniform, so the kept planes' spacing is unknown"
                continue
            held = list(range(depth))
        now = [i for i in held if i in wanted]
        if now == held:
            continue
        if not now:
            raise AcquisitionRecordError(
                f"The Z-planes kept ({plane_list(i + 1 for i in wanted)}) leave timepoint {token!r} "
                f"no plane: it holds {plane_list(i + 1 for i in held)}.")
        # An uncut record states one spacing, the source's own, and has nothing yet in the acquired key.
        metadata["z_step_acquired_um"] = timepoint_acquired_step(metadata)
        record_plane_cut(metadata, now, z_import="kept")
    return result


#: A timepoint's calibration: what the image files state about scale and tiling, as opposed to its clock.
#: A different Z spacing is a different calibration (the merged timepoint can state one), so the two Z step keys
#: join the xy ones, but only as a conflict between two *known* values (:data:`_Z_STEP_KEYS`).
_CALIBRATION_KEYS = frozenset({"pixel_size_um", "tile_size_px", "objective", "declared_overlap_percent",
                               "z_step_um", "z_step_acquired_um"})

#: The Z spacing keys. Unlike the xy calibration, an unstated spacing (``None``, or a record written before the key)
#: is unknown on that side rather than a disagreement: two different known steps refuse, a known one against an
#: unknown one merges, and the merged timepoint states none (``source_records`` keeps what each said).
_Z_STEP_KEYS = frozenset({"z_step_um", "z_step_acquired_um"})

#: What was done to Z at import, per timepoint. Two plates may differ in any of these and still be joined: a
#: depth difference is warned about (:func:`z_record_differences`), never refused, and a key absent from one record
#: (written before the Z keys existed) is unknown on that side rather than a conflict. In a merged timepoint each
#: that differs is ``None`` (unknown for the plate as a whole); ``source_records`` keeps both originals.
_Z_RECORD_KEYS = frozenset({"z_planes", "z_planes_by_channel", "z_import", "z_plane_indices_kept", "z_step_reason"})


def depth_difference(depth1, depth2) -> str | None:
    """The sentence for two datasets that hold different numbers of Z-planes, in dataset terms; ``None`` when they
    agree or either does not state a depth (unknown is never a difference, and ``None`` is never printed)."""
    if depth1 is None or depth2 is None or depth1 == depth2:
        return None
    return f"Dataset 1 has {planes_phrase(depth1)} and dataset 2 has {planes_phrase(depth2)}."


def z_record_differences(first, second, *, depths=None, step_at=None) -> list[str]:
    """The sentences a join of two datasets shows when their Z records differ, in dataset terms.

    The one rule Merge Plates and Concatenate both word: a different depth, stacks kept on one side and max-projected
    on the other, and a Z step stated for one dataset only. Only what both datasets state is compared: a record with no
    depth (one written before the Z keys, or a plate whose timepoints disagree) is unknown, so it never produces a
    sentence, and ``None`` is never printed. A dataset with no record at all (a raw one) states nothing, except what
    *depths* and *step_at* supply for it. Depth is what a dataset *holds* (the kept planes' count when it was cut), the
    same count the page shows for it.

    *depths*, a pair, replaces each record's own held depth (Concatenate reads it from the images of a dataset that has
    no record). *step_at*, a pair of steps in micrometres (``None`` for unstated), replaces each record's dataset-wide
    step: Concatenate compares the join point, dataset 1's last timepoint against dataset 2's first, because its datasets
    may keep a different step per timepoint. With *step_at* the one-sided step is worded as a fact about the join (a joined record keeps every timepoint's own
    step, so only the join's two timepoints are in question), not as the merged record's.
    """
    if depths is None and (first is None or second is None):
        return []
    one = dataset_z(first) if first is not None else None
    two = dataset_z(second) if second is not None else None
    depth1, depth2 = depths if depths is not None else (one["kept_depth"], two["kept_depth"])
    sentences = []
    depth_sentence = depth_difference(depth1, depth2)
    if depth_sentence:
        sentences.append(depth_sentence)
    kept1, kept2 = (one or {}).get("z_import"), (two or {}).get("z_import")
    if kept1 is not None and kept2 is not None and kept1 != kept2:
        if kept1 == "kept":
            sentences.append("Dataset 1's stacks were kept and dataset 2's were max-projected at import, so dataset "
                             "2's wells will be measured on projections whatever Analyze is asked.")
        else:
            sentences.append("Dataset 1's stacks were max-projected at import and dataset 2's were kept, so dataset "
                             "1's wells will be measured on projections whatever Analyze is asked.")
    step1, step2 = step_at if step_at is not None else ((one or {}).get("z_step_um"), (two or {}).get("z_step_um"))
    if (step1 is None) != (step2 is None):
        known, unknown_depth = (1, depth2) if step1 is not None else (2, depth1)
        if unknown_depth != 1:  # a one-plane plate has no spacing to state
            step = step1 if step1 is not None else step2
            if step_at is not None:
                sentences.append(f"The Z step ({step:g} µm) is recorded at the join for dataset {known} only.")
            else:
                sentences.append(f"The Z step ({step:g} µm) is recorded for dataset {known} only, so the merged "
                                 "record states none.")
    return sentences


def merge_plate_records(first, second, well_map) -> dict | None:
    """Combine wells only when their shared timepoint metadata agrees."""
    import copy
    if first is None and second is None:
        return None
    if first is None or second is None:
        raise AcquisitionRecordError("Merge Plates requires both acquisition records or neither; one input has no record")
    for token in first["timepoints"].keys() & second["timepoints"].keys():
        left, right = first["timepoints"][token], second["timepoints"][token]
        differences = sorted(
            key for key in left.keys() | right.keys()
            if key != "source_timepoint_index" and key not in _Z_RECORD_KEYS and left.get(key) != right.get(key)
            and (key not in _Z_STEP_KEYS or (left.get(key) is not None and right.get(key) is not None)))
        if differences and set(differences) <= _CALIBRATION_KEYS:
            # Same clock, different calibration: one source stated a scale or tile size the other did not
            # (or another one). The merged record can describe only one per timepoint, and taking the known
            # value would claim it for tiles whose file never stated it — so refuse, saying what differs.
            detail = "; ".join(f"{key}: {left.get(key)} against {right.get(key)}" for key in differences)
            raise AcquisitionRecordError(
                f"Merge Plates: the two datasets' records disagree about the calibration of timepoint {token!r} "
                f"({detail}), and a merged record can state only one. An unknown value means a source file did "
                "not record it: convert both from files that state it, or merge datasets with matching "
                "calibration.")
        if differences:
            raise AcquisitionRecordError(
                f"Merge Plates: acquisition metadata conflicts at {token!r}: {', '.join(differences)}. "
                "Use Concatenate for successive acquisitions of the same wells.")
    result = new_record()
    result["source_records"] = [copy.deepcopy(first), copy.deepcopy(second)]
    for ordinal, payload in enumerate((first, second), 1):
        prefix = f"dataset{ordinal}/"
        result["source_files"].extend(prefix + name for name in payload["source_files"])
        for token, metadata in payload["timepoints"].items():
            if token not in result["timepoints"]:
                result["timepoints"][token] = copy.deepcopy(metadata)
            else:
                merged = result["timepoints"][token]
                merged["source_timepoint_index"] = None
                held = [_held_depth(normalised_kept(m.get("z_plane_indices_kept")), m.get("z_planes"))
                        for m in (merged, metadata)]
                kept_both = merged.get("z_import") == metadata.get("z_import") == "kept"
                stated = any(m.get(key) is not None for m in (merged, metadata) for key in _Z_STEP_KEYS)
                for key in _Z_RECORD_KEYS | _Z_STEP_KEYS:
                    if merged.get(key) != metadata.get(key):
                        merged[key] = None
                if kept_both and merged.get("z_step_um") is None and merged.get("z_step_reason") is None:
                    # Two kept plates that state their step differently (or one not at all) leave a null step the
                    # two reasons no longer explain; say so rather than leave it indistinguishable from "not computed".
                    merged["z_step_reason"] = MERGED_Z_STEP_REASON if stated else NO_Z_STEP
                if held[0] != held[1]:
                    # The wells hold different numbers of planes (one cut, say): the acquired depth would state
                    # the deeper plate's for wells holding fewer, so it is unknown here too.
                    merged["z_planes"] = None
        for original in payload["tiles"]:
            tile = copy.deepcopy(original)
            if ordinal == 2:
                tile["well"] = well_map.get(tile["well"], tile["well"])
            if "source_file" in tile:
                tile["source_file"] = prefix + tile["source_file"]
            result["tiles"].append(tile)
    validation = validate_record(result)
    if not validation.ok:
        raise AcquisitionRecordError("; ".join(validation.issues))
    return result


def concatenate_records(first, second, *, relabel, offset_hours: float, gap_hours: float,
                        gap_source: str) -> dict | None:
    """The record of two acquisitions placed one after the other.

    Dataset 1's timepoints keep their tokens; dataset 2's are renamed by
    *relabel* (the same shift the images' filenames got), so a tile's
    identity matches the member it describes. Every timepoint keeps its own
    calibration and its own absolute start, and every tile keeps its own
    positions, because a plate put back on the stage does not sit where it
    did. The gap the user chose and where it came from are written beside
    them. Both records or neither: with one missing the merged timepoints
    could not all be described, so the caller says so and writes none.
    """
    import copy
    if first is None and second is None:
        return None
    if first is None or second is None:
        raise AcquisitionRecordError(
            "Concatenate carries acquisition records only when both datasets have one")
    result = new_record()
    result["concatenations"] = (list(first.get("concatenations", []))
                                + list(second.get("concatenations", []))
                                + [{"gap_hours": gap_hours, "gap_source": gap_source,
                                    "offset_hours": offset_hours}])
    for ordinal, payload in enumerate((first, second), 1):
        prefix = f"dataset{ordinal}/"
        result["source_files"].extend(prefix + name for name in payload["source_files"])
        for key in ("source_file_stats", "clock_source_file_stats"):
            if key in payload:
                result.setdefault(key, {}).update(
                    {prefix + name: copy.deepcopy(data) for name, data in payload[key].items()})
        rename = (lambda token: token) if ordinal == 1 else relabel
        for token, metadata in payload["timepoints"].items():
            new_token = rename(token)
            if new_token in result["timepoints"]:
                raise AcquisitionRecordError(
                    f"Timepoint {new_token!r} would exist twice after the merge")
            result["timepoints"][new_token] = copy.deepcopy(metadata)
        for original in payload["tiles"]:
            tile = copy.deepcopy(original)
            tile["timepoint"] = rename(tile["timepoint"])
            if "source_file" in tile:
                tile["source_file"] = prefix + tile["source_file"]
            result["tiles"].append(tile)
    validation = validate_record(result)
    if not validation.ok:
        raise AcquisitionRecordError("; ".join(validation.issues))
    return result
