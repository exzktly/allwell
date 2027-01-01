"""Saved cells: named, fixed lists of cells (tracker M4).

A cell set is what a lasso on Spatial or Multivariate saves: the cells inside
it, by their ``CellKey`` tuple, with the ``<well>_out.zip`` fingerprint of each
well at the moment it was saved. Nucleus ids are re-allocated when a well is
segmented again, so a set's cells in a re-segmented well no longer name the
cells that were drawn: ``stale`` counts them per well, and every use of the set
leaves them out and says so (``cell_sets.usable_cells``).

Users see these as **saved cells**; the word "population" is not used, because
``PopulationStore`` already owns it.

Qt-free: imports only stdlib (state-package import contract, ARCHITECTURE §5.9).
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields

from review.domain.thread_scoped import ThreadScoped


@dataclass
class CellSetsState(ThreadScoped):
    sets: list = field(default_factory=list)
    #: Per set name: ``{well: n_cells}`` for the wells re-segmented since it
    #: was saved (fingerprint changed or unreadable). Computed at load.
    stale: dict = field(default_factory=dict)
    #: The one set whose cells are left out of every analysis, or ``None``.
    exclude: str | None = None
    #: The one set highlighted on the per-cell Scatter, or ``None``. Beside
    #: ``exclude`` so a rename or delete follows it the same way.
    highlight: str | None = None
    #: A highlight a restored saved plot asked for whose set no longer exists:
    #: the plot says so in its title rather than drawing nothing silently.
    missing_highlight: str | None = None
    #: The set the Cell Browser's gallery was last collected from, or ``None``.
    #: Changes no number; kept here, beside ``exclude`` and ``highlight``, so the
    #: Saved Cells page can say every place a set is in force, and so a rename
    #: or delete follows it the same way (``cell_sets.in_force``).
    browsing: str | None = None


#: Every field: an export run draws with the values it was started with.
CellSetsState.THREAD_SCOPED = frozenset(f.name for f in fields(CellSetsState))
