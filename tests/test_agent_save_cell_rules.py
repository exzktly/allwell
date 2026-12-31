"""``save_cell_rules`` against a dataset's own files: cutoffs, floors, the gates drawn on the scatter plot, the fields and the
quality filters. What is saved is judged by what the app reads: the dataset opened again from the files, by the loaders a window
uses, and the numbers of a test there counted from the CSVs."""

from __future__ import annotations

import copy
import dataclasses
import json

import pytest

from agent import open_windows
from agent.protocol import CellRules, CompareGroups, ListSettings, Refused, SaveCellRules, encode_result, read_params
from tests._minimal_shell import minimal_shell
from tests.fixtures.compare_dataset import CTRL, DRUG
from tests.fixtures.rules_dataset import build_rules_dataset, mean, open_rules_dataset, per_well

GFP, RED = "gfp_mean_intensity", "mcherry_mean_intensity"
OTHERS = {"run_report": {"wells": {"A01": 1}}, "sample_definitions": {"notes": "mine"}}
GATE = {"name": "Bright", "x": "gfp", "y": "mcherry", "x_min": 40, "x_max": 80, "y_min": 30, "y_max": 70}
INSIDE = {"Bright": lambda c: 40 <= c[GFP] <= 80 and 30 <= c[RED] <= 70}


@pytest.fixture
def opened(qtbot, tmp_path):
    """``opened(folder)``: the app with *folder* loaded, its gates, cutoffs and quality filters read as a load reads them."""
    from review.core import cell_gating_controller
    from review.persistence import qc_params
    from review.persistence.registry import PersistenceRegistry

    def _open(folder):
        ctx, _window = minimal_shell(qtbot)
        open_rules_dataset(ctx, folder)
        object.__setattr__(ctx, "persistence", PersistenceRegistry(ctx))
        cell_gating_controller.reread(ctx)
        qc_params.load_from_data_dir(ctx)
        from review.features.home.cell_gating.controller import cell_gating_recompute_now
        from review.features.qc.controller import finish_qc_recompute, reproject_verdicts

        finish_qc_recompute(ctx, reproject_verdicts(ctx))
        assert cell_gating_recompute_now(ctx)
        return ctx
    return _open


@pytest.fixture
def plate(tmp_path):
    return build_rules_dataset(tmp_path / "plate", **OTHERS)


def save(ctx, **asked) -> dict:
    return json.loads(encode_result(1, ctx.features.query(
        "agent.save_cell_rules", ctx, read_params(SaveCellRules, asked))))["result"]


def refusal(ctx, plate, **asked) -> str:
    before, held = files(plate), state(ctx)
    with pytest.raises(Refused) as caught:
        save(ctx, **asked)
    assert files(plate) == before and state(ctx) == held, "a refusal changes neither the files nor what is in force"
    return str(caught.value)


def files(plate) -> dict:
    """What each file holds: the tables to the byte, the two records as what they say. ``provenance.jsonl`` is the app's own log."""
    return {p.name: json.loads(p.read_text()) if p.suffix == ".json" else p.read_bytes()
            for p in sorted(plate.iterdir()) if p.is_file() and p.name != "provenance.jsonl"}


def state(ctx) -> dict:
    gating = {f.name: copy.deepcopy(getattr(ctx.state.cell_gating, f.name)) for f in dataclasses.fields(ctx.state.cell_gating)}
    gating.pop("applied_gating")
    return {**gating, "qc": ctx.state.qc.params}


def info(plate) -> dict:
    return json.loads((plate / "pipeline_info.json").read_text())


def quality(plate) -> dict | None:
    path = plate / "persistence.json"
    return json.loads(path.read_text()).get("qc_params") if path.is_file() else None


def measured(ctx, statistic="mean", **asked) -> list[float]:
    """The replicate values of the first group, as the app gives them now."""
    got = ctx.features.query("agent.compare_groups", ctx, read_params(CompareGroups, {
        "groups": [{"name": "Ctrl", "wells": CTRL}, {"name": "Drug", "wells": DRUG}], "channel": "gfp", "timepoint_h": 24,
        "test": "t-test (Welch, unequal var)", "replicate_unit": "well", "statistic": statistic, **asked}))
    return [r["value"] for r in got["groups"][0]["replicates"]]


