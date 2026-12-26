"""Rules for which cells count, given with one request (``review/features/agent/_cell_rules.py``), as ``compare_groups`` applies
them. The references are the CSVs, counted here (``by_hand``), and the same dataset with the rules saved in it. Figures are
``tests/test_agent_cell_rules_app.py``."""

from __future__ import annotations

import copy
import dataclasses
import json

import pandas as pd
import pytest

from agent.protocol import CellRules, CompareGroups, Refused, encode_result, read_params
from review.data.well_summary import summarize_frame
from review.features.agent.compare import NO_GATES
from review.features.home.cell_gating.controller import cell_gating_recompute_now
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.compare_dataset import CTRL, DRUG, build_compare_dataset
from tests.fixtures.compare_dataset import by_hand as in_the_files

GROUPS = [{"name": "Ctrl", "wells": CTRL}, {"name": "Drug", "wells": DRUG}]
WELCH = "t-test (Welch, unequal var)"
BOX = dict(x_col="gfp_mean_intensity", y_col="mcherry_mean_intensity", x0=0.0, x1=999.0, y1=999.0)
GATES = [dict(BOX, name="High", y0=50.0), dict(BOX, name="Top", y0=62.0)]


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_compare_dataset(tmp_path_factory.mktemp("rules") / "plate")


@pytest.fixture
def ctx(qtbot, plate):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, plate)
    # The app's own load keeps each well's summary, which says what was measured; the shell's leaves it out.
    for well in ctx.state.dataset.well_paths:
        ctx.state.dataset.summaries[well] = summarize_frame(pd.read_csv(plate / f"mini_{well}.csv"))
    return ctx


def ask(ctx, **asked) -> dict:
    params = {"groups": GROUPS, "channel": "gfp", "timepoint_h": 24, "test": WELCH, "replicate_unit": "well", **asked}
    return json.loads(encode_result(1, ctx.features.query(
        "agent.compare_groups", ctx, read_params(CompareGroups, params))))["result"]


def refusal(ctx, cells: dict, **asked) -> str:
    before = _held(ctx)
    with pytest.raises(Refused) as caught:
        ask(ctx, cells=cells, **asked)
    assert _held(ctx) == before, "a refusal leaves nothing behind either"
    return str(caught.value)


def by_hand(folder, wells, *, reduce=None, above=50.0, **how) -> dict:
    """The files' own values. The mean is of the cells above 50, where the page starts every readout channel, unless a test says
    otherwise; a count or a share made with *reduce* is over every cell."""
    return in_the_files(folder, wells, reduce=reduce, above=None if reduce else above, **how)


def values(got: dict, i: int = 0) -> dict:
    return {(r["well"], r.get("field")): r["value"] for r in got["groups"][i]["replicates"]}


def _held(ctx) -> dict:
    """What a request must leave as it was: the page's state, and what it wrote on the rows."""
    gating = {f.name: copy.deepcopy(getattr(ctx.state.cell_gating, f.name)) for f in dataclasses.fields(ctx.state.cell_gating)}
    gating.pop("applied_gating")         # what a pass last applied, which the rows below say better
    rows = {}
    for well in CTRL:
        frame = ctx.state.dataset.cache.get(well)
        if frame is not None:
            rows[well] = {c: frame[c].tolist() for c in ("Included", "Gate_Pass", "Gate_On", "FOV_Pass") if c in frame}
    return {**gating, "rows": rows}


def share(above: float):
    return lambda cells: sum(v > above for v in cells) / len(cells)


# ── an ON cutoff ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("saved", [None, 88.0])
@pytest.mark.parametrize("asked", [40.0, 50.0])
def test_a_cutoff_for_one_request_gives_the_share_above_it(ctx, plate, saved, asked):
    """50 is the number All-Well starts at: named in a request it is the request's, and not said to be the start."""
    if saved:
        ctx.state.cell_gating.thresh_frac_on["gfp"] = saved
    before = _held(ctx)
    got = ask(ctx, statistic="fraction_on", cells={"on_cutoffs": {"gfp": asked}})
    for i, wells in enumerate((CTRL, DRUG)):
        assert values(got, i) == pytest.approx(by_hand(plate, wells, reduce=share(asked)))
        assert {(r["well"], None): r["cells_on"] for r in got["groups"][i]["replicates"]} == by_hand(
            plate, wells, reduce=lambda cells: sum(v > asked for v in cells))
    assert by_hand(plate, CTRL, reduce=share(asked)) != pytest.approx(by_hand(plate, CTRL, reduce=share(88.0)))
    assert got["cutoff"] == {"on_above": asked, "is": f"A cell is ON when its gfp is above {asked:g}."}
    assert got["for_this_request"] == [{
        "rule": "on_cutoffs", "channel": "gfp", "value": asked, "saved": saved,
        "in_words": f"A cell is ON when its gfp is > {asked:g}. This is for this request alone. " + (
            "The dataset's saved ON cutoff for gfp is 88, and it is unchanged." if saved else
            "The dataset has no ON cutoff saved for gfp, and none was saved now.")}]
    assert _held(ctx) == before
    if saved:
        assert ask(ctx, statistic="fraction_on")["cutoff"]["on_above"] == 88.0
    else:
        assert "no ON cutoff saved for gfp, so the one All-Well starts it at, 50," in ask(ctx)["cutoff"]["is"]
    assert "for_this_request" not in ask(ctx, statistic="fraction_on" if saved else "mean")


