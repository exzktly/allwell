"""Auto-threshold reads one plane of every image, and a shape mismatch is counted.

``pipeline.auto_threshold._sample_one_well`` used to slice the last axis of
a 3-D labels or tophat array, which turns a ``(Z, H, W)`` stack into a
``(Z, H)`` strip; ``sample_cell_and_bg`` then saw differing shapes and
returned nothing, without counting it. These tests write small TIFs and drive
the sampler and the Review-side image opener.
"""
from __future__ import annotations

import collections
import io
import logging
import random
import zipfile

import numpy as np
import tifffile

from pipeline.auto_threshold import _sample_one_well
from review.data.auto_threshold import _open_image_at
from review.data.image_discovery import ImgRef
from tests._real_state import pipeline_args


def _tif(arr: np.ndarray, **kw) -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, arr, **kw)
    return buf.getvalue()


def _labels(size: int = 64) -> np.ndarray:
    labels = np.zeros((size, size), dtype=np.uint16)
    labels[10:20, 10:20] = 1
    return labels


def _sample(tmp_path, labels_bytes: bytes, tophat_bytes: bytes, log):
    path = tmp_path / "a1_out.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("a1_f0_0_cy5_labels.tif", labels_bytes)
        zf.writestr("a1_f0_0_cy5_tophat.tif", tophat_bytes)
    per_channel = collections.defaultdict(list)
    attempted = collections.Counter()
    decode_failed = collections.Counter()
    with zipfile.ZipFile(path) as zf:
        _sample_one_well(
            zf,
            {("f0", "0"): "a1_f0_0_cy5_labels.tif"},
            {("cy5", "f0", "0"): "a1_f0_0_cy5_tophat.tif"},
            channels=["cy5"], picked_tps={"0"}, per_channel=per_channel,
            attempted=attempted, decode_failed=decode_failed, cap=100,
            rng=random.Random(0), log=log)
    return per_channel, attempted, decode_failed


def test_a_stacked_tophat_is_sampled_at_plane_one(tmp_path):
    labels = _labels()
    stack = np.zeros((3, 64, 64), dtype=np.uint16)
    for page, value in enumerate((10, 50, 90)):
        stack[page][labels > 0] = value
    per_channel, attempted, decode_failed = _sample(
        tmp_path, _tif(labels), _tif(stack, photometric="minisblack"),
        logging.getLogger("zstack_h4_stack"))
    # one cell mean (page 0 = 10) and one outside-cell pixel (0); a max would
    # give 90, a last-axis slice an empty list
    assert per_channel["cy5"] == [10.0, 0.0]
    assert decode_failed["cy5"] == 0
    assert attempted["cy5"] == 1


def test_a_grey_rgb_tophat_reads_as_grey(tmp_path):
    labels = _labels()
    grey = np.zeros((64, 64), dtype=np.uint16)
    grey[labels > 0] = 70
    rgb = np.stack([grey, grey, grey], axis=-1)
    per_channel, _attempted, decode_failed = _sample(
        tmp_path, _tif(labels), _tif(rgb, photometric="rgb"),
        logging.getLogger("zstack_h4_rgb"))
    assert per_channel["cy5"] == [70.0, 0.0]
    assert decode_failed["cy5"] == 0


def test_a_shape_mismatch_counts_as_a_decode_failure(tmp_path, caplog):
    log = logging.getLogger("zstack_h4_mismatch")
    tophat = np.full((32, 32), 5, dtype=np.uint16)
    with caplog.at_level(logging.DEBUG, logger=log.name):
        per_channel, attempted, decode_failed = _sample(
            tmp_path, _tif(_labels(64)), _tif(tophat), log)
    assert per_channel["cy5"] == []
    assert attempted["cy5"] == 1
    assert decode_failed["cy5"] == 1
    messages = [r.getMessage() for r in caplog.records]
    assert any("shapes (64, 64) and (32, 32) differ" in m for m in messages)


def test_review_opens_one_plane(tmp_path):
    # Five pages: the Review decoder only moves a leading axis of 1, 3 or 4 to
    # the end as colour, so a 3-page stack reaches this function as (H, W, 3)
    # and is a colour image, not a stack, until the shared reader lands.
    stack = np.zeros((5, 40, 48), dtype=np.uint16)
    for page in range(5):
        stack[page] = 100 * (page + 1)
    path = tmp_path / "stack.tif"
    path.write_bytes(_tif(stack, photometric="minisblack"))
    arr = _open_image_at(ImgRef(disk_path=path))
    assert arr is not None
    assert arr.shape == (40, 48)
    assert np.array_equal(arr, stack[0])


