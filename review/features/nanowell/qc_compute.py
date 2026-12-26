"""The QC view's model: every well and timepoint of a nanowell plate, each with the one state that says what needs
doing about it — read from the run's own records for the whole plate, never from the page's selection.

A timepoint's state comes from two records. The grid record (``nanowells/<well>_grid.json``) says whether the run
could number the timepoint's nanowells at all; the identity check's sidecar (``pipeline.nanowell_identity``) says
whether the numbers it gave name the same nanowells as at the well's reference timepoint. The grid status wins: a
timepoint with no addresses has nothing for the identity check to confirm, and reading it as *inconclusive* would
hide the remedy, which is an anchor. So, in order:

1. ``unaddressed`` with an anchor set that no run has used yet → **anchor waiting** (a re-run is the remedy);
2. ``unaddressed`` otherwise → **not addressed** (an anchor is the remedy; :attr:`QcCell.refused` when the last run
   tried the anchor set here and still could not address it);
3. any other status but ``ok`` → **not located** (no lattice, a refused orientation, …: an anchor cannot change it);
4. ``ok``, but what the run went by to find the array's centre did not agree → **sources disagree**, unless the verdict
   below is one that needs a look already, or *addresses agree* (:func:`_sources_disagree`);
5. ``ok`` → the identity check's verdict: contradicted, inconclusive, partial, not checked, reference, confirmed.

Which timepoints are *not addressed* and which have an *anchor waiting* is decided by
``anchor_queue_compute.waiting_items`` — the very function the *Resolve* walk reads — so the matrix and the queue
cannot disagree about what is waiting.

Reading it costs a hash of each well's sites table (the identity check's own staleness test), so
:func:`read_plate` runs on a worker; :func:`signature` is the cheap part that says when to read again.

Qt-free.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from review.features.nanowell import anchor_queue_compute as aqc
from review.features.nanowell.collect import timepoint_hours
from review.features.nanowell.identity_compute import HOW_TO_RUN
from util.timepoint import hours_label

NOT_ADDRESSED, ANCHOR_WAITING, NOT_LOCATED = "not_addressed", "anchor_waiting", "not_located"
CONTRADICTED, INCONCLUSIVE, PARTIAL = "contradicted", "inconclusive", "partial"
NOT_CHECKED, REFERENCE, CONFIRMED = "not_checked", "reference", "confirmed"
#: Addressed, though the run's own evidence of where the array's centre is disagreed. The identity check compares a well's
#: timepoints with one another, so a nanowell taken for the square at every one of them reads as *reference* and *confirmed*.
SOURCES_DISAGREE = "sources_disagree"
#: Two readings of the identity check's verdicts that need no look, though the check did not say *confirmed*:
#:
#: * **minor partial** — a *partial* timepoint that leaves out at most :data:`MINOR_PARTIAL_SHARE` of the nanowells it
#:   compared. The rest land on themselves and the left-out ones already stay out of every join; on a real plate 239
#:   of 336 timepoints needing a look were partial, 215 of them leaving out 1 % or less (the median was one nanowell).
#: * **addresses agree** — an *inconclusive* timepoint whose every address lands on itself and whose only doubt is the
#:   array's fitted centre (``nanowell_identity.compare``: beyond ``CENTRE_AGREEMENT_PITCHES``, short of
#:   ``CENTRE_CONTRADICTS_PITCHES``). On the same plate 65 were, spread from 0.75 to 1.42 pitches with no gap, and
#:   every one whose square was checked by hand was right: the rim fit is looser there than the check assumes, and
#:   the addresses are the stronger evidence.
#:
#: Both keep a state of their own, so the matrix says the check's own verdict was not *confirmed*; only the QC view
#: reads them this way, and the identity check's verdicts — which every other view reads — are unchanged.
MINOR_PARTIAL, ADDRESSES_AGREE = "minor_partial", "addresses_agree"
#: The most of its compared nanowells a partial timepoint may leave out and still be :data:`MINOR_PARTIAL`.
MINOR_PARTIAL_SHARE = 0.05
#: Every state a cell can hold, worst first: the legend's order.
QC_STATES = (NOT_ADDRESSED, ANCHOR_WAITING, NOT_LOCATED, CONTRADICTED, SOURCES_DISAGREE, INCONCLUSIVE, PARTIAL, NOT_CHECKED,
             MINOR_PARTIAL, ADDRESSES_AGREE, REFERENCE, CONFIRMED)
#: The states that need a look: a well holding any of them gets a row under *Wells: Needing a look*.
NEEDS_A_LOOK = (NOT_ADDRESSED, ANCHOR_WAITING, NOT_LOCATED, CONTRADICTED, SOURCES_DISAGREE, INCONCLUSIVE, PARTIAL, NOT_CHECKED)
#: The states a click opens on the Array view (an anchor's business); the rest open on the Identity view.
ARRAY_STATES = (NOT_ADDRESSED, ANCHOR_WAITING, NOT_LOCATED)
#: How each state is named on the legend and in the readout.
WORDS = {NOT_ADDRESSED: "not addressed", ANCHOR_WAITING: "anchor waiting", NOT_LOCATED: "not located",
         CONTRADICTED: "contradicted", SOURCES_DISAGREE: "sources disagree", INCONCLUSIVE: "inconclusive", PARTIAL: "partial", NOT_CHECKED: "not checked",
         MINOR_PARTIAL: "minor partial", ADDRESSES_AGREE: "addresses agree", REFERENCE: "reference",
         CONFIRMED: "confirmed"}
#: The states *Resolve* can walk: every state that needs a look and is a timepoint the Array view can show.
#: *Anchor waiting* is not one: its remedy is a re-run, not another look.
WALKABLE = (NOT_ADDRESSED, CONTRADICTED, SOURCES_DISAGREE, INCONCLUSIVE, PARTIAL, NOT_LOCATED)
#: What it walks until the user chooses otherwise: every state an anchor can act on, and partial, to look over.
#: Not located is left out: no anchor changes it, and its montage often shows nothing to see.
WALK_DEFAULT = (NOT_ADDRESSED, CONTRADICTED, SOURCES_DISAGREE, INCONCLUSIVE, PARTIAL)
#: The states a walk opens with *Set anchor* on, so a click on the central square anchors it and moves on: the
#: square was not found or not trusted. A partial timepoint registered cleanly, so it is opened to look at, and a
#: click there must not drop an anchor by accident; not located cannot take one.
ARMED = (NOT_ADDRESSED, CONTRADICTED, SOURCES_DISAGREE, INCONCLUSIVE)
#: The *Wells* control: only the wells needing a look, or every well with a grid record.
WELL_FILTERS = ("needing", "all")
_OK = "ok"


@dataclass(frozen=True)
class QcCell:
    well: str
    timepoint: str
    state: str
    why: str = ""
    left_out: int | None = None       # partial: how many nanowells the timepoint leaves out of joins over time
    refused: bool = False             # not addressed: the last run tried the anchor set here and could not use it
    grid_status: str = ""


@dataclass
class QcMatrix:
    """The plate's cells, ``(well, timepoint) -> QcCell``; a pair the well's grid record does not name has none."""

    wells: list
    timepoints: list
    cells: dict
    #: Why the anchors file could not be read, or ``""``: then no anchor can be told to be waiting.
    anchors_problem: str = ""
    #: Whether any well has an identity sidecar at all; without one every addressed timepoint reads *not checked*.
    checked_any: bool = False
    counts: dict = field(default_factory=dict)
    #: ``timepoint -> hours`` (``PlateRecords.times_h``): each column is headed by its hours, as the Timepoint control
    #: names it, rather than by the pipeline's label.
    times_h: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.counts:
            self.counts = {}
            for cell in self.cells.values():
                self.counts[cell.state] = self.counts.get(cell.state, 0) + 1

    def needing(self) -> list[str]:
        """The wells with any cell needing a look, in plate order."""
        bad = {cell.well for cell in self.cells.values() if cell.state in NEEDS_A_LOOK}
        return [well for well in self.wells if well in bad]

    def needing_count(self) -> int:
        return sum(n for state, n in self.counts.items() if state in NEEDS_A_LOOK)

    def shown_wells(self, which: str) -> list[str]:
        return list(self.wells) if which == "all" else self.needing()


@dataclass(frozen=True)
class PlateRecords:
    """What :func:`read_plate` reads from disk, before any state is decided."""

    grids: dict                       # well -> {timepoint -> grid block} (``anchor_queue_compute.grid_statuses``)
    verdicts: dict                    # well -> {timepoint -> (verdict, why)} (``pipeline.nanowell_identity``)
    excluded: dict                    # well -> {timepoint -> addresses} a partial timepoint leaves out
    anchors: dict                     # (well, timepoint) -> Anchor
    anchors_problem: str = ""
    checked_any: bool = False
    #: ``timepoint -> hours`` from the acquisition record (or the labels), as the page's tables get them.
    times_h: dict = field(default_factory=dict)
    #: well -> {timepoint -> nanowells the identity check compared}, for telling a minor partial timepoint.
    compared: dict = field(default_factory=dict)


def _stat(path: Path) -> tuple:
    try:
        st = path.stat()
    except OSError:
        return (path.name, None)
    return (path.name, st.st_mtime_ns, st.st_size)


def signature(data_dir, anchors_path) -> tuple:
    """Every file :func:`read_plate` depends on, by name, time and size: a different signature means read again.
    A run, a re-run, the identity check and a new anchor each change it. Only ``stat`` calls, but about three a well,
    which on a slow or synced disk took the GUI thread 30 to 100 s: it is taken on a worker
    (``_qc_controller.ensure_read``), never on the GUI thread."""
    from review.data.nanowell_focus_gate import nanowell_dir

    folder = nanowell_dir(data_dir)
    files = []
    if folder is not None and Path(folder).is_dir():
        files = [p for p in sorted(Path(folder).iterdir())
                 if p.name.endswith(("_grid.json", "_identity.json", ".csv"))]
        files += sorted(Path(folder).parent.glob("*_out.zip"))
    anchors = [Path(anchors_path)] if anchors_path is not None else []
    return (str(data_dir or ""), tuple(_stat(p) for p in files + anchors))


def read_plate(data_dir, anchors_path) -> PlateRecords:
    """Read every well's grid record, identity verdicts and exclusions, and the anchors file. For a worker: the
    identity check's verdicts hash each well's sites table to tell a current result from a stale one."""
    from pipeline.nanowell_identity import exclusions, sidecar_path, verdicts
    from review.data.nanowell_focus_gate import nanowell_dir
    from util.nanowell_anchors import AnchorsFileError, read_anchors

    folder = nanowell_dir(data_dir)
    grids = aqc.grid_statuses(folder)
    out_dir = Path(folder).parent if folder is not None else None
    found, left_out, compared, checked_any = {}, {}, {}, False
    for well, blocks in grids.items():
        found[well] = verdicts(out_dir, well, list(blocks))
        left_out[well] = exclusions(out_dir, well)
        checked_any = checked_any or sidecar_path(out_dir, well).is_file()
        compared[well] = _compared(out_dir, well)
    anchors, problem = {}, ""
    if anchors_path is not None:
        try:
            anchors = read_anchors(anchors_path)
        except AnchorsFileError as exc:
            problem = str(exc)
    tps = {tp for blocks in grids.values() for tp in blocks}
    times = timepoint_hours(data_dir, tps) if tps else {}
    return PlateRecords(grids, found, left_out, anchors, problem, checked_any, times, compared)


def _compared(out_dir, well: str) -> dict:
    """``timepoint -> nanowells compared`` from the well's sidecar, read without hashing again: :func:`read_plate`'s
    ``verdicts`` has just decided whether it is current, and a stale one gives every timepoint *not checked*, so its
    counts are never read."""
    from pipeline.nanowell_identity import read_sidecar

    payload = read_sidecar(out_dir, well, verify=False) or {}
    out = {}
    for tp, entry in (payload.get("timepoints") or {}).items():
        n = entry.get("compared") if isinstance(entry, dict) else None
        if isinstance(n, int) and n > 0:
            out[tp] = n
    return out


def _verdict_state(verdict: str) -> str:
    return verdict if verdict in (CONTRADICTED, INCONCLUSIVE, PARTIAL, REFERENCE, CONFIRMED) else NOT_CHECKED


def time_order(times_h: dict):
    """Sort timepoint labels as ``NanowellData.order`` does: by hours, those without a time last, ties by label."""
    return lambda tps: sorted(tps, key=lambda tp: (tp not in times_h, times_h.get(tp, 0.0), _natural(tp)))


def plate_qc(records: PlateRecords, order=None) -> QcMatrix:
    """The :class:`QcMatrix` of *records*: one cell per timepoint each grid record names, by the precedence in the
    module docstring. *order* sorts timepoint labels; ``None`` sorts them by the records' own hours
    (:func:`time_order`), which is the page's order whether or not any table has been read."""
    order = order if order is not None else time_order(records.times_h)
    waiting, pending = aqc.waiting_items(records.grids, records.anchors, order=order)
    waiting = {(item.well, item.timepoint): item for item in waiting}
    cells = {}
    for well, blocks in records.grids.items():
        for tp, block in blocks.items():
            status = str(block.get("status") or "")
            reason = str(block.get("reason") or "").strip()
            key = (well, tp)
            if key in pending:
                cells[key] = QcCell(well, tp, ANCHOR_WAITING, reason, grid_status=status)
            elif key in waiting:
                cells[key] = QcCell(well, tp, NOT_ADDRESSED, reason, refused=waiting[key].refused,
                                    grid_status=status)
            elif status != _OK:
                cells[key] = QcCell(well, tp, NOT_LOCATED, reason, grid_status=status)
            else:
                verdict, why = (records.verdicts.get(well) or {}).get(tp, (NOT_CHECKED, ""))
                state = _verdict_state(verdict)
                n = len((records.excluded.get(well) or {}).get(tp) or ()) if state == PARTIAL else None
                if state == PARTIAL and n is not None and _minor(n, (records.compared.get(well) or {}).get(tp)):
                    state = MINOR_PARTIAL
                elif state == INCONCLUSIVE and _addresses_agree(why):
                    state = ADDRESSES_AGREE
                if state in (REFERENCE, CONFIRMED, NOT_CHECKED, MINOR_PARTIAL) and _sources_disagree(block):
                    state, why, n = SOURCES_DISAGREE, "", None
                cells[key] = QcCell(well, tp, state, str(why or ""), left_out=n, grid_status=status)
    tps = {tp for blocks in records.grids.values() for tp in blocks}
    timepoints = list(order(list(tps)))
    return QcMatrix(wells=sorted(records.grids), timepoints=timepoints, cells=cells,
                    anchors_problem=records.anchors_problem, checked_any=records.checked_any,
                    times_h=dict(records.times_h or {}))