def test_a_cell_exactly_at_the_cutoff_is_not_on(ctx, plate):
    from review.data.data_loading import get_rows

    edge = sorted(get_rows(ctx, "A01").query("timepoint_hours == 24")["gfp_mean_intensity"])[4]
    got = ask(ctx, statistic="fraction_on", cells={"on_cutoffs": {"gfp": edge}})
    assert values(got)["A01", None] == pytest.approx(by_hand(plate, ["A01"], reduce=share(edge))["A01", None])
    assert by_hand(plate, ["A01"], reduce=share(edge)) != by_hand(plate, ["A01"], reduce=lambda v: sum(x >= edge for x in v) / len(v))


def test_a_saved_cutoff_left_out_of_one_request_leaves_the_one_the_page_starts_at(ctx, plate):
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 60.0
    got = ask(ctx, cells={"on_cutoffs": {"gfp": None}})
    assert values(got) == pytest.approx(by_hand(plate, CTRL)) != pytest.approx(by_hand(plate, CTRL, above=60.0))
    assert got["cutoff"] == {"on_above": 50.0, "is": (
        "A cell is ON when its gfp is above 50. The saved ON cutoff for gfp was left out of this request, so the one All-Well starts "
        "it at is in force.")}
    assert got["for_this_request"][0]["in_words"] == (
        "The ON cutoff saved for gfp was taken off, so the one All-Well starts it at, 50, is in force. This is for this request alone. The dataset's saved ON cutoff for gfp is 60, and it "
        "is unchanged.")


def test_the_saved_cutoff_asked_for_by_number_is_said_to_be_the_saved_one(ctx):
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 60.0
    assert ask(ctx, cells={"on_cutoffs": {"gfp": 60}})["for_this_request"][0]["in_words"] == (
        "A cell is ON when its gfp is > 60. That is what the dataset has saved too.")


# ── a floor, gates, fields ─────────────────────────────────────────────────
def test_a_floor_for_one_request_leaves_cells_out_and_comes_off_again(ctx, plate):
    ctx.state.cell_gating.fluor_gates["mcherry"] = 30.0
    from review.features.home.cell_gating.controller import cell_gating_recompute_now
    cell_gating_recompute_now(ctx)
    plain, before = ask(ctx), _held(ctx)
    got = ask(ctx, cells={"inclusion_floors": {"mcherry": 55.0}})
    assert values(got) == pytest.approx(by_hand(plate, CTRL, floor=("mcherry", 55.0)))
    assert got["gates"] == [{"kind": "fluorescence", "channel": "mcherry", "keeps_above": 55.0}]
    assert got["for_this_request"][0]["in_words"] == (
        "A cell counts only when its mcherry is > 55. This is for this request alone. The dataset's saved floor for mcherry is "
        "30, and it is unchanged.")
    assert values(ask(ctx)) == values(plain) == pytest.approx(by_hand(plate, CTRL, floor=("mcherry", 30.0)))
    assert _held(ctx) == before
    assert "This dataset has no ON cutoff saved for gfp" in got["cutoff"]["is"], "a floor says nothing of the cutoff"
    for none in (None, 0):
        got = ask(ctx, cells={"inclusion_floors": {"mcherry": none}})
        assert values(got) == pytest.approx(by_hand(plate, CTRL)) and got["for_this_request"][0]["value"] is None
        assert got["for_this_request"][0]["in_words"].startswith("No cell is left out by its mcherry.")
        assert NO_GATES not in got["notes"], "it has one, and this request left it out"


def test_a_floor_on_a_dataset_with_none_says_none_was_saved(ctx):
    said = ask(ctx, cells={"inclusion_floors": {"mcherry": 40.0}})["for_this_request"][0]
    assert said["saved"] is None and said["in_words"].endswith("The dataset has no floor saved for mcherry, and none was saved now.")


