"""The shared whole-volume path: plan, load, correct, segment, link, quantify.

The caller-sequence test runs ``process_microscopy.main`` over a plate whose cells are three and five planes deep, with the
classical segmenter (no model to load), so the groups reach ``process_image_group`` the way a run's do.
"""
from __future__ import annotations

import io
import json
import logging
import tracemalloc
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import tifffile

import process_microscopy as pm
from pipeline import zstack_volume
from pipeline.completeness import health
from pipeline.cli_args import build_parser, z_options_from_args
from pipeline.parallelism import volume_worker_cap
from pipeline.zstack import ZSpec
from pipeline.zstack_volume import (
    BUILT_3D, VOLUME_PEAK_FACTOR, VolumePlan, VolumeScale, load_volume, plan_volume, resolve_volume_plan)
from tests._pipeline_plate import run_main
from util.acquisition_record import new_record, new_timepoint, write_record
from util.settings_digest import settings_digest

SIZE = 64


def _record(step: float | None = 0.5, pixel: float | None = 0.65, planes: int = 11, kept=None) -> dict:
    record = new_record()
    tp = new_timepoint()
    tp.update(z_step_um=step, z_planes=planes, z_import="kept", z_plane_indices_kept=kept,
              pixel_size_um={"x": pixel, "y": pixel})
    record["timepoints"]["0h"] = tp
    record["tiles"].append({"well": "C01", "field": "F001", "timepoint": "0h", "mosaic_xy_px": None, "stage_xy_um": None,
                            "source_file": None})
    return record


def _args(**kw) -> SimpleNamespace:
    base = dict(segmentation_method="classical_threshold", z_handling="volume", z_plane_index=None, z_range_index=None,
                z_step_every=None, z_volume_method=None, z_step_um=None, pixel_size_um=None)
    return SimpleNamespace(**{**base, **kw})


def _parsed(*flags):
    refusals: list[str] = []

    def refuse(message):
        refusals.append(message)
        raise ValueError(message)

    args = build_parser().parse_args(["--input_dir", "a", "--output_dir", "b", *flags])
    try:
        z_options_from_args(args, refuse)
    except ValueError:
        return refusals[0]
    return args


# ── the plan ─────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_effective_z_step_multiplies_the_run_stride():
    plan = plan_volume(_args(z_step_every=2), _record(step=0.5), depth=11)
    assert plan.scale.z_um == 1.0
    assert plan_volume(_args(), _record(step=0.5), depth=11).scale.z_um == 0.5
    assert plan_volume(_args(z_step_every=3, z_range_index="2:8"), _record(step=0.5), depth=11).scale.z_um == 1.5


def test_the_effective_step_is_none_when_the_kept_planes_are_not_evenly_spaced():
    # A converter kept planes 0, 1 and 4: no one spacing describes the file, whatever step is entered.
    plan = plan_volume(_args(z_step_um=0.5, z_volume_method="3d"), _record(step=None, kept=[0, 1, 4], planes=5), depth=3)
    assert plan.scale.z_um is None


def test_an_unevenly_cut_stack_has_no_z_step_for_the_centroid():
    # Pages 0, 1, 2 hold acquisition planes 0, 1, 4: page x 0.5 would put the last at 1.0 um when it is at 2.0 um.
    plan = plan_volume(_args(z_step_um=0.5), _record(step=None, kept=[0, 1, 4], planes=5), depth=3)
    assert (plan.scale.z_um, plan.z_step_um) == (None, None)
    even = plan_volume(_args(z_step_um=0.5), _record(step=None, kept=[0, 2, 4], planes=5), depth=3)
    assert (even.scale.z_um, even.z_step_um) == (0.5, 0.5)


def test_the_scale_carries_the_pixel_size_and_the_anisotropy():
    scale = plan_volume(_args(z_step_every=2), _record(step=0.5, pixel=0.25), depth=11).scale
    assert scale == VolumeScale(z_um=1.0, y_um=0.25, x_um=0.25) and scale.anisotropy == 4.0
    assert VolumeScale(1.0, None, None).anisotropy is None and VolumeScale(None, 0.5, 0.5).anisotropy is None


def test_missing_z_step_falls_back_and_records_it(monkeypatch):
    monkeypatch.setattr(zstack_volume, "BUILT_3D", frozenset({"classical_threshold"}))
    plan = plan_volume(_args(z_volume_method="3d"), _record(step=None), depth=11)
    assert plan.volume_method == "linked"
    assert plan.fallbacks == ({"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"},)
    plan = plan_volume(_args(z_volume_method="3d"), _record(pixel=None), depth=11)
    assert plan.fallbacks == ({"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no pixel size"},)
    plan = plan_volume(_args(z_volume_method="3d"), _record(), depth=11)
    assert (plan.volume_method, plan.fallbacks) == ("3d", ()), "a run with both scales keeps the 3-D method it asked for"
    assert plan_volume(_args(z_volume_method="3d", z_step_um=0.4, pixel_size_um=0.5), None, depth=11).volume_method == "3d"


