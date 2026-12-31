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


HELD = {"A01": ["0h", "24h"]}


def _combine(*parts):
    """``(name, block)`` pairs, each source holding A01 at two timepoints no block here has measured."""
    return fqr.combine_blocks([(name, block, {"Z09": ["0h"]}, ()) for name, block in parts])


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
    note = NOT_RECORDED.format(who="d1")
    assert fqr.block_notes(block) == [note]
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
    assert fqr.block_notes(info["field_quality"]) == [NOT_RECORDED.format(who="d2")]
    assert NOT_RECORDED.format(who="d2") in summary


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
    combined = _combine(("one", _block(A01=partial)), ("two", _block(A01=_record("A01", ["48h"], [{}]))))
    assert combined["wells"]["A01"]["measured"] == 2 and combined["wells"]["A01"]["measured_of"] == 4
    assert fqr.shortfall_warning(combined).startswith("FIELD QUALITY PARTIAL: 2 of 4 field(s) measured")


def test_a_field_held_by_both_is_counted_once():
    one = _block(A01=_record("A01", ["0h", "24h"], [{}, {}]))
    two = _block(A01=_record("A01", ["24h", "48h"], [{"flatfield": ["DAPI"]}, {}]))
    combined = _combine(("one", one), ("two", two))
    assert combined["measured"] == 3 and combined["measured_of"] == 3
    assert combined["uncorrected"] == {"flatfield": {"DAPI": 1}}


def test_a_block_without_per_field_entries_is_not_read_as_clean():
    totals_only = {"wells": {}, "measured": 6, "measured_of": 6, "uncorrected": {"flatfield": {"DAPI": 4}}}
    combined = _combine(("one", _ds2()), ("two", totals_only))
    assert fqr.block_notes(combined) == [
        "NOT RECORDED: the field-quality record of two has no per-field entries, so these figures do not include its "
        "fields. That record listed a requested correction not applied to DAPI."]
    assert combined["measured"] == 4


def test_an_earlier_note_survives_a_further_combination():
    first = _combine(("one", _ds1()), ("two", None))
    again = _combine(("first", first), ("three", None))
    assert fqr.block_notes(again) == [NOT_RECORDED.format(who="two"), NOT_RECORDED.format(who="three")]
    twice = _combine(("a", first), ("b", first))
    assert fqr.block_notes(twice) == [NOT_RECORDED.format(who="two")]


def test_records_that_do_not_hold_the_fields_they_count_are_not_combined():
    short = _record("A01", ["0h"], [{}])
    short["measured"] = short["measured_of"] = 3
    combined = _combine(("one", _ds2()), ("two", {"wells": {"A01": short}, "measured": 3}))
    assert combined["measured"] == 4
    assert fqr.block_notes(combined)[0].startswith(
        "NOT RECORDED: the field-quality record of two has per-field entries that disagree with its totals")


def test_clean_figures_with_a_note_are_still_warned_of():
    clean = _block(A01=_record("A01", ["0h"], [{}]))
    note = NOT_RECORDED.format(who="two")
    assert note in fqr.shortfall_warning(_combine(("one", clean), ("two", None)))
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
    note = NOT_RECORDED.format(who="d1")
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
    assert info["plate_sources"] == [{"A01": ["0h", "24h"], "B02": ["0h", "24h"]},
                                     {"D04": ["0h", "24h"], "C03": ["0h", "24h"]}]
    assert block["uncorrected"] == {"flatfield": {"DAPI": 3}, "background": {"GFP": 2},
                                    "vignette": {"GFP": 1}, "segmentation_input": {"DAPI": 1}}
    assert block["measured"] == 8
    assert plan.field_quality_warning in summary and f"Note: {plan.field_quality_warning}" in lines
    assert "field quality" not in summary.replace("Field quality:", "")


