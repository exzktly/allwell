"""What the tracking end-to-end tests share: a plate of walking discs, a stand-in for the tracking interpreter, and a run.

``tests/test_track_end_to_end.py`` renders a plate under :func:`render_plate`, runs ``process_microscopy.main`` over it
through the real classical segmenter with ``--track`` (``tests/_zstack_oracle.run_plate``), and reads what the run wrote
the way Review does. The tracking step is a subprocess (``python -m pipeline.tracking``, started by
``pipeline.tracking_launch``); :func:`make_interpreter` writes the executable ``--track_python`` names: it runs the real
``pipeline.tracking.main`` with the one function that needs Torch and Trackastra, ``link_stack``, replaced by a
nearest-centroid linker that also writes down what it was given (the frames and labels of every call), so a test can say
what the linker received.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import tifffile

REPO = Path(__file__).resolve().parent.parent
SIZE = 64
RADIUS = 5
TIMEPOINTS = ("T1", "T2", "T3", "T4", "T5")
WELL = "A01"
#: A disc: ``(row, col)`` of its centre in the first frame and ``(drow, dcol)`` per timepoint. Three to a field, 20 or
#: more pixels apart at every timepoint; each moves three pixels a frame, a different way.
FIELD_DISCS = {
    "1": ((12, 10, 0, 3), (32, 30, 3, 0), (52, 50, 0, -3)),
    "2": ((10, 50, 0, -3), (30, 10, 0, 3), (50, 30, -3, 0)),
}


def centre(disc: tuple[int, int, int, int], t: int) -> tuple[int, int]:
    row, col, drow, dcol = disc
    return row + drow * t, col + dcol * t


def _disc(row: int, col: int) -> np.ndarray:
    rows, cols = np.mgrid[0:SIZE, 0:SIZE]
    return (rows - row) ** 2 + (cols - col) ** 2 <= RADIUS**2


def _tif(array: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, array, photometric="minisblack", metadata={"axes": "ZYX"} if array.ndim == 3 else None)
    return buffer.getvalue()


def plane_image(cells: list[tuple[int, int]], value: int) -> np.ndarray:
    """One plane: the discs at *cells* at brightness *value* on a background of 100."""
    image = np.full((SIZE, SIZE), 100, dtype=np.uint16)
    for row, col in cells:
        image[_disc(row, col)] = value
    return image


def write_well(path: Path, members: dict[str, np.ndarray]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, array in members.items():
            archive.writestr(name, _tif(array))


def render_plate(input_dir: Path, *, planes: int = 1) -> None:
    """``A01.zip``: two fields of :data:`FIELD_DISCS` over :data:`TIMEPOINTS`, nuclear ``DAPI`` and ``GFP``.

    With *planes* above 1 every member is a stack of that many planes in which the discs are brightest on the
    middle plane (1000), and 400 above and 600 below it, so a maximum projection is the middle plane's picture and
    page 0 is a dimmer one."""
    members: dict[str, np.ndarray] = {}
    for fov, discs in FIELD_DISCS.items():
        for t, timepoint in enumerate(TIMEPOINTS):
            cells = [centre(d, t) for d in discs]
            for token in ("DAPI", "GFP"):
                name = f"exp_{token}_{WELL}_{fov}_{timepoint}.tif"
                if planes == 1:
                    members[name] = plane_image(cells, 1000)
                else:
                    values = [400 if k == 0 else 1000 if k == planes // 2 else 600 for k in range(planes)]
                    members[name] = np.stack([plane_image(cells, v) for v in values])
    write_well(input_dir / f"{WELL}.zip", members)


def render_volume_plate(input_dir: Path, *, depth: int = 5, fields: tuple[str, ...] = ("1",),
                        timepoints: tuple[str, ...] = TIMEPOINTS[:3]) -> None:
    """``A01.zip`` of whole-volume members: in each of *fields* two cylinders that share their footprint at every
    timepoint and differ only in depth (planes 0 and 1; planes 3 and 4 of five), walking as the field's first disc does."""
    members: dict[str, np.ndarray] = {}
    for fov in fields:
        discs = FIELD_DISCS[fov]
        for t, timepoint in enumerate(timepoints):
            cell = centre(discs[0], t)
            volume = np.full((depth, SIZE, SIZE), 100, dtype=np.uint16)
            for planes in ((0, 1), (3, 4)):
                for k in planes:
                    volume[k][_disc(*cell)] = 1000
            for token in ("DAPI", "GFP"):
                members[f"exp_{token}_{WELL}_{fov}_{timepoint}.tif"] = volume
    write_well(input_dir / f"{WELL}.zip", members)


