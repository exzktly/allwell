"""Re-measuring an edited cell gives the pipeline's own numbers (tracker row M1).

The key test builds a tiny synthetic plate, runs the real ``process_image_group`` over it (classical segmentation, so no
deep-learning model is needed) with the arguments ``process_microscopy.main`` would pass for a parsed command line, writes the sidecar the
way a run writes it, and then re-measures the cells of the pipeline's own label image through the reader a dataset
folder gives. Every cell must come back as the row the pipeline wrote, every column, exact, because the pipeline's
rows are the only ground truth a re-measurement has. The fixture is a real archive and a real sidecar; nothing the
re-measurement reads is stubbed.
"""
from __future__ import annotations

import json
import math
import zipfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
pytest.importorskip("skimage")
pytest.importorskip("tifffile")

import tifffile  # noqa: E402

import process_microscopy as pm  # noqa: E402
from pipeline.cli_args import build_parser  # noqa: E402
from util.channel_roles import quantified_channel_tokens  # noqa: E402
from pipeline.field_quality import FOCUS_COLUMN  # noqa: E402
from pipeline.zip_members import ZipMemberReader  # noqa: E402
from review.features.tracking import _remeasure_reads as reads  # noqa: E402
from review.features.tracking import remeasure_compute as rc  # noqa: E402
from tests.fixtures.synthetic_pipeline import write_synthetic_channels  # noqa: E402
from util.schema import parse_schema  # noqa: E402

CENTRES = [(40, 40), (40, 120), (110, 70), (110, 150)]


def _argv(in_dir: Path, out_dir: Path, *extra: str) -> list[str]:
    return ["--input_dir", str(in_dir), "--output_dir", str(out_dir), "--nuclear_token", "DAPI",
            "--fluor_tokens", "GFP", "--segmentation_method", "classical_threshold",
            "--shape_features", "eccentricity", "solidity", "perimeter",
            "--tophat_radius_nir", "30", "--tophat_radius_fluor", "30", *extra]


def _make_plate(tmp_path: Path, *extra: str, in_dir_name: str = "in"):
    in_dir, out_dir = tmp_path / in_dir_name, tmp_path / "out"
    scratch = tmp_path / "scratch"
    in_dir.mkdir(), out_dir.mkdir(), scratch.mkdir()
    members = {}
    for tp in ("0", "1"):
        written = write_synthetic_channels(scratch, {"DAPI": "nuclear", "GFP": "fluor"}, well="A01", fov="1",
                                           timepoint=tp, shape=(160, 200), centers=CENTRES)
        members.update({p.name: p for p in written.values()})
    # a second timepoint that differs, so a frame read from the wrong timepoint cannot agree by coincidence
    gfp1 = scratch / "exp_GFP_A01_1_1.tif"
    image = tifffile.imread(gfp1).astype(np.float32)
    tifffile.imwrite(gfp1, image * 1.5 + 7.0)
    zip_path = in_dir / "A01.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, path in sorted(members.items()):
            zf.write(path, name)
        zf.writestr(".DS_Store", b"junk")             # real archives carry this (CLAUDE.md 7.1 #4)
        zf.writestr("__MACOSX/._exp_DAPI_A01_1_0.tif", b"junk")
    args = build_parser().parse_args(_argv(in_dir, out_dir, *extra))
    schema = parse_schema(args.filename_schema)
    tokens = quantified_channel_tokens(args.fluor_tokens, nuclear_token=args.nuclear_token,
                                          segmentation_method=args.segmentation_method,
                                          cytoplasm_token=args.cytoplasm_token)
    n = len(tokens)
    kwargs = dict(
        nuclear_token=args.nuclear_token, fluor_tokens=tokens, phase_token="", tophat_nir=not args.no_tophat_nir,
        tophat_radius_nir=args.tophat_radius_nir, tophat_fluor=[not args.no_tophat_fluor] * n,
        tophat_radius_fluor=[args.tophat_radius_fluor] * n, fft_small_nir=args.fft_small_nir,
        fft_small_fluor=[args.fft_small_fluor] * n, mesh_ratio=args.mesh_ratio, mesh_sigma=args.mesh_sigma,
        save_tophat_images=False, schema=schema, sep=args.filename_sep, smfish_tokens=args.smfish_tokens,
        segmentation_method=args.segmentation_method, cytoplasm_token=args.cytoplasm_token,
        min_nucleus_area_px=args.min_nucleus_area_px, shape_features=list(args.shape_features or []),
        flatfield_mode=args.flatfield, flatfield_models={}, background_method=args.background,
        background_models={}, qc_remove_debris=False, measure_focus=not args.no_focus_metric)
    pm.write_pipeline_info(
        out_dir, input_dir=in_dir, filename_schema=args.filename_schema, filename_sep=args.filename_sep,
        nuclear_token=args.nuclear_token, fluor_tokens=list(args.fluor_tokens), smfish_tokens=[],
        segmentation_method=args.segmentation_method, cytoplasm_token="", min_nucleus_area_px=args.min_nucleus_area_px,
        shape_features=list(args.shape_features or []), execution_options=vars(args))
    rows: dict[str, list[dict]] = {}
    labels: dict[str, np.ndarray] = {}
    with ZipMemberReader(zip_path) as reader:
        groups, _ = pm.find_image_groups_in_zip(zip_path, args.nuclear_token, tokens, Path("A01"), schema=schema,
                                                sep=args.filename_sep)
        for nuc, fluor in groups:
            tp = pm.parse_filename(nuc, schema=schema, sep=args.filename_sep)["timepoint"]
            image_dir = tmp_path / f"images_{tp}"
            image_dir.mkdir()
            records, _quality = pm.process_image_group(
                nuc, fluor, output_dir=image_dir, open_image=reader.open, **{**kwargs, "save_tophat_images": True})
            rows[tp] = records
            labels[tp] = tifffile.imread(next(image_dir.glob("*_labels*.tif")))
    return in_dir, out_dir, rows, labels


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return _make_plate(tmp_path_factory.mktemp("remeasure_plate"))


