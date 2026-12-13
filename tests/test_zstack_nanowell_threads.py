"""A run's thread limits count the transient decode of a Z stack, and say so (tracker row N2).

The limits are sized from the acquisition record and the timepoint's images, never from running a read, so every case
here is arithmetic on the module's constants: a stack tile costs its planes' bytes (``STACK_DECODE_COPIES`` of them)
and the focus workspace on top of a 2-D tile's, and a 2-D record is exactly what it was.
"""

from __future__ import annotations

import types

import numpy as np

from pipeline import nanowell_parallel as par
from pipeline import nanowell_run as nr

TILE_PX = 8192                 # a tile whose stack term outweighs the montage's fixed cost, so the plane count decides
PLANES = 11


def _record(planes=None, size=TILE_PX, tiles=1, timepoints=("0h", "24h")):
    meta = {"tile_size_px": {"x": size, "y": size}}
    if planes is not None:
        meta["z_planes"] = planes
    return {"timepoints": {tp: dict(meta) for tp in timepoints},
            "tiles": [{"well": "A01", "timepoint": tp, "field": f"F{k}"} for tp in timepoints for k in range(tiles)]}


def _locate_cost(planes):
    per_tile = TILE_PX * TILE_PX * 4 * nr.LOCATE_TILE_COPIES
    return per_tile + nr.MONTAGE_WORK_BYTES + (0 if not planes else nr._stack_bytes(planes, TILE_PX * TILE_PX))


def test_locating_threads_fall_with_the_plane_count(monkeypatch):
    # The share holds four 2-D timepoints exactly, and a stack's timepoint (planes x pixels x 2 x STACK_DECODE_COPIES
    # more) only once: a term too small by the plane count would still give three or four.
    monkeypatch.setattr(nr, "_thread_share", lambda: 4 * _locate_cost(0))
    flat = nr._locate_threads_why(_record(1), "A01", ["0h", "24h"], threads=4)
    stack = nr._locate_threads_why(_record(PLANES), "A01", ["0h", "24h"], threads=4)
    assert flat == (4, "the worker's 4 threads")
    assert stack[0] == 1
    assert stack[1] == (f"memory: {4 * _locate_cost(0) / 2 ** 30:.1f} GB for the worker's threads holds 1 at about "
                        f"{_locate_cost(PLANES) / 2 ** 30:.1f} GB a timepoint (tiles of {PLANES} planes)")


def _prepared(px, planes):
    return types.SimpleNamespace(cellpose=False, stack_planes=planes,
                                 images={"F0": np.zeros((px, px), np.float32)})


def test_tile_threads_count_the_stack_read(monkeypatch):
    px = 512
    monkeypatch.setattr(par, "_usable_cpus", lambda: 64)
    monkeypatch.setenv(par.THREADS_ENV, "4")
    monkeypatch.setattr(par, "gpu_in_use", lambda environ=None: True)
    held = 2 * px * px * 4
    monkeypatch.setattr(nr, "_thread_share", lambda: held + 4 * px * px * nr.TILE_WORK_BYTES_PER_PX)
    assert nr._tile_threads_why(_prepared(px, 0)) == (4, "the worker's 4 threads")
    n, why = nr._tile_threads_why(_prepared(px, PLANES))
    assert n == 1
    assert why.endswith(f" (tiles of {PLANES} planes)") and why.startswith("memory: ")


def test_a_two_d_record_is_unchanged(monkeypatch):
    per_tp = TILE_PX * TILE_PX * 4 * nr.LOCATE_TILE_COPIES + nr.MONTAGE_WORK_BYTES
    monkeypatch.setattr(nr, "_thread_share", lambda: int(2.5 * per_tp))
    expected = (2, f"memory: {int(2.5 * per_tp) / 2 ** 30:.1f} GB for the worker's threads holds 2 at about "
                   f"{per_tp / 2 ** 30:.1f} GB a timepoint")
    assert nr._locate_threads_why(_record(None), "A01", ["0h"], threads=4) == expected
    assert nr._locate_threads_why(_record(1), "A01", ["0h"], threads=4) == expected
    assert nr._stack_read_bytes(_record(None), "0h") == 0 == nr._stack_read_bytes(_record(1), "0h")
    px = 512
    monkeypatch.setattr(par, "_usable_cpus", lambda: 64)
    monkeypatch.setenv(par.THREADS_ENV, "4")
    monkeypatch.setattr(par, "gpu_in_use", lambda environ=None: True)
    held = 2 * px * px * 4
    monkeypatch.setattr(nr, "_thread_share", lambda: held + 2 * px * px * nr.TILE_WORK_BYTES_PER_PX)
    prep = types.SimpleNamespace(cellpose=False, images={"F0": np.zeros((px, px), np.float32)})   # no stack_planes at all
    assert nr._tile_threads_why(prep) == (2, f"memory: {(held + 2 * px * px * 48) / 2 ** 30:.1f} GB for the worker's "
                                              f"threads, {held / 2 ** 30:.1f} GB of it two timepoints' tiles")


def test_a_cut_dataset_counts_the_planes_the_files_hold():
    cut = _record(11)
    for meta in cut["timepoints"].values():
        meta["z_plane_indices_kept"] = [0, 5, 10]
    assert nr._stack_read_bytes(cut, "0h") == nr._stack_bytes(3, TILE_PX * TILE_PX)
