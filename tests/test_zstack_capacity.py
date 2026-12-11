"""Scratch and output estimates count planes correctly for a stack input (Z-stack row S5).

Pure: the archives are written here. A member of ``n`` planes is staged whole (inputs are ``n`` planes per channel)
but every intermediate is one plane under a reduction, and a whole volume under a volume run.
"""

from __future__ import annotations

import io as _io
import logging
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

from pipeline import capacity
from pipeline.capacity import (
    estimate_group_scratch_bytes,
    estimate_well_output_bytes,
    preflight_scratch_for_run,
    sample_image_bytes,
    sample_image_planes,
)

EXTS = {".tif", ".tiff"}
H = W = 64
PLANE = H * W * 2          # one uint16 plane, uncompressed
WIDEN, PER_GROUP = capacity._INTERMEDIATE_WIDENING, capacity._INTERMEDIATES_PER_GROUP


def _stack_bytes(planes: int) -> bytes:
    buf = _io.BytesIO()
    data = np.random.default_rng(planes).integers(0, 4096, (planes, H, W), dtype=np.uint16)
    tifffile.imwrite(buf, data, photometric="minisblack")
    return buf.getvalue()


def _plane_bytes() -> bytes:
    buf = _io.BytesIO()
    tifffile.imwrite(buf, np.zeros((H, W), np.uint16))
    return buf.getvalue()