def test_merged_plates_name_the_plate_that_has_no_record(tmp_path):
    _pair(tmp_path, _ds1(), None)
    plan, summary, _lines, info = _merge(tmp_path)
    assert fqr.block_notes(info["field_quality"]) == [NOT_RECORDED.format(who="d2")]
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
    prior = _combine(("one", _ds1()), ("two", None))
    info_path = tmp_path / "pipeline_info.json"
    info_path.write_text(json.dumps({"field_quality": fetched} if fetched else {}))
    assert fqr.merge_fetched_field_quality(info_path, prior, incremental=True)
    block = json.loads(info_path.read_text())["field_quality"]
    assert fqr.block_notes(block) == [NOT_RECORDED.format(who="two")]


def test_a_fetch_that_holds_the_same_wells_but_no_note_still_writes_it(tmp_path):
    prior = _combine(("one", _ds1()), ("two", None))
    info_path = tmp_path / "pipeline_info.json"
    info_path.write_text(json.dumps({"field_quality": fqr.block_of(prior["wells"])}))
    assert fqr.merge_fetched_field_quality(info_path, prior, incremental=True)
    assert json.loads(info_path.read_text())["field_quality"]["record_notes"] == prior["record_notes"]
    assert not fqr.merge_fetched_field_quality(info_path, prior, incremental=True)


def test_a_full_remote_run_that_measured_every_well_clears_the_note(tmp_path):
    held = {"A01": ["0h", "24h", "48h"], "B02": ["0h", "24h"]}
    prior = fqr.combine_blocks([("one", _ds1(), {}, ()), ("two", None, held, ())])
    info_path = tmp_path / "pipeline_info.json"
    fetched = _ds1()
    info_path.write_text(json.dumps({"field_quality": fetched}))
    assert not fqr.merge_fetched_field_quality(info_path, prior)
    assert "record_notes" not in json.loads(info_path.read_text())["field_quality"]


def test_a_note_in_the_fetched_block_about_a_well_not_measured_stays(tmp_path):
    fetched = _combine(("one", _ds1()), ("two", None))
    info_path = tmp_path / "pipeline_info.json"
    info_path.write_text(json.dumps({"field_quality": fetched}))
    fqr.merge_fetched_field_quality(info_path, _ds2(), incremental=True)
    block = json.loads(info_path.read_text())["field_quality"]
    assert fqr.block_notes(block) == [NOT_RECORDED.format(who="two")] and "C03" in block["wells"]


@pytest.mark.parametrize("incremental", [False, True])
def test_a_local_run_retires_what_it_measured(tmp_path, incremental):
    held = {"A01": ["0h", "24h"], "C03": ["48h"]}
    prior = fqr.combine_blocks([("one", _block(B02=_record("B02", ["0h"], [{}])), {}, ()), ("two", None, held, ())])
    info_path = tmp_path / "pipeline_info.json"
    info_path.write_text("{}")
    fqr.write_well_field_quality(tmp_path, "A01", fields=[{"fov": "F001", "timepoint": "0h"}], measured_of=1)
    from pipeline.io import _safe_atomic_text_write
    import logging
    fqr.finalize_field_quality(tmp_path, info_path, atomic_writer=_safe_atomic_text_write, log=logging.getLogger("t"),
                               prior_block=prior, incremental=incremental, replaced_wells=("A01", "C03"))
    covers = json.loads(info_path.read_text())["field_quality"]["record_notes"][0]["covers"]
    # A full --only_wells run measured A01 whole; C03 left no record. An incremental one added A01's 0h only.
    assert covers == ({"A01": ["24h"], "C03": ["48h"]} if incremental else {"C03": ["48h"]})
    fqr.write_well_field_quality(tmp_path, "A01", fields=[{"fov": "F001", "timepoint": "24h"}], measured_of=2)
    fqr.write_well_field_quality(tmp_path, "C03", fields=[{"fov": "F001", "timepoint": "48h"}], measured_of=1)
    fqr.finalize_field_quality(tmp_path, info_path, atomic_writer=_safe_atomic_text_write, log=logging.getLogger("t"),
                               prior_block=json.loads(info_path.read_text())["field_quality"])
    assert "record_notes" not in json.loads(info_path.read_text())["field_quality"]