def _minor(left_out: int, compared) -> bool:
    """Whether a partial timepoint leaving out *left_out* of *compared* nanowells is :data:`MINOR_PARTIAL`; never
    when the count compared is unknown."""
    return isinstance(compared, int) and compared > 0 and left_out <= MINOR_PARTIAL_SHARE * compared


def _sources_disagree(block: dict) -> bool:
    """Whether the run addressed a timepoint although its evidence of where the array's centre is disagreed
    (``nanowell_lattice.OriginResolution``). An anchor set by hand settles it."""
    return block.get("origin_agreement") == "conflict" and block.get("origin_method") != "manual"


def _addresses_agree(reason: str) -> bool:
    """Whether an inconclusive verdict's *reason* is the array's fitted centre alone, every address landing on
    itself (``nanowell_identity.compare``'s wording)."""
    reason = reason or ""
    return reason.startswith("every address lands on itself") and why_code(reason) == "centre"


def _natural(label: str) -> tuple:
    import re

    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(label)))


def _hours(hours) -> str:
    return f" ({hours_label(hours)})" if isinstance(hours, (int, float)) and hours == hours else ""


def short_text(cell: QcCell) -> str:
    """The canvas readout's lead for *cell*: ``B04 · T03 · contradicted``."""
    word = WORDS[cell.state] + (f" ({cell.left_out:,} left out)" if cell.left_out else "")
    return f"{cell.well} · {cell.timepoint} · {word}"


