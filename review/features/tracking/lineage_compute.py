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
#: The most rows (leaves) the *All in field* figure draws, the largest lineages first: a crowded field has thousands of
#: tracks, and a figure tall enough for them all is more than the canvas can hold. The caption says how many are left out.
MAX_FIELD_ROWS = 300
#: The empty rows between two lineages of the *All in field* figure.
FIELD_GAP_ROWS = 0.6


@dataclass(frozen=True)
class LineageEntry:
    """One lineage of one well: its root track, how many of its tracks have an included cell, the field it is in, and
    whether any cell of it divides (its tree has more than the root's own track)."""

    well: str
    root: int
    tracks: int
    fov: str = ""
    divides: bool = False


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
    """The value the Lineage control holds a lineage by: ``A01:2``."""
    return f"{entry.well}:{entry.root}"


def parse_key(key: object) -> tuple[str, int] | None:
    """``(well, root)`` of a key made by :func:`entry_key`; ``None`` for anything unreadable."""
    well, _colon, root = str(key).rpartition(":")
    if not well or not root.isdigit():
        return None
    return well, int(root)


def entry_label(entry: LineageEntry) -> str:
    """``Lineage 2 · A01 · field 001 · 5 tracks``."""
    return f"Lineage {entry.root} · {entry.well} · field {entry.fov} · {_plural(entry.tracks, 'track')}"


def field_key(field_of: tuple[str, str]) -> str:
    """The value the Field control holds a field by: ``A01:001``."""
    return ":".join(field_of)


def fields_of(entries, order) -> dict[tuple[str, str], list[LineageEntry]]:
    """``{(well, field): its lineages, largest first}``, the wells in *order* and each well's fields by name."""
    out: dict[tuple[str, str], list[LineageEntry]] = {}
    for entry in entries:
        out.setdefault((entry.well, entry.fov), []).append(entry)
    place = {well: i for i, well in enumerate(order)}
    return {key: out[key] for key in sorted(out, key=lambda k: (place.get(k[0], len(place)), k[1]))}


def field_label(field_of: tuple[str, str], entries) -> str:
    """``A01 · field 001 · 6 lineages``."""
    return f"{field_of[0]} · field {field_of[1]} · {_plural(len(entries), 'lineage')}"


def drawn_of_field(entries, *, only_dividing: bool) -> list[LineageEntry]:
    """The lineages of one field that *All in field* sets out to draw: those that divide, or all of them, which is also
    what a field in which none divides gets (an empty figure would say nothing about it)."""
    dividing = [e for e in entries if e.divides]
    return dividing if only_dividing and dividing else list(entries)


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
        whole = wd.table.dropna(subset=["root_track_id"]).groupby("root_track_id")
        sizes, fovs = whole.size(), whole["fov"].first()
        for root, n in counts.items():
            entries.append((-int(n), position, int(root),
                            LineageEntry(well, int(root), int(n), str(fovs[root]), bool(sizes[root] > 1))))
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

    *chosen* is ``(well, root)`` from the list, or ``None`` when a track was focused since. A chosen lineage that is no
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


def stack_layouts(layouts) -> LineageLayout:
    """The *layouts* of several lineages of one well as one layout, each below the last with :data:`FIELD_GAP_ROWS`
    between them: rows are shifted and nothing else changes. The counts are the sums, ``generations`` the most of any."""
    branches, connectors, leaves, spans, fates, ends = {}, [], [], {}, {}, Counter()
    top = 0.0
    for one in layouts:
        branches.update({t: (x0, x1, y + top) for t, (x0, x1, y) in one.branches.items()})
        connectors.extend(((xa, ya + top), (xb, yb + top)) for (xa, ya), (xb, yb) in one.connectors)
        leaves.extend(one.leaf_order)
        spans.update(one.spans)
        fates.update(one.fates)
        ends.update(one.ends)
        top += len(one.leaf_order) + FIELD_GAP_ROWS
    # The step of the lineage that runs latest: one that ends in the first frame has no gap to measure.
    latest = max(layouts, key=lambda one: max((last for _f, last in one.spans.values()), default=0))
    return LineageLayout(
        branches=branches, connectors=connectors, leaf_order=leaves, spans=spans, fates=fates, ends=dict(ends),
        generations=max(one.generations for one in layouts), divisions=sum(one.divisions for one in layouts),
        counted=sum(one.counted for one in layouts), x_of_index=latest.x_of_index, step=latest.step)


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


