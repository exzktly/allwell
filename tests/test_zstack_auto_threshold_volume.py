"""Auto-threshold samples a whole-volume run's cells in 3-D.

A whole-volume run archives ``_labels`` and ``_tophat`` as stacks of the measured planes. The end-of-run pass
(``pipeline.auto_threshold``) and Cell Gating's button (``review.data.auto_threshold``) read them through one function,
``read_sample_frame``, so each sampled cell is a 3-D cell's mean over its voxels (the number the run's CSV holds), not the
mean of its first measured plane. The archives are written as the run writes them (``pipeline.zstack.write_stack``).
"""
from __future__ import annotations

import collections
import io
import json
import logging
import random
import zipfile
from pathlib import Path

import numpy as np

from pipeline.auto_threshold import (
    _SchemaReader,
    _index_input_frames,
    _sample_one_well,
    estimate_thresholds_from_outputs,
)
from pipeline.zstack import ZSpec, write_stack

SCHEMA = "experiment:channel:well:fov:timepoint"
LABELS = "exp_cy5_A01_1_0_labels.tif"
TOPHAT = "exp_cy5_A01_1_0_cy5_tophat.tif"
HW = 16


def _stack_bytes(stack: np.ndarray, plane_indices=None) -> bytes:
    buf = io.BytesIO()
    write_stack(buf, stack, z_step_um=2.0, plane_indices=plane_indices)
    return buf.getvalue()


def _two_cell_volume():
    """Cell 1 on planes 0-1 (values 10, 30: voxel mean 20, maximum 30); cell 2 on planes 2-4 (60, 100, 140: mean 100,
    maximum 140). Page 0 of the stack sees only cell 1, at 10; a maximum projection reads 30 and 140."""
    labels = np.zeros((5, HW, HW), np.uint16)
    tophat = np.zeros((5, HW, HW), np.uint16)
    for plane, value in ((0, 10), (1, 30)):
        labels[plane, 2:6, 2:6] = 1
        tophat[plane, 2:6, 2:6] = value
    for plane, value in ((2, 60), (3, 100), (4, 140)):
        labels[plane, 8:12, 8:12] = 2
        tophat[plane, 8:12, 8:12] = value
    return labels, tophat


def _write_dataset(root: Path, members: dict[str, bytes], z_block: dict | None) -> Path:
    out = root / "out"
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out / "A01_out.zip", "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    info = {"schema": SCHEMA, "separator": "_", "fluor_tokens": ["cy5"]}
    if z_block is not None:
        info["z"] = z_block
    (out / "pipeline_info.json").write_text(json.dumps(info))
    return out


VOLUME_BLOCK = {"handling": "volume", "outputs": "stacks"}


def _sample(zf, labels, tophats, **kw):
    per_channel = collections.defaultdict(list)
    attempted = collections.Counter()
    decode_failed = collections.Counter()
    _sample_one_well(
        zf, labels, tophats, channels=["cy5"], picked_tps={"0"}, per_channel=per_channel, attempted=attempted,
        decode_failed=decode_failed, cap=100, rng=random.Random(0), log=logging.getLogger("zstack_v11"), **kw)
    return per_channel["cy5"], attempted["cy5"], decode_failed["cy5"]


def test_a_volume_run_is_sampled_per_3d_cell(tmp_path):
    labels, tophat = _two_cell_volume()
    path = tmp_path / "A01_out.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(LABELS, _stack_bytes(labels, [0, 1, 2, 3, 4]))
        zf.writestr(TOPHAT, _stack_bytes(tophat, [0, 1, 2, 3, 4]))
    with zipfile.ZipFile(path) as zf:
        samples, attempted, failed = _sample(
            zf, {("1", "0"): LABELS}, {("cy5", "1", "0"): TOPHAT}, volume=True)
    # one voxel mean per 3-D cell, then one background voxel (0) beside each: page 0 would give [10.0, 0.0] and a maximum
    # projection [30.0, 140.0, 0.0, 0.0]
    assert samples == [20.0, 100.0, 0.0, 0.0]
    assert (attempted, failed) == (1, 0)