def test_a_known_z_step_with_no_depth_falls_back_naming_the_depth_not_the_step(monkeypatch):
    """The step is stated (0.5 µm) but neither a depth nor a record that holds one is: the measured planes cannot be named, so the
    fallback says the depth, never "no Z step". A Z range the depth cannot hold says the range."""
    monkeypatch.setattr(zstack_volume, "BUILT_3D", frozenset({"classical_threshold"}))
    no_depth = _record(step=0.5, planes=None)
    plan = plan_volume(_args(z_volume_method="3d"), no_depth, depth=None)
    assert plan.fallbacks == ({"option": "volume_method", "asked": "3d", "used": "linked",
                               "reason": "the stack depth could not be read"},)
    assert zstack_volume.fallback_sentence(plan.fallbacks[0], "classical_threshold") == (
        "volume_method: 3d asked, linked used (the stack depth could not be read).")
    assert plan_volume(_args(z_volume_method="3d"), no_depth, depth=5).fallbacks == ()
    refused = plan_volume(_args(z_volume_method="3d", z_range_index="20:30"), _record(step=0.5), depth=11)
    assert refused.fallbacks[0]["reason"] == "the Z range does not fit the stack"


def _nanowell_args(**kw) -> SimpleNamespace:
    return _args(**{"segmentation_method": "cellpose", "nanowell_format": "100um", "nanowell_pixel_size_um": None, **kw})


def test_a_nanowell_volume_run_takes_the_pixel_size_its_tiles_are_placed_with():
    """A described grid with no record (``--nanowell_pixel_size_um`` 0.325, a typed Z step) has a pixel size: 3-D, not a fall back
    for "no pixel size". With a record, the record's 0.5 is the size, and a typed ``--pixel_size_um`` 0.65 is not used but said."""
    loose = plan_volume(_nanowell_args(z_step_um=1.0, nanowell_pixel_size_um=0.325, z_volume_method="3d"), None, depth=5)
    assert (loose.volume_method, loose.fallbacks, loose.scale) == ("3d", (), VolumeScale(1.0, 0.325, 0.325))
    plan = plan_volume(_nanowell_args(pixel_size_um=0.65, nanowell_pixel_size_um=0.325), _record(step=1.0, pixel=0.5), depth=11)
    assert plan.scale == VolumeScale(1.0, 0.5, 0.5)
    assert plan.fallbacks == ({"option": "pixel_size_um", "asked": 0.65, "used": 0.5,
                               "reason": zstack_volume.NANOWELL_PIXEL_SIZE},)
    assert zstack_volume.fallback_sentence(plan.fallbacks[0], "cellpose") == (
        "The nanowell run measures at its tiles' pixel size, 0.5 µm, not the 0.65 µm entered as the pixel size: its areas, "
        "volumes and 3-D segmentation all use the one size.")
    same = plan_volume(_nanowell_args(pixel_size_um=0.5), _record(step=1.0, pixel=0.5), depth=11)
    assert same.fallbacks == (), "a typed size equal to the one used is not a disagreement"
    # Any other run keeps the typed size, as before.
    assert plan_volume(_args(pixel_size_um=0.65), _record(step=1.0, pixel=0.5), depth=11).scale.x_um == 0.65


def test_resolving_a_nanowell_plan_writes_the_size_it_measures_at_onto_the_arguments(tmp_path):
    write_record(tmp_path, _record(step=1.0, pixel=0.5))      # the record lives in the dataset's own `in` folder
    args = _nanowell_args(pixel_size_um=0.65)
    plan, sentences = zstack_volume.resolve_volume_plan_with_notes(args, tmp_path / "in")
    assert args.pixel_size_um == 0.5 == plan.scale.x_um
    assert any("not the 0.65 µm entered" in sentence for sentence in sentences)


def test_at_pixel_size_sets_the_xy_scale_and_the_anisotropy_it_gives():
    plan = zstack_volume.VolumePlan("3d", None, VolumeScale(2.0, 0.65, 0.65), z_index_um=1.0)
    moved = zstack_volume.at_pixel_size(plan, 0.5)
    assert moved.scale == VolumeScale(2.0, 0.5, 0.5) and moved.scale.anisotropy == 4.0 and moved.z_index_um == 1.0
    assert zstack_volume.at_pixel_size(plan, 0.65) is plan and zstack_volume.at_pixel_size(plan, None) is plan
    unscaled = zstack_volume.VolumePlan("linked", None, VolumeScale(2.0, None, None))
    assert zstack_volume.at_pixel_size(unscaled, 0.5) is unscaled, "a run measuring in voxels names its columns so for every row"


def test_an_engine_with_no_3d_path_is_planned_as_linked_and_says_nothing():
    for engine in ("stardist_nuclei",):
        plan = plan_volume(_args(segmentation_method=engine), None, depth=11)
        assert (plan.volume_method, plan.fallbacks, plan.smfish_filter_z) == ("linked", (), None), "no smFISH channel, no filter"
    assert "stardist_nuclei" not in BUILT_3D


def test_asking_3d_of_an_engine_without_it_is_refused():
    assert _parsed("--z_handling", "volume", "--z_volume_method", "3d") == (
        "--z_volume_method 3d is not available for --segmentation_method stardist_nuclei yet: "
        "its planes are segmented one by one and linked (--z_volume_method linked).")
    assert _parsed("--z_handling", "volume", "--z_volume_method", "3d", "--segmentation_method",
                   "classical_threshold").z_volume_method == "3d"
    assert _parsed("--z_handling", "volume", "--z_volume_method", "linked").z_volume_method == "linked"


