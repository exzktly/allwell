"""Every setting of the Statistics page, given to ``compare_groups``: the tests that need more than their groups, the values other
than a mean intensity, and what is refused. The references are scipy on numbers read off the CSVs, and the page's own report.
The pairwise tests are ``tests/test_agent_compare.py``."""

from __future__ import annotations

import copy
import dataclasses
import json
import math
import statistics

import pytest
import scipy.stats

from agent.protocol import CompareGroups, ListSettings, Refused, encode_result, read_params
from review.domain import sample_variables as sv
from review.features.agent import compare as C
from tests._minimal_shell import minimal_shell
from tests.fixtures.compare_dataset import CTRL, DRUG, MID
from tests.fixtures.rules_dataset import DONOR, build_rules_dataset, mean, open_rules_dataset, per_well

GROUPS = [{"name": "Ctrl", "wells": CTRL}, {"name": "Drug", "wells": DRUG}, {"name": "Mid", "wells": MID}]
DOSE = {"A03": "low", "A01": "high", "A02": "high", "B02": "low", "B01": "high", "C01": "low", "C04": "low", "C02": "high",
        "C03": "high"}
GFP = "gfp_mean_intensity"


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_rules_dataset(tmp_path_factory.mktemp("stats") / "plate")


@pytest.fixture
def ctx(qtbot, plate):
    ctx, _window = minimal_shell(qtbot)
    open_rules_dataset(ctx, plate)
    vset = ctx.state.selection.variables
    for name, of in (("Donor", DONOR), ("Dose", DOSE)):
        vset, variable = sv.new_variable(vset, name)
        for label in sorted(set(of.values())):
            vset = sv.add_value(vset, variable, label)
            value = next(v.id for v in vset.by_id(variable).values if v.label == label)
            vset = sv.assign(vset, variable, [w for w, at in of.items() if at == label], value)
    ctx.state.selection.variables = vset
    return ctx


def ask(ctx, groups=GROUPS, **asked) -> dict:
    params = {"groups": groups, "channel": "gfp", "timepoint_h": 24, "test": "t-test (Welch, unequal var)",
              "replicate_unit": "well", **asked}
    return json.loads(encode_result(1, ctx.features.query(
        "agent.compare_groups", ctx, read_params(CompareGroups, params))))["result"]


def refusal(ctx, **asked) -> Refused:
    before = _page(ctx)
    with pytest.raises(Refused) as caught:
        ask(ctx, **asked)
    assert _page(ctx) == before
    return caught.value


def _page(ctx) -> tuple:
    return copy.deepcopy(dataclasses.asdict(ctx.state.stats)), ctx.state.channel.active_metric


def well_means(plate, wells, value=GFP, **how) -> list[float]:
    return [mean(v) for v in per_well(plate, wells, value, **how).values()]


def label_of(kind: str, **more) -> str:
    from review.features.stats.controller import TESTS

    return next(t["label"] for t in TESTS if t["kind"] == kind and all(t.get(k, False) == v for k, v in more.items()))


# ── the tests that need more than their groups ───────────────────────────────
def test_dunnett_compares_each_group_with_the_control_that_was_named(ctx, plate):
    # What a person last picked, or looked at on another plot, decides nothing here.
    ctx.state.stats.control, ctx.state.channel.active_metric = "Ctrl", "max_intensity"
    before = _page(ctx)
    got = ask(ctx, test=label_of("dunnett"), settings={"control": "Drug"})
    ctrl, drug, mid = (well_means(plate, w) for w in (CTRL, DRUG, MID))
    want = scipy.stats.dunnett(ctrl, mid, control=drug)
    assert [(r["a"], r["b"]) for r in got["comparisons"]] == [("Ctrl", "Drug"), ("Mid", "Drug")] and got["control"] == "Drug"
    assert [r["statistic"] for r in got["comparisons"]] == pytest.approx(list(want.statistic))
    assert [r["p"] for r in got["comparisons"]] == pytest.approx(list(want.pvalue), abs=2e-3)
    assert got["adjustment"]["method"] == "Dunnett" and got["adjustment"]["p_values"] == 2
    assert [(s["name"], s["value"]) for s in got["settings_in_force"]] == [("control", "Drug")]
    assert _page(ctx) == before


