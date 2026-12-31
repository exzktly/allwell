"""What the editor's cell inspector says, worked out from plain data with no widget (row U30, U31, U32).

The inspector (:mod:`.editor_inspector_view`) is a column beside the three-frame strip that answers "what is this cell?"
without leaving the editor. It is in one of three states, each a frozen dataclass here so the widget only has to draw it and
a test can compare it with ``==``:

- :class:`CellState`, **one cell**: the cell the tools picked (or the focus a jump chose), else the one under the pointer
  as a *Hovering* preview. Identity, lineage as chips that jump, measurements, status, the edits made to it, a copy action.
- :class:`SummaryState`, **nothing picked**: the frame's cells by link state (each row also the key to its state's outline
  color, with the key's other entries under them: :attr:`SummaryState.extras`), the lost cells as links to each, the problems
  left to the end of the field, the edits of this session and what is saved.
- :class:`PairState`, **two cells picked for Swap or Merge**: one column per cell; Swap says each cell's parent now and after,
  Merge each area and the merged area.

**Where the numbers come from.** Never from a read made here. A cell's measurements are the *effective* row: the well's row
in the cache (``data_loading.get_rows``, which the mask-edit projector has already carried the edits onto) overlaid with the
mask-edit plan's own record for the cells an edit reshaped or created (:class:`FrameRows`, read on a worker by
:mod:`._inspector_reads`). So a reshaped cell shows the area measured in its new outline, whether or not the cache has been
re-projected yet. **A value that was not measured is never shown as 0**: it reads :data:`NOT_MEASURED`, with the projector's
reason (``MaskPlan.unmeasured``, ``.shortfalls``, ``.neighbours_unmeasured``) as :attr:`Measure.reason` when it gave one.

**Verdict layers.** The cache's row carries the run's verdict columns (``data_loading.VERDICT_LAYERS``, ``Included``); a
column that is ``0`` names a layer that excludes the cell, so "excluded by" costs nothing beyond the row already in hand.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import pandas as pd

from domain.image_identity import normalize_fov
from pipeline.shape_features import is_shape_column, label_for
from review.data.data_loading import VERDICT_LAYERS
from review.features.tracking import editor_legend_compute as lc
from review.features.tracking import editor_tools_compute as tc
from review.features.tracking import link_state_compute as states
from review.features.tracking import problem_search_compute as psc
from review.features.tracking import strip_compute, units_compute

#: What a measurement that was not made reads, wherever it is shown. Never ``0``: zero is a measurement.
NOT_MEASURED = "not measured"
READING_VALUE = "reading…"                  # a pair's area while the cell's row is held back until a landing
#: The title of the section the per-channel statistics are kept folded in.
MORE_TITLE = "Per-channel statistics"
YES, NO = "yes", "no"
#: The words of the status line.
RESHAPED, CREATED, TRACK_EDITED, UNTRACKED_WORDS = "Reshaped", "Created", "Track edited", "Removed from the tracks"
#: What the inspector says while a frame's rows are being read, and when a cell has none.
READING = "Reading this cell's measurements…"
NO_ROW = "The measurement table has no row for this cell."

MEAN, TOTAL = "_mean_intensity", "_total_intensity"
#: The per-channel statistics kept behind the fold, by column suffix.
EXTRA_SUFFIXES = {"_max_intensity": "max intensity", "_min_intensity": "min intensity", "_std_intensity": "std intensity"}
SMFISH_SUFFIX = "_smfish_count"
AREA, REGION_AREA, BORDER, EDGE_FOCUS = "area_px", "qc_region_area", "qc_touches_border", "qc_edge_focus"
SHAPE_PREFIX = "shape_"
SOLIDITY_COLUMNS = ("shape_solidity", "solidity")

#: What the cells linked to a cell are called (:func:`relative_names`): another frame of the same track, or a division.
PREVIOUS_FRAME, NEXT_FRAME, PARENT, DAUGHTERS = "Previous frame", "Next frame", "Parent", "Daughters"
#: The same track across a gap: the linked cell is not in the neighbouring frame.
EARLIER_FRAME, LATER_FRAME = "Earlier frame", "Later frame"

Cell = tuple[str, str, int]


# ── the plain data the widget draws ─────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Chip:
    """A button that goes to a cell: its words, and the ``(timepoint, label)`` it names."""

    text: str
    timepoint: str
    label: int


@dataclass(frozen=True)
class Measure:
    """One line of measurements: its name, the value as shown and, when it was not measured, the reason if one is known."""

    name: str
    value: str
    reason: str = ""


@dataclass(frozen=True)
class EditLine:
    """One saved edit that touched the cell: *key* names it to ``EditorTools.undo_entry``."""

    key: str
    words: str


@dataclass(frozen=True)
class CellState:
    """One cell, as the inspector shows it."""

    label: int
    timepoint: str
    frame: int                                   # 1-based position of the frame in the field
    frames: int
    hovering: bool
    link_state: str
    track_id: int | None
    parent: Chip | None
    daughters: tuple[Chip, ...]
    track_start: Chip | None
    track_end: Chip | None
    measures: tuple[Measure, ...]
    more: tuple[Measure, ...]
    status: tuple[str, ...]
    excluded_by: tuple[str, ...]
    edits: tuple[EditLine, ...]
    notes: tuple[str, ...]
    reading: bool = False
    same_state: tuple[int, ...] = ()             # every cell of the frame in this cell's link state, in label order
    focused: bool = False                        # the cell is the focus a jump, a chip or a count set (no tool picked it)
    parent_name: str = PREVIOUS_FRAME            # what the link to ``parent`` is called (:func:`relative_names`)
    daughters_name: str = NEXT_FRAME             # what the links to ``daughters`` are called

    @property
    def next_like_this(self) -> int | None:
        """The next cell of the frame in the same link state after this one in label order (wrapping), or ``None`` when this
        is the only one."""
        others = [n for n in self.same_state if n != self.label]
        if not others:
            return None
        return next((n for n in others if n > self.label), others[0])

    @property
    def title(self) -> str:
        return f"Cell {self.label}"

    @property
    def subtitle(self) -> str:
        track = "no track" if self.track_id is None else f"track {self.track_id}"
        return f"{track} · {self.timepoint} (frame {self.frame} of {self.frames})"

    @property
    def state_word(self) -> str:
        return states.WORDS[self.link_state]

    def copy_text(self) -> str:
        """The cell's values as text for the clipboard: a header line, then one ``name<TAB>value`` line per measurement."""
        head = f"{self.title} · {self.subtitle} · {self.state_word}"
        return "\n".join([head, *(f"{m.name}\t{m.value}" for m in (*self.measures, *self.more))])


