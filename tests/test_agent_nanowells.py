"""What ``agent.draw_nanowells`` and ``agent.test_nanowells`` answer and refuse (``review/features/nanowell/_agent_*.py``).

The plate's nanowells straddle both base rules, ring 21 | 22 and 5 | 6 starting cells, and those just outside hold the
most cells of the plate in the control wells: one let in moves the control's cutoff and every maximum. The groups are
uneven and stand in another order than the plate's. References are the counts written here, and the Nanowells page's own
Statistics view. The real worker process is ``tests/test_agent_nanowells_app.py``.
"""

from __future__ import annotations

import base64
import copy
import dataclasses
import io
import json
import math
import statistics
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from agent.protocol import METHODS, Refused, encode_result, read_params  # noqa: E402
from domain.selections_format import make_selection  # noqa: E402
from review.features.nanowell import _agent_data as nd  # noqa: E402
from review.features.nanowell import rare_export_compute as rx  # noqa: E402
from review.features.nanowell import subset_compute as ss  # noqa: E402
from review.features.nanowell.rare_data_compute import RareParams  # noqa: E402
from review.features.nanowell.rare_reach_compute import controls_needed, reach  # noqa: E402
from tests._minimal_shell import load_dataset, minimal_shell  # noqa: E402
from tests.test_nanowell_page import _loaded, _page, _write_nanowell_dataset  # noqa: E402
from tests.test_nanowell_rare_donor import _variables  # noqa: E402

CONTROL, DRUG, WEAK = ["A03", "A01", "A02", "A04"], ["B03", "B01", "B02"], ["C02", "C01"]
GROUPS = [{"name": "Drug", "wells": DRUG}, {"name": "Untreated", "wells": CONTROL}, {"name": "Weak", "wells": WEAK}]
TWO = GROUPS[:2]
#: Cells per nanowell at t_c (0 h), by ring: q is the ring, r is 0. Ring 2 was not counted there.
FIRST = [6, 5, None] + [8] * 18 + [6, 9]
KEPT = [0, *range(3, 22)]
RESPONDERS = (4, 9, 21)


def counts() -> dict:
    """``well -> timepoint -> cells per ring``. At t_a (5 h) ring 1 has reached 7 cells and ring 0 fallen to 4."""
    plate = {}
    for i, well in enumerate(sorted(CONTROL + DRUG + WEAK)):
        late = [8 + (q * 7 + i) % 6 for q in range(23)]
        late[1] = late[22] = 90 if well in CONTROL else 1
        if well in DRUG:
            for q in RESPONDERS:
                late[q] = 40 + q
        plate[well] = {"t_c": FIRST, "t_a": [4, 7, 8] + [8] * 18 + [6, 9], "t_d": late}
    return plate


COUNTS = counts()


def late(well: str, rings=KEPT) -> list[int]:
    return [COUNTS[well]["t_d"][q] for q in rings]


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    out = _write_nanowell_dataset(tmp_path_factory.mktemp("nanowells"), counts=COUNTS)
    (out / "persistence.json").unlink()         # it was saved with every nanowell chosen
    return out


@pytest.fixture
def ctx(qtbot, plate):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, plate)
    return ctx


def answer(ctx, method: str, **asked) -> dict:
    """Through the registry and the wire format, so a value with no JSON form fails here."""
    return json.loads(encode_result(1, ctx.features.query(
        f"agent.{method}", ctx, read_params(METHODS[method], asked))))["result"]


def draw(ctx, **asked) -> dict:
    return answer(ctx, "draw_nanowells", **{"groups": GROUPS, "metric": "n", "timepoint_h": 10, **asked})["drawn"]


def rare(ctx, **asked) -> dict:
    return answer(ctx, "test_nanowells",
                  **{"groups": TWO, "control": "Untreated", "metric": "n", "direction": "higher", "timepoint_h": 10, **asked})["drawn"]


def refused(call, *args, **asked) -> str:
    with pytest.raises(Refused) as caught:
        call(*args, **asked)
    return str(caught.value)


def page_state(ctx):
    return ctx.state.feature_slice("nanowell")


def by_well(drawn: dict) -> dict:
    return {w["well"]: w for g in drawn["nanowells"] for w in g["wells"]}


def conditions(*rows, **more) -> dict:
    return {"conditions": [dict(r) for r in rows], **more}


# ── the figure ───────────────────────────────────────────────────────────────
def test_a_beeswarm_is_of_the_nanowells_the_base_rules_keep(ctx):
    got = draw(ctx)
    assert (got["axis"], got["style"], got["marks_drawn"], got["dots_not_shown"]) == ("wells", "auto", ["beeswarm"], 0)
    assert got["timepoint"] == {"h": 10.0, "name": "t_d", "recorded_h": 10.0}
    assert [(r["group"], r["well"]) for r in got["values"]] == [(g["name"], w) for g in GROUPS for w in g["wells"]]
    for row in got["values"]:
        want = late(row["well"])
        q1, _m, q3 = statistics.quantiles(want, n=4, method="inclusive")
        assert row["well_value"] == row["median"]
        assert (row["nanowells"], row["min"], row["median"], row["max"], row["q1"], row["q3"]) == (
            20, min(want), statistics.median(want), max(want), q1, q3)
    for group, asked in zip(got["groups"], GROUPS):
        (value,) = group["values"]
        assert (group["name"], group["wells"], value["wells"], value["nanowells"]) == (
            asked["name"], asked["wells"], len(asked["wells"]), 20 * len(asked["wells"]))
        assert value["value"] == pytest.approx(statistics.mean(statistics.median(late(w)) for w in asked["wells"]))
    assert got["rules"]["base"] == {"applied": True, "lifted": False, "conditions": ["Ring (steps from the centre) ≤21", "Starting cells ≥6"]}
    assert (got["rules"]["dataset"], got["rules"]["request"]) == (None, None)
    assert got["rules"]["first_timepoint"] == {"h": 0.0, "name": "t_c", "recorded_h": 0.0,
                                               "is": "the earliest timepoint of every well"}
    # Ring 2 has no starting count, so whether it had more than 5 cells is not known.
    assert by_well(got)["B01"] == {"well": "B01", "nanowells": 23, "kept": 20, "left_out": 2, "no_value_for_a_rule": 1}
    assert [g["kept"] for g in got["nanowells"]] == [60, 80, 40]


def test_the_first_timepoint_asked_for_is_where_starting_cells_are_counted(ctx):
    got = draw(ctx, first_timepoint_h=5)
    kept = [q for q in range(1, 22)]            # ring 0 has fallen to 4 cells there, rings 1 and 2 have more than 5
    assert got["values"][0]["nanowells"] == len(kept)
    assert {r["well"]: r["max"] for r in got["values"]}["A01"] == max(late("A01", kept)) == 90
    assert got["rules"]["first_timepoint"]["h"] == 5.0