def test_a_stacked_label_member_is_sampled_at_plane_one(tmp_path):
    # Page 0 labels one cell, page 1 a different one, page 2 none: only page 0
    # gives a cell whose tophat mean is 40 (page 1's cell sits on value 99).
    labels = np.zeros((3, 64, 64), dtype=np.uint16)
    labels[0, 10:20, 10:20] = 1
    labels[1, 30:40, 30:40] = 7
    tophat = np.zeros((64, 64), dtype=np.uint16)
    tophat[10:20, 10:20] = 40
    tophat[30:40, 30:40] = 99
    per_channel, _attempted, decode_failed = _sample(
        tmp_path, _tif(labels, photometric="minisblack"), _tif(tophat),
        logging.getLogger("zstack_h4_label_stack"))
    assert per_channel["cy5"] == [40.0, 0.0]
    assert decode_failed["cy5"] == 0


def test_review_reads_a_grey_rgb_image_as_its_grey_plane(tmp_path):
    grey = np.arange(40 * 48, dtype=np.uint16).reshape(40, 48)
    rgb = np.stack([grey, grey, grey], axis=-1)
    path = tmp_path / "grey_rgb.tif"
    path.write_bytes(_tif(rgb, photometric="rgb"))
    arr = _open_image_at(ImgRef(disk_path=path))
    assert arr is not None
    assert arr.shape == (40, 48)
    assert np.array_equal(arr, grey)


def test_review_refuses_a_colour_image(tmp_path):
    red = np.full((40, 48), 200, dtype=np.uint16)
    green = np.full((40, 48), 50, dtype=np.uint16)
    rgb = np.stack([red, green, green], axis=-1)
    path = tmp_path / "colour.tif"
    path.write_bytes(_tif(rgb, photometric="rgb"))
    assert _open_image_at(ImgRef(disk_path=path)) is None


def test_a_plane_handling_pass_reads_the_plane_the_run_read_by_the_records_kept_planes(tmp_path, monkeypatch):
    """``--z_handling plane --z_plane_index 4`` on an untagged five-page phase input in a dataset whose acquisition record keeps
    planes 0, 2, 4, 6, 8: acquisition plane 4 is page 2 (30), which is what the run read. The pass used to give its ``z_spec``
    no kept planes and read page 4 (50)."""
    import json

    import pipeline.auto_threshold as at
    from pipeline.auto_threshold_pass import run_auto_threshold_pass
    from tests.test_zstack_auto_threshold_volume import HW, PHASE_LABELS, PHASE_RAW, PHASE_SCHEMA, _stack_bytes
    from tests.test_zstack_input_probe import _z_record
    from util.acquisition_record import write_record

    out, inp = tmp_path / "out", tmp_path / "in"
    out.mkdir()
    inp.mkdir()
    labels = np.zeros((1, HW, HW), np.uint16)
    labels[:, 4:8, 4:8] = 1
    raw = np.zeros((5, HW, HW), np.uint16)
    for page, value in enumerate((10, 20, 30, 40, 50)):
        raw[page, 4:8, 4:8] = value
    with zipfile.ZipFile(out / "A01_out.zip", "w") as zf:
        zf.writestr(PHASE_LABELS, _stack_bytes(labels, None))
    with zipfile.ZipFile(inp / "A01.zip", "w") as zf:
        zf.writestr(PHASE_RAW, _stack_bytes(raw, None))
    write_record(tmp_path, _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=[0, 2, 4, 6, 8]))
    info = {"schema": PHASE_SCHEMA, "separator": "_", "fluor_tokens": ["bf"], "phase_token": "bf",
            "phase_output": "reference", "z": {"handling": "plane", "plane_index": 4, "range_index": None}}
    (out / "pipeline_info.json").write_text(json.dumps(info))

    seen: dict = {}
    real = at._otsu_per_channel

    def spy(channels, per_channel, *a, **kw):
        seen["bf"] = list(per_channel["bf"])
        return real(channels, per_channel, *a, **kw)

    monkeypatch.setattr(at, "_otsu_per_channel", spy)
    args = pipeline_args(
        input_dir=inp, filename_schema=PHASE_SCHEMA, filename_sep="_", phase_token="bf", nuclear_token="", csv_prefix="",
        z_handling="plane", z_range_index=None, z_plane_index=4, z_step_every=None)
    run_auto_threshold_pass(args, out, ["bf"], logging.getLogger("zstack_v11_plane"))
    assert seen["bf"] == [30.0, 0.0]