def test_a_part_measured_well_does_not_retire_its_note():
    record = _record("A01", ["0h"], [{}])
    record["measured_of"] = 2
    block = fqr.combine_blocks([("one", _block(A01=record), {}, ()), ("two", None, {"A01": ["0h"]}, ())])
    assert fqr.block_notes(block) == [NOT_RECORDED.format(who="two")]


def test_an_incremental_run_keeps_the_note_and_says_it_in_the_log(tmp_path, caplog):
    clean = _block(A01=_record("A01", ["0h", "24h"], [{}, {}]), B02=_record("B02", ["0h", "24h"], [{}, {}]))
    prior = _combine(("one", clean), ("two", None))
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


# ── what a source does not hold is not counted ──────────────────────────────
def _stale_c01() -> dict:
    """A clean record of a plate cut to C01 by a Subset that kept the whole block: A01 is still listed."""
    return _block(A01=_record("A01", ["0h", "24h"], [{}, {}]), C01=_record("C01", ["0h", "24h"], [{}, {}]))


def test_a_stale_well_does_not_erase_the_other_plate_s_uncorrected_frames(tmp_path):
    dirty = _block(A01=_record("A01", ["0h", "24h"], [{"flatfield": ["DAPI"]}, {"flatfield": ["DAPI"]}]))
    _pair(tmp_path, dirty, _stale_c01(), wells1=("A01",), wells2=("C01",))
    plan = mpc.build_plate_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "merged")
    block = plan.merged_info["field_quality"]
    assert block["uncorrected"] == {"flatfield": {"DAPI": 2}} and block["measured"] == 4
    assert plan.field_quality_warning


def test_a_stale_well_is_not_counted_by_concatenate(tmp_path):
    _pair(tmp_path, _block(A01=_record("A01", ["0h", "24h"], [{}, {}])), _stale_c01(), wells1=("A01",), wells2=("C01",))
    *_, info = _concatenate(tmp_path)
    assert info["field_quality"]["measured"] == 4 and sorted(info["field_quality"]["wells"]) == ["A01", "C01"]


def test_a_stale_timepoint_is_not_counted():
    block = fqr.held_part(_block(A01=_record("A01", ["0h", "24h"], [{}, {}])), {"A01": ["24h"]}, "one")
    assert block["measured"] == 1 and block["wells"]["A01"]["fields"][0]["timepoint"] == "24h"


def test_a_stale_well_under_a_new_label_does_not_overwrite_another(tmp_path):
    other = _block(A01=_record("A01", ["0h", "24h"], [{"flatfield": ["DAPI"]}, {}]),
                   B01=_record("B01", ["0h", "24h"], [{}, {}]))
    _pair(tmp_path, _block(A02=_record("A02", ["0h", "24h"], [{}, {}])), other, wells1=("A02",), wells2=("A01",))
    plan = mpc.build_plate_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "merged", well_map={"A01": "B01"})
    block = plan.merged_info["field_quality"]
    assert sorted(block["wells"]) == ["A02", "B01"] and block["uncorrected"] == {"flatfield": {"DAPI": 1}}


def test_a_record_spelled_a1_belongs_to_well_a01_and_takes_its_new_label(tmp_path):
    record = _record("A1", ["0h", "24h"], [{}, {}])
    _pair(tmp_path, _block(A02=_record("A02", ["0h", "24h"], [{}, {}])), _block(A1=record),
          wells1=("A02",), wells2=("A01",))
    plan = mpc.build_plate_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "merged", well_map={"A01": "B01"})
    assert sorted(plan.merged_info["field_quality"]["wells"]) == ["A02", "B01"]


def test_plates_merged_again_stay_apart_even_with_the_same_folder_name(tmp_path):
    for n, well in enumerate(("A01", "B02", "C03")):
        _pair(tmp_path / str(n), _block(**{well: _record(well, ["0h", "24h"], [{}, {}])}), None, wells1=(well,),
              wells2=("H12",))
    first = mpc.build_plate_merge_plan(tmp_path / "0" / "d1", tmp_path / "1" / "d1", tmp_path / "m" / "d1")
    merge_apply.execute_plan(first, lambda _l: None)
    second = mpc.build_plate_merge_plan(tmp_path / "m" / "d1", tmp_path / "2" / "d1", tmp_path / "again")
    assert [sorted(p) for p in second.merged_info["plate_sources"]] == [["A01"], ["B02"], ["C03"]]