def test_the_volume_flags_need_a_volume_run_and_a_length():
    # --pixel_size_um is a fact about the images, not a volume's alone: it also scales robust_mesh's default radius and the classical
    # segmenter's seed spacing, so it is accepted for any run (and any background method); the volume flags are not.
    want = "--z_volume_method and --z_step_um need --z_handling volume."
    for flag, value in (("--z_volume_method", "linked"), ("--z_step_um", "0.5")):
        assert _parsed(flag, value) == want
        assert _parsed("--z_handling", "max", flag, value) == want
    for extra in ((), ("--background", "sliding_disk"), ("--z_handling", "max")):
        parsed = _parsed("--pixel_size_um", "0.5", *extra)
        assert not isinstance(parsed, str), f"--pixel_size_um {extra} was refused: {parsed}"
        assert parsed.pixel_size_um == 0.5
    assert _parsed("--pixel_size_um", "0") == "--pixel_size_um must be a number of micrometres greater than zero."
    assert _parsed("--z_handling", "volume", "--z_step_um", "0") == "--z_step_um must be a number of micrometres greater than zero."
    assert _parsed("--z_handling", "volume", "--pixel_size_um", "-1").startswith("--pixel_size_um must be")
    args = _parsed("--z_handling", "volume", "--z_step_um", "0.4", "--pixel_size_um", "0.65")
    assert (args.z_step_um, args.pixel_size_um) == (0.4, 0.65)


def test_two_d_digest_is_unchanged_by_the_new_keys():
    base = {"segmentation_method": "stardist_nuclei", "nuclear_token": "DAPI", "z_handling": "max"}
    unset = {**base, "z_volume_method": None, "z_step_um": None, "pixel_size_um": None}
    assert settings_digest(unset) == settings_digest(base)
    volume = {**base, "z_handling": "volume"}
    assert settings_digest({**volume, "z_volume_method": "linked"}) != settings_digest(volume)
    assert settings_digest({**volume, "z_step_um": 0.5}) != settings_digest({**volume, "z_step_um": 0.6})
    assert settings_digest({**volume, "pixel_size_um": 0.5}) != settings_digest({**volume, "pixel_size_um": 0.6})


# ── loading ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def _write(path: Path, stack: np.ndarray) -> Path:
    tifffile.imwrite(str(path), stack, photometric="minisblack")
    return path


def test_load_volume_keeps_the_planes_the_spec_considers_and_reads_the_largest_saturation(tmp_path):
    stack = np.stack([np.full((20, 20), 100 * (k + 1), dtype=np.uint16) for k in range(6)])
    stack[3, :10, :10] = 65535                       # a quarter of plane 3 is clipped; the others are not
    nuc = _write(tmp_path / "exp_DAPI_C01_F001_0h.tif", stack)
    gfp = _write(tmp_path / "exp_GFP_C01_F001_0h.tif", stack // 2)
    nir, fluor, acquisition, ceilings = load_volume(nuc, [gfp], ["GFP"], None, ZSpec("volume", range_index=(1, 5), step_every=2))
    assert nir.shape == fluor[0].shape == (3, 20, 20) and nir.dtype == np.float32
    assert [float(p[15, 15]) for p in nir] == [200.0, 400.0, 600.0], "the planes are 1, 3 and 5 of the range 1:5 every 2nd"
    assert float(fluor[0][1, 15, 15]) == 200.0
    assert acquisition["sat_frac"] == 0.25, "the largest per-plane fraction, not their mean (0.25 / 3)"
    assert acquisition["z_planes"] == 6 and ceilings == [65535.0, 65535.0]


def test_ragged_channel_stack_is_refused_naming_the_member(tmp_path):
    nuc = _write(tmp_path / "exp_DAPI_C01_F001_0h.tif", np.zeros((5, 16, 16), np.uint16))
    gfp = _write(tmp_path / "exp_GFP_C01_F001_0h.tif", np.zeros((3, 16, 16), np.uint16))
    with pytest.raises(ValueError) as refused:
        load_volume(nuc, [gfp], ["GFP"], None, ZSpec("volume"))
    assert str(refused.value) == ("exp_GFP_C01_F001_0h.tif holds 3 plane(s) and the nuclear channel "
                                  "(exp_DAPI_C01_F001_0h.tif) holds 5: a whole-volume run needs every channel to hold "
                                  "the same planes.")


# ── workers sized by memory ──────────────────────────────────────────────────────────────────────────────────────────


def test_volume_worker_cap_divides_available_memory(monkeypatch):
    monkeypatch.setattr(zstack_volume, "VOLUME_PEAK_FACTOR", {"linked": 4.0, "classical_3d": 8.0})
    assert volume_worker_cap(100, available=10_000) == 15          # 10,000 x 0.6 share / (100 x 4) = 15
    assert volume_worker_cap(100, available=10_000, peak_key="classical_3d") == 7     # 6,000 / (100 x 8)
    assert volume_worker_cap(100, available=1_000) == 1            # one well always runs
    assert volume_worker_cap(100, available=2_000) == 3            # 1,200 / 400
    monkeypatch.setattr("pipeline.nanowell_parallel.memory_available", lambda: None)
    assert volume_worker_cap(100) is None


# ── the run, through process_image_group ─────────────────────────────────────────────────────────────────────────────


def _disc(cy, cx, radius):
    yy, xx = np.mgrid[:SIZE, :SIZE]
    return (yy - cy) ** 2 + (xx - cx) ** 2 < radius ** 2


#: Cell A (a 3-deep nucleus) sits on planes 1-3 and cell B (5-deep) on planes 0-4. Plane k of GFP holds ``1000 * (k + 1)``
#: inside a cell, so a total taken from one plane, or from a projection, is a different number from the sum.
CELLS = {"A": (_disc(16, 16, 6), (1, 2, 3)), "B": (_disc(46, 46, 7), (0, 1, 2, 3, 4))}


def _cell_stacks() -> tuple[np.ndarray, np.ndarray]:
    nuc = np.zeros((5, SIZE, SIZE), np.uint16)
    gfp = np.zeros((5, SIZE, SIZE), np.uint16)
    for mask, planes in CELLS.values():
        for k in planes:
            nuc[k][mask] = 500
            gfp[k][mask] = 1000 * (k + 1)
    return nuc, gfp


def _plate(tmp_path: Path, record: dict | None = None) -> Path:
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    nuc, gfp = _cell_stacks()
    with zipfile.ZipFile(plate / "in" / "C01.zip", "w") as zf:
        for token, stack in (("DAPI", nuc), ("GFP", gfp)):
            buf = io.BytesIO()
            tifffile.imwrite(buf, stack, photometric="minisblack")
            zf.writestr(f"exp_{token}_C01_F001_0h.tif", buf.getvalue())
    if record is not None:
        write_record(plate, record)       # the record lives in the dataset's own `in` folder
    return plate


_RUN = ("--segmentation_method", "classical_threshold", "--z_handling", "volume", "--no_tophat_nir", "--no_tophat_fluor")


def _measurements(plate: Path) -> pd.DataFrame:
    path = plate / "out" / "measurements_C01.csv.gz"
    errors = sorted((plate / "out" / "errors").glob("*.txt")) if (plate / "out" / "errors").is_dir() else []
    assert path.exists(), f"the volume well wrote no measurements; its field errors: {[e.read_text()[-200:] for e in errors]}"
    return pd.read_csv(path).sort_values("nucleus_id").reset_index(drop=True)


def test_volume_group_runs_load_correct_segment_link_quantify_through_process_image_group(tmp_path, monkeypatch):
    plate = _plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=_RUN) == 0
    rows = _measurements(plate)
    assert len(rows) == 2, "one row per 3-D cell, not one per plane of each"
    a, b = CELLS["A"], CELLS["B"]
    want = {"A": sum(1000 * (k + 1) * int(a[0].sum()) for k in a[1]), "B": sum(1000 * (k + 1) * int(b[0].sum()) for k in b[1])}
    # B appears on plane 0, so it is met first and is object 1; A first appears on plane 1 and is object 2.
    assert rows["nucleus_id"].tolist() == [1, 2]
    assert rows["gfp_total_intensity"].tolist() == [float(want["B"]), float(want["A"])]
    assert rows["gfp_max_intensity"].tolist() == [5000.0, 4000.0]
    assert rows["gfp_min_intensity"].tolist() == [1000.0, 2000.0]
    assert rows["gfp_mean_intensity"].tolist() == [want["B"] / (int(b[0].sum()) * 5), want["A"] / (int(a[0].sum()) * 3)]
    assert rows["dapi_total_intensity"].tolist() == [500.0 * int(b[0].sum()) * 5, 500.0 * int(a[0].sum()) * 3]