def _with_gates(ctx, **on):
    gating = ctx.state.cell_gating
    gating.scatter_gates = copy.deepcopy(GATES)
    for name, value in on.items():
        setattr(gating, name, value)
    from review.features.home.cell_gating.controller import cell_gating_recompute_now
    assert cell_gating_recompute_now(ctx)


def test_a_cutoff_taken_away_for_one_request_is_nobodys_there(ctx):
    """Cell Gating writes 50 for a channel with none when it is built, and in this request that must not read as set."""
    from review.features.agent._cell_rules import for_this_request
    from review.features.agent._cutoffs import own_cutoff

    gating = ctx.state.cell_gating
    gating.thresh_frac_on["gfp"], gating.own_cutoffs = 50.0, {"gfp"}
    with for_this_request(ctx, CellRules(on_cutoffs={"gfp": None}), ["gfp"]):
        gating.thresh_frac_on["gfp"] = 50.0
        assert own_cutoff(ctx, "gfp") is None
    assert own_cutoff(ctx, "gfp") == 50.0


def test_gates_that_nothing_uses_are_named(ctx):
    from review.features.agent._cell_rules import _has_any
    from review.features.agent.describe import _unused_gates

    assert not _has_any(ctx)
    _with_gates(ctx)
    assert _has_any(ctx) and _unused_gates(ctx) == ["High", "Top"]
    assert "No gates were applied. Gates High, Top are drawn on this dataset and not used." in ask(ctx)["notes"]
    _with_gates(ctx, use_scatter_gates=True, gating_choices={"High"}, thresh_choices=None)
    assert _unused_gates(ctx) == ["Top"], "the layer that is off uses none"
    _with_gates(ctx, use_scatter_gates=False)
    ctx.state.cell_gating.scatter_gates.pop()
    assert "No gates were applied. Gate High is drawn on this dataset and not used." in ask(ctx)["notes"]


def test_which_saved_gates_apply_can_be_said_for_one_request(ctx, plate):
    _with_gates(ctx, use_scatter_gates=True, gating_choices={"Top"})
    before = _held(ctx)
    assert values(ask(ctx)) == pytest.approx(by_hand(plate, CTRL, floor=("mcherry", 62.0)))
    got = ask(ctx, cells={"gates_to_count": ["High"]})
    assert values(got) == pytest.approx(by_hand(plate, CTRL, floor=("mcherry", 50.0)))
    assert [g["name"] for g in got["gates"]] == ["High"]
    assert got["for_this_request"][0]["in_words"] == (
        "A cell counts only inside High. This is for this request alone. In the dataset as saved, Top says which cells count, and "
        "that is unchanged.")
    # A floor applies once no gate decides.
    got = ask(ctx, cells={"gates_to_count": [], "inclusion_floors": {"mcherry": 35.0}})
    assert values(got) == pytest.approx(by_hand(plate, CTRL, floor=("mcherry", 35.0)))
    got = ask(ctx, cells={"gates_to_be_on": ["High", "Top"]}, statistic="fraction_on")
    assert got["cutoff"]["on_inside_gates"] == ["High", "Top"]
    assert _held(ctx) == before


def test_gates_that_are_drawn_and_not_used_are_not_said_to_be_saved_as_used(ctx):
    _with_gates(ctx)
    said = ask(ctx, cells={"gates_to_count": ["High"]})["for_this_request"][0]
    assert said["saved"] == [] and said["in_words"].endswith(
        "In the dataset as saved no scatter gate says which cells count, and that is unchanged.")


def test_gates_that_make_a_cell_on_give_way_to_a_cutoff(ctx, plate):
    _with_gates(ctx, use_scatter_thresh=True, thresh_choices=None)
    got = ask(ctx, cells={"gates_to_be_on": [], "on_cutoffs": {"gfp": 40}}, statistic="fraction_on")
    assert values(got) == pytest.approx(by_hand(plate, CTRL, reduce=share(40.0)))
    assert got["for_this_request"][0]["saved"] == ["High", "Top"]
    assert refusal(ctx, {"on_cutoffs": {"gfp": 40}}) == (
        "on_cutoffs change nothing while a cell is ON inside scatter gates (High, Top). Give gates_to_be_on as [] to use a cutoff.")


DRAWN = {"name": "Mine", "x": "gfp", "y": "mcherry", "x_min": -1e6, "x_max": 1e6, "y_min": 50.0, "y_max": 1e6}


