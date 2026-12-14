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
from review.data import dataset_dims, effective_mask, frame_load
from review.data import image_discovery as D
from review.features.tracking import _film_load, _remeasure_reads as reads
from review.features.tracking import z_note_compute
from review.features.tracking import controller as trc
from review.features.tracking import editor_header_compute as hc
from review.features.tracking import editor_view
from review.features.tracking import remeasure_compute as rc
from review.features.tracking.film_compute import Frame
from review.domain.z_view import ZView
from tests.test_zstack_input_probe import _z_record
from util.acquisition_record import write_record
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


def test_the_frame_chip_keeps_its_two_d_text():
    """The Z note is the chip's tooltip and the inspector's line, never the chip's words (the row's width)."""
    assert hc.frame_chip("02h00m", 4, 12) == "02h00m · 5 / 12" and hc.frame_chip(None) == "No frame"
    with pytest.raises(TypeError):
        hc.frame_chip("02h00m", 4, 12, z_note="As measured")


def test_the_note_is_the_viewers_words_and_empty_for_a_two_d_dataset():
    max_run = {"z": {"handling": "max", "planes_total": 11, "plane_indices": list(range(11))}}
    assert z_note_compute.measured_z_note(_ctx(max_run), "A01", "1", "0", "GFP") == "As measured · max of 11 planes"
    best = {"z": {"handling": "best_focus", "planes_total": 11},
            "field_quality": {"wells": {"A01": {"fields": [
                {"fov": "1", "timepoint": "0", "best_focus_plane_index": 3}]}}}}
    assert z_note_compute.measured_z_note(_ctx(best), "A01", "1", "0", "GFP") == "As measured · best-focus plane 4 of 11"
    assert z_note_compute.measured_z_note(_ctx({}), "A01", "1", "0", "GFP") == ""


MAX_11 = {"z": {"handling": "max", "planes_total": 11, "plane_indices": list(range(11))}}


def test_the_editor_says_the_note_in_the_tooltip_and_the_inspector_and_stays_as_wide(qtbot, tmp_path):
    from tests.test_tracking_editor_tools import TP, Page

    page = Page(qtbot, tmp_path)
    header, inspector = page.editor.header(), page.editor.cell_inspector
    assert header.frame_text() == f"{TP[0]} · 1 / 12" and header.frame_chip().toolTip() == ""
    page.goto(1)
    width_two_d = header.minimumSizeHint()                              # the same frame, so the same digits
    page.ctx.state.dataset.pipeline_info["z"] = MAX_11["z"]
    page.goto(2)
    page.goto(1)
    note = "As measured · max of 11 planes"
    assert header.frame_text() == f"{TP[1]} · 2 / 12"                    # the chip's words are the 2-D words
    assert header.frame_chip().toolTip() == note
    assert header.minimumSizeHint() == width_two_d                        # the row is as wide as before: a note is not a part
    assert sum(t == note for t in inspector.texts()) == 1


def test_the_film_page_says_the_note_once(qtbot, tmp_path):
    from tests.test_tracking_viewer import _focus, _open

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    before = viewer.note_text()
    assert "As measured" not in before
    ctx.state.dataset.pipeline_info["z"] = MAX_11["z"]
    viewer._update_note()
    after = viewer.note_text()
    assert after.count("As measured · max of 11 planes") == 1
    assert after.replace("As measured · max of 11 planes", "").strip() == before.strip()


@pytest.mark.parametrize("surface", ["film", "editor"])
def test_tracking_asks_for_the_measured_frame_by_name(monkeypatch, tmp_path, surface):
    from review.data import frame_load

    asked = []
    monkeypatch.setattr(frame_load, "load_frame_array", lambda *a, **k: asked.append(k.get("z_view", "not passed")))
    monkeypatch.setattr(trc, "frame_mask", lambda *a, **k: None)
    monkeypatch.setattr(effective_mask, "load_effective_mask", lambda *a, **k: None)
    ctx = _ctx(PLANE2_RUN)                                                # the shared view is plane 4; Tracking ignores it
    if surface == "film":
        _film_load.load_frames(ctx, {}, "A01", [Frame("1", "0", 0, 1, (7.0, 7.0), 1.0)], "GFP", "Raw", 3)
    else:
        editor_view.read_frame(ctx, {}, "A01", "1", "0", "GFP")
    assert asked == [ZView.MEASURED]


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


def _make_run(tmp_path: Path, z_block: dict, *, record_focus: int | None = RECORDED_FOCUS, phase_token: str = "",
              kept: list[int] | None = None):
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
    if phase_token:
        info.setdefault("execution_options", {})["phase_token"] = phase_token
    if record_focus is not None:
        info["field_quality"] = {"wells": {"A01": {"fields": [
            {"fov": "1", "timepoint": "0", "best_focus_plane_index": record_focus}]}}}
    path.write_text(json.dumps(info))
    if kept is not None:                  # the members hold only these acquisition planes and do not say which
        write_record(tmp_path, _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=kept))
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


# ── a label-free run: the nuclear channel is the phase channel ────────────────────────────────────────────────