@dataclass(frozen=True)
class CountLine:
    """One link state's count in the frame, and which cells they are (what the count cycles through)."""

    state: str
    word: str
    labels: tuple[int, ...]

    @property
    def count(self) -> int:
        return len(self.labels)


@dataclass(frozen=True)
class ProblemLine:
    """One kind of problem left from the frame shown to the end of the field."""

    kind: str
    word: str
    count: int


@dataclass(frozen=True)
class SummaryState:
    """The frame as a whole, with nothing picked."""

    timepoint: str | None
    frame: int
    frames: int
    cells: int
    counts: tuple[CountLine, ...]
    lost: tuple[int, ...]
    problems: tuple[ProblemLine, ...]
    edits: int
    saved: str
    reading: bool = False
    lost_timepoint: str | None = None            # the previous frame, where the lost cells are
    by_track: bool = False                       # the outlines are by track: the link-state rows key no outline
    extras: tuple[lc.Entry, ...] = ()            # the key's entries besides the link states (track, peek, ghost)
    z_note: str = ""                             # which image of a stack the frame is (``As measured · max of 11 planes``)


@dataclass(frozen=True)
class PairColumn:
    """One of two (or more) cells picked together: its place in the tracks, its area and its parent now and after a swap."""

    label: int
    track_id: int | None
    link_state: str
    area: str
    parent_now: str
    parent_after: str


