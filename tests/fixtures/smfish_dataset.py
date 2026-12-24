"""A plate with two smFISH channels and spots at known places, for what an agent asks of the smFISH page.

Wells ``A01`` and ``B02``, fields 1 and 2, 24 h and 48 h, 40 by 60 pixels. Three cells a field. In the filtered image (*log*), on a
background of 1:

* cell 1 has one spot of two touching pixels at 30 and one of a single pixel at 9;
* cell 2 has ``extra_of(...)`` single pixels at 30, another number in every frame of every channel, none of them touching;
* cell 3 has none, and one pixel at 30 lies outside every cell.

So above 5 a frame counts ``3 + extra`` pixels, above 20 ``2 + extra``, and a count of separate spots, of the whole image, or of
another frame gives another number. As a whole volume (*volume*) the run measured planes 1, 2, 4 and 7 of 7, unevenly spaced: cell
1's two-pixel spot is on the first three measured planes, everything else on the third alone, so no plane has the whole cell's count.
The table of each well has a row for each cell and one more, cell 9 of field 1 at 24 h, that is in no label map.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import tifffile

WELLS, FIELDS, HOURS, CHANNELS = ("A01", "B02"), ("1", "2"), (24, 48), ("cy5", "cy3")
SHAPE = (40, 60)
BOXES = {1: (5, 15, 5, 20), 2: (5, 35, 30, 55), 3: (22, 34, 5, 20)}
PLANES, KEPT = 7, (0, 1, 3, 6)


def extra_of(well: str, field: str, hours: int, channel: str = "cy5") -> int:
    return 1 + WELLS.index(well) + 2 * FIELDS.index(field) + 4 * HOURS.index(hours) + 8 * CHANNELS.index(channel)


def name_of(well: str, field: str, hours: int, channel: str) -> str:
    return f"exp_{channel}_{well}_{field}_{hours}h"


def spots_of(well: str, field: str, hours: int, channel: str = "cy5") -> list[tuple[int, int, float]]:
    """``(y, x, value)`` of cell 1's two-pixel spot, then of everything else."""
    many = [(7 + 4 * (i // 5), 32 + 4 * (i % 5), 30.0) for i in range(extra_of(well, field, hours, channel))]
    return [(8, 8, 30.0), (8, 9, 30.0), (12, 15, 9.0), (38, 2, 30.0), *many]


def log_of(*frame) -> np.ndarray:
    image = np.ones(SHAPE, np.float32)
    for y, x, value in spots_of(*frame):
        image[y, x] = value
    return image


def log_stack_of(*frame) -> np.ndarray:
    stack = np.ones((len(KEPT), *SHAPE), np.float32)
    for i, (y, x, value) in enumerate(spots_of(*frame)):
        stack[slice(0, 3) if i < 2 else 2, y, x] = value
    return stack


def labels_of() -> np.ndarray:
    labels = np.zeros(SHAPE, np.uint16)
    for cell, (y0, y1, x0, x1) in BOXES.items():
        labels[y0:y1, x0:x1] = cell
    return labels


def input_of(well: str, field: str, hours: int, channel: str) -> np.ndarray:
    """The raw stack: plane *k* (from 0) is ``100 * (k + 1)`` plus the frame's own number, with a gradient that starts at 0."""
    ramp = np.arange(SHAPE[1], dtype=np.uint16)[None, :].repeat(SHAPE[0], 0)
    return np.stack([ramp + 100 * (k + 1) + extra_of(well, field, hours, channel) for k in range(PLANES)]).astype(np.uint16)


def tif(array: np.ndarray, kept: tuple = ()) -> bytes:
    """*kept* are the acquisition planes of a stack's pages, which the pipeline records in the file."""
    out = io.BytesIO()
    tifffile.imwrite(out, array, photometric="minisblack",
                     **({"metadata": {"axes": "ZYX", "plane_indices": list(kept)}} if kept else {}))
    return out.getvalue()


def build_smfish_dataset(root: Path, *, stacks: bool = False, volume: bool = False, smfish=CHANNELS,
                         thresholds: dict | None = None, saved_image=log_of, skip: tuple = ()) -> Path:
    """Write the plate into *root* as ``in`` / ``out`` and return *root*. *stacks*: the raw images are stacks, reduced to their
    maximum before the filter. *volume*: a whole-volume run. *skip* are ``(well, field, hours)`` whose filtered images are left out."""
    (root / "in").mkdir(parents=True)
    (root / "out").mkdir()
    for well in WELLS:
        rows = []
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w") as inside, zipfile.ZipFile(root / "out" / f"{well}_out.zip", "w") as out:
            for hours in HOURS:
                for field in FIELDS:
                    for channel in CHANNELS:
                        frame, name = (well, field, hours, channel), name_of(well, field, hours, channel)
                        raw = input_of(*frame)
                        inside.writestr(f"{name}.tif", tif(raw if stacks or volume else raw[0]))
                        if (well, field, hours) not in skip:
                            out.writestr(f"{name}_smfish.tif", tif(log_stack_of(*frame), KEPT) if volume else tif(saved_image(*frame)))
                    labels = np.stack([labels_of()] * len(KEPT)) if volume else labels_of()
                    out.writestr(f"{name_of(well, field, hours, 'dapi')}_labels.tif", tif(labels, KEPT if volume else ()))
                    rows += [{"filename": f"{name_of(well, field, hours, 'dapi')}.tif", "channel": "dapi", "well": well, "fov": field,
                              "timepoint": f"{hours}h", "timepoint_hours": hours, "nucleus_id": cell, "area_px": 150,
                              "cy5_mean_intensity": 100.0 + cell, "cy3_mean_intensity": 200.0 + cell}
                             for cell in (*BOXES, *((9,) if (field, hours) == ("1", 24) else ()))]
        with (root / "out" / f"measurements_{well}.csv").open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    info = {"schema": "experiment:channel:well:fov:timepoint", "separator": "_", "well_index": 2, "channel_index": 1, "fov_index": 3,
            "schema_fields": ["experiment", "channel", "well", "fov", "timepoint"], "tp_index": 4, "nuclear_token": "dapi",
            "fluor_tokens": ["cy5", "cy3"], "smfish_tokens": list(smfish), "available_timepoints": [f"{h}h" for h in HOURS],
            "available_fovs": list(FIELDS)}
    if stacks:
        info["z"] = {"handling": "max", "planes_total": PLANES, "plane_indices": list(range(PLANES))}
    if volume:
        info["z"] = {"handling": "volume", "planes_total": PLANES, "plane_indices": list(KEPT), "page0_wells": [], "z_step_um": 2.0,
                     "pixel_size_um": 0.65}
    if thresholds is not None:
        info["smfish_thresholds"] = thresholds
    (root / "out" / "pipeline_info.json").write_text(json.dumps(info))
    return root
