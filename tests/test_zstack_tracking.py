"""R10: Tracking's films and editor read, and say, the image the run measured; re-measure reads as the run read.

No full app is built (the one editor test builds the tracking editor page of ``tests/test_tracking_viewer.py``'s
``_open``, which is a dataset and a context, not a ``ReviewApp``). Stacks are written with
``photometric="minisblack"`` (tifffile otherwise stores a three- or four-plane array as one planar-RGB page).

The per-plane fixture of the first four tests holds a different square in every plane (plane *k* lights columns
``1 + 4k`` to ``3 + 4k``), so the page of the stack a frame was read from is read off *where* it is bright: page 0,
the plane the run measured and a max over every plane are three different pictures.

The re-measure fixture is a real archive and a real sidecar (``process_microscopy.write_pipeline_info``) holding
five-plane nuclear and GFP members, the nuclear plane 2 sharp and the others blurred, so the sharpest plane by the
pipeline's own measure (2) differs from the plane the field-quality record names (3, written by hand to differ).
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from scipy import ndimage

import process_microscopy as pm
from pipeline.cli_args import build_parser
from pipeline.zstack import ZSpec, best_focus_index, reduce_stack
from review.core.dataset_state import DatasetState
from review.data import effective_mask
from review.data import image_discovery as D
from review.features.tracking import _film_load, _remeasure_reads as reads
from review.features.tracking import controller as trc
from review.features.tracking import editor_header_compute as hc
from review.features.tracking import editor_view
from review.features.tracking import remeasure_compute as rc
from review.features.tracking.film_compute import Frame
from review.domain.z_view import ZView
from util.schema import parse_schema

H, W, DEPTH = 16, 20, 5
SQUARE_ROWS = slice(4, 10)


def _cols(k: int) -> slice:
    return slice(1 + 4 * k, 4 + 4 * k)


def _per_plane_stack() -> np.ndarray:
    out = np.zeros((DEPTH, H, W), np.uint16)
    for k in range(DEPTH):
        out[k][SQUARE_ROWS, _cols(k)] = 1000
    return out


def _tif(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, arr, photometric="minisblack", metadata={"axes": "ZYX"})
    return buf.getvalue()


def _serve(monkeypatch, tmp_path: Path):
    member = "exp_GFP_A01_1_0.tif"
    zp = tmp_path / "A01.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr(member, _tif(_per_plane_stack()))
    ref = D.ImgRef(zip_path=zp, zip_member=member)
    monkeypatch.setattr("review.data.frame_load.load_well_channel", lambda *a, **k: {("1", "0"): ref})
    monkeypatch.setattr(trc, "frame_mask", lambda *a, **k: None)
    monkeypatch.setattr(effective_mask, "load_effective_mask", lambda *a, **k: None)
    D.invalidate_decode_cache()


def _ctx(info: dict):
    ds = DatasetState()
    ds.pipeline_info = info
    return SimpleNamespace(state=SimpleNamespace(dataset=ds, image_view=SimpleNamespace(z_view=ZView("plane", 4))))


PLANE2_RUN = {"z": {"handling": "plane", "plane_index": 2, "planes_total": DEPTH, "plane_indices": [2]}}


def _lit_columns(grey: np.ndarray) -> set[int]:
    """Which of the five squares' column blocks hold bright pixels."""
    return {k for k in range(DEPTH) if grey[SQUARE_ROWS, _cols(k)].max() > 128}


def test_the_editor_reads_the_measured_frame(monkeypatch, tmp_path):
    _serve(monkeypatch, tmp_path)
    ctx = _ctx(PLANE2_RUN)
    frame = editor_view.read_frame(ctx, {}, "A01", "1", "0", "GFP")
    assert _lit_columns(frame.grey) == {2}                      # plane 2's square only: not page 0's, not a max
    # The shared Z view (plane 4 here) is Review's other viewers' and is not followed.
    assert ctx.state.image_view.z_view == ZView("plane", 4)
    D.invalidate_decode_cache()
    assert _lit_columns(editor_view.read_frame(ctx, {}, "A01", "1", "0", "GFP").grey) == {2}


def test_films_read_the_measured_frame(monkeypatch, tmp_path):
    _serve(monkeypatch, tmp_path)
    ctx = _ctx(PLANE2_RUN)
    centre = (7.0, float(_cols(2).start + 1))                   # the middle of plane 2's square
    loaded = _film_load.load_frames(ctx, {}, "A01", [Frame("1", "0", 0, 1, centre, 1.0)], "GFP", "Raw", 3)
    assert loaded[0].problem == "" and loaded[0].crop is not None
    assert loaded[0].crop.shape == (3, 3) and float(loaded[0].crop.min()) == 1000.0   # every pixel of the 3x3 is lit
    away = (7.0, float(_cols(0).start + 1))                     # page 0's square: not what the run measured
    dark = _film_load.load_frames(ctx, {}, "A01", [Frame("1", "0", 0, 1, away, 1.0)], "GFP", "Raw", 3)
    assert float(dark[0].crop.max()) == 0.0