@dataclass(frozen=True)
class PairState:
    """Cells picked for Swap (two) or Merge (two or more), one column each."""

    mode: str                                    # tc.SWAP or tc.MERGE
    timepoint: str
    columns: tuple[PairColumn, ...]
    merged_area: str                             # Merge: the area the merged cell will have ("" for Swap)
    sentence: str


InspectorState = CellState | SummaryState | PairState


@dataclass
class FrameRows:
    """What one field-frame's cells measure, as read on a worker: ``rows`` maps a label to its effective row, ``reshaped`` /
    ``created`` the cells a mask edit made so, ``removed`` those a mask edit took out, ``untracked`` those a track edit took
    out of the tracks, and ``reasons`` the projector's word for a value it could not give (per label, per column; ``"*"`` for
    every measurement of the cell). ``error`` is set when the read failed."""

    fov: str
    timepoint: str
    rows: dict[int, dict] = field(default_factory=dict)
    reshaped: frozenset = frozenset()
    created: frozenset = frozenset()
    removed: frozenset = frozenset()
    untracked: frozenset = frozenset()
    reasons: dict[int, dict[str, str]] = field(default_factory=dict)
    error: str = ""


# ── numbers ─────────────────────────────────────────────────────────────────────────────────────────────────


def as_number(value: object) -> float | None:
    """*value* as a finite float, or ``None`` when it is missing, not a number or not finite."""
    if value is None or isinstance(value, str) and not value.strip():
        return None
    try:
        number = float(value)                    # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


#: Decimals a measurement is shown to, chosen by its column and never by the number (row U76), so every value of one kind
#: reads alike on every cell: ``11.0`` beside ``430.0`` for a centroid, never ``11`` beside ``430.0``. Pixel counts and
#: summed intensities are whole numbers; a ratio of 0 to 1 (and an angle in radians) to three decimals; everything else
#: (a mean, a spread, a coordinate, a length) to a tenth.
WHOLE, TENTH, THOUSANDTH = 0, 1, 3
#: Columns that count pixels or spots, or sum a channel over the cell: whole numbers.
WHOLE_COLUMNS = (AREA, REGION_AREA, "shape_area")
WHOLE_SUFFIXES = (TOTAL, SMFISH_SUFFIX)
#: Words in a column's name that make it a ratio or an angle: three decimals.
RATIO_WORDS = ("solidity", "circularity", "eccentricity", "extent", "orientation", "focus", "ratio", "roundness")


def decimals_for(column: str) -> int:
    """How many decimals *column*'s values are shown to (see :data:`WHOLE`)."""
    name = str(column).lower()
    if name in WHOLE_COLUMNS or name.endswith(WHOLE_SUFFIXES):
        return WHOLE
    if any(word in name for word in RATIO_WORDS):
        return THOUSANDTH
    return TENTH


def format_number(value: float, decimals: int = TENTH) -> str:
    """A measurement as shown: to *decimals* places, the same for every value of its column (:func:`decimals_for`), so a
    whole number is ``11.0`` in a column shown to a tenth, never ``11`` (``212``, ``41.2``, ``0.940``)."""
    text = f"{float(value):.{int(decimals)}f}"
    return "0" if decimals == WHOLE and text == "-0" else text


def _words(column: str) -> str:
    return column.replace("_", " ")


def _channel(prefix: str) -> str:
    return prefix.upper()