@pytest.mark.parametrize("handling", ["max", "mean"])
def test_remeasure_reads_a_phase_nuclear_channel_as_the_run_did(tmp_path, handling):
    from pipeline.zstack_load import GroupLoader

    block = _block(handling)
    in_dir, out_dir, nuclear, fluor, _schema = _make_run(tmp_path, block, phase_token="DAPI")
    settings, nuc, nir_corr, fluor_tophat = reads._corrected_frames(out_dir, in_dir, "A01", "1", "0")
    loader = GroupLoader(ZSpec(handling), "DAPI")                       # what the run's group loader read
    want_nuc = loader.load(io.BytesIO(_tif(nuclear)), "DAPI", segmentation=True).image
    want_gfp = loader.load(io.BytesIO(_tif(fluor)), "GFP").image
    projection = _expected(nuclear, ZSpec(handling), None)
    assert want_nuc.tolist() == _expected(nuclear, ZSpec("plane", plane_index=2), 2).tolist()   # its own best-focus plane
    assert not np.array_equal(want_nuc, projection)                      # not the projection a non-phase channel gets
    want_nir, want_tophat = rc.correct_frames(want_nuc, [want_nuc, want_gfp], settings, nuc)
    assert np.array_equal(nir_corr, want_nir), (float(nir_corr.sum()), float(want_nir.sum()))
    assert all(np.array_equal(g, w) for g, w in zip(fluor_tophat, want_tophat))


# ── a stack the converter cut: page 2 holds acquisition plane 6 ────────────────────────────────────────────────

KEPT = [2, 4, 6, 8, 10]


@pytest.mark.parametrize("name", ["plane", "max", "best_focus"])
def test_remeasure_maps_acquisition_indices_to_the_pages_a_cut_member_holds(tmp_path, name):
    block, want_pages = {
        "plane": (_block("plane", plane_index=6, plane_indices=[6]), [2]),
        "max": (_block("max", range_index=[4, 8], plane_indices=[4, 6, 8]), [1, 2, 3]),
        "best_focus": (_block("best_focus"), [3]),
    }[name]
    in_dir, out_dir, nuclear, fluor, _schema = _make_run(tmp_path, block, record_focus=8, kept=KEPT)
    got = reads._corrected_frames(out_dir, in_dir, "A01", "1", "0")
    assert not isinstance(got, rc.RemeasureResult), got.refusal
    settings, nuc, nir_corr, fluor_tophat = got
    pick = lambda stack: np.max(stack[want_pages], axis=0).astype(np.float32)           # noqa: E731
    want_nir, want_tophat = rc.correct_frames(pick(nuclear), [pick(nuclear), pick(fluor)], settings, nuc)
    assert np.array_equal(nir_corr, want_nir), (name, float(nir_corr.sum()), float(want_nir.sum()))
    assert all(np.array_equal(g, w) for g, w in zip(fluor_tophat, want_tophat))


def test_remeasure_reads_a_whole_volume_run_as_stacks(tmp_path):
    """A volume run is no longer refused: its field is read whole, as ``(Z, Y, X)`` (the measurement itself is
    ``tests/test_zstack_tracking_review.py``'s)."""
    in_dir, out_dir, *_ = _make_run(tmp_path, _block("volume"))
    got = reads._corrected_frames(out_dir, in_dir, "A01", "1", "0")
    assert not isinstance(got, rc.RemeasureResult), got.refusal
    settings, _nuc, nir_corr, fluor_tophat = got
    assert settings.volume is not None and nir_corr.shape == (DEPTH, *SHAPE)
    assert all(f.shape == nir_corr.shape for f in fluor_tophat)


# ── the note on a cut dataset, a volume run and a stack from before Z handling ─────────────────────────────────


def _cut_ctx(tmp_path: Path, block: dict, name: str):
    tmp_path = tmp_path / name
    (tmp_path / "out").mkdir(parents=True)
    record = _z_record(z_planes=11, z_import="kept", z_plane_indices_kept=KEPT)
    write_record(tmp_path, record)
    ctx = _ctx({"z": block})
    ctx.state.dataset.data_dir = tmp_path / "out"
    ctx.state.dataset.acquisition_record = record      # Review reads the record it loaded, as a dataset load sets it
    return ctx


def test_the_note_reads_a_cut_dataset_against_the_planes_acquired(tmp_path):
    plane = _cut_ctx(tmp_path, {"handling": "plane", "plane_index": 6, "planes_total": 5, "plane_indices": [6]}, "a")
    assert z_note_compute.measured_z_note(plane, "A01", "1", "0", "GFP") == "As measured · plane 7 of 11"
    mx = _cut_ctx(tmp_path, {"handling": "max", "planes_total": 5, "plane_indices": KEPT}, "b")
    assert z_note_compute.measured_z_note(mx, "A01", "1", "0", "GFP") == "As measured · max of 5 of 11 planes"


@pytest.mark.parametrize("block", [{"handling": "volume", "planes_total": 5}, {"handling": "plane", "planes_total": 5}])
def test_the_note_is_empty_and_logged_once_for_a_block_that_draws_no_frame(block, caplog):
    frame_load._said.clear()
    ctx = _ctx({"z": block})
    with caplog.at_level("WARNING", logger=frame_load.logger.name):
        assert z_note_compute.measured_z_note(ctx, "A01", "1", "0", "GFP") == ""
        assert z_note_compute.measured_z_note(ctx, "A01", "1", "1", "GFP") == ""
    assert len([r for r in caplog.records if r.name == frame_load.logger.name]) == 1


def test_a_stack_dataset_from_before_z_handling_reads_plane_one_of_n(tmp_path, monkeypatch):
    from tests.test_zstack_decode_door import _plate

    monkeypatch.setattr(frame_load, "_depth_memo", None)
    ctx = _plate(tmp_path, 5)
    assert "z" not in ctx.state.dataset.pipeline_info
    assert z_note_compute.measured_z_note(ctx, "A01", "F001", "0h", "GFP") == "As measured · plane 1 of 5"


def test_a_dropped_share_does_not_break_the_note_of_a_dataset_with_no_z_block(monkeypatch):
    def down(ctx):
        raise OSError("the share dropped")

    monkeypatch.setattr(frame_load, "_depth_memo", None)
    monkeypatch.setattr(dataset_dims, "plane_options", down)
    assert z_note_compute.measured_z_note(_ctx({}), "A01", "1", "0", "GFP") == ""
