"""Frames handed to segmentation in a combined empty-well run are flat-fielded, and the saved images are not touched.

The seeded watershed reads its cytoplasm frame, and Cellpose its nuclei channel, from the frames
``_correct_image_group`` returns beside the corrected images. The plates here are unevenly lit, so whether those frames
are flat-fielded changes the outlines, and each timepoint has its own field.
"""

from __future__ import annotations

import io
import itertools
import json
import logging
import subprocess
import sys
import threading
import types
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

import process_microscopy as pm
from pipeline import correction_shortfall, stardist
from pipeline.background import combined_empty_well_correct
from pipeline.empty_well import _empty_well_tp_key
from pipeline.field_quality_record import block_of, summarize
from pipeline.fov_checkpoint import _checkpoint_paths, _load_fov_checkpoint
from pipeline.zstack import ZSpec
from pipeline.zstack_volume import VolumePlan, VolumeScale
from services import remote_fetch
from services.remote_config import RemoteHost
from services.remote_run_state import _RemoteRun
from services.remote_runner import LocalInputMode

_CENTRES = tuple(itertools.product((22, 64, 106), repeat=2))
_YY, _XX = np.mgrid[:128, :128]
#: A left-to-right illumination steep enough that the cells on the dim side are outlined differently uncorrected. The
#: second timepoint's runs the other way, so a field looked up for the wrong timepoint is told apart from the right one.
_RAMPS = {"0h": 0.4 + 1.2 * _XX / 127, "4h": 1.6 - 1.2 * _XX / 127}
_SCHEMA = ["experiment", "channel", "well", "fov", "timepoint"]
_KEY = correction_shortfall.FLATFIELDED_INPUT_KEY


@pytest.fixture(autouse=True)
def _unwarned(monkeypatch):
    monkeypatch.setattr(correction_shortfall, "_warned", set())


def _disks(radius):
    mask = np.zeros(_YY.shape, bool)
    for cy, cx in _CENTRES:
        mask |= (_YY - cy) ** 2 + (_XX - cx) ** 2 < radius * radius
    return mask


def _frame(radius, peak, tp="0h", seed=0):
    noise = np.random.default_rng(seed).normal(0, 5, _YY.shape)
    return ((300 + noise + peak * _disks(radius)) * _RAMPS[tp]).astype(np.float32)


def _nuclei():
    labels = np.zeros(_YY.shape, np.int32)
    for number, (cy, cx) in enumerate(_CENTRES, start=1):
        labels[(_YY - cy) ** 2 + (_XX - cx) ** 2 < 36] = number
    return labels


def _per_timepoint(token_fields):
    return {token: {_empty_well_tp_key(tp): field(tp).astype(np.float32) for tp in _RAMPS}
            for token, field in token_fields.items()}


def _flat(tp):
    return (_RAMPS[tp] / _RAMPS[tp].mean()).astype(np.float32)


_FLATFIELDS = _per_timepoint({"dapi": _flat, "gfp": _flat})
_BACKGROUNDS = _per_timepoint({token: lambda tp: 300 * _RAMPS[tp] for token in ("dapi", "gfp")})


def _path(fov="F001", tp="0h", channel="DAPI"):
    return Path(f"exp_{channel}_A01_{fov}_{tp}.tif")


def _correct(dapi, gfp, *, background_method="empty_well", tp="0h", fov="F001", flatfields=_FLATFIELDS, **more):
    return pm._correct_image_group(
        dapi.copy(), [gfp.copy()], nuclear_path=_path(fov, tp), nuclear_token="DAPI", fluor_tokens=["GFP"],
        tophat_nir=True, tophat_radius_nir=20, tophat_fluor=[True], tophat_radius_fluor=[30], fft_small_nir=0,
        fft_small_fluor=None, flatfield_mode="empty_well", flatfield_models=flatfields,
        background_method=background_method, background_models=_BACKGROUNDS, smfish_tokens=[], mesh_ratio=3.0,
        mesh_sigma=3.0, schema=_SCHEMA, sep="_", **more)


