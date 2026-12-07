"""The Divisions view's numbers: how long cell cycles take, how many cells divide over time, what fraction divided.

Qt-free; a function of the collected wells (``collect.WellData``) and the view's one setting, so the figure, the caption
and a test read the same numbers. Every function leaves out first the tracks with no included cell (``any_included``
false): cycle length and divisions are structure and exclusion does not change them, apart from that rule.

**The well is the unit.** A group's value is :func:`group_value` over its wells' values (a well's median cycle, a well's
fraction divided), never a pool of its cells: a well of 20 starting cells counts as much as one of 2. This one function is
what every bar on the page calls (row J9 holds it).

**A complete cycle** is a *born* track whose fate is *divided*: a cycle seen from one division to the next. Its length is
the ``cycle`` column of ``units_compute.to_display`` (row H4: the table's ``cycle_frames``, a cell seen in N consecutive
frames counting as N intervals, times the well's hours per frame, or the frame count itself when the movie has no
interval). How many cycles were seen and how many cells were born is ``pipeline.track_tables.cycle_counts``, which
nothing else may count. A length is never recomputed from the hours of the track's first and last timepoints.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from pipeline import track_tables
from review.domain.track_time import Interval
from review.features.tracking import units_compute


@dataclass(frozen=True)
class Cycles:
    """One well's cell cycles.

    ``n_born`` is the tracks that start at a division, ``n_complete`` the complete cycles **before** the shortest-cycle
    filter, ``n_short`` those below it, and ``lengths`` the rest, in the page's time unit. ``track_ids`` and
    ``first_timepoints`` are each length's track and the timepoint token it starts at (what a click on its point opens).
    """

    lengths: list
    n_born: int
    n_complete: int
    n_short: int
    track_ids: list = field(default_factory=list)
    first_timepoints: list = field(default_factory=list)


def _kept(well):
    """The well's per-track rows with at least one included cell."""
    table = well.table
    return table[table["any_included"].astype(bool)]


def _hours_per_frame(well) -> float | None:
    return getattr(getattr(well, "units", None), "hours_per_frame", None)


def _units(well, in_hours: bool):
    """The well's display units, with the hours dropped when the page is drawn in frames."""
    units = well.units
    return units if in_hours or units.hours_per_frame is None else replace(units, hours_per_frame=None)


def cycle_label(in_hours: bool) -> str:
    """The cycle's axis label as row H4 words it: ``Cell cycle (h)``, or ``Cell cycle (frames)`` in frames."""
    empty = pd.DataFrame({"cycle_frames": pd.array([], dtype="Int64")})
    interval = Interval(1.0, "timepoints", False) if in_hours else None
    return units_compute.to_display(empty, units_compute.make_units(None, "", interval))[1]["cycle"]


def cycles(well, min_cycle_steps: int, *, in_hours: bool = True) -> Cycles:
    """The :class:`Cycles` of *well*, counting a cycle short when its ``cycle_frames`` is below *min_cycle_steps*.

    The counts are ``track_tables.cycle_counts`` of the tracks with an included cell. With *in_hours* false, or a well
    with no frame interval, a length is its frame count.
    """
    kept = _kept(well)
    counts = track_tables.cycle_counts(kept)
    display, _labels = units_compute.to_display(kept, _units(well, in_hours))
    complete = display[kept["cycle_frames"].notna().to_numpy()]
    short = (complete["cycle_frames"].astype("int64") < min_cycle_steps).to_numpy()
    keep = complete[~short]
    return Cycles(
        lengths=[float(v) for v in keep["cycle"]],
        n_born=counts["born"],
        n_complete=counts["complete"],
        n_short=int(short.sum()),
        track_ids=[int(t) for t in keep["track_id"]],
        first_timepoints=[str(t) for t in keep["first_timepoint"]],
    )


def well_cycle_median(c: Cycles) -> float | None:
    """The median of the well's cycle lengths, and ``None``, never 0, when there is none: 0 is a measurement."""
    return float(statistics.median(c.lengths)) if c.lengths else None


def fraction_divided(well) -> tuple[int, int]:
    """``(divided, starting)``: the tracks present at the well's first timepoint, and those of them that divided."""
    kept = _kept(well)
    starting = kept[kept["start"] == "first_frame"]
    return int((starting["fate"] == "divided").sum()), len(starting)


def divisions_over_time(well, *, in_hours: bool = True) -> tuple[np.ndarray, np.ndarray, tuple] | None:
    """``(x, y, timepoints)``: at each of the well's timepoints, the divisions at or before it per starting cell; ``None`` for a
    well with no starting cell.

    A division happens at the dividing track's last timepoint, whether the track started the movie or was born in it.
    *x* is the well's hours, or the timepoint indices when *in_hours* is false or the well has no hours;
    *timepoints* are the tokens, which :func:`group_curve` matches wells on.
    """
    _divided, starting = fraction_divided(well)
    if starting == 0:
        return None
    n = len(well.timepoints)
    kept = _kept(well)
    last = kept[kept["fate"] == "divided"]["last_index"].dropna().astype("int64").to_numpy()
    y = np.cumsum(np.bincount(last, minlength=n)[:n]) / starting
    x = (np.asarray(well.hours, dtype="float64") if in_hours and well.hours is not None
         else np.arange(n, dtype="float64"))
    return x, y, tuple(well.timepoints)


