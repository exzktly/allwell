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
from pipeline import correction_shortfall, settings_record, stardist
from pipeline.background import combined_empty_well_correct
from pipeline.empty_well import _empty_well_tp_key
from pipeline.field_quality_record import block_of, summarize
from pipeline.fov_checkpoint import _checkpoint_paths, _load_fov_checkpoint
from pipeline.zstack import ZSpec
from pipeline.zstack_volume import VolumePlan, VolumeScale
from services import remote_fetch

_CENTRES = tuple(itertools.product((22, 64, 106), repeat=2))
_YY, _XX = np.mgrid[:128, :128]
#: A left-to-right illumination steep enough that the cells on the dim side are outlined differently uncorrected. The
#: second timepoint's runs the other way, so a field looked up for the wrong timepoint is told apart from the right one.
_RAMPS = {"0h": 0.4 + 1.2 * _XX / 127, "4h": 1.6 - 1.2 * _XX / 127}
_SCHEMA = ["experiment", "channel", "well", "fov", "timepoint"]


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


def _write_plate(folder, wells=("A01", "B02", "H12"), timepoints=("0h",)):
    """Wells A01 and B02 with cells, and the blank H12."""
    folder.mkdir(exist_ok=True)
    rng = np.random.default_rng(0)
    for well in wells:
        with zipfile.ZipFile(folder / f"{well}.zip", "w") as archive:
            for channel, tp in itertools.product(("DAPI", "GFP"), timepoints):
                image = (300 + rng.normal(0, 5, _YY.shape) + (0 if well == "H12" else 800) * _disks(8)) * _RAMPS[tp]
                buffer = io.BytesIO()
                tifffile.imwrite(buffer, image.astype(np.uint16))
                archive.writestr(f"exp_{channel}_{well}_F001_{tp}.tif", buffer.getvalue())


def _command(plate, out, *flags):
    script = Path(pm.__file__)
    return [sys.executable, str(script), "--input_dir", str(plate), "--output_dir", str(out), "--nuclear_token", "DAPI",
            "--fluor_tokens", "GFP", "--filename_schema", ":".join(_SCHEMA), "--workers", "1",
            "--background", "empty_well", "--flatfield", "empty_well", "--background_well", "H12",
            "--segmentation_method", "classical_threshold", "--no_auto_threshold", *flags], script.parent


def _named(out):
    """The wells whose settings record names this version's rule."""
    named = set()
    for path in (out / ".aw_settings").glob("*.json"):
        rule = json.loads(path.read_text()).get("segmentation_frames_rule")
        assert rule in (None, "flatfielded_in_combined_mode")
        named |= {path.stem} if rule else set()
    return named


def _run(plate, out, *flags, fails=False):
    argv, cwd = _command(plate, out, *flags)
    done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=120)
    assert (done.returncode != 0) == fails, (done.stdout + done.stderr)[-3000:]
    return _named(out)


def _strip(out):
    """As the records an earlier version wrote."""
    for path in (out / ".aw_settings").glob("*.json"):
        record = json.loads(path.read_text())
        record.pop("segmentation_frames_rule", None)
        path.write_text(json.dumps(record))


def test_the_command_line_names_the_rule_only_for_the_wells_it_measured_whole(tmp_path):
    plate, out = tmp_path / "in", tmp_path / "out"
    every = {"A01", "B02", "H12"}
    _write_plate(plate)

    assert _run(plate, out) == every
    _strip(out)
    csvs = {p: p.stat().st_mtime_ns for p in out.glob("*.csv*")}
    assert _run(plate, out) == set()
    assert {p: p.stat().st_mtime_ns for p in out.glob("*.csv*")} == csvs      # an older well is kept, not measured again
    assert _run(plate, out, "--force_wells", "A01") == {"A01"}

    _write_plate(plate, timepoints=("0h", "4h"))
    assert _run(plate, out, "--incremental") == {"A01"}           # B02's and H12's first rows are the earlier version's
    assert _run(plate, out, "--force") == every

    _strip(out)
    good = (plate / "B02.zip").read_bytes()
    (plate / "B02.zip").write_bytes(b"not a zip")
    assert _run(plate, out, "--force", fails=True) == {"A01", "H12"}
    (plate / "B02.zip").write_bytes(good)
    assert _run(plate, out) == {"A01", "H12"}


def test_a_forced_run_killed_part_way_names_the_rule_only_for_the_wells_it_finished(tmp_path):
    plate, out = tmp_path / "in", tmp_path / "out"
    _write_plate(plate)
    _run(plate, out)
    _strip(out)
    argv, cwd = _command(plate, out, "--force")
    process = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        finished = next((line for line in process.stdout if "— done." in line), "")
    finally:
        process.kill()
        process.communicate(timeout=60)
    named = _named(out)
    assert "A01" in finished and "A01" in named and "H12" not in named
    assert _run(plate, out) == named


@pytest.mark.parametrize("records, earlier_csv, incremental, whole", [
    ([{}], True, False, True), ([], True, False, False), ([], False, False, True), ([{}], False, True, False),
], ids=["rows written", "old CSV left", "no cells", "incremental"])
def test_a_well_is_whole_only_when_nothing_earlier_is_left(tmp_path, records, earlier_csv, incremental, whole):
    if earlier_csv:
        (tmp_path / "m_A01.csv.gz").write_text("x")
    assert settings_record.wrote_whole_well(tmp_path / "m_A01.csv", records, incremental=incremental) is whole


