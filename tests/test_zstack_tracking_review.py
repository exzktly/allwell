"""K10: re-measuring on a whole-volume run is the run's own 3-D measurement, or is refused with the reason.

The fixture is a real archive of ``(Z, Y, X)`` members, a run of the real ``process_image_group`` with the volume
handling (the arguments ``process_microscopy.main`` would give it, the plan resolved by ``resolve_volume_plan``), and the
sidecar written the way a run writes it. Every re-measurement goes through ``_remeasure_reads.remeasure_field_frame``, the
reader the mask projector calls. The cells are 7 x 6 x 6 boxes through every plane of a 7-plane stack, one
of them touching the left edge, and the run keeps every second plane (``--z_step_every 2``), so the effective Z spacing is
twice the stored step and a measurement that uses the stored step, or measures one plane, comes out different.
"""
from __future__ import annotations

import io
import json
import logging
import math
import zipfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
pytest.importorskip("skimage")
tifffile = pytest.importorskip("tifffile")
# The re-measure reader belongs to the tracking feature: without its package this whole file skips itself.
reads = pytest.importorskip("review.features.tracking._remeasure_reads", reason="the Tracking feature is not in this build")

import process_microscopy as pm  # noqa: E402
from pipeline.cli_args import build_parser  # noqa: E402
from pipeline.zip_members import ZipMemberReader  # noqa: E402
from pipeline.input_layout import find_well_zips  # noqa: E402
from pipeline.zstack_record import plate_depth, plate_kept, run_z_spec, z_block_for_run  # noqa: E402
from pipeline.zstack_volume import block_arguments, resolve_volume_plan  # noqa: E402
from tests.test_zstack_input_probe import _z_record  # noqa: E402
from util.acquisition_record import write_record  # noqa: E402
from util.channel_roles import quantified_channel_tokens  # noqa: E402
from util.schema import parse_schema  # noqa: E402

DEPTH, SIDE = 7, 40
Z_STEP, PIXEL = 1.5, 0.5
#: cell id in a fresh label image -> (planes, row slice, column slice)
BOXES = {1: (range(DEPTH), slice(10, 16), slice(0, 6)),       # touches the left edge
         2: (range(DEPTH), slice(24, 30), slice(20, 26))}