@pytest.mark.parametrize("parametric", [True, False])
def test_a_paired_test_matches_wells_by_the_variable_and_not_by_their_order(ctx, plate, parametric):
    got = ask(ctx, groups=GROUPS[:2], test=label_of("paired", parametric=parametric), settings={"var_a": "Donor"})
    (row,) = got["comparisons"]
    by_donor = [{DONOR[w]: mean(v) for w, v in per_well(plate, wells, GFP).items()} for wells in (CTRL, DRUG)]
    both = sorted(set(by_donor[0]) & set(by_donor[1]))
    assert (both, row["pairs"], got["paired_by"], row["not_paired"]) == (["x", "y"], 2, "Donor", ["z"])
    if parametric:
        want = scipy.stats.ttest_rel(*([side[d] for d in both] for side in by_donor))
        assert (row["statistic"], row["p"]) == pytest.approx((want.statistic, want.pvalue))
    assert got["adjustment"]["applied"] is False and got["wells_without_a_value_of_it"] == []
    assert got["settings_in_force"][0]["reads"] == "Donor"


def test_wells_without_a_value_of_the_pairing_variable_are_named(ctx):
    got = ask(ctx, test=label_of("paired", parametric=True), settings={"var_a": "Donor"})
    assert got["wells_without_a_value_of_it"] == sorted(MID) and len(got["comparisons"]) == 3
    assert got["comparisons"][1]["p"] is None and got["comparisons"][1]["not_computed"]


@pytest.mark.parametrize("log", [False, True])
def test_the_two_way_anova_is_the_pages(ctx, log):
    from review.domain.batch_models import BarGroup
    from review.features.stats.controller import other_test, test_spec

    label = label_of("two_way", log=log)
    got = ask(ctx, groups=GROUPS[:2], test=label, settings={"var_a": "Dose", "var_b": "Donor"})
    ids = {v.name: v.id for v in ctx.state.selection.variables.variables}
    want = other_test(ctx, spec=test_spec(label), groups=[BarGroup(g["name"], solo_wells=g["wells"]) for g in GROUPS[:2]],
                      group_vals=[], control="", var_a=ids["Dose"], var_b=ids["Donor"], target_t=24.0, val_col=GFP,
                      threshold=-math.inf, statistic="mean_all", use_fov=False).two_way
    table = got["two_way"]
    assert table["factors"] == ["Dose", "Donor"] and got["comparisons"] == []
    assert [(t["term"], t["sum_of_squares"], t["p"]) for t in table["terms"]] == [(t.name, t.ss, t.p) for t in want.terms]
    assert table["scale"] == ("logarithm of the values" if log else "the values")
    assert table["the_interaction_tests"] == ("a ratio of ratios" if log else "a difference of differences")
    assert "note" not in table


def test_the_two_way_anova_on_fields_warns_and_names_what_is_left_out(ctx):
    got = ask(ctx, test=label_of("two_way", log=False), replicate_unit="field", settings={"var_a": "Dose", "var_b": "Donor"})
    assert "count fields, not wells" in got["two_way"]["note"] and got["two_way"]["wells_left_out"] == ["B03", *sorted(MID)]