@pytest.mark.parametrize("fov, tp", itertools.product(("F001", "F002"), ("0h", "4h")))
def test_both_modes_hand_over_the_same_flat_fielded_frames_and_combined_saves_what_it_saved_before(fov, tp):
    dapi, gfp = _frame(6, 800, tp, seed=2), _frame(14, 500, tp, seed=3 if fov == "F001" else 4)
    combined = _correct(dapi, gfp, tp=tp, fov=fov)
    flatfield_only = _correct(dapi, gfp, tp=tp, fov=fov, background_method="none")

    field = _FLATFIELDS["gfp"][_empty_well_tp_key(tp)]
    for nir_raw, fluor_raws, *_ in (combined, flatfield_only):
        assert np.array_equal(nir_raw, dapi / field) and np.array_equal(fluor_raws[0], gfp / field)
    # The saved and measured images are the combined correction of the unmodified raw frame: dividing the flat-fielded
    # frame again would divide twice.
    background = _BACKGROUNDS["gfp"][_empty_well_tp_key(tp)]
    assert np.array_equal(combined[2], combined_empty_well_correct(dapi, background, field))
    assert np.array_equal(combined[3][0], combined_empty_well_correct(gfp, background, field))
    assert np.array_equal(combined[4][0], combined[3][0])


def _segment(corrected, method, **more):
    _raw, fluor_raws, nir_corr, _tophat, _corr = corrected
    arguments = dict(
        segmentation_method=method, nir_corr=nir_corr, fluor_raws=fluor_raws, fluor_tokens=["GFP"],
        cytoplasm_token="GFP", tophat_radius_fluor=[30], min_nucleus_area_px=20, cellpose_model="cpsam",
        cellpose_diameter=0, cellpose_flow_threshold=0.4, cellpose_cellprob_threshold=0, cellpose_nuclei_channel="GFP")
    return pm._segment_image_group(**(arguments | more))[0]


def test_the_watershed_outlines_the_same_cells_in_both_modes(monkeypatch):
    monkeypatch.setattr(stardist, "_segment_stardist_nuclei", lambda _img: _nuclei())
    dapi, gfp = _frame(6, 800), _frame(14, 500, seed=1)
    combined = _segment(_correct(dapi, gfp), "stardist_seeded_watershed_cell")
    flatfield_only = _segment(_correct(dapi, gfp, background_method="none"), "stardist_seeded_watershed_cell")
    assert len(np.unique(combined)) == 10
    assert np.array_equal(combined, flatfield_only)


def test_cellpose_is_given_the_flat_fielded_nuclei_channel(monkeypatch):
    from pipeline import cellpose

    given = []
    monkeypatch.setattr(cellpose, "_segment_cellpose",
                        lambda image, *, nucleus_image, **_: given.append(nucleus_image) or np.zeros(image.shape, np.int32))
    gfp = _frame(14, 500)
    _segment(_correct(_frame(6, 800), gfp), "cellpose")
    assert np.array_equal(given[0], gfp / _FLATFIELDS["gfp"]["0"])


@pytest.mark.parametrize("flatfield_of_gfp", [None, np.ones((4, 4), np.float32)], ids=["no field", "another shape"])
def test_a_frame_segmentation_reads_without_its_flatfield_is_recorded_and_said(flatfield_of_gfp, caplog):
    fields = {"dapi": _FLATFIELDS["dapi"]}
    if flatfield_of_gfp is not None:
        fields["gfp"] = {"0": flatfield_of_gfp}
    gfp = _frame(14, 500)
    frames = []

    def run():
        frames.append(_correct(_frame(6, 800), gfp, flatfields=fields, segmented_tokens=frozenset({"gfp"})))
        return [], {"fov": "F001", "timepoint": "0h"}

    with caplog.at_level(logging.WARNING, logger="process_microscopy"):
        record = correction_shortfall.recording(run)[1]

    assert np.array_equal(frames[0][1][0], gfp)
    assert record["uncorrected"] == {"flatfield": ["GFP"], "segmentation_unflatfielded": ["GFP"]}
    block = block_of({"A01": {"well": "A01", "fields": [record], "measured": 1, "measured_of": None}})
    assert summarize(block) == (
        "Field quality: 1 field(s) measured across 1 well(s). NOT CORRECTED: flat-field correction was requested and not "
        "applied to GFP on 1 field frame(s). SEGMENTATION INPUT: segmentation used an image of GFP that was not flat-field "
        "corrected, on 1 field frame(s). Cell outlines, and so cell counts, areas and every channel's per-cell values, can "
        "differ from a corrected run.")
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Segmentation input")]
    assert said == [
        "Segmentation input (GFP): no flat-field could be applied to the image of this channel that segmentation reads, "
        "so it is not flat-field corrected. Cell outlines, and so cell counts, areas and every channel's per-cell values, "
        "can differ from a corrected run."]


