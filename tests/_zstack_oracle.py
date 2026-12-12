"""What the Z-stack oracle tests share: stack content that can be segmented, three source writers, and a real run.

``tests/test_zstack_oracle.py`` converts one synthetic ND2, CZI or OME-TIFF twice (every plane kept, and projected at
import) and compares the plates a run measures; ``tests/test_zstack_known_answers.py`` runs the rendered plate of
``tests/fixtures/zstack_plate.py`` at every handling.  Both need a run of ``process_microscopy.main`` through the
**real** per-group function and the **real** classical segmenter, which ``tests/_pipeline_plate.run_main`` (a stub
segmenter) is not, so :func:`run_plate` is here.

The frames the converters' own fixtures write are 8 x 8 constants, too small and too flat to segment.  :func:`stack`
gives every (position, timepoint, channel) a 64 x 64 stack built from the rendered plate's own painters
(``tests/fixtures/zstack_plate``): four nuclei, defocused away from a nuclear focal plane that differs between fields, a GFP
whose value differs from plane to plane, and a brightfield with a focal plane of its own, so that a maximum, a mean, a
middle plane and page 0 are different numbers and the nuclear masks differ between a stack and its projection.  The
nuclear channel also saturates a different patch on each plane, so the saturated fraction of a stack and of its
projection can differ.
"""

from __future__ import annotations

import functools
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import tifffile

import process_microscopy as pm
import pipeline.auto_threshold_pass as _threshold_pass
import pipeline.suspend as _suspend
from pipeline.czi_explode import explode_czi
from pipeline.nd2_explode import explode_nd2
from pipeline.ome_explode import explode_ome_tiff
from tests import _nd2_fixture
from tests._czi_fixture import Tile, plate_metadata_xml, write_czi
from tests._pipeline_plate import serial_well_pool
from tests.fixtures import zstack_plate
from util.csv_gz import open_csv_text

SIZE = 64
SCHEMA = "experiment:channel:well:fov:timepoint"
#: The keys ``GroupLoader.planes_record`` adds to a field's quality record when a Z handling is asked for.
KEYS_A_HANDLING_ADDS = ("best_focus_plane_index", "z_planes", "phase_plane_index")
#: The plane the BF stack is sharp on in every field: never the nuclear channel's (see :func:`focus_plane`), never page 0
#: and not in the middle, so a phase channel that followed the nuclear plane, page 0 or a projection is a different image.
BF_PLANE = 4
#: A saturated patch, two pixels square, is painted into the nuclear channel on each plane at ``(2, 8 * z)``: every
#: plane saturates a different patch, so one plane has 4 saturated pixels of 4096 and the union over five planes has 20.
SATURATED_PATCH = 2


def focus_plane(pos: int, t: int, depth: int) -> int:
    """The sharp plane of the nuclear channel in one field at one timepoint: 1, 2 or 3 (1 or 2 of three planes)."""
    return 1 + (pos * 2 + t) % min(3, depth - 1)


@functools.lru_cache(maxsize=None)
def stack(pos: int, t: int, channel: str, depth: int) -> np.ndarray:
    """The ``(depth, SIZE, SIZE)`` ``uint16`` stack of *channel* (``DAPI``, ``GFP`` or ``BF``) of field *pos* at *t*.

    The content is the rendered plate's own (``tests/fixtures/zstack_plate``: its nuclei, its defocus, its GFP profile,
    its brightfield); this adds a few counts of seeded noise, and a saturated patch per plane to the nuclear channel.
    """
    centres = zstack_plate.nucleus_centres(SIZE)
    if channel == "GFP":
        planes = zstack_plate.gfp_stack(SIZE, centres, [400 * (1 + pos) + 30 * t + 7 * n for n in range(len(centres))])
    elif channel == "DAPI":
        planes = zstack_plate.dapi_stack(SIZE, centres, depth, focus_plane(pos, t, depth))
    else:
        planes = zstack_plate.bf_stack(SIZE, centres, depth, BF_PLANE)
    rng = np.random.default_rng((pos * 10 + t) * 100 + len(channel) * 10 + depth)
    out = np.clip(planes.astype(np.float64) + rng.normal(0.0, 5.0, planes.shape), 0, 65535).astype(np.uint16)
    if channel == "DAPI":
        for z in range(depth):
            out[z, 2:2 + SATURATED_PATCH, 8 * z:8 * z + SATURATED_PATCH] = 65535
    out.setflags(write=False)
    return out