@pytest.mark.parametrize("damaged", ["{broken", "[]", '{"segmentation_frames_rule": "another rule"}'])
def test_an_unreadable_record_or_another_rule_does_not_count_as_this_rule(tmp_path, damaged):
    path = settings_record.record_well_settings(tmp_path, "A01", "d", whole=True)
    assert settings_record.names_frames_rule(path)
    path.write_text(damaged)
    settings_record.record_well_settings(tmp_path, "A01", "d")
    assert json.loads(path.read_text()) == {"well": "A01", "digest": "d"}


@pytest.mark.parametrize("incremental", [False, True])
def test_a_nanowell_well_names_the_rule_when_it_was_run_whole(tmp_path, monkeypatch, incremental):
    from pipeline import nanowell_task, run_report

    def _well(well_label, zip_path, output_dir, *args, **kwargs):
        grid = output_dir / nanowell_task.NANOWELL_DIR / f"{well_label}_grid.json"
        grid.parent.mkdir()
        grid.write_text(json.dumps({"timepoints": {}}))
        (output_dir / f"m_{well_label}.csv").write_text("header only: a nanowell well with no cell has its table\n")
        return [], []

    monkeypatch.setattr(nanowell_task, "process_well_zip", _well)
    monkeypatch.setattr(nanowell_task, "record_nanowell_completeness", lambda *a: None)
    monkeypatch.setattr(run_report, "seal_well_complete", lambda *a, **k: None)
    nanowell_task.run_zip_task("A01", tmp_path / "A01.zip", tmp_path, {}, "DAPI", [], "m", _SCHEMA, "_", "k",
                               grouper=None, parse=None, incremental=incremental, scratch=tmp_path / "s",
                               staging=tmp_path / "t")
    assert _named(tmp_path) == (set() if incremental else {"A01"})


@pytest.mark.parametrize("retry", [False, True], ids=["in-stream", "end-of-run retry"])
@pytest.mark.parametrize("merging, local_named, host_names, named", [
    (False, False, True, True),        # replaced whole
    (True, False, True, False),        # added to rows an earlier version may have made
    (True, True, True, True),
    (True, True, False, False),
    (True, False, False, False),
])
def test_a_fetch_keeps_the_host_s_rule_only_when_it_is_true_of_the_rows_here(
        tmp_path, monkeypatch, merging, local_named, host_names, named, retry):
    settings_record.record_well_settings(tmp_path, "A01", "old", whole=local_named)

    def pull(host, remote_path, dest, **_):
        if not remote_path.endswith(".aw_settings/A01.json"):
            return False
        rule = {settings_record.FRAMES_RULE_KEY: settings_record.FRAMES_RULE} if host_names else {}
        dest.write_text(json.dumps({"well": "A01", "digest": "host's", **rule}))
        return True

    monkeypatch.setattr(remote_fetch, "pull_small_file", pull)
    run = types.SimpleNamespace(remote_output_dir="/r/out", local_output_dir=tmp_path, csv_prefix="m",
                                merges_into_local=lambda _w: merging, replaces_local=lambda _w: not merging,
                                fetch_shortfalls={}, fetched_wells=set())
    if retry:
        (tmp_path / "m_A01.csv").write_text("a\n1\n")
        monkeypatch.setattr(remote_fetch, "well_shortfall", lambda *a, **k: [])
        monkeypatch.setattr(remote_fetch, "pull_tracks_again", lambda *a: None)
        verifier = types.SimpleNamespace(_run=run, host=object(), _cancelled=threading.Event())
        assert remote_fetch.FetchedOutputVerifier._retry_one_well(
            verifier, "A01", replace=False, want_zip=False, pull=lambda _p: True, log=lambda _m: None,
            report=(lambda *_a: None, lambda *_a: None))
    else:
        remote_fetch.Fetcher._pull_settings_marker(
            types.SimpleNamespace(host=object(), run=run, _stop=threading.Event()), "A01")
    assert json.loads((tmp_path / ".aw_settings" / "A01.json").read_text())["digest"] == "host's"
    assert _named(tmp_path) == ({"A01"} if named else set())


@pytest.mark.parametrize("disk_full_for, digest", [(1, "unknown-fetch-failed"), (2, None)],
                         ids=["the record cannot be written once", "nothing can be written"])
def test_a_fetched_record_that_cannot_be_corrected_never_names_the_rule(tmp_path, monkeypatch, disk_full_for, digest):
    """The host names the rule and the rows here predate it: neither a failed write nor the next fetch may leave it."""
    from services.remote_finished_wells import pull_settings_marker
    from util import json_write

    settings_record.record_well_settings(tmp_path, "A01", "old", whole=False)
    dest = tmp_path / ".aw_settings" / "A01.json"

    def pull(_host, _remote_path, to, **_):
        to.write_text(json.dumps({"well": "A01", "digest": "host's",
                                  settings_record.FRAMES_RULE_KEY: settings_record.FRAMES_RULE}))
        assert not settings_record.names_frames_rule(dest)      # a process killed here leaves nothing untrue
        return True

    write, failures = json_write.write_json_atomic, iter(range(disk_full_for))

    def full_disk(path, data, **kwargs):
        if next(failures, None) is not None:
            raise OSError(28, "No space left on device")
        write(path, data, **kwargs)

    monkeypatch.setattr(json_write, "write_json_atomic", full_disk)
    assert pull_settings_marker(pull, None, "r", dest, merging=True) is False
    assert (json.loads(dest.read_text()) if dest.exists() else None) == (
        {"well": "A01", "digest": digest} if digest else None)

    assert pull_settings_marker(pull, None, "r", dest, merging=True) is True
    assert json.loads(dest.read_text()) == {"well": "A01", "digest": "host's"}
    assert [f.name for f in dest.parent.iterdir()] == ["A01.json"]