def test_corrected_hours_are_said_beside_the_file_names_and_never_taken_for_them(ctx):
    assert draw(ctx)["time_correction"] is None
    ctx.state.plot.time_scale, ctx.state.plot.time_offset = 4.0, 2.0
    for got in (draw(ctx), rare(ctx)):
        said = got["time_correction"]
        assert said["in_words"] == "filename value × 4 + 2"
        assert {"timepoint_h": 10.0, "corrected_h": 42.0} in said["timepoints"]
    assert refused(draw, ctx, timepoint_h=42).startswith("42 h is the corrected hour of 10 h (filename value × 4 + 2).")
    assert "ask for 10" in refused(rare, ctx, timepoint_h=42)
    assert "corrected hour of 5 h" in refused(draw, ctx, first_timepoint_h=22)
    at = conditions({"field": "n", "op": "le", "a": 20, "at_timepoint_h": 22})
    assert "corrected hour of 5 h" in refused(draw, ctx, rules=at)


def test_wells_whose_earliest_timepoints_differ_are_named(ctx, monkeypatch):
    real = nd.read_tables

    def later(ctx, wells):
        data = real(ctx, wells)
        timepoints = data.timepoints
        monkeypatch.setattr(type(data), "timepoints", lambda self, well=None: ["t_a", "t_d"] if well == "B01" else timepoints())
        return data

    monkeypatch.setattr(nd, "read_tables", later)
    first = draw(ctx)["rules"]["first_timepoint"]
    assert first["h"] is None and first["by_well"]["B01"] == 5.0 and first["by_well"]["A01"] == 0.0


def test_along_time_each_group_has_a_panel_and_every_timepoint_its_values(ctx):
    got = draw(ctx, axis="time", timepoint_h=None)
    rows = {(r["well"], r["timepoint_h"]): r for r in got["values"]}
    assert len(rows) == 9 * 3 and got["timepoint"] is None
    assert rows["B01", 10.0]["max"] == 61 and rows["B01", 0.0]["median"] == 8
    assert [(v["timepoint_h"], v["wells"]) for v in got["groups"][1]["values"]] == [(0.0, 4), (5.0, 4), (10.0, 4)]


@pytest.mark.parametrize(("style", "seen"), [("violin", ["violin"]), ("histogram", ["histogram"])])
def test_the_other_styles_draw_themselves(ctx, style, seen):
    got = draw(ctx, style=style)
    assert got["marks_drawn"] == seen and got["dots_not_shown"] is None


def test_a_fraction_above_a_value_is_of_each_wells_nanowells(ctx):
    got = draw(ctx, responding_above=30)
    assert {r["well"]: r["fraction_responding"] for r in got["values"]}["B02"] == pytest.approx(3 / 20)
    assert got["groups"][0]["values"][0]["fraction_responding"] == pytest.approx(3 / 20)
    assert got["responding_above"] == 30.0 and "fraction_responding" not in draw(ctx)["values"][0]


def test_dots_that_do_not_fit_are_counted(ctx, monkeypatch):
    from review.features.nanowell import _agent_draw

    monkeypatch.setattr(_agent_draw, "_SIZE_IN", (4.0, 6.5))
    got = draw(ctx, metric="count_fc", timepoint_h=5)           # nearly every fold change is 1, so a row overflows
    assert got["dots_not_shown"] > 0 and sum(r["nanowells"] for r in got["values"]) == 180


def test_a_metric_of_one_channel_is_read_in_that_channel(ctx):
    got = draw(ctx, metric="signal", channel="gfp")
    assert got["channel"] == "GFP" and got["values"][1]["max"] == 100.0 * max(late("B01"))
    assert draw(ctx, metric="signal")["channel"] == "GFP", "the page's"


@pytest.mark.parametrize(("asked", "is_"), [({"timepoint_h": 0}, "0 h is the earliest timepoint of every well"),
                                            ({"timepoint_h": 5, "first_timepoint_h": 5}, "5 h is the first timepoint asked for")])
def test_a_change_at_the_timepoint_it_is_measured_from_is_drawn_and_said_to_say_nothing(ctx, asked, is_):
    got = draw(ctx, metric="count_fc", **asked)
    assert {r["median"] for r in got["values"]} == {1.0}
    assert f"{is_}, which count_fc is measured from, so it says nothing there. A later timepoint does." in got["notes"]


def test_a_request_with_no_timepoint_has_the_pages(ctx):
    assert draw(ctx, timepoint_h=None)["axis"] == "time", "as the page opens"
    assert draw(ctx, timepoint_h=None, axis="wells")["timepoint"]["h"] == 10.0, "the latest"


def test_a_one_value_per_nanowell_metric_has_no_timepoint(ctx):
    got = draw(ctx, metric="growth_rate", timepoint_h=None)
    assert got["timepoint"] is None and got["values"][0]["timepoint_h"] is None and got["values"][0]["nanowells"] > 0


def test_a_long_answer_is_cut_and_says_so(ctx, monkeypatch):
    from review.features.nanowell import _agent_draw

    monkeypatch.setattr(_agent_draw, "MAX_ROWS", 4)
    got = draw(ctx)
    assert len(got["values"]) == 4 and got["values_cut"] == 5


# ── the rules ────────────────────────────────────────────────────────────────
def test_an_any_rule_cannot_let_in_what_the_base_rules_leave_out(ctx):
    got = draw(ctx, rules=conditions({"field": "ring", "op": "ge", "a": 20}, {"field": "n0", "op": "le", "a": 6}, match="any"))
    # Alone it keeps ring 22 (ring) and ring 1 (5 starting cells); with the base rules, 0, 20 and 21.
    assert by_well(got)["A01"]["kept"] == 3 and {r["well"]: r["max"] for r in got["values"]}["A01"] == max(late("A01", [0, 20, 21]))
    assert got["rules"]["request"] == {"conditions": ["Ring (steps from the centre) ≥20", "Starting cells ≤6"], "match": "any"}
    assert "In all, 27 of 207 nanowells are used." in got["notes"][0]
    assert by_well(got)["A01"] == {"well": "A01", "nanowells": 23, "kept": 3, "left_out": 19, "no_value_for_a_rule": 1}


def test_the_datasets_own_subset_is_in_force_alone_and_a_request_narrows_it(ctx):
    st = page_state(ctx)
    st.subset = ss.Subset((ss.Condition("ring", "ge", 20.0),), "any")
    st.saved_subsets = {"Edge": st.subset}
    got = draw(ctx)
    # Ring 22, which the base rules would leave out, is in it.
    assert by_well(got)["A01"]["kept"] == 3 and got["values"][3]["max"] == 90 and got["notes"][0].startswith("The field labels")
    rules = got["rules"]
    assert (rules["base"]["applied"], rules["base"]["lifted"], rules["request"]) == (False, False, None)
    assert rules["dataset"] == {"conditions": ["Ring (steps from the centre) ≥20"], "match": "any", "name": "Edge"}
    narrowed = draw(ctx, rules=conditions({"field": "ring", "op": "le", "a": 21}))
    assert by_well(narrowed)["A01"]["kept"] == 2
    assert narrowed["rules"]["request"]["conditions"] == ["Ring (steps from the centre) ≤21"]
    assert narrowed["notes"][0].startswith("Kept only if also: Ring (steps from the centre) ≤21 (the request's rule).")
    assert rare(ctx)["treatments"][0]["cutoff"]["value"] == 90
    said = refused(draw, ctx, rules=conditions({"field": "ring", "op": "le", "a": 3}))
    assert "The dataset's own Subset: Ring (steps from the centre) ≥20. By the request's rule: Ring" in said


