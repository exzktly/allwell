"""A requested flat-field or background field that was not applied is said in the run's own record.

The frame is written under the usual corrected filename, so only ``pipeline_info.json`` can tell it from a corrected
one. The record names the channel and counts the field frames; the warning is logged once per channel and names it.
"""

from __future__ import annotations

import io
import itertools
import json
import logging
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import tifffile

import process_microscopy as pm
from pipeline import correction_shortfall
from pipeline.empty_well import _POOLED_TP
from pipeline.field_quality_record import (
    block_of, collect_field_quality, finalize_field_quality, summarize, write_well_field_quality,
)
from pipeline.flatfield import apply_requested_flatfield
from pipeline.io import _safe_atomic_text_write

_FRAME = np.full((8, 8), 100.0, np.float32)
_FIELD = np.ones((8, 8), np.float32)


@pytest.fixture(autouse=True)
def _unwarned(monkeypatch):
    monkeypatch.setattr(correction_shortfall, "_warned", set())


def _group(tmp_path, flatfields, backgrounds, *, fov, flatfield_mode="empty_well", background_method="none",
           nuclear_tophat=True, dapi_tophat=True, gfp_tophat=True, phase_token="", quantify_nuclear=True, timepoint="0h"):
    """Run the real correction step for one field group of channels DAPI (nuclear) and GFP.

    DAPI is corrected twice, as a run does it: *nuclear_tophat* gates the copy given to segmentation and *dapi_tophat* the
    quantified one, whose image is the one saved. *quantify_nuclear* off leaves only the segmentation copy.
    """
    quantified = {"DAPI": dapi_tophat, "GFP": gfp_tophat} if quantify_nuclear else {"GFP": gfp_tophat}

    def run(nuclear_path, fluor_paths, **_):
        pm._correct_image_group(
            _FRAME.copy(), [_FRAME.copy() for _ in quantified], nuclear_path=nuclear_path, nuclear_token="DAPI",
            fluor_tokens=list(quantified), tophat_nir=nuclear_tophat, tophat_radius_nir=5,
            tophat_fluor=list(quantified.values()), tophat_radius_fluor=[5] * len(quantified), fft_small_nir=0, fft_small_fluor=None, flatfield_mode=flatfield_mode,
            flatfield_models=flatfields, background_method=background_method, background_models=backgrounds,
            smfish_tokens=[], mesh_ratio=3.0, mesh_sigma=3.0, schema=None, sep="_", phase_token=phase_token)
        return [], {"fov": fov, "timepoint": timepoint}

    return correction_shortfall.recording(lambda: run(Path(f"exp_DAPI_A01_{fov}_{timepoint}.tif"), []))[1]


_BOTH = {"dapi": {_POOLED_TP: _FIELD}, "gfp": {_POOLED_TP: _FIELD}}
_MEASURED = "Field quality: 4 field(s) measured across 1 well(s)."
_SEGMENTATION_SENTENCE = (
    " SEGMENTATION INPUT: segmentation used an image of DAPI that was neither background-subtracted nor flat-field "
    "corrected, on 4 field frame(s). Cell outlines, and so cell counts, areas and every channel's per-cell values, can differ "
    "from a corrected run; region area and focus are read from that image. The saved image of DAPI is corrected unless DAPI "
    "is also named in a NOT CORRECTED sentence.")


def _channel_sentence(channel):
    return f" NOT CORRECTED: flat-field correction was requested and not applied to {channel} on 4 field frame(s)."


def _combined_block(tmp_path, **steps):
    """The block of two fields at two timepoints of a combined empty-well run whose fields are all present."""
    return _block(*[_group(tmp_path, _BOTH, _BOTH, fov=fov, timepoint=tp, background_method="empty_well", **steps)
                    for fov in ("F001", "F002") for tp in ("0h", "4h")])


def _block(*records):
    return block_of({"A01": {"well": "A01", "fields": list(records), "measured": len(records), "measured_of": None}})