def test_a_phase_reference_input_is_cut_to_the_measured_planes(tmp_path):
    """``--z_range_index 1:3``: the label stack holds acquisition planes 1-3, the referenced input frame holds all five."""
    labels = np.zeros((3, HW, HW), np.uint16)
    labels[:, 4:8, 4:8] = 1
    raw = np.zeros((5, HW, HW), np.uint16)
    raw[0, 4:8, 4:8] = 1000
    raw[4, 4:8, 4:8] = 5000
    for page, value in ((1, 10), (2, 20), (3, 30)):
        raw[page, 4:8, 4:8] = value
    out = tmp_path / "A01_out.zip"
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr(LABELS, _stack_bytes(labels, [1, 2, 3]))
    inp = tmp_path / "A01.zip"
    with zipfile.ZipFile(inp, "w") as zf:
        zf.writestr("exp_cy5_A01_1_0.tif", _stack_bytes(raw))
    with zipfile.ZipFile(out) as zf, zipfile.ZipFile(inp) as in_zf:
        frames = _index_input_frames(in_zf, _SchemaReader(SCHEMA, "_"), {"cy5"})
        samples, attempted, failed = _sample(
            zf, {("1", "0"): LABELS}, {}, input_zf=in_zf, input_frames=frames, z_spec=ZSpec(handling="volume"), volume=True)
    # the cell's voxels hold 10, 20 and 30 on its three planes; the raw frame's planes 0 and 4 (1000, 5000) are not measured
    assert samples == [20.0, 0.0]
    assert (attempted, failed) == (1, 0)


def test_a_projection_run_still_reads_one_plane(tmp_path, monkeypatch):
    labels = np.zeros((HW, HW), np.uint16)
    labels[2:6, 2:6] = 1
    tophat = np.zeros((HW, HW), np.uint16)
    tophat[2:6, 2:6] = 40
    tophat[10:14, 10:14] = 40
    members = {LABELS: _stack_bytes(np.stack([labels, labels]) * 1, None), TOPHAT: _stack_bytes(np.stack([tophat, tophat * 2]))}
    out = _write_dataset(tmp_path, members, {"handling": "max", "outputs": None})
    seen = {}
    import pipeline.auto_threshold as at

    real = at._otsu_per_channel

    def spy(channels, per_channel, *a, **kw):
        seen.update({c: list(v) for c, v in per_channel.items()})
        seen["volume"] = kw.get("volume")
        return real(channels, per_channel, *a, **kw)

    monkeypatch.setattr(at, "_otsu_per_channel", spy)
    estimate_thresholds_from_outputs(
        out, fluor_channels=["cy5"], filename_schema=SCHEMA, filename_sep="_", log=logging.getLogger("zstack_v11_2d"))
    # page 0 of each stack: the cell's mean is 40 (page 1 of the tophat would give 80), one background pixel beside it
    assert seen["cy5"][0] == 40.0 and len(seen["cy5"]) == 2
    assert seen["volume"] is False


def _both_entry_points(tmp_path, monkeypatch, caplog):
    labels, tophat = _two_cell_volume()
    members = {LABELS: _stack_bytes(labels, [0, 1, 2, 3, 4]), TOPHAT: _stack_bytes(tophat, [0, 1, 2, 3, 4])}
    out = _write_dataset(tmp_path, members, VOLUME_BLOCK)

    import pipeline.auto_threshold as at
    import review.data.auto_threshold as rat

    pipeline_seen: dict = {}
    review_seen: dict = {}
    real_p, real_r = at._otsu_per_channel, rat.thresholds_from_samples

    def spy_p(channels, per_channel, *a, **kw):
        pipeline_seen.update({c: list(v) for c, v in per_channel.items()})
        return real_p(channels, per_channel, *a, **kw)

    def spy_r(channels, per_channel, *a, **kw):
        review_seen.update({c: list(v) for c, v in per_channel.items()})
        return real_r(channels, per_channel, *a, **kw)

    monkeypatch.setattr(at, "_otsu_per_channel", spy_p)
    monkeypatch.setattr(rat, "thresholds_from_samples", spy_r)
    with caplog.at_level(logging.INFO):
        at.estimate_thresholds_from_outputs(
            out, fluor_channels=["cy5"], filename_schema=SCHEMA, filename_sep="_", log=logging.getLogger("zstack_v11_vol"))
        rat.compute_auto_thresholds(out, fluor_channels=["cy5"])
    return pipeline_seen, review_seen


def test_review_and_pipeline_sample_the_same_values(tmp_path, monkeypatch, caplog):
    pipeline_seen, review_seen = _both_entry_points(tmp_path, monkeypatch, caplog)
    assert pipeline_seen["cy5"] == [20.0, 100.0, 0.0, 0.0]
    assert review_seen["cy5"] == pipeline_seen["cy5"]


def test_the_log_line_says_the_cells_are_3d_cells(tmp_path, monkeypatch, caplog):
    _both_entry_points(tmp_path, monkeypatch, caplog)
    lines = [r.getMessage() for r in caplog.records if r.name == "zstack_v11_vol" and "cells" in r.getMessage()]
    assert lines and "2 cells (whole volume, one mean per 3-D cell)" in lines[0]