@pytest.mark.parametrize("lift", [False, True])
def test_a_page_set_to_every_nanowell_uses_every_nanowell(ctx, lift):
    page_state(ctx).subset = ss.Subset()
    got = draw(ctx, rules={"lift_base_rules": lift})
    assert by_well(got)["A01"]["kept"] == 23 and not got["rules"]["base"]["applied"] and not got["rules"]["base"]["lifted"]
    assert got["rules"]["dataset"] == {"conditions": [], "match": "all", "name": "All nanowells"}
    none = "There were no base rules to lift: this dataset has a Subset of its own, which was used."
    assert (none in got["notes"]) is lift
    assert rare(ctx, rules={"lift_base_rules": lift})["warnings"] == []


def test_only_the_request_lifts_the_base_rules_and_the_answer_leads_with_it(ctx):
    got = draw(ctx, rules={"lift_base_rules": True})
    assert by_well(got)["A01"]["kept"] == 23 and got["notes"][0].startswith("The base rules were LIFTED")
    assert got["rules"]["base"]["applied"] is False
    tested = rare(ctx, rules={"lift_base_rules": True})
    assert tested["warnings"][0].startswith("The base rules were LIFTED")
    assert tested["treatments"][0]["cutoff"]["value"] == 90 and rare(ctx)["warnings"] == []


def test_a_scatter_gate_of_the_dataset_is_a_rule_by_its_name(ctx):
    ctx.state.cell_gating.scatter_gates = [{"name": "Big", "x_col": "nw::n", "y_col": "nw::tp_order",
                                            "x0": 30.0, "x1": 99.0, "y0": 1.5, "y1": 2.5}]
    got = draw(ctx, groups=[GROUPS[0]], rules=conditions({"field": "gate", "op": "in", "values": ["Big"], "at": "any"}))
    assert [r["nanowells"] for r in got["values"]] == [3, 3, 3] and got["values"][0]["min"] == 44


def test_a_gate_is_judged_on_the_counts_it_was_drawn_on_not_on_those_it_leaves(ctx):
    """The gate leaves out every cell outside it, so on the counts that are left a nanowell of 14 cells has none, which is
    inside a gate for few cells."""
    from review.data.data_loading import get_rows

    ctx.state.cell_gating.scatter_gates = [{"name": "Few", "x_col": "nw::n", "y_col": "nw::tp_order",
                                            "x0": -0.5, "x1": 10.5, "y0": 1.5, "y1": 2.5}]
    few = [q for q in KEPT if COUNTS["B01"]["t_d"][q] <= 10]
    frame = get_rows(ctx, "B01")
    frame["Gate_Pass"] = ((frame["timepoint"] != "t_d") | frame["nw_q"].isin(few)).astype(int)
    got = draw(ctx, groups=[{"name": "a", "wells": ["B01"]}],
               rules=conditions({"field": "gate", "op": "in", "values": ["Few"], "at": "latest"}))
    assert got["values"][0]["nanowells"] == len(few) < 20 and got["values"][0]["max"] <= 10


@pytest.mark.parametrize(("at", "kept"), [({"at": "latest"}, 17), ({"at_timepoint_h": 10}, 17), ({"at": "first"}, 20), ({}, 20),
                                          ({"at": "earliest"}, 20), ({"at": "every"}, 17), ({"at": "any"}, 20)])
def test_a_condition_is_read_at_the_timepoint_it_names(ctx, at, kept):
    got = draw(ctx, groups=[GROUPS[0]], rules=conditions({"field": "n", "op": "le", "a": 20, **at}))
    assert [w["kept"] for w in got["nanowells"][0]["wells"]] == [kept] * 3


BAD_RULES = [
    ({"field": "rings", "op": "le", "a": 3}, "Unknown field in rules.conditions[0] 'rings'"),
    ({"field": "ring", "op": "in", "values": ["3"]}, "Unknown op for ring in rules.conditions[0] 'in'"),
    ({"field": "gate", "op": "in", "values": ["Mid"]}, "Unknown field in rules.conditions[0] 'gate'"),
    ({"field": "ring", "op": "le"}, "ring le needs a."),
    ({"field": "ring", "op": "between", "a": 3}, "ring between needs b."),
    ({"field": "ring", "op": "le", "a": 3, "b": 4}, "ring le does not use b."),
    ({"field": "ring", "op": "le", "a": 3, "at": "latest"}, "ring le does not use at."),
    ({"field": "ring", "op": "le", "a": 3, "at_timepoint_h": 5}, "ring le does not use at_timepoint_h."),
    ({"field": "fused", "op": "no", "a": 1}, "fused no does not use a."),
    ({"field": "owner", "op": "in"}, "owner in needs values."),
    ({"field": "owner", "op": "in", "values": ["F9"]}, "Unknown value for owner in rules.conditions[0] 'F9'"),
    ({"field": "n", "op": "le", "a": 3, "at": "latest", "at_timepoint_h": 5}, "give at or at_timepoint_h, not both"),
    ({"field": "n", "op": "le", "a": 3, "at_timepoint_h": 6}, "Unknown timepoint in rules.conditions[0]"),
    ({"field": "ring", "op": "between", "a": 9, "b": 3}, "rules.conditions[0]: "),
]


@pytest.mark.parametrize(("bad", "words"), BAD_RULES, ids=[w for _b, w in BAD_RULES])
def test_a_rule_the_page_would_drop_or_misread_is_refused(ctx, bad, words):
    assert words in refused(draw, ctx, rules=conditions(bad))


def test_a_rule_set_that_cannot_be_is_refused(ctx):
    assert "there are none" in refused(draw, ctx, rules={"match": "any"})
    many = [{"field": "ring", "op": "le", "a": float(i)} for i in range(ss.MAX_CONDITIONS + 1)]
    assert refused(draw, ctx, rules=conditions(*many)).startswith("rules: ")
    said = refused(draw, ctx, rules=conditions({"field": "ring", "op": "ge", "a": 22}))
    assert said.startswith("Group 'Drug' has no nanowell that passes the rules.") and "Starting cells ≥6" in said