def test_a_missing_flatfield_is_recorded_by_channel_and_frame_and_warned_once(tmp_path, caplog):
    only_dapi = {"dapi": {_POOLED_TP: _FIELD}}
    with caplog.at_level(logging.WARNING, logger="process_microscopy"):
        records = [_group(tmp_path, only_dapi, None, fov=fov) for fov in ("F001", "F002", "F003")]
    assert [r.get("uncorrected") for r in records] == [{"flatfield": ["GFP"]}] * 3
    block = _block(*records)
    assert block["uncorrected"] == {"flatfield": {"GFP": 3}}
    assert "flat-field correction was requested and not applied to GFP on 3 field frame(s)" in summarize(block)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "GFP" in warnings[0], warnings


@pytest.mark.parametrize("background_models", [{}, {"dapi": {_POOLED_TP: _FIELD}, "gfp": {_POOLED_TP: np.ones((4, 4), np.float32)}}],
                         ids=["no field", "field of another shape"])
def test_a_background_field_that_cannot_be_subtracted_is_recorded(tmp_path, background_models):
    record = _group(tmp_path, None, background_models, fov="F001", flatfield_mode="none",
                    background_method="empty_well")
    expected = ["DAPI", "GFP"] if not background_models else ["GFP"]
    assert record["uncorrected"] == {"background": expected}


def test_the_combined_empty_well_step_records_both_corrections(tmp_path):
    record = _group(tmp_path, {"dapi": {_POOLED_TP: _FIELD}}, {"dapi": {_POOLED_TP: _FIELD}}, fov="F001",
                    background_method="empty_well")
    assert record["uncorrected"] == {"background": ["GFP"], "flatfield": ["GFP"]}


def test_a_flatfield_of_another_shape_is_recorded(tmp_path):
    fields = {"dapi": {_POOLED_TP: _FIELD}, "gfp": {_POOLED_TP: np.ones((4, 4), np.float32)}}
    assert _group(tmp_path, fields, None, fov="F001")["uncorrected"] == {"flatfield": ["GFP"]}


def test_a_run_with_every_field_present_records_nothing(tmp_path):
    fields = {"dapi": {_POOLED_TP: _FIELD}, "gfp": {_POOLED_TP: _FIELD}}
    record = _group(tmp_path, fields, None, fov="F001")
    assert record == {"fov": "F001", "timepoint": "0h"}
    block = _block(record)
    assert "uncorrected" not in block
    assert "not applied" not in summarize(block)


def test_the_nuclear_frame_is_recorded_under_its_own_channel():
    def run():
        pm._correct_image_group(
            _FRAME.copy(), [], nuclear_path=Path("exp_DAPI_A01_F001_0h.tif"), nuclear_token="DAPI", fluor_tokens=[],
            tophat_nir=False, tophat_radius_nir=5, tophat_fluor=[], tophat_radius_fluor=[], fft_small_nir=0,
            fft_small_fluor=None, flatfield_mode="empty_well", flatfield_models={}, background_method="none",
            background_models=None, smfish_tokens=[], mesh_ratio=3.0, mesh_sigma=3.0, schema=None, sep="_")
        return [], {}

    assert correction_shortfall.recording(run)[1] == {
        "uncorrected": {"flatfield": ["DAPI"], "segmentation_unflatfielded": ["DAPI"]}}


def test_a_partly_measured_plate_still_says_what_was_not_corrected():
    block = _block({"fov": "F001", "timepoint": "0h", "uncorrected": {"background": ["GFP"]}})
    block["wells"]["A01"]["measured_of"] = 2
    said = summarize(block_of(block["wells"]))
    assert said.startswith("FIELD QUALITY PARTIAL")
    assert "background subtraction was requested and not applied to GFP on 1 field frame(s)" in said


