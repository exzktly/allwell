"""A nanowell plate as a microscope leaves it: one CZI file a well, with every cell's nanowell written down.

Seven wells, two timepoints a day apart, four overlapping tiles a well, a GFP and a phase channel in that order, so that
the first channel is not the one cells are found in. The treated wells and the controls are interleaved, and so are the
groups in the plate maps, so an answer that goes by position is wrong.

**The planted answer.** Every nanowell starts with 3, 6, 7, 8 or 9 cells and gains none to two in a day, except:

* in each treated well, every ninth nanowell ends with :data:`RESPONDER` cells. Four of the five start with more than five
  cells, so four are used;
* in every well, some nanowells that start with three cells end with :data:`CROWDED`. The base rules leave them out. Let
  in, they would be past any cutoff in the controls as well as in the treated wells, and nothing would be found.

Cells lie at other places in each nanowell: at the same place in all of them, the rim correction takes them for the plate
and removes them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from tests._czi_fixture import Tile, plate_metadata_xml, write_czi
from tests._nanowell_synth import TilePlan, render_tiles

CONTROL, TREATED = ["A01", "A03", "B02", "B04"], ["A02", "B01", "B03"]
WELLS = sorted(CONTROL + TREATED)
TIMEPOINTS = ["0h", "24h"]
CHANNELS = ["GFP", "PHASE"]
RESPONDER, CROWDED = 24, 22
#: What the suite's stand-in segmenter (``tests/_nanowell_run_fixture.threshold_segmenter``) needs to count these cells.
SEGMENTER = {"level": 1.17, "smooth": 0.6, "min_px": 12}
PIXEL_UM = 1.3
_CELL_UM = 4.5
_PLAN = TilePlan(2, 2, (600, 600), 0.1, PIXEL_UM)
#: Where a nanowell's cells can lie: far enough apart that the stand-in never takes two for one, so every count is exact.
_PLACES = [(dx, dy) for dx in range(-36, 37, 12) for dy in range(-36, 37, 12) if np.hypot(dx, dy) <= 38]


@dataclass
class Plate:
    folder: Path
    #: ``(well, q, r)`` to the cells painted at each timepoint.
    cells: dict[tuple[str, int, int], list[int]] = field(default_factory=dict)

    @property
    def files(self) -> list[Path]:
        return sorted(self.folder.glob("*.czi"))

    def used(self, well: str) -> dict[tuple[int, int], list[int]]:
        """The nanowells of *well* the base rules keep: more than five cells at the first timepoint."""
        return {(q, r): n for (w, q, r), n in self.cells.items() if w == well and n[0] > 5}

    def responders(self, well: str) -> list[tuple[int, int]]:
        return sorted(at for at, n in self.used(well).items() if n[1] == RESPONDER)


def _paint(images: dict, left_top: dict, x: float, y: float, amount: float) -> None:
    """One round cell, in every tile that sees it."""
    radius = _CELL_UM / PIXEL_UM
    for name, image in images.items():
        left, top = left_top[name]
        cx, cy = (x - left) / PIXEL_UM, (y - top) / PIXEL_UM
        x0, x1 = max(int(cx - radius) - 1, 0), min(int(cx + radius) + 2, image.shape[1])
        y0, y1 = max(int(cy - radius) - 1, 0), min(int(cy + radius) + 2, image.shape[0])
        if x0 < x1 and y0 < y1:
            yy, xx = np.ogrid[y0:y1, x0:x1]
            image[y0:y1, x0:x1][np.hypot(xx + 0.5 - cx, yy + 0.5 - cy) <= radius] += amount


def _counts(well: str, k: int, rng) -> list[int]:
    first = (3, 6, 7, 8, 9)[k % 5]
    if well in TREATED and k % 9 == 4:
        return [first, RESPONDER]
    if first == 3 and k % 10 == 0:
        return [first, CROWDED]
    return [first, first + int(rng.integers(0, 3))]


def write_plate(folder: Path, wells: list[str] = WELLS, *, off_middle: dict | None = None, spoil=None) -> Plate:
    """Write the plate's CZI files in *folder*, which is made, and answer with what is in them. About 1.5 s a well.

    *off_middle* is how far, in um, the array of a ``(well, timepoint)`` lies from the middle of its images, and *spoil*
    ``(well, timepoint, rendered)`` paints over what was drawn, cells and all."""
    folder.mkdir(parents=True)
    plate, rng = Plate(folder), np.random.default_rng(5)
    scaling = "".join(f'<Distance Id="{axis}"><Value>{PIXEL_UM * 1e-6}</Value></Distance>' for axis in "XY")
    for n, well in enumerate(wells):
        tiles = []
        for t in range(len(TIMEPOINTS)):
            seen = render_tiles(_PLAN, pitch_um=172.0, diameter_um=100.0, radius_um=620.0, rotation_deg=4.0,
                                noise_sigma=0.03, blur_px=1.0, seed=10 * n + t,
                                array_shift_um=(off_middle or {}).get((well, TIMEPOINTS[t]), (0.0, 0.0)))
            gfp = {name: np.full_like(image, 200.0) for name, image in seen.images.items()}
            for k, (address, (x, y)) in enumerate(zip(seen.array.addresses, seen.sites_um)):
                counts = plate.cells.setdefault((well, *address), _counts(well, k, rng)) if t == 0 else (
                    plate.cells[(well, *address)])
                order, (jx, jy) = rng.permutation(len(_PLACES)), rng.uniform(-4, 4, 2)
                for i in range(counts[t]):
                    dx, dy = _PLACES[order[i]]
                    _paint(seen.images, seen.true_left_top_um, x + dx + jx, y + dy + jy, 0.35)
                    _paint(gfp, seen.true_left_top_um, x + dx + jx, y + dy + jy, 1500.0)
            if spoil is not None:
                spoil(well, TIMEPOINTS[t], seen)
            for f, name in enumerate(seen.images):
                left, top = seen.recorded_left_top_um[name]
                phase = np.clip(seen.images[name] * 10000, 0, 65535)
                for c, image in enumerate((gfp[name], phase)):
                    tiles.append(Tile(image.astype("uint16"), tile=f, t=t, c=c, x=round(left / PIXEL_UM),
                                      y=round(top / PIXEL_UM), acquired=f"2026-03-0{1 + t}T09:0{f}:00Z"))
        xml = plate_metadata_xml(scene_wells={0: well}, channels=CHANNELS).replace(
            "</Metadata>", f"<Scaling><Items>{scaling}</Items></Scaling></Metadata>")
        write_czi(folder / f"scan-{well}.czi", tiles, xml=xml)
    return plate


# ── its plate map ───────────────────────────────────────────────────────────

VEHICLE, DRUG = "DMSO", "Compound X"
#: A well the map has and the plate does not.
ONLY_IN_MAP = "C05"
_GIVEN = {**{w: VEHICLE for w in CONTROL}, **{w: DRUG for w in TREATED}, ONLY_IN_MAP: DRUG}


def write_workbook(path: Path) -> Path:
    """The map as a plate grid in an Excel workbook, under a title."""
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Treatment"
    sheet["A1"] = "Killing assay, plate 1"
    for column in range(1, 13):
        sheet.cell(3, column + 1, column)
    for row, letter in enumerate("ABCDEFGH"):
        sheet.cell(4 + row, 1, letter)
        for column in range(1, 13):
            sheet.cell(4 + row, column + 1, _GIVEN.get(f"{letter}{column:02d}"))
    book.save(path)
    return path


def write_delimited(path: Path) -> Path:
    """The same map as a tab-delimited list, treated wells first, with a column that only numbers the replicates."""
    rows, seen = ["Well\tTreatment\tReplicate"], {VEHICLE: 0, DRUG: 0}
    for well in sorted(_GIVEN, key=lambda w: (_GIVEN[w] == VEHICLE, w)):
        seen[_GIVEN[well]] += 1
        rows.append(f"{well[0]}{int(well[1:])}\t{_GIVEN[well]}\t{seen[_GIVEN[well]]}")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path