def _measure(name: str, column: str, row: Mapping, reasons: Mapping[str, str], *, flag: bool = False) -> Measure:
    """The line for *column* of *row*: its value, or :data:`NOT_MEASURED` with the reason for that column (else the cell's)."""
    number = as_number(row.get(column))
    if number is None:
        return Measure(name, NOT_MEASURED, reasons.get(column) or reasons.get("*", ""))
    if flag:
        return Measure(name, YES if number else NO)
    return Measure(name, format_number(number, decimals_for(column)))


def measures_of(row: Mapping | None, reasons: Mapping[str, str] | None = None,
                focus_label: str = "Edge focus") -> tuple[tuple[Measure, ...], tuple[Measure, ...]]:
    """``(shown, folded)``: the measurement lines of an effective *row*, in the order the inspector lists them.

    Shown: ``area_px``; each channel's mean then total intensity (channels in the row's column order); solidity and the other
    ``shape_*`` columns; ``qc_region_area``; ``qc_touches_border`` as yes or no; ``qc_edge_focus``; each channel's
    ``*_smfish_count``. Folded: each channel's max, min and std intensity. A column the row does not have is not listed; one
    it has with no number reads :data:`NOT_MEASURED`.
    """
    if not row:
        return (), ()
    reasons = reasons or {}
    columns = [str(c) for c in row]
    shown: list[Measure] = []
    if AREA in columns:
        shown.append(_measure("Area (px)", AREA, row, reasons))
    prefixes = [c[: -len(MEAN)] for c in columns if c.endswith(MEAN)]
    for prefix in prefixes:
        shown.append(_measure(f"{_channel(prefix)} mean intensity", prefix + MEAN, row, reasons))
        if prefix + TOTAL in columns:
            shown.append(_measure(f"{_channel(prefix)} total intensity", prefix + TOTAL, row, reasons))
    solidity = next((c for c in SOLIDITY_COLUMNS if c in columns), None)
    if solidity is not None:
        shown.append(_measure("Solidity", solidity, row, reasons))
    for column in columns:
        if is_shape_column(column) and column != solidity:
            name = f"Shape {_words(column[len(SHAPE_PREFIX):])}" if column.startswith(SHAPE_PREFIX) else label_for(column)
            shown.append(_measure(name, column, row, reasons))
    if REGION_AREA in columns:
        shown.append(_measure("Region area (px)", REGION_AREA, row, reasons))
    if BORDER in columns:
        shown.append(_measure("Touches border", BORDER, row, reasons, flag=True))
    if EDGE_FOCUS in columns:
        shown.append(_measure(focus_label, EDGE_FOCUS, row, reasons))
    for column in columns:
        if column.endswith(SMFISH_SUFFIX):
            shown.append(_measure(f"{_channel(column[: -len(SMFISH_SUFFIX)])} smFISH count", column, row, reasons))
    folded = [
        _measure(f"{_channel(prefix)} {words}", prefix + suffix, row, reasons)
        for prefix in prefixes for suffix, words in EXTRA_SUFFIXES.items() if prefix + suffix in columns
    ]
    return tuple(shown), tuple(folded)


def excluded_by(row: Mapping | None) -> tuple[str, ...]:
    """The layers that exclude the cell: each verdict column of *row* that is ``0`` (named without ``_Pass``), and cell gating
    when ``Included`` is ``0``. A verdict that is missing or unreadable keeps the cell, as ``data_loading.df_included_mask``
    reads it."""
    if not row:
        return ()
    names = []
    for column in ("Included", *VERDICT_LAYERS):
        number = as_number(row.get(column))
        if number is not None and number == 0:
            names.append("Cell gating" if column == "Included" else _words(column.removesuffix("_Pass")))
    return tuple(names)


# ── the edits that touched a cell ───────────────────────────────────────────────────────────────────────────