def test_the_z_step_and_pixel_size_reach_the_volume_and_the_z_centroid_through_main(tmp_path, monkeypatch):
    """Every second page of a 5-page stack is measured (pages 0, 2, 4), the stored step is 0.5 um and the pixel 0.65 um: the
    volume is read at the effective 1.0 um, and the Z centroid on the stored axis at 0.5 um (cell B is centred on page 2, so
    1.0 um; read at the effective step it would be 2.0 um)."""
    plate = _plate(tmp_path)
    flags = (*_RUN, "--z_step_every", "2", "--z_step_um", "0.5", "--pixel_size_um", "0.65")
    assert run_main(monkeypatch, plate, extra=flags) == 0
    rows = _measurements(plate)
    a, b = CELLS["A"][0], CELLS["B"][0]      # B is object 1 (met on plane 0); the disc of A is on page 2 only and B's on 0, 2 and 4
    assert rows["nucleus_id"].tolist() == [1, 2]
    # The classical segmenter smooths by 0.6 um (1 pixel here) in each axis before it thresholds, so a mask is not equal to its
    # disc: the volume is a whole number of voxels of 0.65 x 0.65 x 1.0 um, and a mask reaches a ring or two past the disc.
    voxels = rows["volume_um3"] / (0.65 * 0.65 * 1.0)
    assert voxels.tolist() == pytest.approx(voxels.round().tolist(), abs=1e-6)
    # Measured: B is 201 pixels on each of its 3 measured planes (603; its disc is 145). A's disc is on one plane, but the Z
    # smoothing carries its signal onto the planes either side, so its mask spans all 3 measured planes: 109, 145 and 109 pixels
    # on pages 0, 2 and 4 (363; its disc is 109 pixels). Li's threshold on the smoothed signal is low, which is why the masks are
    # wider than the discs (435 and 101 under Otsu, whose threshold lay at half the disc's height, and which kept A to its plane).
    assert voxels.round().tolist() == [603, 363]
    extent = "z_extent_um" if "z_extent_um" in rows else "z_extent_planes"
    assert rows[extent].tolist() == ([3.0, 3.0] if extent == "z_extent_um" else [3, 3]), "A spans all 3 measured planes, as B does"
    assert rows["centroid_z_um"].tolist() == [1.0, 1.0]


