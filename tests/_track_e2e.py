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

import json
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from tests._track_well_fixture import stack_tif, tif

REPO = Path(__file__).resolve().parent.parent
SIZE = 64
RADIUS = 5
TIMEPOINTS = ("T1", "T2", "T3", "T4", "T5")
WELL = "A01"
#: A disc: ``(row, col)`` of its centre in the first frame and ``(drow, dcol)`` per timepoint. Three to a field, 20 or
#: more pixels apart at every timepoint; each moves three pixels a frame, a different way. In field ``"1"`` the first two
#: discs pass each other's row (20 and 27 at T1, 26 and 21 at T3, columns 40 apart), so the order the segmenter numbers them in
#: changes between frames: a label id differs from frame to frame, and a track that follows the wrong id column cannot match.
FIELD_DISCS = {
    "1": ((20, 10, 3, 0), (27, 50, -3, 0), (52, 30, 0, -3)),
    "2": ((10, 50, 0, -3), (30, 10, 0, 3), (50, 30, -3, 0)),
}


def centre(disc: tuple[int, int, int, int], t: int) -> tuple[int, int]:
    row, col, drow, dcol = disc
    return row + drow * t, col + dcol * t


def _disc(row: int, col: int) -> np.ndarray:
    rows, cols = np.mgrid[0:SIZE, 0:SIZE]
    return (rows - row) ** 2 + (cols - col) ** 2 <= RADIUS**2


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
            archive.writestr(name, stack_tif(array) if array.ndim == 3 else tif(array))


def plane_stack(cells: list[tuple[int, int]], planes: int) -> np.ndarray:
    """A stack of *planes* in which disc *k* of *cells* is brightest (1000) on plane *k* and 400 on the others, so the
    per-pixel maximum is every disc at 1000 and equals no single plane."""
    return np.stack([
        np.maximum.reduce([plane_image([cell], 1000 if k == p else 400) for k, cell in enumerate(cells)]) for p in range(planes)])


def render_plate(input_dir: Path, *, planes: int = 1) -> None:
    """``A01.zip``: two fields of :data:`FIELD_DISCS` over :data:`TIMEPOINTS`, nuclear ``DAPI`` and ``GFP``.

    With *planes* above 1 every member is a :func:`plane_stack`: each disc is brightest on a plane of its own, so a
    maximum projection shows every disc at 1000 while no single plane (page 0, the middle or the last) does."""
    members: dict[str, np.ndarray] = {}
    for fov, discs in FIELD_DISCS.items():
        for t, timepoint in enumerate(TIMEPOINTS):
            cells = [centre(d, t) for d in discs]
            for token in ("DAPI", "GFP"):
                name = f"exp_{token}_{WELL}_{fov}_{timepoint}.tif"
                members[name] = plane_image(cells, 1000) if planes == 1 else plane_stack(cells, planes)
    write_well(input_dir / f"{WELL}.zip", members)


#: The cylinder that is not there at the first timepoint of the volume plate: ``(row, col)`` of its centre, planes 0 and 1.
#: It sorts before the others in the segmenter's numbering, so the lower cylinder is label 1 at T1 and label 2 after.
LATE_CYLINDER = (7, 52)


def render_volume_plate(input_dir: Path, *, depth: int = 5, fields: tuple[str, ...] = ("1",),
                        timepoints: tuple[str, ...] = TIMEPOINTS[:3]) -> None:
    """``A01.zip`` of whole-volume members: in each of *fields* two cylinders that share their footprint at every
    timepoint and differ only in depth (planes 0 and 1; planes 3 and 4 of five), walking as the field's first disc does,
    and from the second timepoint a third at :data:`LATE_CYLINDER` (planes 0 and 1), which changes the label ids."""
    members: dict[str, np.ndarray] = {}
    for fov in fields:
        discs = FIELD_DISCS[fov]
        for t, timepoint in enumerate(timepoints):
            cell = centre(discs[0], t)
            volume = np.full((depth, SIZE, SIZE), 100, dtype=np.uint16)
            for planes in ((0, 1), (3, 4)):
                for k in planes:
                    volume[k][_disc(*cell)] = 1000
            if t > 0:
                for k in (0, 1):
                    volume[k][_disc(*LATE_CYLINDER)] = 1000
            for token in ("DAPI", "GFP"):
                members[f"exp_{token}_{WELL}_{fov}_{timepoint}.tif"] = volume
    write_well(input_dir / f"{WELL}.zip", members)


def write_acquisition_record(dataset_dir: Path, *, timepoints: tuple[str, ...], pixel_size_um: float, z_step_um: float,
                             fields: tuple[str, ...] = ("1",)) -> None:
    """``<dataset_dir>/in/acquisition.json``, the file the tracking step reads its micrometre scales from (a typed ``--pixel_size_um`` wins over its pixel size, a typed Z step is used only when it states none):
    every timepoint states the pixel size and the Z step."""
    from util import acquisition_record

    record = acquisition_record.new_record()
    for timepoint in timepoints:
        meta = acquisition_record.new_timepoint(started_at="2026-01-01T00:00:00")
        meta["pixel_size_um"] = {"x": pixel_size_um, "y": pixel_size_um}
        meta["tile_size_px"] = {"x": SIZE, "y": SIZE}
        meta["z_step_um"] = z_step_um
        record["timepoints"][timepoint] = meta
        for field in fields:
            record["tiles"].append({"well": WELL, "field": field, "timepoint": timepoint, "mosaic_xy_px": [0, 0],
                                    "stage_xy_um": None})
    acquisition_record.write_record(dataset_dir, record)


_WRAPPER = '''#!{python}
"""The tracking interpreter of an end-to-end test: pipeline.tracking.main with the shared nearest-centroid linker."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, {repo!r})
from pipeline import tracking as trk
from tests._track_well_fixture import Linker, apply_stubs

linker = apply_stubs(setattr, Linker(log_dir=Path({log!r})))


def _slow(*a, **k):
    Path({log!r}, "step.pid").write_text(str(os.getpid()))
    time.sleep({delay!r})
    return linker(*a, **k)


if {delay!r}:
    trk.link_stack = _slow
args = sys.argv[1:]
assert args[:2] == ["-m", "pipeline.tracking"], args
sys.exit(trk.main(args[2:]))
'''


def make_interpreter(folder: Path, *, delay_s: float = 0.0) -> tuple[Path, Path]:
    """``(interpreter, log folder)``: an executable that is ``python -m pipeline.tracking`` with the stand-in linker,
    and the folder it writes each linker call's frames, labels and arguments to.

    With *delay_s* above 0 the linker sleeps that long before linking, having written the step's pid to
    ``<log folder>/step.pid``."""
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "linker_calls"
    log.mkdir(exist_ok=True)
    script = folder / "tracking_python"
    script.write_text(_WRAPPER.format(python=sys.executable, repo=str(REPO), log=str(log), delay=delay_s))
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
