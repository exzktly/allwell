"""Row M6: Cell Gating's Auto-threshold samples the cells as edited in the track editor.

``review.data.auto_threshold.compute_auto_thresholds`` reads each label image and the matching fluorescence image,
takes one mean per cell plus one random outside-cell pixel per cell, pools them and runs Otsu. Called from Review it
receives a ``mask_edit`` hook (Cell Gating's worker builds it from ``review.data.mask_source.edit_frame_mask``); the
pipeline's end-of-run pass has no hook, no ``ctx`` and no edits, and ``review.data.auto_threshold`` is not imported by
the pipeline at all (``pipeline.auto_threshold`` is its own copy).

The fixture is one field of well ``A01`` at one timepoint, from ``tests/fixtures/tracked_dataset.py``: four 5 x 5
nuclei (labels 1, 2, 7, 8), 25 pixels each. The GFP image is 100 on the background, 1000 in nuclei 1, 7 and 8 and 5000
in nucleus 2, so the mean of every cell is its own value and the pooled cell means are known by counting. Nucleus 2 is
the one deleted.
"""

from __future__ import annotations

import io
import json
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("tifffile")
pytest.importorskip("skimage")

import tifffile  # noqa: E402

from pipeline import track_tables as tt  # noqa: E402
from review.data import auto_threshold as at  # noqa: E402
from review.data import mask_source  # noqa: E402
from review.persistence import mask_edits as mask_file  # noqa: E402
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset  # noqa: E402

TP = "00h00m"
FIELD = "001"


@pytest.fixture(autouse=True)
def _no_source_left_behind():
    mask_source.clear_mask_source()
    yield
    mask_source.clear_mask_source()


@pytest.fixture
def ds(tmp_path):
    ds = build_tracked_dataset(
        tmp_path / "ds", wells=("A01",), fovs=(FIELD,), n_timepoints=1, gap_fov=None, with_images=True)
    path = ds.out_dir / "A01_out.zip"
    with zipfile.ZipFile(path) as z:
        members = {n: z.read(n) for n in z.namelist()}
    labels = tifffile.imread(io.BytesIO(members[f"exp_DAPI_A01_{FIELD}_{TP}_labels.tif"]))
    assert sorted(int(v) for v in np.unique(labels)) == [0, 1, 2, 7, 8]
    image = np.where(labels > 0, 1000, 100).astype(np.uint16)
    image[labels == 2] = 5000
    buf = io.BytesIO()
    tifffile.imwrite(buf, image)
    members[f"exp_GFP_A01_{FIELD}_{TP}_tophat.tif"] = buf.getvalue()
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return ds


def _delete_nucleus_2(ds) -> None:
    sums = tt.frame_checksums(ds.out_dir / "A01_out.zip", schema=SCHEMA, sep=SEPARATOR)
    mask_file.append_ops(ds.out_dir, "A01", [{
        "op": "delete", "fov": FIELD, "timepoint": TP, "label": 2, "frames": {TP: sums[(FIELD, TP)]},
        "source": "all-well", "batch": "b1"}])


def _ctx(ds):
    """What ``edit_frame`` reads of a context: the folder and the sidecar."""
    info = json.loads((ds.out_dir / "pipeline_info.json").read_text(encoding="utf-8"))
    dataset = SimpleNamespace(data_dir=ds.out_dir, in_dir=ds.in_dir, pipeline_info=info, acquisition_record=None)
    return SimpleNamespace(state=SimpleNamespace(dataset=dataset, feature_slice=lambda name: None))


def _with_tracking() -> None:
    from review.features.registry import build_feature_registry

    assert build_feature_registry().get("Tracking") is not None
    assert mask_source.has_mask_source()


def _pooled(monkeypatch, ds, *, mask_edit=None, well_labels=None, seed=0):
    """Run the real pass; return ``(thresholds, pooled gfp samples, decode attempts)``."""
    seen = {}
    real = at.thresholds_from_samples

    def spy(channels, per_channel, attempted, failed, emit):
        seen["samples"] = list(per_channel["gfp"])
        seen["attempted"] = dict(attempted)
        return real(channels, per_channel, attempted, failed, emit)

    monkeypatch.setattr(at, "thresholds_from_samples", spy)
    out = at.compute_auto_thresholds(
        ds.out_dir, fluor_channels=["gfp"], in_dir=ds.in_dir, well_labels=well_labels, rng_seed=seed,
        mask_edit=mask_edit)
    return out, seen["samples"], seen["attempted"]


