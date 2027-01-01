"""One saved set of cells: the value ``persistence/cell_sets.py`` reads and writes (tracker M4).

Qt-free: imports only stdlib.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CellSet:
    """One saved set. ``cells`` are normalised ``(well, fov, tp, nucleus_id)`` tuples."""

    name: str
    cells: frozenset
    created: str = ""
    #: Where it was drawn, e.g. ``"lasso · Spatial map"``.
    source: str = ""
    #: What a reader needs to know about how it was drawn, e.g. that it was
    #: drawn on a sample: "drawn on 2,500 sampled cells of 61,000".
    note: str = ""
    #: Each well's ``<well>_out.zip`` fingerprint when the set was saved.
    fingerprints: dict = field(default_factory=dict)