def by_hand(plate, value=GFP, *, keep=lambda _c: True, on=50.0, **how) -> list[float]:
    """Of the cells that are ON: above 50, where All-Well starts a channel with no cutoff saved, unless a test says otherwise."""
    return [mean(v) for v in per_well(plate, CTRL, value, keep=lambda c: keep(c) and c[GFP] > on, **how).values()]


# ── cutoffs and floors ───────────────────────────────────────────────────────
def test_a_cutoff_and_a_floor_are_saved_as_the_app_reads_them(opened, plate):
    ctx = opened(plate)
    tables, rest = {n: b for n, b in files(plate).items() if n.endswith(".csv")}, info(plate)
    got = save(ctx, cells={"on_cutoffs": {"gfp": 61.5}, "inclusion_floors": {"mcherry": 35}})
    block = info(plate).pop("cell_gating")
    assert block["thresh_frac_on"] == {"gfp": 61.5} and block["fluor_gates"]["mcherry"] == 35
    assert {k: v for k, v in info(plate).items() if k != "cell_gating"} == rest
    assert {n: b for n, b in files(plate).items() if n.endswith(".csv")} == tables, "no table is written"
    assert got["before"] == {"dataset": str(plate), "gating": None, "quality": None}
    assert got["after"] == {"dataset": str(plate), "gating": block, "quality": None} and quality(plate) is None
    assert got["saved_to"] == [str(plate / "pipeline_info.json")] and got["note"] == open_windows.SAVED
    assert got["changes"] == [{"rule": "inclusion_floors", "channel": "mcherry", "saved": None, "value": 35.0},
                              {"rule": "on_cutoffs", "channel": "gfp", "saved": None, "value": 61.5}]
    assert got["in_words"] == ["A cell counts only when its mcherry is > 35.", "A cell is ON when its gfp is > 61.5."]
    want = by_hand(plate, keep=lambda c: c[RED] > 35 and c[GFP] > 61.5)
    assert measured(ctx) == pytest.approx(want) == measured(opened(plate)) and want != pytest.approx(by_hand(plate))


def test_it_is_put_back_exactly_and_a_second_change_keeps_the_first(opened, plate):
    ctx = opened(plate)
    first = save(ctx, cells={"on_cutoffs": {"gfp": 60}})
    was = files(plate)
    second = save(ctx, cells={"on_cutoffs": {"mcherry": 33}, "quality": {"qc_enabled": True, "qc_min_area": 150}})
    assert info(plate)["cell_gating"]["thresh_frac_on"] == {"gfp": 60, "mcherry": 33} and quality(plate)["min_area"] == 150
    assert second["before"] == first["after"] and len(second["saved_to"]) == 2
    back = save(ctx, restore=second["before"])
    assert info(plate) == was["pipeline_info.json"] and quality(plate) is None
    assert back["after"] == first["after"] and back["changes"] == []
    assert measured(ctx) == pytest.approx(by_hand(plate, keep=lambda c: c[GFP] > 60)), "and is in force again"
    assert save(ctx, restore=first["before"])["after"]["gating"] is None and "cell_gating" not in info(plate)
    assert measured(ctx) == pytest.approx(by_hand(plate))


def test_a_cutoff_is_taken_away_with_null(opened, plate):
    ctx = opened(plate)
    save(ctx, cells={"on_cutoffs": {"gfp": 60, "mcherry": 33}})
    got = save(ctx, cells={"on_cutoffs": {"gfp": None}})
    assert info(plate)["cell_gating"]["thresh_frac_on"] == {"mcherry": 33} and got["changes"][0]["saved"] == 60
    assert got["in_words"] == ["The ON cutoff saved for gfp was taken off, so the one All-Well starts it at, 50, is in force."]
    assert measured(ctx) == pytest.approx(by_hand(plate)) != pytest.approx(by_hand(plate, on=60))