def op_cells(op: Mapping) -> set[Cell]:
    """Every cell ``(field, timepoint, label)`` an operation names: a mask op's ``label`` / ``labels`` / ``into`` on its own
    frame, a track op's ``cell`` / ``parent`` / ``child``."""
    out: set[Cell] = set()
    fov, tp = op.get("fov"), op.get("timepoint")
    if fov is not None and tp is not None:
        names = [op[k] for k in ("label", "into") if op.get(k) is not None] + list(op.get("labels") or ())
        out.update((normalize_fov(fov), str(tp), int(n)) for n in names)
    for key in ("cell", "parent", "child"):
        found = op.get(key)
        if isinstance(found, (list, tuple)) and len(found) == 3:
            out.add((normalize_fov(found[0]), str(found[1]), int(found[2])))
    return out


def edits_to(entries: Sequence[tc.Entry], fov: str, timepoint: str, label: int) -> tuple[EditLine, ...]:
    """The saved edits (oldest first) with an operation that names the cell, each keyed by its first operation's id."""
    cell = (normalize_fov(fov), str(timepoint), int(label))
    return tuple(EditLine(e.ops[0]["id"], e.words) for e in entries if e.ops and any(cell in op_cells(op) for op in e.ops))


# ── the lineage ─────────────────────────────────────────────────────────────────────────────────────────────


def _chip(timepoint: str, label: int) -> Chip:
    return Chip(f"{label} @ {timepoint}", timepoint, label)


def track_ends(links: pd.DataFrame | None, fov: str, track_id: int | None, timepoints: Sequence[str]) -> tuple[Chip | None, Chip | None]:
    """The first and last cell of track *track_id* in *fov*, as chips ``Starts <tp>`` and ``Ends <tp>`` that name that cell;
    ``(None, None)`` for a cell in no track or a table with no ``track_id``."""
    if track_id is None or links is None or not len(links) or "track_id" not in links.columns:
        return None, None
    order = {str(t): i for i, t in enumerate(timepoints)}
    rows = links[(links["fov"].astype(str) == str(fov)) & (links["track_id"] == track_id)]
    cells = sorted(((order.get(str(t), len(order)), str(t), int(n)) for t, n in zip(rows["timepoint"], rows["nucleus_id"])))
    if not cells:
        return None, None
    first, last = cells[0], cells[-1]
    return Chip(f"Starts {first[1]}", first[1], first[2]), Chip(f"Ends {last[1]}", last[1], last[2])


def relative_names(links: pd.DataFrame | None, fov: str, timepoints: Sequence[str], timepoint: str,
                   parent: tuple[str, int] | None, daughters: Sequence[tuple[str, int]]) -> tuple[str, str]:
    """What the cell's link backwards (to *parent*) and its links forwards (to *daughters*) are called, by what they are.

    Across a division (:func:`.strip_compute.is_division`, the rule the strip's captions and the editor's messages share)
    the words are :data:`PARENT` backwards and :data:`DAUGHTERS` forwards. A single link stays on the track, so it names a frame: the neighbouring one of *timepoints*, or an earlier or
    later one when the link reaches across a gap. With no link the neighbouring frame is named."""
    order = {str(t): i for i, t in enumerate(timepoints)}

    def frames_apart(other: str) -> int:
        return abs(order.get(str(other), 0) - order.get(str(timepoint), 0))

    before, after = PREVIOUS_FRAME, NEXT_FRAME
    if parent is not None:
        if strip_compute.divides(links, fov, *parent):
            before = PARENT
        elif frames_apart(parent[0]) > 1:
            before = EARLIER_FRAME
    if strip_compute.is_division(daughters):
        after = DAUGHTERS
    elif daughters and frames_apart(daughters[0][0]) > 1:
        after = LATER_FRAME
    return before, after


def _status(label: int, rows: FrameRows | None, track_edited: bool) -> tuple[str, ...]:
    out = []
    if rows is not None and label in rows.created:
        out.append(CREATED)
    elif rows is not None and label in rows.reshaped:
        out.append(RESHAPED)
    if track_edited:
        out.append(TRACK_EDITED)
    if rows is not None and label in rows.untracked:
        out.append(UNTRACKED_WORDS)
    return tuple(out)