@pytest.mark.parametrize("combined", [True, False], ids=["combined", "flat-field only"])
def test_a_missing_nuclear_field_says_the_outlines_can_differ(combined):
    def run():
        _correct(_frame(6, 800), _frame(14, 500), flatfields={"gfp": _FLATFIELDS["gfp"]},
                 **({} if combined else {"background_method": "none"}))
        return [], {}

    record = correction_shortfall.recording(run)[1]
    assert record == {"uncorrected": {"flatfield": ["DAPI"], "segmentation_unflatfielded": ["DAPI"]}}
    said = summarize(block_of({"A01": {"well": "A01", "fields": [{"fov": "1", "timepoint": "0h", **record}],
                                       "measured": 1, "measured_of": 1}}))
    assert ("segmentation used an image of DAPI that was not flat-field corrected, on 1 field frame(s). Cell outlines, "
            "and so cell counts") in said


def test_a_phase_channel_in_the_segmentation_slot_is_not_flat_fielded():
    """A field is there for it; the phase image comes back as it was and nothing is recorded."""
    nuclear, fluor = _frame(6, 800), _frame(14, 500)

    def run():
        out = _correct(nuclear, fluor, phase_token="DAPI")
        assert np.array_equal(out[0], nuclear)
        return [], {}

    assert correction_shortfall.recording(run)[1] == {}


def test_only_the_channel_segmentation_reads_is_recorded_as_its_input():
    """GFP and RFP both lack a field; segmentation reads GFP, and RFP's frame is read by nothing."""
    def run():
        image = _frame(14, 500)
        pm._correct_image_group(
            _frame(6, 800), [image, image.copy()], nuclear_path=_path(), nuclear_token="DAPI",
            fluor_tokens=["GFP", "RFP"], tophat_nir=True, tophat_radius_nir=20, tophat_fluor=[True, True],
            tophat_radius_fluor=[30, 30], fft_small_nir=0, fft_small_fluor=None, flatfield_mode="empty_well",
            flatfield_models={"dapi": _FLATFIELDS["dapi"]}, background_method="empty_well",
            background_models=_BACKGROUNDS, smfish_tokens=[], mesh_ratio=3.0, mesh_sigma=3.0, schema=_SCHEMA, sep="_",
            segmented_tokens=frozenset({"gfp"}))
        return [], {}

    assert correction_shortfall.recording(run)[1]["uncorrected"]["segmentation_unflatfielded"] == ["GFP"]


def test_outside_combined_mode_a_missing_field_is_only_reported_as_not_corrected():
    """There the frame segmentation reads is the one saved, so the channel's own sentence covers it."""
    def run():
        _correct(_frame(6, 800), _frame(14, 500), background_method="none", flatfields={"dapi": _FLATFIELDS["dapi"]},
                 segmented_tokens=frozenset({"gfp"}))
        return [], {}

    assert correction_shortfall.recording(run)[1] == {"uncorrected": {"flatfield": ["GFP"]}}


def test_the_phase_channel_is_neither_flat_fielded_nor_recorded():
    gfp = _frame(14, 500)
    frames = []

    def run():
        frames.append(_correct(_frame(6, 800), gfp, phase_token="gfp", segmented_tokens=frozenset({"gfp"})))
        return [], {}

    assert correction_shortfall.recording(run)[1] == {}
    assert np.array_equal(frames[0][1][0], gfp) and np.array_equal(frames[0][3][0], gfp)