def test_the_header_says_as_measured():
    note = "As measured · plane 3 of 5"
    assert hc.frame_chip("02h00m", 4, 12, z_note=note) == f"02h00m · 5 / 12 · {note}"
    assert hc.frame_chip(None, z_note=note) == f"No frame · {note}"
    assert hc.frame_chip("02h00m", 4, 12, z_note="") == "02h00m · 5 / 12" == hc.frame_chip("02h00m", 4, 12)
    assert hc.frame_chip(None) == "No frame"


def test_the_note_is_the_viewers_words_and_empty_for_a_two_d_dataset():
    max_run = {"z": {"handling": "max", "planes_total": 11, "plane_indices": list(range(11))}}
    assert _film_load.measured_z_note(_ctx(max_run), "A01", "1", "0", "GFP") == "As measured · max of 11 planes"
    best = {"z": {"handling": "best_focus", "planes_total": 11},
            "field_quality": {"wells": {"A01": {"fields": [
                {"fov": "1", "timepoint": "0", "best_focus_plane_index": 3}]}}}}
    assert _film_load.measured_z_note(_ctx(best), "A01", "1", "0", "GFP") == "As measured · best-focus plane 4 of 11"
    assert _film_load.measured_z_note(_ctx({}), "A01", "1", "0", "GFP") == ""


def test_the_editor_header_shows_the_note_through_the_real_editor(qtbot, tmp_path):
    from tests.test_tracking_editor_tools import TP, Page

    page = Page(qtbot, tmp_path)
    header = page.editor.header()
    assert header.frame_text() == f"{TP[0]} · 1 / 12"                       # a 2-D dataset: today's text, byte for byte
    page.ctx.state.dataset.pipeline_info["z"] = {"handling": "max", "planes_total": 11,
                                                 "plane_indices": list(range(11))}
    page.goto(1)
    assert header.frame_text() == f"{TP[1]} · 2 / 12 · As measured · max of 11 planes"


# ── re-measure ────────────────────────────────────────────────────────────────────────────────────────────────

SHAPE = (64, 64)
RECORDED_FOCUS = 3


def _plane(k: int, scale: int) -> np.ndarray:
    rows, cols = np.mgrid[0:SHAPE[0], 0:SHAPE[1]]
    image = (((rows - 30) ** 2 + (cols - 30) ** 2) <= 10**2).astype(np.float64) * 100 * scale * (k + 1)
    if k != 2:
        image = ndimage.gaussian_filter(image, 2)
    return np.rint(image + k).astype(np.uint16)


def _stack(scale: int) -> np.ndarray:
    return np.stack([_plane(k, scale) for k in range(DEPTH)])


def _make_run(tmp_path: Path, z_block: dict, *, record_focus: int | None = RECORDED_FOCUS):
    in_dir, out_dir = tmp_path / "in", tmp_path / "out"
    in_dir.mkdir(), out_dir.mkdir()
    nuclear, fluor = _stack(1), _stack(2)
    with zipfile.ZipFile(in_dir / "A01.zip", "w") as zf:
        zf.writestr("exp_DAPI_A01_1_0.tif", _tif(nuclear))
        zf.writestr("exp_GFP_A01_1_0.tif", _tif(fluor))
        zf.writestr(".DS_Store", b"junk")
    args = build_parser().parse_args(["--input_dir", str(in_dir), "--output_dir", str(out_dir), "--nuclear_token", "DAPI",
                                      "--fluor_tokens", "GFP", "--segmentation_method", "classical_threshold",
                                      "--tophat_radius_nir", "30", "--tophat_radius_fluor", "30"])
    pm.write_pipeline_info(
        out_dir, input_dir=in_dir, filename_schema=args.filename_schema, filename_sep=args.filename_sep,
        nuclear_token="DAPI", fluor_tokens=["GFP"], smfish_tokens=[], segmentation_method=args.segmentation_method,
        cytoplasm_token="", min_nucleus_area_px=args.min_nucleus_area_px, shape_features=[], execution_options=vars(args))
    path = out_dir / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["z"] = z_block
    if record_focus is not None:
        info["field_quality"] = {"wells": {"A01": {"fields": [
            {"fov": "1", "timepoint": "0", "best_focus_plane_index": record_focus}]}}}
    path.write_text(json.dumps(info))
    return in_dir, out_dir, nuclear, fluor, parse_schema(args.filename_schema)