def test_a_well_with_nothing_left_is_named_and_a_group_with_nothing_is_refused(ctx):
    rule = {"field": "n", "op": "ge", "a": 47, "at": "latest"}      # ring 9 has 49 cells and ring 21 has 61, in Drug alone
    assert "Group 'Untreated' has no nanowell that passes the rules" in refused(draw, ctx, rules=conditions(rule))
    mixed = [{"name": "Mixed", "wells": ["A01", "B01"]}]
    got = draw(ctx, groups=mixed, rules=conditions(rule))
    assert [r["well"] for r in got["values"]] == ["B01"]
    assert "No nanowell that passes the rules in A01, so it is not in the result." in got["notes"]


# ── what is refused of a figure ──────────────────────────────────────────────
REFUSALS = [
    ({"groups": []}, "No groups were named, and the Nanowells page of this dataset shows none. No nanowell wells selected."),
    ({"groups": [{"name": "a", "wells": ["Z09"]}]}, "Unknown well in group 'a' 'Z09'"),
    ({"groups": [{"name": "a", "wells": ["A01"]}, {"name": "b", "wells": ["A01"]}]}, "A01 is in two groups, 'a' and 'b'"),
    ({"groups": [{"name": "a", "wells": []}]}, "a"),
    ({"metric": "cells"}, "Unknown nanowell metric 'cells'"),
    ({"metric": "volume"}, "Unknown nanowell metric 'volume'"),
    ({"channel": "GFP"}, "n has no channel"),
    ({"metric": "signal", "channel": "rfp"}, "'rfp'"),
    ({"timepoint_h": 7}, "Unknown timepoint in hours 7"),
    ({"first_timepoint_h": 7}, "Unknown first timepoint in hours 7"),
    ({"axis": "time"}, "timepoint_h does not apply"),
    ({"metric": "growth_rate"}, "timepoint_h does not apply to it"),
    ({"metric": "growth_rate", "timepoint_h": None, "axis": "time"}, 'axis "time" does not apply to it'),
    ({"dpi": 10}, "dpi must be from"),
]


@pytest.mark.parametrize(("asked", "words"), REFUSALS, ids=[str(a)[:60] for a, _w in REFUSALS])
def test_a_figure_that_cannot_be_drawn_as_asked_is_refused(ctx, asked, words):
    assert words in refused(draw, ctx, **asked)


def test_more_groups_than_there_are_panels_is_refused_along_time(ctx, plate, monkeypatch):
    from review.features.nanowell import renderer

    monkeypatch.setattr(renderer, "MAX_PANELS", 2)
    assert "Ask for fewer groups" in refused(draw, ctx, axis="time", timepoint_h=None)


def test_a_dataset_that_is_no_nanowell_plate_is_refused(ctx, plate, monkeypatch):
    info = ctx.state.dataset.pipeline_info
    ctx.state.dataset.pipeline_info = {}
    assert "This dataset has no nanowells" in refused(draw, ctx)
    ctx.state.dataset.pipeline_info = info
    monkeypatch.setattr(ctx.state.dataset, "data_dir", plate.parent / "in")
    assert "no nanowell tables" in refused(draw, ctx)


def test_a_build_without_the_page_offers_no_nanowell_tool(monkeypatch):
    import allwell_agent
    from review.features import registry

    real = registry.build_feature_registry
    assert {"draw_nanowells", "test_nanowells", "nanowell_image", "nanowell_view", "save_nanowell_settings"} <= set(allwell_agent.available_methods())
    without = type(real())(feature for feature in real()._by_name.values() if feature.name != "Nanowells")
    monkeypatch.setattr(registry, "build_feature_registry", lambda: without)
    assert not {"draw_nanowells", "test_nanowells", "nanowell_image", "nanowell_view", "save_nanowell_settings"} & set(allwell_agent.available_methods())
    assert "no Nanowells page" in refused(_design, 4, [3])


def test_tables_that_cannot_be_read_are_refused(qtbot, tmp_path):
    out = _write_nanowell_dataset(tmp_path, counts={w: COUNTS[w] for w in ("A01", "B01")})
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, out)
    pair = [{"name": "a", "wells": ["A01"]}, {"name": "b", "wells": ["B01"]}]
    table = out / "nanowells" / "B01.csv"
    text = table.read_text()
    table.unlink()
    assert "No nanowell table was made for B01" in refused(draw, ctx, groups=pair)
    table.write_text(text)
    assert draw(ctx, groups=pair)["values"]
    grid = out / "nanowells" / "A01_grid.json"
    grid.write_text(json.dumps({**json.loads(grid.read_text()), "scheme_version": 999}))
    said = refused(draw, ctx, groups=pair)
    assert said.startswith("Not every nanowell table asked for can be used. A01: scheme version 999")
    info = json.loads((out / "pipeline_info.json").read_text())
    info["nanowell"]["scheme_version"] = 999
    (out / "pipeline_info.json").write_text(json.dumps(info))
    assert "The nanowell tables could not be read" in refused(draw, ctx, groups=pair)


@pytest.mark.parametrize("wrong", ["metric", "axis", "timepoint", "baseline", "groups", "values"])
def test_a_figure_that_is_not_the_one_asked_for_is_refused(ctx, monkeypatch, wrong):
    from review.features.nanowell import controller as nwc

    real = nwc.draw_view

    def other(fig, view, metrics, data, **kw):
        if wrong == "groups":
            kw["groups"] = dict(reversed(kw["groups"].items()))
        if wrong == "values":
            metrics = metrics[metrics["nw_q"] != 5]
        if wrong in ("metric", "axis", "timepoint", "baseline"):
            kw[wrong] = {"metric": "log2_count_fc", "axis": "time", "timepoint": "t_a", "baseline": "tp:t_a"}[wrong]
        return real(fig, view, metrics, data, **kw)

    monkeypatch.setattr(nwc, "draw_view", other)
    assert "The app drew other" in refused(draw, ctx)


# ── a person's page ──────────────────────────────────────────────────────────
def test_what_a_person_saved_on_the_page_is_what_a_request_gives(ctx):
    st = page_state(ctx)
    st.baseline, st.moving, st.moving_centred, st.cohort = "tp:t_a", 3, True, True
    st.control, st.excluded_wells, st.rare_direction, st.rare_strata = "Weak", ["B01"], "lower", "none"
    st.dist_style, st.thresholds, st.metric, st.axis, st.stats_test = "violin", {"n": 12.0}, "n", "time", "rare"
    before = copy.deepcopy(st.to_config())
    got = answer(ctx, "draw_nanowells", groups=GROUPS)["drawn"]
    assert (got["metric"], got["axis"], got["style"], got["responding_above"]) == ("n", "time", "violin", 12.0)
    assert got["rules"]["first_timepoint"] == {"h": 5.0, "name": "t_a", "recorded_h": 5.0,
                                               "is": "the Baseline saved on the Nanowells page"}
    rows = {(r["well"], r["timepoint_h"]): r for r in got["values"]}
    # A centered window of three is whole only at the middle timepoint.
    kept = [q for q in range(1, 22)]
    means = [statistics.mean(COUNTS["B02"][tp][q] for tp in ("t_c", "t_a", "t_d")) for q in kept if q != 2]
    assert rows["B02", 5.0]["nanowells"] == 20 and rows["B02", 5.0]["median"] == pytest.approx(statistics.median(means))
    assert "B01" not in {r["well"] for r in got["values"]}
    assert "Excluded, as saved on the Nanowells page: B01." in got["notes"]
    assert {(r["name"], r["from"]) for r in got["settings_in_force"]} == {
        (name, "the dataset") for name in ("moving_kind", "moving", "cohort", "excluded_wells", "responding")}
    st.moving = 1
    tested = answer(ctx, "test_nanowells", groups=GROUPS)["drawn"]
    assert (tested["control"], tested["direction"], tested["control_guessed"], tested["timepoint"]["h"]) == ("Weak", "lower", False, 10.0)
    assert "The Fixed cohort does not apply to the rare-responder tests." in tested["notes"]
    st.moving = 3
    assert st.to_config() == before, "a request changed the page"