def pixels(pos: int, t: int, c: int, z: int, depth: int, *, channel: str) -> np.ndarray:
    """Plane *z* of :func:`stack` (*c* is the channel's index, which the writers pass and the content does not use)."""
    return stack(pos, t, channel, depth)[z]


def write_nd2_source(monkeypatch, path, *, channels=("DAPI", "GFP"), depth=5, n_t=2) -> Path:
    """One well (``B02``) of two fields, *n_t* timepoints, *channels*, *depth* planes, as an ND2.

    The writer fills a plane with ``plate_value(pos, t, c, z)`` and assigns it into a ``(height, width)`` slice, so a
    function that returns a 2-D array is written as an image: the writer is not changed, only what it asks for.
    """
    monkeypatch.setattr(_nd2_fixture, "plate_value",
                        lambda pos, t, c, z=0: pixels(pos, t, c, z, depth, channel=channels[c]))
    return _nd2_fixture.write_nd2(path, n_pos=2, n_t=n_t, n_c=len(channels), n_z=depth, width=SIZE, height=SIZE,
                                  well_names=["B02", "B02"], channel_names=list(channels), loop_order="PTZ")


def write_czi_source(path, *, depths=None, n_t=2) -> Path:
    """One well (``A01``) of two fields, *n_t* timepoints, each channel with its own plane count (*depths*, by name)."""
    depths = depths or {"DAPI": 5, "GFP": 5}
    names = list(depths)
    tiles = [Tile(pixels=pixels(m, t, c, z, depths[name], channel=name), scene=0, tile=m, t=t, c=c, z=z)
             for m in range(2) for t in range(n_t) for c, name in enumerate(names) for z in range(depths[name])]
    return write_czi(path, tiles, xml=plate_metadata_xml(scene_wells={0: "A01"}, channels=names))


def write_ome_source(path, *, channels=("DAPI", "GFP"), depth=5, n_t=2) -> Path:
    """Two positions (two wells, ``A01`` and ``A02``), each a ``TCZYX`` image, as one OME-TIFF."""
    with tifffile.TiffWriter(str(path), ome=True) as writer:
        for pos in range(2):
            arr = np.zeros((n_t, len(channels), depth, SIZE, SIZE), np.uint16)
            for t in range(n_t):
                for c, name in enumerate(channels):
                    for z in range(depth):
                        arr[t, c, z] = pixels(pos, t, c, z, depth, channel=name)
            writer.write(arr, photometric="minisblack", metadata={"axes": "TCZYX", "Channel": {"Name": list(channels)}})
    return path


def convert(kind: str, source, out_in_dir, *, z_import: str) -> None:
    """Explode *source* (a file written by ``write_<kind>_source``) into per-well archives under *out_in_dir*."""
    if kind == "nd2":
        explode_nd2(source, out_in_dir, experiment="E", z_import=z_import)
    elif kind == "czi":
        explode_czi(source, out_in_dir, experiment="E", z_import=z_import)
    else:
        explode_ome_tiff(source, out_in_dir, grid_rows=1, grid_cols=2, experiment="E", z_import=z_import)