def group_value(values) -> tuple[float | None, float | None, int]:
    """``(mean, sd_or_None, n)`` over the values that are not ``None``; the sample SD, ``None`` for one value.

    With no value there is no mean either: ``(None, None, 0)``.
    """
    have = [float(v) for v in values if v is not None]
    if not have:
        return None, None, 0
    sd = statistics.stdev(have) if len(have) > 1 else None
    return statistics.fmean(have), sd, len(have)


def group_curve(curves) -> tuple[np.ndarray, np.ndarray] | None:
    """The mean of a group's wells' curves ``(x, y, timepoints)`` at each timepoint every one of them has.

    Wells are matched on the timepoint token, so a well that lacks a timepoint does not misalign the others, and the
    x of a point is the matched wells' mean x there (a real clock's hours differ by seconds from well to well).
    ``None`` when there is no curve or no timepoint in common.
    """
    curves = list(curves)
    if not curves:
        return None
    where = [{t: i for i, t in enumerate(tokens)} for _x, _y, tokens in curves]
    common = [t for t in curves[0][2] if all(t in w for w in where)]
    if not common:
        return None
    xs = np.array([[np.asarray(x, dtype="float64")[w[t]] for t in common] for (x, _y, _t), w in zip(curves, where)])
    ys = np.array([[np.asarray(y, dtype="float64")[w[t]] for t in common] for (_x, y, _t), w in zip(curves, where)])
    return xs.mean(axis=0), ys.mean(axis=0)


@dataclass(frozen=True)
class GroupCounts:
    """What is written under a group: its wells' cycles (``n_complete`` before the filter, ``n_short`` of them
    filtered, ``n_born``) and its wells' starting cells and how many of those divided."""

    n_complete: int
    n_short: int
    n_born: int
    divided: int
    starting: int


@dataclass
class DivisionsData:
    """What the Divisions view draws, over the usable wells of the groups.

    ``group_wells`` holds each group with a usable well and those wells; the per-well dictionaries are keyed by well.
    ``cycle_value`` and ``fraction_value`` are each group's :func:`group_value` over its wells' medians and fractions,
    ``curve`` its :func:`group_curve`. ``no_start`` are the wells with no cell at the first timepoint, left out of the
    fraction and the curves. ``n_born``, ``n_complete``, ``n_short`` and ``divisions`` are over the whole selection,
    each well counted once.
    """

    group_wells: dict = field(default_factory=dict)
    cycles: dict = field(default_factory=dict)
    median: dict = field(default_factory=dict)
    fraction: dict = field(default_factory=dict)
    well_fraction: dict = field(default_factory=dict)
    well_curve: dict = field(default_factory=dict)
    cycle_value: dict = field(default_factory=dict)
    fraction_value: dict = field(default_factory=dict)
    curve: dict = field(default_factory=dict)
    counts: dict = field(default_factory=dict)
    no_start: list = field(default_factory=list)
    n_born: int = 0
    n_complete: int = 0
    n_short: int = 0
    divisions: int = 0

    def one_well(self) -> bool:
        """Whether any drawn group's value, in the cycle panel or the fraction panel, was made from one well."""
        return any(v[2] == 1 for values in (self.cycle_value, self.fraction_value) for v in values.values())


def collect_divisions(wells: dict, groups, *, min_cycle_steps: int, in_hours: bool = True) -> DivisionsData:
    """The :class:`DivisionsData` of the usable wells of *groups* (``[(name, [wells])]``) in *wells* (``collect``'s
    ``{well: WellData}``)."""
    data = DivisionsData()
    for name, members in groups:
        usable = [w for w in members if w in wells and wells[w].status.kind == "usable"]
        if usable:
            data.group_wells[name] = usable
    for well in dict.fromkeys(w for ms in data.group_wells.values() for w in ms):
        wd = wells[well]
        c = cycles(wd, min_cycle_steps, in_hours=in_hours)
        data.cycles[well] = c
        data.median[well] = well_cycle_median(c)
        data.fraction[well] = fraction_divided(wd)
        divided, starting = data.fraction[well]
        data.well_fraction[well] = divided / starting if starting else None
        data.well_curve[well] = divisions_over_time(wd, in_hours=in_hours)
        if starting == 0:
            data.no_start.append(well)
        data.n_born += c.n_born
        data.n_complete += c.n_complete
        data.n_short += c.n_short
        kept = _kept(wd)
        data.divisions += int((kept["fate"] == "divided").sum())
    data.no_start.sort()
    for name, members in data.group_wells.items():
        data.cycle_value[name] = group_value(data.median[w] for w in members)
        data.fraction_value[name] = group_value(data.well_fraction[w] for w in members)
        data.curve[name] = group_curve(data.well_curve[w] for w in members if data.well_curve[w] is not None)
        data.counts[name] = GroupCounts(
            n_complete=sum(data.cycles[w].n_complete for w in members),
            n_short=sum(data.cycles[w].n_short for w in members),
            n_born=sum(data.cycles[w].n_born for w in members),
            divided=sum(data.fraction[w][0] for w in members),
            starting=sum(data.fraction[w][1] for w in members))
    return data
