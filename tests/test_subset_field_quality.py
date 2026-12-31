"""A subset's field-quality block describes the subset, or says that it cannot.

Every well carries a different number of fields and a different count of uncorrected frames, so the source's totals,
the totals of the wells kept and those of a timepoint or field cut are all different numbers.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from datasets.subset import apply, subset_compute as sc
from pipeline import field_quality_record as fqr
from review.data.field_quality_cache import field_quality_status
from tests.fixtures.dataset_builder import build_dataset

WELLS = ["A01", "A02", "A03", "A04", "A05", "A06"]
TPS = ["0h", "24h"]
FOVS = ["F001", "F002"]
#: Well -> how many of its four fields (two fovs at each of two timepoints) were not flat-field corrected.
UNCORRECTED = {"A01": 0, "A02": 0, "A03": 1, "A04": 2, "A05": 3, "A06": 4}


def _record(well: str) -> dict:
    fields = [{"fov": fov, "timepoint": tp} for tp in TPS for fov in FOVS]
    for field in fields[:UNCORRECTED[well]]:
        field["uncorrected"] = {"flatfield": ["DAPI"]}
    return {"well": well, "fields": fields, "measured": 4, "measured_of": 4}


def _source(tmp_path: Path, block: dict | None = None) -> Path:
    block = block or fqr.block_of({w: _record(w) for w in WELLS})
    return build_dataset(tmp_path / "src", wells=WELLS, timepoints=TPS, fovs=FOVS, info_extra={"field_quality": block})


def _subset(tmp_path: Path, filt: sc.SubsetFilter, block: dict | None = None):
    plan = sc.build_subset_plan(_source(tmp_path, block), tmp_path / "cut", filt)
    lines: list[str] = []
    summary = apply.execute_plan(plan, lines.append)
    info = json.loads((tmp_path / "cut" / "out" / "pipeline_info.json").read_text())
    return plan, summary, lines, info.get("field_quality")


def _wells(*names: str) -> sc.SubsetFilter:
    return sc.SubsetFilter(wells=frozenset(names))


def test_the_block_holds_the_kept_wells_exactly(tmp_path):
    plan, _summary, _lines, block = _subset(tmp_path, _wells("A02", "A04"))
    assert sorted(block["wells"]) == ["A02", "A04"]
    assert block["wells"]["A04"] == _record("A04")
    assert block["measured"] == 8 and block["measured_of"] == 8
    assert block["uncorrected"] == {"flatfield": {"DAPI": 2}}
    assert plan.field_quality_warning == fqr.summarize(block)


def test_keeping_no_uncorrected_well_leaves_no_shortfall(tmp_path):
    *_, block = _subset(tmp_path, _wells("A01", "A02"))
    assert "uncorrected" not in block and block["measured"] == 8
    assert fqr.summarize(block) == "Field quality: 8 field(s) measured across 2 well(s)."


def test_keeping_only_the_uncorrected_wells_keeps_all_of_it(tmp_path):
    *_, block = _subset(tmp_path, _wells("A03", "A04", "A05", "A06"))
    assert block["uncorrected"] == {"flatfield": {"DAPI": 10}} and block["measured"] == 16


@pytest.mark.parametrize("filt, measured, uncorrected", [
    # The first UNCORRECTED fields in (timepoint, fov) order are the ones not corrected.
    (sc.SubsetFilter(wells=frozenset({"A04", "A05"}), timepoint_labels=frozenset({"24h"})), 4, 1),
    (sc.SubsetFilter(wells=frozenset({"A04", "A05"}), fovs=frozenset({"F002"})), 4, 2),
    (sc.SubsetFilter(wells=frozenset({"A06"}), timepoint_labels=frozenset({"0h"}), fovs=frozenset({"F001"})), 1, 1),
])
def test_a_timepoint_or_field_cut_narrows_the_fields(tmp_path, filt, measured, uncorrected):
    *_, block = _subset(tmp_path, filt)
    assert block["measured"] == measured == block["measured_of"]
    assert block["uncorrected"] == {"flatfield": {"DAPI": uncorrected}}


def test_a_part_measured_well_lacks_only_what_the_subset_s_images_show(tmp_path):
    records = {w: _record(w) for w in WELLS}
    records["A01"]["measured_of"] = 6         # the images hold four fields, all measured: two are not in this cut
    *_, block = _subset(tmp_path, sc.SubsetFilter(wells=frozenset({"A01"}), timepoint_labels=frozenset({"24h"})),
                        fqr.block_of(records))
    assert block["wells"]["A01"]["measured"] == 2 and block["wells"]["A01"]["measured_of"] == 2


def test_a_well_cut_to_fields_never_measured_is_said_to_be_partial(tmp_path):
    record = {"well": "A01", "fields": [{"fov": "F001", "timepoint": "0h"}, {"fov": "F002", "timepoint": "0h"}],
              "measured": 2, "measured_of": 4}
    plan, _summary, _lines, block = _subset(
        tmp_path, sc.SubsetFilter(wells=frozenset({"A01"}), timepoint_labels=frozenset({"24h"})),
        fqr.block_of({"A01": record}))
    assert block["wells"]["A01"]["measured"] == 0 and block["wells"]["A01"]["measured_of"] == 2
    said = fqr.summarize(block)
    assert said.startswith("FIELD QUALITY PARTIAL: 0 of 2 field(s)") and plan.field_quality_warning == said
    from review.data.field_quality_cache import flagged_fields
    from review.features.home.controller import _plate_has_focus
    from review.features.home.triage.collect import _field_quality_rows

    ctx = _ctx(block)
    assert field_quality_status(ctx) == (said, "problem") and flagged_fields(ctx) == (set(), said)
    assert _field_quality_rows(ctx) == [] and _plate_has_focus(ctx) is False


def test_a_well_with_no_images_to_count_from_is_said_to_be_an_upper_bound(tmp_path):
    records = {w: _record(w) for w in WELLS}
    records["A01"]["measured_of"] = 6
    src = _source(tmp_path, fqr.block_of(records))
    for held in (src / "in").glob("A01*"):
        held.unlink() if held.is_file() else shutil.rmtree(held)
    plan = sc.build_subset_plan(src, tmp_path / "cut",
                                sc.SubsetFilter(wells=frozenset({"A01"}), timepoint_labels=frozenset({"24h"})))
    block = plan.merged_info["field_quality"]
    assert block["wells"]["A01"]["measured_of"] == 4 and "UPPER BOUND: well A01" in fqr.block_notes(block)[0]


def test_where_the_images_cannot_be_listed_the_missing_count_is_called_an_upper_bound():
    record = _record("A01")
    record["measured_of"] = 6
    block = fqr.narrow_block(fqr.block_of({"A01": record}), keep_well=lambda w: True,
                             keep_field=lambda f: f["timepoint"] == "24h", holds={"A01": ["24h"]}, name="cut")
    assert block["wells"]["A01"]["measured_of"] == 4
    assert fqr.block_notes(block) == ["UPPER BOUND: well A01 of cut may lack fewer fields than stated, because which "
                                      "of its unmeasured fields were cut away is not known."]


def test_an_upper_bound_on_a_record_spelled_a1_covers_the_timepoints_of_well_a01():
    record = {**_record("A01"), "measured_of": 6}
    block = fqr.narrow_block(fqr.block_of({"A1": record}), keep_well=lambda w: True,
                             keep_field=lambda f: f["fov"] == "F001", holds={"A01": TPS}, name="cut")
    assert block["record_notes"][0]["covers"] == {"A1": TPS}


def _ctx(block):
    from types import SimpleNamespace

    from review.core.dataset_state import DatasetState

    dataset = DatasetState()
    dataset.pipeline_info = {"field_quality": block}
    dataset.summaries = {}
    return SimpleNamespace(state=SimpleNamespace(dataset=dataset))


def _half_recorded(**kw) -> dict:
    record = {"well": "A01", "fields": [
        {"fov": str(n), "timepoint": "0h", "focus": 0.4 + n / 1000, **kw} for n in range(8)],
              "measured": 8, "measured_of": 8}
    return fqr.combine_blocks([("one", fqr.block_of({"A01": record}), {}, ()), ("two", None, {"B02": ["0h"]}, ())])


@pytest.mark.parametrize("block", [
    _half_recorded(),
    fqr.block_of({"A01": {"well": "A01", "measured": 8, "measured_of": 8, "fields": [
        {"fov": str(n), "timepoint": "0h", "focus": 0.4 + n / 1000, "uncorrected": {"flatfield": ["DAPI"]}}
        for n in range(8)]}}),
])
def test_review_does_not_call_a_record_with_gaps_clean(block):
    from review.data.field_quality_cache import flagged_fields

    text, register = field_quality_status(_ctx(block))
    assert text == "All 8 measured fields look like the rest of the plate." + fqr.gaps_text(block)
    assert fqr.gaps_text(block) and register == "problem"
    assert flagged_fields(_ctx(block)) == (set(), fqr.summarize(block))


def test_a_refusal_to_score_and_a_missing_well_keep_the_gaps():
    block = _half_recorded()
    block["wells"]["C03"] = {"well": "C03", "fields": [], "measured": 0, "measured_of": 1}
    block["partial_wells"] = ["C03"]
    text, _ = field_quality_status(_ctx(block))
    assert "Only partly measured: C03." in text and "NOT RECORDED: two" in text
    block["wells"]["A01"]["measured_of"] = 9
    block["partial_wells"] = ["A01", "C03"]
    text, _ = field_quality_status(_ctx(block))
    assert "partly measured: A01" in text and "NOT RECORDED: two" in text


@pytest.mark.parametrize("filt, notes", [
    (_wells("A01"), []),                                       # every unrecorded well cut away
    (_wells("A02"), [1]),
    (sc.SubsetFilter(timepoint_labels=frozenset({"24h"})), []),  # every unrecorded timepoint cut away
    (sc.SubsetFilter(timepoint_labels=frozenset({"0h"})), [1]),
])
def test_a_note_follows_what_it_covers_through_a_cut(tmp_path, filt, notes):
    block = fqr.combine_blocks([("one", fqr.block_of({"A01": _record("A01")}), {}, ()), ("two", None, {"A02": ["0h"]}, ())])
    plan, _summary, _lines, cut = _subset(tmp_path, filt, block)
    assert len(fqr.block_notes(cut)) == len(notes)
    if notes:
        assert fqr.block_notes(cut)[0] in plan.field_quality_warning


def test_a_note_follows_the_fields_of_view_a_cut_keeps(tmp_path):
    block = fqr.combine_blocks([("one", fqr.block_of({"A01": _record("A01")}), {}, ()),
                                ("two", None, {"A02": ["0h"]}, ("F001", "F002"))])
    *_, cut = _subset(tmp_path, sc.SubsetFilter(fovs=frozenset({"F002"})), block)
    assert [n["fovs"] for n in cut["record_notes"]] == [["F002"]]


def test_a_block_left_with_only_a_note_keeps_it():
    block = fqr.combine_blocks([("one", fqr.block_of({"A01": _record("A01")}), {}, ()), ("two", None, {"B02": []}, ())])
    cut = fqr.narrow_block(block, keep_well=lambda w: w == "B02", holds={"B02": []}, name="cut")
    assert cut["wells"] == {} and fqr.block_notes(cut) == fqr.block_notes(block)


def test_a_record_spelled_a1_is_kept_with_well_a01(tmp_path):
    *_, block = _subset(tmp_path, _wells("A01"), fqr.block_of({"A1": _record("A01")}))
    assert sorted(block["wells"]) == ["A1"] and block["measured"] == 4


def test_a_cut_that_holds_no_measured_field_of_a_well_drops_the_well():
    block = fqr.block_of({"A01": _record("A01")})
    assert fqr.narrow_block(block, keep_well=lambda w: True, keep_field=lambda f: False, holds={"A01": []}, name="cut") is None


def test_a_kept_well_the_source_never_measured_leaves_no_block(tmp_path):
    *_, block = _subset(tmp_path, _wells("A01"), fqr.block_of({"A06": _record("A06")}))
    assert block is None


STALE = {"wells": {}, "measured": 24, "measured_of": 24, "uncorrected": {"flatfield": {"DAPI": 10, "GFP": 1}}}


def _note(name) -> str:
    return (f"NOT NARROWED: the field-quality record that {name} was cut from has no per-field entries, so it could not "
            f"be cut, and no figures are held for {name}. That record listed a requested correction not applied to "
            "DAPI, GFP.")


def test_totals_that_cannot_be_cut_are_not_kept_and_the_tool_says_so(tmp_path):
    plan, summary, lines, block = _subset(tmp_path, _wells("A01"), STALE)
    note = _note("cut")
    assert fqr.block_notes(block) == [note]
    assert block["measured"] == 0 and "uncorrected" not in block
    assert fqr.summarize(block) == note
    assert plan.field_quality_warning == note and f"Note: {note}" in lines and summary.endswith(note)


def _uncut() -> dict:
    return fqr.narrow_block(STALE, keep_well=lambda w: True, holds={"A01": ["0h"]}, name="cut")


def test_review_shows_no_markers_or_findings_for_a_block_with_no_field():
    from review.features.home.controller import _plate_has_focus
    from review.features.home.triage.collect import _field_quality_rows

    ctx = _ctx(_uncut())
    assert _field_quality_rows(ctx) == [] and _plate_has_focus(ctx) is False


def test_review_says_the_record_was_not_cut_rather_than_predating():
    from review.data.field_quality_cache import flagged_fields

    ctx = _ctx(_uncut())
    assert field_quality_status(ctx) == (_note("cut"), "problem")
    assert flagged_fields(ctx) == (set(), _note("cut"))


def test_the_page_s_run_shows_the_warning(qapp, tmp_path):
    from datasets.subset.controller import SubsetController
    from tests._datasets_worker import run_worker_to_completion

    _source(tmp_path, STALE)
    ctrl = SubsetController()
    page = ctrl.page
    shown: list[str] = []
    original = page.append_log
    page.append_log = lambda text: (shown.append(text), original(text))
    page.set_source_path(str(tmp_path / "src"))
    page.set_destination_path(str(tmp_path / "cut"))
    page._run_btn.click()
    run_worker_to_completion(ctrl)
    assert ctrl._last_result[0] is True, shown
    assert f"Note: {_note('cut')}" in shown and ctrl._last_result[1].endswith(_note("cut"))
    ctrl.shutdown()


def test_the_agent_s_notes_carry_the_warning(tmp_path):
    from datasets.subset.agent_subset import Subset

    agent = Subset.__new__(Subset)
    agent.plan = sc.build_subset_plan(_source(tmp_path, STALE), tmp_path / "cut", _wells("A01"))
    agent.request = type("R", (), dict.fromkeys(("wells", "timepoints", "fovs", "channels", "z_plane_indices"), 1))()
    agent.here = tmp_path / "src"
    agent.filter = agent.plan.filt
    assert _note("cut") in agent.notes()


def test_an_in_place_cut_of_an_analysed_dataset_is_refused(tmp_path):
    with pytest.raises(sc.SubsetError, match="only for a dataset that has not been analysed"):
        sc.build_subset_plan(_source(tmp_path), "", _wells("A01"), in_place=True)


def test_a_source_with_no_block_makes_none(tmp_path):
    build_dataset(tmp_path / "src", wells=["A01"], timepoints=TPS)
    plan = sc.build_subset_plan(tmp_path / "src", tmp_path / "cut", _wells("A01"))
    assert "field_quality" not in plan.merged_info and plan.field_quality_warning is None


def test_a_block_that_is_no_object_is_dropped(tmp_path):
    build_dataset(tmp_path / "src", wells=["A01"], timepoints=TPS, info_extra={"field_quality": "garbled"})
    plan = sc.build_subset_plan(tmp_path / "src", tmp_path / "cut", _wells("A01"))
    assert "field_quality" not in plan.merged_info and plan.field_quality_warning is None
