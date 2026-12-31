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
from tests._real_state import pipeline_args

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


# ── a referenced phase frame's pages are mapped to acquisition planes as the run maps them ─────────────────────────────

PHASE_SCHEMA = "experiment:channel:well:fov:timepoint"
PHASE_LABELS = "exp_bf_A01_1_0_labels.tif"
PHASE_RAW = "exp_bf_A01_1_0.tif"


def _phase_dataset(root: Path, *, label_planes, raw_values, raw_planes=None, kept=None) -> tuple[Path, Path]:
    """A ``--phase_output reference`` volume run whose ``_labels`` stack holds *label_planes* (acquisition indices, as the run
    tags them) over one square cell, beside its input archive: a member of one page per value of *raw_values* (every voxel of
    the cell's square holds it), tagged *raw_planes* or not, in a dataset whose acquisition record keeps *kept* (or none)."""
    from tests.test_zstack_input_probe import _z_record
    from util.acquisition_record import write_record

    out, inp = root / "out", root / "in"
    out.mkdir(parents=True)
    inp.mkdir()
    labels = np.zeros((len(label_planes), HW, HW), np.uint16)
    labels[:, 4:8, 4:8] = 1
    raw = np.zeros((len(raw_values), HW, HW), np.uint16)
    for page, value in enumerate(raw_values):
        raw[page, 4:8, 4:8] = value
    with zipfile.ZipFile(out / "A01_out.zip", "w") as zf:
        zf.writestr(PHASE_LABELS, _stack_bytes(labels, list(label_planes)))
    with zipfile.ZipFile(inp / "A01.zip", "w") as zf:
        zf.writestr(PHASE_RAW, _stack_bytes(raw, raw_planes))
    if kept is not None:
        write_record(root, _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=list(kept)))
    z_block = {"handling": "volume", "outputs": "stacks", "range_index": None}
    info = {"schema": PHASE_SCHEMA, "separator": "_", "fluor_tokens": ["bf"], "phase_token": "bf",
            "phase_output": "reference", "z": z_block}
    (out / "pipeline_info.json").write_text(json.dumps(info))
    return out, inp


def _pipeline_samples(monkeypatch, out: Path, inp: Path, *, range_index: str) -> list[float]:
    """What the end-of-run pass pools for the phase channel: through ``run_auto_threshold_pass``, the entry the run calls."""

    import pipeline.auto_threshold as at
    from pipeline.auto_threshold_pass import run_auto_threshold_pass

    seen: dict = {}
    real = at._otsu_per_channel

    def spy(channels, per_channel, *a, **kw):
        seen["bf"] = list(per_channel["bf"])
        return real(channels, per_channel, *a, **kw)

    monkeypatch.setattr(at, "_otsu_per_channel", spy)
    args = pipeline_args(
        input_dir=inp, filename_schema=PHASE_SCHEMA, filename_sep="_", phase_token="bf", nuclear_token="", csv_prefix="",
        z_handling="volume", z_range_index=range_index, z_plane_index=None, z_step_every=None)
    run_auto_threshold_pass(args, out, ["bf"], logging.getLogger("zstack_v11_phase"))
    return seen["bf"]


def _review_samples(monkeypatch, out: Path, inp: Path, *, kept) -> list[float]:
    """What Cell Gating's button pools for the phase channel: through the worker it starts, over a dataset whose loaded
    acquisition record is the one on disk, so the kept planes are the ones ``source_planes`` reads."""
    from types import SimpleNamespace

    import review.data.auto_threshold as rat
    from review.features.home.cell_gating.controller import _AutoThresholdWorker

    seen: dict = {}
    real = rat.thresholds_from_samples

    def spy(channels, per_channel, *a, **kw):
        seen["bf"] = list(per_channel["bf"])
        return real(channels, per_channel, *a, **kw)

    monkeypatch.setattr(rat, "thresholds_from_samples", spy)
    record = None
    if kept is not None:
        from util.acquisition_record import read_record_file, record_path

        record = read_record_file(record_path(inp.parent))
    info = json.loads((out / "pipeline_info.json").read_text())
    dataset = SimpleNamespace(data_dir=out, in_dir=inp, pipeline_info=info, acquisition_record=record)
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=dataset, feature_slice=lambda name: None))
    worker = _AutoThresholdWorker(ctx, out, ["bf"], in_dir=inp)
    failures: list[str] = []
    worker.failed.connect(failures.append)
    worker.run()                  # the thread body, called here so the result is read synchronously
    assert failures == []
    return seen["bf"]


