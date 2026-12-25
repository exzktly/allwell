"""``agent.plate_briefing``, ``agent.explain_value`` and the arithmetic behind them, on plates with one known fault each."""

from __future__ import annotations

import base64
import io
import json
import statistics

import pandas as pd
import pytest
from PIL import Image

from agent import briefings
from agent import protocol as P
from review.features.agent import _replicates as R
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.compare_dataset import by_hand
from tests.fixtures.field_image_dataset import build_field_image_dataset
from tests.test_agent_field_image import opened

GROUPS = {"Drug 1": ["B02", "B03", "B04"], "Drug 2": ["C02", "C03", "C04"], "Vehicle": ["D02", "D03", "D04"]}
#: Drug 2's wells lie far from the rest of the plate, and C03 far from its own two mates.
LEVEL = {"B02": 100.0, "B03": 104.0, "B04": 98.0, "C02": 300.0, "C03": 900.0, "C04": 310.0, "D02": 50.0, "D03": 52.0, "D04": 49.0}
SELECTIONS = [{"name": name, "wells": wells} for name, wells in GROUPS.items()]


@pytest.fixture(autouse=True)
def own_folder(tmp_path_factory, monkeypatch):
    """The agent's folder is one for the whole test session, and these tests count what is in it."""
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path_factory.mktemp("state")))


def write_plate(folder, level=LEVEL, cells=20, few=None, info=None):
    """A table for each well: two fields of *cells* cells round its level. *few* is ``{well: (field, cells)}`` made 20 times brighter."""
    folder.mkdir(parents=True, exist_ok=True)
    for well, middle in level.items():
        rows = []
        for hours in (0.0, 24.0):
            for fov in ("1", "2"):
                for cell in range(1, cells + 1):
                    value = middle * (0.9 + 0.2 * (cell - 1) / (cells - 1))
                    if few and well in few and few[well][0] == fov and cell <= few[well][1]:
                        value *= 20
                    rows.append({"well": well, "fov": fov, "timepoint": f"{hours:g}h", "timepoint_hours": hours, "channel": "dapi", "nucleus_id": cell,
                                 "area_px": 200.0, "gfp_mean_intensity": value, "dapi_mean_intensity": 300.0})
        pd.DataFrame(rows).to_csv(folder / f"mini_{well}.csv", index=False)
    (folder / "pipeline_info.json").write_text(json.dumps({
        "schema": "mini", "separator": "_", "fluor_tokens": ["gfp"], "nuclear_token": "dapi", "available_timepoints": ["0h", "24h"],
        "fov_index": -1, "tp_index": 2, **(info or {})}))
    return folder


def shell(qtbot, folder, selections=SELECTIONS):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, folder)
    for well, table in list(ctx.state.dataset.well_paths.items()):
        ctx.state.repo.open_well(well, table, load_rows=True)
    ctx.state.selection.selections = [dict(s) for s in selections]
    return ctx


def ask(ctx, method, **asked) -> dict:
    from review.features.registry import build_feature_registry

    registry = ctx.features if ctx is not None else build_feature_registry()
    return json.loads(P.encode_result(1, registry.query(f"agent.{method}", ctx, P.read_params(P.METHODS[method], asked))))["result"]


def odd_in(briefing: dict, channel="gfp") -> list[dict]:
    return [f for f in briefing["look_first"] if "fold" in f and f["channel"] == channel]


# ── the arithmetic ───────────────────────────────────────────────────────────
def test_a_well_is_held_against_its_mates_and_only_the_farthest_is_odd():
    (one,), why = R.odd_wells({n: {w: LEVEL[w] for w in wells} for n, wells in GROUPS.items()})
    assert (one.well, one.group, why) == ("C03", "Drug 2", "")
    assert one.others == pytest.approx((300 * 310) ** 0.5) and one.fold == pytest.approx(900 / (300 * 310) ** 0.5)
    low = {"a": {"A01": 100.0, "A02": 110.0, "A03": 10.0}, "b": {"B01": 50.0, "B02": 51.0, "B03": 52.0}, "c": {"C01": 7.0, "C02": 7.1, "C03": 7.2}}
    assert [o.well for o in R.odd_wells(low)[0]] == ["A03"], "a low one, though its mate is farther in plain differences"


