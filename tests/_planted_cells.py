"""A small dataset whose Multivariate and Spatial answers can be worked out by hand (``tests/test_agent_multivariate_and_spatial.py``).

Two fields a well with the *same* coordinates, so cells pooled across fields would lie at distance 0. Field 1 has two square
colonies of nine cells and one cell far from both; field 2 has one colony of nine. The cells of a colony are :data:`PITCH`
apart, twice as far in the ``B`` wells. The cells of a colony are high in area and eccentricity or low in both; which share is
high differs by well.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

PITCH = {"A01": 10.0, "A02": 10.0, "B01": 20.0, "B02": 20.0, "B03": 20.0, "C01": 10.0}
#: Of the three colonies of a well, the ones high in area.
HIGH = {"A01": (0,), "A02": (0, 1), "B01": (0, 1, 2), "B02": (), "B03": (), "C01": (0,)}
HOURS = (0.0, 24.0)
#: The columns of a cell, by :func:`cells`.
COLUMNS = ["well", "fov", "timepoint", "timepoint_hours", "channel", "nucleus_id", "area_px", "gfp_mean_intensity", "mcherry_mean_intensity",
           "dapi_mean_intensity", "shape_area", "shape_eccentricity", "shape_solidity", "shape_centroid_row", "shape_centroid_col"]


def cells(well: str, hour: float) -> list[dict]:
    """The rows of *well* at *hour*. ``B03`` has two cells, and ``C01`` no positions."""
    out: list[dict] = []
    for colony, (fov, corner) in enumerate((("1", 0.0), ("1", 1000.0), ("2", 0.0))):
        for i in range(9):
            step, high = PITCH[well], colony in HIGH[well]
            row, col = i // 3, i % 3
            out.append({
                "fov": fov, "shape_centroid_row": corner + row * step, "shape_centroid_col": corner + col * step,
                "shape_area": (300.0 if high else 100.0) + i + hour, "shape_eccentricity": (0.8 if high else 0.3) + 0.01 * (i % 4),
                # Bright in the middle cell of a colony, so the interior and the boundary differ.
                "gfp_mean_intensity": 200.0 + 10.0 * colony + (50.0 if i == 4 else 0.0) + hour,
                "mcherry_mean_intensity": 90.0 + (7 * i) % 5 + colony})
    out.append({**out[0], "shape_centroid_row": 5000.0, "shape_centroid_col": 5000.0, "gfp_mean_intensity": 500.0 + hour})
    if well == "B03":
        out = out[:2]
    if well == "A01":
        out[3]["shape_eccentricity"] = ""
    if well == "A02":
        out[5]["shape_centroid_row"] = ""
    for n, row in enumerate(out, start=1):
        row |= {"well": well, "timepoint": f"{hour:g}h", "timepoint_hours": hour, "channel": "dapi", "nucleus_id": n, "area_px": 200.0,
                "dapi_mean_intensity": 300.0 + n, "shape_solidity": 0.9}
        if well == "C01":
            row |= {"shape_centroid_row": "", "shape_centroid_col": ""}
    return out


def build(folder: Path) -> Path:
    folder.mkdir(parents=True)
    for well in PITCH:
        columns = [c for c in COLUMNS if well != "C01" or "centroid" not in c]
        with (folder / f"plate_{well}.csv").open("w", newline="") as out:
            writer = csv.DictWriter(out, columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(row for hour in HOURS for row in cells(well, hour))
    (folder / "pipeline_info.json").write_text(json.dumps({
        "schema": "mini", "separator": "_", "fluor_tokens": ["gfp", "mcherry"], "nuclear_token": "dapi",
        "available_timepoints": ["0h", "24h"], "fov_index": -1, "tp_index": 2}))
    return folder