def test_volume_rows_carry_every_always_on_column(tmp_path, monkeypatch):
    """Through ``process_microscopy.main`` (the caller's sequence), with no record: the voxel count and the Z position in
    planes stand in for the micrometre columns, and both forms are never present together."""
    plate = _plate(tmp_path)
    assert run_main(monkeypatch, plate, extra=_RUN) == 0
    rows = _measurements(plate)
    intensity = {f"{tok}_{kind}_intensity" for tok in ("dapi", "gfp") for kind in ("total", "mean", "max", "min", "std")}
    assert set(rows.columns) == {
        "filename", "experiment", "channel", "well", "fov", "timepoint", "timepoint_hours", "nucleus_id", "area_px", *intensity,
        "shape_centroid_row", "shape_centroid_col", "shape_circularity", "shape_solidity",
        "volume_vox", "centroid_z_index", "z_extent_planes", "qc_region_area", "qc_touches_border", "qc_touches_z_end",
        "qc_edge_focus"}
    a, b = CELLS["A"], CELLS["B"]
    # B (object 1) fills planes 0-4, A (object 2) planes 1-3; both discs are fully inside the field.
    assert rows["volume_vox"].tolist() == [int(b[0].sum()) * 5, int(a[0].sum()) * 3]
    assert rows["area_px"].tolist() == [int(b[0].sum()), int(a[0].sum())]
    assert rows["z_extent_planes"].tolist() == [5, 3]
    assert rows["centroid_z_index"].tolist() == [2.0, 2.0]
    assert rows["qc_touches_z_end"].tolist() == [1, 0], "B reaches the first and last plane; A does not"
    assert rows["qc_touches_border"].tolist() == [0, 0]
    assert rows["qc_region_area"].notna().all()


def test_the_records_z_step_wins_over_an_entered_one_and_the_run_says_so(tmp_path, monkeypatch, caplog):
    plate = _plate(tmp_path, _record(step=0.4, pixel=0.65, planes=5))
    with caplog.at_level(logging.INFO):
        assert run_main(monkeypatch, plate, extra=(*_RUN, "--z_step_um", "0.5")) == 0
    sentences = [r.getMessage() for r in caplog.records]
    assert "Z step 0.5 µm entered; the acquisition record says 0.4 µm, which is used." in sentences
    assert not [m for m in sentences if "images are not written" in m], "a volume run writes its images now"
    z = json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())["z"]
    assert (z["z_step_um"], z["pixel_size_um"], z["volume_method"], z["smfish_filter_z"], z["outputs"]) == (
        0.4, 0.65, "3d", None, "stacks")      # the record's 0.4, not the 0.5 typed


def test_the_record_scale_is_what_the_run_uses_when_nothing_is_entered_and_nothing_is_said(tmp_path, monkeypatch, caplog):
    plate = _plate(tmp_path, _record(step=0.4, pixel=0.65, planes=5))
    with caplog.at_level(logging.INFO):
        assert run_main(monkeypatch, plate, extra=_RUN) == 0
    assert not [r for r in caplog.records if "entered" in r.getMessage()]
    z = json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())["z"]
    assert (z["z_step_um"], z["pixel_size_um"]) == (0.4, 0.65)


def test_the_scale_the_record_states_is_in_the_settings_digest_before_the_first_well(tmp_path, monkeypatch):
    """Two plates alike except for the Z step their records state, and no flag typed: the key each well is computed under
    differs, so the scale was read from the record before the digest was made (a key made first would be one key)."""
    keys, real = [], pm.process_well_zip_task

    def spy(*args, **kwargs):
        keys.append(args[11])                      # settings_key, the twelfth positional argument
        return real(*args, **kwargs)

    monkeypatch.setattr(pm, "process_well_zip_task", spy)
    for step in (0.4, 0.5):
        run = tmp_path / str(step)
        run.mkdir()
        assert run_main(monkeypatch, _plate(run, _record(step=step, pixel=0.65, planes=5)), extra=_RUN) == 0
    assert len(keys) == 2 and all(keys) and keys[0] != keys[1]


_SEEDED_RUN = ("--segmentation_method", "stardist_seeded_watershed_cell", "--cytoplasm_token", "GFP", "--z_handling", "volume",
               "--no_tophat_nir", "--no_tophat_fluor")


@pytest.mark.parametrize("record, key, run, groups", [
    (None, "linked", _RUN, 3.5),
    (_record(step=0.4, pixel=0.65, planes=5), "classical_3d_h_maxima", _RUN, 3.5),
    # the same memory is 3.5 groups of the factor the run's own seed rule names: a spacing run is sized on 24, not on 40
    (_record(step=0.4, pixel=0.65, planes=5), "classical_3d_spacing", (*_RUN, "--classical_seeds", "spacing"), 3.5),
    # 3.99 groups of the seeded factor is 3 wells; the same memory is 4.3 groups of the classical 3-D factor (24), so a
    # seeded run sized on the classical engine's factor would read "8 to 4" and not "8 to 3".
    (_record(step=0.4, pixel=0.65, planes=5), "seeded_3d", _SEEDED_RUN, 3.99),
])
def test_main_logs_the_worker_reduction_sentence(tmp_path, monkeypatch, caplog, record, key, run, groups):
    """No record: no scale, so the run is planned as plane linking and sized on its factor; with a record it is the 3-D
    watershed, sized on its own larger one (the same memory would fit three wells of the one and one of the other). The
    seeded watershed's run is sized on its own factor again, so the engine named on the command line reaches the sizing
    (StarDist stood in for by a threshold-and-label of each plane, as the seeded tests do)."""
    if key == "seeded_3d":
        from scipy import ndimage as ndi
        import pipeline.stardist as stardist
        stand_in = lambda plane: ndi.label(plane > 2000)[0].astype(np.int32)  # noqa: E731
        monkeypatch.setattr(stardist, "_segment_stardist_nuclei", stand_in)
        monkeypatch.setattr(pm, "_segment_stardist_nuclei", stand_in)
    plate = _plate(tmp_path, record)
    group = 5 * SIZE * SIZE * 2 * 2          # five planes of 64 x 64 uint16 in each of DAPI and GFP
    available = int(groups * group * VOLUME_PEAK_FACTOR[key] / 0.6)
    monkeypatch.setattr("pipeline.parallelism._cpu_count", lambda: 16)
    monkeypatch.setattr("pipeline.nanowell_parallel.memory_available", lambda *a, **k: available)
    with caplog.at_level(logging.INFO):
        assert run_main(monkeypatch, plate, extra=(*run, "--workers", "8")) == 0
    assert "Wells in parallel reduced from 8 to 3 to fit memory." in [r.getMessage() for r in caplog.records]