def hover_text(cell: QcCell, hours=None) -> str:
    """The full sentence for *cell*'s tooltip: what its state means and what a click does."""
    head = f"{cell.well} · {cell.timepoint}{_hours(hours)} — "
    why = cell.why.rstrip(".")
    identity = " Click to open it on Identity."
    walk = " Click to resolve it, then the next one like it."
    if cell.state == CONFIRMED:
        body = "confirmed: its addresses name the same nanowells as at the reference timepoint." + identity
    elif cell.state == REFERENCE:
        body = "reference: the timepoint this well's others are checked against." + identity
    elif cell.state == PARTIAL:
        body = (f"partial: {cell.left_out or 0:,} nanowell(s) left out of comparisons over time; the rest are used."
                + (f" {why}." if why else "") + " Click to see which, then the next one like it.")
    elif cell.state == INCONCLUSIVE:
        body = (f"inconclusive: the identity check could not decide{f' — {why}' if why else ''}. Still used in "
                "comparisons over time; confirm its central square." + walk)
    elif cell.state == CONTRADICTED:
        body = (f"contradicted{f': {why}' if why else ''}. Left out of every comparison over time; set its central "
                "square." + walk)
    elif cell.state == SOURCES_DISAGREE:
        body = ("sources disagree: the central square the run used is not where the array's outline, or the plate's other "
                "wells, put it, so it may be another nanowell. Still used in comparisons over time; confirm the square." + walk)
    elif cell.state == MINOR_PARTIAL:
        body = (f"minor partial: {cell.left_out or 0:,} nanowell(s) left out of comparisons over time, at most "
                f"{MINOR_PARTIAL_SHARE:.0%} of those compared; the rest land on themselves."
                + (f" {why}." if why else "") + identity)
    elif cell.state == ADDRESSES_AGREE:
        body = (f"addresses agree: every address lands on itself at the reference, and only the array's fitted outline "
                f"disagrees{f' — {why}' if why else ''}. Used in comparisons over time; nothing to set." + identity)
    elif cell.state == NOT_CHECKED:
        body = f"not checked{f': {why}' if why else ''}." + identity
    elif cell.state == NOT_ADDRESSED and cell.refused:
        body = "not addressed: the last run could not address it from the anchor set here; set it again." + walk
    elif cell.state == NOT_ADDRESSED:
        body = f"not addressed: {why or 'the run could not find the central square'}." + walk
    elif cell.state == ANCHOR_WAITING:
        body = ("anchor waiting: an anchor is set here and no run has used it yet. Re-run anchored wells… addresses "
                "it. Click to see it.")
    else:
        status = cell.grid_status.replace("_", " ") or "no status"
        body = (f"not located ({status}){f': {why}' if why else ''}. An anchor set by hand cannot change this."
                " Click to see it, then the next one like it.")
    return head + body