@pytest.mark.parametrize("groups, says", [
    ({"a": {"A01": 1.0, "A02": 9.0}}, "no group has 3"),
    ({"a": {"A01": 1.0, "A02": 9.0, "A03": None}}, "no group has 3"),
    ({"a": {"A01": 1.0, "A02": 9.0, "A03": 90.0}}, "only 3 wells have replicates"),
    ({"a": {f"A{k:02d}": 5.0 for k in range(1, 10)}}, "exactly the same"),
    ({"a": {f"A{k:02d}": float(k - 1) for k in range(1, 10)}}, "zero or less"),
])
def test_what_cannot_be_judged_says_why(groups, says):
    odd, why = R.odd_wells(groups)
    assert odd == [] and says in why


def test_a_tight_plate_calls_no_small_difference_odd():
    tight = {f"g{k}": {f"B{3 * k + j:02d}": 100.0 + j * 0.01 for j in range(1, 4)} for k in range(3)}
    tight["g0"]["B01"] = 110.0
    assert R.odd_wells(tight) == ([], "")


def test_an_edge_effect_is_told_within_groups_only():
    outer = {f"g{r}": {f"{r}01": 2.0 * k, f"{r}02": 1.0 * k, f"{r}03": 1.0 * k} for k, r in enumerate("BCD", 1)}
    edge, why = R.edge_effect(outer)
    assert (edge.fold, edge.groups, edge.agree, why) == (pytest.approx(2.0), 3, 3, "")
    outer["gB"]["B01"] = 0.5
    assert R.edge_effect(outer)[0].agree == 2
    edge, why = R.edge_effect({"rim": {"A01": 9.0, "A02": 9.0}, "middle": {"B02": 1.0, "B03": 1.0}, "both": {"B01": 2.0, "B04": 1.0}})
    assert edge is None and "cannot be told from the treatments" in why
    assert [R.is_outer(w) for w in ("A05", "H05", "D01", "D12", "B02", "G11")] == [True] * 4 + [False] * 2


# ── the briefing ─────────────────────────────────────────────────────────────
def test_the_odd_replicate_is_named_and_a_strong_treatment_is_not(qtbot, tmp_path):
    got = ask(shell(qtbot, write_plate(tmp_path / "plate")), "plate_briefing")
    (one,) = odd_in(got)
    assert (one["wells"], one["group"], one["look_with"], one["how_much"]) == (["C03"], "Drug 2", "explain_value", "look at")
    assert one["fold"] == pytest.approx(900 / (300 * 310) ** 0.5, abs=1e-3) and "at 2 of 2 timepoints" in one["what"] and "at 0 h)" in one["what"]
    assert got["from"] == "the open dataset" and got["dataset"]["complete"] is None
    assert any("completeness" in said for said in got["could_not_be_judged"]), "an unknown is said, not passed over"
    assert any("Edge effects" in said for said in got["could_not_be_judged"])
    rows = {r["name"]: r for r in got["groups"]["rows"]}
    assert rows["Vehicle"]["looks_like_a_control"] and not rows["Drug 1"]["looks_like_a_control"]
    assert rows["Vehicle"]["values"]["gfp"]["mean"] == pytest.approx(statistics.fmean([50, 52, 49]))
    assert rows["Vehicle"]["values"]["cells"] == {"n_wells": 3, "mean": 40.0, "cv": 0.0}
    assert "no well may be left out because it is odd" in got["note"]


def test_without_groups_it_says_that_a_treatment_looks_odd_too(qtbot, tmp_path):
    got = ask(shell(qtbot, write_plate(tmp_path / "plate"), []), "plate_briefing")
    assert "A treatment that works looks just as odd" in got["how_it_was_judged"]["compared_with"]
    assert all(f["how_much"] == "know about" for f in odd_in(got))
    assert any("No replicate groups are saved" in f["what"] for f in got["look_first"])