def test_a_gate_can_be_drawn_for_one_request(ctx, plate):
    """Used for what the request names it for, told with its corners, and gone when the answer is."""
    cell_gating_recompute_now(ctx)               # as opening the dataset in the app does
    files, before = {p.name: p.read_bytes() for p in plate.iterdir() if p.is_file()}, _held(ctx)
    got = ask(ctx, cells={"gates_to_draw": [{**DRAWN, "name": " Mine "}], "gates_to_count": ["Mine"]})
    assert values(got) == pytest.approx(by_hand(plate, CTRL, floor=("mcherry", 50.0))) != pytest.approx(by_hand(plate, CTRL))
    drawn, used = got["for_this_request"]
    assert drawn == {
        "rule": "gates_to_draw", "saved": None,
        "value": {**DRAWN, "x_property": "Mean Intensity", "y_property": "Mean Intensity"},
        "in_words": "Gate 'Mine' was drawn for this request alone and is not saved: a cell is inside it when its gfp is from "
                    "-1e+06 to 1e+06 and its mcherry is from 50 to 1e+06."}
    assert used["value"] == ["Mine"] and [g["name"] for g in got["gates"]] == ["Mine"]
    assert _held(ctx) == before and {p.name: p.read_bytes() for p in plate.iterdir() if p.is_file()} == files
    assert values(ask(ctx)) == pytest.approx(by_hand(plate, CTRL))
    assert refusal(ctx, {"gates_to_count": ["Mine"]}).startswith("Unknown scatter gate in gates_to_count 'Mine'")
    got = ask(ctx, cells={"gates_to_draw": [DRAWN], "gates_to_be_on": ["Mine"]}, statistic="fraction_on")
    assert got["cutoff"]["on_inside_gates"] == ["Mine"] and got["gates"] == []


def test_a_gate_of_one_request_stands_beside_the_saved_ones(ctx, plate):
    """The dataset uses every gate it has (no choice was made), and a gate drawn for ON does not join them."""
    _with_gates(ctx, use_scatter_gates=True, gating_choices=None)
    before = _held(ctx)
    wide = {**DRAWN, "y_min": 40.0}
    got = ask(ctx, cells={"gates_to_draw": [wide], "gates_to_be_on": ["Mine"]}, statistic="mean_all")
    assert [g["name"] for g in got["gates"]] == ["High", "Top"]
    assert values(got) == pytest.approx(by_hand(plate, CTRL, above=None, floor=("mcherry", 50.0)))
    got = ask(ctx, cells={"gates_to_draw": [wide], "gates_to_count": ["Mine", "Top"]})
    assert values(got) == pytest.approx(by_hand(plate, CTRL, floor=("mcherry", 40.0)))
    assert got["for_this_request"][1]["saved"] == ["High", "Top"]
    assert _held(ctx) == before


@pytest.mark.parametrize(("cells", "says"), [
    ({"gates_to_draw": [{**DRAWN, "name": "Top"}], "gates_to_count": ["Top"]},
     "This dataset has a gate called 'Top' already, drawn and saved. Give the gate of this request another name."),
    ({"gates_to_draw": [DRAWN]}, "Gate 'Mine' would change nothing: name it in gates_to_count, or in gates_to_be_on."),
    ({"gates_to_draw": [DRAWN, DRAWN], "gates_to_count": ["Mine"]}, "There would be two gates called 'Mine'. Give another name."),
    ({"gates_to_draw": [{**DRAWN, "name": " "}], "gates_to_count": ["Mine"]}, "A gate needs a name."),
    ({"gates_to_draw": [{**DRAWN, "y": "gfp"}], "gates_to_count": ["Mine"]}, "Gate 'Mine' has the same value on both axes"),
])
def test_a_gate_of_one_request_that_cannot_be_used_is_refused(ctx, cells, says):
    _with_gates(ctx)
    before = _held(ctx)
    assert refusal(ctx, cells).startswith(says) and _held(ctx) == before


def test_fields_for_one_request(ctx, plate):
    got = ask(ctx, cells={"fields": ["2"]}, timepoint_h=48)
    want = {w: v for (w, f), v in by_hand(plate, CTRL, unit="field", hours=48.0).items() if f == "2"}
    assert {w: v for (w, _f), v in values(got).items()} == pytest.approx(want)
    assert got["gates"] == [{"kind": "fields", "keeps_fields": ["2"]}]
    assert values(ask(ctx, timepoint_h=48)) == pytest.approx(by_hand(plate, CTRL, hours=48.0))
    ctx.state.cell_gating.fov_selection = {"2"}
    got = ask(ctx, cells={"fields": []}, timepoint_h=48)
    assert values(got) == pytest.approx(by_hand(plate, CTRL, hours=48.0))
    assert got["for_this_request"][0]["in_words"] == (
        "Every field counts. This is for this request alone. The dataset as saved counts only these: 2. That is unchanged.")