def _tif(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    tifffile.imwrite(buf, arr, photometric="minisblack", metadata={"axes": "ZYX"})
    return buf.getvalue()


def _stacks() -> tuple[np.ndarray, np.ndarray]:
    nuc = np.zeros((DEPTH, SIDE, SIDE), np.uint16)
    gfp = np.zeros((DEPTH, SIDE, SIDE), np.uint16)
    for nid, (planes, rows, cols) in BOXES.items():
        for z in planes:
            nuc[z, rows, cols] = 800 + 10 * z
            gfp[z, rows, cols] = 1000 * nid + 100 * z
    return nuc, gfp


#: The acquisition indices a Subset-cut dataset kept: seven pages, three acquisition planes apart.
CUT_KEPT = [0, 3, 6, 9, 12, 15, 18]
CUT_STEP = 0.5          # the acquisition's Z step, in micrometres, which the cut dataset's record states


def _volume_run(tmp_path: Path, step_every: int = 2, *, cut: bool = False, entered_step: float | None = Z_STEP,
                background: str = "none", shape_features: str = "solidity"):
    """``(in_dir, out_dir, records, labels)``: the pipeline's own volume group and the label stack it wrote.

    *cut* makes the dataset a Subset that kept :data:`CUT_KEPT` (an acquisition record beside ``in/``, so the Z step between
    two pages is three times the acquisition's), with a background ramp under the cells and the run's ZSpec resolved as
    ``run_z_spec`` does (the record's kept planes applied); *entered_step* is the ``--z_step_um`` the run was given (``None``: left to the record's own)."""
    in_dir, out_dir, images = tmp_path / "in", tmp_path / "out", tmp_path / "images"
    for d in (in_dir, out_dir, images):
        d.mkdir()
    nuc, gfp = _stacks()
    if cut:
        ramp = (np.arange(SIDE)[None, None, :] * 5 + 200).astype(np.uint16)
        nuc, gfp = nuc + ramp, gfp + ramp
        write_record(tmp_path, _z_record(z_planes=19, z_import="kept", z_plane_indices_kept=CUT_KEPT, z_step_um=CUT_STEP))
    zip_path = in_dir / "A01.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("exp_DAPI_A01_1_0.tif", _tif(nuc))
        zf.writestr("exp_GFP_A01_1_0.tif", _tif(gfp))
        zf.writestr(".DS_Store", b"junk")
    args = build_parser().parse_args([
        "--input_dir", str(in_dir), "--output_dir", str(out_dir), "--nuclear_token", "DAPI", "--fluor_tokens", "GFP",
        "--segmentation_method", "classical_threshold", "--tophat_radius_nir", "30", "--tophat_radius_fluor", "30",
        "--shape_features", shape_features, "--z_handling", "volume", "--z_step_every", str(step_every),
        "--pixel_size_um", str(PIXEL), "--background", background,
        *(["--z_step_um", str(entered_step)] if entered_step is not None else [])])
    plan = resolve_volume_plan(args, in_dir, logging.getLogger("k10"))
    schema = parse_schema(args.filename_schema)
    tokens = quantified_channel_tokens(args.fluor_tokens, nuclear_token="DAPI", segmentation_method=args.segmentation_method,
                                       cytoplasm_token=args.cytoplasm_token)
    n = len(tokens)
    pm.write_pipeline_info(
        out_dir, input_dir=in_dir, filename_schema=args.filename_schema, filename_sep=args.filename_sep,
        nuclear_token="DAPI", fluor_tokens=["GFP"], smfish_tokens=[], segmentation_method=args.segmentation_method,
        cytoplasm_token="", min_nucleus_area_px=args.min_nucleus_area_px, shape_features=list(args.shape_features),
        execution_options=vars(args))
    info = json.loads((out_dir / "pipeline_info.json").read_text())
    # The block the run writes: the plate's own depth and kept pages, read from the archive (process_microscopy's merge_z_block call).
    z_opts, z_extra = block_arguments(args, plan, in_dir)
    well_zips = find_well_zips(in_dir)
    info["z"] = z_block_for_run(z_opts, planes_total=plate_depth(well_zips), plane_kept=plate_kept(well_zips, in_dir), **z_extra)
    (out_dir / "pipeline_info.json").write_text(json.dumps(info))
    with ZipMemberReader(zip_path) as reader:
        groups, _ = pm.find_image_groups_in_zip(zip_path, "DAPI", tokens, Path("A01"), schema=schema, sep=args.filename_sep)
        (nuclear, fluor), = groups
        records, _quality = pm.process_image_group(
            nuclear, fluor, output_dir=images, open_image=reader.open, nuclear_token="DAPI", fluor_tokens=tokens,
            phase_token="", tophat_nir=not args.no_tophat_nir, tophat_radius_nir=30, tophat_fluor=[True] * n,
            tophat_radius_fluor=[30] * n, fft_small_nir=0, fft_small_fluor=[0] * n, mesh_ratio=args.mesh_ratio,
            mesh_sigma=args.mesh_sigma, save_tophat_images=True, schema=schema, sep=args.filename_sep, smfish_tokens=[],
            segmentation_method=args.segmentation_method, cytoplasm_token="", min_nucleus_area_px=args.min_nucleus_area_px,
            shape_features=list(args.shape_features), flatfield_mode="none", flatfield_models={}, background_method=background,
            background_models={}, measure_focus=not args.no_focus_metric,
            z_spec=run_z_spec(args, in_dir, pytest.fail), volume_plan=plan)
    labels = tifffile.imread(next(images.glob("*DAPI*_labels*.tif")))
    return in_dir, out_dir, records, labels


def _same(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return True
    return a == b


@pytest.mark.parametrize("step_every", [1, 2])
def test_a_volume_cell_re_measures_to_the_row_the_pipeline_wrote(tmp_path, step_every):
    """Every column, exact: the volume, the Z centroid and extent, the border flags, the footprint shape and the intensities."""
    in_dir, out_dir, records, labels = _volume_run(tmp_path, step_every)
    assert labels.ndim == 3 and len(records) == len(BOXES)
    wanted = [r["nucleus_id"] for r in records]
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels, wanted)
    assert not result.refused, result.refusal
    assert result.not_in_image == () and [r["nucleus_id"] for r in result.rows] == wanted == sorted(BOXES)
    for got, want in zip(result.rows, records, strict=True):
        want = {k: (math.nan if v is None else v) for k, v in want.items()}
        assert list(got) == list(want)
        for column in want:
            assert _same(got[column], want[column]), (column, got[column], want[column])
    assert "volume_um3" in result.rows[0] and "centroid_z_um" in result.rows[0]
    # Which id the edge cell has depends on where its seed falls in the raster order of the volume (the last plane, for a
    # column whose edge voxels are the highest), so read it from the labels rather than assuming it is 1.
    edge = int(labels[DEPTH // 2, 12, 0])
    assert edge in BOXES and {r["nucleus_id"]: r["qc_touches_border"] for r in result.rows} == {edge: 1, 3 - edge: 0}


def test_an_edited_volume_cell_is_measured_in_3d_on_the_effective_spacing(tmp_path):
    """A cell the editor shaped: its numbers are the ones derived by hand for the edited mask (voxels x the effective voxel
    size, the Z centroid on the stack's own axis), not the 2-D numbers of one plane."""
    in_dir, out_dir, records, labels = _volume_run(tmp_path, 2)
    edited = labels.copy()
    kept = np.unique(np.nonzero(labels == 2)[0])                      # the planes the run measured the cell on
    assert len(kept) == 4
    edited[kept[-1]][edited[kept[-1]] == 2] = 0                       # cut off its last measured plane
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", edited, [2])
    assert not result.refused, result.refusal
    row = result.rows[0]
    # The cell is a 6 x 6 box, and the classical segmenter's mask is the box grown by Li's low threshold on the smoothed image: 80
    # pixels a plane (it was the 36 of the box under Otsu), so 3 planes of 80 are what the edited mask holds, counted from the mask.
    assert [int((edited[z] == 2).sum()) for z in range(len(edited)) if (edited[z] == 2).any()] == [80, 80, 80]
    voxels = 3 * 80
    assert row["volume_um3"] == pytest.approx(voxels * PIXEL * PIXEL * (2 * Z_STEP))      # effective spacing, not 1.5
    assert row["z_extent_planes"] == 3
    # measured planes 0, 1, 2 are stored pages 0, 2, 4: the mean index is page 2, 2 x 1.5 um
    assert row["centroid_z_um"] == pytest.approx(2 * Z_STEP)
    assert row["area_px"] == 80 and row["volume_um3"] != records[1]["volume_um3"]


def test_a_single_plane_label_image_is_refused_on_a_volume_run(tmp_path):
    """Never a 2-D number for a 3-D cell: a flat label image gets the reason, not a measurement on one plane."""
    in_dir, out_dir, _records, labels = _volume_run(tmp_path, 2)
    flat = labels.max(axis=0)
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", flat, [1, 2])
    assert result.refused and result.rows == ()
    assert result.refusal == (f"this run measured the whole volume, so a cell is re-measured from its mask on every plane, "
                              f"but the label image is {flat.shape}, a single plane")


def test_remeasure_under_max_reads_the_projection(tmp_path):
    """A 2-D max run of a stack: the cell's intensity is the projection's, not plane 0's (which is dark there)."""
    from tests.test_tracking_zstack import RECORDED_FOCUS, SHAPE, _block, _make_run, _stack

    in_dir, out_dir, nuclear, fluor, _schema = _make_run(tmp_path, _block("max", range_index=[1, 3], plane_indices=[1, 2, 3]),
                                                         record_focus=RECORDED_FOCUS)
    labels = np.zeros(SHAPE, np.int32)
    labels[25:35, 25:35] = 1
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels, [1])
    assert not result.refused, result.refusal
    projection = np.max(_stack(2)[1:4], axis=0).astype(np.float32)
    plane0 = _stack(2)[0].astype(np.float32)
    assert float(projection[25:35, 25:35].sum()) != float(plane0[25:35, 25:35].sum())
    from review.features.tracking import remeasure_compute as rc
    settings, nuc, nir_corr, fluor_tophat = reads._corrected_frames(out_dir, in_dir, "A01", "1", "0")
    want_nir, want_fluor = rc.correct_frames(np.max(nuclear[1:4], axis=0).astype(np.float32),
                                             [np.max(nuclear[1:4], axis=0).astype(np.float32), projection], settings, nuc)
    assert np.array_equal(nir_corr, want_nir)
    assert result.rows[0]["gfp_total_intensity"] == pytest.approx(float(want_fluor[1][labels == 1].sum()))


@pytest.mark.parametrize("entered_step, acquisition_step", [(0.8, CUT_STEP), (None, CUT_STEP)],
                         ids=["step entered, unlike the record's: the record's is used", "step from the record"])
def test_a_cut_volume_with_a_background_re_measures_to_the_row_the_pipeline_wrote(tmp_path, entered_step, acquisition_step):
    """A Subset-cut dataset (the record keeps pages 0, 3, ..., 18), a stride of two, a ramp under the cells and the sliding-disk
    background: the correction, the acquisition record and the kept planes all have to be the run's for every column to match,
    and the pipeline's rows are the ones in this archive's own run, not rows this test computed."""
    in_dir, out_dir, records, labels = _volume_run(tmp_path, 2, cut=True, entered_step=entered_step,
                                                   background="sliding_disk", shape_features="eccentricity")
    assert labels.ndim == 3 and len(records) >= len(BOXES)           # the ramp may add an object of its own
    wanted = [r["nucleus_id"] for r in records]
    assert {1, 2} <= set(wanted)
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels, wanted)
    assert not result.refused, result.refusal
    assert [r["nucleus_id"] for r in result.rows] == wanted
    # The measured pages 0, 2, 4, 6 are two pages apart: the Z spacing is twice the record's stored step, whatever
    # was entered (the record always wins), so the volume follows from that step and from nothing else.
    for got in result.rows:
        if got["nucleus_id"] in BOXES:
            assert got["volume_um3"] == pytest.approx(int((labels == got["nucleus_id"]).sum()) * PIXEL * PIXEL * 2 * acquisition_step)
    for got, want in zip(result.rows, records, strict=True):
        want = {k: (math.nan if v is None else v) for k, v in want.items()}
        assert list(got) == list(want) and "shape_eccentricity" in want
        for column in want:
            assert _same(got[column], want[column]), (column, got[column], want[column])


def test_a_seeded_volume_run_still_measures_focus(tmp_path):
    """The seeded-watershed focus shortfall is a 2-D run's (focus read at seed nuclei the run does not store); a volume run's
    focus is read over the cell labels, so a seeded volume run re-measures it, and the same sidecar on a 2-D run does not."""
    in_dir, out_dir, records, labels = _volume_run(tmp_path, 2)
    path = out_dir / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["execution_options"]["segmentation_method"] = "stardist_seeded_watershed_cell"
    path.write_text(json.dumps(info))
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels, [r["nucleus_id"] for r in records])
    assert not result.refused, result.refusal
    assert result.shortfalls == {}
    assert [r["nucleus_id"] for r in result.rows] == [r["nucleus_id"] for r in records] == sorted(BOXES)
    for got, want in zip(result.rows, records, strict=True):
        assert _same(got["qc_edge_focus"], want["qc_edge_focus"]) and not math.isnan(got["qc_edge_focus"])
    flat = json.loads(path.read_text())
    flat["z"], flat["execution_options"]["z_handling"] = {"handling": "plane", "planes_total": DEPTH}, "plane"
    from review.features.tracking import remeasure_compute as rc
    settings = rc.settings_from_pipeline_info(flat)
    assert (settings.measure_focus, settings.focus_shortfall) == (False, rc.NO_FOCUS_SEEDS)


