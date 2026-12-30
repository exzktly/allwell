"""A requested flat-field or background field that was not applied is said in the run's own record.

The frame is written under the usual corrected filename, so only ``pipeline_info.json`` can tell it from a corrected
one. The record names the channel and counts the field frames; the warning is logged once per channel and names it.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np
import pytest

import process_microscopy as pm
from pipeline import correction_shortfall
from pipeline.empty_well import _POOLED_TP
from pipeline.field_quality_record import block_of, finalize_field_quality, summarize, write_well_field_quality
from pipeline.flatfield import apply_requested_flatfield
from pipeline.io import _safe_atomic_text_write

_FRAME = np.full((8, 8), 100.0, np.float32)
_FIELD = np.ones((8, 8), np.float32)


@pytest.fixture(autouse=True)
def _unwarned(monkeypatch):
    monkeypatch.setattr(correction_shortfall, "_warned", set())


def _group(tmp_path, flatfields, backgrounds, *, fov, flatfield_mode="empty_well", background_method="none",
           gfp_tophat=True, phase_token=""):
    """Run the real correction step for one field group of channels DAPI (nuclear, also quantified) and GFP."""
    def run(nuclear_path, fluor_paths, **_):
        pm._correct_image_group(
            _FRAME.copy(), [_FRAME.copy(), _FRAME.copy()], nuclear_path=nuclear_path, nuclear_token="DAPI",
            fluor_tokens=["DAPI", "GFP"], tophat_nir=True, tophat_radius_nir=5, tophat_fluor=[True, gfp_tophat],
            tophat_radius_fluor=[5, 5], fft_small_nir=0, fft_small_fluor=None, flatfield_mode=flatfield_mode,
            flatfield_models=flatfields, background_method=background_method, background_models=backgrounds,
            smfish_tokens=[], mesh_ratio=3.0, mesh_sigma=3.0, schema=None, sep="_", phase_token=phase_token)
        return [], {"fov": fov, "timepoint": "0h"}

    return correction_shortfall.recording(lambda: run(Path(f"exp_DAPI_A01_{fov}_0h.tif"), []))[1]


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

    assert correction_shortfall.recording(run)[1] == {"uncorrected": {"flatfield": ["DAPI"]}}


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
    assert record["uncorrected"] == {"background": ["DAPI"], "flatfield": ["DAPI", "GFP"]}


def test_a_disabled_phase_channel_is_not_recorded(tmp_path):
    record = _group(tmp_path, {}, {}, fov="F001", background_method="empty_well", gfp_tophat=False,
                    phase_token="GFP")
    assert record["uncorrected"] == {"background": ["DAPI"], "flatfield": ["DAPI"]}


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
