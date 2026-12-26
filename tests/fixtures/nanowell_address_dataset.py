"""A nanowell dataset of two overlapping tiles whose every nanowell is painted in a brightness of its own.

No run made it: the files are those a nanowell run writes (``tests/fixtures/nanowell_dataset.py``), so that where each
nanowell lies, on which tile, and what it looks like there are known from here. A nanowell's disk is
:func:`level`, which differs with the channel, the well, the tile, the timepoint and the nanowell, so a picture of any
other one has other pixels. The two tiles overlap by 40 µm, and the nanowell on that seam is painted in both.

``B01`` was imaged and counted, and no nanowell of it has an address.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

PX_UM, RADIUS_UM = 2.0, 16.0
#: Rows and columns of a tile, and where each tile's left edge is; both start at the top of the well.
SHAPE, TILES = (60, 80), {"F0": 0.0, "F1": 120.0}
TIMES = ("0h", "24h", "48h")
WELLS = ("A01", "A02", "B01")
#: A cell's own pixel is this much brighter than its nanowell.
CELL = 400


@dataclass(frozen=True)
class Site:
    q: int
    r: int
    x: float                     # µm in the well
    y: float
    tile: str
    cells: tuple[int, int]       # counted at 0 h and at 24 h; ``None`` where it was not found
    fused: bool = False


INSIDE = Site(0, 0, 60, 60, "F0", (6, 9))
SEAM = Site(1, 0, 140, 60, "F0", (7, 8), fused=True)
OTHER_TILE = Site(2, 0, 220, 60, "F1", (6, 12))
CORNER = Site(0, -1, 16, 20, "F0", (5, None), fused=True)
FAR = Site(22, 0, 250, 90, "F1", (8, 8))
SITES = (INSIDE, SEAM, OTHER_TILE, CORNER, FAR)
#: Empty nanowells, so that a well has the ten rims the rim focus rule needs. They are not painted.
EMPTY = tuple(Site(q, 0, 74 + 2 * q, 104, "F0", (0, 0)) for q in range(3, 12))
#: Out of focus at 24 h.
BLURRED = OTHER_TILE
#: What the file says of a timepoint whose nanowells were found and could not be told apart.
WHY = "too few rims to place the lattice"


def level(channel: str, well: str, tile: str, tp: str, site: Site) -> int:
    return ({"PHASE": 1000, "GFP": 6000}[channel] + 20 * SITES.index(site) + 150 * TIMES.index(tp) + 600 * WELLS.index(well)
            + 2000 * list(TILES).index(tile))


def cell_pixels(site: Site, tile: str, count: int) -> list[tuple[int, int]]:
    """The ``(column, row)`` in *tile* of each of the nanowell's cells."""
    column, row = round((site.x - TILES[tile]) / PX_UM), round(site.y / PX_UM)
    return [(column - 4 + 2 * (k % 5), row - 3 + 2 * (k // 5)) for k in range(count)]


def tile_image(channel: str, well: str, tile: str, tp: str) -> np.ndarray:
    """The image of *tile* as its file holds it."""
    out = np.full(SHAPE, 100, dtype=np.uint16)
    ys, xs = np.mgrid[:SHAPE[0], :SHAPE[1]]
    x_um, y_um = TILES[tile] + (xs + 0.5) * PX_UM, (ys + 0.5) * PX_UM
    for site in SITES:
        out[(x_um - site.x) ** 2 + (y_um - site.y) ** 2 <= RADIUS_UM ** 2] = level(channel, well, tile, tp, site)
        for column, row in cell_pixels(site, tile, counted(site, tp) or 0):
            if 0 <= column < SHAPE[1] and 0 <= row < SHAPE[0]:
                out[row, column] = level(channel, well, tile, tp, site) + CELL
    return out


def counted(site: Site, tp: str) -> int | None:
    return site.cells[min(TIMES.index(tp), 1)]


def montage(well: str, tp: str) -> np.ndarray:
    """The run's small picture of the whole well: 4 µm a pixel, each nanowell in a gray of its own."""
    out = np.zeros((40, 80), dtype=np.uint8)
    ys, xs = np.mgrid[:40, :80]
    for site in SITES:
        out[((xs + 0.5) * 4 - site.x) ** 2 + ((ys + 0.5) * 4 - site.y) ** 2 <= RADIUS_UM ** 2] = (
            40 + 20 * SITES.index(site) + 60 * TIMES.index(tp))
    return out


def _file(image: np.ndarray, kind: str) -> bytes:
    held = io.BytesIO()
    Image.fromarray(image).save(held, format=kind)
    return held.getvalue()


def _row(site: Site, tp: str, *, addressed: bool) -> dict:
    n = counted(site, tp)
    return {"timepoint": tp, "nw_q": site.q if addressed else None, "nw_r": site.r if addressed else None,
            "nw_ring": max(abs(site.q), abs(site.r), abs(site.q + site.r)) if addressed else None, "well_x_um": site.x,
            "well_y_um": site.y, "owner": site.tile, "radius_um": RADIUS_UM if site in SITES else 4.0, "geometry": "fitted",
            "detected": True, "fused": site.fused, "imaged_fraction": 1.0, "visible_fraction": 1.0,
            "state": "measured" if n else "empty", "partially_visible": False,
            "focus": 0.3 if site is BLURRED and tp == "24h" else 1.0, "n_cells": n, "confluence": 0.1,
            "area_est_cells": n, "count_disagreement": False, "consistency": "consistent", "GFP_integrated": 10.0 * n,
            "GFP_mean_bg": 0.0, "GFP_background": 0.0}


def build(root: Path) -> Path:
    """Write the dataset, ``in/`` and ``out/``, in *root*. Cell ``k`` of a nanowell, from 0, has a GFP of ``10 * (k + 1)``.
    The cells of :data:`INSIDE` have outlines, squares of 3 pixels; the others have none."""
    from pipeline.nanowell_outlines import save_outlines
    from pipeline.nanowell_task import SCHEME_VERSION, write_sites_csv
    from util.acquisition_record import new_record, new_timepoint, write_record_file

    out, inp = root / "out", root / "in"
    (out / "nanowells").mkdir(parents=True)
    inp.mkdir()
    size, pixel = {"x": SHAPE[1], "y": SHAPE[0]}, {"x": PX_UM, "y": PX_UM}
    record = new_record()
    for k, tp in enumerate(TIMES):
        record["timepoints"][tp] = {**new_timepoint(started_at=f"2026-03-0{1 + k}T09:00:00"), "pixel_size_um": pixel,
                                    "tile_size_px": size}
    for well in WELLS:
        rows, cells, outlines, blocks = [], [], [], {}
        for tp in TIMES:
            addressed = well != "B01" and tp != "48h"
            blocks[tp] = {"status": "ok" if addressed else "unaddressed", "montage_origin_um": [0.0, 0.0],
                          "montage_um_per_px": 4.0, **({} if addressed else {"reason": WHY}),
                          "tiles": [{"tile": t, "left_um": left, "top_um": 0.0, "source": "recorded", "residual_um": 0.0}
                                    for t, left in TILES.items()]}
            for tile, left in TILES.items():
                record["tiles"].append({"well": well, "timepoint": tp, "field": tile, "mosaic_xy_px": [left / PX_UM, 0.0],
                                        "stage_xy_um": None})
            for site in [s for s in (*SITES, *EMPTY) if counted(s, tp) is not None]:
                rows.append(_row(site, tp, addressed=addressed))
                for k, (column, row) in enumerate(cell_pixels(site, site.tile, counted(site, tp))):
                    x, y = TILES[site.tile] + (column + 0.5) * PX_UM, (row + 0.5) * PX_UM
                    cells.append({"well": well, "fov": site.tile, "timepoint": tp, "nucleus_id": len(cells) + 1, "area_px": 50.0,
                                  "PHASE_mean_intensity": 1.0, "GFP_mean_intensity": 10.0 * (k + 1), "nw_q": rows[-1]["nw_q"],
                                  "nw_r": rows[-1]["nw_r"], "well_x_um": x, "well_y_um": y})
                    if site is INSIDE:
                        outlines.append((tp, site.tile, len(cells), x - 1.5 * PX_UM, y - 1.5 * PX_UM, PX_UM, np.ones((3, 3), bool)))
        write_sites_csv(out / "nanowells" / f"{well}.csv", rows, ["GFP"])
        save_outlines(out / "nanowells" / f"{well}_outlines.npz", outlines)
        (out / "nanowells" / f"{well}_grid.json").write_text(
            json.dumps({"scheme_version": SCHEME_VERSION, "well": well, "timepoints": blocks}))
        pd.DataFrame(cells).to_csv(out / f"measurements_{well}.csv", index=False)
        with zipfile.ZipFile(out / f"{well}_out.zip", "w") as held:
            for tp in TIMES:
                held.writestr(f"{well}_{tp}_montage.png", _file(montage(well, tp), "PNG"))
        with zipfile.ZipFile(inp / f"{well}.zip", "w") as held:
            for name, image in images(well).items():
                held.writestr(name, _file(image, "TIFF"))
    write_record_file(inp / "acquisition.json", record)
    schema = ["experiment", "channel", "well", "fov", "timepoint"]
    (out / "pipeline_info.json").write_text(json.dumps({
        "schema_version": 2, "schema": ":".join(schema), "separator": "_", "schema_fields": schema, "channel_index": 1,
        "well_index": 2, "fov_index": 3, "tp_index": 4, "nuclear_token": "PHASE", "phase_token": "PHASE",
        "fluor_tokens": ["PHASE", "GFP"], "smfish_tokens": [], "shape_features": [], "segmentation_method": "cellpose_labelfree",
        "available_timepoints": list(TIMES), "available_fovs": list(TILES),
        "execution_options": {"phase_token": "PHASE", "nuclear_token": "PHASE", "fluor_tokens": ["GFP"], "nanowell_format": "50um"},
        "nanowell": {"scheme_version": SCHEME_VERSION},
        "acquisition": {tp: {"pixel_size_um": pixel, "tile_size_px": size} for tp in TIMES}}))
    return root


def images(well: str) -> dict[str, np.ndarray]:
    """``name in the input archive -> image``."""
    return {f"exp_{channel}_{well}_{tile}_{tp}.tif": tile_image(channel, well, tile, tp)
            for channel in ("PHASE", "GFP") for tile in TILES for tp in TIMES}