Z_POSITION = "Z position"


def z_position_of(links: pd.DataFrame | None, fov: str, timepoint: str, label: int, um_per_plane_index: float | None,
                  depth: int | None) -> str:
    """The cell's *Z position* line (``12.5 µm (plane 6 of 11)``, ``plane 6 of 11 · Z step not recorded``), or ``""`` when the
    cell has none: a 2-D dataset (its links have no ``z_index``), a cell the links do not hold, or one with no Z position."""
    if links is None or not len(links) or "z_index" not in links.columns:
        return ""
    found = links[(links["fov"].astype(str) == str(fov)) & (links["timepoint"].astype(str) == str(timepoint))
                  & (links["nucleus_id"] == int(label))]
    z = as_number(found["z_index"].iloc[0]) if len(found) else None
    return "" if z is None else units_compute.z_position_text(z, um_per_plane_index, depth)


def build_cell(
    label: int,
    timepoint: str,
    timepoints: Sequence[str],
    fov: str,
    links: pd.DataFrame | None,
    link_state: str,
    tracks: Mapping[tuple[str, int], int],
    rows: FrameRows | None,
    entries: Sequence[tc.Entry],
    *,
    hovering: bool = False,
    reading: bool = False,
    focused: bool = False,
    cell_states: Mapping[int, str] | None = None,
    focus_label: str = "Edge focus",
    z_position: str = "",
) -> CellState:
    """The state for cell *label* of the frame *timepoint*: *rows* is what the worker read for that frame (``None`` while it is
    being read), *tracks* ``overlay_compute.track_ids``, *entries* the window's saved edits, *cell_states* the link state of
    every cell of the frame (what ``same_state`` is made from), *focus_label* the name of the focus line (``Edge focus``,
    or ``Edge focus (on the max projection)`` when the dataset measured it on a projection), *z_position* the words of a
    whole-volume run's :func:`z_position_of` (the first line of the measurements; ``""`` for a 2-D dataset adds none)."""
    track_id = tracks.get((str(timepoint), int(label)))
    parent = strip_compute.parent_of(links, fov, timepoint, label)
    daughters = strip_compute.daughters_of(links, fov, timepoint, label)
    start, end = track_ends(links, fov, track_id, timepoints)
    parent_name, daughters_name = relative_names(links, fov, timepoints, timepoint, parent, daughters)
    row = None if rows is None else rows.rows.get(label)
    reasons = {} if rows is None else rows.reasons.get(label, {})
    shown, folded = measures_of(row, reasons, focus_label)
    if z_position:
        shown = (Measure(Z_POSITION, z_position), *shown)
    notes: list[str] = []
    if rows is None:
        notes.append(READING)
    elif rows.error:
        notes.append(f"The measurements could not be read: {rows.error}")
    elif row is None:
        notes.append(READING if reading else NO_ROW)
    notes.extend(dict.fromkeys(m.reason for m in (*shown, *folded) if m.reason))
    edited = bool(links is not None and len(links) and "track_edited" in links.columns and track_id is not None
                  and links[(links["fov"].astype(str) == str(fov)) & (links["track_id"] == track_id)]["track_edited"].any())
    index = list(timepoints).index(timepoint) if timepoint in timepoints else 0
    return CellState(
        label=int(label), timepoint=str(timepoint), frame=index + 1, frames=len(timepoints), hovering=hovering,
        link_state=link_state, track_id=track_id,
        parent=None if parent is None else _chip(*parent),
        daughters=tuple(_chip(t, n) for t, n in daughters),
        track_start=start, track_end=end, measures=shown, more=folded,
        status=_status(int(label), rows, edited), excluded_by=excluded_by(row),
        edits=edits_to(entries, fov, timepoint, label), notes=tuple(notes), reading=reading or rows is None,
        same_state=tuple(sorted(n for n, st in (cell_states or {}).items() if st == link_state)), focused=focused,
        parent_name=parent_name, daughters_name=daughters_name,
    )