def test_the_test_of_two_wells_cells(ctx, plate):
    ks = label_of("ks")
    groups = [{"name": "one", "wells": ["A01"]}, {"name": "two", "wells": ["C02"]}]
    a, b = (per_well(plate, [w], GFP)[w] for w in ("A01", "C02"))
    got = ask(ctx, groups=groups, test=ks)
    want = scipy.stats.ks_2samp(a, b)
    assert (got["comparisons"][0]["statistic"], got["comparisons"][0]["p"]) == pytest.approx((want.statistic, want.pvalue))
    assert [(g["n_cells"], g["median"]) for g in got["groups"]] == [(len(v), pytest.approx(statistics.median(v))) for v in (a, b)]
    assert C.CELLS_ARE_NOT_SAMPLES in got["notes"] and got["replicate_unit"] is None
    assert got["statistic_is"] == "the gfp of each counted cell"
    got = ask(ctx, groups=groups, test=ks, cells={"on_cutoffs": {"gfp": 55.0}})
    assert [g["n_cells"] for g in got["groups"]] == [sum(v > 55 for v in x) for x in (a, b)]
    assert got["statistic_is"] == "the gfp of each ON cell"
    assert "takes two groups of one well each, not 'Ctrl' of 3, 'Drug' of 3" in str(refusal(ctx, test=ks, groups=GROUPS[:2]))
    assert "statistic changes nothing" in str(refusal(ctx, test=ks, groups=groups, statistic="median"))
    assert "Group 'two' has no cell to compare" in str(refusal(ctx, test=ks, groups=groups, cells={"on_cutoffs": {"gfp": 85.0}}))


def test_a_test_that_cannot_be_run_says_why(ctx):
    from types import SimpleNamespace

    from review.features.agent import _other_tests

    # Two groups of two wells, each its own combination of the factors: nothing is left to judge them by.
    groups = [{"name": "one", "wells": ["A01", "A03"]}, {"name": "two", "wells": ["A02", "B02"]}]
    at = {"A01": ("high", "x"), "A03": ("low", "x"), "A02": ("high", "y"), "B02": ("low", "y")}
    vset = ctx.state.selection.variables
    for i, name in enumerate(("P", "Q")):
        vset, variable = sv.new_variable(vset, name)
        for label in sorted({v[i] for v in at.values()}):
            vset = sv.add_value(vset, variable, label)
            value = next(v.id for v in vset.by_id(variable).values if v.label == label)
            vset = sv.assign(vset, variable, [w for w, v in at.items() if v[i] == label], value)
    ctx.state.selection.variables = vset
    said = str(refusal(ctx, groups=groups, test=label_of("two_way", log=False), settings={"var_a": "P", "var_b": "Q"}))
    assert said.startswith("Two-way ANOVA: not run. ") and len(said) > 40
    with pytest.raises(Refused, match="Dunnett vs 'c': not run. No spread."):
        _other_tests._dunnett(SimpleNamespace(ok=False, control="c", undefined="No spread.", comparisons=[]))


def test_the_ratio_of_two_size_classes_has_no_statistic(ctx):
    ctx.state.channel.shape_features = ["shape_class_ratio::S::L"]
    assert str(refusal(ctx, channel="shape_class_ratio::S::L", statistic="mean_all")) == (
        "shape_class_ratio::S::L is one number for each well, so statistic changes nothing. Leave it out.")


def test_what_a_test_needs_has_to_be_given(ctx):
    said = refusal(ctx, test=label_of("dunnett"))
    assert str(said) == (f"{label_of('dunnett')} needs control in settings: it is the group the others are compared with. "
                         "Available: Ctrl, Drug, Mid.") and said.available == ["Ctrl", "Drug", "Mid"]
    said = refusal(ctx, test=label_of("two_way", log=False), settings={"var_a": "Dose"})
    assert "needs var_b in settings" in str(said) and said.available == ["Donor", "Dose"]
    said = refusal(ctx, test=label_of("two_way", log=False), settings={"var_a": "Dose", "var_b": "Dose"})
    assert "both factors are 'Dose'" in str(said)
    assert "which only" in str(refusal(ctx, settings={"control": "Drug"})), "a Welch test has no control"
    assert "control" in str(refusal(ctx, test=label_of("dunnett"), settings={"control": "Other"}))
    for name, field in (("statistic", "statistic"), ("timepoint", "timepoint_h"), ("test", "test"), ("channel", "channel")):
        assert field in str(refusal(ctx, settings={name: "x"}))
    ctx.state.selection.variables = type(ctx.state.selection.variables)()
    assert str(refusal(ctx, test=label_of("paired", parametric=True))).endswith(
        "needs a sample variable, and this dataset has none.")