def test_an_incomplete_plate_and_filtered_cells_come_first_and_are_counted(qtbot, tmp_path):
    wells = {w: {"health": "complete"} for w in LEVEL} | {"D04": {"health": "partial", "expected": 4, "measured": 2}}
    folder = write_plate(tmp_path / "plate", info={"run_check": {"totals": {"complete": 8, "partial": 1}, "wells": wells}})
    table = pd.read_csv(folder / "mini_B02.csv").assign(Included=0)
    table.to_csv(folder / "mini_B02.csv", index=False)
    got = ask(shell(qtbot, folder), "plate_briefing")
    assert got["look_first"][0]["how_much"] == "deal with first" and "not measured completely" in got["look_first"][0]["what"]
    assert [f["how_much"] for f in got["look_first"]] == sorted((f["how_much"] for f in got["look_first"]), key=(
        "deal with first", "look at", "know about").index)
    (left,) = [f for f in got["look_first"] if "share_left_out" in f]
    assert left["share_left_out"] == pytest.approx(80 / 720, abs=1e-4)


def test_a_kept_briefing_is_given_without_opening_until_the_results_change(qtbot, tmp_path):
    folder = write_plate(tmp_path / "plate")
    with pytest.raises(P.Refused, match="not been briefed on this computer"):
        ask(None, "plate_briefing", path=str(folder))
    with pytest.raises(P.Refused, match="No dataset is open"):
        ask(None, "plate_briefing")
    made = ask(shell(qtbot, folder), "plate_briefing")
    kept = ask(None, "plate_briefing", path=str(folder))
    assert kept["from"].startswith("a kept briefing")
    assert {k: v for k, v in kept.items() if k != "from"} == {k: v for k, v in made.items() if k != "from"}
    (folder / "persistence.json").write_text("{}")
    with pytest.raises(P.Refused, match="changed since it was last briefed"):
        ask(None, "plate_briefing", path=str(folder))


def test_the_path_of_the_open_dataset_briefs_it_and_another_s_does_not(qtbot, tmp_path):
    ctx = shell(qtbot, write_plate(tmp_path / "plate"))
    assert ask(ctx, "plate_briefing", path=str(tmp_path / "plate"))["from"] == "the open dataset"
    write_plate(tmp_path / "other")
    with pytest.raises(P.Refused, match="not been briefed"):
        ask(ctx, "plate_briefing", path=str(tmp_path / "other"))


def test_a_damaged_kept_briefing_is_none_and_old_ones_are_cleared(tmp_path, monkeypatch):
    folder = write_plate(tmp_path / "plate")
    briefings.keep(folder, briefings.state_of(folder), {"a": 1})
    assert briefings.kept(folder) == ({"a": 1}, False)
    next(briefings._folder().glob("*.json")).write_text("{")
    assert briefings.kept(folder) == (None, True)
    monkeypatch.setattr(briefings, "MOST_KEPT", 2)
    for name in ("one", "two", "three"):
        briefings.keep(write_plate(tmp_path / name, {"A01": 1.0}), [], {})
    assert len(list(briefings._folder().glob("*.json"))) == 2


# ── one value ────────────────────────────────────────────────────────────────
def test_the_value_is_the_statistics_page_s_and_is_held_against_its_group(qtbot, tmp_path):
    folder = write_plate(tmp_path / "plate")
    ctx = shell(qtbot, folder)
    told = ask(ctx, "explain_value", well="C03", channel="gfp", timepoint_h=24.0, picture=False)
    assert set(told) == {"drawn"}
    got = told["drawn"]
    assert got["value"] == pytest.approx(by_hand(folder, ["C03"])[("C03", None)])
    assert set(got["compared_with"]["values"]) == {"C02", "C04"} and "'Drug 2'" in got["compared_with"]["are"]
    assert got["compared_with"]["times_the_median"] == pytest.approx(900 / 305) and got["its_place"] == "1 of 3, highest first"
    named = ask(ctx, "explain_value", well="C03", channel="gfp", timepoint_h=24.0, compare_with=["B02", "D02"], picture=False)["drawn"]
    assert set(named["compared_with"]["values"]) == {"B02", "D02"}


