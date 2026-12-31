"""A subset's field-quality block describes the subset, or says that it cannot.

Every well carries a different number of fields and a different count of uncorrected frames, so the source's totals,
the totals of the wells kept and those of a timepoint or field cut are all different numbers.
"""

from __future__ import annotations

import json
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
    assert plan.field_quality_warning is None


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


def test_a_part_measured_well_stays_part_measured_after_a_cut(tmp_path):
    records = {w: _record(w) for w in WELLS}
    records["A01"]["measured_of"] = 6
    *_, block = _subset(tmp_path, sc.SubsetFilter(wells=frozenset({"A01"}), timepoint_labels=frozenset({"24h"})),
                        fqr.block_of(records))
    assert block["wells"]["A01"]["measured"] == 2 and block["wells"]["A01"]["measured_of"] == 4
    assert block["partial_wells"] == ["A01"]


def test_a_cut_that_holds_no_measured_field_of_a_well_drops_the_well():
    block = fqr.block_of({"A01": _record("A01")})
    assert fqr.narrow_block(block, keep_well=lambda w: True, keep_field=lambda f: False) is None


def test_a_kept_well_the_source_never_measured_leaves_no_block(tmp_path):
    *_, block = _subset(tmp_path, _wells("A01"), fqr.block_of({"A06": _record("A06")}))
    assert block is None


STALE = {"wells": {}, "measured": 24, "measured_of": 24, "uncorrected": {"flatfield": {"DAPI": 10, "GFP": 1}}}
NOTE = ("NOT NARROWED: the field-quality record of the source plate has no per-field entries to cut to this subset, so "
        "this dataset has no field-quality figures of its own. The source plate's record listed a requested correction "
        "not applied to DAPI, GFP.")


def test_totals_that_cannot_be_cut_are_not_kept_and_the_tool_says_so(tmp_path):
    plan, summary, lines, block = _subset(tmp_path, _wells("A01"), STALE)
    assert block["record_notes"] == [NOTE]
    assert block["measured"] == 0 and "uncorrected" not in block
    assert fqr.summarize(block) == NOTE
    assert plan.field_quality_warning == NOTE and f"Note: {NOTE}" in lines and summary.endswith(NOTE)


def test_review_shows_no_markers_or_findings_for_a_block_with_no_field(tmp_path):
    from types import SimpleNamespace

    from review.core.dataset_state import DatasetState
    from review.features.home.controller import _plate_has_focus
    from review.features.home.triage.collect import _field_quality_rows

    dataset = DatasetState()
    dataset.pipeline_info = {"field_quality": fqr.narrow_block(STALE, keep_well=lambda w: True)}
    dataset.summaries = {}
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=dataset))
    assert _field_quality_rows(ctx) == [] and _plate_has_focus(ctx) is False


def test_review_says_the_record_was_not_cut_rather_than_predating(tmp_path):
    from types import SimpleNamespace

    from review.core.dataset_state import DatasetState

    block = fqr.narrow_block(STALE, keep_well=lambda w: True)
    dataset = DatasetState()
    dataset.pipeline_info = {"field_quality": block}
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=dataset))
    assert field_quality_status(ctx) == (NOTE, "problem")
    from review.data.field_quality_cache import flagged_fields

    assert flagged_fields(ctx) == (set(), NOTE)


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
    assert f"Note: {NOTE}" in shown and ctrl._last_result[1].endswith(NOTE)
    ctrl.shutdown()


def test_the_agent_s_notes_carry_the_warning(tmp_path):
    from datasets.subset.agent_subset import Subset

    agent = Subset.__new__(Subset)
    agent.plan = sc.build_subset_plan(_source(tmp_path, STALE), tmp_path / "cut", _wells("A01"))
    agent.request = type("R", (), dict.fromkeys(("wells", "timepoints", "fovs", "channels", "z_plane_indices"), 1))()
    agent.here = tmp_path / "src"
    agent.filter = agent.plan.filt
    assert NOTE in agent.notes()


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