def test_a_field_of_the_request_goes_before_what_is_saved(ctx):
    st = page_state(ctx)
    st.baseline, st.dist_style, st.thresholds, st.axis, st.control = "tp:t_a", "violin", {"n": 12.0}, "time", "Weak"
    got = draw(ctx, first_timepoint_h=0, style="histogram", responding_above=30)
    assert (got["axis"], got["style"], got["responding_above"], got["rules"]["first_timepoint"]["h"]) == ("wells", "histogram", 30.0, 0.0)
    assert got["rules"]["first_timepoint"]["is"] == "the first timepoint asked for"
    assert rare(ctx)["control"] == "Untreated"
    # Taken away for one figure: a saved cut is a setting where the request does not use its own field for it.
    assert draw(ctx, settings={"responding": ""})["responding_above"] is None


def test_a_control_that_was_only_taken_by_its_name_is_said(ctx):
    got = answer(ctx, "test_nanowells", groups=TWO, direction="higher")["drawn"]
    assert (got["control"], got["control_guessed"]) == ("Untreated", True)
    assert any(note.startswith("⚠ Untreated was taken as the control because of its name") for note in got["notes"])
    assert page_state(ctx).control == "" == page_state(ctx).control_guessed
    nobody = [{"name": "One", "wells": DRUG}, {"name": "Two", "wells": CONTROL}]
    assert "Name it in control." in refused(answer, ctx, "test_nanowells", groups=nobody, direction="higher")


# ── the groups the page shows ───────────────────────────────────────────────
def test_with_no_groups_named_those_of_the_page_are_drawn(ctx):
    ctx.state.selection.selections = [make_selection(name=n, wells=w) for n, w in (("Drug", DRUG), ("Untreated", CONTROL))]
    got = answer(ctx, "draw_nanowells", timepoint_h=10)["drawn"]
    named = draw(ctx, groups=[{"name": g["name"], "wells": g["wells"]} for g in got["groups"]])
    assert {g["name"]: sorted(g["wells"]) for g in got["groups"]} == {"Drug": sorted(DRUG), "Untreated": sorted(CONTROL)}
    assert got["values"] == named["values"]
    st = page_state(ctx)
    st.excluded_wells = list(DRUG)          # the page shows the other group alone, and so does the answer
    assert [g["name"] for g in answer(ctx, "draw_nanowells")["drawn"]["groups"]] == ["Untreated"]
    said = refused(draw, ctx, groups=TWO)
    assert said == ("Every well of 'Drug' is excluded on the Nanowells page (excluded_wells). Leave the group out, or give "
                    "excluded_wells in settings.")
    st.excluded_wells = []
    rule = conditions({"field": "n", "op": "ge", "a": 47, "at": "latest"})          # in Drug alone
    left = answer(ctx, "draw_nanowells", rules=rule)["drawn"]
    assert [g["name"] for g in left["groups"]] == ["Drug"]
    assert f"No nanowell that passes the rules in {', '.join(CONTROL)}, so they are not in the result." in left["notes"], left["notes"]


# ── the test ─────────────────────────────────────────────────────────────────
def test_the_exceedance_test_counts_the_wells_nanowells_past_the_control(ctx):
    got = rare(ctx)
    (drug,) = got["treatments"]
    cutoff = max(v for w in CONTROL for v in late(w))
    assert drug["cutoff"]["value"] == cutoff == 13
    assert drug["past_cutoff"] == {"treatment": {"past": 9, "nanowells": 60}, "control": {"past": 0, "nanowells": 80}}
    assert {r["well"]: (r["group"], r["past"], r["nanowells"]) for r in drug["by_well"]} == {
        **{w: ("Drug", 3, 20) for w in DRUG}, **{w: ("Untreated", 0, 20) for w in CONTROL}}
    # 4 + 3 wells can be labeled in 35 ways, and no other puts as much past the cutoff.
    assert drug["relabeling"]["p"] == pytest.approx(1 / 35) == drug["relabeling"]["lowest_possible_p"]
    assert drug["relabeling"]["relabelings"] == 35 and drug["exceedance"]["p"] < 0.01
    assert got["verdicts"] == [{"treatment": "Drug", "verdict": "rare responders detected"}]
    assert drug["exceedance"]["odds_ratio"] is None and drug["exceedance"]["odds_ratio_is_unbounded"]
    assert drug["could_be_detected"]["possible"] and got["control"] == "Untreated"
    assert [t["tested"] for t in got["nanowells_tested"]] == [20] * 7
    assert drug["wells"] == {"treatment": 3, "control": 4}


def flagged(drawn: dict, treatment: int = 0) -> list[tuple]:
    """``(well, q, value)`` of each nanowell an answer names as past the cutoff, held against the counts beside them."""
    said = drawn["treatments"][treatment]
    named = said["nanowells_past_cutoff"]
    assert named["nanowells"] == sum(w["past"] for w in said["by_well"]) == len(named["listed"]) + named["not_listed"]
    if not named["not_listed"]:
        for row in said["by_well"]:
            assert sum(n["well"] == row["well"] for n in named["listed"]) == row["past"], row
    return [(n["well"], n["q"], n["value"]) for n in named["listed"]]


def test_the_nanowells_past_the_cutoff_are_named_and_are_those_that_were_counted(ctx):
    got = rare(ctx, groups=GROUPS)
    # The furthest past first. Rings 1 and 22, which the base rules leave out, hold the most cells of the control wells.
    assert flagged(got) == [(w, q, 40 + q) for q in (21, 9, 4) for w in ("B01", "B02", "B03")]
    assert flagged(got, 1) == []
    first = got["treatments"][0]["nanowells_past_cutoff"]["listed"][0]
    assert first == {"well": "B01", "q": 21, "r": 0, "name": "B01 · nanowell 21,0", "group": "Drug", "value": 61,
                     "starting_cells": 6, "tile": "F0"}
    added = conditions({"field": "ring", "op": "le", "a": 9})
    assert flagged(rare(ctx, rules=added)) == [(w, q, 40 + q) for q in (9, 4) for w in ("B01", "B02", "B03")]
    assert flagged(rare(ctx, timepoint_h=5)) == []