@pytest.mark.parametrize("method, cytoplasm, nuclei, expected", [
    ("stardist_seeded_watershed_cell", "GFP", "RFP", {"gfp"}),
    ("cellpose", "GFP", "RFP", {"rfp"}),
    ("cellpose_labelfree", "", "Dapi", {"dapi"}),
    ("cellpose", "GFP", "", set()),
    ("stardist_nuclei", "GFP", "RFP", set()),
    ("classical_threshold", "GFP", "RFP", set()),
])
def test_only_the_channel_segmentation_reads_beside_its_own_is_named(method, cytoplasm, nuclei, expected):
    assert correction_shortfall.segmentation_reads(method, cytoplasm, nuclei) == expected


@pytest.mark.parametrize("volume", [False, True], ids=["2-D", "whole volume"])
def test_a_run_of_one_field_records_the_cytoplasm_frame_it_segmented_uncorrected(tmp_path, monkeypatch, volume):
    """Through ``process_image_group``, so the run's own method and channel say which frame segmentation read."""
    monkeypatch.setattr(stardist, "_segment_stardist_nuclei", lambda _img: _nuclei())
    paths = []
    for channel, image in (("DAPI", _frame(6, 800)), ("GFP", _frame(14, 500))):
        paths.append(tmp_path / f"exp_{channel}_A01_F001_0h.tif")
        stack = np.stack([image] * 3) if volume else image
        tifffile.imwrite(paths[-1], stack.astype(np.uint16), photometric="minisblack")
    options = dict(z_spec=ZSpec("volume"), volume_plan=VolumePlan("linked", "per_plane", VolumeScale(1.5, 0.65, 0.65))) \
        if volume else {}

    def run():
        return pm.process_image_group(
            paths[0], paths[1:], ["GFP"], tmp_path, "DAPI", True, 20, [True], [30], schema=_SCHEMA, sep="_",
            segmentation_method="stardist_seeded_watershed_cell", cytoplasm_token="GFP", min_nucleus_area_px=20,
            flatfield_mode="empty_well", flatfield_models={"dapi": _FLATFIELDS["dapi"]},
            background_method="empty_well", background_models=_BACKGROUNDS, save_tophat_images=False, **options)

    quality = correction_shortfall.recording(run)[1]
    assert quality["uncorrected"] == {"flatfield": ["GFP"], "segmentation_unflatfielded": ["GFP"]}


def test_a_checkpoint_of_a_field_segmented_from_raw_frames_is_not_reused(tmp_path):
    records_p, marker_p = _checkpoint_paths(tmp_path, "F001")
    records_p.write_text(json.dumps({"schema": 3, "settings": "", "quality": {"fov": "F001"}, "records": [{"x": 1}]}))
    marker_p.touch()
    assert _load_fov_checkpoint(tmp_path, "F001") is None


_COMBINED = {"flatfield": "empty_well", "background": "empty_well"}
_PLAIN = {"flatfield": "none", "background": "empty_well"}


def _sidecar(folder, qc):
    (folder / "pipeline_info.json").write_text(json.dumps({"qc_options": qc}))
    return folder / "pipeline_info.json"


@pytest.mark.parametrize("prior, outputs, claimed", [
    (None, [], True),
    (_PLAIN, [], True),
    (None, ["m_A01.csv"], False),
    (_PLAIN, ["A01_out.zip"], False),
    (_COMBINED, ["m_A01.csv.gz"], False),
    ({**_COMBINED, _KEY: True}, ["m_A01.csv"], True),
    ("{broken", ["m_A01.csv"], False),
], ids=["new folder", "no output yet", "no sidecar", "a plain run's output", "older combined", "already claimed",
        "unreadable"])
def test_the_claim_is_made_at_the_start_only_when_it_already_holds(tmp_path, prior, outputs, claimed):
    info = tmp_path / "pipeline_info.json"
    if isinstance(prior, str):
        info.write_text(prior)
    elif prior is not None:
        _sidecar(tmp_path, prior)
    for name in outputs:
        (tmp_path / name).write_text("x")
    qc = correction_shortfall.claim_at_start({**_COMBINED, _KEY: True}, info, tmp_path)
    assert (qc.get(_KEY) is True) == claimed
    assert qc["flatfield"] == "empty_well"


