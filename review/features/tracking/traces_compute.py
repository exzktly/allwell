"""The Traces view's numbers: which tracks are drawn, each track's points, each well's mean and each group's.

Qt-free; a function of the collected wells (``collect.WellData``) and the view's settings, so the figure and a test read
the same numbers. Every track is classified once, in this order: ``one_frame``, ``short``, ``no_birth``,
``not_whole_movie``, ``excluded``, else kept. Means use every kept track; only the lines drawn are sampled.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from review.features.tracking.time_compute import frames_seen

#: A well mean in "since birth" mode stops where fewer than this many of the well's tracks remain.
MIN_TRACKS_FOR_MEAN = 5

COUNT_KEYS = ("kept", "drawn", "one_frame", "short", "no_birth", "not_whole_movie", "excluded")


@dataclass
class TracesData:
    """What the Traces view draws.

    ``tracks`` holds every kept track's points ``(x, y)`` by ``(well, track_id)`` (``y`` missing where the cell is not
    included, so a line breaks there) and ``timepoints`` the timepoint token of each vertex; ``drawn`` is the sampled
    subset that gets a line (and the focused track). ``well_means`` is ``{well: (x, mean)}`` over every kept track;
    ``group_means`` is ``{group: (x, mean, sd_or_None, n_wells)}`` and exists only for a group with a usable well;
    ``group_wells`` and ``group_tracks`` are each such group's wells and kept tracks. ``counts`` has the keys of
    :data:`COUNT_KEYS`, over the whole selection.
    """

    tracks: dict = field(default_factory=dict)
    timepoints: dict = field(default_factory=dict)
    drawn: list = field(default_factory=list)
    well_means: dict = field(default_factory=dict)
    group_means: dict = field(default_factory=dict)
    group_wells: dict = field(default_factory=dict)
    group_tracks: dict = field(default_factory=dict)
    counts: dict = field(default_factory=lambda: dict.fromkeys(COUNT_KEYS, 0))


def _kind(row, *, x_mode: str, tracks: str, min_steps: int) -> str:
    """The class of one row of the per-track table: one of the :data:`COUNT_KEYS` other than ``drawn``."""
    steps = 0 if pd.isna(row.steps) else int(row.steps)
    if steps == 0:
        return "one_frame"
    if frames_seen(steps) < min_steps:             # frames spanned, as a cell cycle's length is (row J4)
        return "short"
    if (x_mode == "since_birth" or tracks == "born") and row.start != "born":
        return "no_birth"
    if tracks == "whole_movie" and (pd.isna(row.spans_movie) or not bool(row.spans_movie)):
        return "not_whole_movie"
    if not row.any_included:
        return "excluded"
    return "kept"


def _well_tracks(wd, *, x_mode: str, tracks: str, min_steps: int, counts: dict):
    """``({track_id: (x, y, tokens, key)}, counts updated)`` for one well; ``key`` is the integer a mean bins by."""
    cells, table = wd.cells, wd.table
    hours = np.asarray(wd.hours, dtype="float64") if wd.hours is not None else np.arange(len(wd.timepoints), dtype="float64")
    kept: dict[int, int] = {}
    for row in table.itertuples(index=False):
        kind = _kind(row, x_mode=x_mode, tracks=tracks, min_steps=min_steps)
        counts[kind] += 1
        if kind == "kept":
            kept[int(row.track_id)] = int(row.first_index)
    out = {}
    if not kept:
        return out
    mine = cells[cells["track_id"].isin(list(kept))].sort_values(["track_id", "index"], kind="stable")
    tokens = np.asarray(wd.timepoints, dtype=object)
    ids = mine["track_id"].to_numpy()
    cuts = np.flatnonzero(np.r_[True, ids[1:] != ids[:-1]]) if len(ids) else np.array([], dtype=int)
    for start, stop in zip(cuts, np.r_[cuts[1:], len(ids)]):
        piece = mine.iloc[start:stop]
        track = int(ids[start])
        index = piece["index"].to_numpy(dtype="int64")
        x = hours[index]
        offset = index - kept[track]                     # steps since the track's first timepoint
        if x_mode == "since_birth":
            x = x - hours[kept[track]]
        out[track] = (x, piece["value"].to_numpy(dtype="float64"), tuple(tokens[index]),
                      offset if x_mode == "since_birth" else index)
    return out


def cursor_x(wd, track_id: int, timepoint: str, *, x_mode: str) -> float | None:
    """Where the viewer's scrubber stands on the Traces x axis: the well's hours at *timepoint* in ``time`` mode (its
    index in the well's timepoints when the well has no hours), and in ``since_birth`` that minus the hours of the track's
    first timepoint, which are the numbers :func:`_well_tracks` gives a line's vertices. ``None`` when *timepoint* is not
    one of the well's or the track is not in its table."""
    tokens = list(wd.timepoints)
    if timepoint not in tokens:
        return None
    hours = np.asarray(wd.hours, dtype="float64") if wd.hours is not None else np.arange(len(tokens), dtype="float64")
    x = float(hours[tokens.index(timepoint)])
    if x_mode != "since_birth":
        return x
    first = wd.table.loc[wd.table["track_id"] == track_id, "first_index"]
    return x - float(hours[int(first.iloc[0])]) if len(first) else None


def _mean_over(points, *, minimum: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``(x, mean, key)``: the mean of the tracks' values present at each step, where at least *minimum* tracks have a
    value. *key* is the integer each mean was binned by (the timepoint index, or the steps since birth), which is what
    wells are matched on: a real clock's x differs by seconds from well to well and from nominal."""
    keys, xs, ys = [], [], []
    for x, y, _tokens, key in points:
        have = np.isfinite(y)
        keys.append(key[have])
        xs.append(x[have])
        ys.append(y[have])
    empty = np.array([])
    if not keys or not sum(len(k) for k in keys):
        return empty, empty, np.array([], dtype="int64")
    key, x, y = np.concatenate(keys), np.concatenate(xs), np.concatenate(ys)
    bins, inverse = np.unique(key, return_inverse=True)
    n = np.bincount(inverse)
    mean_x = np.bincount(inverse, weights=x) / n
    mean_y = np.bincount(inverse, weights=y) / n
    keep = n >= minimum
    return mean_x[keep], mean_y[keep], bins[keep].astype("int64")


def _group_mean(means: list[tuple[np.ndarray, np.ndarray, np.ndarray]]):
    """The mean of the wells' means at the steps every one of them has, and the sample SD of them (``None`` for one
    well); x is the wells' mean x at that step."""
    by_key = [{int(k): (x, y) for x, y, k in zip(*m)} for m in means]
    common = sorted(set.intersection(*(set(d) for d in by_key)))
    stack = np.array([[d[k][1] for k in common] for d in by_key], dtype="float64").reshape(len(means), len(common))
    xs = np.array([[d[k][0] for k in common] for d in by_key], dtype="float64").reshape(len(means), len(common))
    sd = np.std(stack, axis=0, ddof=1) if len(means) > 1 else None
    return xs.mean(axis=0), stack.mean(axis=0), sd


def sample_keys(keys: list, limit: int) -> list:
    """At most *limit* of the sorted ``(well, track_id)`` *keys*, the same ones on every call for the same keys.

    The generator is seeded from the keys themselves, so a redraw of the same selection draws the same lines; the Motility
    view's paths are sampled by this rule too. Fewer keys than the limit are all returned.
    """
    if len(keys) <= limit:
        return list(keys)
    rng = np.random.default_rng(zlib.crc32("|".join(f"{w}:{t}" for w, t in keys).encode()))
    return [keys[i] for i in sorted(rng.choice(len(keys), size=limit, replace=False))]


def collect_traces(wells, groups, *, x_mode: str, tracks: str, min_steps: int, max_lines: int, focus=None,
                   min_tracks_for_mean: int = MIN_TRACKS_FOR_MEAN) -> TracesData:
    """Classify, point and average the tracks of *wells* (``{well: WellData}``) for *groups* (``[(name, [wells])]``).

    *x_mode* is ``time`` or ``since_birth``, *tracks* ``all``, ``whole_movie`` or ``born``, *min_steps* the shortest
    track in frames spanned (``steps + 1``, as a cell cycle's length is) and *max_lines* how many single tracks get a line. In ``since_birth`` a well's mean is defined only
    where *min_tracks_for_mean* or more of its tracks have a value; in ``time`` where one or more do.
    """
    data = TracesData()
    counts = dict.fromkeys(COUNT_KEYS, 0)
    per_well: dict[str, dict] = {}
    well_keys: dict[str, tuple] = {}
    for _name, members in groups:
        for well in members:
            wd = wells.get(well)
            if wd is None or wd.status.kind != "usable" or well in per_well:
                continue
            per_well[well] = _well_tracks(wd, x_mode=x_mode, tracks=tracks, min_steps=min_steps, counts=counts)
    minimum = min_tracks_for_mean if x_mode == "since_birth" else 1
    for well, found in per_well.items():
        for track, (x, y, tokens, _key) in found.items():
            data.tracks[(well, track)] = (x, y)
            data.timepoints[(well, track)] = tokens
        wx, wy, wk = _mean_over(found.values(), minimum=minimum)
        data.well_means[well] = (wx, wy)
        well_keys[well] = (wx, wy, wk)
    for name, members in groups:
        usable = [w for w in members if w in per_well]
        if not usable:
            continue
        data.group_wells[name] = usable
        data.group_tracks[name] = sum(len(per_well[w]) for w in usable)
        x, mean, sd = _group_mean([well_keys[w] for w in usable])
        data.group_means[name] = (x, mean, sd, len(usable))
    keys = sorted(data.tracks)
    counts["kept"] = len(keys)
    data.drawn = sample_keys(keys, max_lines)
    counts["drawn"] = len(data.drawn)
    if focus is not None and tuple(focus) in data.tracks and tuple(focus) not in data.drawn:
        data.drawn.append(tuple(focus))
    data.counts = counts
    return data


@dataclass(frozen=True)
class Totals:
    """What the status line counts over the wells the page draws: the timepoints of the longest well, the hours it
    spans (``None`` when any well has no hours), and every track with an included cell and the lineages they form."""

    timepoints: int
    hours: float | None
    tracks: int
    lineages: int


def selection_totals(wells, groups) -> Totals:
    """The :class:`Totals` of the usable wells of *groups* (``[(name, [wells])]``), a well in two groups counted once."""
    seen: list[str] = []
    for _name, members in groups:
        seen.extend(w for w in members if w in wells and wells[w].status.kind == "usable" and w not in seen)
    chosen = [wells[w] for w in seen]
    ends = [wd.hours[-1] if wd.hours else None for wd in chosen]
    tracks, lineages = 0, set()
    for well in seen:
        counted = wells[well].table[wells[well].table["any_included"]]
        tracks += len(counted)
        lineages.update((well, int(root)) for root in counted["root_track_id"].dropna())
    return Totals(
        timepoints=max((len(wd.timepoints) for wd in chosen), default=0),
        hours=None if not ends or any(e is None for e in ends) else max(ends),
        tracks=tracks, lineages=len(lineages))