def replated(qtbot, tmp_path, change) -> object:
    """The plate with *change* made to its counts, opened."""
    counts = copy.deepcopy({w: COUNTS[w] for w in CONTROL + DRUG})
    change(counts)
    out = _write_nanowell_dataset(tmp_path, counts=counts)
    (out / "persistence.json").unlink()
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, out)
    return ctx


def test_a_control_wells_nanowell_is_named_against_the_cutoff_of_the_other_control_wells(qtbot, tmp_path):
    def change(counts):
        counts["A01"]["t_d"][5] = counts["A02"]["t_d"][6] = 30
        counts["B02"]["t_d"][4] = 14

    got = rare(replated(qtbot, tmp_path, change))
    said = got["treatments"][0]
    cutoffs = {w["well"]: w["cutoff"] for w in said["by_well"]}
    assert cutoffs["B01"] == cutoffs["B02"] == cutoffs["B03"] == said["cutoff"]["value"] != cutoffs["A01"]
    controls = [n for n in flagged(got) if n[0] in CONTROL]
    assert controls == [(w, q, v) for w, q, v in (("A01", 5, 30), ("A02", 6, 30)) if v > cutoffs[w]] and controls
    # They stand after every treated one, however far past the cutoff.
    assert [n[0] in CONTROL for n in flagged(got)] == sorted(n[0] in CONTROL for n in flagged(got))
    assert ("B02", 4, 14) not in flagged(got) and cutoffs["B02"] > 14


def test_for_fewer_cells_the_nanowells_named_are_the_lowest_with_the_values_they_have(qtbot, tmp_path):
    def change(counts):
        for well in DRUG:
            counts[well]["t_d"][4], counts[well]["t_d"][9] = 2, 1

    got = rare(replated(qtbot, tmp_path, change), direction="lower")
    assert flagged(got) == [(w, q, n) for q, n in ((9, 1), (4, 2)) for w in ("B01", "B02", "B03")]
    assert all(2 < w["cutoff"] <= 8 for w in got["treatments"][0]["by_well"])


def test_a_metric_of_one_value_per_nanowell_names_them_too(ctx):
    got = rare(ctx, metric="growth_rate", timepoint_h=None)
    said = got["treatments"][0]
    named = said["nanowells_past_cutoff"]
    # The slope of the count's logarithm over 0, 5 and 10 h, whose middle time leaves only the ends.
    want = {(w["well"], q): pytest.approx(math.log(COUNTS[w["well"]]["t_d"][q] / FIRST[q]) / 10) for w in said["by_well"]
            for q in KEPT if math.log(COUNTS[w["well"]]["t_d"][q] / FIRST[q]) / 10 > w["cutoff"]}
    assert {(w, q): v for w, q, v in flagged(got)} == want
    assert {(w, q) for w in DRUG for q in RESPONDERS} <= set(want)
    assert all((n["starting_cells"], n["tile"]) == (FIRST[n["q"]], "F0") for n in named["listed"])
    assert "earliest timepoint" in named["is"]


def test_a_long_list_of_nanowells_is_cut_from_its_weak_end_and_says_so(ctx, monkeypatch):
    from review.features.nanowell import _agent_rare as nr

    monkeypatch.setattr(nr, "MAX_LISTED", 4)
    monkeypatch.setattr(nr, "MIN_LISTED", 1)
    got = rare(ctx)
    assert flagged(got) == [("B01", 21, 61), ("B02", 21, 61), ("B03", 21, 61), ("B01", 9, 49)]
    assert got["treatments"][0]["nanowells_past_cutoff"]["not_listed"] == 5
    assert len(flagged(rare(ctx, groups=GROUPS))) == 2, "two treatments share the room"
    monkeypatch.setattr(nr, "MIN_LISTED", 3)
    assert len(flagged(rare(ctx, groups=GROUPS))) == 3


def test_nanowells_that_are_not_those_counted_are_never_named(ctx, monkeypatch):
    from review.features.nanowell import _agent_rare as nr

    real = nr._past_cutoff

    def other(plate, result, unit, *rest):
        counts = [dataclasses.replace(c, k=c.k + (c.key.endswith("B02"))) for c in unit.primary.counts]
        return real(plate, result, SimpleNamespace(primary=SimpleNamespace(counts=counts)), *rest)

    monkeypatch.setattr(nr, "_past_cutoff", other)
    assert "counted 4 nanowells of" in (said := refused(rare, ctx)) and "3 were found" in said


def test_a_test_with_too_few_wells_says_it_cannot_decide(ctx):
    got = rare(ctx, groups=[{"name": "Drug", "wells": DRUG[:2]}, {"name": "Untreated", "wells": CONTROL[:3]}])
    (drug,) = got["treatments"]
    assert drug["verdict"] == "cannot be decided with these wells" and "add control wells" in drug["says"]
    assert not drug["could_be_detected"]["possible"] and drug["relabeling"]["p"] == pytest.approx(0.1)
    tiny = rare(ctx, groups=[{"name": "Drug", "wells": DRUG[:1]}, {"name": "Untreated", "wells": CONTROL[:3]}])["treatments"][0]
    assert tiny["verdict"] == "too few wells to test the group"
    for key in ("higher_criticism", "upper_tail_shape"):
        assert tiny["supporting"][key]["p"] is None and tiny["supporting"][key]["says"] == "not run"
    assert tiny["relabeling"]["p"] is None and tiny["relabeling"]["says"].startswith("not run")
    assert tiny["exceedance"]["p"] is None and tiny["exceedance"]["says"]


def test_the_direction_left_out_is_the_pages_and_the_answer_says_that_the_other_was_not_tested(ctx):
    asked = {"groups": TWO, "test": "rare", "control": "Untreated", "metric": "n", "timepoint_h": 10}
    assert answer(ctx, "test_nanowells", **asked)["drawn"]["direction"] == "higher"
    page_state(ctx).rare_direction = "lower"
    assert answer(ctx, "test_nanowells", **asked)["drawn"]["direction"] == "lower"
    for direction, other in (("higher", "lower"), ("lower", "higher")):
        said = rare(ctx, direction=direction)["direction_is"]
        assert said.startswith(f"Only nanowells {direction} than the control's cutoff were counted. Whether a treatment has more "
                               f"nanowells that are {other} was not tested")


def test_the_design_asks_for_what_only_the_person_can_say():
    question, = _design(4, [3])["needs_an_answer"]
    assert (question["settings"], question["options"]) == (["direction"], ["higher", "lower"])
    assert "tests one direction and says nothing of the other" in question["question"]


def test_the_direction_is_the_one_asked_for(ctx):
    got = rare(ctx, direction="lower")
    assert got["direction"] == "lower" and got["treatments"][0]["cutoff"]["value"] == 8
    assert got["treatments"][0]["past_cutoff"]["treatment"]["past"] == 0