def summary(matrix: QcMatrix) -> str:
    """The figure's title: how many timepoints need a look, in how many wells."""
    total = len(matrix.cells)
    if not total:
        return ""
    bad, wells = matrix.needing_count(), len(matrix.needing())
    if not bad:
        eased = sum(matrix.counts.get(state, 0) for state in (MINOR_PARTIAL, ADDRESSES_AGREE))
        if eased:
            return (f"Nothing needs a look: all {total:,} timepoints of {len(matrix.wells)} wells are addressed, "
                    f"{eased:,} of them a minor partial or with only the array's outline in doubt.")
        return f"All {total:,} timepoints of {len(matrix.wells)} wells are addressed and confirmed."
    return f"{bad:,} of {total:,} timepoints need a look, in {wells} of {len(matrix.wells)} wells."


def notes(matrix: QcMatrix, which: str, out_dir) -> list[str]:
    """The muted lines under the title: wells hidden by *Wells*, no identity check run, an unreadable anchors file."""
    out = []
    hidden = len(matrix.wells) - len(matrix.shown_wells(which))
    if hidden and matrix.needing():
        out.append(f"{hidden} well(s) with nothing needing a look are not shown — Wells: All shows them.")
    elif hidden:
        out.append("Wells: All shows them.")
    minor, agree = matrix.counts.get(MINOR_PARTIAL, 0), matrix.counts.get(ADDRESSES_AGREE, 0)
    if minor or agree:
        parts = ([f"{minor:,} partial timepoint(s) leave out at most {MINOR_PARTIAL_SHARE:.0%} of their nanowells"]
                 if minor else []) + ([f"{agree:,} inconclusive one(s) have every address landing on itself and only "
                                       "the array's outline in doubt"] if agree else [])
        out.append("Not counted as needing a look: " + "; ".join(parts) + ".")
    if not matrix.checked_any and any(c.state == NOT_CHECKED for c in matrix.cells.values()):
        out.append("The identity check has not been run on these tables, so no addressed timepoint is confirmed. "
                   + HOW_TO_RUN)
    if matrix.anchors_problem:
        out.append(f"The anchors file cannot be used: {matrix.anchors_problem}. Anchors waiting for a re-run cannot "
                   "be told apart.")
    return out


