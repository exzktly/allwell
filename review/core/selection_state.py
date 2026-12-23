"""Plate-selection domain state.

The wells the user has picked on the plate map, the saved-selections ("v2")
model, and the bookkeeping that keeps a multi-well drag coherent — the
last-touched well, the previous-selection snapshot used to diff additions
against removals, and the per-tick commit-coalescing flag.

Composes ``domain/selections_format.py``: that module owns the v2 schema,
validation / repair, v1→v2 migration, and colour assignment — ``SelectionState``
reuses its functions rather than reimplementing them. It is the *shared* half of
the saved-selections model, because Review writes that block and Datasets
rewrites it on a plate merge; Review's own half, what a selection means on a
figure, is ``review/domain/selections_model.py`` and nothing here needs it.

Qt-free: imports only stdlib and ``selections_format``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from review.core.thread_scoped import ThreadScoped
from review.domain.sample_variables import VariableSet
from domain.selections_format import validate_repair


@dataclass
class SelectionState(ThreadScoped):
    """Plate selection + saved-selections model with the drag-coherence
    invariants.

    ``selected_wells`` is the live per-well plate selection. ``prev_sel`` is the
    snapshot taken before the current interaction so :meth:`commit_plate_change`
    can diff additions against removals; ``last_sel`` is the most-recently
    touched well that diff resolves. ``selections`` is the saved-selections v2
    list (schema in ``selections_format``); ``active_solo_wells`` are plotting-tab
    one-off wells drawn alongside the visible groups.
    """

    #: Batch Export reads a figure's group through these three (``review.core.thread_scoped``): on its worker thread they
    #: show the group being drawn, and the window's thread keeps seeing the user's own.
    THREAD_SCOPED = frozenset({"selections", "current_selection_id", "selected_wells"})

    selected_wells: set[str] = field(default_factory=set)
    last_sel: str | None = None
    prev_sel: set[str] = field(default_factory=set)
    active_solo_wells: set[str] = field(default_factory=set)

    selections: list[dict] = field(default_factory=list)
    current_selection_id: str | None = None
    plot_groups: list[dict] = field(default_factory=list)
    v2_writes_disabled: bool = False
    #: The ``sample_definitions`` and ``variables`` blocks as the last load read them from ``pipeline_info.json``, each
    #: ``None`` when the file had none. An agent's save compares the file with them, and is refused when another process
    #: has written either since (``persistence/checked_update.py``).
    blocks_read: dict[str, dict | None] = field(default_factory=dict)

    # The plate's annotation axes — Cell line, Dose — and which value each well
    # holds. Here rather than on a feature slice because three unrelated things
    # read it (the Variables tab, the plate tooltip, the plotting band's Group
    # by), and because it is per-dataset state that has to be cleared on a swap
    # like everything else in this class. Values live per *well*: groups
    # partition the plate, so a per-well value rolls up to a group
    # unambiguously, while a group-keyed store cannot annotate an ungrouped well
    # at all and is orphaned outright by ``bar_pool_replicates`` flipping the
    # key space mid-plot.
    variables: VariableSet = field(default_factory=VariableSet)

    # What ``variables`` was one edit ago, or ``None`` when there is nothing to
    # go back to. One deep, and deliberately so: the expensive mistake on the
    # Variables tab is a single button — Apply fill rewrites every well for a
    # variable at once — and a one-step reversal covers it without the tab
    # having to grow a command history. Every edit stashes, so the same button
    # also reverses a mis-clicked chip and a delete.
    #
    # Here beside ``variables`` rather than on a feature slice for the reason
    # the field above gives: it is per-dataset state, so it has to be cleared by
    # the same swap and the same reset. An undo that outlived its plate would
    # offer to restore the previous dataset's doses over the current one's.
    # Never persisted — an undo is about the last minute, not the last session.
    variables_undo: VariableSet | None = None

    # Freeform project notes (persisted in the sample_definitions block). Cached
    # here so headless save/load has the text even before the Notes widget builds.
    notes_text: str = ""

    plate_commit_pending: bool = False
    # A plot rebuild a plate click asked for and the click debounce is holding
    # (``selection_controller.schedule_plate_rebuild``): ``None`` when there is
    # none, else whether it invalidates the statistics cache.
    plate_rebuild_invalidate: bool | None = None

    # ── saved selections ("rep mode") ────────────────────────────────────────

    @property
    def rep_mode(self) -> bool:
        """True when saved selections exist — plots draw groups, not raw wells."""
        return bool(self.selections)

    def current_selection(self) -> dict | None:
        """The saved selection matching ``current_selection_id`` — None when the
        id is unset or stale."""
        if not self.current_selection_id:
            return None
        return next(
            (s for s in self.selections
             if s.get("id") == self.current_selection_id),
            None,
        )

    def validate(self) -> None:
        """Repair the saved-selections list in place (re-mint ids, resolve
        name / colour collisions, default missing keys) via ``selections_format``,
        then drop a ``current_selection_id`` that no longer resolves."""
        self.selections = validate_repair(self.selections)
        ids = {s["id"] for s in self.selections}
        if self.current_selection_id not in ids:
            self.current_selection_id = (
                self.selections[0]["id"] if self.selections else None
            )

    # ── plate selection ──────────────────────────────────────────────────────

    def select_wells(self, tokens) -> None:
        """Replace the plate selection with *tokens* and re-snapshot for the
        next diff."""
        self.selected_wells = set(tokens)
        if self.selected_wells:
            self.last_sel = next(iter(self.selected_wells))
        self.prev_sel = set(self.selected_wells)

    def clear_selection(self) -> None:
        """Drop the entire plate selection."""
        self.selected_wells = set()
        self.last_sel = None
        self.prev_sel = set()

    def commit_plate_change(self) -> None:
        """Reconcile ``last_sel`` / ``prev_sel`` after ``selected_wells`` was
        mutated in place.

        Diffs the new selection against the ``prev_sel`` snapshot to pick the
        last-touched well — an addition wins over a removal — then re-snapshots
        so the next interaction diffs cleanly.
        """
        current = set(self.selected_wells)
        added = current - self.prev_sel
        removed = self.prev_sel - current
        if added:
            self.last_sel = next(iter(added))
        elif removed:
            deselected = next(iter(removed))
            self.last_sel = deselected if current else None
        self.prev_sel = current