def _plate(root: Path, members: dict[str, bytes], wells=("A01",)) -> Path:
    in_dir = root / "in"
    in_dir.mkdir(parents=True, exist_ok=True)
    for well in wells:
        with zipfile.ZipFile(in_dir / f"{well}.zip", "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in members.items():
                zf.writestr(name.format(well=well), data)
    return in_dir


def test_a_stack_is_sized_per_plane_for_intermediates(tmp_path):
    in_dir = _plate(tmp_path, {"{well}_F001_T001_w1.tif": _stack_bytes(11)})
    sample = sample_image_bytes(in_dir, EXTS)
    planes = sample_image_planes(in_dir, EXTS)
    assert sample >= 11 * PLANE
    per_plane = sample // 11
    expected = sample * 2 + int(per_plane * WIDEN * PER_GROUP)
    got = estimate_group_scratch_bytes(sample, 2, planes=planes)
    assert got == expected, f"intermediates sized from {planes} plane(s): {got} bytes, expected {expected}"
    assert planes == 11
    # The wrong implementation charges the intermediates eleven times over.
    assert got != sample * 2 + int(sample * WIDEN * PER_GROUP)
    assert estimate_well_output_bytes(sample, 3, planes=planes) == int(per_plane * WIDEN * PER_GROUP) * 3


def test_a_volume_run_keeps_whole_volumes():
    sample = 11 * PLANE
    got = estimate_group_scratch_bytes(sample, 2, planes=11, keeps_planes=True)
    assert got == sample * 2 + int(sample * WIDEN * PER_GROUP)
    assert estimate_well_output_bytes(sample, 3, planes=11, keeps_planes=True) == int(sample * WIDEN * PER_GROUP) * 3


def test_a_2d_plate_is_estimated_exactly_as_today(tmp_path):
    in_dir = _plate(tmp_path, {"{well}_F001_T001_w1.tif": _plane_bytes()})
    sample = sample_image_bytes(in_dir, EXTS)
    assert sample_image_planes(in_dir, EXTS) == 1
    base = sample * 3 + int(sample * WIDEN * PER_GROUP)
    assert estimate_group_scratch_bytes(sample, 3) == base
    assert estimate_group_scratch_bytes(sample, 3, planes=1) == base
    assert estimate_well_output_bytes(sample, 4) == int(sample * WIDEN * PER_GROUP) * 4


def test_planes_come_from_the_member_the_bytes_came_from(tmp_path):
    # A small 20-page thumbnail stack beside a large 3-page stack: the large one is the sample.
    thumb = _io.BytesIO()
    tifffile.imwrite(thumb, np.zeros((20, 4, 4), np.uint16), photometric="minisblack")
    in_dir = _plate(tmp_path, {
        "{well}_thumb.tif": thumb.getvalue(),
        "{well}_F001_T001_w1.tif": _stack_bytes(3),
    })
    assert sample_image_planes(in_dir, EXTS) == 3
    # A loose image wins over an archive in both answers.
    loose = tmp_path / "loose"
    loose.mkdir()
    (loose / "A01_F001_T001_w1.tif").write_bytes(_stack_bytes(5))
    assert sample_image_planes(loose, EXTS) == 5


def test_an_unreadable_member_counts_one_plane(tmp_path):
    in_dir = _plate(tmp_path, {"{well}_F001_T001_w1.tif": b"II*\x00" + b"\xff" * 4000})
    assert sample_image_bytes(in_dir, EXTS) > 0
    assert sample_image_planes(in_dir, EXTS) == 1
    assert sample_image_planes(tmp_path / "nothing", EXTS) == 1


def test_the_group_count_is_unchanged(tmp_path):
    import process_microscopy as pm

    flat = _plate(tmp_path / "flat", {f"{{well}}_F00{f}_T00{t}_w1.tif": _plane_bytes()
                                      for f in (1, 2) for t in (1, 2, 3)})
    deep = _plate(tmp_path / "deep", {f"{{well}}_F00{f}_T00{t}_w1.tif": _stack_bytes(11)
                                      for f in (1, 2) for t in (1, 2, 3)})

    def groups(d):
        kw = dict(filename_schema="well:fov:timepoint:channel", filename_sep="_")
        return (len(pm._collect_available_fovs(d, **kw)) or 1) * (len(pm._collect_available_timepoints(d, **kw)) or 1)

    assert groups(flat) == groups(deep) == 6


@pytest.mark.parametrize("z_handling, per_image_planes", [(None, 1), ("max", 1), ("volume", 11)])
def test_the_preflight_sizes_a_stack_run_and_says_so(tmp_path, monkeypatch, caplog, z_handling, per_image_planes):
    in_dir = _plate(tmp_path, {"{well}_F001_T001_w1.tif": _stack_bytes(11)})
    sample = sample_image_bytes(in_dir, EXTS)
    seen = {}

    def fake_space(scratch_base, **kw):
        seen.update(kw)
        return True, ""

    monkeypatch.setattr(capacity, "preflight_scratch_space", fake_space)
    log = logging.getLogger("test_zstack_capacity")
    with caplog.at_level(logging.INFO, logger="test_zstack_capacity"):
        preflight_scratch_for_run(tmp_path / "scratch", in_dir, n_wells=1, n_channels=2, workers=1,
                                  image_exts=EXTS, count_groups=lambda: 1, log=log, z_handling=z_handling)
    assert seen["sample_image_bytes"] == sample
    assert seen["planes"] == 11
    assert seen["keeps_planes"] is (z_handling == "volume")
    text = caplog.text
    assert "Sized from a stack of 11 planes" in text
    assert ("whole volumes per intermediate" in text) is (z_handling == "volume")
    assert ("one plane per intermediate" in text) is (z_handling != "volume")


# ── The real preflight decisions, with a stack (nothing faked but the free space) ──────────────────────────────

def _free(monkeypatch, by_prefix: dict):
    """Patch ``capacity.free_bytes`` to answer by the folder asked about, and ``same_volume`` to True."""
    def fake(path):
        for prefix, value in by_prefix.items():
            if str(path).startswith(str(prefix)):
                return value
        return None
    monkeypatch.setattr(capacity, "free_bytes", fake)
    monkeypatch.setattr(capacity, "same_volume", lambda a, b: True)


def _eleven_plane_sample(tmp_path):
    in_dir = _plate(tmp_path, {"{well}_F001_T001_w1.tif": _stack_bytes(11)})
    return in_dir, sample_image_bytes(in_dir, EXTS)


def test_the_refusal_counts_one_plane_per_intermediate(tmp_path, monkeypatch):
    _in, s = _eleven_plane_sample(tmp_path)
    scratch = tmp_path / "scratch"
    # One channel, one group, one well: a reduction needs about 2.1 s, a volume run 13 s. Free space sits between.
    _free(monkeypatch, {scratch: 5 * s})
    kw = dict(sample_image_bytes=s, n_channels=1, groups_per_well=1, concurrent_wells=1)
    ok, message = capacity.preflight_scratch_space(scratch, planes=11, **kw)
    assert (ok, message) == (True, "")
    ok, message = capacity.preflight_scratch_space(scratch, planes=11, keeps_planes=True, **kw)
    assert ok is False
    assert message.startswith("Not enough scratch space to process even one well")


def test_the_output_need_counts_one_plane_per_intermediate(tmp_path, monkeypatch):
    _in, s = _eleven_plane_sample(tmp_path)
    scratch, out = tmp_path / "scratch", tmp_path / "out"
    # Shared volume, 5 s free: reduction scratch (~2.1 s) + output (~1.1 s) fits; whole-volume output (12 s) does not.
    _free(monkeypatch, {tmp_path: 5 * s})
    kw = dict(sample_image_bytes=s, n_channels=1, groups_per_well=1, concurrent_wells=1,
              output_dir=out, n_wells=1)
    assert capacity.preflight_scratch_space(scratch, planes=11, **kw) == (True, "")
    # A 2-D plate of the same plane size has the same output need as one plane of the stack: nothing tight either.
    assert capacity.estimate_well_output_bytes(s, 1, planes=11) * 11 < capacity.estimate_well_output_bytes(s, 1) + s


def test_the_whole_preflight_leaves_a_disk_that_holds_a_reduced_stack(tmp_path, monkeypatch):
    in_dir, s = _eleven_plane_sample(tmp_path)
    scratch, other = tmp_path / "scratch", tmp_path / "node"
    _free(monkeypatch, {scratch: 5 * s, other: 20 * s})
    moved = []
    log = logging.getLogger("test_zstack_capacity.whole")
    kw = dict(n_wells=1, n_channels=1, workers=1, image_exts=EXTS, count_groups=lambda: 1, log=log,
              alternative=lambda: (other, lambda: moved.append(True)))
    # Reduction: 5 s holds the run, so the run stays where it is.
    preflight_scratch_for_run(scratch, in_dir, **kw)
    assert moved == []
    # Volume run: 5 s holds not even one well (13 s), the other disk holds it, so the run moves.
    preflight_scratch_for_run(scratch, in_dir, z_handling="volume", **kw)
    assert moved == [True]


def test_the_whole_preflight_refuses_only_what_does_not_fit(tmp_path, monkeypatch):
    in_dir, s = _eleven_plane_sample(tmp_path)
    scratch = tmp_path / "scratch"
    _free(monkeypatch, {scratch: 5 * s})
    log = logging.getLogger("test_zstack_capacity.refuse")
    kw = dict(n_wells=1, n_channels=1, workers=1, image_exts=EXTS, count_groups=lambda: 1, log=log)
    preflight_scratch_for_run(scratch, in_dir, **kw)                      # fits per plane: no exit
    with pytest.raises(SystemExit):
        preflight_scratch_for_run(scratch, in_dir, z_handling="volume", **kw)