def test_one_field_and_a_few_cells_that_make_a_value_are_seen(qtbot, tmp_path):
    folder = write_plate(tmp_path / "plate", {**LEVEL, "C03": 305.0}, few={"C03": ("2", 2)})
    got = ask(shell(qtbot, folder), "explain_value", well="C03", channel="gfp", timepoint_h=24.0, picture=False)["drawn"]
    assert got["compared_with"]["times_the_median"] > 1.5
    without = {r["field"]: r["mean_of_the_well_without_it"] for r in got["by_field"]["fields"]}
    assert without["2"] == pytest.approx(305.0) and without["1"] > 400
    few = got["a_few_cells"]
    assert few["brightest_cells"] == 2 and few["mean_without_them"] < 1.05 * 305 < few["mean_of_all_cells"]
    assert few["hold_this_share_of_the_summed_value"] > 0.4
    assert got["cells"]["this_well"]["value_median"] == pytest.approx(got["cells"]["others_median_well"]["value_median"], rel=0.05)


def test_what_cannot_be_explained_is_refused(qtbot, tmp_path):
    ctx = shell(qtbot, write_plate(tmp_path / "plate"))
    for asked, says in (({"well": "H12"}, "H12"), ({"channel": "cy5"}, "cy5"), ({"timepoint_h": 7.0}, "7"),
                        ({"compare_with": ["C03"]}, "the well to explain"), ({"compare_with": ["H12"]}, "H12")):
        with pytest.raises(P.Refused, match=says):
            ask(ctx, "explain_value", **{"well": "C03", "channel": "gfp", "timepoint_h": 24.0, "picture": False, **asked})


def test_no_images_leaves_the_numbers_and_says_so(qtbot, tmp_path):
    told = ask(shell(qtbot, write_plate(tmp_path / "plate")), "explain_value", well="C03", channel="gfp", timepoint_h=24.0)
    assert "png" not in told and any(n.startswith("There is no picture:") for n in told["drawn"]["notes"])


def test_the_picture_has_the_extreme_cells_the_typical_and_another_well_s_at_one_brightness(qtbot, tmp_path):
    build_field_image_dataset(tmp_path / "plate")
    ctx = opened(qtbot, tmp_path / "plate")
    told = ask(ctx, "explain_value", well="B02", channel="gfp", timepoint_h=48.0)
    Image.open(io.BytesIO(base64.b64decode(told["png"]))).verify()
    shown = told["drawn"]["picture"]
    cells = shown["cells"]
    assert shown["windows"]["gfp"]["low"] == 0.0 and shown["windows"]["gfp"]["set_by"] == "the request"
    values = [next(iter(c["values"].values())) for c in cells if c["well"] == "B02"]
    assert values[0] == max(values)
    assert cells[0]["well"] == "B02" and {c["well"] for c in cells} == {"B02", "A01"}
    assert shown["which_cells"][0]["are"].endswith("cells of B02") and "one of the others" in shown["which_cells"][-1]["are"]
    assert [w["cells"].split(" to ")[0] for w in shown["which_cells"]][0] == "1"


# ── what each part says, in words ────────────────────────────────────────────
def _triage(rows, not_listed=None):
    def row(kind, severity, well, decision="open"):
        return {"finding": f"{kind}|{well}|||", "severity": severity, "well": well or None, "problem": f"{kind} of {well}", "decision": decision}
    return {"rows": [row(*r) for r in rows], "not_listed": not_listed or {}}


def _with_triage(monkeypatch, ctx, answer) -> None:
    was = type(ctx.features).query

    def query(self, name, *args, **how):
        return answer if name == "agent.qc_triage" else was(self, name, *args, **how)

    monkeypatch.setattr(type(ctx.features), "query", query)