def test_two_unrecorded_folders_of_one_name_are_both_named(tmp_path):
    clean = _block(A01=_record("A01", ["0h", "24h"], [{}, {}]))
    _pair(tmp_path / "x", clean, None, wells1=("A01",), wells2=("B02",))
    _pair(tmp_path / "y", clean, None, wells1=("A01",), wells2=("C03",))
    for n, (first, second) in enumerate(((tmp_path / "x" / "d1", tmp_path / "x" / "d2"),
                                         (tmp_path / "m0", tmp_path / "y" / "d2"))):
        plan = mpc.build_plate_merge_plan(first, second, tmp_path / f"m{n}")
        merge_apply.execute_plan(plan, lambda _l: None)
    assert fqr.block_notes(plan.merged_info["field_quality"]) == [
        NOT_RECORDED.format(who="d2"), NOT_RECORDED.format(who="y/d2")]


def test_a_note_follows_its_wells_to_their_new_labels():
    block = fqr.combine_blocks([("one", _ds1(), {}, ()), ("two", None, {"Z09": ["0h"]}, ())])
    moved = fqr.relabel_block(block, well=lambda w: "D04" if w == "Z09" else w, timepoint=lambda t: f"{t}+")
    assert moved["record_notes"][0]["covers"] == {"D04": ["0h+"]}


def test_an_unknown_total_counts_the_fields_held():
    one = _record("A01", ["0h"], [{}])
    one["measured_of"] = 3
    two = _record("A01", ["24h", "48h"], [{}, {}])
    two["measured_of"] = None
    assert _combine(("one", _block(A01=one)), ("two", _block(A01=two)))["wells"]["A01"]["measured_of"] == 5


@pytest.mark.parametrize("change", [{"measured": 5}, {"uncorrected": {"flatfield": {"DAPI": 9}}}])
def test_totals_that_disagree_with_the_entries_are_not_rebuilt(change):
    assert not fqr.has_per_field_entries({**_ds1(), **change})
    assert fqr.has_per_field_entries(_ds1())


def test_a_field_with_an_unreadable_timepoint_keeps_it():
    info1 = {"available_timepoints": ["0h", "24h"], "field_quality": _block(A01=_record("A01", ["0h"], [{}]))}
    info2 = {"available_timepoints": ["0h"], "field_quality": _block(A01=_record("A01", [""], [{}]))}
    fmt, _ = cc.detect_timepoint_format(["0h", "24h"])
    fields = cc.merge_info(info1, info2, offset_hours=48, tp_format=fmt,
                           wells=({"A01"}, {"A01"}))["field_quality"]["wells"]["A01"]["fields"]
    assert [f["timepoint"] for f in fields] == ["0h", ""]


def test_a_raw_dataset_2_is_not_warned_of(tmp_path):
    build_dataset(tmp_path / "d1", wells=["A01"], timepoints=["0h", "24h"], info_extra={"field_quality": _ds1()})
    d2 = tmp_path / "d2" / "in"
    d2.mkdir(parents=True)
    import zipfile
    with zipfile.ZipFile(d2 / "A01.zip", "w") as zf:
        for tp in ("0h", "24h"):
            for channel in ("GFP", "nir"):
                zf.writestr(f"exp_{channel}_A01_F001_{tp}.tif", b"new")
    plan = cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "made", gap_hours=24.0)
    assert plan.ds2_raw and plan.field_quality_warning is None


def test_a_note_that_names_no_timepoint_is_not_retired_by_another_dataset_s_field():
    block = fqr.combine_blocks([("one", _ds1(), {}, ()), ("two", None, {"A01": []}, ())])
    assert fqr.block_notes(block) == [NOT_RECORDED.format(who="two")]