def test_main_says_when_memory_cannot_be_read_and_keeps_the_workers(tmp_path, monkeypatch, caplog):
    plate = _plate(tmp_path)
    monkeypatch.setattr("pipeline.nanowell_parallel.memory_available", lambda *a, **k: None)
    with caplog.at_level(logging.INFO):
        assert run_main(monkeypatch, plate, extra=_RUN) == 0
    messages = [r.getMessage() for r in caplog.records]
    assert "Memory could not be read; the number of wells in parallel is unchanged." in messages
    assert not [m for m in messages if m.startswith("Wells in parallel reduced")]


def test_the_volume_plan_is_left_alone_for_every_other_handling(tmp_path):
    args = _args(z_handling="max")
    assert resolve_volume_plan(args, tmp_path, logging.getLogger("t")) is None
    assert args.z_volume_method is None
    assert zstack_volume.fit_volume_workers(None, {}, [], 5, 2, logging.getLogger("t"), segmentation_method="") == 5


def test_the_group_size_that_could_not_be_read_is_not_called_unreadable_memory():
    assert zstack_volume.fit_workers(5, None) == (5, "The size of a field group could not be read from its image headers; "
                                                  "the number of wells in parallel is unchanged.")


# ── a finished volume well is not a degraded one ─────────────────────────────────────────────────────────────────────


def _run_real(monkeypatch, plate, *extra, serial_pool=True):
    """The run as a user's is: the real per-group function with no overlay image added, and the end-of-run steps on."""
    return run_main(monkeypatch, plate, extra=(*_RUN, *extra), stand_in_overlay=False, real_checks=True,
                    serial_pool=serial_pool)


def _run_check(plate: Path) -> dict:
    return json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())["run_check"]


def test_a_volume_run_writes_an_archive_and_its_well_reads_as_complete(tmp_path, monkeypatch, caplog):
    plate = _plate(tmp_path, _record(planes=5))
    with caplog.at_level(logging.INFO):
        assert _run_real(monkeypatch, plate) == 0
    assert [p.name for p in (plate / "out").glob("*_out.zip")] == ["C01_out.zip"], "a volume run writes the well's archive"
    check = _run_check(plate)
    assert check["wells"]["C01"]["health"] == "complete"
    assert (check["totals"]["wells"], check["totals"]["complete"]) == (1, 1)
    messages = [r.getMessage() for r in caplog.records]
    for false in ("0 image(s)", "No image files found", "could not be estimated", "No wells", "no image archive written"):
        assert not [m for m in messages if false in m], f"a correct run said {false!r}"
    assert not [m for m in messages if "Auto-threshold skipped" in m], "a volume run's thresholds are sampled, not skipped"
    assert json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())["z"]["outputs"] == "stacks"


def test_a_second_identical_volume_run_skips_every_well(tmp_path, monkeypatch, caplog):
    plate = _plate(tmp_path, _record(planes=5))
    assert _run_real(monkeypatch, plate) == 0
    csv = plate / "out" / "measurements_C01.csv.gz"
    before = csv.stat().st_mtime_ns
    with caplog.at_level(logging.INFO):
        assert _run_real(monkeypatch, plate, serial_pool=False) == 0
    assert csv.stat().st_mtime_ns == before, "the well was measured again"
    assert "Zip mode complete. 1 skipped." in [r.getMessage() for r in caplog.records]
    assert _run_check(plate)["wells"]["C01"]["health"] == "complete"


def test_an_unchanged_volume_plate_is_not_refused_by_incremental(tmp_path, monkeypatch):
    """The key the incremental refusal takes is the one the wells are written under: the scale the record states is in
    it before either is made, so the second run (same record, same flags) is the same settings."""
    plate = _plate(tmp_path, _record(step=0.4, pixel=0.65, planes=5))
    assert _run_real(monkeypatch, plate) == 0
    assert _run_real(monkeypatch, plate, "--incremental") == 0       # a refusal is SystemExit(2), returned by run_main


def test_the_sidecar_records_the_resolved_scale_in_the_execution_options(tmp_path, monkeypatch):
    plate = _plate(tmp_path, _record(step=0.4, pixel=0.65, planes=5))
    assert _run_real(monkeypatch, plate) == 0
    options = json.loads((plate / "out" / pm.PIPELINE_INFO_FILENAME).read_text())["execution_options"]
    assert (options["z_volume_method"], options["z_step_um"], options["pixel_size_um"]) == ("3d", 0.4, 0.65)


