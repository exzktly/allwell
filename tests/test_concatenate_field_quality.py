"""The field-quality block of a concatenated or merged dataset is the combination of both datasets' blocks.

Counts, per kind and channel, differ between the two inputs and between the wells, so "keep dataset 1's block" and
"add them" never give the same answer. A dataset with no block at all is not a clean one: the result says so.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from datasets.concatenate import apply, concatenate_compute as cc, in_place
from datasets.merge_plates import apply as merge_apply, merge_plates_compute as mpc
from pipeline import field_quality_record as fqr
from tests.fixtures.dataset_builder import build_dataset

NOT_RECORDED = "NOT RECORDED: {who} has no field-quality record, so these figures do not include its fields and nothing is known about corrections not applied to them."


def _record(well: str, tps: list[str], uncorrected: list[dict]) -> dict:
    """One well's record: one field per timepoint; *uncorrected* holds each field's per-kind channels (``{}`` clean)."""
    fields = [{"fov": "F001", "timepoint": tp, **({"uncorrected": u} if u else {})}
              for tp, u in zip(tps, uncorrected, strict=True)]
    return {"well": well, "fields": fields, "measured": len(fields), "measured_of": len(fields)}


def _block(**wells) -> dict:
    return fqr.block_of(wells)


def _ds1() -> dict:
    # DAPI flat-field on one field, GFP background on two.
    return _block(
        A01=_record("A01", ["0h", "24h"], [{"flatfield": ["DAPI"], "background": ["GFP"]}, {"background": ["GFP"]}]),
        B02=_record("B02", ["0h", "24h"], [{}, {}]))


def _ds2() -> dict:
    # DAPI flat-field on two fields, a kind this version does not name, a segmentation input on one.
    return _block(
        A01=_record("A01", ["0h", "24h"], [{"flatfield": ["DAPI"]}, {"flatfield": ["DAPI"], "vignette": ["GFP"]}]),
        C03=_record("C03", ["0h", "24h"], [{"segmentation_input": ["DAPI"]}, {}]))


def _pair(tmp_path: Path, b1: dict | None, b2: dict | None, *, wells1=("A01", "B02"), wells2=("A01", "C03")) -> None:
    for name, wells, block in (("d1", wells1, b1), ("d2", wells2, b2)):
        build_dataset(tmp_path / name, wells=list(wells), timepoints=["0h", "24h"],
                      info_extra={"field_quality": block} if block is not None else None)


def _concatenate(tmp_path: Path):
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "out_ds", gap_hours=24.0)
    lines: list[str] = []
    summary = apply.execute_plan(plan, lines.append)
    info = json.loads((tmp_path / "out_ds" / "out" / "pipeline_info.json").read_text())
    return plan, summary, lines, info


def test_two_blocks_are_added_by_kind_and_channel_with_the_second_on_its_new_timepoints(tmp_path):
    _pair(tmp_path, _ds1(), _ds2())
    _plan, _summary, _lines, info = _concatenate(tmp_path)
    block = info["field_quality"]
    assert block["uncorrected"] == {"flatfield": {"DAPI": 3}, "background": {"GFP": 2},
                                    "vignette": {"GFP": 1}, "segmentation_input": {"DAPI": 1}}
    assert block["measured"] == 8 and block["measured_of"] == 8 and block["partial_wells"] == []
    assert sorted(block["wells"]) == ["A01", "B02", "C03"]
    # A01 holds both datasets' fields, the second's on the timepoints the images now carry.
    assert [f["timepoint"] for f in block["wells"]["A01"]["fields"]] == ["0h", "24h", "48h", "72h"]
    assert block["wells"]["A01"]["measured"] == 4 and block["wells"]["A01"]["measured_of"] == 4
    assert "record_notes" not in block


def test_a_block_only_dataset_2_has_is_carried_and_dataset_1_is_named_as_unrecorded(tmp_path):
    _pair(tmp_path, None, _ds2())
    plan, summary, lines, info = _concatenate(tmp_path)
    block = info["field_quality"]
    assert block["uncorrected"] == {"flatfield": {"DAPI": 2}, "vignette": {"GFP": 1}, "segmentation_input": {"DAPI": 1}}
    assert block["measured"] == 4
    note = NOT_RECORDED.format(who="dataset 1 (d1)")
    assert block["record_notes"] == [note]
    assert note in fqr.summarize(block)
    assert note in summary and f"Note: {plan.field_quality_warning}" in lines


def test_a_clean_dataset_1_does_not_hide_dataset_2_s_uncorrected_frames(tmp_path):
    clean = _block(A01=_record("A01", ["0h", "24h"], [{}, {}]))
    dirty = _block(A01=_record("A01", ["0h", "24h"], [{"flatfield": ["DAPI"]}, {}]))
    _pair(tmp_path, clean, dirty, wells1=("A01",), wells2=("A01",))
    _plan, summary, _lines, info = _concatenate(tmp_path)
    assert info["field_quality"]["uncorrected"] == {"flatfield": {"DAPI": 1}}
    assert "NOT CORRECTED: flat-field correction was requested and not applied to DAPI on 1 field frame(s)." in summary


def test_only_dataset_1_has_a_block_so_the_result_says_dataset_2_is_unrecorded(tmp_path):
    _pair(tmp_path, _ds1(), None)
    _plan, summary, _lines, info = _concatenate(tmp_path)
    assert info["field_quality"]["uncorrected"] == {"flatfield": {"DAPI": 1}, "background": {"GFP": 2}}
    assert info["field_quality"]["record_notes"] == [NOT_RECORDED.format(who="dataset 2 (d2)")]
    assert NOT_RECORDED.format(who="dataset 2 (d2)") in summary


def test_neither_dataset_with_a_block_makes_none_and_two_clean_ones_warn_of_nothing(tmp_path):
    _pair(tmp_path, None, None)
    plan, _summary, _lines, info = _concatenate(tmp_path)
    assert "field_quality" not in info and plan.field_quality_warning is None
    clean = _block(A01=_record("A01", ["0h", "24h"], [{}, {}]))
    _pair(tmp_path / "c", clean, clean, wells1=("A01",), wells2=("A01",))
    plan = cc.build_merge_plan(tmp_path / "c" / "d1", tmp_path / "c" / "d2", tmp_path / "c" / "out_ds", gap_hours=24.0)
    assert plan.field_quality_warning is None
    assert plan.merged_info["field_quality"]["measured"] == 4


def test_a_partly_measured_well_keeps_its_missing_fields_and_is_warned_of():
    partial = _record("A01", ["0h"], [{}])
    partial["measured_of"] = 3
    combined = fqr.combine_blocks([("one", _block(A01=partial)), ("two", _block(A01=_record("A01", ["48h"], [{}])))])
    assert combined["wells"]["A01"]["measured"] == 2 and combined["wells"]["A01"]["measured_of"] == 4
    assert fqr.shortfall_warning(combined).startswith("FIELD QUALITY PARTIAL: 2 of 4 field(s) measured")


def test_a_field_held_by_both_is_counted_once():
    one = _block(A01=_record("A01", ["0h", "24h"], [{}, {}]))
    two = _block(A01=_record("A01", ["24h", "48h"], [{"flatfield": ["DAPI"]}, {}]))
    combined = fqr.combine_blocks([("one", one), ("two", two)])
    assert combined["measured"] == 3 and combined["measured_of"] == 3
    assert combined["uncorrected"] == {"flatfield": {"DAPI": 1}}


def test_a_block_without_per_field_entries_is_not_read_as_clean():
    totals_only = {"wells": {}, "measured": 6, "measured_of": 6, "uncorrected": {"flatfield": {"DAPI": 4}}}
    combined = fqr.combine_blocks([("one", _ds2()), ("two", totals_only)])
    assert combined["record_notes"] == [
        "NOT RECORDED: two's field-quality record has no per-field entries to combine, so these figures do not include "
        "its fields. Its record listed a requested correction not applied to DAPI."]
    assert combined["measured"] == 4


def test_an_earlier_note_survives_a_further_combination():
    first = fqr.combine_blocks([("one", _ds1()), ("two", None)])
    again = fqr.combine_blocks([("first", first), ("three", None)])
    assert again["record_notes"] == [NOT_RECORDED.format(who="two"), NOT_RECORDED.format(who="three")]
    twice = fqr.combine_blocks([("a", first), ("b", first)])
    assert twice["record_notes"] == [NOT_RECORDED.format(who="two")]


def test_records_that_do_not_hold_the_fields_they_count_are_not_combined():
    short = _record("A01", ["0h"], [{}])
    short["measured"] = short["measured_of"] = 3
    combined = fqr.combine_blocks([("one", _ds2()), ("two", {"wells": {"A01": short}, "measured": 3})])
    assert combined["measured"] == 4 and combined["record_notes"][0].startswith("NOT RECORDED: two's")


def test_clean_figures_with_a_note_are_still_warned_of():
    clean = _block(A01=_record("A01", ["0h"], [{}]))
    note = NOT_RECORDED.format(who="two")
    assert note in fqr.shortfall_warning(fqr.combine_blocks([("one", clean), ("two", None)]))
    assert fqr.shortfall_warning(clean) is None


def test_an_in_place_addition_leaves_dataset_1_s_record_saying_what_it_said(tmp_path):
    build_dataset(tmp_path / "d1", wells=["A01"], timepoints=["0h", "24h"], info_extra={"field_quality": _ds1()})
    d2 = tmp_path / "d2" / "in"
    d2.mkdir(parents=True)
    import zipfile
    with zipfile.ZipFile(d2 / "A01.zip", "w") as zf:
        for tp in ("0h", "24h"):
            for channel in ("GFP", "nir"):
                zf.writestr(f"exp_{channel}_A01_F001_{tp}.tif", b"new")
    plan = in_place.build_append_plan(tmp_path / "d1", tmp_path / "d2", gap_hours=24.0)
    in_place.append_in_place(plan, lambda _l: None)
    block = json.loads((tmp_path / "d1" / "out" / "pipeline_info.json").read_text())["field_quality"]
    assert block["uncorrected"] == {"flatfield": {"DAPI": 1}, "background": {"GFP": 2}}


def test_the_page_s_run_shows_the_warning(qapp, tmp_path):
    from datasets.concatenate.controller import ConcatenateController
    from tests._datasets_worker import run_worker_to_completion

    _pair(tmp_path, None, _ds2())
    ctrl = ConcatenateController(on_open_in_review=lambda _p: None)
    page = ctrl.page
    shown: list[str] = []
    original = page.append_log
    page.append_log = lambda text: (shown.append(text), original(text))
    for field, path in ((page._ds1_field, "d1"), (page._ds2_field, "d2"), (page._dest_field, "made")):
        field.set_path(str(tmp_path / path))
        field.changed.emit()
    page._gap_edit.setText("24h")
    page._run_btn.click()
    run_worker_to_completion(ctrl)
    assert ctrl._last_result[0] is True
    note = NOT_RECORDED.format(who="dataset 1 (d1)")
    assert any(line.startswith("Note: Field quality: 4 field(s)") and note in line for line in shown), shown
    assert note in ctrl._last_result[1]
    ctrl.shutdown()


def test_the_agent_s_notes_carry_the_warning(tmp_path):
    from datasets.concatenate.agent_concatenate import Concatenate

    _pair(tmp_path, None, _ds2())
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "out_ds", gap_hours=24.0)
    agent = Concatenate.__new__(Concatenate)
    agent.plan, agent.sources = plan, []
    assert plan.field_quality_warning in agent.notes()


# ── merge plates answers the same question the same way ──────────────────────
def _merge(tmp_path: Path):
    plan = mpc.build_plate_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "merged",
                                      well_map={"A01": "D04", "C03": "C03"})
    lines: list[str] = []
    summary = merge_apply.execute_plan(plan, lines.append)
    info = json.loads((tmp_path / "merged" / "out" / "pipeline_info.json").read_text())
    return plan, summary, lines, info


def test_merged_plates_hold_both_records_under_the_wells_they_are_now(tmp_path):
    _pair(tmp_path, _ds1(), _ds2())
    plan, summary, lines, info = _merge(tmp_path)
    block = info["field_quality"]
    assert sorted(block["wells"]) == ["A01", "B02", "C03", "D04"]
    assert block["wells"]["D04"]["well"] == "D04"
    assert block["wells"]["D04"]["fields"] == _ds2()["wells"]["A01"]["fields"]
    assert block["uncorrected"] == {"flatfield": {"DAPI": 3}, "background": {"GFP": 2},
                                    "vignette": {"GFP": 1}, "segmentation_input": {"DAPI": 1}}
    assert block["measured"] == 8
    assert plan.field_quality_warning in summary and f"Note: {plan.field_quality_warning}" in lines
    assert "field quality" not in summary.replace("Field quality:", "")


def test_merged_plates_name_the_plate_that_has_no_record(tmp_path):
    _pair(tmp_path, _ds1(), None)
    plan, summary, _lines, info = _merge(tmp_path)
    assert info["field_quality"]["record_notes"] == [NOT_RECORDED.format(who="d2")]
    assert NOT_RECORDED.format(who="d2") in summary
    assert plan.blocks_warning is None
    from datasets.merge_plates.agent_merge import MergePlates
    agent = MergePlates.__new__(MergePlates)
    agent.plan = plan
    assert plan.field_quality_warning in agent.notes()


def test_merged_plates_with_no_record_at_all_make_none(tmp_path):
    _pair(tmp_path, None, None)
    plan, summary, _lines, info = _merge(tmp_path)
    assert "field_quality" not in info and plan.field_quality_warning is None


# ── the note survives what rewrites the block afterwards ─────────────────────
@pytest.mark.parametrize("fetched", [{"wells": {}}, None])
def test_a_remote_fetch_keeps_the_note(tmp_path, fetched):
    prior = fqr.combine_blocks([("one", _ds1()), ("two", None)])
    info_path = tmp_path / "pipeline_info.json"
    info_path.write_text(json.dumps({"field_quality": fetched} if fetched else {}))
    assert fqr.merge_fetched_field_quality(info_path, prior, incremental=True)
    block = json.loads(info_path.read_text())["field_quality"]
    assert block["record_notes"] == [NOT_RECORDED.format(who="two")]


def test_a_fetch_that_holds_the_same_wells_but_no_note_still_writes_it(tmp_path):
    prior = fqr.combine_blocks([("one", _ds1()), ("two", None)])
    info_path = tmp_path / "pipeline_info.json"
    info_path.write_text(json.dumps({"field_quality": fqr.block_of(prior["wells"])}))
    assert fqr.merge_fetched_field_quality(info_path, prior)
    assert json.loads(info_path.read_text())["field_quality"]["record_notes"] == prior["record_notes"]
    assert not fqr.merge_fetched_field_quality(info_path, prior)


def test_an_incremental_run_keeps_the_note_and_says_it_in_the_log(tmp_path, caplog):
    clean = _block(A01=_record("A01", ["0h", "24h"], [{}, {}]), B02=_record("B02", ["0h", "24h"], [{}, {}]))
    prior = fqr.combine_blocks([("one", clean), ("two", None)])
    info_path = tmp_path / "pipeline_info.json"
    info_path.write_text("{}")
    fqr.write_well_field_quality(tmp_path, "C03", fields=[{"fov": "F001", "timepoint": "48h"}], measured_of=1)
    from pipeline.io import _safe_atomic_text_write
    import logging
    fqr.finalize_field_quality(tmp_path, info_path, atomic_writer=_safe_atomic_text_write,
                               log=logging.getLogger("t"), prior_block=prior)
    block = json.loads(info_path.read_text())["field_quality"]
    assert block["record_notes"] == prior["record_notes"] and block["measured"] == 5
    assert [r.levelname for r in caplog.records if "NOT RECORDED" in r.getMessage()] == ["WARNING"]