def test_a_note_stays_until_every_field_of_view_it_names_is_measured(tmp_path):
    prior = fqr.combine_blocks([("one", _block(B02=_record("B02", ["0h"], [{}])), {}, ()),
                                ("two", None, {"A01": ["48h"]}, ("001", "002"))])
    info_path = tmp_path / "pipeline_info.json"
    for fov, notes in (("9", 1), ("1", 1), ("2", 0)):
        record = {"well": "A01", "fields": [{"fov": fov, "timepoint": "48h"}], "measured": 1, "measured_of": 1}
        info_path.write_text(json.dumps({"field_quality": _block(A01=record)}))
        fqr.merge_fetched_field_quality(info_path, prior, incremental=True)
        prior = json.loads(info_path.read_text())["field_quality"]
        assert len(fqr.block_notes(prior)) == notes, fov


def test_the_fields_of_view_of_an_unrecorded_dataset_reach_its_note(tmp_path):
    _pair(tmp_path, _ds1(), None)
    fovs = json.loads((tmp_path / "d2" / "out" / "pipeline_info.json").read_text())["available_fovs"]
    assert fovs
    *_, info = _concatenate(tmp_path)
    assert info["field_quality"]["record_notes"][0]["fovs"] == fovs
    assert _merge(tmp_path)[3]["field_quality"]["record_notes"][0]["fovs"] == fovs


def test_a_note_cut_to_other_fields_of_view_goes():
    block = fqr.combine_blocks([("one", _ds1(), {}, ()), ("two", None, {"C03": ["0h"]}, ("1", "2"))])
    for kept, fovs in (("2", [["2"]]), ("3", [])):
        cut = fqr.narrow_block(block, keep_well=lambda _w: True, holds={}, name="cut", keep_fov=lambda f, k=kept: f == k)
        assert [n["fovs"] for n in cut.get("record_notes", [])] == fovs


def test_one_sentence_about_two_sets_of_fields_covers_both():
    parts = [("two", None, {"A01": ["48h"]}, ("1",)), ("two", None, {"B02": ["48h"]}, ("2",))]
    note, = fqr.combine_blocks([("one", _ds1(), {}, ()), *parts])["record_notes"]
    assert note["covers"] == {"A01": ["48h"], "B02": ["48h"]} and note["fovs"] == ["1", "2"]
    # Where one of them does not say which fields it covers, neither does the sentence.
    note, = fqr.combine_blocks([("one", _ds1(), {}, ()), parts[0], ("two", None, {"B02": ["48h"]}, ())])["record_notes"]
    assert "fovs" not in note


def test_an_upper_bound_carried_into_a_combined_dataset_names_its_own_dataset():
    record = _record("A01", ["0h", "24h"], [{}, {}])
    record["measured_of"] = 3
    block = fqr.held_part(_block(A01=record), {"A01": ["24h"]}, "day1")
    assert fqr.block_notes(block)[0].startswith("UPPER BOUND: well A01 of day1 may lack fewer fields")
    assert block["record_notes"][0]["covers"] == {"A01": ["24h"]}


def test_a_note_about_a_timepoint_the_dataset_no_longer_holds_goes():
    block = fqr.combine_blocks([("one", _ds1(), {}, ()), ("two", None, {"C03": ["0h", "24h"]}, ())])
    holds = {"A01": ["24h"], "C03": ["24h"]}
    assert fqr.held_part(block, holds, "one")["record_notes"][0]["covers"] == {"C03": ["24h"]}


@pytest.mark.parametrize("root, other, named, expected", [
    ("/a/x/day1", "/a/y/day2", None, "day1"),
    ("/a/x/day1", "/a/y/day1", None, "x/day1"),
    ("/a/x/day1", "/a/y/day2", "day1", "x/day1"),
    ("/a/x/day1", "/a/y/day2", "z/day1", "x/day1"),
    ("/a/x/day1", None, None, "day1"),
])
def test_a_dataset_is_named_by_its_folder_and_by_its_parent_only_where_two_agree(root, other, named, expected):
    info = {"field_quality": {"record_notes": [{"text": "t", "of": named, "covers": {}}]}} if named else {}
    assert fqr.dataset_name(root, other, info) == expected