def test_validate_reads_a_volume_well_with_its_archive_as_complete(tmp_path, monkeypatch):
    from datasets.validate import validate_compute as vc

    plate = _plate(tmp_path, _record(planes=5))
    assert _run_real(monkeypatch, plate) == 0
    paths = vc.resolve_dataset(plate, label="dataset")
    info = vc._read_sidecar(paths)
    schema = vc.load_schema(info)
    cands, _prefixes, _findings = vc._classify_csvs(paths)
    reports, _findings, _members = vc._scan_wells(
        paths, schema_fields=list(schema.fields), sep=schema.sep, fov_field_present=schema.has_fov, csv_candidates=cands)
    assert [(r.well, r.has_out_zip, vc.well_health(r)) for r in reports] == [("C01", True, "complete")]


def _sidecar(folder: Path, outputs) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / pm.PIPELINE_INFO_FILENAME).write_text(json.dumps({"z": {"handling": "volume", "outputs": outputs}}))


def test_the_output_folders_own_sidecar_wins_over_the_dataset_roots(tmp_path):
    """A later 2-D run in ``out`` beside an earlier volume run's sidecar at the dataset root: the folder's own says its images
    are not stacks, so Review's Auto-threshold may read them, and an output folder with no sidecar of its own takes the
    root's."""
    from pipeline.zstack_record import outputs_are_stacks

    _sidecar(tmp_path, "stacks")
    _sidecar(tmp_path / "out", None)
    assert outputs_are_stacks(tmp_path / "out") is False
    assert outputs_are_stacks(tmp_path) is True
    (tmp_path / "out" / pm.PIPELINE_INFO_FILENAME).unlink()
    assert outputs_are_stacks(tmp_path / "out") is True, "with no sidecar of its own the parent's is used"


def test_health_counts_a_well_without_an_archive_as_csv_only():
    kw = dict(missing=(), csv_state="ok", has_in_container=True, has_out_zip=False, has_out_folder=False)
    assert health(**kw) == "csv_only"


def _field_of_cells(depth: int, size: int) -> np.ndarray:
    """A stack of faint noise holding 40 bright balls of 8 um radius (planes 0.5 um apart, pixels 0.65 um): the foreground is
    a few hundred objects as in a real field, and not the half of the voxels that a stack of white noise would make foreground
    (which no nuclear image is, and which the 3-D watershed would then split at every voxel)."""
    rng = np.random.default_rng(0)
    stack = rng.random((depth, size, size)).astype(np.float32) * 300
    z = np.arange(depth, dtype=np.float32)[:, None, None]
    for cz, cy, cx in zip(rng.uniform(3, depth - 3, 40), rng.uniform(15, size - 15, 40), rng.uniform(15, size - 15, 40)):
        y0, x0 = int(cy) - 14, int(cx) - 14
        y = np.arange(y0, y0 + 28, dtype=np.float32)[None, :, None]
        x = np.arange(x0, x0 + 28, dtype=np.float32)[None, None, :]
        stack[:, y0:y0 + 28, x0:x0 + 28][((z - cz) * 0.5) ** 2 + ((y - cy) * 0.65) ** 2 + ((x - cx) * 0.65) ** 2 <= 64] += 3500
    return stack.astype(np.uint16)


@pytest.mark.parametrize("method, tokens", [("linked", ["GFP", "RFP", "CY5"]), ("classical_3d_h_maxima", ["GFP"]), ("classical_3d_spacing", ["GFP"]), ("seeded_3d", ["GFP"]), ("seeded_linked", ["GFP"])])
def test_the_peak_factor_covers_a_measured_group(tmp_path, monkeypatch, method, tokens):
    """The constants are measurements: the peak Python-side memory of one volume group over the bytes of its input stacks,
    here for 11 planes at 256 x 256 (the 1024 x 1024 figures they were set from are in the constants' comment). The 3-D
    watershed's own memory is a fixed number of bytes per voxel, so it is measured on the smallest group a run quantifies, a
    nuclear and one fluorescence channel, where it is the largest share."""
    size, depth = 256, 11
    stack = _field_of_cells(depth, size)
    seeded = method.startswith("seeded")
    key = "linked" if method == "seeded_linked" else method      # the seeded watershed's linked path is held to plane linking's factor
    if seeded:      # no StarDist here: its nuclei are the bright balls, found plane by plane
        from scipy import ndimage as ndi
        import pipeline.stardist as stardist
        monkeypatch.setattr(stardist, "_segment_stardist_nuclei", lambda plane: ndi.label(plane > 2000)[0].astype(np.int32))
    nuc = _write(tmp_path / "exp_DAPI_C01_F001_0h.tif", stack)
    others = [_write(tmp_path / f"exp_{t}_C01_F001_0h.tif", stack) for t in tokens]
    group = depth * size * size * 2 * (1 + len(tokens))
    tracemalloc.start()
    try:
        pm.process_image_group(
            nuc, others, tokens, tmp_path, "DAPI", True, 50, [True] * len(tokens), [50] * len(tokens),
            schema=["experiment", "channel", "well", "fov", "timepoint"], sep="_",
            segmentation_method="stardist_seeded_watershed_cell" if seeded else "classical_threshold",
            cytoplasm_token="GFP" if seeded else "", z_spec=ZSpec("volume"), background_method="sliding_disk",
            classical_seeds="spacing" if key == "classical_3d_spacing" else None,
            volume_plan=VolumePlan("linked" if key == "linked" else "3d", "per_plane", VolumeScale(0.5, 0.65, 0.65)))
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak / group <= VOLUME_PEAK_FACTOR[key], f"one group peaked at {peak / group:.1f} times its input stacks"
    assert peak / group >= VOLUME_PEAK_FACTOR[key] / 4, "the constant is no longer near the measurement; re-measure it"