@pytest.mark.parametrize(("channel", "start"), [("gfp", 50.0), ("dapi", 0.0)])
def test_a_cutoff_at_the_starting_value_is_the_datasets_once_it_is_saved(opened, plate, channel, start):
    """The number a channel starts at counts as none until somebody sets it; the file is what remembers that somebody did."""
    from review.features.agent._cutoffs import own_cutoff

    ctx = opened(plate)
    ctx.state.cell_gating.thresh_frac_on[channel] = start       # as the page writes it when it is built
    assert own_cutoff(ctx, channel) is None
    got = save(ctx, cells={"on_cutoffs": {channel: start}})
    assert info(plate)["cell_gating"]["thresh_frac_on"] == {channel: start} == got["after"]["gating"]["thresh_frac_on"]
    assert f"A cell is ON when its {channel} is > {start:g}." in got["in_words"][0]
    again = opened(plate)
    assert own_cutoff(again, channel) == start == own_cutoff(ctx, channel)
    # Another edit of the file keeps it, and null takes it off again.
    save(again, cells={"on_cutoffs": {"mcherry": 33}})
    assert info(plate)["cell_gating"]["thresh_frac_on"] == {channel: start, "mcherry": 33}
    save(again, cells={"on_cutoffs": {channel: None}})
    assert again.state.cell_gating.own_cutoffs == set()
    assert info(plate)["cell_gating"]["thresh_frac_on"] == {"mcherry": 33} and own_cutoff(again, channel) is None


def test_gates_that_nothing_uses_are_kept(opened, plate):
    ctx = opened(plate)
    before = measured(ctx, timepoint_h=48)
    got = save(ctx, add_gates=[GATE])
    block = info(plate)["cell_gating"]
    assert [g["name"] for g in block["scatter_gates"]] == ["Bright"] and "use_scatter_gates" not in block
    assert [(g["name"], g["says_which_cells_count"], g["makes_a_cell_on"]) for g in got["now"]["every_drawn_gate"]] == [
        ("Bright", False, False)]
    assert measured(ctx, timepoint_h=48) == before == measured(opened(plate), timepoint_h=48)
    save(ctx, cells={"gates_to_count": ["Bright"]})
    assert measured(ctx, timepoint_h=48) != before
    save(ctx, cells={"gates_to_count": []})
    again = opened(plate)
    assert measured(again, timepoint_h=48) == before and [g["name"] for g in again.state.cell_gating.scatter_gates] == ["Bright"]


def test_nothing_is_saved_for_a_dataset_opened_after_one_with_gates(opened, plate, tmp_path):
    ctx = opened(plate)
    save(ctx, cells={"on_cutoffs": {"gfp": 60}, "gates_to_count": ["Bright"]}, add_gates=[GATE])
    other = opened(build_rules_dataset(tmp_path / "other"))
    got = save(other, cells={"on_cutoffs": {"mcherry": 33}})
    assert got["before"]["gating"] is None and got["after"]["gating"]["thresh_frac_on"] == {"mcherry": 33}
    assert "scatter_gates" not in got["after"]["gating"] or got["after"]["gating"]["scatter_gates"] == []
    first = save(ctx, cells={"on_cutoffs": {"gfp": 62}})["before"]
    said = refusal(other, tmp_path / "other", restore=first)
    assert "They are each dataset's own." in said and str(plate) in said


# ── the gates drawn by hand ──────────────────────────────────────────────────
def test_a_gate_is_added_and_used(opened, plate):
    ctx = opened(plate)
    got = save(ctx, add_gates=[GATE], cells={"gates_to_count": ["Bright"]})
    (gate,) = info(plate)["cell_gating"]["scatter_gates"]
    assert gate == {"x0": 40, "x1": 80, "y0": 30, "y1": 70, "x_col": GFP, "y_col": RED, "name": "Bright", "wells": []}
    assert got["in_words"] == [
        "Gate 'Bright' was added: a cell is inside it when its gfp is from 40 to 80 and its mcherry is from 30 to 70.",
        "A cell counts only inside Bright."]
    want = by_hand(plate, keep=INSIDE["Bright"])
    assert measured(ctx) == pytest.approx(want) == measured(opened(plate)) and want != pytest.approx(by_hand(plate))
    assert got["now"]["every_drawn_gate"] == [{
        "name": "Bright", "x": {"channel": "gfp", "property": "Mean Intensity"},
        "y": {"channel": "mcherry", "property": "Mean Intensity"}, "x_min": 40, "x_max": 80, "y_min": 30, "y_max": 70,
        "says_which_cells_count": True, "makes_a_cell_on": False}]


