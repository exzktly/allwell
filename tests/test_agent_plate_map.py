"""``read_plate_map`` as an agent asks it: the service, the wire, and the worker with no dataset open."""

from __future__ import annotations

import hashlib
import json

import pytest

import allwell_agent as A
from agent import protocol as P
from review.domain import sample_variables as sv
from tests._agent_worker import AgentProcess
from tests._plate_map_files import grid, workbook
from tests.test_agent_worker import _App, _ask, app  # noqa: F401 -- the stand-in app of the worker's own tests


@pytest.fixture
def plate(tmp_path):
    """Three controls, two treated, against plate order; the mini dataset holds A01, A02, B01 and B02."""
    return workbook(
        tmp_path / "map.xlsx",
        Dose=lambda ws: grid(ws, 1, "Dose (uM)", {"A": [10, None, 5], "B": [10, None, None]}),
        Drug=lambda ws: grid(ws, 1, None, {"A": ["Taxol", "DMSO", "Taxol"], "B": ["Taxol", "DMSO", "DMSO"]}))


def ask(ctx, path, **options) -> dict:
    line = P.encode_request(3, "read_plate_map", {"path": str(path), **options})
    from review.features.registry import build_feature_registry

    result = build_feature_registry().query("agent.read_plate_map", ctx, P.decode_request(line).params)
    return json.loads(P.encode_result(3, result))["result"]


def test_the_answer_is_set_beside_the_open_dataset(shell_ctx, plate, monkeypatch):
    ctx = shell_ctx[0]
    before = ctx.state.selection.variables, list(ctx.state.selection.selections)
    got = ask(ctx, plate)
    assert got["dataset"] == {"path": str(ctx.state.dataset.data_dir), "name": ctx.state.dataset.data_dir.name,
                              "wells_only_in_map": ["A03", "B03"], "wells_only_in_dataset": []}
    assert got["dataset_note"] == ""
    home = ctx.state.dataset.data_dir
    (home / "in").mkdir()
    (home / "out").mkdir()
    monkeypatch.setattr(ctx.state.dataset, "data_dir", home / "out")
    assert (ask(ctx, plate)["dataset"]["path"], ask(ctx, plate)["dataset"]["name"]) == (str(home), home.name)
    monkeypatch.setattr(ctx.state.dataset, "data_dir", home)
    assert got["group_sizes"] == [
        {"name": "5 µM · Taxol", "wells": 1, "wells_in_dataset": 0, "not_stated": []},
        {"name": "10 µM · Taxol", "wells": 2, "wells_in_dataset": 2, "not_stated": []},
        {"name": "DMSO (A02/B02/B03)", "wells": 3, "wells_in_dataset": 2, "not_stated": ["Dose"]}]
    assert (ctx.state.selection.variables, list(ctx.state.selection.selections)) == before
    small = plate.with_name("small.csv")
    small.write_text("Well,Drug\nB2,X\n")
    assert ask(ctx, small)["dataset"]["wells_only_in_dataset"] == ["A01", "A02", "B01"]


def test_the_whole_answer_for_a_grid(plate):
    got = ask(None, plate)
    assert got.pop("proposal") == {
        "variables": [
            {"name": "Dose", "kind": "number", "unit": "µM", "values": [
                {"label": "5", "number": 5.0, "wells": ["A03"]}, {"label": "10", "number": 10.0, "wells": ["A01", "B01"]}]},
            {"name": "Drug", "kind": "text", "unit": "", "values": [
                {"label": "Taxol", "number": None, "wells": ["A01", "A03", "B01"]},
                {"label": "DMSO", "number": None, "wells": ["A02", "B02", "B03"]}]}],
        "groups": [{"name": "5 µM · Taxol", "wells": ["A03"]}, {"name": "10 µM · Taxol", "wells": ["A01", "B01"]},
                   {"name": "DMSO (A02/B02/B03)", "wells": ["A02", "B02", "B03"]}]}
    assert got["wells"]["A01"] == {"Dose": "10 µM", "Drug": "Taxol"}
    assert got["wells"]["B03"] == {"Dose": None, "Drug": "DMSO"}
    assert got["likely_controls"] == [{"group": "DMSO (A02/B02/B03)", "because": "its Drug is 'DMSO'"}]
    assert got["read_from"][1] == {"variable": "Drug", "cells": "Drug!A2:D4", "named_by": "the sheet's name"}
    assert (got["file"], got["layout"], got["saved"]) == ("Excel workbook", "grid", False)
    assert (got["dataset"], got["group_sizes"][1]["wells_in_dataset"]) == (None, None)
    assert got["dataset_note"] == "No dataset is open, so the map's wells were not compared with a dataset's."
    assert got["not_used"] == [] and got["wells_left_out_of_groups"] == {} and len(got["notes"]) == 1