def test_the_answer_is_the_pages_own(qtbot, plate, monkeypatch):
    """The page's Statistics view, driven by its controls, against the request."""
    from review.domain import plot_members
    from review.domain.batch_models import ReplicateSet
    from review.features.nanowell.tab_view import VIEWS
    from tests.test_nanowell_rare_responders_page import _choose

    monkeypatch.setattr(plot_members, "plot_replicate_sets",
                        lambda ctx: [ReplicateSet(g["name"], list(g["wells"])) for g in GROUPS])
    ctx = _page(qtbot, plate)
    ctx.state.selection.selected_wells = {*CONTROL, *DRUG, *WEAK}
    st = _loaded(qtbot, ctx)
    ctx.widgets.get("_nw_view_bar").setCurrentIndex([k for k, _l in VIEWS].index("statistics"))
    _choose(ctx, "_nw_tp_cb", "t_d")
    _choose(ctx, "_nw_stats_test_cb", "rare")
    _choose(ctx, "_nw_control_cb", "Untreated")
    qtbot.waitUntil(lambda: any(getattr(r, "units", None) for r in st.rare_results.values()), timeout=30000)
    units = {u.treatment: u for u in st.rare_results[next(reversed(st.rare_results))].units}
    got = rare(ctx, groups=GROUPS)
    assert [t["name"] for t in got["treatments"]] == ["Drug", "Weak"]
    for t in got["treatments"]:
        unit = units[t["name"]]
        assert (t["verdict"], t["exceedance"]["p"], t["exceedance"]["q"], t["relabeling"]["p"], t["cutoff"]["value"]) == (
            rx.verdict(unit, RareParams()), *(None if v != v else v for v in (unit.primary.p, unit.q["exceedance"])),
            unit.primary.perm and unit.primary.perm.p, unit.thresholds["all"])
    assert got["treatments"][0]["relabeling"]["p"] and got["treatments"][1]["relabeling"]["p"] is None
    # Beside a second treatment, three wells alone are no longer enough: 1 in 35 twice over is above 0.05.
    assert got["treatments"][0]["could_be_detected"]["possible_if_only_this_group_responds"] is False
    assert rare(ctx)["treatments"][0]["could_be_detected"]["possible_if_only_this_group_responds"] is True


@pytest.mark.parametrize("treatments", [2, 5])
def test_the_pictures_are_the_whole_figure_in_readable_parts(ctx, monkeypatch, treatments):
    from PIL import Image

    from review.features.nanowell import _agent_rare as nr

    heights, real = [], nr._pictures
    monkeypatch.setattr(nr, "_pictures", lambda fig, dpi: (heights.append(fig.get_figheight()), real(fig, dpi))[1])
    wells = [w for w in sorted(COUNTS) if w not in CONTROL[:4 if treatments == 2 else 2]]
    share = 2 if treatments == 2 else 1
    groups = [{"name": "Untreated", "wells": CONTROL[:4 if treatments == 2 else 2]},
              *({"name": f"T{i}", "wells": wells[i * share:(i + 1) * share]} for i in range(treatments))]
    got = answer(ctx, "test_nanowells", groups=groups, control="Untreated", metric="n", direction="higher", timepoint_h=10)
    pictures = [Image.open(io.BytesIO(base64.b64decode(b))) for b in [got["png"], *got["more_png"]]]
    shown = got["drawn"]["pictures"]
    assert [p["picture"] for p in shown] == [*range(1, len(pictures) + 1)]
    assert list(dict.fromkeys(x for p in shown for x in p["shows"])) == [
        "verdict", "exceedance test", "Higher Criticism", "upper-tail shape test", "pooled shape test", "caveats"]
    assert shown[0]["shows"] == ["verdict", "exceedance test"]
    # Five treatments' exceedance test is taller than a picture and goes on in the second.
    assert (shown[1]["shows"] == ["exceedance test"]) is (treatments == 5)
    assert {p.width for p in pictures} == {1100} and all(p.height <= 1101 for p in pictures)
    assert sum(p.height for p in pictures) == pytest.approx(heights[0] * 110, abs=2 * len(pictures))


def test_a_heading_is_never_cut_from_the_panels_it_heads(ctx, monkeypatch):
    from review.features.nanowell import _agent_rare as nr

    seen, real = [], nr._segments
    monkeypatch.setattr(nr, "_segments", lambda fig, height: seen.append(real(fig, height)) or seen[-1])
    rare(ctx, groups=GROUPS)
    names = [name for name, _top, _bottom in seen[0]]
    assert (names.count("pooled shape test"), names.count("exceedance test")) == (1, 2)
    assert all(end - top > 1.5 for name, top, end in seen[0] if name not in ("verdict", "caveats"))


def test_a_figure_of_no_values_is_refused_with_the_reason(qtbot, tmp_path):
    """Two timepoints are too few for a growth rate."""
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, _write_nanowell_dataset(tmp_path, counts={"A01": {k: COUNTS["A01"][k] for k in ("t_c", "t_d")}}))
    said = refused(draw, ctx, metric="growth_rate", timepoint_h=None, groups=[{"name": "a", "wells": ["A01"]}])
    assert "No nanowell has a value of Growth rate" in said and "Why: < 3 timepoints with cells (23)" in said


def test_a_control_that_is_no_group_is_refused(ctx):
    assert "Unknown control group 'untreated'" in refused(rare, ctx, control="untreated")
    assert "at least one treatment group" in refused(rare, ctx, groups=[GROUPS[1]])


def test_a_group_with_no_value_to_test_is_refused(ctx, monkeypatch):
    from review.features.nanowell import controller as nwc

    real = nwc.draw_view

    def blank(fig, view, metrics, data, **kw):
        metrics = metrics.copy()
        metrics.loc[metrics["well"].isin(WEAK), "n"] = float("nan")
        return real(fig, view, metrics, data, **kw)

    monkeypatch.setattr(nwc, "draw_view", blank)
    assert "No nanowell of Weak has a value to test" in refused(rare, ctx, groups=GROUPS)


@pytest.mark.parametrize("wrong", ["direction", "control", "groups", "metrics", "timepoint", "metric"])
def test_a_test_of_something_else_is_refused(ctx, monkeypatch, wrong):
    from review.features.nanowell import controller as nwc

    real = nwc.draw_view

    def other(fig, view, metrics, data, **kw):
        if wrong == "direction":
            kw["rare"] = {**kw["rare"], "direction": "lower"}
        if wrong == "control":
            kw["control"] = "Drug"
        if wrong == "groups":
            kw["groups"] = {**kw["groups"], "Drug": DRUG[:2]}
        if wrong == "metrics":
            metrics = metrics[metrics["nw_q"] != 5]
        if wrong == "timepoint":
            kw["timepoint"] = "t_a"
        if wrong == "metric":
            kw["metric"] = "count_fc"
        return real(fig, view, metrics, data, **kw)

    monkeypatch.setattr(nwc, "draw_view", other)
    assert "The app tested other" in refused(rare, ctx)


