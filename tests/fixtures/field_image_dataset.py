"""A plate of real images on which every wrong field, channel, timepoint, stage and cell gives another picture.

Two wells, two fields, two timepoints, DAPI and GFP, 144 x 96 pixels (never square, so a swapped axis shows). Every image is a
ramp with its own offset, brighter inside the cells, and the raw image is the corrected one on a sloping background. Field 1
holds four cells: 1 and 2 touch, 3 is dim in GFP (a gate at :data:`GATE` leaves it out), and 4 is cut by the image's edge.
Field 2 holds two others.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import numpy as np

SHAPE = (96, 144)
WELLS, FIELDS, HOURS = ("A01", "B02"), ("1", "2"), (24.0, 48.0)
#: ``(y0, y1, x0, x1)`` of each cell, by field.
BOXES = {"1": {1: (10, 30, 20, 40), 2: (10, 30, 40, 64), 3: (50, 70, 90, 116), 4: (80, 96, 30, 50)},
         "2": {1: (60, 84, 10, 30), 2: (20, 40, 100, 130)}}
GFP = {1: 900.0, 2: 700.0, 3: 120.0, 4: 800.0}
GATE = 300.0
BORDER_CELL = 4


def labels_of(field: str) -> np.ndarray:
    out = np.zeros(SHAPE, np.int32)
    for cell, (y0, y1, x0, x1) in BOXES[field].items():
        out[y0:y1, x0:x1] = cell
    return out


def corrected_of(well: str, channel: str, field: str, hours: float) -> np.ndarray:
    """The image a run would have saved, as whole numbers so that a TIFF holds it exactly."""
    y, x = np.mgrid[0:SHAPE[0], 0:SHAPE[1]]
    offset = 11 * WELLS.index(well) + 23 * ("DAPI", "GFP").index(channel) + 47 * FIELDS.index(field) + hours
    image = offset + 0.5 * x + 0.25 * y
    for cell, (y0, y1, x0, x1) in BOXES[field].items():
        image[y0:y1, x0:x1] += GFP[cell] if channel == "GFP" else 2000.0
    return np.rint(image).astype(np.uint16)


def raw_of(well: str, channel: str, field: str, hours: float) -> np.ndarray:
    y, _x = np.mgrid[0:SHAPE[0], 0:SHAPE[1]]
    return (corrected_of(well, channel, field, hours) + 500 + 3 * y).astype(np.uint16)


def tif(array: np.ndarray) -> bytes:
    import tifffile

    held = io.BytesIO()
    tifffile.imwrite(held, array)
    return held.getvalue()


def name_of(well: str, channel: str, field: str, hours: float) -> str:
    return f"exp_{channel}_{well}_{field}_{hours:g}h"


def build_field_image_dataset(root: Path, *, gated: bool = False, phase: str = "", scale_um: float | None = 0.65,
                              **info) -> Path:
    """Write the plate into *root*, in the pipeline's ``in`` / ``out`` layout, and return *root*.

    *gated* saves the GFP gate with it. *scale_um* is the pixel size its acquisition record states. *phase* names one of the two channels as the phase channel of a label-free run: it is what
    the cells were found on, and the run saves no image of it. *info* goes into ``pipeline_info.json``."""
    from util.acquisition_record import new_record, new_timepoint, write_record_file

    (root / "in").mkdir(parents=True)
    (root / "out").mkdir()
    for well in WELLS:
        rows = []
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w") as inside, \
                zipfile.ZipFile(root / "out" / f"{well}_out.zip", "w") as out:
            for hours in HOURS:
                for field in FIELDS:
                    for channel in ("DAPI", "GFP"):
                        name = name_of(well, channel, field, hours)
                        inside.writestr(f"{name}.tif", tif(raw_of(well, channel, field, hours)))
                        if channel != phase:
                            out.writestr(f"{name}_tophat.tif", tif(corrected_of(well, channel, field, hours)))
                    found_on = name_of(well, phase or "DAPI", field, hours)
                    out.writestr(f"{found_on}_labels.tif", tif(labels_of(field)))
                    rows += [{"filename": f"{found_on}.tif", "channel": (phase or "DAPI").lower(), "well": well, "fov": field,
                              "timepoint": f"{hours:g}h", "timepoint_hours": hours, "nucleus_id": cell,
                              "area_px": (y1 - y0) * (x1 - x0), "gfp_mean_intensity": GFP[cell] + 60.0,
                              "dapi_mean_intensity": 2060.0, "qc_touches_border": int((field, cell) == ("1", BORDER_CELL))}
                             for cell, (y0, y1, x0, x1) in BOXES[field].items()]
        with (root / "out" / f"measurements_{well}.csv").open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    (root / "out" / "pipeline_info.json").write_text(json.dumps({
        "schema": "experiment:channel:well:fov:timepoint", "separator": "_",
        "schema_fields": ["experiment", "channel", "well", "fov", "timepoint"],
        "well_index": 2, "channel_index": 1, "fov_index": 3, "tp_index": 4,
        "nuclear_token": phase or "dapi", "fluor_tokens": ["dapi", "gfp"], "available_timepoints": ["24h", "48h"],
        "available_fovs": list(FIELDS),
        **({"phase_token": phase, "segmentation_method": "cellpose_labelfree"} if phase else {}),
        **({"cell_gating": {"fluor_gates": {"gfp": GATE}}} if gated else {}), **info}))
    if scale_um:
        record = new_record()
        for hours in HOURS:
            record["timepoints"][f"{hours:g}h"] = {**new_timepoint(started_at="2026-03-01T09:00:00"),
                                                   "pixel_size_um": {"x": scale_um, "y": scale_um}}
            record["tiles"] += [{"well": w, "timepoint": f"{hours:g}h", "field": f, "mosaic_xy_px": None, "stage_xy_um": None}
                                for w in WELLS for f in FIELDS]
        write_record_file(root / "in" / "acquisition.json", record)
    return root


def edit_archive(archive: Path, change: dict[str, bytes | None]) -> None:
    """Rewrite members of *archive*: new bytes, or ``None`` to leave one out."""
    with zipfile.ZipFile(archive) as held:
        members = {name: held.read(name) for name in held.namelist()}
    assert set(change) & set(members) == set(change), f"not in {archive.name}: {sorted(set(change) - set(members))}"
    with zipfile.ZipFile(archive, "w") as out:
        for name, data in {**members, **change}.items():
            if data is not None:
                out.writestr(name, data)