def run_plate(monkeypatch, input_dir, output_dir, *, nuclear="DAPI", fluor=("GFP",), extra=(), schema=SCHEMA) -> Path:
    """Run ``process_microscopy.main`` over *input_dir*'s well archives, in this process, and return *output_dir*.

    The real per-group function, the real classical segmenter and the real auto-threshold pass (seeded):
    ``--no_auto_threshold`` is not passed, because the reduction has to reach that reader too.  What the pass wrote is
    in :func:`thresholds`.  The well pool is the serial one of ``tests/_pipeline_plate``.
    """
    monkeypatch.delenv(_suspend.REQUEST_FILE_ENV, raising=False)
    # The estimator samples cells at random: seeded, two runs of one plate estimate one threshold.
    monkeypatch.setattr(_threshold_pass, "estimate_thresholds_from_outputs",
                        functools.partial(_threshold_pass.estimate_thresholds_from_outputs, rng_seed=0))
    monkeypatch.setattr(pm, "process_well_zips", serial_well_pool)
    monkeypatch.setattr(_suspend, "install_handlers", lambda **k: None)
    monkeypatch.setattr(_suspend, "watch_parent", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", [
        "process_microscopy.py", "--input_dir", str(input_dir), "--output_dir", str(output_dir),
        "--scratch_dir", str(Path(output_dir).parent / "scratch"), "--nuclear_token", nuclear,
        "--fluor_tokens", *fluor, "--filename_schema", schema, "--workers", "1",
        "--segmentation_method", "classical_threshold", "--no_run_check", *extra])
    try:
        pm.main()
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise AssertionError(f"process_microscopy.main exited with {exc.code!r}") from exc
    return Path(output_dir)


def csv_text(output_dir, well: str) -> str:
    """The well's per-cell CSV, decompressed, whole."""
    path = Path(output_dir) / f"measurements_{well}.csv.gz"
    with open_csv_text(path) as handle:
        return handle.read()


def label_members(output_dir, well: str, *, marker: str = "_labels") -> dict[str, bytes]:
    """Every member of the well's output archive whose name holds *marker*, by name."""
    with zipfile.ZipFile(Path(output_dir) / f"{well}_out.zip") as zf:
        return {name: zf.read(name) for name in zf.namelist() if marker in name}


#: The wells each source writer produces.
WELLS = {"nd2": ("B02",), "czi": ("A01",), "ome": ("A01", "A02")}


def write_source(kind: str, monkeypatch, path, *, channels=("DAPI", "GFP"), depth=5) -> Path:
    """The synthetic source of one converter: ``nd2``, ``czi`` or ``ome``, every channel *depth* planes deep."""
    if kind == "nd2":
        return write_nd2_source(monkeypatch, path, channels=channels, depth=depth)
    if kind == "czi":
        return write_czi_source(path, depths={name: depth for name in channels})
    return write_ome_source(path, channels=channels, depth=depth)


def field_records(output_dir, well: str) -> list[dict]:
    """The well's per-field quality records from ``pipeline_info.json``."""
    info = json.loads((Path(output_dir) / "pipeline_info.json").read_text())
    return info["field_quality"]["wells"][well]["fields"]


def without_handling_keys(record: dict) -> dict:
    """*record* without the keys a Z handling adds to it (:data:`KEYS_A_HANDLING_ADDS`)."""
    return {key: value for key, value in record.items() if key not in KEYS_A_HANDLING_ADDS}


def first_difference(left: str, right: str) -> str:
    """Where two texts first differ, as a sentence naming the line (1-based) and both lines."""
    for number, (a, b) in enumerate(zip(left.splitlines(), right.splitlines()), start=1):
        if a != b:
            return f"first differing line is {number}:\n  {a}\n  {b}"
    return f"one is a prefix of the other ({len(left.splitlines())} lines against {len(right.splitlines())})"


def thresholds(output_dir) -> dict:
    """The auto-threshold pass's ``cell_gating.thresh_frac_on``, by channel token (lower case)."""
    info = json.loads((Path(output_dir) / "pipeline_info.json").read_text())
    return info["cell_gating"]["thresh_frac_on"]