def _same(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return True
    return a == b


def _normalised(record: dict) -> dict:
    return {k: (math.nan if v is None else v) for k, v in record.items()}


def test_the_fixture_has_cells_to_measure(plate):
    _in, _out, rows, labels = plate
    assert len(rows["0"]) == len(CENTRES) == len(np.unique(labels["0"])) - 1
    assert "shape_perimeter" in rows["0"][0] and FOCUS_COLUMN in rows["0"][0]


@pytest.mark.parametrize("tp", ["0", "1"])
def test_a_cell_re_measures_to_the_row_the_pipeline_wrote(plate, tp):
    """An ``add`` whose polygon is exactly an existing cell's mask: every pipeline column, exact."""
    in_dir, out_dir, rows, labels = plate
    wanted = [r["nucleus_id"] for r in rows[tp]]
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", tp, labels[tp], wanted)
    assert not result.refused, result.refusal
    assert result.shortfalls == {} and result.not_in_image == ()
    assert [r["nucleus_id"] for r in result.rows] == wanted
    for got, want in zip(result.rows, rows[tp]):
        want = _normalised(want)
        assert list(got) == list(want), "the same columns, in the pipeline's order"
        for column in want:
            assert _same(got[column], want[column]), (column, got[column], want[column])


def test_a_polygon_covering_one_cell_gives_that_cells_row(plate):
    """Only the asked label comes back, and the other cells in the image do not disturb its numbers."""
    in_dir, out_dir, rows, labels = plate
    target = rows["0"][2]["nucleus_id"]
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels["0"], [target])
    assert [r["nucleus_id"] for r in result.rows] == [target]
    assert all(_same(result.rows[0][k], v) for k, v in _normalised(rows["0"][2]).items())


def test_the_second_timepoint_is_read_from_its_own_frame(plate):
    """The two timepoints differ in their GFP pixels, so a frame taken from the wrong timepoint would not agree."""
    in_dir, out_dir, rows, labels = plate
    first = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels["0"], [1]).rows[0]
    second = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "1", labels["1"], [1]).rows[0]
    assert first["gfp_mean_intensity"] != second["gfp_mean_intensity"]
    assert second["gfp_mean_intensity"] == _normalised(rows["1"][0])["gfp_mean_intensity"]


def test_a_different_shape_re_measures_to_different_numbers(plate):
    """A reshaped cell's measurement follows its pixels: the same label, half its mask, is a smaller cell."""
    in_dir, out_dir, rows, labels = plate
    reshaped = labels["0"].copy()
    ys, xs = np.nonzero(reshaped == 1)
    reshaped[ys[ys > ys.mean()], xs[ys > ys.mean()]] = 0
    row = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", reshaped, [1]).rows[0]
    assert row["area_px"] == int((reshaped == 1).sum()) < rows["0"][0]["area_px"]


def test_a_wanted_label_the_image_lacks_has_no_row(plate):
    in_dir, out_dir, _rows, labels = plate
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels["0"], [1, 99])
    assert [r["nucleus_id"] for r in result.rows] == [1] and result.not_in_image == (99,)


def test_the_well_label_may_be_spelled_unpadded(plate):
    in_dir, out_dir, _rows, labels = plate
    assert not reads.remeasure_field_frame(out_dir, in_dir, "a1", "1", "0", labels["0"], [1]).refused


# --- refusals: each a named reason, never a number -------------------------------------------------------------------

def test_without_the_raw_frames_it_refuses_and_says_so(plate, tmp_path):
    _in, out_dir, _rows, labels = plate
    gone = reads.remeasure_field_frame(out_dir, tmp_path / "no_in_folder", "A01", "1", "0", labels["0"], [1])
    assert gone.refused and gone.rows == () and "in/A01.zip" in gone.refusal
    assert "in/A01.zip" in reads.refusal_for(out_dir, None, "A01")
    absent_well = reads.remeasure_field_frame(out_dir, plate[0], "B02", "1", "0", labels["0"], [1])
    assert absent_well.refused and "B02" in absent_well.refusal