def test_open_triage_findings_are_told_by_kind_with_their_wells(qtbot, tmp_path, monkeypatch):
    ctx = shell(qtbot, write_plate(tmp_path / "plate"))
    many = [("field_quality", "warning", f"{r}{c:02d}") for r in "BC" for c in range(1, 9)]
    _with_triage(monkeypatch, ctx, _triage([*many, ("failed_group", "error", "D03"), ("failed_group", "error", "B02"),
                                            ("failed_group", "error", "B04", "accepted"), ("record", "warning", "")], {"B02": 3}))
    got = ask(ctx, "plate_briefing")
    told = {f["what"].split(":")[0]: f for f in got["look_first"] if f["look_with"] == "qc_triage"}
    assert set(told) == {"failed group", "field quality"}
    assert got["look_first"][0] == {"how_much": "deal with first", "what": "failed group: failed_group of D03", "wells": ["B02", "D03"], "findings": 2,
                                    "look_with": "qc_triage"}
    blurred = told["field quality"]
    assert (blurred["how_much"], len(blurred["wells"]), blurred["more_wells"], blurred["findings"]) == ("look at", 12, 4, 16)
    assert any("more findings than it lists" in said for said in got["could_not_be_judged"])


def test_a_build_without_triage_says_so(qtbot, tmp_path, monkeypatch):
    ctx = shell(qtbot, write_plate(tmp_path / "plate"))
    _with_triage(monkeypatch, ctx, None)
    assert any("no QC Triage page" in said for said in ask(ctx, "plate_briefing")["could_not_be_judged"])
    _with_triage(monkeypatch, ctx, _triage([]))
    assert not any("QC Triage" in said for said in ask(ctx, "plate_briefing")["could_not_be_judged"])


def test_an_edge_effect_is_told_with_its_size_and_for_what(qtbot, tmp_path):
    level = {f"{r}{c:02d}": 100.0 * k * (1.6 if c == 1 else 1 + c / 1000) for k, r in enumerate("BCD", 1) for c in (1, 2, 3, 4)}
    groups = [{"name": r, "wells": [w for w in level if w[0] == r]} for r in "BCD"]
    (edge,) = [f for f in ask(shell(qtbot, write_plate(tmp_path / "plate", level), groups), "plate_briefing")["look_first"] if "Edge" in f["what"]]
    assert (edge["channel"], edge["how_much"]) == ("gfp", "look at")
    assert "the mean gfp of outer wells is 1.6 times" in edge["what"] and "in 3 of 3 groups" in edge["what"]


def test_what_the_groups_lack_is_told_and_what_could_not_be_judged_of_them(qtbot, tmp_path):
    folder = write_plate(tmp_path / "plate")
    few = ask(shell(qtbot, folder, [{"name": "Drug", "wells": ["B02", "B03"]}, {"name": "Other", "wells": ["C02", "C03", "C04"]}]), "plate_briefing")
    said = [f["what"] for f in few["look_first"]]
    assert "1 group(s) have fewer than 3 wells, which is little to test a difference with: Drug." in said
    assert "No group is named like a control. Ask which one is." in said
    assert any(s.startswith("Whether a well's mean gfp is odd: only 3 wells") for s in few["could_not_be_judged"])
    assert any(s.startswith("Whether a well's number of cells is odd") for s in few["could_not_be_judged"])
    whole = ask(shell(qtbot, folder), "plate_briefing")
    said = " ".join(f["what"] for f in whole["look_first"])
    assert "fewer than 3 wells" not in said and "named like a control" not in said
    assert not any("mean gfp is odd" in s for s in whole["could_not_be_judged"])
    assert [r["values"]["gfp"]["mean"] for r in whole["groups"]["rows"]] == pytest.approx([302 / 3, 1510 / 3, 151 / 3])
    assert whole["groups"]["timepoint_h"] == 24.0