BRANCH_SENTENCE = ("A branch is one track; it forks where the cell divided. Lost means the link ends: a missed link, a "
                   "missed segmentation, or death, which tracking cannot tell apart.")


def _ends_sentence(ends: dict) -> str:
    parts = [f"{ends.get('present_at_end', 0)} present at end", f"{ends.get('lost', 0)} lost",
             f"{ends.get('left_field', 0)} left the field"]
    if ends.get("before_gap", 0):
        parts.append(f"{ends['before_gap']} before a gap")
    return f"Ends: {', '.join(parts)}."


def field_caption(layout: LineageLayout, *, well: str, fov: str, entries, wanted, drawn: int, only_dividing: bool,
                  colour_text: str | None) -> list[str]:
    """The *All in field* figure's caption: how many of the field's lineages (*entries*) are drawn, which are left out
    and why, what those drawn hold, what a branch is, and *colour_text*. *wanted* is :func:`drawn_of_field`'s answer and
    *drawn* how many of those fit under :data:`MAX_FIELD_ROWS`."""
    lines = [f"Field {fov} of {well}: {drawn} of {_plural(len(entries), 'lineage')} drawn, largest first."]
    if len(wanted) < len(entries):
        n = len(entries) - len(wanted)
        lines[0] += f" {n} that never {'divides is' if n == 1 else 'divide are'} left out."
    elif only_dividing and not any(e.divides for e in entries):
        lines[0] += " None of them divides, so none is left out for that."
    if drawn < len(wanted):
        n = len(wanted) - drawn
        lines[0] += f" {n} more {'is' if n == 1 else 'are'} left out because the figure holds at most {MAX_FIELD_ROWS} rows."
    lines.append(f"Drawn: {_plural(layout.counted, 'track')}, {_plural(layout.divisions, 'division')}. "
                 f"{_ends_sentence(layout.ends)}")
    lines.append(BRANCH_SENTENCE)
    if colour_text:
        lines.append(colour_text)
    return lines


def lineage_caption(layout: LineageLayout, *, root: int, well: str, fov: str, colour_text: str | None) -> list[str]:
    """The figure's caption, one string per line: what the lineage holds and how its tracks end, what a branch is, and
    (when the branches are colored) *colour_text*, which says what range the color runs over."""
    lines = [
        f"Lineage {root} in {well} · field {fov}: {_plural(layout.counted, 'track')} over "
        f"{_plural(layout.generations, 'generation')}, {_plural(layout.divisions, 'division')}. "
        f"{_ends_sentence(layout.ends)}",
        BRANCH_SENTENCE,
    ]
    if colour_text:
        lines.append(colour_text)
    return lines


def colour_sentence(auto: tuple[float, float] | None, typed_low: float | None, typed_high: float | None, *,
                    of: str = "this lineage's") -> str | None:
    """What the caption says the color runs over: the lineage's own 2nd to 98th percentile, or, when Properties sets
    either end, the range that results (an end left blank keeps the percentile, and a pair that is no range is ignored,
    as ``plot_style._apply_colour_limits`` does). ``None`` when there is no scale."""
    if auto is None:
        return None
    low = auto[0] if typed_low is None else typed_low
    high = auto[1] if typed_high is None else typed_high
    if (typed_low is None and typed_high is None) or not low < high:
        return f"Color runs over the 2nd to 98th percentile of {of} values."
    return f"Color runs over {low:g} to {high:g}, the limits set in Properties."


CLICK_HINT = "Click a branch to open that track"


def lineage_status(entry: LineageEntry, *, of_focus: bool, place: int, total: int) -> str:
    """The status line: whether the lineage is the focused track's or the one chosen from the list (or, with no track
    focused, the largest), which of the page's *total* lineages it is, and the hint that a click opens a track."""
    lead = "The lineage of the focused track" if of_focus else f"Lineage {entry.root} in {entry.well}"
    return f"{lead} ({place} of {total}, largest first) · {CLICK_HINT}"


def field_status(field_of: tuple[str, str], *, drawn: int, total: int, focus_missing: bool) -> str:
    """The status line of *All in field*: how many of the field's lineages are drawn, and that the focused track's is
    not one of them when it is left out."""
    parts = [f"{field_of[0]} · field {field_of[1]}", f"{drawn} of {_plural(total, 'lineage')} drawn"]
    if focus_missing:
        parts.append("The focused track's lineage is not drawn")
    return " · ".join([*parts, CLICK_HINT])