def test_the_end_of_run_line_is_a_warning_when_something_was_not_corrected(tmp_path, caplog):
    fields = [{"fov": "F001", "timepoint": "0h", "uncorrected": {"flatfield": ["GFP"]}}]
    write_well_field_quality(tmp_path, "A01", fields=fields, measured_of=1)
    info = tmp_path / "pipeline_info.json"
    info.write_text("{}")
    log = logging.getLogger("test_uncorrected")
    with caplog.at_level(logging.INFO, logger=log.name):
        finalize_field_quality(tmp_path, info, atomic_writer=_safe_atomic_text_write, log=log)
    said = [(r.levelno, r.getMessage()) for r in caplog.records if r.name == log.name]
    assert [level for level, _ in said] == [logging.WARNING], said
    assert "NOT CORRECTED" in said[0][1]


def test_a_disabled_top_hat_in_combined_mode_leaves_the_flatfield_unapplied_and_says_so(tmp_path, caplog):
    fields = {"dapi": {_POOLED_TP: _FIELD}, "gfp": {_POOLED_TP: _FIELD}}
    with caplog.at_level(logging.WARNING, logger="process_microscopy"):
        records = [_group(tmp_path, fields, fields, fov=fov, background_method="empty_well", gfp_tophat=False)
                   for fov in ("F001", "F002", "F003")]
    block = _block(*records)
    assert block.get("uncorrected") == {"flatfield": {"GFP": 3}}
    assert "flat-field correction was requested and not applied to GFP on 3 field frame(s)" in summarize(block)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "background step is disabled" in warnings[0], warnings


def test_with_no_models_a_disabled_channel_is_named_beside_the_others(tmp_path):
    record = _group(tmp_path, {}, {}, fov="F001", background_method="empty_well", gfp_tophat=False)
    assert record["uncorrected"] == {"background": ["DAPI"], "flatfield": ["DAPI", "GFP"],
                                     "segmentation_unflatfielded": ["DAPI"]}


def test_a_disabled_phase_channel_is_not_recorded(tmp_path):
    record = _group(tmp_path, {}, {}, fov="F001", background_method="empty_well", gfp_tophat=False,
                    phase_token="GFP")
    assert record["uncorrected"] == {"background": ["DAPI"], "flatfield": ["DAPI"], "segmentation_unflatfielded": ["DAPI"]}


def test_a_disabled_top_hat_without_the_combined_step_still_gets_its_flatfield(tmp_path):
    fields = {"dapi": {_POOLED_TP: _FIELD}, "gfp": {_POOLED_TP: _FIELD}}
    assert "uncorrected" not in _group(tmp_path, fields, None, fov="F001", gfp_tophat=False)


def test_the_combined_step_records_a_background_field_of_another_shape(tmp_path):
    fields = {"dapi": {_POOLED_TP: _FIELD}, "gfp": {_POOLED_TP: _FIELD}}
    backgrounds = {"dapi": {_POOLED_TP: _FIELD}, "gfp": {_POOLED_TP: np.ones((4, 4), np.float32)}}
    record = _group(tmp_path, fields, backgrounds, fov="F001", background_method="empty_well")
    assert record["uncorrected"] == {"background": ["GFP"]}