def test_no_more_odd_wells_are_listed_than_the_most_and_the_rest_are_counted(qtbot, tmp_path, monkeypatch):
    from review.features.agent import plate_briefing as B

    monkeypatch.setattr(B, "MOST_ROWS", 1)
    level = {**LEVEL, "B04": 500.0, "E02": 10.0, "E03": 10.1, "E04": 10.2, "F02": 7.0, "F03": 7.1, "F04": 7.05}
    groups = [*SELECTIONS, {"name": "E", "wells": ["E02", "E03", "E04"]}, {"name": "F", "wells": ["F02", "F03", "F04"]}]
    got = ask(shell(qtbot, write_plate(tmp_path / "plate", level), groups), "plate_briefing")
    assert [f["wells"] for f in odd_in(got)] == [["B04"]]
    assert "1 more wells have an odd mean gfp; only the 1 most often odd are listed." in got["could_not_be_judged"]


def test_the_timepoints_compared_are_spread_over_the_run():
    from review.features.agent.plate_briefing import _spread_out

    assert _spread_out([0.0, 6.0]) == [0.0, 6.0]
    assert _spread_out([float(h) for h in range(41)]) == [0.0, 8.0, 16.0, 24.0, 32.0, 40.0]


def test_a_value_that_is_not_there_is_refused_with_the_reason(qtbot, tmp_path):
    folder = write_plate(tmp_path / "plate")
    for well, hours in (("B02", 24.0), ("B03", 0.0)):
        table = pd.read_csv(folder / f"mini_{well}.csv")
        table[table.timepoint_hours != hours].to_csv(folder / f"mini_{well}.csv", index=False)
    ctx = shell(qtbot, folder)
    asked = {"channel": "gfp", "picture": False}
    with pytest.raises(P.Refused, match="B02 has no value to explain: no cell was measured"):
        ask(ctx, "explain_value", well="B02", timepoint_h=24.0, **asked)
    with pytest.raises(P.Refused, match="None of the wells it would be compared with has a value"):
        ask(ctx, "explain_value", well="B02", timepoint_h=0.0, compare_with=["B03"], **asked)
    alone = shell(qtbot, write_plate(tmp_path / "one", {"A01": 1.0}), [])
    with pytest.raises(P.Refused, match="the only well"):
        ask(alone, "explain_value", well="A01", timepoint_h=0.0, **asked)


def test_the_known_problems_of_the_well_are_beside_its_value(qtbot, tmp_path, monkeypatch):
    ctx = shell(qtbot, write_plate(tmp_path / "plate"))
    held = _triage([("field_quality", "warning", "C03")])
    held["rows"][0] |= {"field": "2", "timepoint": "24h"}
    _with_triage(monkeypatch, ctx, held)
    got = ask(ctx, "explain_value", well="C03", channel="gfp", timepoint_h=24.0, picture=False)["drawn"]["known_problems"]
    assert got == {"qc_triage": [{"finding": "field_quality|C03|||", "field": "2", "timepoint": "24h", "problem": "field_quality of C03", "decision": "open"}]}


def test_a_briefing_that_cannot_be_kept_is_given_all_the_same(qtbot, tmp_path, monkeypatch):
    def full(*_a, **_k):
        raise OSError("no space")

    monkeypatch.setattr(briefings, "write_json_atomic", full)
    folder = write_plate(tmp_path / "plate")
    assert ask(shell(qtbot, folder), "plate_briefing")["dataset"]["wells"] == 9
    assert briefings.kept(folder) == (None, False)


def test_the_groups_are_told_as_they_are_at_the_last_timepoint(qtbot, tmp_path):
    folder = write_plate(tmp_path / "plate")
    for table in folder.glob("mini_*.csv"):
        rows = pd.read_csv(table)
        rows.loc[rows.timepoint_hours == 0, "gfp_mean_intensity"] *= 10
        rows.to_csv(table, index=False)
    got = ask(shell(qtbot, folder), "plate_briefing")["groups"]
    assert got["timepoint_h"] == 24.0
    assert next(r for r in got["rows"] if r["name"] == "Vehicle")["values"]["gfp"]["mean"] == pytest.approx(151 / 3)