def test_the_proposal_can_be_handed_back_as_a_request_and_makes_the_same_groups(plate):
    """What saving it needs: the wire's strict reader takes it, and the app's own editing calls build it."""
    proposal = P.read_params(P.PlateMapProposal, ask(None, plate)["proposal"])
    vset = sv.VariableSet()
    for v in proposal.variables:
        vset, vid = sv.new_variable(vset, v.name, kind=v.kind, unit=v.unit)
        for value in v.values:
            vset = sv.add_value(vset, vid, value.label)
            made = vset.by_id(vid).values[-1]
            assert (made.label, made.number) == (value.label, value.number)
            vset = sv.assign(vset, vid, value.wells, made.id)
    sets, left = sv.replicate_groups(vset, ["A01", "A02", "A03", "B01", "B02", "B03"])
    assert [(g.name, g.wells) for g in proposal.groups] == list(zip(sv.names_for_well_sets(vset, sets), sets)) and not left


def test_options_reach_the_reader_and_a_refusal_says_what_is_available(plate, tmp_path):
    assert [v["name"] for v in ask(None, plate, sheet="Drug")["proposal"]["variables"]] == ["Drug"]
    named = ask(None, plate, rename=[{"name": "Drug", "new_name": "Compound"}])
    assert [v["name"] for v in named["proposal"]["variables"]] == ["Dose", "Compound"] and "Compound" in named["wells"]["A01"]
    assert [v["name"] for v in ask(None, plate, leave_out=["Drug"])["proposal"]["variables"]] == ["Dose"]
    with pytest.raises(P.Refused, match="no sheet 'Plate'") as caught:
        ask(None, plate, sheet="Plate")
    assert caught.value.available == ["Dose", "Drug"]
    comma = tmp_path / "comma.txt"
    comma.write_text("Well\tDose\nA1\t1,000\n")
    with pytest.raises(P.Refused, match="give decimal_mark"):
        ask(None, comma)
    assert ask(None, comma, decimal_mark=".")["wells"] == {"A01": {"Dose": "1000"}}
    with pytest.raises(P.Refused, match="Unknown params.decimal_mark ';'"):
        ask(None, comma, decimal_mark=";")


def test_the_worker_reads_a_map_with_no_dataset_open_and_leaves_the_file_alone(tmp_path, plate):
    before = hashlib.sha256(plate.read_bytes()).hexdigest(), plate.stat().st_mtime_ns, sorted(tmp_path.glob("*map*"))
    with AgentProcess(tmp_path) as worker:
        assert "read_plate_map" in worker.hello["methods"]
        result = worker.ask("read_plate_map", path=str(plate))["result"]
        assert result == ask(None, plate) and result["dataset"] is None
        error = worker.ask("read_plate_map", path=str(tmp_path / "none.csv"))["error"]
        assert error["kind"] == "refused" and "is not a file" in error["message"]
        # Only this question can be asked without one.
        assert worker.ask("describe_dataset")["error"]["message"] == A.NO_DATASET
    assert (hashlib.sha256(plate.read_bytes()).hexdigest(), plate.stat().st_mtime_ns,
            sorted(tmp_path.glob("*map*"))) == before


def test_the_open_dataset_is_what_the_service_is_given(app, tmp_path, monkeypatch):  # noqa: F811
    built = []
    worker = A.Worker(lambda: built.append(1) or app)
    seen = []
    from review.features.agent import plate_map

    monkeypatch.setattr(plate_map, "read_plate_map", lambda ctx, params: seen.append(ctx) or {})
    assert _ask(worker, "read_plate_map", path="x")["ok"] and seen == [None] and not built
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "well.csv").write_text("x")
    assert _ask(worker, "open_dataset", path=str(tmp_path / "d"))["ok"]
    assert _ask(worker, "read_plate_map", path="x")["result"]["service"] == "agent.read_plate_map"


BLANKS = """Well,Drug,Dose (uM),Cells per well
A1,DMSO,0,5000
A2,TNF,10,5000
B1,blank,,
B2,Media only,,
A3,TNF,10,0
"""


def test_wells_without_cells_are_named_asked_about_and_in_no_group(tmp_path):
    path = tmp_path / "map.csv"
    path.write_text(BLANKS)
    got = ask(None, path)
    assert got["likely_blanks"] == [{"wells": ["B01"], "because": "their Drug is 'blank'"},
                                    {"wells": ["B02"], "because": "their Drug is 'Media only'"},
                                    {"wells": ["A03"], "because": "their Cells per well is '0'"}]
    assert [g["wells"] for g in got["proposal"]["groups"]] == [["A01"], ["A02"]]
    drug = next(v for v in got["proposal"]["variables"] if v["name"] == "Drug")
    assert {value["label"]: value["wells"] for value in drug["values"]}["blank"] == ["B01"], "what the map says of them is kept"
    assert "B01, B02, A03 seem to hold no cells, so they are in none of the groups" in got["about_the_blanks"]
    assert "blank_wells of plan_run" in got["about_the_blanks"]
    kept = ask(None, path, blanks_in_groups=True)
    assert sorted(w for g in kept["proposal"]["groups"] for w in g["wells"]) == ["A01", "A02", "A03", "B01", "B02"]
    assert kept["likely_blanks"] == got["likely_blanks"] and "in none of the groups" not in kept["about_the_blanks"]


def test_a_map_without_blanks_says_nothing_of_them(plate):
    got = ask(None, plate)
    assert (got["likely_blanks"], got["about_the_blanks"]) == ([], "")