# ── refusals ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize(("cells", "says"), [
    ({"on_cutoffs": {"cy5": 4}}, "Unknown channel in on_cutoffs 'cy5'. Available: gfp, mcherry, dapi."),
    ({"on_cutoffs": {"mcherry": 4}}, "on_cutoffs names mcherry, and this request is of gfp: whether a cell is ON for mcherry changes "
                                     "nothing in it. To leave cells out by their mcherry, use inclusion_floors."),
    ({"on_cutoffs": {"gfp": True}}, "on_cutoffs takes a number for gfp, or null for none, not True."),
    ({"on_cutoffs": {"gfp": "40"}}, "on_cutoffs takes a number for gfp, or null for none, not '40'."),
    ({"on_cutoffs": {"gfp": float("nan")}}, "on_cutoffs takes a number for gfp, or null for none, not nan."),
    ({"inclusion_floors": {"cy5": 4}}, "Unknown channel in inclusion_floors 'cy5'."),
    ({"spot_cutoffs": {"gfp": 3}}, "gfp has no spot count in this dataset, so spot_cutoffs cannot be set for it."),
    ({"spot_cutoffs_3d": {"gfp": 3}}, "gfp has no 3-D spot count in this dataset"),
    ({"gates_to_count": ["Nope"]}, "Unknown scatter gate in gates_to_count 'Nope'. Available: none."),
    ({"fields": ["9"]}, "Unknown field of view in fields '9'. Available: 1, 2."),
])
def test_a_rule_that_cannot_be_applied_is_refused(ctx, cells, says):
    assert refusal(ctx, cells).startswith(says)


def test_a_floor_under_gates_is_refused(ctx):
    _with_gates(ctx, use_scatter_gates=True, gating_choices={"Top"})
    assert refusal(ctx, {"inclusion_floors": {"gfp": 40}}) == (
        "inclusion_floors change nothing while scatter gates say which cells count (Top). Give gates_to_count as [] to use floors.")


def test_a_spot_cutoff_is_checked_and_does_nothing_for_an_intensity(ctx):
    ctx.state.channel.smfish_channels = {"gfp"}
    assert "changes nothing in a test of gfp_mean_intensity" in refusal(ctx, {"spot_cutoffs": {"gfp": 3}})
    for bad in (-2, 1.5):
        assert "takes a whole number from -1 up" in refusal(ctx, {"spot_cutoffs": {"gfp": bad}})


def test_a_count_cutoff_of_minus_one_is_none(ctx):
    """-1 is where the app starts a count: every cell is above it."""
    from review.features.agent import _cell_rules

    ctx.state.channel.smfish_channels, held = {"gfp"}, ctx.state.cell_gating.thresh_count_on
    held["gfp"] = 2
    (row,) = _cell_rules.put(ctx, CellRules(spot_cutoffs={"gfp": -1}), ["gfp"]).changes
    assert (row["value"], row["saved"], "gfp" in held) == (None, 2, False)
    assert row["in_words"].startswith("No spot count cutoff was applied for gfp.")
    held["gfp"] = -1
    (row,) = _cell_rules.put(ctx, CellRules(spot_cutoffs={"gfp": 3}), ["gfp"]).changes
    assert (row["value"], row["saved"], held["gfp"]) == (3, None, 3)


def test_a_dataset_with_only_fields_chosen_has_rules_saved(ctx):
    from review.features.agent import _cell_rules

    floor = CellRules(inclusion_floors={"gfp": 9})
    assert _cell_rules.put(ctx, floor, ["gfp"]).saved is False
    ctx.state.cell_gating.fluor_gates.clear()
    ctx.state.cell_gating.fov_selection = {"2"}
    assert _cell_rules.put(ctx, floor, ["gfp"]).saved is True


def test_rules_that_say_nothing_are_no_rules(ctx):
    assert "for_this_request" not in ask(ctx, cells={})
    assert CellRules() == CellRules(**{f.name: f.default_factory() if f.default is dataclasses.MISSING else f.default
                                       for f in dataclasses.fields(CellRules)})


def test_a_pass_that_fails_is_an_error_and_not_an_answer(ctx, monkeypatch):
    from review.features.agent import _cell_rules

    monkeypatch.setattr(_cell_rules, "_recompute", lambda _ctx: False)
    with pytest.raises(RuntimeError, match="the gating pass failed"):
        ask(ctx, cells={"inclusion_floors": {"mcherry": 40.0}})