def test_the_volume_is_planned_at_the_plates_depth_not_the_fields(tmp_path):
    """The run planned once at the plate's depth (its block's ``planes_total``); a field of another depth must not change
    the plan: two pages and a stride of two is one measured page, which has no spacing, so the field's own depth would leave
    the Z numbers of every cell undefined."""
    _in_dir, out_dir, _records, _labels = _volume_run(tmp_path, 2)
    info = reads.read_pipeline_info(out_dir)
    assert reads._plate_depth(info) == DEPTH
    from review.features.tracking import remeasure_compute as rc
    plan = rc.volume_measure(info, None, reads._plate_depth(info), [0, 2, 4, 6]).plan
    assert plan.scale.z_um == pytest.approx(2 * Z_STEP)
    assert rc.volume_measure(info, None, 2, [0]).plan.scale.z_um is None      # what the field's own depth would give
    assert reads._plate_depth({"z": {"handling": "volume"}}) is None


def test_a_block_without_a_depth_plans_as_the_run_would(tmp_path, monkeypatch):
    """The run's ``plan_volume(depth=None)`` falls back to the record's held depth; the reader must hand it ``None`` too, not
    the field's own depth: the argument itself is what is read, since the two plan the same numbers on this archive."""
    from review.features.tracking import remeasure_compute as rc

    in_dir, out_dir, records, labels = _volume_run(tmp_path, 2, cut=True, entered_step=None, background="sliding_disk")
    path = out_dir / "pipeline_info.json"
    info = json.loads(path.read_text())
    assert info["z"]["planes_total"] == DEPTH        # the block as the run writes it: the member's depth, not the 19 acquired
    del info["z"]["planes_total"]
    path.write_text(json.dumps(info))
    seen = []
    real = rc.plan_volume
    monkeypatch.setattr(rc, "plan_volume", lambda args, record, *, depth=None: seen.append(depth) or real(args, record, depth=depth))
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels, [r["nucleus_id"] for r in records])
    assert not result.refused, result.refusal
    assert seen == [None]


def test_the_reader_plans_a_field_at_the_plates_depth(tmp_path, monkeypatch):
    """The call the reader makes, not the helper behind it: a plate whose block records 9 planes (this field holds 7) is planned
    at 9, as the run planned it, and the field is still measured."""
    from review.features.tracking import remeasure_compute as rc

    in_dir, out_dir, records, labels = _volume_run(tmp_path, 2)
    path = out_dir / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["z"]["planes_total"] = 9
    path.write_text(json.dumps(info))
    depths = []
    real = rc.volume_measure
    monkeypatch.setattr(rc, "volume_measure", lambda info, record, depth, indices: depths.append(depth) or real(info, record, depth, indices))
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels, [r["nucleus_id"] for r in records])
    assert not result.refused, result.refusal
    assert depths == [9]