# ── the values that can be tested ────────────────────────────────────────────
def test_another_property_of_the_channel(ctx, plate):
    ctx.state.channel.active_metric = "smfish_count"       # what a plot last showed is not what is tested
    got = ask(ctx, groups=GROUPS[:2], settings={"property": "Max Intensity"})
    assert [r["value"] for r in got["groups"][0]["replicates"]] == pytest.approx(well_means(plate, CTRL, "gfp_max_intensity"))
    assert (got["metric"], got["statistic_is"]) == ("max_intensity", "the mean gfp (Max Intensity) of each well's counted cells")
    plain = ask(ctx, groups=GROUPS[:2])
    assert plain["metric"] == "mean_intensity" and plain["settings_in_force"] == []
    assert ctx.state.channel.active_metric == "smfish_count"
    assert "property" in str(refusal(ctx, settings={"property": "Nope"}))


def test_every_counted_cell_beside_a_cutoff(ctx, plate):
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 60.0
    got = ask(ctx, groups=GROUPS[:2], statistic="mean_all")
    assert [r["value"] for r in got["groups"][0]["replicates"]] == pytest.approx(well_means(plate, CTRL))
    assert well_means(plate, CTRL) != pytest.approx(well_means(plate, CTRL, keep=lambda c: c[GFP] > 60))
    assert got["statistics_page_setting"] == "Mean (all cells)"


def test_the_spot_count_has_a_cutoff_of_its_own(ctx, plate):
    ctx.state.channel.smfish_channels = {"gfp"}
    count, how = "gfp_smfish_count", {"groups": GROUPS[:2], "settings": {"property": "smFISH Count"}}
    got = ask(ctx, **how, statistic="fraction_on", cells={"spot_cutoffs": {"gfp": 4}})
    want = [mean([v > 4 for v in vs]) for vs in per_well(plate, CTRL, count).values()]
    assert [r["value"] for r in got["groups"][0]["replicates"]] == pytest.approx(want)
    assert got["cutoff"]["on_above"] == 4 and want != [mean([v >= 4 for v in vs]) for vs in per_well(plate, CTRL, count).values()]
    assert ask(ctx, **how)["cutoff"]["is"] == ("This dataset has no cutoff of its own for gfp (smFISH Count), so none was applied: "
                                               "every counted cell is used."), "50 is where an intensity starts, not a count"
    said = str(refusal(ctx, **how, cells={"on_cutoffs": {"gfp": 4}}))
    assert said == ("on_cutoffs changes nothing in a test of gfp_smfish_count: spot_cutoffs says which of its cells are ON.")
    said = str(refusal(ctx, **how, statistic="fraction_on"))
    assert "Give one in cells as spot_cutoffs, or ask for another statistic." in said


def test_a_shape_is_tested_on_every_counted_cell(ctx, plate):
    ctx.state.channel.shape_features = ["shape_solidity"]
    # A channel's cutoff is no cutoff of a value made from it.
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 60.0
    got = ask(ctx, groups=GROUPS[:2], channel="shape_solidity")
    assert [r["value"] for r in got["groups"][0]["replicates"]] == pytest.approx(well_means(plate, CTRL, "shape_solidity"))
    assert got["cutoff"] == {"on_above": None, "is": "shape_solidity has no ON cutoff: every counted cell is used."}
    assert "Ask for another statistic" in str(refusal(ctx, channel="shape_solidity", statistic="fraction_on"))
    said = str(refusal(ctx, channel="shape_solidity", cells={"on_cutoffs": {"shape_solidity": 0.5}}))
    assert "on_cutoffs" in said


