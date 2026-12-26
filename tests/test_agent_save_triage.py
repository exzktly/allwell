"""``save_triage``: the decisions of the QC Triage page made by an agent, judged by the dataset opened again from its files."""

from __future__ import annotations

import json

import pytest

from agent import open_windows
from agent.protocol import QcTriage, Refused, SaveTriage, encode_result, read_params
from review.features.home.triage import collect as tc
from review.features.home.triage import controller as tcc
from review.persistence import field_exclusions, triage_decisions
from review.persistence.registry import PersistenceRegistry
from tests._minimal_shell import minimal_shell
from tests.fixtures.rules_dataset import build_rules_dataset, open_rules_dataset
from tests.test_qc_triage import _fq_block, _run_check

BLURRED = "field_quality|B02|2|24h|"
FAILED = "no_measurements|A03|||"


@pytest.fixture
def plate(tmp_path):
    block = _fq_block()
    for record in block["wells"].values():
        for one in record["fields"]:
            one["timepoint"] = "24h"
    check = _run_check()
    check["wells"]["A03"] = {"health": "missing", "covered_any": 0, "missing": [], "missing_count": 0, "failed": []}
    folder = build_rules_dataset(tmp_path / "plate", field_quality=block, run_check=check)
    (folder / "persistence.json").write_text(json.dumps({"schema_version": 1, "view_state": {"kept": [1]}}))
    return folder


@pytest.fixture
def opened(qtbot):
    def _open(folder):
        ctx, _window = minimal_shell(qtbot)
        open_rules_dataset(ctx, folder)
        object.__setattr__(ctx, "persistence", PersistenceRegistry(ctx))
        field_exclusions.load_from_data_dir(ctx)
        triage_decisions.load_from_data_dir(ctx)
        ctx.features.call("qc.recompute_all", ctx)
        return ctx
    return _open


def ask(ctx, service, kind, **asked) -> dict:
    return json.loads(encode_result(1, ctx.features.query(service, ctx, read_params(kind, asked))))["result"]


def save(ctx, **asked) -> dict:
    return ask(ctx, "agent.save_triage", SaveTriage, **asked)


def listed(ctx) -> dict:
    return {row["finding"]: row for row in ask(ctx, "agent.qc_triage", QcTriage)["rows"]}


def refused(ctx, folder, **asked) -> str:
    doc, held = (folder / "persistence.json").read_bytes(), (dict(ctx.state.dataset.field_exclusions), dict(ctx.state.dataset.triage_decisions))
    with pytest.raises(Refused) as caught:
        save(ctx, **asked)
    assert (folder / "persistence.json").read_bytes() == doc
    assert (ctx.state.dataset.field_exclusions, ctx.state.dataset.triage_decisions) == held
    return str(caught.value)


def included(ctx, well, fov) -> int:
    from review.data.data_loading import df_included_mask

    df = ctx.state.dataset.cache[well]
    here = (df["fov"].astype(str) == fov) & (df["timepoint_hours"] == 24.0)
    return int((df_included_mask(df) & here).sum())


def test_a_field_left_out_is_gone_for_the_agent_and_for_the_next_window_and_comes_back(opened, plate):
    ctx = opened(plate)
    assert listed(ctx)[BLURRED]["the_page_offers"] == ["exclude_field"]
    had, others = included(ctx, "B02", "2"), included(ctx, "B02", "1")
    assert had > 0 and others > 0
    was = (plate / "persistence.json").read_bytes()
    got = save(ctx, leave_out=[BLURRED], reason="out of focus")
    assert got["decided"] == [{"finding": BLURRED, "well": "B02", "field": "2", "timepoint": "24h",
                               "decision": "field excluded — out of focus"}]
    assert got["fields_left_out"] == [{"well": "B02", "field": "2", "timepoint": "24h", "reason": "out of focus"}]
    assert "1 field(s) excluded by hand" in got["summary"]
    for seen in (ctx, opened(plate)):
        assert (included(seen, "B02", "2"), included(seen, "B02", "1")) == (0, others)
        assert listed(seen)[BLURRED]["decision"] == "field excluded — out of focus"
    assert json.loads((plate / "persistence.json").read_text())["view_state"] == {"kept": [1]}
    assert save(ctx, reopen=[BLURRED])["decided"][0]["decision"] == "open"
    assert included(ctx, "B02", "2") == had and included(opened(plate), "B02", "2") == had
    save(ctx, leave_out=[BLURRED], reason="again")
    save(ctx, restore=got["before"])
    assert included(ctx, "B02", "2") == had and json.loads((plate / "persistence.json").read_text()) == json.loads(was)