def test_the_edges_of_a_gate_are_inside(opened, plate):
    ctx = opened(plate)
    edge = sorted(per_well(plate, ["A01"], GFP)["A01"])[4]
    save(ctx, add_gates=[{**GATE, "name": "Edge", "x_min": edge, "x_max": 999, "y_min": -1, "y_max": 999}],
         cells={"gates_to_be_on": ["Edge"]})
    share = measured(ctx, "fraction_on")[CTRL.index("A01")]
    cells = per_well(plate, ["A01"], GFP)["A01"]
    assert share == pytest.approx(mean([v >= edge for v in cells])) != mean([v > edge for v in cells])


def test_a_gate_on_other_values_than_the_mean(opened, plate):
    ctx = opened(plate)
    save(ctx, add_gates=[{**GATE, "name": "Max", "x_property": "Max Intensity", "x_min": 200, "x_max": 400}],
         cells={"gates_to_count": ["Max"]})
    assert info(plate)["cell_gating"]["scatter_gates"][0]["x_col"] == "gfp_max_intensity"
    assert measured(ctx) == pytest.approx(by_hand(plate, keep=lambda c: 200 <= c["gfp_max_intensity"] <= 400 and 30 <= c[RED] <= 70))


def test_a_gate_on_a_shape(opened, plate):
    ctx = opened(plate)
    ctx.state.channel.shape_features = ["shape_solidity", "shape_class_ratio::S::L"]
    save(ctx, add_gates=[{**GATE, "y": "shape_solidity", "y_min": 0.6, "y_max": 0.9}], cells={"gates_to_count": ["Bright"]})
    assert info(plate)["cell_gating"]["scatter_gates"][0]["y_col"] == "shape_solidity"
    assert measured(ctx) == pytest.approx(by_hand(plate, keep=lambda c: 40 <= c[GFP] <= 80 and 0.6 <= c["shape_solidity"] <= 0.9))
    said = refusal(ctx, plate, add_gates=[{**GATE, "name": "Two", "y": "shape_class_ratio::S::L"}])
    assert said.endswith("is one number for a well or a group and not a value of each cell, so no gate can be on it.")


def test_a_gate_is_moved_and_renamed_and_keeps_its_use(opened, plate):
    ctx = opened(plate)
    other = {**GATE, "name": "Other", "x_min": 0, "x_max": 20}
    save(ctx, add_gates=[GATE, other], cells={"gates_to_count": ["Bright"], "gates_to_be_on": ["Bright", "Other"]})
    got = save(ctx, change_gates=[{"name": "Bright", "new_name": "Mid", "x_min": 52, "x_max": 78}])
    block = info(plate)["cell_gating"]
    assert [(g["name"], g["x0"], g["x1"]) for g in block["scatter_gates"]] == [("Mid", 52, 78), ("Other", 0, 20)]
    assert block["scatter_gate_choices_gating"] == ["Mid"] and sorted(block["scatter_gate_choices_thresh"]) == ["Mid", "Other"]
    assert got["in_words"] == ["Gate 'Bright' is now called 'Mid'. A cell is inside gate 'Mid' when its gfp is from 52 to 78 and "
                               "its mcherry is from 30 to 70."]
    assert measured(ctx) == pytest.approx(by_hand(plate, keep=lambda c: 52 <= c[GFP] <= 78 and 30 <= c[RED] <= 70))