def test_two_field_groups_on_two_threads_each_record_only_their_own_channel():
    barrier = threading.Barrier(2, timeout=10)
    records = {}

    def field(channel):
        def run():
            barrier.wait()  # both are recording before either notes
            correction_shortfall.note(correction_shortfall.FLATFIELD, channel)
            barrier.wait()
            return [], {}
        records[channel] = correction_shortfall.recording(run)[1]

    threads = [threading.Thread(target=field, args=(c,)) for c in ("DAPI", "GFP")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert records == {c: {"uncorrected": {"flatfield": [c]}} for c in ("DAPI", "GFP")}


def test_the_block_totals_every_well():
    def well(name, *channels):
        return {"well": name, "fields": [{"fov": str(i), "uncorrected": {"flatfield": [c]}}
                                         for i, c in enumerate(channels)]}

    block = block_of({"A01": well("A01", "GFP"), "B02": well("B02", "GFP", "RFP", "RFP")})
    assert block["uncorrected"] == {"flatfield": {"GFP": 2, "RFP": 2}}


def test_a_caller_with_no_channel_is_warned_every_time(caplog):
    with caplog.at_level(logging.WARNING, logger="process_microscopy"):
        for _ in range(2):
            apply_requested_flatfield(_FRAME, None)
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 2


def test_a_disabled_segmentation_copy_is_not_reported_as_an_uncorrected_channel(tmp_path, caplog):
    """The quantified copy of DAPI was corrected, and it is the one saved and whose intensities are measured."""
    with caplog.at_level(logging.WARNING, logger="process_microscopy"):
        block = _combined_block(tmp_path, nuclear_tophat=False)
    assert block.get("uncorrected") == {"segmentation_input": {"DAPI": 4}}
    assert summarize(block) == _MEASURED + _SEGMENTATION_SENTENCE
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and warnings[0].startswith("Segmentation input (DAPI):"), warnings
    assert "the frame is NOT flat-field corrected" not in warnings[0], warnings
    assert "was neither background-subtracted nor flat-field corrected" in warnings[0], warnings
    assert "every channel's per-cell values, can differ" in warnings[0], warnings
    assert "region area and focus are read from that image" in warnings[0], warnings


def test_disabled_quantified_copies_are_reported_as_uncorrected_channels(tmp_path):
    block = _combined_block(tmp_path, dapi_tophat=False, gfp_tophat=False)
    assert block.get("uncorrected") == {"flatfield": {"DAPI": 4, "GFP": 4}}
    assert summarize(block) == _MEASURED + _channel_sentence("DAPI") + _channel_sentence("GFP")


def test_both_copies_disabled_are_both_reported(tmp_path):
    block = _combined_block(tmp_path, nuclear_tophat=False, dapi_tophat=False, gfp_tophat=False)
    assert block.get("uncorrected") == {"flatfield": {"DAPI": 4, "GFP": 4}, "segmentation_input": {"DAPI": 4}}
    assert summarize(block) == _MEASURED + _channel_sentence("DAPI") + _channel_sentence("GFP") + _SEGMENTATION_SENTENCE


def test_a_segmentation_channel_that_is_not_quantified_is_saved_uncorrected_and_says_so(tmp_path):
    """With no quantified copy, the image saved for DAPI is the one given to segmentation."""
    block = _combined_block(tmp_path, nuclear_tophat=False, quantify_nuclear=False)
    assert block.get("uncorrected") == {"flatfield": {"DAPI": 4}, "segmentation_input": {"DAPI": 4}}


@pytest.mark.parametrize("quantify_nuclear", [True, False])
def test_a_phase_channel_in_the_segmentation_slot_is_not_recorded(tmp_path, quantify_nuclear):
    block = _combined_block(tmp_path, nuclear_tophat=False, dapi_tophat=False, phase_token="dapi",
                            quantify_nuclear=quantify_nuclear)
    assert "uncorrected" not in block


@pytest.mark.parametrize("background_method", ["none", "empty_well"])
def test_a_missing_field_counts_a_twice_corrected_channel_once_per_field_frame(tmp_path, background_method):
    only_gfp = {"gfp": {_POOLED_TP: _FIELD}}
    block = _block(*[_group(tmp_path, only_gfp, only_gfp, fov=fov, timepoint=tp, background_method=background_method)
                     for fov in ("F001", "F002") for tp in ("0h", "4h")])
    expected = {"flatfield": {"DAPI": 4}, "segmentation_unflatfielded": {"DAPI": 4}} | ({"background": {"DAPI": 4}} if background_method == "empty_well" else {})
    assert block["uncorrected"] == expected


_CENTRES = tuple(itertools.product((30, 64, 98), repeat=2))
_YY, _XX = np.mgrid[:128, :128]
#: A left-to-right illumination steep enough that dim cells are outlined differently when it is not corrected.
_RAMP = 0.6 + 0.8 * _XX / 127


def _field(rng, peak):
    """One field's image: nine round cells of *peak* counts on a background of 300, under :data:`_RAMP`."""
    image = 300 + rng.normal(0, 5, (128, 128))
    for cy, cx in _CENTRES:
        image += peak * np.exp(-((_YY - cy) ** 2 + (_XX - cx) ** 2) / 72)
    return (image * _RAMP).astype(np.uint16)


def _write_plate(folder):
    """Wells A01 and B02 with nine cells a field, dim in DAPI and bright in GFP, and the blank H12."""
    folder.mkdir()
    rng = np.random.default_rng(0)
    for well in ("A01", "B02", "H12"):
        with zipfile.ZipFile(folder / f"{well}.zip", "w") as archive:
            for fov, channel in itertools.product(("F001", "F002"), ("DAPI", "GFP")):
                peak = 0 if well == "H12" else {"DAPI": 150, "GFP": 1500}[channel]
                buffer = io.BytesIO()
                tifffile.imwrite(buffer, _field(rng, peak))
                archive.writestr(f"exp_{channel}_{well}_{fov}_0h.tif", buffer.getvalue())


def _run_plate(plate, out, *flags):
    """The command line on *plate* with two worker processes.

    ``(uncorrected, {saved image: pixels}, {label image: pixels}, per-cell rows of the two wells that hold cells)``.
    """
    script = Path(pm.__file__)
    done = subprocess.run(
        [sys.executable, str(script), "--input_dir", str(plate), "--output_dir", str(out), "--nuclear_token", "DAPI",
         "--fluor_tokens", "GFP", "--filename_schema", "experiment:channel:well:fov:timepoint", "--workers", "2",
         "--background", "empty_well", "--flatfield", "empty_well", "--background_well", "H12",
         "--segmentation_method", "classical_threshold", "--no_auto_threshold", *flags],
        cwd=script.parent, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    images = {}
    for path in out.rglob("*_out.zip"):
        with zipfile.ZipFile(path) as archive:
            images |= {Path(n).name: tifffile.imread(io.BytesIO(archive.read(n)))
                       for n in archive.namelist() if n.endswith(".tif")}
    saved, labels = ({n: pixels for n, pixels in images.items() if n.endswith(end)}
                     for end in ("_tophat.tif", "_labels.tif"))
    cells = pd.concat([pd.read_csv(out / f"measurements_{well}.csv.gz") for well in ("A01", "B02")])
    block = json.loads((out / "pipeline_info.json").read_text())["field_quality"]
    return block.get("uncorrected"), saved, labels, cells


def _differing_columns(cells, others):
    """The columns whose sorted values differ in every field of the two wells, whatever numbers the cells were given."""
    fields, other_fields = (dict(list(rows.groupby(["well", "fov"]))) for rows in (cells, others))
    assert fields.keys() == other_fields.keys() and len(fields) == 4
    return {column for column in cells.select_dtypes("number").columns
            if all(sorted(fields[key][column]) != sorted(other_fields[key][column]) for key in fields)}


def test_a_run_reports_the_saved_image_and_the_segmentation_input_separately(tmp_path):
    """The records come back from real worker processes, and are held against the pixels and the rows each run saved.

    With only the segmentation copy disabled every saved image is the corrected one, and the cells are not: they were
    outlined on the uncorrected copy, so a record that called the run's measurements corrected would be untrue.
    """
    plate = tmp_path / "in"
    _write_plate(plate)
    clean, reference, outlines, cells = _run_plate(plate, tmp_path / "clean")
    segmentation, same, moved, other_cells = _run_plate(plate, tmp_path / "segmentation", "--no_tophat_nir")
    quantified, other, _, _ = _run_plate(plate, tmp_path / "quantified", "--no_tophat_fluor")

    assert clean is None
    assert segmentation == {"segmentation_input": {"DAPI": 6}}
    assert quantified == {"flatfield": {"DAPI": 6, "GFP": 6}}
    assert len(reference) == 12 and reference.keys() == same.keys() == other.keys()
    assert all(np.array_equal(reference[name], same[name]) for name in reference)
    assert not any(np.array_equal(reference[name], other[name]) for name in reference)

    assert len(outlines) == 6 and outlines.keys() == moved.keys()
    assert not any(np.array_equal(outlines[name], moved[name]) for name in outlines)
    assert {"area_px", "dapi_mean_intensity", "gfp_mean_intensity", "qc_region_area", "qc_edge_focus"} <= (
        _differing_columns(cells, other_cells))


_PLATE_FIELDS = {token: {_POOLED_TP: (300 * _RAMP).astype(np.float32)} for token in ("dapi", "gfp")}
_PLATE_FLATFIELDS = {token: {_POOLED_TP: (_RAMP / _RAMP.mean()).astype(np.float32)} for token in ("dapi", "gfp")}
_SCHEMA = ["experiment", "channel", "well", "fov", "timepoint"]


def test_region_area_and_focus_are_read_from_the_segmentation_copy():
    """With one set of outlines, disabling the segmentation copy's correction moves those two columns and no other."""
    raw = _field(np.random.default_rng(0), 150).astype(np.float32)
    labels = np.zeros(raw.shape, np.int32)
    for number, (cy, cx) in enumerate(_CENTRES, start=1):
        labels[(_YY - cy) ** 2 + (_XX - cx) ** 2 < 64] = number
    path = Path("exp_DAPI_A01_F001_0h.tif")

    def rows(nuclear_tophat):
        _, _, segmented, quantified, _ = pm._correct_image_group(
            raw.copy(), [raw.copy(), raw.copy()], nuclear_path=path, nuclear_token="DAPI", fluor_tokens=["DAPI", "GFP"],
            tophat_nir=nuclear_tophat, tophat_radius_nir=5, tophat_fluor=[True, True], tophat_radius_fluor=[5, 5],
            fft_small_nir=0, fft_small_fluor=None, flatfield_mode="empty_well", flatfield_models=_PLATE_FLATFIELDS,
            background_method="empty_well", background_models=_PLATE_FIELDS, smfish_tokens=[], mesh_ratio=3.0,
            mesh_sigma=3.0, schema=_SCHEMA, sep="_")
        return pm._quantify_image_group(
            labels=labels, fluor_tophat=quantified, fluor_tokens=["DAPI", "GFP"], nir_corr=segmented, nuclear_path=path,
            schema=_SCHEMA, sep="_", shape_features=[])

    corrected, uncorrected = rows(True), rows(False)
    assert len(corrected) == len(uncorrected) == len(_CENTRES)
    assert {column for one, other in zip(corrected, uncorrected) for column in one if one[column] != other[column]} == {
        "qc_region_area", "qc_edge_focus"}


def test_a_resumed_field_still_counts_in_the_total(tmp_path, caplog):
    """A field read back from its checkpoint is not corrected again, so its checkpoint must supply its shortfall."""
    groups = []
    for fov in ("F001", "F002", "F003"):
        paths = [tmp_path / f"exp_{channel}_A01_{fov}_0h.tif" for channel in ("DAPI", "GFP")]
        for path in paths:
            tifffile.imwrite(path, _field(np.random.default_rng(0), 150))
        groups.append((paths[0], paths))
    staging, out = tmp_path / "staging", tmp_path / "out"
    staging.mkdir()
    settings = dict(
        output_dir=staging, nuclear_token="DAPI", fluor_tokens=["DAPI", "GFP"], tophat_nir=False, tophat_radius_nir=5,
        tophat_fluor=[True, True], tophat_radius_fluor=[5, 5], flatfield_mode="empty_well",
        flatfield_models=_PLATE_FLATFIELDS, background_method="empty_well", background_models=_PLATE_FIELDS,
        segmentation_method="classical_threshold", schema=_SCHEMA, sep="_")

    def measure(wanted):
        caplog.clear()
        with caplog.at_level(logging.INFO):
            _records, failed, _why, _skipped = pm._process_groups_in_worker(
                wanted, dict(settings), "A01", errors_dir=out, settings_key="k")
        assert failed == []
        return collect_field_quality(out)["uncorrected"], caplog.text.count("resumed from checkpoint")

    assert measure(groups[:2]) == ({"segmentation_input": {"DAPI": 2}}, 0)
    assert measure(groups) == ({"segmentation_input": {"DAPI": 3}}, 2)