def legend_items(matrix: QcMatrix) -> list[tuple[str, int]]:
    """``(state, count)`` for each state on the plate, worst first, and *confirmed* always (its count may be 0)."""
    return [(s, matrix.counts.get(s, 0)) for s in QC_STATES if matrix.counts.get(s) or s == CONFIRMED]


def queue_tip(matrix: QcMatrix | None, states=WALK_DEFAULT) -> str:
    """Why *Resolve* is greyed, or ``""`` when it has something to walk."""
    if matrix is None:
        return "The plate's records are still being read."
    if queue_items(matrix, states):
        return ""
    tip = f"No timepoint is “{walk_words(states)}”."
    aside = set_aside_text(matrix, states)
    if aside:
        tip = f"No “{walk_words(states)}” timepoint can be fixed with an anchor. {aside}"
    waiting = matrix.counts.get(ANCHOR_WAITING, 0)
    if waiting:
        tip += f" {waiting} have an anchor waiting for a re-run: Re-run anchored wells… addresses them."
    return tip


#: The identity check's reason codes (``pipeline.nanowell_identity._WHY``) for a *contradicted* or *inconclusive*
#: timepoint whose doubt is not about its central square, so an anchor — which only says where the square is —
#: cannot change the verdict: the run re-addresses it from the same square and the check finds the same thing. On a
#: real plate 65 of 336 timepoints needing a look were *inconclusive* on the array's fitted centre alone, with every
#: address landing on itself, and walking them for anchors changed nothing. Any other code, and a reason that names
#: none (``other``), is the square's business, or may be, and is walked as it always was — ``no_reference_square``
#: among them, since its phrase ("central square") is also what "the run did not accept a central square" reads as.
NOT_THE_SQUARE = {
    CONTRADICTED: frozenset({"mirror", "lattice_kind", "tile", "tile_grid"}),
    INCONCLUSIVE: frozenset({"centre", "tile", "tile_grid", "too_few", "no_montage", "square_at_montage_edge",
                             "mirror", "lattice_kind"}),
}