def _expected_otsu(samples) -> float:
    from skimage.filters import threshold_otsu

    from pipeline.threshold_optimize import round_stored_threshold

    return float(round_stored_threshold(float(threshold_otsu(np.asarray(samples, dtype=np.float64)))))


# Cell means come first in the pool, in label order, then one background pixel per cell.
UNEDITED_CELLS = [1000.0, 5000.0, 1000.0, 1000.0]  # labels 1, 2, 7, 8
EDITED_CELLS = [1000.0, 1000.0, 1000.0]  # label 2 deleted


@pytest.mark.parametrize("well_labels", [None, ["A01"]], ids=["zip walk", "well labels"])
def test_a_deleted_cell_leaves_the_sample_and_moves_the_cut_off(monkeypatch, ds, well_labels):
    _delete_nucleus_2(ds)
    _with_tracking()
    ctx = _ctx(ds)

    def hook(well, fov, tp, labels):
        return mask_source.edit_frame_mask(ctx, well, fov, tp, labels)

    before, s_before, _ = _pooled(monkeypatch, ds, well_labels=well_labels)
    after, s_after, attempted = _pooled(monkeypatch, ds, well_labels=well_labels, mask_edit=hook)

    assert attempted == {"gfp": 1}
    # The run's own masks: four cells, one of them the 5000 one, and four background pixels of 100.
    assert s_before[:4] == UNEDITED_CELLS and len(s_before) == 8
    assert set(s_before[4:]) == {100.0}
    # The edited masks: nucleus 2 is gone, so three cells and three background pixels. Its pixels (5000) are
    # background now, so a background draw is 100 or 5000, never a cell's 1000.
    assert s_after[:3] == EDITED_CELLS and len(s_after) == 6
    assert set(s_after[3:]) <= {100.0, 5000.0}
    # Each answer is (rounded) Otsu of exactly its own pool, and the two differ.
    assert before == {"gfp": pytest.approx(_expected_otsu(s_before))}
    assert after == {"gfp": pytest.approx(_expected_otsu(s_after))}
    assert before["gfp"] != after["gfp"]


def test_the_pipeline_path_has_no_hook_and_reads_the_runs_own_masks(monkeypatch, ds):
    """No ``mask_edit`` (what ``apply_auto_thresholds_to_pipeline_info`` and every non-Review caller pass): the saved
    edit and a registered source change nothing, and an identity hook gives the same pool and the same number."""
    _delete_nucleus_2(ds)
    _with_tracking()
    plain = _pooled(monkeypatch, ds)
    identity = _pooled(monkeypatch, ds, mask_edit=lambda well, fov, tp, labels: labels)
    assert plain[1][:4] == UNEDITED_CELLS and len(plain[1]) == 8
    assert plain == identity
    mask_source.clear_mask_source()
    assert _pooled(monkeypatch, ds) == plain


def test_the_hook_is_asked_for_the_wells_label_and_the_frames_own_tokens(monkeypatch, ds):
    calls = []

    def hook(well, fov, tp, labels):
        calls.append((well, fov, tp, labels.shape))
        return labels

    _pooled(monkeypatch, ds, mask_edit=hook)
    assert calls == [("A01", FIELD, TP, (64, 64))]
    calls.clear()
    _pooled(monkeypatch, ds, mask_edit=hook, well_labels=["A01"])
    assert calls == [("A01", FIELD, TP, (64, 64))]


def test_cell_gatings_worker_samples_the_edited_cells(monkeypatch, qtbot, ds):
    """Through the real caller: the worker Cell Gating's button starts, with the feature registered and without."""
    from review.features.home.cell_gating.controller import _AutoThresholdWorker

    _delete_nucleus_2(ds)
    ctx = _ctx(ds)
    seen = {}
    real = at.thresholds_from_samples

    def spy(channels, per_channel, attempted, failed, emit):
        seen["n"] = len(per_channel["gfp"])
        return real(channels, per_channel, attempted, failed, emit)

    monkeypatch.setattr(at, "thresholds_from_samples", spy)

    def run():
        worker = _AutoThresholdWorker(ctx, ds.out_dir, ["gfp"], well_labels=["A01"], in_dir=ds.in_dir)
        got = []
        worker.done.connect(got.append)
        worker.failed.connect(lambda msg: pytest.fail(msg))
        worker.run()  # the thread body, called here so the result is read synchronously
        assert len(got) == 1
        return got[0]

    _with_tracking()
    edited = run()
    assert seen["n"] == 6  # three cells and three background pixels
    mask_source.clear_mask_source()
    unedited = run()
    assert seen["n"] == 8
    assert edited["gfp"] != unedited["gfp"]
