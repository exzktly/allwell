"""The Motility view's numbers: how fast tracks move, how straight they go, how far they drift, and where they went.

Qt-free; a function of the collected wells (``collect.WellData``) and the view's three settings, so the figure, the
caption and a test read the same numbers. Every function leaves out first the tracks with no included cell
(``any_included`` false), and a *kept* track is then one seen in at least the box's minimum of frames.

**A step counts** when the cell is not its track's first, its predecessor is the track's previous cell at the previous
timepoint index (so a step across a skipped timepoint never counts), and both cells are included. A track's first cell
is therefore never counted: for a daughter its step is the jump from its mother, which is no part of the daughter's
path (rule of rows H2 and §5.3). A daughter that does not move after birth has speed 0.0.

**The well is the unit.** A group's speed and straightness are :func:`divisions_compute.group_value` over its wells'
*medians*, and its displacement curve is the mean of its wells' curves at the lags every well has
(:func:`divisions_compute.group_curve`): never a pool of tracks, so a well of ten tracks counts as much as one of one.
Not computed is never 0: a well with no speed has ``None``, and is written as such where it would have been drawn.

**Units** come from row H4 (``units_compute``): a length in µm only when every drawn well has a pixel size, a time in
hours only when every drawn well has hours (:func:`page_units`), so one figure never mixes two units under one label.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from pipeline import track_tables
from review.features.tracking import units_compute
from review.features.tracking.divisions_compute import group_curve, group_value
from review.features.tracking.traces_compute import sample_keys
from review.features.tracking.time_compute import frames_seen

#: How many paths a group draws (the focused one is added to them).
MAX_PATHS = 60


# --- Units ------------------------------------------------------------------------------------------------------


# ``page_units`` is the page's one definition (``_units_page``), kept under its old name for this view's
# callers.
from review.features.tracking._units_page import page_units  # noqa: E402,F401


# --- Tracks, speeds and straightness ----------------------------------------------------------------------------


def kept_tracks(well, min_steps: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``(seen, kept)``: the well's per-track rows with at least one included cell, and those of them spanning at
    least *min_steps* frames (:func:`frames_seen` of ``steps``, the last timepoint index minus the first: the length
    a cell cycle has). A one-frame track (``steps`` 0) has no speed and is kept only by a box of 0, which draws it as a mark
    (``lone:``); a box of 1 frame or more leaves it out, as in Traces. A track whose ``steps`` is not known is neither: it is not counted as short."""
    table = well.table
    seen = table[table["any_included"].astype(bool).to_numpy() & table["steps"].notna().to_numpy()]
    steps = seen["steps"].astype("float64").to_numpy()
    return seen, seen[((steps >= 1) | (min_steps <= 0)) & (frames_seen(steps) >= min_steps)]


def counted_steps(cells: pd.DataFrame) -> pd.DataFrame:
    """The cells sorted by track and timepoint index, with ``counted``: whether the cell's step from the cell before it
    belongs to its track's path (module docstring)."""
    c = cells.sort_values(["track_id", "index"], kind="stable").reset_index(drop=True)
    if c.empty:
        return c.assign(counted=pd.Series(dtype=bool))
    track, index = c["track_id"].to_numpy(), c["index"].to_numpy()
    included = c["included"].to_numpy(dtype=bool)
    same = np.r_[False, track[1:] == track[:-1]]
    adjacent = np.r_[False, (index[1:] - index[:-1]) == 1]
    both = np.r_[False, included[1:] & included[:-1]]
    return c.assign(counted=same & adjacent & both & c["step_px"].notna().to_numpy())


def track_speeds(well, min_steps: int, *, three_d: bool = False) -> pd.Series:
    """The mean ``step_px`` of each kept track's counted steps, by ``track_id``, in pixels per frame.

    With *three_d* (the page's units say a whole-volume run's distances are in 3-D, ``Units.distances_3d``) and a well whose
    cells have their ``step_um``, the mean of that instead, in micrometres per frame, named ``mean_step_um`` so that
    ``units_compute.to_display`` does not scale it again. A kept track with no counted step has no entry: it was not measured,
    which is not a speed of 0.
    """
    _seen, kept = kept_tracks(well, min_steps)
    c = counted_steps(well.cells)
    c = c[c["counted"].to_numpy(dtype=bool) & c["track_id"].isin(kept["track_id"].astype("int64")).to_numpy()]
    column, name = ("step_um", "mean_step_um") if three_d and "step_um" in c.columns else ("step_px", "mean_step_px")
    return c.groupby("track_id")[column].mean().rename(name).astype("float64")