def test_an_accepted_finding_is_the_pages_and_changes_no_cell(opened, plate):
    ctx = opened(plate)
    had = included(ctx, "B02", "2")
    got = save(ctx, accept=[FAILED, BLURRED], reason="known")
    assert [d["decision"] for d in got["decided"]] == ["accepted", "accepted"] and included(ctx, "B02", "2") == had
    later = save(ctx, reopen=[BLURRED])
    assert listed(ctx)[BLURRED]["decision"] == "open" and listed(ctx)[FAILED]["decision"] == "accepted"
    save(ctx, restore=later["before"])
    assert listed(ctx)[BLURRED]["decision"] == "accepted"
    window = opened(plate)
    assert window.state.dataset.triage_decisions[FAILED]["note"] == "known"
    rows = [r for r in tc.triage_rows(window) if r.key == FAILED]
    assert tcc.reopen(window, rows) == 1, "the page takes the decision back like one of its own"


def test_what_the_page_would_not_do_is_refused_and_nothing_is_saved(opened, plate, monkeypatch):
    ctx = opened(plate)
    assert "another kind of problem" in refused(ctx, plate, leave_out=[FAILED], reason="x")
    assert "another kind of problem" in refused(ctx, plate, accept=[BLURRED], leave_out=[FAILED], reason="x")
    assert "Say in reason" in refused(ctx, plate, leave_out=[BLURRED], reason=" ")
    assert "no such finding" in refused(ctx, plate, accept=["nonsense"])
    assert "Give the findings" in refused(ctx, plate)
    assert "more than once" in refused(ctx, plate, accept=[BLURRED], leave_out=[BLURRED], reason="x")
    assert "open already" in refused(ctx, plate, reopen=[BLURRED])
    elsewhere = {"dataset": "/other", "excluded_fields": None, "accepted": None}
    assert "/other" in refused(ctx, plate, restore=elsewhere)
    assert "cannot be combined" in refused(ctx, plate, restore={**elsewhere, "dataset": str(plate)}, accept=[BLURRED])
    save(ctx, leave_out=[BLURRED], reason="x")
    assert "already left out" in refused(ctx, plate, leave_out=[BLURRED], reason="y")
    assert "reopen it first" in refused(ctx, plate, accept=[BLURRED])
    monkeypatch.setattr(open_windows, "windows_with", lambda *_f: 1)
    assert refused(ctx, plate, reopen=[BLURRED]) == open_windows.REFUSED


def test_decisions_made_elsewhere_since_are_not_written_over(opened, plate):
    ctx, other = opened(plate), opened(plate)
    save(other, accept=[FAILED])
    assert "changed by another program" in refused(ctx, plate, leave_out=[BLURRED], reason="x")


def test_a_field_whose_files_do_not_identify_it_is_not_left_out(opened, plate):
    ctx = opened(plate)
    ctx.state.dataset.fov_integrity["B02"] = False
    assert "FOV labels do not identify its fields" in refused(ctx, plate, leave_out=[BLURRED], reason="x")


def test_a_file_that_cannot_be_written_is_said_and_nothing_is_in_force(opened, plate, monkeypatch):
    from review.features.home.triage import _agent_decide

    def full(*_args, **_kwargs):
        raise OSError("disk full")

    ctx = opened(plate)
    had = included(ctx, "B02", "2")
    monkeypatch.setattr(_agent_decide, "replace_blocks", full)
    assert "nothing was changed: disk full" in refused(ctx, plate, leave_out=[BLURRED], reason="x")
    assert included(ctx, "B02", "2") == had