# ── strata (a T-cell plate's donors) ─────────────────────────────────────────
#: Named after the wells of this plate: two donors, each with its own untreated group.
BY_DONOR = {"D1 ctrl": (["A01", "A02"], "d1", "ctrl"), "D1 A": (["B01", "B02"], "d1", "a"),
            "D2 ctrl": (["A03", "A04"], "d2", "ctrl"), "D2 A": (["B03", "C01"], "d2", "a")}


def test_each_stratum_s_groups_are_tested_against_its_own_control(ctx):
    ctx.state.selection.variables = _variables(BY_DONOR)
    groups = [{"name": n, "wells": wells} for n, (wells, _d, _m) in BY_DONOR.items()]
    # Nothing is stratified until asked: a variable named Donor is not guessed.
    one = rare(ctx, groups=groups, control="D1 ctrl")
    assert {t["against"] for t in one["treatments"]} == {"D1 ctrl"} and len(one["treatments"]) == 3
    assert one["stratify_by"] == {"variable": None, "is": "Not stratified: every group is tested against the one control."}
    assert one == rare(ctx, groups=groups, control="D1 ctrl", stratify_by="none")
    got = rare(ctx, groups=groups, control="D1 ctrl", stratify_by="Donor")
    assert {t["name"]: (t["against"], t["stratum"]) for t in got["treatments"]} == {
        "D1 A": ("D1 ctrl", "Donor 1"), "D2 A": ("D2 ctrl", "Donor 2")}
    assert got["stratify_by"] == {"variable": "Donor", "is": "Each Donor's groups are tested against that Donor's own control."}
    assert "Unknown sample variable to stratify by 'Patient'" in refused(rare, ctx, groups=groups, control="D1 ctrl",
                                                                       stratify_by="Patient")


def test_a_variable_under_any_name_stratifies_as_donor_does(ctx):
    ctx.state.selection.variables = _variables(BY_DONOR, name="Patient")
    groups = [{"name": n, "wells": wells} for n, (wells, _d, _m) in BY_DONOR.items()]
    got = rare(ctx, groups=groups, control="D1 ctrl", stratify_by="Patient")
    assert {t["name"]: (t["against"], t["stratum"]) for t in got["treatments"]} == {
        "D1 A": ("D1 ctrl", "Patient 1"), "D2 A": ("D2 ctrl", "Patient 2")}


def test_a_group_the_strata_would_drop_is_refused_with_the_apps_reason(ctx):
    ctx.state.selection.variables = _variables(BY_DONOR, unassigned=("B01",))
    groups = [{"name": n, "wells": wells} for n, (wells, _d, _m) in BY_DONOR.items()]
    said = refused(rare, ctx, groups=groups, control="D1 ctrl", stratify_by="Donor")
    assert "D1 A: not tested" in said and 'stratify_by to "none"' in said


def test_with_no_variable_chosen_the_answer_says_it_is_not_stratified(ctx):
    assert rare(ctx)["stratify_by"]["is"].startswith("Not stratified")


# ── how many wells it takes ──────────────────────────────────────────────────
def _design(control: int, treated: list[int]) -> dict:
    from allwell_agent import METHODS_HERE

    return METHODS_HERE["nanowell_test_design"](None, read_params(
        METHODS["nanowell_test_design"], {"control_wells": control, "treatment_wells": treated}))


#: (control, treated wells) -> possible, possible on its own, lowest relabeling p
@pytest.mark.parametrize(("control", "treated", "want"), [
    (3, [2], (False, False, 1 / 10)), (4, [3], (True, True, 1 / 35)), (3, [3], (False, False, 1 / 20)),
    (5, [2], (True, True, 1 / 21)), (4, [3, 3, 3], (True, False, 1 / 35)), (9, [8], (True, True, 1 / 10000)),
    (2, [6], (False, False, None)), (6, [1], (False, False, None))])
def test_whether_a_verdict_can_be_reached_follows_from_the_wells(control, treated, want):
    first = _design(control, treated)["treatments"][0]
    lowest = first["lowest_possible_relabeling_p"]
    assert (first["possible"], first["possible_if_only_this_group_responds"]) == want[:2]
    assert lowest == pytest.approx(want[2]) if want[2] else lowest != lowest


def test_the_design_says_how_many_controls_would_do():
    assert [controls_needed([n], 0) for n in (1, 2, 3, 4)] == [None, 5, 4, 3]
    assert "4 control wells would be enough" in _design(3, [3])["treatments"][0]["says"]
    assert "more treated wells would" in _design(6, [1])["treatments"][0]["says"]
    assert "only if several of the 3" in _design(4, [3, 3, 3])["treatments"][0]["says"]
    assert "needs more wells" in _design(2, [6])["treatments"][0]["says"]


def test_the_design_agrees_with_the_verdict_of_the_strongest_effect(ctx):
    """The rule asked of the real test: every well count up to the plate's, with responders none of the control has."""
    for n_control in (3, 4):
        for n_treated in (2, 3):
            got = rare(ctx, groups=[{"name": "Drug", "wells": DRUG[:n_treated]},
                                    {"name": "Untreated", "wells": CONTROL[:n_control]}])["treatments"][0]
            assert (got["verdict"] == "rare responders detected") == reach(n_control, [n_treated])[0].possible


def test_a_design_of_nothing_is_refused():
    assert "at least one treatment group" in refused(_design, 3, [])
    assert "at least one well" in refused(_design, 0, [3])
    assert "at least one well" in refused(_design, 3, [2, 0])


# ── the rules' own function ──────────────────────────────────────────────────
def test_a_verdict_is_undecided_only_while_a_missing_value_could_change_it():
    import pandas as pd

    nan = float("nan")
    got = ss.combined(pd.DataFrame({"a": [1, 1, 0, nan, 1], "b": [1, nan, nan, 0, 0]}, index=[3, 5, 7, 9, 11]))
    assert got.fillna(-1).to_dict() == {3: 1, 5: -1, 7: 0, 9: 0, 11: 0}


def test_a_metric_is_taken_by_the_name_the_person_gave_the_population(ctx):
    from review.domain.qc_params import QCParams
    from review.domain.size_classes import SizeClassRule

    kept = ctx.state.qc.params
    ctx.state.qc.params = QCParams(size_classes=SizeClassRule.of(("DCs", 351, None), ("T cells", None, 350)))
    try:
        by_label, by_key = (draw(ctx, metric=m) for m in ("t cells COUNT fold change", "size_2_fc"))
        assert by_label == by_key and by_label["metric"] == "size_2_fc" and by_label["metric_is"].startswith("T cells count fold change")
        assert draw(ctx, metric="DCs count")["metric"] == "size_1"
        assert draw(ctx, metric="Cell count")["metric"] == "n"
        said = refused(draw, ctx, metric="T cell population")
        assert "size_2_fc (T cells count fold change)" in said and "size_1 (DCs count)" in said
    finally:
        ctx.state.qc.params = kept
