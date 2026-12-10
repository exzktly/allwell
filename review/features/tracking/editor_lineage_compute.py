"""The editor's lineage band, worked out with no widget: where every lineage of the field goes, how each branch ends, and
which cell a point of the band names.

Qt-free; a function of the editor's own effective links (``TrackEditor._links``, the table the outlines are drawn from, after
every saved correction), so a Link, Cut, Remove from tracks, Swap parents, Merge, Draw or Erase changes the band the moment
the editor reads its links again.

**A per-track table derived from the links, and the Lineage view's layout rule.** ``lineage_compute.layout_lineage``
places one lineage: leaves on consecutive rows in a depth-first walk, a dividing track at its daughters' mean row, and the
connectors. It reads a per-track table (``track_id``, ``parent_track_id``, ``root_track_id``, ``generation``,
``first_index``, ``last_index``, ``fate``), and every one of those columns but ``fate`` is a group-by of the links the editor
holds, so :func:`track_rows` derives the table from them rather than reading the pipeline's per-track file; a cell-level
layout would only re-derive the same tree, one row per cell instead of per track. The indices are *field positions* (the
editor's ``timepoints()``, the slider's values), not the well's timepoint indices, so the band's x is the slider's x.
:func:`band_layout` places every lineage of the field by that rule (:func:`place_lineage`, the same walk on plain dicts,
because ``layout_lineage`` reads its table through pandas row by row at about a millisecond a lineage) and stacks them, the
lineage whose root starts first on top.

**Fates.** ``fate`` is the one column the links alone cannot give in full. ``divided`` (two or more daughters),
``present_at_end`` (the track's last cell is at the field's last frame) and ``lost`` are decided by the links; ``left_field``
needs the frame's shape and the drift in the tracks record and ``before_gap`` the record's gaps. The editor reads its links
from ``track_store.load_well_tracks``, which in the same load derives the per-track table from those same corrected links
(``pipeline.track_tables.track_table``, with the record), so :func:`fates_of` takes ``fate`` from that table by track id. A
track it does not name falls back to :func:`links_fate`, which can say only ``divided``, ``present_at_end`` or ``lost``.

**Inks.** A cell's segment of its branch is inked by what the pictures outline it in: its link state
(``link_state_compute``), so a branch that starts with no parent or ends with no daughter has a loose end in that state's ink,
a mother's last cell and her daughters' first cells are in the division ink,
or its track's palette colour in the header's *Track* mode.

**Edited cells.** A cell is marked at its own frame on its own branch when one of this window's saved edits names it: the
same edits, and the same rule for which cells an edit names (``inspector_compute.op_cells``), as the inspector's *Edits to
this cell*. :func:`edited_cells` reads them from the editor's history; :func:`band_layout` places each one on the track that
holds the cell now (:func:`place_edits`), so a Cut's mark is on the branch the cut started. A cell an edit removed (an Erase, the cells a Merge
folded into another) is in no track and has no mark. ``Branch.edited`` is the per-track ``track_edited`` of the links,
which also counts corrections saved before this window opened; the band says it in the hover text only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from domain.image_identity import normalize_fov
from review.features.tracking import link_state_compute as states
from review.features.tracking.inspector_compute import op_cells

#: How a branch's end is drawn, by fate: the shape of the Lineage view's mark (``renderer.END_MARKS``: ``>``, ``s``, ``x``,
#: ``|``), in the order its legend lists them. A track that divided ends in its connector and has no mark.
FATE_SHAPES = {"present_at_end": "triangle", "left_field": "square", "lost": "cross", "before_gap": "bar"}
FATE_ORDER = ("present_at_end", "left_field", "lost", "before_gap")
#: The matplotlib marker each shape stands for, so a test can hold the two vocabularies together.
SHAPE_MARKERS = {"triangle": ">", "square": "s", "cross": "x", "bar": "|"}
DIVIDED = "divided"
#: What the hover text calls each fate.
FATE_WORDS = {"present_at_end": "present at the end", "left_field": "left the field", "lost": "lost",
              "before_gap": "ends before a gap", DIVIDED: "divided"}

#: Rows of the band on show at once; more lineages scroll.
VISIBLE_ROWS = 6


@dataclass(frozen=True)
class Branch:
    """One track: its lineage (``root``), its first and last field positions, its row (a dividing track sits at its
    daughters' mean row), how it ended, whether a correction touched it, and whether it is a leaf."""

    track: int
    root: int
    first: int
    last: int
    row: float
    fate: str
    edited: bool
    leaf: bool


@dataclass(frozen=True)
class BandLayout:
    """Every lineage of one field, stacked.

    Coordinates are ``(position, row)``: a cell at field position ``p`` spans ``p - 0.5`` to ``p + 0.5``, so a branch runs
    from ``first - 0.5`` to ``last + 0.5`` and a daughter starts where her mother's branch ends. ``connectors`` are segments
    ``(x0, row0, x1, row1)``; ``lineages`` is ``(root, first row, rows)`` from the top. ``cells`` is ``{track: {position:
    label}}``, ``track_of`` the reverse, and ``loose`` ``{track: {position: link state}}`` for the cells in any state but
    ``linked`` (the loose ends and the division's cells, the only ones a branch is not inked ``linked`` at). ``edits`` is ``{track: (position, …)}``, the cells of the track that
    one of this window's saved edits names (:func:`edited_cells`).
    """

    branches: dict = field(default_factory=dict)
    connectors: tuple = ()
    lineages: tuple = ()
    rows: int = 0
    cells: dict = field(default_factory=dict)
    track_of: dict = field(default_factory=dict)
    loose: dict = field(default_factory=dict)
    edits: dict = field(default_factory=dict)

    def lineage(self, root: int) -> tuple[int, int] | None:
        """``(first row, rows)`` of the lineage rooted at *root*."""
        return next(((top, n) for r, top, n in self.lineages if r == root), None)

    def hit(self, position: float, row: float) -> int | None:
        """The track whose branch is under ``(position, row)``: within half a row of it and inside its span; the nearest row
        wins. ``None`` off every branch."""
        best, best_d = None, 0.5
        for branch in self.branches.values():
            if branch.first - 0.5 <= position <= branch.last + 0.5:
                d = abs(branch.row - row)
                if d <= best_d:
                    best, best_d = branch.track, d
        return best

    def cell_near(self, track: int, position: float) -> tuple[int, int] | None:
        """``(position, label)`` of *track*'s cell nearest *position* (a track can skip a frame: its branch runs over the
        frame, and the cell either side of it is the one a click there names)."""
        cells = self.cells.get(track)
        if not cells:
            return None
        nearest = min(cells, key=lambda p: (abs(p - position), p))
        return nearest, cells[nearest]


EMPTY = BandLayout()


def fates_of(table: pd.DataFrame | None, fov: str) -> dict[int, str]:
    """``{track id: fate}`` of field *fov*'s rows of the per-track table loaded with the links (``WellTracks.table``)."""
    if table is None or not len(table) or "fate" not in table.columns:
        return {}
    rows = table[table["fov"].astype(str) == str(fov)]
    return {int(t): str(f) for t, f in zip(rows["track_id"], rows["fate"]) if not pd.isna(t) and not pd.isna(f)}


def links_fate(daughters: int, last: int, final: int) -> str:
    """How a track ends, from its links alone: ``divided`` with two or more daughters, ``present_at_end`` when its last cell
    is at the field's last position *final*, else ``lost`` (the links cannot tell a track that left the field or stopped
    before a gap from one that was lost)."""
    if daughters >= 2:
        return DIVIDED
    return "present_at_end" if last == final else "lost"


def _positioned(links: pd.DataFrame, timepoints: Sequence[str]) -> pd.DataFrame:
    """The tracked rows of *links* whose timepoint is one of *timepoints*, with their field ``position``."""
    if links is None or not len(links) or "track_id" not in links.columns:
        return pd.DataFrame(columns=["track_id", "position", "nucleus_id"])
    index_of = {str(t): i for i, t in enumerate(timepoints)}
    rows = links[links["track_id"].notna()]
    position = rows["timepoint"].astype(str).map(index_of)
    rows = rows[position.notna()].assign(position=position[position.notna()].astype("int64"))
    return rows


def track_rows(links: pd.DataFrame, timepoints: Sequence[str], fates: Mapping[int, str] | None = None) -> pd.DataFrame:
    """One row per track of *links* (one field's), in the shape ``lineage_compute.layout_lineage`` reads: ``track_id``,
    ``parent_track_id``, ``root_track_id``, ``generation``, ``first_index`` and ``last_index`` (field positions in
    *timepoints*), ``fate`` (from *fates*, else :func:`links_fate`) and ``edited`` (a correction touched the track)."""
    rows = _positioned(links, timepoints)
    columns = ["track_id", "parent_track_id", "root_track_id", "generation", "first_index", "last_index", "fate", "edited"]
    if not len(rows):
        return pd.DataFrame(columns=columns)
    track = rows["track_id"].astype("int64")
    grouped = rows.assign(track_id=track).groupby("track_id", sort=True)
    first = grouped["position"].min()
    out = pd.DataFrame({
        "track_id": first.index.astype("int64"),
        "parent_track_id": grouped["parent_track_id"].first().to_numpy(),
        "root_track_id": grouped["root_track_id"].first().astype("int64").to_numpy(),
        "generation": grouped["generation"].first().astype("int64").to_numpy(),
        "first_index": first.to_numpy(),
        "last_index": grouped["position"].max().to_numpy(),
        "edited": (grouped["track_edited"].any().to_numpy() if "track_edited" in rows.columns
                   else np.zeros(len(first), dtype=bool)),
    })
    parents = out["parent_track_id"].dropna().astype("int64")
    daughters = parents.value_counts()
    final = len(timepoints) - 1
    given = fates or {}
    out["fate"] = [given.get(int(t)) or links_fate(int(daughters.get(int(t), 0)), int(last), final)
                   for t, last in zip(out["track_id"], out["last_index"])]
    return out[columns]


def _loose(rows: pd.DataFrame, links: pd.DataFrame, bounds: Mapping[str, tuple[str, str]]) -> dict[int, dict[int, str]]:
    """``{track: {position: link state}}`` of the cells of *rows* not plainly linked both ways: the loose ends and the
    division's cells."""
    if not len(rows):
        return {}
    state = states.link_states(links.loc[rows.index], bounds)
    out: dict[int, dict[int, str]] = {}
    off = state != states.NEITHER
    for track, position, name in zip(rows.loc[off, "track_id"], rows.loc[off, "position"], state[off]):
        out.setdefault(int(track), {})[int(position)] = str(name)
    return out


def place_lineage(root: int, daughters: Mapping[int, Sequence[int]]) -> tuple[dict[int, float], list[int], list]:
    """``({track: row}, leaves, connectors)`` of the lineage rooted at *root*, by ``lineage_compute.layout_lineage``'s rule:
    leaves on consecutive rows in a depth-first walk that visits daughters in ascending track id, a track with daughters at
    their mean row; a connector ``(mother, (daughter rows))`` per fork. *daughters* is ``{track: its daughters, ascending}``."""
    order, stack = [], [root]
    while stack:
        track = stack.pop()
        order.append(track)
        stack.extend(reversed(daughters.get(track, ())))
    leaves = [t for t in order if not daughters.get(t)]
    row = {leaf: float(n) for n, leaf in enumerate(leaves)}
    for track in reversed(order):
        if daughters.get(track):
            row[track] = float(np.mean([row[d] for d in daughters[track]]))
    forks = [(t, [row[d] for d in daughters[t]]) for t in order if daughters.get(t)]
    return row, leaves, forks


def edited_cells(entries: Sequence, fov: str) -> set[tuple[str, int]]:
    """``{(timepoint, label)}`` of field *fov*'s cells that one of *entries* (the editor's saved edits,
    ``editor_tools_compute.Entry``) names, by the inspector's rule (``inspector_compute.op_cells``)."""
    want = normalize_fov(fov)
    return {(tp, label) for entry in entries for op in entry.ops for f, tp, label in op_cells(op) if f == want}


def band_layout(links: pd.DataFrame, timepoints: Sequence[str], bounds: Mapping[str, tuple[str, str]],
                fates: Mapping[int, str] | None = None, edited: Iterable[tuple[str, int]] = ()) -> BandLayout:
    """The :class:`BandLayout` of every lineage of one field's effective *links* over the field's *timepoints*.

    Each lineage is placed by :func:`place_lineage`, which is ``layout_lineage``'s walk on plain dicts: ``layout_lineage``
    itself reads its table row by row through pandas, about a millisecond a lineage, which on a field of a hundred lineages
    is a delay a person sees after every edit. ``tests/test_tracking_editor_lineage_compute.py`` holds the two to the same
    rows and connectors. *edited* is :func:`edited_cells`: each that is in a track now becomes a mark in ``edits``.
    """
    rows = _positioned(links, timepoints)
    table = track_rows(links, timepoints, fates)
    if not len(table):
        return EMPTY
    ids = [int(t) for t in table["track_id"]]
    first = dict(zip(ids, (int(v) for v in table["first_index"])))
    last = dict(zip(ids, (int(v) for v in table["last_index"])))
    root_of = dict(zip(ids, (int(v) for v in table["root_track_id"])))
    fate_of = dict(zip(ids, (str(v) for v in table["fate"])))
    edited_of = dict(zip(ids, (bool(v) for v in table["edited"])))
    daughters: dict[int, list[int]] = {}
    for track, parent in zip(ids, table["parent_track_id"]):              # ids ascending: daughters come out in order
        if not pd.isna(parent) and int(parent) in root_of and root_of[int(parent)] == root_of[track] and track != root_of[track]:
            daughters.setdefault(int(parent), []).append(track)
    roots = sorted({r for r in root_of.values() if r in first}, key=lambda r: (first[r], r))
    branches, connectors, lineages, offset = {}, [], [], 0
    for root in roots:
        row, leaves, forks = place_lineage(root, daughters)
        for track, y in row.items():
            branches[track] = Branch(track, root, first[track], last[track], offset + y, fate_of[track], edited_of[track],
                                     not daughters.get(track))
        for mother, rows_of in forks:
            # The Lineage view joins a mother's last cell to each daughter's first; here a cell is a step wide, so the join
            # is at the edge between them, and a daughter that starts the frame after her mother needs no step to it.
            edge = last[mother] + 0.5
            connectors.append((edge, offset + min(rows_of), edge, offset + max(rows_of)))
            for daughter in daughters[mother]:
                if first[daughter] - 0.5 != edge:
                    connectors.append((edge, offset + row[daughter], first[daughter] - 0.5, offset + row[daughter]))
        lineages.append((root, offset, len(leaves)))
        offset += len(leaves)
    cells: dict[int, dict[int, int]] = {}
    track_of: dict[tuple[int, int], int] = {}
    for track, position, label in zip(rows["track_id"].astype("int64").tolist(), rows["position"].tolist(),
                                      rows["nucleus_id"].astype("int64").tolist()):
        cells.setdefault(track, {})[position] = label
        track_of[(position, label)] = track
    return BandLayout(branches, tuple(connectors), tuple(lineages), offset, cells, track_of, _loose(rows, links, bounds),
                      place_edits(track_of, timepoints, edited))


def place_edits(track_of: Mapping[tuple[int, int], int], timepoints: Sequence[str],
                edited: Iterable[tuple[str, int]]) -> dict[int, tuple[int, ...]]:
    """``{track: (position, …)}`` of the *edited* cells (:func:`edited_cells`) that a track holds, by ``BandLayout.track_of``;
    a cell in no track (an edit removed it) is left out."""
    position_of = {str(t): i for i, t in enumerate(timepoints)}
    edits: dict[int, set[int]] = {}
    for timepoint, label in edited:
        position = position_of.get(str(timepoint))
        track = track_of.get((position, int(label))) if position is not None else None
        if track is not None:
            edits.setdefault(track, set()).add(position)
    return {track: tuple(sorted(at)) for track, at in edits.items()}


# ── what the band says and where it scrolls ──────────────────────────────────────────────────────────────────

def count_words(lineages: int) -> str:
    """The band's own name with its count: ``1 lineage``, ``5 lineages``."""
    return f"{lineages} lineage{'' if lineages == 1 else 's'}"


def hover_words(layout: BandLayout, track: int, position: float, timepoints: Sequence[str]) -> str:
    """The tooltip of the branch of *track* at *position*: ``Cell 5 · track 6 · 02h00m``, with how the track ends when the
    pointer is at its last cell, and a word when an edit of this window names that cell (``edited here``) or, failing that,
    a correction touched the track (``track edited``)."""
    near = layout.cell_near(track, position)
    branch = layout.branches.get(track)
    if near is None or branch is None:
        return ""
    at, label = near
    words = f"Cell {label} · track {track} · {timepoints[at] if 0 <= at < len(timepoints) else at}"
    if at == branch.last and branch.fate in FATE_WORDS:
        words += f" · {FATE_WORDS[branch.fate]}"
    if at in layout.edits.get(track, ()):
        words += " · edited here"
    elif branch.edited:
        words += " · track edited"
    return words


def window_ticks(position: int, count: int) -> tuple[int, ...]:
    """The positions of the previous and the next frame on show around *position*, as the band's head marks them: one or none
    at the field's ends, none with no frame on show."""
    if count <= 0 or not 0 <= position < count:
        return ()
    return tuple(p for p in (position - 1, position + 1) if 0 <= p < count)


#: The steps a time tick may take, in frames: the smallest that gives no more than ``most`` ticks is used.
TICK_STEPS = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)