# ── corrections are per plane with 2-D fields ───────────────────────────────────────────────────────


def _correct_gaussian(nuclear: np.ndarray, fluor: np.ndarray):
    """``correct_volume`` over the orchestrator's real corrector with a Gaussian flat-field and no background step."""
    from pipeline.zstack_volume import correct_volume

    return correct_volume(
        pm._correct_image_group, nuclear, [fluor], plan=None, nuclear_path=Path("exp_DAPI_C01_F001_0h.tif"),
        nuclear_token="DAPI", fluor_tokens=["GFP"], tophat_nir=False, tophat_radius_nir=15, tophat_fluor=[False],
        tophat_radius_fluor=[15], fft_small_nir=0, fft_small_fluor=None, flatfield_mode="gaussian", flatfield_models=None,
        background_method="none", background_models=None, smfish_tokens=[], mesh_ratio=3.0, mesh_sigma=3.0, schema=None,
        sep="_")


def test_gaussian_flatfield_is_one_field_for_every_plane():
    # Plane k's illumination leans a different way (a ramp across X on planes 0 and 2, down Y on plane 1, level on 3 and 4),
    # so a field estimated from one plane is not the field estimated from another, and a scalar change of brightness would
    # not tell the two ways apart (the field is normalised to mean 1).
    ramp = np.linspace(0.5, 1.5, SIZE, dtype=np.float32)
    shapes = [ramp[None, :], ramp[:, None], ramp[None, :], np.ones((1, 1), np.float32), np.ones((1, 1), np.float32)]
    stack = np.stack([np.broadcast_to(1000.0 * (k + 1) * s, (SIZE, SIZE)) for k, s in enumerate(shapes)]).astype(np.float32)
    from pipeline.flatfield import estimate_gaussian_flatfield

    corrected = _correct_gaussian(stack, stack)[1][0]
    field = estimate_gaussian_flatfield(stack.mean(axis=0))
    ratios = stack / corrected                       # the divisor each plane was given
    for k in range(len(stack)):
        assert np.allclose(ratios[k], field, rtol=1e-5), f"plane {k} was divided by a field of its own"
    own = [estimate_gaussian_flatfield(plane) for plane in stack]
    assert not np.allclose(own[0], own[1]) and not np.allclose(own[0], own[3]), "the fixture must make per-plane fields differ"


def test_blank_frames_are_reduced_by_the_mean_of_the_measured_planes(tmp_path):
    from tests.test_zstack_reduce_run import _blank, _blank_input

    # Plane k of the blank holds 100 * (k + 1) everywhere; a bright last plane lies outside the range 1:3.
    blank = np.stack([np.full((SIZE, SIZE), 100.0 * (k + 1), np.float32) for k in range(5)])
    blank[4] = 90000.0
    folder = _blank_input(tmp_path, gfp=blank)
    got = _blank(folder, ZSpec(handling="volume", range_index=(1, 3)))["gfp"]
    assert np.array_equal(got, np.full((SIZE, SIZE), 300.0, np.float32)), "the mean of 200, 300 and 400 (planes 2 to 4), not of the bright plane 5"
    every = _blank(folder, ZSpec(handling="volume"))["gfp"]
    assert float(every[0, 0]) == pytest.approx((100 + 200 + 300 + 400 + 90000) / 5)
    stride = _blank(folder, ZSpec(handling="volume", step_every=2))["gfp"]
    assert float(stride[0, 0]) == pytest.approx((100 + 300 + 90000) / 3)


def test_the_shared_2d_reader_refuses_volume_and_only_the_blank_loader_converts_it(tmp_path):
    from pipeline.io import load_2d_reduced
    from tests.test_zstack_reduce_run import _write

    path = _write(tmp_path / "s.tif", np.stack([np.full((SIZE, SIZE), 10.0 * (k + 1), np.float32) for k in range(3)]))
    with pytest.raises(ValueError, match="no single 2-D frame"):
        load_2d_reduced(path, ZSpec(handling="volume"))
    from pipeline.empty_well import _load_image_source

    assert float(_load_image_source(path, ZSpec(handling="volume"))[0, 0]) == pytest.approx(20.0)


def test_a_missing_z_step_is_told_in_the_words_of_what_the_engine_then_does():
    from types import SimpleNamespace

    from pipeline.zstack_volume import fallback_sentence, plan_volume

    for engine, sentence in (("cellpose_labelfree", "Cellpose in 3-D needs the Z step, so each plane was segmented and stitched "
                                                    "into 3-D cells."),
                             ("classical_threshold", "The 3-D watershed needs the Z step, so each plane was segmented and the "
                                                     "planes linked into 3-D cells.")):
        args = SimpleNamespace(z_handling="volume", segmentation_method=engine, z_volume_method="3d", z_step_um=None,
                               pixel_size_um=0.5, z_range_index=None, z_step_every=1, smfish_tokens=None)
        (fallback,) = plan_volume(args, None, depth=5).fallbacks
        assert fallback == {"option": "volume_method", "asked": "3d", "used": "linked", "reason": "no Z step"}   # record unchanged
        assert fallback_sentence(fallback, engine) == sentence
    other = {"option": "smfish_filter_z", "asked": "3d", "used": "per_plane", "reason": "no Z step"}
    assert fallback_sentence(other, "cellpose") == "smfish_filter_z: 3d asked, per_plane used (no Z step)."