# page p of the untagged five-page input holds 10 * (p + 1); a dataset keeping acquisition planes 0, 2, 4, 6, 8
KEPT_FIVE = (0, 2, 4, 6, 8)
FIVE_PAGES = [10, 20, 30, 40, 50]


def test_the_pipeline_maps_an_untagged_frame_by_the_records_kept_planes(tmp_path, monkeypatch):
    """``--z_range_index 0:4`` keeps acquisition planes 0, 2 and 4, which the five untagged pages hold as pages 0, 1, 2
    (10, 20, 30: mean 20). Taking the planes as page numbers reads pages 0, 2 and 4 (10, 30, 50: mean 30)."""
    out, inp = _phase_dataset(tmp_path, label_planes=[0, 2, 4], raw_values=FIVE_PAGES, kept=KEPT_FIVE)
    assert _pipeline_samples(monkeypatch, out, inp, range_index="0:4") == [20.0, 0.0]


def test_review_maps_an_untagged_frame_by_the_datasets_kept_planes(tmp_path, monkeypatch):
    out, inp = _phase_dataset(tmp_path, label_planes=[0, 2, 4], raw_values=FIVE_PAGES, kept=KEPT_FIVE)
    assert _review_samples(monkeypatch, out, inp, kept=KEPT_FIVE) == [20.0, 0.0]


def test_both_entry_points_cut_an_untagged_uncut_frame_to_the_labelled_planes(tmp_path, monkeypatch):
    """No record: ``--z_range_index 1:3`` on five untagged pages holds planes 1-3 (10, 20, 30 as pages 1-3 of
    [1000, 10, 20, 30, 5000]). A Review that read the whole frame would add the 1000 and the 5000 to the mean."""
    out, inp = _phase_dataset(tmp_path, label_planes=[1, 2, 3], raw_values=[1000, 10, 20, 30, 5000])
    assert _pipeline_samples(monkeypatch, out, inp, range_index="1:3") == [20.0, 0.0]
    assert _review_samples(monkeypatch, out, inp, kept=None) == [20.0, 0.0]


def test_a_member_s_own_plane_tags_name_its_pages_in_both_entry_points(tmp_path, monkeypatch):
    """A Subset-shaped input tagged [1, 3, 5] (10, 30, 50 on its pages) under labels of planes 3 and 5 is read at pages 1 and
    2 (mean 40); taking 3 and 5 as page numbers would refuse page 5, and taking 1 and 2 would read 10 and 30."""
    out, inp = _phase_dataset(tmp_path, label_planes=[3, 5], raw_values=[10, 30, 50], raw_planes=[1, 3, 5])
    assert _pipeline_samples(monkeypatch, out, inp, range_index="3:5") == [40.0, 0.0]
    assert _review_samples(monkeypatch, out, inp, kept=None) == [40.0, 0.0]


def test_a_members_own_tags_win_over_the_records_kept_planes_in_both_entry_points(tmp_path, monkeypatch):
    """A Subset cut the frame to acquisition planes 2, 4, 6 (tagged; three pages, 10, 20, 30) while the acquisition record
    still says the dataset keeps 0, 2, 4, 6, 8. Labels of planes 4 and 6 are pages 1 and 2 by the member's own tags (20, 30:
    mean 25); taking the record first reads a different page for each, or refuses the member (its depth is not the record's)."""
    out, inp = _phase_dataset(tmp_path, label_planes=[4, 6], raw_values=[10, 20, 30], raw_planes=[2, 4, 6], kept=KEPT_FIVE)
    assert _pipeline_samples(monkeypatch, out, inp, range_index="4:6") == [25.0, 0.0]
    assert _review_samples(monkeypatch, out, inp, kept=KEPT_FIVE) == [25.0, 0.0]