def why_code(reason: str) -> str:
    """The identity summary's short code for *reason* (``pipeline.nanowell_identity._WHY``), ``"other"`` when it
    names none."""
    from pipeline.nanowell_identity import _WHY

    return next((code for phrase, code in _WHY if phrase in (reason or "")), "other")


def anchor_can_fix(cell) -> bool:
    """Whether an anchor can change *cell*'s state (a ``QcCell`` or ``QueueItem``): always for a state an anchor is
    the remedy of, except a contradicted or inconclusive one whose reason is not about its square
    (:data:`NOT_THE_SQUARE`)."""
    return why_code(getattr(cell, "why", None) or getattr(cell, "reason", "")) not in NOT_THE_SQUARE.get(
        cell.state, frozenset())


def queue_items(matrix: QcMatrix | None, states, *, keep=None) -> list:
    """The ``anchor_queue_compute.QueueItem`` of every cell in *states*, plate order then time order: what *Resolve*
    walks. A contradicted or inconclusive cell an anchor cannot change (:func:`anchor_can_fix`) is left out — it is
    counted by :func:`set_aside` — unless it is *keep* (``(well, timepoint)``), the cell a click on the matrix opens."""
    if matrix is None:
        return []
    wanted = set(states)
    out = []
    for well in matrix.wells:
        for tp in matrix.timepoints:
            cell = matrix.cells.get((well, tp))
            if cell is None or cell.state not in wanted:
                continue
            if not anchor_can_fix(cell) and (well, tp) != keep:
                continue
            out.append(aqc.QueueItem(well, tp, cell.why, cell.refused, cell.state))
    return out


