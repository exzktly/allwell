"""A run's thread limits count the transient decode of a Z stack, and say so (tracker row N2).

The limits are sized from the acquisition record and the timepoint's images, never from running a read, so every case
here is arithmetic: a stack tile costs its planes' bytes (planes x pixels x the file's bytes a pixel) and the reduction's
working set (``STACK_WORK_BYTES_PER_PX`` a pixel) on top of a 2-D tile's, and a 2-D record is exactly what it was. The
byte counts are written out as integers, so a test never checks the module's arithmetic with the module's arithmetic.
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


# 8192 x 8192 pixels, one tile: its 2-D locating cost is 67,108,864 x 4 x LOCATE_TILE_COPIES (3) + MONTAGE_WORK_BYTES (2 ** 30).
LOCATE_2D = 1_879_048_192
# Eleven uint16 planes of it: 11 x 67,108,864 x 2 for the member, 67,108,864 x 24 for the reduction's working set.
STACK_8192 = 1_476_395_008 + 1_610_612_736


def test_the_stack_term_is_pinned_in_bytes():
    assert STACK_8192 == 3_087_007_744
    assert nr.STACK_WORK_BYTES_PER_PX == 24 and nr.LOCATE_TILE_COPIES == 3 and nr.MONTAGE_WORK_BYTES == 1 << 30
    # 11 planes of 2048 x 2048: the member's bytes, then the working set; a float32 member holds twice the member's bytes.
    assert nr._stack_bytes(11, 2048 * 2048) == 92_274_688 + 100_663_296 == 192_937_984
    assert nr._stack_bytes(11, 2048 * 2048, 4) == 184_549_376 + 100_663_296 == 285_212_672
    assert nr._stack_bytes(1, 2048 * 2048, 4) == 0 == nr._stack_bytes(0, 2048 * 2048)


def test_locating_threads_fall_with_the_plane_count(monkeypatch):
    # The share holds four 2-D timepoints exactly, and a stack's timepoint (planes x pixels x 2 + the working set more)
    # only once: a term too small by the plane count would still give two.
    monkeypatch.setattr(nr, "_thread_share", lambda: 4 * LOCATE_2D)
    flat = nr._locate_threads_why(_record(1), "A01", ["0h", "24h"], threads=4)
    stack = nr._locate_threads_why(_record(PLANES), "A01", ["0h", "24h"], threads=4)
    assert flat == (4, "the worker's 4 threads")
    assert stack == (1, "memory: 7.0 GB for the worker's threads holds 1 at about 4.6 GB a timepoint "
                        "(tiles of 11 planes)")
    assert LOCATE_2D + STACK_8192 == 4_966_055_936                                   # the 4.6 GB, 4.625 GiB


def test_locating_counts_a_float32_stack_at_four_bytes_a_pixel(monkeypatch):
    # uint16: 1,879,048,192 + 3,087,007,744 = 4,966,055,936; float32 adds 11 x 67,108,864 x 2 = 1,476,395,008 more.
    share = 2 * 4_966_055_936 + 1_000_000                                            # two uint16 timepoints fit, two float32 do not
    monkeypatch.setattr(nr, "_thread_share", lambda: share)
    assert nr._locate_threads_why(_record(PLANES), "A01", ["0h", "24h"], threads=4, itemsize=2)[0] == 2
    assert nr._locate_threads_why(_record(PLANES), "A01", ["0h", "24h"], threads=4, itemsize=4)[0] == 1


def _prepared(px, planes, itemsize=2):
    return types.SimpleNamespace(cellpose=False, stack_planes=planes, stack_itemsize=itemsize,
                                 images={"F0": np.zeros((px, px), np.float32)})


def test_tile_threads_count_the_stack_read(monkeypatch):
    px = 512
    monkeypatch.setattr(par, "_usable_cpus", lambda: 64)
    monkeypatch.setenv(par.THREADS_ENV, "4")
    monkeypatch.setattr(par, "gpu_in_use", lambda environ=None: True)
    held = 2 * px * px * 4
    monkeypatch.setattr(nr, "_thread_share", lambda: held + 4 * px * px * nr.TILE_WORK_BYTES_PER_PX)
    assert nr._tile_threads_why(_prepared(px, 0)) == (4, "the worker's 4 threads")
    # 512 x 512: a thread's tile is 12,582,912 bytes and its stack of 11 uint16 planes 12,058,624 more (5,767,168 for the
    # member, 6,291,456 for the working set), so the 50,331,648 bytes above the held tiles hold two threads, not four.
    n, why = nr._tile_threads_why(_prepared(px, PLANES))
    assert n == 2
    assert why.endswith(f" (tiles of {PLANES} planes)") and why.startswith("memory: ")


def test_tile_threads_count_a_float32_stack_at_four_bytes_a_pixel(monkeypatch):
    px = 2048
    monkeypatch.setattr(par, "_usable_cpus", lambda: 64)
    monkeypatch.setenv(par.THREADS_ENV, "4")
    monkeypatch.setattr(par, "gpu_in_use", lambda environ=None: True)
    # A thread's tile: 4,194,304 x 48 = 201,326,592, and 192,937,984 (uint16) or 285,212,672 (float32) for the stack of 11.
    held = 2 * px * px * 4
    monkeypatch.setattr(nr, "_thread_share", lambda: held + 900_000_000)
    assert nr._tile_threads_why(_prepared(px, PLANES, itemsize=2))[0] == 2           # 900.0 M / 394.3 M
    assert nr._tile_threads_why(_prepared(px, PLANES, itemsize=4))[0] == 1           # 900.0 M / 486.5 M
    assert nr._tile_threads_why(_prepared(px, 0, itemsize=4))[0] == 4                # 900.0 M / 201.3 M, capped at the threads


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
    assert nr._stack_read_bytes(cut, "0h") == 3 * TILE_PX * TILE_PX * 2 + TILE_PX * TILE_PX * 24