def test_a_corrupt_label_member_is_one_counted_failed_read_in_review_not_a_failed_worker(tmp_path, monkeypatch):
    """A ``_labels`` member whose bytes are not a TIFF: the pipeline's pass counts one failed read and samples nothing from it;
    Cell Gating's worker must do the same, not end in ``failed`` (no threshold for any well) because the plane record could not
    be parsed. The well that is readable is still sampled."""
    from types import SimpleNamespace

    import review.data.auto_threshold as rat
    from review.features.home.cell_gating.controller import _AutoThresholdWorker

    out, inp = _phase_dataset(tmp_path, label_planes=[1, 2, 3], raw_values=[1000, 10, 20, 30, 5000])
    good = tmp_path / "good"
    gout, ginp = _phase_dataset(good, label_planes=[1, 2, 3], raw_values=[1000, 10, 20, 30, 5000])
    # A01_out.zip carries the corrupt member; B01 (copied from the good dataset) stays readable.
    with zipfile.ZipFile(out / "A01_out.zip", "w") as zf:
        zf.writestr(PHASE_LABELS, b"II*\x00garbage" * 10)
    import shutil
    shutil.copy(gout / "A01_out.zip", out / "B01_out.zip")
    with zipfile.ZipFile(inp / "B01.zip", "w") as zf, zipfile.ZipFile(ginp / "A01.zip") as src:
        for name in src.namelist():
            zf.writestr(name.replace("A01", "B01"), src.read(name))

    seen: dict = {}
    real = rat.thresholds_from_samples

    def spy(channels, per_channel, attempted, failed, *a, **kw):
        seen["bf"] = list(per_channel["bf"])
        seen["attempted"] = dict(attempted)
        seen["failed"] = dict(failed)
        return real(channels, per_channel, attempted, failed, *a, **kw)

    monkeypatch.setattr(rat, "thresholds_from_samples", spy)
    info = json.loads((out / "pipeline_info.json").read_text())
    dataset = SimpleNamespace(data_dir=out, in_dir=inp, pipeline_info=info, acquisition_record=None)
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=dataset, feature_slice=lambda name: None))
    worker = _AutoThresholdWorker(ctx, out, ["bf"], in_dir=inp)
    failures: list[str] = []
    worker.failed.connect(failures.append)
    worker.run()
    assert failures == []
    assert seen["failed"] == {"bf": 1}
    assert seen["attempted"] == {"bf": 2}
    assert seen["bf"] == [20.0, 0.0]


def test_apply_auto_thresholds_maps_an_untagged_frame_by_the_records_kept_planes(tmp_path, monkeypatch):
    """The entry that also writes ``pipeline_info.json`` reads the dataset's record from its input folder itself: the same
    20.0 as ``_review_samples`` (not the 30.0 of page numbers) reaches the sampler."""
    import review.data.auto_threshold as rat

    out, inp = _phase_dataset(tmp_path, label_planes=[0, 2, 4], raw_values=FIVE_PAGES, kept=KEPT_FIVE)
    seen: dict = {}
    real = rat.thresholds_from_samples

    def spy(channels, per_channel, *a, **kw):
        seen["bf"] = list(per_channel["bf"])
        return real(channels, per_channel, *a, **kw)

    monkeypatch.setattr(rat, "thresholds_from_samples", spy)
    rat.apply_auto_thresholds_to_pipeline_info(out, fluor_channels=["bf"], in_dir=inp)
    assert seen["bf"] == [20.0, 0.0]


def test_a_label_member_whose_plane_record_is_refused_is_one_counted_failed_read_in_review(tmp_path, monkeypatch):
    """A ``_labels`` member that is a valid TIFF but whose plane record ``ZStack.plane_indices`` refuses ([3, 2, 1] on three
    pages) is one failed read, as in the pipeline's pass. Falling through with no planes would read the frame uncut and sample
    nothing silently, counting no failure (``failed == {"bf": 0}``); the mask decode alone does not catch it, as it succeeds."""
    import io
    from types import SimpleNamespace

    import pytest
    import tifffile

    import review.data.auto_threshold as rat
    from pipeline.zstack import read_plane_indices
    from review.features.home.cell_gating.controller import _AutoThresholdWorker

    out, inp = _phase_dataset(tmp_path, label_planes=[1, 2, 3], raw_values=[1000, 10, 20, 30, 5000])
    labels = np.zeros((3, HW, HW), np.uint16)
    labels[:, 4:8, 4:8] = 1
    buf = io.BytesIO()
    tifffile.imwrite(buf, labels, metadata={"plane_indices": [3, 2, 1]}, photometric="minisblack")
    with pytest.raises(ValueError):
        read_plane_indices(buf.getvalue())
    with zipfile.ZipFile(out / "A01_out.zip", "w") as zf:
        zf.writestr(PHASE_LABELS, buf.getvalue())

    seen: dict = {}
    real = rat.thresholds_from_samples

    def spy(channels, per_channel, attempted, failed, *a, **kw):
        seen["failed"] = dict(failed)
        return real(channels, per_channel, attempted, failed, *a, **kw)

    monkeypatch.setattr(rat, "thresholds_from_samples", spy)
    info = json.loads((out / "pipeline_info.json").read_text())
    dataset = SimpleNamespace(data_dir=out, in_dir=inp, pipeline_info=info, acquisition_record=None)
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=dataset, feature_slice=lambda name: None))
    worker = _AutoThresholdWorker(ctx, out, ["bf"], in_dir=inp)
    failures: list[str] = []
    worker.failed.connect(failures.append)
    worker.run()
    assert failures == []
    assert seen["failed"] == {"bf": 1}