# ── the frame as a whole ────────────────────────────────────────────────────────────────────────────────────

NO_EDITS = "No edits in this window yet."
#: The no-break space that keeps a number with its unit in a sentence that wraps.
NBSP = "\u00a0"
#: The problem rows' labels: each is plural and names what it counts. The first two count cells; *Divisions ahead* counts
#: division events (a mother where she divides, ``problem_search_compute``'s division search) from this frame on, not the
#: cells in a division the link-state row above counts (row U81).
PROBLEM_WORDS = {psc.NO_PARENT: "Cells with no parent", psc.NO_DAUGHTER: "Cells with no daughter", psc.DIVISION: "Divisions ahead"}
#: The *Cells by link state* rows' labels: the state's words, except the division's, which says that the row counts cells (a
#: mother where she divides and the two daughters where they appear), so it is not read as a count of divisions (row U81).
COUNT_WORDS = {**states.WORDS, states.DIVISION: "In a division"}


def saved_words(edits: int, reading: bool) -> str:
    """What the summary says about the edits: how many this window saved (every one is written as it is made) and, while the
    measurements are being read again, that."""
    if not edits:
        return NO_EDITS
    text = f"{edits} edit{'s' if edits != 1 else ''} this session, all saved."
    return text + (" Measuring the edited cells…" if reading else "")


def build_summary(
    timepoint: str | None,
    timepoints: Sequence[str],
    cell_states: Mapping[int, str],
    lost: Sequence[int],
    problems: Mapping[str, Sequence[psc.Address]],
    edits: int,
    *,
    reading: bool = False,
    by_track: bool = False,
    peeking: bool = False,
    z_note: str = "",
) -> SummaryState:
    """The summary of the frame *timepoint*: its cells counted by link state, the cells it lost (cells of the frame before),
    the problems at or after it (*problems* maps each ``problem_search_compute`` kind to every address of the field, which is
    filtered here), and the key's entries besides the link states for the outline mode *by_track*, the peek and the ghosts."""
    tps = list(timepoints)
    here = tps.index(timepoint) if timepoint in tps else 0
    counts = tuple(
        CountLine(state, COUNT_WORDS[state], tuple(sorted(n for n, s in cell_states.items() if s == state)))
        for state in states.STATES)
    ahead = tuple(ProblemLine(kind, PROBLEM_WORDS[kind], sum(1 for i, _n in problems.get(kind, ()) if i >= here))
                  for kind in psc.KINDS)
    lost_cells = tuple(sorted(int(v) for v in lost))
    before = tps[here - 1] if timepoint in tps and here > 0 else None
    return SummaryState(
        timepoint=timepoint, frame=here + 1 if timepoint is not None else 0, frames=len(timepoints), cells=len(cell_states),
        counts=counts, lost=lost_cells, problems=ahead, edits=edits, saved=saved_words(edits, reading),
        reading=reading, lost_timepoint=before, by_track=by_track,
        extras=lc.extra_entries(by_track, peeking, bool(lost_cells)), z_note=z_note)


# ── what a folded section says on its header ────────────────────────────────────────────────────────────────


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


#: The title of the frame summary's lost-cells section names the frame they were lost after (row U52): ``Lost after 01h30m``.
LOST_TITLE = "Lost after {time}"
#: The inspector's title over the frame summary (row U46): the time and the frame are the toolbar's, said once.
SUMMARY_HEADING = "This frame"


def lost_title(state: "SummaryState") -> str:
    """The lost-cells section's title for *state*: the frame they were lost after, or the previous frame unnamed."""
    return LOST_TITLE.format(time=state.lost_timepoint or "the previous frame")


