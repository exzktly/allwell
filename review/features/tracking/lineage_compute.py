"""The Lineage view's numbers and sentences: which lineage is shown, where its branches sit, what colours them.

Qt-free; a function of one well's per-track table (``collect.WellData.table``) and its cells, so the figure and a test read
the same numbers.

A *lineage* is a root track and every track below it (the tracks whose ``root_track_id`` it is), and a track's
*daughters* are the tracks whose ``parent_track_id`` it is. :func:`layout_lineage` puts leaves on consecutive rows in
the order of a depth-first walk, gives a dividing track the mean of its daughters' rows, and lists the connectors that
join a parent to its daughters; nothing about the tree is dropped when a track has no included cell, because exclusion
does not change structure (decision 18). Such a track is only left out of the counts the captions and the lineage list
state: a track none of whose cells is included is counted nowhere on the page.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

#: The leaf fates a lineage's ends are counted by, in the order the caption lists them.
FATES = ("present_at_end", "lost", "left_field", "before_gap")
#: What the Lineage control calls the lineage of the focused track, and the key it is stored and bound under.
FOCUS_KEY = "focus"
FOCUS_LABEL = "Of the focused track"


@dataclass(frozen=True)
class LineageEntry:
    """One lineage of one well: its root track and how many of its tracks have an included cell."""

    well: str
    root: int
    tracks: int


@dataclass(frozen=True)
class LineageLayout:
    """Where a lineage's branches go.

    ``branches`` is ``{track_id: (x0, x1, y)}``; ``connectors`` the segments joining a parent to its daughters (a
    vertical at the parent's ``x1`` from the lowest to the highest daughter row, then a horizontal at each daughter's
    row from there to its ``x0``); ``leaf_order`` the leaves from the first row down. ``generations``, ``divisions``,
    ``ends`` (a count per fate of the leaves) and ``counted`` (the tracks) leave out a track none of whose cells is
    included. ``spans`` holds each track's first and last timepoint index and ``fates`` its fate, which the figure
    marks a leaf's end by; ``x_of_index`` is the x each timepoint index was placed at and ``step`` the median distance
    between neighbouring timepoints, which a cell's own segment of a branch is as wide as.
    """

    branches: dict
    connectors: list
    leaf_order: list
    generations: int
    divisions: int
    ends: dict
    counted: int
    spans: dict = field(default_factory=dict)
    fates: dict = field(default_factory=dict)
    x_of_index: Callable[[int], float] = float
    step: float = 1.0


# --- Which lineage is shown ------------------------------------------------------------------------------------


def entry_key(entry: LineageEntry) -> str:
    """The value the Lineage control stores a lineage under: ``A01:2``."""
    return f"{entry.well}:{entry.root}"


def parse_key(key: object) -> tuple[str, int] | None:
    """``(well, root)`` of a key made by :func:`entry_key`; ``None`` for :data:`FOCUS_KEY` and anything unreadable."""
    well, _colon, root = str(key).rpartition(":")
    if not well or not root.isdigit():
        return None
    return well, int(root)


def entry_label(entry: LineageEntry) -> str:
    """``2 in A01 (5 tracks)``, ``7 in B01 (1 track)``."""
    return f"{entry.root} in {entry.well} ({entry.tracks} track{'' if entry.tracks == 1 else 's'})"


def _counted(table):
    """The rows of *table* with an included cell; every row when the table does not say."""
    if "any_included" not in table.columns:
        return table
    return table[table["any_included"].astype(bool)]


def lineage_entries(wells, order) -> list[LineageEntry]:
    """Every lineage of the usable wells in *order* (``{well: WellData}`` and a list of well names), largest first, ties
    by well order and then by root id. A lineage none of whose tracks has an included cell is not listed."""
    entries: list[tuple[int, int, int, LineageEntry]] = []
    for position, well in enumerate(order):
        wd = wells.get(well)
        if wd is None or wd.status.kind != "usable" or wd.table is None:
            continue
        rows = _counted(wd.table)
        counts = rows["root_track_id"].dropna().astype("int64").value_counts()
        for root, n in counts.items():
            entries.append((-int(n), position, int(root), LineageEntry(well, int(root), int(n))))
    return [e for _n, _p, _r, e in sorted(entries, key=lambda t: t[:3])]


def root_of(wells, focus) -> tuple[str, int] | None:
    """``(well, root_track_id)`` of the lineage the focused track ``(well, track_id)`` is in, or ``None``."""
    wd = wells.get(focus[0]) if focus else None
    if wd is None or wd.table is None:
        return None
    row = wd.table[wd.table["track_id"] == focus[1]]
    if not len(row) or row["root_track_id"].isna().iloc[0]:
        return None
    return focus[0], int(row["root_track_id"].iloc[0])


def choose_entry(entries, chosen, focus, wells) -> tuple[LineageEntry | None, bool]:
    """``(entry, of_focus)``: the lineage the view shows and whether it is the focused track's.

    *chosen* is ``(well, root)`` from the list, or ``None`` for "Of the focused track". A chosen lineage that is no
    longer listed (its well was deselected) falls back to the focused track's. With no track focused, or one in no
    listed lineage, the subject is the first entry, the largest lineage.
    """
    by_pair = {(e.well, e.root): e for e in entries}
    if chosen is not None and tuple(chosen) in by_pair:
        return by_pair[tuple(chosen)], False
    pair = root_of(wells, focus)
    if pair is not None and pair in by_pair:
        return by_pair[pair], True
    return (entries[0] if entries else None), False


# --- Where the branches go -------------------------------------------------------------------------------------


def layout_lineage(table, root_track_id: int, x_of_index: Callable[[int], float]) -> LineageLayout:
    """The :class:`LineageLayout` of the lineage rooted at *root_track_id* in one well's per-track *table*.

    Leaves take ``y = 0, 1, 2, …`` in the order of a depth-first walk from the root that visits daughters in ascending
    ``track_id``; a track with daughters has the mean of its daughters' ``y``. A track's ``x0`` and ``x1`` are
    ``x_of_index`` of its first and last timepoint index.
    """
    rows = table[table["root_track_id"] == root_track_id]
    info = {int(r.track_id): r for r in rows.itertuples(index=False)}
    daughters: dict[int, list[int]] = {t: [] for t in info}
    for track in sorted(info):
        parent = info[track].parent_track_id
        if track != root_track_id and not pd.isna(parent) and int(parent) in info:
            daughters[int(parent)].append(track)
    order, stack = [], [int(root_track_id)] if int(root_track_id) in info else []
    while stack:
        track = stack.pop()
        order.append(track)
        stack.extend(reversed(daughters[track]))
    y: dict[int, float] = {}
    leaves = [t for t in order if not daughters[t]]
    for row, leaf in enumerate(leaves):
        y[leaf] = float(row)
    for track in reversed(order):
        if daughters[track]:
            y[track] = float(np.mean([y[d] for d in daughters[track]]))
    branches, spans, fates = {}, {}, {}
    for track in order:
        first, last = int(info[track].first_index), int(info[track].last_index)
        branches[track] = (float(x_of_index(first)), float(x_of_index(last)), y[track])
        spans[track] = (first, last)
        fates[track] = str(info[track].fate)
    connectors = []
    for track in order:
        if not daughters[track]:
            continue
        x1 = branches[track][1]
        rows_y = [y[d] for d in daughters[track]]
        connectors.append(((x1, min(rows_y)), (x1, max(rows_y))))
        connectors.extend(((x1, y[d]), (branches[d][0], y[d])) for d in daughters[track])
    counted = {t for t in order if bool(getattr(info[t], "any_included", True))}
    base = int(info[int(root_track_id)].generation) if int(root_track_id) in info else 0
    generations = max((int(info[t].generation) for t in counted), default=base) - base + 1 if counted else 0
    last_index = max((last for _first, last in spans.values()), default=0)
    gaps = np.diff([float(x_of_index(i)) for i in range(last_index + 1)])
    return LineageLayout(
        branches=branches,
        connectors=connectors,
        leaf_order=list(leaves),
        generations=generations,
        divisions=sum(1 for t in counted if len(daughters[t]) >= 2),
        ends=dict(Counter(fates[t] for t in leaves if t in counted)),
        counted=len(counted),
        spans=spans,
        fates=fates,
        x_of_index=x_of_index,
        step=float(np.median(gaps)) if len(gaps) and np.median(gaps) > 0 else 1.0,
    )


def _by_track(cells, ids) -> dict:
    """``{track_id: that track's rows of *cells*, in timepoint-index order}`` for the tracks in *ids*."""
    mine = cells[cells["track_id"].isin(list(ids))].sort_values(["track_id", "index"], kind="stable")
    return {int(t): piece for t, piece in mine.groupby("track_id", sort=False)}


def branch_values(cells, layout: LineageLayout) -> dict:
    """``{track_id: (x, value)}``: each branch's cells' x and value, in timepoint-index order. An excluded cell's value
    is missing."""
    return {t: (np.array([layout.x_of_index(int(i)) for i in piece["index"]], dtype="float64"),
                piece["value"].to_numpy(dtype="float64"))
            for t, piece in _by_track(cells, layout.branches).items()}


def branch_timepoints(cells, layout: LineageLayout) -> dict:
    """``{track_id: the timepoint token of each cell}``, in the order :func:`branch_values` gives its values."""
    return {t: tuple(str(v) for v in piece["timepoint"]) for t, piece in _by_track(cells, layout.branches).items()}


def colour_range(values) -> tuple[float, float] | None:
    """The 2nd and 98th percentile of the values present, or ``None`` when none is."""
    flat = np.concatenate([np.asarray(v, dtype="float64").ravel() for v in values]) if len(values) else np.array([])
    flat = flat[np.isfinite(flat)]
    if not flat.size:
        return None
    lo, hi = np.nanpercentile(flat, [2, 98])
    return float(lo), float(hi)


# --- What it says ----------------------------------------------------------------------------------------------


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def lineage_caption(layout: LineageLayout, *, root: int, well: str, fov: str, colour_text: str | None) -> list[str]:
    """The figure's caption, one string per line: what the lineage holds and how its tracks end, what a branch is, and
    (when the branches are colored) *colour_text*, which says what range the color runs over."""
    ends = layout.ends
    parts = [f"{ends.get('present_at_end', 0)} present at end", f"{ends.get('lost', 0)} lost",
             f"{ends.get('left_field', 0)} left the field"]
    if ends.get("before_gap", 0):
        parts.append(f"{ends['before_gap']} before a gap")
    lines = [
        f"Lineage {root} in {well} · field {fov}: {_plural(layout.counted, 'track')} over "
        f"{_plural(layout.generations, 'generation')}, {_plural(layout.divisions, 'division')}. "
        f"Ends: {', '.join(parts)}.",
        "A branch is one track; it forks where the cell divided. Lost means the link ends: a missed link, a missed "
        "segmentation, or death, which tracking cannot tell apart.",
    ]
    if colour_text:
        lines.append(colour_text)
    return lines


def colour_sentence(auto: tuple[float, float] | None, typed_low: float | None, typed_high: float | None) -> str | None:
    """What the caption says the color runs over: the lineage's own 2nd to 98th percentile, or, when Properties sets
    either end, the range that results (an end left blank keeps the percentile, and a pair that is no range is ignored,
    as ``plot_style._apply_colour_limits`` does). ``None`` when there is no scale."""
    if auto is None:
        return None
    low = auto[0] if typed_low is None else typed_low
    high = auto[1] if typed_high is None else typed_high
    if (typed_low is None and typed_high is None) or not low < high:
        return "Color runs over the 2nd to 98th percentile of this lineage's values."
    return f"Color runs over {low:g} to {high:g}, the limits set in Properties."


def lineage_status(entry: LineageEntry, *, of_focus: bool) -> str:
    """The status line: whether the lineage is the focused track's or the one chosen from the list (or, with no track
    focused, the largest), and the hint that a click opens a track."""
    lead = "The lineage of the focused track" if of_focus else f"Lineage {entry.root} in {entry.well}"
    return f"{lead} · Click a branch to open that track"
