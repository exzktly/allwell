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
    assert planes == 11
    assert sample >= 11 * PLANE
    per_plane = sample // 11
    expected = sample * 2 + int(per_plane * WIDEN * PER_GROUP)
    got = estimate_group_scratch_bytes(sample, 2, planes=planes)
    assert got == expected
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
    assert "Sized from an 11-plane stack" in text
    assert ("whole volumes per intermediate" in text) is (z_handling == "volume")
    assert ("one plane per intermediate" in text) is (z_handling != "volume")
