"""A plate on which every wrong way to compare groups of wells gives another number.

``CTRL``, ``DRUG`` and ``MID`` hold 3, 2 and 4 wells with cells at 24 h; the values do not follow the wells' order; each well has
two fields with different numbers of cells, so the mean of its cells, the mean of its fields' means and the pooled cells of its
group all differ; ``B03`` has cells at 0 h and 48 h only, and ``A02``'s second field has none at 24 h. GFP runs from about 25 to
105, so the app's starting cutoff of 50 and a saved one both leave cells out.
"""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path

CTRL, DRUG, MID = ["A03", "A01", "A02"], ["B02", "B03", "B01"], ["C01", "C04", "C02", "C03"]
#: Mean GFP of a well at 24 h, before its cells scatter. Neither the wells nor the groups are in order of it.
LEVEL = {"A01": 66.0, "A02": 58.0, "A03": 71.0, "B01": 84.0, "B02": 90.0, "B03": 75.0,
         "C01": 60.0, "C02": 52.0, "C03": 64.0, "C04": 49.0}
HOURS = (0.0, 24.0, 48.0)
SILENT_WELL, SILENT_FIELD = "B03", ("A02", "2")
_COLUMNS = ["well", "fov", "timepoint", "timepoint_hours", "channel", "nucleus_id", "area_px",
            "gfp_mean_intensity", "mcherry_mean_intensity", "dapi_mean_intensity"]


def rows_of(well: str) -> list[dict]:
    rows = []
    for hours in HOURS:
        for fov, count in (("1", 9), ("2", 4)):
            if hours == 24.0 and (well == SILENT_WELL or (well, fov) == SILENT_FIELD):
                continue
            rng = random.Random(f"{well} {hours} {fov}")
            # The plate reverses with time, so another timepoint gives the opposite answer.
            level = LEVEL[well] if hours == 24.0 else 130.0 - LEVEL[well]
            for cell in range(1, count + 1):
                gfp = level + (9.0 if fov == "2" else -3.0) + rng.uniform(-22.0, 22.0)
                rows.append({"well": well, "fov": fov, "timepoint": f"{hours:g}h", "timepoint_hours": hours, "channel": "dapi",
                             "nucleus_id": cell, "area_px": 200.0, "gfp_mean_intensity": round(gfp, 3),
                             "mcherry_mean_intensity": round(rng.uniform(20.0, 80.0), 3), "dapi_mean_intensity": 300.0 + cell})
    return rows


def build_compare_dataset(dest: Path, **info) -> Path:
    """Write the plate into *dest*; *info* goes into ``pipeline_info.json``."""
    dest.mkdir(parents=True, exist_ok=True)
    for well in LEVEL:
        with (dest / f"mini_{well}.csv").open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=_COLUMNS)
            writer.writeheader()
            writer.writerows(rows_of(well))
    (dest / "pipeline_info.json").write_text(json.dumps({
        "schema": "mini", "separator": "_", "fluor_tokens": ["gfp", "mcherry"], "nuclear_token": "dapi",
        "available_timepoints": ["0h", "24h", "48h"], "fov_index": -1, "tp_index": 2, **info}))
    return dest


def by_hand(folder: Path, wells, *, hours=24.0, channel="gfp", unit="well", above=None, floor=None, reduce=None) -> dict:
    """Each replicate's value worked out from the CSVs alone: ``{(well, field or None): value}``.

    *above* keeps ON cells, *floor* is ``(channel, value)`` of a gate, *reduce* takes a list to a number (the mean)."""
    cells: dict = {}
    for well in wells:
        with (folder / f"mini_{well}.csv").open() as fh:
            for row in csv.DictReader(fh):
                value = float(row[f"{channel}_mean_intensity"])
                if float(row["timepoint_hours"]) != hours or (above is not None and value <= above):
                    continue
                if floor and float(row[f"{floor[0]}_mean_intensity"]) <= floor[1]:
                    continue
                cells.setdefault((well, row["fov"] if unit == "field" else None), []).append(value)
    reduce = reduce or (lambda values: sum(values) / len(values))
    return {key: reduce(values) for key, values in cells.items()}
