"""A dataset that a job has not made yet, as an empty copy of its shape: every name, and no image.

Concatenate, Subset and Merge plates plan by reading datasets. So that a step can be planned, and approved, while the job
that makes its source is still going, the tool's own planner is given a folder that holds what the job promised
(``agent/links.py``): the wells' archives with images of one pixel under the names the converters use, the acquisition
record, and for an analysed dataset the few entries of ``pipeline_info.json`` that decide whether two datasets fit. Nothing is
copied out of it: when the step's turn comes, everything is planned again from the real files and compared.

Not every field at every timepoint is there, since a large plate has a hundred thousand images. Each well has every field,
every timepoint and every channel at least once, and the record states the same images.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import tifffile

from pipeline.converter_record import TileSource, build_record
from util.acquisition_record import write_record


def _one_pixel(planes: int) -> bytes:
    out = io.BytesIO()
    tifffile.imwrite(out, np.zeros((planes, 1, 1) if planes > 1 else (1, 1), np.uint8), photometric="minisblack")
    return out.getvalue()


def _images(makes: dict, fields: list[str]) -> list[tuple[str, str, str]]:
    """The ``(field, timepoint, channel)`` of one well's images: each at least once."""
    times, channels = makes["timepoints"] or [""], makes["channels"]
    return list(dict.fromkeys([*((f, times[0], channels[0]) for f in fields), *((fields[0], t, channels[0]) for t in times),
                               *((fields[0], times[0], c) for c in channels)]))


def make(folder: Path, makes: dict) -> None:
    """Write the stand-in for the promised dataset *makes* into *folder*."""
    (folder / "in").mkdir(parents=True)
    image = _one_pixel(makes["z_planes"])
    slots, tiles = makes["schema"].split(":"), {}
    pixel = makes["pixel_size_um"]
    for well, count in makes["wells"].items():
        fields = [str(n) for n in range(1, count + 1)]
        with zipfile.ZipFile(folder / "in" / f"{well}.zip", "w") as archive:
            for field, time, channel in _images(makes, fields):
                parts = {"experiment": "E", "well": well, "fov": field, "timepoint": time, "channel": channel}
                archive.writestr(makes["separator"].join(parts.get(slot, "0") for slot in slots) + ".tif", image)
                tiles[(well, field, time)] = TileSource(
                    None, (pixel, pixel) if pixel else None, None, z_planes=makes["z_planes"],
                    z_import="kept" if makes["z_planes"] > 1 else None)
    if makes["recorded"]:
        write_record(folder, build_record("not made yet", tiles))
    if makes["analysed"]:
        (folder / "out").mkdir()
        (folder / "out" / "pipeline_info.json").write_text(json.dumps(
            {**makes["info"], "available_timepoints": makes["timepoints"]}), encoding="utf-8")