#: Peak brightness for each spot runs from about 10 to 400, so the page's 50 leaves cells of every well out. No spot, no ratio.
PER_SPOT = "ratio:per spot"
FIXED = ("The Statistics page tests a ratio on the cells where it is above 50, a fixed number and not a cutoff of either channel.")


def per_spot(cell) -> float:
    return cell["gfp_max_intensity"] / cell["gfp_smfish_count"]


@pytest.fixture
def ratio(ctx):
    from review.domain.ratio_models import RatioMetric

    ctx.state.channel.set_ratio_metrics([RatioMetric("per spot", "gfp", "max_intensity", "gfp", "smfish_count"),
                                         RatioMetric("small", "gfp", "mean_intensity", "dapi", "mean_intensity")])
    return PER_SPOT


@pytest.mark.parametrize("statistic, page_word", [("mean", "Mean (above threshold)"), ("median", "Median (above threshold)"),
                                                  ("fraction_on", "Fraction above threshold"), ("mean_all", "Mean (all cells)")])
@pytest.mark.parametrize("unit", ["well", "field"])
def test_a_ratio_is_tested_with_the_cutoff_the_page_tests_it_with(ctx, plate, ratio, statistic, page_word, unit):
    from review.domain.batch_models import BarGroup
    from review.features.stats import controller as page

    # Neither the channels' cutoffs nor the one Cell Gating has for the ratio is the page's.
    ctx.state.cell_gating.thresh_frac_on.update({"gfp": 60.0, "mcherry": 40.0, ratio: 90.0})
    # A01 has no cell above 50.
    groups = [{"name": "Ctrl", "wells": ["A03", "A02"]}, {"name": "Drug", "wells": ["B02", "B01"]}]
    got = ask(ctx, groups=groups, channel=ratio, statistic=statistic, replicate_unit=unit)
    # The page as a person sets it, asked for its samples the way its Run button asks.
    from review.features.agent._stats_page import channel_entries
    from review.features.scatter.controller import col_for_scatter_entry
    ctx.window._col_for_scatter_entry = lambda entry: col_for_scatter_entry(ctx, entry)     # the shell's window has no methods
    ctx.state.channel.label_to_channel_key = {name: key for key, name in channel_entries(ctx).items()}   # as the app's lists set it
    stats = ctx.state.feature_slice("stats")
    stats.channel, stats.statistic = channel_entries(ctx)[ratio], page_word
    assert page.stats_active_val_col(ctx) == ratio
    for group, said in zip(groups, got["groups"], strict=True):
        want = page.collect_group_values(ctx, BarGroup(group["name"], solo_wells=group["wells"]), 24.0,
                                         val_col=page.stats_active_val_col(ctx), threshold=page.stats_active_threshold(ctx),
                                         statistic=page.stats_active_statistic(ctx), use_fov=unit == "field")
        assert [r["value"] for r in said["replicates"]] == want and len(want) >= 2
        assert unit == "field" or all(0 < r["cells_on"] < r["cells"] for r in said["replicates"]), "it leaves out some of each"
    assert got["cutoff"]["on_above"] == 50.0


def test_a_ratios_cutoff_is_stated_and_is_by_hand_the_cells_above_it(ctx, plate, ratio):
    got = ask(ctx, groups=GROUPS[:2], channel=ratio)
    has = lambda c: c["gfp_smfish_count"] > 0  # noqa: E731
    want = well_means(plate, CTRL, per_spot, keep=lambda c: has(c) and per_spot(c) > 50)
    assert [r["value"] for r in got["groups"][0]["replicates"]] == pytest.approx(want)
    assert want != pytest.approx(well_means(plate, CTRL, per_spot, keep=has))
    assert got["cutoff"] == {"on_above": 50.0, "is": f"A cell is ON when its ratio:per spot is above 50. {FIXED}"}
    ctx.state.cell_gating.thresh_frac_on[ratio] = 90.0
    assert ask(ctx, groups=GROUPS[:2], channel=ratio)["cutoff"]["is"].endswith(
        f"{FIXED} The cutoff that Cell Gating has saved for this ratio, 90, is not used here.")