def write_acquisition_record(dataset_dir: Path, *, timepoints: tuple[str, ...], pixel_size_um: float, z_step_um: float) -> None:
    """``<dataset_dir>/in/acquisition.json``, the file the tracking step reads its micrometre scales from first (a typed size counts only when it states none):
    every timepoint states the pixel size and the Z step."""
    from util import acquisition_record

    record = acquisition_record.new_record()
    for timepoint in timepoints:
        meta = acquisition_record.new_timepoint(started_at="2026-01-01T00:00:00")
        meta["pixel_size_um"] = {"x": pixel_size_um, "y": pixel_size_um}
        meta["tile_size_px"] = {"x": SIZE, "y": SIZE}
        meta["z_step_um"] = z_step_um
        record["timepoints"][timepoint] = meta
        record["tiles"].append({"well": WELL, "field": "1", "timepoint": timepoint, "mosaic_xy_px": [0, 0],
                                "stage_xy_um": None})
    acquisition_record.write_record(dataset_dir, record)


_WRAPPER = '''#!{python}
"""The tracking interpreter of an end-to-end test: pipeline.tracking.main with a nearest-centroid linker."""
import json, sys
from pathlib import Path

sys.path.insert(0, {repo!r})
import numpy as np
import pandas as pd
from pipeline import tracking as trk

LOG = Path({log!r})
MAX_LINK = 6.0
calls = []


def link_stack(images, labels, *, mode, model, device="auto"):
    cells = trk.cell_centroids(labels)
    volume = "z" in cells.columns
    index = len(calls)
    calls.append(index)
    np.savez(LOG / f"call{{index}}.npz", images=np.asarray(images), labels=np.asarray(labels))
    (LOG / f"call{{index}}.json").write_text(json.dumps({{"mode": mode, "model": model, "volume": volume}}))
    rows = []
    for t in range(1, labels.shape[0]):
        before, now = cells[cells["t"] == t - 1], cells[cells["t"] == t]
        for _, cell in now.iterrows():
            if len(before) == 0:
                continue
            gap = (before["row"] - cell["row"]) ** 2 + (before["col"] - cell["col"]) ** 2
            if volume:
                gap = gap + (before["z"] - cell["z"]) ** 2
            gap = np.sqrt(gap.to_numpy())
            nearest = int(np.argmin(gap))
            if gap[nearest] <= MAX_LINK:
                rows.append((t - 1, int(before["nucleus_id"].iloc[nearest]), t, int(cell["nucleus_id"]), 1.0))
    return pd.DataFrame(rows, columns=list(trk.EDGE_COLUMNS)).astype(
        {{"t_prev": np.int64, "id_prev": np.int64, "t_next": np.int64, "id_next": np.int64, "weight": np.float64}})


def write_geff(graph, store_path, *, extra, **axes):
    Path(store_path).mkdir(parents=True)


trk.link_stack = link_stack
trk._write_geff = write_geff
trk.stack_limit_bytes = lambda: 1 << 40
trk.weights_hash = lambda model: "0123456789abcdef0123"
trk.linker_versions = lambda: {{"trackastra": "0.5.3", "motile": "0.4.0", "torch": "2.4.1"}}
args = sys.argv[1:]
assert args[:2] == ["-m", "pipeline.tracking"], args
sys.exit(trk.main(args[2:]))
'''


def make_interpreter(folder: Path) -> tuple[Path, Path]:
    """``(interpreter, log folder)``: an executable that is ``python -m pipeline.tracking`` with the stand-in linker,
    and the folder it writes each linker call's frames, labels and arguments to."""
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "linker_calls"
    log.mkdir(exist_ok=True)
    script = folder / "tracking_python"
    script.write_text(_WRAPPER.format(python=sys.executable, repo=str(REPO), log=str(log)))
    script.chmod(0o755)
    return script, log


@dataclass(frozen=True)
class LinkerCall:
    images: np.ndarray
    labels: np.ndarray
    mode: str
    model: str
    volume: bool


def linker_calls(log: Path) -> list[LinkerCall]:
    out = []
    for npz in sorted(log.glob("call*.npz"), key=lambda p: int(p.stem[4:])):
        meta = json.loads(npz.with_suffix(".json").read_text())
        with np.load(npz) as data:
            out.append(LinkerCall(data["images"], data["labels"], meta["mode"], meta["model"], meta["volume"]))
    return out