def test_a_ratios_cutoff_is_saved_and_put_back(opened, plate):
    """Saved under the name Cell Gating keeps it by, in force in a test of the ratio at once, and put back exactly."""
    from review.domain.ratio_models import RatioMetric

    def with_ratio():
        ctx = opened(plate)
        ctx.state.channel.set_ratio_metrics([RatioMetric("per spot", "gfp", "max_intensity", "gfp", "smfish_count")])
        return ctx

    def the_cutoff(ctx):
        return ctx.features.query("agent.compare_groups", ctx, read_params(CompareGroups, {
            "groups": [{"name": "Ctrl", "wells": CTRL}, {"name": "Drug", "wells": DRUG}], "channel": "ratio:per spot",
            "timepoint_h": 24, "test": "t-test (Welch, unequal var)", "replicate_unit": "well"}))["cutoff"]["on_above"]

    ctx = with_ratio()
    assert the_cutoff(ctx) == 50.0
    first = save(ctx, cells={"on_cutoffs": {"ratio:per spot": 40}})
    assert info(plate)["cell_gating"]["thresh_frac_on"] == {"ratio:per spot": 40}
    assert first["changes"] == [{"rule": "on_cutoffs", "channel": "ratio:per spot", "saved": None, "value": 40.0}]
    assert first["in_words"] == ["A cell is ON when its ratio:per spot is > 40."]
    second = save(ctx, cells={"on_cutoffs": {"ratio:per spot": 45}})
    assert second["changes"][0]["saved"] == 40 and the_cutoff(ctx) == 45.0 == the_cutoff(with_ratio())
    save(ctx, restore=second["before"])
    assert the_cutoff(ctx) == 40.0 == the_cutoff(with_ratio())
    save(ctx, restore=first["before"])
    assert the_cutoff(ctx) == 50.0 and "cell_gating" not in info(plate)
    assert refusal(ctx, plate, cells={"spot_cutoffs": {"ratio:per spot": 4}}).startswith("Unknown channel in spot_cutoffs 'ratio:per spot'")


def test_a_gate_is_removed_and_with_the_last_one_a_layer_uses_the_layer(opened, plate):
    ctx = opened(plate)
    other = {**GATE, "name": "Other", "x_min": 60, "x_max": 120}
    save(ctx, add_gates=[GATE, other], cells={"gates_to_count": ["Bright"], "gates_to_be_on": ["Other"]})
    got = save(ctx, remove_gates=["Bright"])
    assert got["in_words"] == ["Gate 'Bright' was removed.", "No gate is left that says which cells count."]
    assert [g["name"] for g in info(plate)["cell_gating"]["scatter_gates"]] == ["Other"]
    assert measured(ctx) == pytest.approx(by_hand(plate, keep=lambda c: 60 <= c[GFP] <= 120 and 30 <= c[RED] <= 70))
    got = save(ctx, remove_gates=["Other"])
    assert got["in_words"][-1] == "No gate is left that makes a cell ON." and "cell_gating" not in info(plate)
    assert measured(ctx) == pytest.approx(by_hand(plate))