def section_summaries(state: InspectorState) -> dict[str, str]:
    """``{section title: the line its header shows while it is folded}``, the way the Properties panel's sections preview
    what they hold. The words are worked out here so a test can read them without a widget."""
    if isinstance(state, CellState):
        out = {"Links": "no track" if state.track_id is None else f"track {state.track_id}",
               "Measurements": _plural(len(state.measures), "value"),
               "Status": ", ".join(state.status) if state.status else "Original",
               "Edits to this cell": _plural(len(state.edits), "edit") if state.edits else "none"}
        if state.more:
            out[MORE_TITLE] = str(len(state.more))      # the count alone: its title leaves no room for the noun
        return out
    if isinstance(state, SummaryState):
        return {"Cells by link state": _plural(state.cells, "cell"),
                lost_title(state): _plural(len(state.lost), "cell") if state.lost else "none",
                "Problems ahead": str(sum(p.count for p in state.problems)),
                "Edits": _plural(state.edits, "edit") if state.edits else "none"}
    return {"The two cells": "cells " + ", ".join(str(c.label) for c in state.columns),
            "Merged cell": state.merged_area}


# ── two cells ───────────────────────────────────────────────────────────────────────────────────────────────


def _parent_words(parent: tuple[str, int] | None) -> str:
    return "none" if parent is None else f"{parent[1]} @ {parent[0]}"


def build_pair(
    mode: str,
    timepoint: str,
    fov: str,
    labels: Sequence[int],
    links: pd.DataFrame | None,
    link_states: Mapping[int, str],
    tracks: Mapping[tuple[str, int], int],
    rows: FrameRows | None,
    merged_pixels: int,
    *,
    reading: bool = False,
) -> PairState:
    """The state for cells *labels* picked for *mode* (Swap or Merge) on *timepoint*.

    Each column's area is the effective row's ``area_px`` (:data:`NOT_MEASURED` when the row has none, never ``0``). A Swap's
    parents are read from the effective links and exchanged (``tc.plan_swap``); a Merge's merged area is the pixel count of the
    cells together, *merged_pixels*, which is what the merged cell will measure. With *reading*, a cell whose row is held back
    until a landing shows :data:`READING_VALUE` rather than :data:`NOT_MEASURED`.
    """
    cells = [(fov, timepoint, int(v)) for v in labels]
    parents = [strip_compute.parent_of(links, fov, timepoint, v) for v in labels]
    after = list(parents)
    sentence = ""
    if mode == tc.SWAP and len(labels) == 2:
        plan = tc.plan_swap(links, cells[0], cells[1])
        if plan.parents is None:
            sentence = plan.refusal or ""
        else:
            after = [(plan.parents[1][1], plan.parents[1][2]), (plan.parents[0][1], plan.parents[0][2])]
            sentence = tc.swap_prompt(cells[0], cells[1], plan.parents)
    columns = []
    for k, label in enumerate(labels):
        row = None if rows is None else rows.rows.get(int(label))
        area = as_number(None if row is None else row.get(AREA))
        shown = (READING_VALUE if reading and row is None else NOT_MEASURED) if area is None else format_number(area, WHOLE)
        columns.append(PairColumn(
            label=int(label), track_id=tracks.get((str(timepoint), int(label))), link_state=link_states.get(int(label), states.NEITHER),
            area=shown, parent_now=_parent_words(parents[k]),
            parent_after=_parent_words(after[k]) if mode == tc.SWAP else ""))
    merged = ""
    if mode == tc.MERGE:
        merged = format_number(float(merged_pixels), WHOLE)
        names = f"{', '.join(str(v) for v in labels[:-1])} and {labels[-1]}"
        # A no-break space holds the area to its unit, so a wrap never leaves "of 1302" over "px" (row U82).
        sentence = f"Merging makes cells {names} one cell, {labels[0]}, of {merged}{NBSP}px, with no parent and no daughter."
    return PairState(mode, str(timepoint), tuple(columns), merged, sentence)
