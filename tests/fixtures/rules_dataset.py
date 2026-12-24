"""The compare plate with more measured of each cell, for the rules that say which cells count.

``gfp_max_intensity`` is no multiple of the mean, ``gfp_smfish_count`` is a spot count, areas run from 100 to 300 px, and solidity,
circularity, focus and contact with the image border each leave out other cells. ``rows`` reads the tables back, so a test works its
numbers out from the files.
"""

from __future__ import annotations

import csv
import random
from collections.abc import Callable
from pathlib import Path

from tests.fixtures.compare_dataset import LEVEL, build_compare_dataset

#: Which of two donors each well is of; not in the order of the groups' wells.
DONOR = {"A03": "x", "A01": "y", "A02": "z", "B02": "y", "B01": "x", "B03": "z"}


def build_rules_dataset(dest: Path, **info) -> Path:
    build_compare_dataset(dest, **info)
    for well in LEVEL:
        path = dest / f"mini_{well}.csv"
        with path.open() as fh:
            cells = list(csv.DictReader(fh))
        rng = random.Random(well)
        for i, cell in enumerate(cells):
            cell |= {"area_px": 100 + rng.randrange(201), "gfp_max_intensity": round(rng.uniform(100, 400), 3),
                     "gfp_smfish_count": rng.randrange(12), "shape_solidity": round(rng.uniform(0.5, 1.0), 3),
                     "shape_circularity": round(rng.uniform(0.3, 1.0), 3), "qc_touches_border": int(i % 4 == 0),
                     "qc_edge_focus": round(rng.uniform(0.1, 1.0), 3)}
        with path.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(cells[0]))
            writer.writeheader()
            writer.writerows(cells)
    return dest


def open_rules_dataset(ctx, folder: Path) -> None:
    """*folder* on a minimal shell, with each well's summary, which the app's own load keeps and the shell's leaves out."""
    import pandas as pd

    from review.data.well_summary import summarize_frame
    from review.features.qc.controller import finish_qc_recompute, reproject_verdicts
    from tests._minimal_shell import load_dataset

    load_dataset(ctx, folder)
    for well in ctx.state.dataset.well_paths:
        ctx.state.dataset.summaries[well] = summarize_frame(pd.read_csv(folder / f"mini_{well}.csv"))
    finish_qc_recompute(ctx, reproject_verdicts(ctx))


def rows(folder: Path, well: str, hours: float = 24.0) -> list[dict[str, float]]:
    with (folder / f"mini_{well}.csv").open() as fh:
        return [{k: float(v) for k, v in row.items() if k not in ("well", "timepoint", "channel")}
                for row in csv.DictReader(fh) if float(row["timepoint_hours"]) == hours]


def per_well(folder: Path, wells, value: str | Callable, *, keep: Callable = lambda _c: True, hours: float = 24.0,
             border: bool = False) -> dict[str, list]:
    """``{well: the values of its cells that *keep* keeps}``, a well with none left out. Cells that touch the image border are in
    it only with *border*: All-Well leaves them out until somebody says otherwise."""
    read = value if callable(value) else lambda cell: cell[value]
    out = {w: [read(c) for c in rows(folder, w, hours) if keep(c) and (border or not c["qc_touches_border"])] for w in wells}
    return {w: values for w, values in out.items() if values}


def mean(values) -> float:
    return sum(values) / len(values)