def track_straightness(well, min_steps: int) -> pd.Series:
    """The table's ``straightness`` of each kept track with every cell included, by ``track_id``; a track with an
    excluded cell, or that did not move, has none."""
    _seen, kept = kept_tracks(well, min_steps)
    kept = kept[kept["all_included"].astype(bool).to_numpy()]
    out = pd.Series(kept["straightness"].astype("float64").to_numpy(), index=kept["track_id"].astype("int64").to_numpy(),
                    name="straightness")
    return out.dropna()


def display_speeds(speeds: pd.Series, units) -> tuple[pd.Series, str]:
    """*speeds* (pixels per frame) in the page's unit through row H4's ``to_display``, and its axis label."""
    shown, labels = units_compute.to_display(pd.DataFrame({speeds.name or "mean_step_px": speeds}), units)
    return shown["speed"], labels["speed"]


def median_or_none(values) -> float | None:
    """The median of *values*, and ``None``, never 0, when there is none."""
    have = [float(v) for v in values if pd.notna(v)]
    return float(statistics.median(have)) if have else None


# --- Displacement ----------------------------------------------------------------------------------------------


def effective_lag(well, max_lag_steps: int) -> int:
    """The longest lag the well's curve is computed to: the box's, but never beyond half the movie, and at least 1."""
    return max(1, min(int(max_lag_steps), (len(well.timepoints) - 1) // 2))


def well_msd(well, msd_min_steps: int, max_lag_steps: int, units=None) -> pd.DataFrame:
    """``track_tables.mean_squared_displacement`` of the included cells of the tracks seen in at
    least *msd_min_steps* frames (:func:`kept_tracks`; this box is a track's length too, so it counts as the other
    does), to :func:`effective_lag`: columns ``lag`` (frames), ``msd_px2`` and ``n_tracks`` (kept in the data, not drawn); with
    *units* whose distances are 3-D (``Units.distances_3d``) and cells that hold ``z_index``, ``msd_um2`` too, in three dimensions."""
    _seen, kept = kept_tracks(well, msd_min_steps)
    cells = well.cells
    cells = cells[cells["included"].to_numpy(dtype=bool) & cells["track_id"].isin(kept["track_id"].astype("int64")).to_numpy()]
    scales = {}
    if units is not None and units.distances_3d and "z_index" in cells.columns:
        scales = {"um_per_px": units.um_per_px, "um_per_plane_index": units.um_per_plane_index}
    return track_tables.mean_squared_displacement(cells, well_timepoints=well.timepoints,
                                                  max_lag=effective_lag(well, max_lag_steps), **scales)


def display_msd(msd: pd.DataFrame, units) -> tuple[np.ndarray, np.ndarray, tuple] | None:
    """``(lag, msd, lags_in_frames)`` of *msd* in the page's units, the lags that have a value only; ``None`` when none
    has. The frame lags are what wells are matched on."""
    have = msd["msd_px2"].notna().to_numpy()
    if not have.any():
        return None
    frames = msd["lag"].to_numpy(dtype="int64")[have]
    if units.distances_3d and "msd_um2" in msd.columns:     # computed in 3-D already, in micrometres squared
        values = msd["msd_um2"].to_numpy(dtype="float64")[have]
    else:
        values = units_compute.scale_msd(msd["msd_px2"].to_numpy()[have], units)
    return units_compute.scale_lag(frames, units), values, tuple(int(f) for f in frames)


# --- Paths -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PathLine:
    """One track's path from its own start: ``x`` and ``y`` in the page's length unit with a NaN wherever the path is
    broken (a step the rules do not allow, or a cell not included), and the timepoint token of each finite vertex."""

    key: tuple
    x: np.ndarray
    y: np.ndarray
    timepoints: tuple

    @property
    def pieces(self) -> int:
        """How many unbroken pieces the path is drawn in."""
        finite = np.isfinite(self.x)
        return int(np.sum(finite & ~np.r_[False, finite[:-1]]))


def _track_path(well_name: str, track_id: int, piece: pd.DataFrame, tokens, scale: float) -> PathLine:
    """The path of one track's cells (*piece*, sorted by index): each cell's corrected position minus the track's first
    included cell's, times *scale*, with the excluded cells left out and a break where two drawn cells are not
    consecutive. The path starts at the cross: its first drawn cell is its origin, whether or not the track's own first
    cell was excluded."""
    shown = piece[piece["included"].to_numpy(dtype=bool)]
    row0, col0 = (shown["corrected_row_px"].to_numpy(dtype="float64")[0],
                  shown["corrected_col_px"].to_numpy(dtype="float64")[0])
    index = shown["index"].to_numpy(dtype="int64")
    x = (shown["corrected_col_px"].to_numpy(dtype="float64") - col0) * scale
    y = (shown["corrected_row_px"].to_numpy(dtype="float64") - row0) * scale
    token = [tokens[i] for i in index]
    cut = np.flatnonzero(np.diff(index) != 1) + 1 if len(index) else np.array([], dtype=int)
    return PathLine((well_name, int(track_id)), np.insert(x, cut, np.nan), np.insert(y, cut, np.nan), tuple(token))


def paths(wells, groups, units: dict, *, min_steps: int, max_paths: int = MAX_PATHS,
          focus=None) -> tuple[dict, dict]:
    """``(paths, kept)``: per group (``[(name, [wells])]``) at most *max_paths* of its kept tracks, sampled as the Traces
    view samples its lines (:func:`traces_compute.sample_keys`, seeded by the group's own keys), with the focused track
    added when it is one of them; and how many kept tracks each group has.

    Each path is a :class:`PathLine` from the track's own start, in the page's length unit, broken where a step is not
    allowed. *units* is :func:`page_units`'s.
    """
    out: dict = {}
    count: dict = {}
    for name, members in groups:
        usable = [w for w in members if w in wells and wells[w].status.kind == "usable"]
        if not usable:
            continue
        keys = sorted((w, int(t)) for w in usable for t in kept_tracks(wells[w], min_steps)[1]["track_id"])
        drawn = sample_keys(keys, max_paths)
        if focus is not None and tuple(focus) in keys and tuple(focus) not in drawn:
            drawn.append(tuple(focus))
        count[name] = len(keys)
        lines = []
        for well in usable:
            ids = {t for w, t in drawn if w == well}
            if not ids:
                continue
            wd = wells[well]
            cells = wd.cells[wd.cells["track_id"].isin(ids)].sort_values(["track_id", "index"], kind="stable")
            scale = units[well].um_per_px or 1.0
            for track, piece in cells.groupby("track_id", sort=True):
                lines.append(_track_path(well, int(track), piece, wd.timepoints, scale))
        out[name] = lines
    return out, count


# --- The whole view ---------------------------------------------------------------------------------------------


@dataclass
class MotilityData:
    """What the Motility view draws, over the usable wells of the groups.

    ``group_wells`` holds each group with a usable well and those wells; the per-well dictionaries are keyed by well.
    ``speed`` and ``straightness`` are the wells' ``{track_id: value}`` series (speeds in the page's unit), ``*_median``
    each well's median (``None`` for a well with none) and ``*_value`` each group's :func:`group_value` over those
    medians; ``first_timepoint`` is each well's ``{track_id: first timepoint token}``, what a click on a track's point
    opens; ``n_speed`` and ``n_straightness`` are each group's tracks behind its value. ``msd`` is a well's curve as
    :func:`display_msd` gives it and ``msd_curve`` a group's mean of them.     ``lag_steps`` is the shortest lag any well's curve reached and the lag asked for; ``lag_reach`` the shortest, the
    longest and how many wells fall short of the longest. ``paths`` and ``path_kept`` are :func:`paths`'s. ``counts`` has ``all`` (tracks with an included cell), ``kept`` (long enough for speed and
    straightness) and ``msd_kept``, each over the whole selection with each well counted once.
    """

    group_wells: dict = field(default_factory=dict)
    speed: dict = field(default_factory=dict)
    straightness: dict = field(default_factory=dict)
    speed_median: dict = field(default_factory=dict)
    straightness_median: dict = field(default_factory=dict)
    speed_value: dict = field(default_factory=dict)
    straightness_value: dict = field(default_factory=dict)
    n_speed: dict = field(default_factory=dict)
    n_straightness: dict = field(default_factory=dict)
    first_timepoint: dict = field(default_factory=dict)
    msd: dict = field(default_factory=dict)
    msd_curve: dict = field(default_factory=dict)
    paths: dict = field(default_factory=dict)
    path_kept: dict = field(default_factory=dict)
    counts: dict = field(default_factory=lambda: {"all": 0, "kept": 0, "msd_kept": 0})
    speed_label: str = "Speed"
    length_unit: str = "px"
    lag_steps: tuple = (0, 0)
    lag_reach: tuple = (0, 0, 0)
    drift_corrected: bool = True
    units: dict = field(default_factory=dict)

    def one_well(self) -> bool:
        """Whether any drawn group's value, in the speed or the straightness panel, was made from one well."""
        return any(v[2] == 1 for values in (self.speed_value, self.straightness_value) for v in values.values())

    def bar_ns(self) -> list[int]:
        """How many wells each drawn bar, in the speed and the straightness panel, is made from."""
        return [v[2] for values in (self.speed_value, self.straightness_value) for v in values.values() if v[2]]

    def sampled(self) -> bool:
        """Whether any group has more kept tracks than it draws paths for."""
        return any(kept > MAX_PATHS for kept in self.path_kept.values())

    def lag_capped(self) -> bool:
        """Whether the displacement is drawn to a shorter lag than the box asked for in at least one well."""
        drawn, asked = self.lag_steps
        return 0 < drawn < asked


def collect_motility(wells: dict, groups, *, min_steps: int, msd_min_steps: int, max_lag_steps: int,
                     in_hours: bool = True, focus=None) -> MotilityData:
    """The :class:`MotilityData` of the usable wells of *groups* (``[(name, [wells])]``) in *wells* (``collect``'s
    ``{well: WellData}``)."""
    data = MotilityData()
    for name, members in groups:
        usable = [w for w in members if w in wells and wells[w].status.kind == "usable"]
        if usable:
            data.group_wells[name] = usable
    drawn = dict.fromkeys(w for ms in data.group_wells.values() for w in ms)
    data.units = page_units({w: wells[w] for w in drawn}, in_hours=in_hours)
    for well in drawn:
        wd = wells[well]
        units = data.units[well]
        seen, kept = kept_tracks(wd, min_steps)
        data.counts["all"] += len(seen)
        data.counts["kept"] += len(kept)
        data.counts["msd_kept"] += len(kept_tracks(wd, msd_min_steps)[1])
        speed, data.speed_label = display_speeds(track_speeds(wd, min_steps, three_d=units.distances_3d), units)
        data.speed[well] = speed
        data.straightness[well] = track_straightness(wd, min_steps)
        data.speed_median[well] = median_or_none(speed)
        data.straightness_median[well] = median_or_none(data.straightness[well])
        data.first_timepoint[well] = {int(t): str(tp) for t, tp in zip(wd.table["track_id"], wd.table["first_timepoint"])}
        data.msd[well] = display_msd(well_msd(wd, msd_min_steps, max_lag_steps, units), units)
    data.length_unit = next(iter(data.units.values())).length if data.units else "px"
    for name, members in data.group_wells.items():
        data.speed_value[name] = group_value(data.speed_median[w] for w in members)
        data.straightness_value[name] = group_value(data.straightness_median[w] for w in members)
        data.n_speed[name] = sum(len(data.speed[w]) for w in members)
        data.n_straightness[name] = sum(len(data.straightness[w]) for w in members)
        data.msd_curve[name] = group_curve(data.msd[w] for w in members if data.msd[w] is not None)
    data.paths, data.path_kept = paths(wells, [(n, m) for n, m in data.group_wells.items()], data.units,
                                       min_steps=min_steps, focus=focus)
    if drawn:
        reached = [effective_lag(wells[w], max_lag_steps) for w in drawn]
        data.lag_steps = (min(reached), int(max_lag_steps))
        data.lag_reach = (min(reached), max(reached), sum(1 for r in reached if r < max(reached)))
    data.drift_corrected = all(wells[w].drift_corrected for w in drawn)
    return data