@pytest.mark.parametrize(("asked", "says"), [
    ({"add_gates": [{**GATE, "x_min": 80}]}, "x_min of gate 'Bright' (80) has to be below its x_max (80)."),
    ({"add_gates": [{**GATE, "y_max": float("inf")}]}, "params.add_gates[0].y_max must be a finite number."),
    ({"add_gates": [{**GATE, "x": "cy5"}]}, "Unknown channel on x 'cy5'."),
    ({"add_gates": [{**GATE, "y_property": "Nope"}]}, "Unknown property on y 'Nope'."),
    ({"add_gates": [{**GATE, "y_property": "Max Intensity"}]}, "This dataset's tables have no Max Intensity of mcherry"),
    ({"add_gates": [{**GATE, "y": "gfp"}]}, "Gate 'Bright' has the same value on both axes, which is a cutoff and not a gate."),
    ({"add_gates": [{**GATE, "name": "  "}]}, "A gate needs a name."),
    ({"add_gates": [GATE, GATE]}, "There would be two gates called 'Bright'. Give another name."),
    ({"change_gates": [{"name": "Nope", "x_min": 1}]}, "Unknown gate 'Nope'. Available: Own."),
    ({"change_gates": [{"name": "Own"}]}, "Nothing was asked of gate 'Own': give a bound or a new_name."),
    ({"change_gates": [{"name": "Own", "new_name": " "}]}, "A gate needs a name."),
    ({"change_gates": [{"name": "Own", "x_min": 90}]}, "x_min of gate 'Own' (90) has to be below its x_max (80)."),
    ({"remove_gates": ["Nope"]}, "Unknown gate 'Nope'. Available: Own."),
    ({"remove_gates": ["Own"], "change_gates": [{"name": "Own", "x_min": 1}]}, "'Own' is changed in two ways"),
    ({"cells": {"gates_to_draw": [GATE], "gates_to_count": ["Bright"]}},
     "gates_to_draw holds gates for one figure or test. Give a gate to save in add_gates."),
    ({}, "Nothing was asked for: give cells the rules to save"),
    ({"cells": {}}, "Nothing was asked for: give cells the rules to save"),
])
def test_a_change_that_cannot_be_made_is_refused_and_nothing_is(opened, plate, asked, says):
    ctx = opened(plate)
    if "Own" in str(asked) or "Own" in says:
        save(ctx, add_gates=[{**GATE, "name": "Own"}], cells={"gates_to_count": ["Own"]})
    assert refusal(ctx, plate, **asked).startswith(says)


# ── fields and quality filters ───────────────────────────────────────────────
def test_fields_are_saved(opened, plate):
    ctx = opened(plate)
    save(ctx, cells={"fields": ["2"]})
    want = by_hand(plate, keep=lambda c: c["fov"] == 2, hours=48.0)
    assert measured(ctx, timepoint_h=48) == pytest.approx(want) == measured(opened(plate), timepoint_h=48)


def test_quality_filters_are_saved_beside_the_gates(opened, plate):
    ctx = opened(plate)
    (plate / "persistence.json").write_text(json.dumps({"schema_version": 1, "line_order": {"version": 1, "rsets": ["x"], "wells": []}}))
    ctx.state.dataset.persistence_doc = None
    got = save(ctx, cells={"quality": {"qc_enabled": True, "qc_min_area": 150, "qc_min_solidity": 0.7}})
    want = by_hand(plate, keep=lambda c: c["area_px"] >= 150 and c["shape_solidity"] >= 0.7)
    assert measured(ctx) == pytest.approx(want) == measured(opened(plate)) and want != pytest.approx(by_hand(plate))
    assert "cell_gating" not in info(plate) and got["saved_to"] == [str(plate / "persistence.json")]
    assert json.loads((plate / "persistence.json").read_text())["line_order"]["rsets"] == ["x"]
    assert [c["rule"] for c in got["changes"]] == ["qc_enabled", "qc_min_area", "qc_min_solidity"] and "150" in " ".join(got["in_words"])
    save(ctx, restore=got["before"])
    assert quality(plate) is None and measured(ctx) == pytest.approx(by_hand(plate))


def test_gates_as_another_version_wrote_them_are_left_alone(opened, plate):
    """The block of a dataset is rewritten for a change in it, not for one beside it."""
    record = {**info(plate), "cell_gating": {"thresh_frac_on": {"gfp": 60}, "later": [1]}}
    (plate / "pipeline_info.json").write_text(json.dumps(record))
    got = save(opened(plate), cells={"quality": {"qc_enabled": True, "qc_min_area": 150}})
    assert info(plate) == record and got["saved_to"] == [str(plate / "persistence.json")]
    assert got["after"]["gating"] == got["before"]["gating"] == {"thresh_frac_on": {"gfp": 60}, "later": [1]}