def set_aside(matrix: QcMatrix | None, states) -> dict[str, int]:
    """``why code -> timepoints`` in *states* that :func:`queue_items` leaves out because an anchor cannot change
    them."""
    out: dict[str, int] = {}
    if matrix is None:
        return out
    for cell in matrix.cells.values():
        if cell.state in set(states) and not anchor_can_fix(cell):
            code = why_code(cell.why)
            out[code] = out.get(code, 0) + 1
    return out


#: How each reason code of :data:`NOT_THE_SQUARE` reads in a sentence.
NOT_THE_SQUARE_WORDS = {"centre": "the array's fitted outline", "tile": "a tile's placement",
                        "tile_grid": "the tile grid", "too_few": "too few addresses in common with the reference",
                        "no_montage": "a missing montage",
                        "square_at_montage_edge": "the reference's square at its montage's edge",
                        "mirror": "a mirrored lattice", "lattice_kind": "the lattice kind"}


def set_aside_text(matrix: QcMatrix | None, states) -> str:
    """The sentence saying what :func:`set_aside` left out of a walk of *states*, or ``""``."""
    counts = set_aside(matrix, states)
    if not counts:
        return ""
    n = sum(counts.values())
    causes = ", ".join(f"{NOT_THE_SQUARE_WORDS.get(code, code)} ({k})" for code, k in
                       sorted(counts.items(), key=lambda kv: -kv[1]))
    return (f"{n:,} timepoint{'s' if n != 1 else ''} of this class {'are' if n != 1 else 'is'} not walked: the doubt is "
            f"{causes}, not the central square, so an anchor cannot change {'them' if n != 1 else 'it'}. Click a "
            "cell to look at one.")


def waiting_wells(matrix: QcMatrix | None) -> set:
    """The wells with an anchor waiting for a re-run: *One per well* leaves them out."""
    return {c.well for c in matrix.cells.values() if c.state == ANCHOR_WAITING} if matrix is not None else set()


def queue_size(matrix: QcMatrix | None, per_well: bool, states=WALK_DEFAULT) -> int:
    """How many items *Resolve* would walk: every cell in *states*, or with *per_well* each well's first,
    leaving out wells that already have an anchor waiting for a re-run — ``anchor_queue_compute.one_per_well``'s
    rule, counted from the matrix so the button can say it before the walk starts."""
    items = queue_items(matrix, states)
    return len(aqc.one_per_well(items, waiting_wells(matrix))) if per_well else len(items)


def queue_label(matrix: QcMatrix | None, per_well: bool, states=WALK_DEFAULT) -> str:
    """*Resolve*'s text: what pressing it walks, so *One per well* and *Problem* visibly change it."""
    n = queue_size(matrix, per_well, states)
    if matrix is None:
        return "Resolve"
    noun = ("well" if n == 1 else "wells") if per_well else ("timepoint" if n == 1 else "timepoints")
    return f"Resolve: {n} {noun}"


def action_line(matrix: QcMatrix | None, states=WALK_DEFAULT) -> str:
    """What to do about the timepoints needing a look, said on the figure (a tooltip is not seen over VNC on a
    phone); ``""`` when *Resolve* has nothing to walk."""
    n = len(queue_items(matrix, states))
    aside = set_aside_text(matrix, states)
    if not n:
        return aside
    return (f"Press Resolve to step through the {n:,} {walk_words(states)} timepoint{'s' if n != 1 else ''}, each "
            "opened where it is fixed with what to do, or click any cell to start at it. Problem chooses the class."
            + (f" {aside}" if aside else ""))


def walk_words(states) -> str:
    """The states *Problem* chooses, by their legend words, in legend order."""
    return ", ".join(WORDS[s] for s in QC_STATES if s in set(states)) or "none"


def hours_of(times_h: dict, tp: str):
    hours = (times_h or {}).get(tp)
    return hours if isinstance(hours, (int, float)) and hours == hours else None