def test_a_ratio_whose_cells_are_all_below_the_pages_cutoff_says_what_to_ask_for(ctx, ratio):
    said = str(refusal(ctx, groups=GROUPS[:2], channel="ratio:small"))
    assert "'Ctrl' n = 0" in said and "none of its 10 counted cells at 24 h is ON" in said.replace("24h", "24 h")
    assert said.endswith(f"{FIXED} Ask for mean_all to use every counted cell.")
    assert ask(ctx, groups=GROUPS[:2], channel="ratio:small", statistic="mean_all")["groups"][0]["n"] == 3
    one = [{"name": "a", "wells": ["B03"]}, {"name": "b", "wells": ["A01", "A02"]}]
    assert "mean_all" not in str(refusal(ctx, groups=one, channel="ratio:small", statistic="mean_all"))
    assert "mean_all" not in str(refusal(ctx, groups=one)), "only a ratio is tested so"
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 60.0
    assert "mean_all" not in str(refusal(ctx, groups=one)), "nor a channel with a cutoff of its own"


def test_no_cutoff_can_be_given_for_a_ratio(ctx, ratio):
    said = str(refusal(ctx, groups=GROUPS[:2], channel=ratio, cells={"spot_cutoffs": {"gfp": 4}}))
    assert said.startswith(f"spot_cutoffs names gfp, and this request is of {ratio}: whether a cell is ON for gfp changes nothing in it.")
    said = str(refusal(ctx, groups=GROUPS[:2], channel=ratio, cells={"on_cutoffs": {ratio: 40}}))
    assert said.startswith(f"Unknown channel in on_cutoffs '{ratio}'.")
    assert refusal(ctx, channel="cy5").available[:3] == ["gfp", "mcherry", "dapi"]


# ── what is listed is what is taken ──────────────────────────────────────────
def listed(ctx, **asked) -> dict:
    return ctx.features.query("agent.list_settings", ctx, read_params(ListSettings, {"kind": "Statistics", **asked}))


def test_a_build_without_the_page_has_no_settings_of_it(ctx, monkeypatch):
    get = type(ctx.features).get
    monkeypatch.setattr(type(ctx.features), "get", lambda self, name: None if name == "Statistics" else get(self, name))
    with pytest.raises(Refused, match="has no Statistics page, so it has no settings of one"):
        listed(ctx)


def test_every_test_and_what_it_needs_is_listed(ctx):
    from review.features.stats.controller import TESTS

    ctx.state.stats.var_a = ctx.state.selection.variables.variables[0].id
    before = _page(ctx)
    got = listed(ctx)
    assert [t["test"] for t in got["tests"]] == [t["label"] for t in TESTS]
    needs = {t["test"]: t["needs_settings"] for t in got["tests"]}
    assert needs[label_of("dunnett")] == ["control"] and needs[label_of("two_way", log=False)] == ["var_a", "var_b"]
    assert got["channel"] == "gfp" and got["set_by_a_field"]["timepoint"] == "timepoint_h"
    (group,) = got["groups"]
    rows = {r["name"]: r for r in listed(ctx, group=group["group"], settings={"test": label_of("paired", parametric=True)})["settings"]}
    assert rows["var_a"]["choices"] and "not_now" not in rows["var_a"] and "which only" in rows["control"]["not_now"]
    with pytest.raises(Refused, match="Unknown test 'Guess'"):
        listed(ctx, settings={"test": "Guess"})
    tried = listed(ctx, group=group["group"], settings={"test": label_of("paired", parametric=True), "var_a": "Dose"})
    assert tried["settings_in_force"][0]["reads"] == "Dose" and next(r for r in tried["settings"] if r["name"] == "var_a")["value"]
    assert rows["var_a"]["value"] is None, "a person's pick on the page is not said to be in force"
    assert _page(ctx) == before