@pytest.mark.parametrize("rewritten, combined, claimed", [
    (["A01", "B02"], True, True),
    (["A1", "B02"], True, True),
    (["A01"], True, False),
    ([], True, False),
    (["A01", "B02"], False, False),
], ids=["all", "other spelling", "one kept", "none", "not a combined run"])
def test_the_claim_is_made_at_the_end_only_when_every_well_was_rewritten(tmp_path, rewritten, combined, claimed):
    info = _sidecar(tmp_path, _COMBINED)
    (tmp_path / "m_A01.csv").write_text("x")
    (tmp_path / "B02_out.zip").write_text("x")
    for well in rewritten:
        correction_shortfall.mark_flatfielded_well(tmp_path, well, tmp_path / f"m_{well}.csv", [{"well": well}])
    qc = {**_COMBINED, _KEY: True} if combined else dict(_PLAIN)
    correction_shortfall.finish_flatfielded_claim(info, tmp_path, qc)
    assert (json.loads(info.read_text())["qc_options"].get(_KEY) is True) == claimed
    assert not (tmp_path / ".aw_flatfielded").exists()


def test_marks_left_by_an_interrupted_run_are_dropped(tmp_path):
    info = _sidecar(tmp_path, _COMBINED)
    (tmp_path / "m_A01.csv").write_text("x")
    correction_shortfall.mark_flatfielded_well(tmp_path, "A01", tmp_path / "m_A01.csv", [{}])
    correction_shortfall.claim_at_start({**_COMBINED, _KEY: True}, info, tmp_path)
    correction_shortfall.finish_flatfielded_claim(info, tmp_path, {**_COMBINED, _KEY: True})
    assert _KEY not in json.loads(info.read_text())["qc_options"]


@pytest.mark.parametrize("records, earlier_csv, failed, marked", [
    ([{}], True, ["F2"], True),
    ([], True, [], False),
    ([], False, [], True),
    ([], False, ["F1"], False),
], ids=["rows written", "old CSV left", "no cells", "every field failed"])
def test_a_well_is_marked_only_when_its_output_was_rewritten(tmp_path, records, earlier_csv, failed, marked):
    if earlier_csv:
        (tmp_path / "m_A01.csv.gz").write_text("x")
    correction_shortfall.mark_flatfielded_well(tmp_path, "A01", tmp_path / "m_A01.csv", records, failed)
    assert (tmp_path / ".aw_flatfielded" / "A01").exists() == marked


@pytest.mark.parametrize("incremental", [False, True])
def test_a_nanowell_well_is_marked_when_it_was_run_whole(tmp_path, monkeypatch, incremental):
    from pipeline import nanowell_task, run_report, settings_record

    def _well(well_label, zip_path, output_dir, *args, **kwargs):
        grid = output_dir / nanowell_task.NANOWELL_DIR / f"{well_label}_grid.json"
        grid.parent.mkdir()
        grid.write_text(json.dumps({"timepoints": {}}))
        return [{}], []

    monkeypatch.setattr(nanowell_task, "process_well_zip", _well)
    monkeypatch.setattr(nanowell_task, "record_nanowell_completeness", lambda *a: None)
    monkeypatch.setattr(settings_record, "record_well_settings", lambda *a: None)
    monkeypatch.setattr(run_report, "seal_well_complete", lambda *a, **k: None)
    nanowell_task.run_zip_task("A01", tmp_path / "A01.zip", tmp_path, {}, "DAPI", [], "m", _SCHEMA, "_", "k",
                               grouper=None, parse=None, incremental=incremental, scratch=tmp_path / "s",
                               staging=tmp_path / "t")
    assert (tmp_path / ".aw_flatfielded" / "A01").exists() == (not incremental)


def test_a_joined_dataset_keeps_the_claim_only_when_both_sides_have_it():
    claimed, not_claimed = {**_COMBINED, _KEY: True}, dict(_COMBINED)
    for mine, theirs, kept in ((claimed, claimed, True), (claimed, not_claimed, False), (not_claimed, claimed, False),
                               (claimed, None, False)):
        merged = {"qc_options": mine}
        correction_shortfall.join_flatfielded_claim(merged, {"qc_options": theirs})
        assert (_KEY in merged["qc_options"]) == kept, (mine, theirs)
        assert mine == ({**_COMBINED, _KEY: True} if mine is claimed else _COMBINED)     # the source is not edited