def test_a_field_the_archive_lacks_is_refused(plate):
    in_dir, out_dir, _rows, labels = plate
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "7", "0", labels["0"], [1])
    assert result.refused and "field 7" in result.refusal


def test_a_label_image_of_another_size_is_refused(plate):
    in_dir, out_dir, _rows, _labels = plate
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", np.zeros((8, 8), np.int32), [1])
    assert result.refused and "not the same field" in result.refusal


def _info(plate_out: Path) -> dict:
    return json.loads((plate_out / "pipeline_info.json").read_text())


@pytest.mark.parametrize("edit, fragment", [
    (lambda i: i.pop("execution_options"), "execution_options"),
    (lambda i: i["execution_options"].pop("tophat_radius_fluor"), "tophat_radius_fluor"),
    # a blank radius (None) does not say what the run corrected with, whichever channel's radius it is
    (lambda i: i["execution_options"].update(tophat_radius_fluor=None), "lacks tophat_radius_fluor"),
    (lambda i: i["execution_options"].update(tophat_radius_nir=None), "lacks tophat_radius_nir"),
    (lambda i: i["execution_options"].update(flatfield="empty_well"), "blank wells"),
    (lambda i: i["execution_options"].update(background="empty_well"), "blank wells"),
    (lambda i: i["execution_options"].update(flatfield="basic"), "blank wells"),
    (lambda i: i["execution_options"].update(nanowell_format="100um"), "nanowell"),
])
def test_a_setting_that_cannot_be_recovered_refuses_with_its_name(plate, edit, fragment):
    info = _info(plate[1])
    edit(info)
    with pytest.raises(rc.RemeasureRefused) as raised:
        rc.settings_from_pipeline_info(info)
    assert fragment in raised.value.reason


def test_no_sidecar_refuses(tmp_path):
    result = reads.remeasure_field_frame(tmp_path, tmp_path, "A01", "1", "0", np.zeros((4, 4), np.int32), [1])
    assert result.refused and "pipeline_info.json" in result.refusal


# --- the focus column: absent when the run measured none, NaN with a reason when it cannot be produced -------------

def test_a_run_that_measured_no_focus_has_no_focus_column(tmp_path):
    in_dir, out_dir, rows, labels = _make_plate(tmp_path, "--no_focus_metric")
    result = reads.remeasure_field_frame(out_dir, in_dir, "A01", "1", "0", labels["0"], [1])
    assert FOCUS_COLUMN not in result.rows[0] and FOCUS_COLUMN not in rows["0"][0] and result.shortfalls == {}
    assert list(result.rows[0]) == list(_normalised(rows["0"][0]))


def test_focus_is_nan_with_a_reason_when_the_run_s_seeds_are_not_stored(plate):
    info = _info(plate[1])
    info["execution_options"]["segmentation_method"] = rc.SEEDED_WATERSHED
    settings = rc.settings_from_pipeline_info(info)
    assert not settings.measure_focus and settings.focus_shortfall == rc.NO_FOCUS_SEEDS
    in_dir, out_dir, rows, labels = plate
    nir = np.ones(labels["0"].shape, np.float32)
    result = rc.remeasure(labels["0"], [1], nir_corr=nir, fluor_tophat=[nir], nuclear_path=Path("exp_DAPI_A01_1_0.tif"),
                          settings=settings)
    assert math.isnan(result.rows[0][FOCUS_COLUMN]) and result.shortfalls == {FOCUS_COLUMN: rc.NO_FOCUS_SEEDS}


def test_a_sidecar_that_does_not_say_whether_focus_was_measured_is_not_guessed(plate):
    info = _info(plate[1])
    del info["execution_options"]["no_focus_metric"]
    settings = rc.settings_from_pipeline_info(info)
    assert settings.focus_shortfall == rc.NO_FOCUS_RECORD


def test_a_value_the_pipeline_leaves_out_is_nan_not_zero():
    labels = np.zeros((40, 40), np.int32)
    labels[5, 5] = 1                                  # one pixel: no perimeter, so no circularity
    labels[15:30, 15:30] = 2
    nir = np.full(labels.shape, 100.0, np.float32)
    info = {"execution_options": dict(
        flatfield="none", background="none", no_tophat_nir=True, no_tophat_fluor=True, tophat_radius_nir=10,
        tophat_radius_fluor=10, fft_small_nir=0, fft_small_fluor=0, mesh_ratio=3.0, mesh_sigma=3.0,
        shape_features=["circularity"], no_focus_metric=False, nuclear_token="DAPI"),
        "fluor_tokens": ["DAPI", "GFP"], "schema": "experiment:channel:well:fov:timepoint", "separator": "_"}
    settings = rc.settings_from_pipeline_info(info)
    result = rc.remeasure(labels, [1, 2], nir_corr=nir, fluor_tophat=[nir, nir], nuclear_path=Path("e_DAPI_A01_1_0.tif"),
                          settings=settings)
    one_pixel = result.rows[0]
    assert math.isnan(one_pixel["shape_circularity"])
    assert not result.rows[1]["shape_circularity"] != result.rows[1]["shape_circularity"]