def test_nothing_a_request_has_in_force_for_itself_can_be_saved(opened, plate):
    """Whatever the app would write while one request's rules are on its state, it does not."""
    from review.features.agent._cell_rules import for_this_request
    from review.core.persistence_domains import build_persistence_registry

    ctx = opened(plate)
    object.__setattr__(ctx, "persistence", build_persistence_registry(ctx))
    was = files(plate)
    with for_this_request(ctx, CellRules(quality={"qc_enabled": True, "qc_min_area": 150}), ["gfp"]):
        assert ctx.state.qc.params.min_area == 150
        ctx.persistence.save("qc_params")
        ctx.persistence.flush_all()
    assert files(plate) == was
    ctx.state.qc.params = dataclasses.replace(ctx.state.qc.params, enabled=True, min_area=150)
    ctx.persistence.save("qc_params")
    ctx.persistence.flush_all()
    assert quality(plate)["min_area"] == 150, "outside a request the same save does write"


# ── who else has the dataset ─────────────────────────────────────────────────
def test_a_dataset_open_in_a_window_is_refused(opened, plate, monkeypatch):
    ctx = opened(plate)
    monkeypatch.setattr(open_windows, "windows_with", lambda folder: folder == plate)
    assert refusal(ctx, plate, cells={"on_cutoffs": {"gfp": 60}}) == open_windows.REFUSED


@pytest.mark.parametrize("which", ["pipeline_info.json", "persistence.json"])
def test_a_change_made_by_another_program_is_not_written_over(opened, plate, which):
    ctx = opened(plate)
    save(ctx, cells={"on_cutoffs": {"gfp": 60}, "quality": {"qc_enabled": True, "qc_min_area": 120}})
    path, key = plate / which, {"pipeline_info.json": "cell_gating", "persistence.json": "qc_params"}[which]
    doc = json.loads(path.read_text())
    doc[key]["changed by another"] = 1
    path.write_text(json.dumps(doc))
    said = refusal(ctx, plate, cells={"on_cutoffs": {"gfp": 70}, "quality": {"qc_min_area": 170}})
    assert said.startswith("The dataset's saved gates, cutoffs or quality filters were changed by another program")


def test_when_the_second_file_cannot_be_written_the_first_is_put_back(opened, plate, monkeypatch):
    from review.features.agent import save_cell_rules as S

    ctx, real = opened(plate), S.replace_blocks

    def _full(ctx, path, *args, **how):
        if path.name == "persistence.json":
            raise OSError("the disk is full")
        return real(ctx, path, *args, **how)

    monkeypatch.setattr(S, "replace_blocks", _full)
    said = refusal(ctx, plate, cells={"on_cutoffs": {"gfp": 60}, "quality": {"qc_enabled": True, "qc_min_area": 120}})
    assert said == "The rules could not be saved, and nothing was changed: the disk is full"


def test_a_folder_without_its_record_is_refused(opened, plate):
    ctx = opened(plate)
    (plate / "pipeline_info.json").unlink()
    assert refusal(ctx, plate, cells={"on_cutoffs": {"gfp": 60}}).startswith("This dataset has no pipeline_info.json")


def test_restore_goes_alone(opened, plate):
    ctx = opened(plate)
    before = save(ctx, cells={"on_cutoffs": {"gfp": 60}})["before"]
    assert refusal(ctx, plate, restore=before, remove_gates=["x"]).startswith("restore puts back everything as it was")


# ── what is listed ───────────────────────────────────────────────────────────
def test_the_gates_are_listed_used_or_not(opened, plate):
    ctx = opened(plate)
    save(ctx, add_gates=[GATE, {**GATE, "name": "Other"}], cells={"gates_to_be_on": ["Other"], "inclusion_floors": {"gfp": 30}})
    got = ctx.features.query("agent.list_settings", ctx, read_params(ListSettings, {"kind": "Cell Gating"}))
    assert [(g["name"], g["says_which_cells_count"], g["makes_a_cell_on"]) for g in got["gates"]] == [
        ("Bright", False, False), ("Other", False, True)]
    assert got["in_force"] == [{"kind": "fluorescence", "channel": "gfp", "keeps_above": 30.0}] and "cutoffs" in got
    for more in ({"channel": "gfp"}, {"settings": {"x": 1}}, {"group": "x"}):
        with pytest.raises(Refused):
            ctx.features.query("agent.list_settings", ctx, read_params(ListSettings, {"kind": "Cell Gating", **more}))