@pytest.mark.parametrize("other_claims", [True, False])
def test_concatenate_and_merge_plates_apply_the_join_rule_and_subset_keeps_the_claim(tmp_path, other_claims):
    from datasets.concatenate import concatenate_compute as cc
    from datasets.merge_plates import merge_plates_compute as mpc
    from datasets.subset import subset_compute as sc
    from tests.fixtures.dataset_builder import build_dataset

    claimed = {**_COMBINED, _KEY: True}
    other = claimed if other_claims else _COMBINED
    build_dataset(tmp_path / "one", wells=["A01"], timepoints=["0h"])
    build_dataset(tmp_path / "two", wells=["C03"], timepoints=["0h"])
    infos = []
    for name, qc in (("one", claimed), ("two", other)):
        path = tmp_path / name / "out" / "pipeline_info.json"
        info = {**json.loads(path.read_text()), "qc_options": qc}
        path.write_text(json.dumps(info))
        infos.append(info)

    joined = cc.merge_info(*infos, offset_hours=48.0, tp_format=cc.TimepointFormat(kind="hours"))
    plates = mpc.build_plate_merge_plan(tmp_path / "one", tmp_path / "two", tmp_path / "merged").merged_info
    subset = sc.build_subset_plan(tmp_path / "one", tmp_path / "sub", sc.SubsetFilter()).merged_info
    assert [(_KEY in info["qc_options"]) for info in (joined, plates, subset)] == [other_claims, other_claims, True]


def _write_plate(folder):
    """Wells A01 and B02 with cells, and the blank H12."""
    folder.mkdir()
    rng = np.random.default_rng(0)
    for well in ("A01", "B02", "H12"):
        with zipfile.ZipFile(folder / f"{well}.zip", "w") as archive:
            for channel in ("DAPI", "GFP"):
                image = (300 + rng.normal(0, 5, _YY.shape) + (0 if well == "H12" else 800) * _disks(8)) * _RAMPS["0h"]
                buffer = io.BytesIO()
                tifffile.imwrite(buffer, image.astype(np.uint16))
                archive.writestr(f"exp_{channel}_{well}_F001_0h.tif", buffer.getvalue())


def _command(plate, out, *flags, background="empty_well"):
    script = Path(pm.__file__)
    return [sys.executable, str(script), "--input_dir", str(plate), "--output_dir", str(out), "--nuclear_token", "DAPI",
            "--fluor_tokens", "GFP", "--filename_schema", ":".join(_SCHEMA), "--workers", "1",
            "--background", background, "--flatfield", "empty_well", "--background_well", "H12",
            "--segmentation_method", "classical_threshold", "--no_auto_threshold", *flags], script.parent


def _claim(out):
    return json.loads((out / "pipeline_info.json").read_text())["qc_options"].get(_KEY)


def _run(plate, out, *flags, background="empty_well", fails=False):
    argv, cwd = _command(plate, out, *flags, background=background)
    done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=120)
    assert (done.returncode != 0) == fails, (done.stdout + done.stderr)[-3000:]
    return _claim(out)


def _strip(out):
    """As a sidecar written before segmentation frames were flat-fielded."""
    info = json.loads((out / "pipeline_info.json").read_text())
    del info["qc_options"][_KEY]
    (out / "pipeline_info.json").write_text(json.dumps(info))


def test_the_command_line_states_the_claim_only_once_every_well_was_measured_again(tmp_path):
    plate, out = tmp_path / "in", tmp_path / "out"
    _write_plate(plate)
    run = lambda *flags, **kw: _run(plate, out, *flags, **kw)        # noqa: E731

    assert run() is True
    _strip(out)
    assert run() is None                                          # the finished wells are skipped
    assert run("--only_wells", "A01", "--force") is None
    assert run("--incremental") is None
    assert run("--incremental", "--force") is None                # --incremental still keeps the rows already measured
    assert run("--force_wells", "A01", "B02") is None             # H12 was not measured again
    assert run("--force_wells", "A01", "B02", "H12") is True
    _strip(out)
    assert run("--force") is True
    assert run("--force", background="none") is None              # only a combined run states it
    assert run() is True                                          # other settings, so every well is measured again
    _strip(out)
    (out / "stop").touch()
    assert run("--force", "--suspend_file", str(out / "stop")) is None          # stopped before any well
    (out / "stop").unlink()

    good = (plate / "B02.zip").read_bytes()
    (plate / "B02.zip").write_bytes(b"not a zip")
    assert run("--force", fails=True) is None                     # B02 failed: what it holds is the earlier run's
    (plate / "B02.zip").write_bytes(good)
    assert run("--force") is True