def _block(handling: str, **kw) -> dict:
    return {"handling": handling, "planes_total": DEPTH, "plane_indices": list(range(DEPTH)), "plane_index": None,
            "range_index": None, "step_every": 1, "z_step_um": None, "volume_method": None, "smfish_filter_z": None,
            "fallbacks": [], "page0_wells": [], **kw}


CASES = {
    "max": (_block("max", range_index=[1, 3], plane_indices=[1, 2, 3]), ZSpec("max", range_index=(1, 3)), None),
    "mean": (_block("mean"), ZSpec("mean"), None),
    "plane": (_block("plane", plane_index=1, plane_indices=[1]), ZSpec("plane", plane_index=1), None),
    "best_focus": (_block("best_focus"), ZSpec("best_focus"), RECORDED_FOCUS),
}


def _expected(stack: np.ndarray, spec: ZSpec, focus: int | None) -> np.ndarray:
    return np.asarray(reduce_stack(stack, spec, focus_index=focus)).astype(np.float32)


@pytest.mark.parametrize("handling", sorted(CASES))
def test_remeasure_reads_what_the_run_read(tmp_path, handling):
    block, spec, focus = CASES[handling]
    in_dir, out_dir, nuclear, fluor, _schema = _make_run(tmp_path, block)
    got = reads._corrected_frames(out_dir, in_dir, "A01", "1", "0")
    assert not isinstance(got, rc.RemeasureResult), got.refusal
    settings, nuc, nir_corr, fluor_tophat = got
    want_nuc, want_fluor = _expected(nuclear, spec, focus), _expected(fluor, spec, focus)
    # The run quantifies the nuclear channel too, so the fluorescence frames are (nuclear, GFP), in the run's order.
    assert list(settings.fluor_tokens) == ["DAPI", "GFP"]
    want_nir, want_tophat = rc.correct_frames(want_nuc, [want_nuc, want_fluor], settings, nuc)
    assert np.array_equal(nir_corr, want_nir), (
        f"the corrected nuclear frame sums to {float(nir_corr.sum())}, but the {handling} run's frame sums to "
        f"{float(want_nir.sum())}")
    assert len(fluor_tophat) == 2
    assert all(np.array_equal(g, w) for g, w in zip(fluor_tophat, want_tophat))


def test_the_fixtures_right_and_wrong_frames_differ(tmp_path):
    _in, _out, nuclear, _fluor, _schema = _make_run(tmp_path, _block("max"))
    assert best_focus_index(nuclear, list(range(DEPTH))) == 2 != RECORDED_FOCUS
    frames = {name: _expected(nuclear, *CASES[name][1:]) for name in CASES}
    frames["page0"] = _expected(nuclear, ZSpec("plane", plane_index=0), 0)
    frames["max_all"] = _expected(nuclear, ZSpec("max"), None)
    frames["sharpest"] = _expected(nuclear, ZSpec("plane", plane_index=2), 2)
    names = sorted(frames)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            assert not np.array_equal(frames[a], frames[b]), (a, b)


def test_a_well_the_run_kept_from_before_reads_page_zero(tmp_path):
    in_dir, out_dir, nuclear, fluor, _schema = _make_run(tmp_path, _block("max", page0_wells=["A01"]))
    settings, nuc, nir_corr, fluor_tophat = reads._corrected_frames(out_dir, in_dir, "A01", "1", "0")
    page0 = ZSpec("plane", plane_index=0)
    want_nir, want_tophat = rc.correct_frames(_expected(nuclear, page0, 0),
                                              [_expected(nuclear, page0, 0), _expected(fluor, page0, 0)], settings, nuc)
    assert np.array_equal(nir_corr, want_nir)
    assert all(np.array_equal(g, w) for g, w in zip(fluor_tophat, want_tophat)) and len(fluor_tophat) == 2


def test_remeasure_refuses_a_best_focus_field_without_a_record(tmp_path):
    in_dir, out_dir, *_ = _make_run(tmp_path, _block("best_focus"), record_focus=None)
    result = reads._corrected_frames(out_dir, in_dir, "A01", "1", "0")
    assert isinstance(result, rc.RemeasureResult)
    assert result.refusal == "no best-focus plane is recorded for field 1, timepoint 0"
    labels = np.zeros(SHAPE, np.int32)
    labels[25:35, 25:35] = 1
    assert reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels, [1]).refusal == result.refusal