def time_ticks(count: int, start: float = 0.0, most: int = 5) -> tuple[int, ...]:
    """The field positions the band's head labels with their time: every multiple of the smallest step in ``TICK_STEPS``
    that gives at most *most* of them, from *start* (the first position whose label clears the key) to the last frame."""
    first = max(0, int(np.ceil(start)))
    if count <= 0 or first > count - 1:
        return ()
    for step in TICK_STEPS:
        ticks = tuple(p for p in range(first, count) if p % step == 0)
        if len(ticks) <= most:
            return ticks
    return (first,)


def row_ids(layout: BandLayout) -> dict[int, int]:
    """``{row: track}`` of the ids the band's gutter writes: the leaf on each whole row (every row holds exactly one leaf; a
    track that divided sits between its daughters' rows and is named by its hover text)."""
    return {int(b.row): b.track for b in layout.branches.values() if b.leaf and float(b.row).is_integer()}


def scroll_to_show(layout: BandLayout, track: int, top: float, visible: int) -> float:
    """The first row to show so *track*'s lineage is in view: *top* unchanged when the branch already is, else the lineage's
    first row, or (a lineage taller than the band) the row that puts the branch in the middle."""
    branch = layout.branches.get(track)
    span = None if branch is None else layout.lineage(branch.root)
    if span is None:
        return top
    first, rows = span
    if first >= top and first + rows <= top + visible:
        return top
    if rows <= visible:
        target = first
    elif top <= branch.row - 0.5 and branch.row + 0.5 <= top + visible:
        return top
    else:
        target = branch.row + 0.5 - visible / 2.0
    return float(max(0.0, min(target, max(layout.rows - visible, 0))))