def test_a_run_killed_part_way_leaves_no_untrue_claim(tmp_path):
    """Stop kills the process: a forced run over old wells has claimed nothing, and a new folder's claim stays true."""
    plate, out = tmp_path / "in", tmp_path / "out"
    _write_plate(plate)

    def kill_after_first_well(*flags):
        argv, cwd = _command(plate, out, *flags)
        process = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            for line in process.stdout:
                if "— done." in line:
                    return _claim(out)
            raise AssertionError("the run ended before a well finished")
        finally:
            process.kill()
            process.communicate(timeout=60)

    assert kill_after_first_well() is True
    assert _run(plate, out) is True
    _strip(out)
    assert kill_after_first_well("--force") is None
    assert _claim(out) is None
    assert _run(plate, out) is None

    assert kill_after_first_well("--background", "none") is None
    assert _run(plate, out) is None                  # the wells the stopped run never reached are still the old ones


def _fetch(out: Path, sent: set[str], said: list | None = None, **run_options) -> dict:
    """A remote run's verify step on *out*, the host's sidecar claiming flat-fielded frames."""
    run = _RemoteRun(run_id="r", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                     remote_pidfile="/r/pid", local_output_dir=out, local_input_mode=LocalInputMode.ZIP, **run_options)
    run.expected_wells.update(sent)
    cache = types.SimpleNamespace(_ssh_script=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    verifier = remote_fetch.FetchedOutputVerifier(RemoteHost(name="t", ssh_alias="cluster"), run, cache,
                                                 threading.Event())

    def _optional(src, dest, **kw):
        if str(src).endswith("pipeline_info.json"):
            Path(dest).write_text(json.dumps({"qc_options": {**_COMBINED, _KEY: True}}))
            return True
        return False

    verifier._rsync_optional = _optional
    verifier._verify_local_manifest = lambda **k: []     # every sent well arrived: no retry reaches the host
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(remote_fetch, "pull_nanowell_results", lambda *a, **k: ())
        verifier.verify(True, log=(lambda m: None) if said is None else said.append)
    return json.loads((out / "pipeline_info.json").read_text())["qc_options"]


@pytest.mark.parametrize("prior, sent, options, claimed", [
    (_COMBINED, {"A01"}, {}, False),                               # B02's results here are the earlier run's
    (_COMBINED, {"A01", "B2"}, {}, True),                          # every well here was measured again
    (_COMBINED, {"A01", "B02"}, {"incremental": True}, False),     # earlier rows are merged into
    ({**_COMBINED, _KEY: True}, {"A01"}, {}, True),                # B02 was covered already
    (None, {"A01"}, {}, False),
    (None, {"A01", "B02"}, {}, True),
], ids=["a well kept", "all sent", "incremental", "already claimed", "no sidecar, a well kept", "no sidecar, all sent"])
def test_a_remote_fetch_leaves_the_claim_out_while_older_results_remain_here(tmp_path, prior, sent, options, claimed):
    if prior is not None:
        _sidecar(tmp_path, prior)
    for name in ("cells_A01.csv", "cells_B02.csv.gz"):
        (tmp_path / name).write_text("x\n")
    said: list[str] = []
    qc = _fetch(tmp_path, sent, said, csv_prefix="cells", **options)
    assert (qc.get(_KEY) is True) == claimed
    assert qc["flatfield"] == "empty_well"
    line = ("[remote] left segmentation_frames_flatfielded out of pipeline_info.json: results from an earlier run remain "
            "here.\n")
    assert (line in said) == (not claimed)
