"""What ``agent.compare_groups`` answers and refuses (``review/features/agent/compare.py``).

Three independent references: values worked out from the CSVs here (``by_hand``) and handed to scipy, the Statistics page's own
*Run test* button, and the sentences a refusal must carry. The real worker process is ``tests/test_agent_compare_app.py``.
"""

from __future__ import annotations

import dataclasses
import json
import statistics
from types import SimpleNamespace

import pytest
import scipy.stats

from agent.protocol import CompareGroups, Refused, encode_result, read_params
from review.features.agent import compare as C
from tests._minimal_shell import build_page, load_dataset, minimal_shell
from tests.fixtures.compare_dataset import CTRL, DRUG, MID, build_compare_dataset
from tests.fixtures.compare_dataset import by_hand as in_the_files

WELCH, STUDENT = "t-test (Welch, unequal var)", "t-test (Student, pooled var)"
GROUPS = [{"name": "Ctrl", "wells": CTRL}, {"name": "Drug", "wells": DRUG}, {"name": "Mid", "wells": MID}]
TWO = GROUPS[:2]


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_compare_dataset(tmp_path_factory.mktemp("compare") / "plate")


@pytest.fixture
def ctx(qtbot, plate):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, plate)
    return ctx


def ask(ctx, groups=TWO, **asked) -> dict:
    """Through the registry and the wire format, so a value with no JSON form fails here."""
    params = {"groups": groups, "channel": "gfp", "timepoint_h": 24, "test": WELCH, "replicate_unit": "well", **asked}
    return json.loads(encode_result(1, ctx.features.query(
        "agent.compare_groups", ctx, read_params(CompareGroups, params))))["result"]


def refusal(ctx, **asked) -> Refused:
    with pytest.raises(Refused) as caught:
        ask(ctx, **asked)
    return caught.value


def values(group: dict) -> dict:
    return {(r["well"], r.get("field")): r["value"] for r in group["replicates"]}


def by_hand(folder, wells, *, above=50.0, **how) -> dict:
    """The files' own values, of the cells above 50 unless a test says otherwise: where the page starts every readout channel."""
    return in_the_files(folder, wells, above=above, **how)


# ── the numbers, against the CSVs and scipy ──────────────────────────────────
@pytest.mark.parametrize("unit", ["well", "field"])
@pytest.mark.parametrize(("test", "equal_var"), [(WELCH, False), (STUDENT, True)])
def test_the_answer_is_scipys_on_the_values_in_the_files(ctx, plate, unit, test, equal_var):
    got = ask(ctx, test=test, replicate_unit=unit)
    ctrl, drug = (by_hand(plate, wells, unit=unit) for wells in (CTRL, DRUG))
    assert [g["n"] for g in got["groups"]] == ([3, 2] if unit == "well" else [5, 4])
    for group, hand in zip(got["groups"], (ctrl, drug), strict=True):
        assert values(group) == pytest.approx(hand)
        assert group["mean"] == pytest.approx(statistics.mean(hand.values()))
        assert group["spread"] == pytest.approx(statistics.stdev(hand.values()))
    assert got["spread"] == "SD of the replicate values"
    want = scipy.stats.ttest_ind(list(ctrl.values()), list(drug.values()), equal_var=equal_var)
    (row,) = got["comparisons"]
    assert (row["a"], row["b"], row["statistic_name"]) == ("Ctrl", "Drug", "t")
    assert (row["statistic"], row["p"]) == pytest.approx((want.statistic, want.pvalue))
    diff = row["difference_of_means"]
    assert diff["value"] == pytest.approx(statistics.mean(ctrl.values()) - statistics.mean(drug.values()))
    ci = want.confidence_interval()
    if not equal_var:
        assert (diff["low"], diff["high"]) == pytest.approx((ci.low, ci.high))
    assert (diff["is"], diff["interval"]) == ("a minus b", "95% Welch's t interval")
    assert row["direction"] == "the mean of Drug is higher than that of Ctrl"


def test_the_unit_and_the_test_change_the_p_value(ctx):
    ps = {ask(ctx, replicate_unit=unit, test=test)["comparisons"][0]["p"] for unit in ("well", "field") for test in (WELCH, STUDENT)}
    assert len(ps) == 4, "the fixture must tell these apart, or the test above cannot"


def test_the_rank_test_is_scipys_exact_one(ctx, plate):
    got = ask(ctx, groups=[GROUPS[0], GROUPS[2]], test="Mann-Whitney U")["comparisons"][0]
    want = scipy.stats.mannwhitneyu(*(list(by_hand(plate, w).values()) for w in (CTRL, MID)), method="exact")
    assert (got["statistic_name"], got["statistic"], got["p"]) == ("U", want.statistic, pytest.approx(want.pvalue))


def test_wells_and_fields_that_gave_nothing_are_named_with_the_reason(ctx):
    ctrl, drug = ask(ctx)["groups"]
    assert (ctrl["wells"], ctrl["without_a_value"]) == (CTRL, [])
    assert (drug["wells"], drug["without_a_value"]) == (DRUG, [{"well": "B03", "why": "no cell was measured at 24 h"}])
    ctrl, drug = ask(ctx, replicate_unit="field")["groups"]
    assert ctrl["without_a_value"] == [{"well": "A02", "field": "2", "why": "no cell was measured at 24 h"}]
    assert [(r["well"], r["field"]) for r in drug["without_a_value"]] == [("B03", "1"), ("B03", "2")]
    assert [r["cells"] for r in ctrl["replicates"]] == [9, 4, 9, 4, 9]


def test_what_was_done_is_stated(ctx):
    got = ask(ctx, channel="mcherry", timepoint_h=48.001, test=STUDENT, replicate_unit="field", statistic="median")
    said = {k: got[k] for k in ("test", "statistic", "channel", "metric", "timepoint_h", "replicate_unit")}
    assert said == {"test": STUDENT, "statistic": "median", "channel": "mcherry", "metric": "mean_intensity",
                    "timepoint_h": 48.0, "replicate_unit": "field"}, "48.001 h is the plate's 48 h, which is what is stated"


# ── cutoffs and gates ────────────────────────────────────────────────────────
@pytest.mark.parametrize("built", [True, False])
def test_a_dataset_with_no_cutoff_is_tested_at_the_one_the_page_starts_at(ctx, plate, built):
    """The state holds the app's starting 50 once Cell Gating is built, which is what the load does."""
    if built:
        ctx.state.cell_gating.thresh_frac_on.update(gfp=50.0, dapi=0.0)
    got = ask(ctx)
    assert values(got["groups"][0]) == pytest.approx(by_hand(plate, CTRL)) != pytest.approx(by_hand(plate, CTRL, above=None))
    assert got["cutoff"] == {"on_above": 50.0, "is": (
        "A cell is ON when its gfp is above 50. This dataset has no ON cutoff saved for gfp, so the one All-Well starts it at, 50, "
        "is in force.")}
    assert (got["statistic_is"], got["statistics_page_setting"]) == ("the mean gfp of each well's ON cells", "Mean (above threshold)")
    on = by_hand(plate, CTRL, reduce=len)
    assert {(r["well"], None): r["cells_on"] for r in got["groups"][0]["replicates"]} == on
    assert all(on[r["well"], None] < r["cells"] for r in got["groups"][0]["replicates"][1:]), "50 leaves some of them out"
    medians = ask(ctx, statistic="median")
    assert values(medians["groups"][0]) == pytest.approx(by_hand(plate, CTRL, reduce=statistics.median))
    share = ask(ctx, statistic="fraction_on")
    assert values(share["groups"][0]) == pytest.approx(
        by_hand(plate, CTRL, above=None, reduce=lambda cells: sum(v > 50.0 for v in cells) / len(cells)))
    every = ask(ctx, statistic="mean_all")
    assert values(every["groups"][0]) == pytest.approx(by_hand(plate, CTRL, above=None))
    assert (every["statistic_is"], every["statistics_page_setting"]) == ("the mean gfp of each well's counted cells", "Mean (all cells)")
    dapi = ask(ctx, channel="dapi")
    assert dapi["cutoff"]["on_above"] == 0.0, "the segmentation channel starts at 0"
    assert values(dapi["groups"][0]) == pytest.approx(by_hand(plate, CTRL, channel="dapi", above=0.0))


def test_the_answer_says_which_replicate_unit_the_page_is_set_to(ctx):
    assert ask(ctx, replicate_unit="field")["statistics_page_replicate_unit"] == "well"
    ctx.state.plot.use_fov_replicates = True
    got = ask(ctx)
    assert (got["replicate_unit"], got["statistics_page_replicate_unit"]) == ("well", "field")


def test_the_datasets_own_cutoff_decides_which_cells_are_on(ctx, plate):
    ctx.state.cell_gating.thresh_frac_on.update(gfp=60.0, mcherry=30.0)
    for statistic, label, words, reduce in (
            ("mean", "Mean (above threshold)", "the mean gfp of each well's ON cells", None),
            ("median", "Median (above threshold)", "the median gfp of each well's ON cells", statistics.median)):
        got = ask(ctx, statistic=statistic)
        assert values(got["groups"][0]) == pytest.approx(by_hand(plate, CTRL, above=60.0, reduce=reduce))
        assert (got["statistics_page_setting"], got["statistic_is"]) == (label, words)
        assert got["cutoff"] == {"on_above": 60.0, "is": "A cell is ON when its gfp is above 60."}
    got = ask(ctx, statistic="fraction_on")
    on = by_hand(plate, CTRL, above=None, reduce=lambda cells: sum(v > 60.0 for v in cells) / len(cells))
    count = by_hand(plate, CTRL, above=60.0, reduce=len)
    assert values(got["groups"][0]) == pytest.approx(on)
    assert {(r["well"], None): r["cells_on"] for r in got["groups"][0]["replicates"]} == count
    assert got["statistics_page_setting"] == "Fraction above threshold"
    assert got["statistic_is"] == "the fraction of each well's counted cells that are ON"


def test_a_well_with_no_on_cell_gives_no_mean_and_a_fraction_of_zero(ctx):
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 90.0
    assert ask(ctx, statistic="fraction_on")["groups"][0]["replicates"][2]["value"] == 0.0, "no cell ON is a measurement"
    said = str(refusal(ctx))
    assert "A02: none of its 9 counted cells at 24 h is ON" in said


def test_gates_and_filters_in_force_are_applied_and_stated(ctx, plate):
    ctx.state.cell_gating.fluor_gates["mcherry"] = 35.0
    got = ask(ctx)
    assert values(got["groups"][0]) == pytest.approx(by_hand(plate, CTRL, floor=("mcherry", 35.0)))
    assert got["gates"] == [{"kind": "fluorescence", "channel": "mcherry", "keeps_above": 35.0}]
    assert C.NO_GATES not in got["notes"]
    ctx.state.cell_gating.fluor_gates["mcherry"] = 79.0
    assert "A03: the gates and filters in force leave out all of its 13 cells at 24 h" in str(refusal(ctx))
    ctx.state.cell_gating.fluor_gates.clear()
    ctx.state.cell_sets.exclude = "Debris"
    got = ask(ctx)
    assert (got["gates"], got["notes"]) == ([], [C.NO_GATES])
    assert got["quality_filters"] == ["The saved cells 'Debris' are left out."]


def test_scatter_gates_can_say_which_cells_are_on(ctx, plate):
    """ON is then being inside the gate, a cutoff saved beside it is not used, and a fraction needs no cutoff."""
    from review.data.data_loading import get_rows

    for well in ctx.state.dataset.well_paths:
        rows = get_rows(ctx, well)
        rows["Gate_On"] = (rows["mcherry_mean_intensity"] > 50.0).astype(int)
    gating = ctx.state.cell_gating
    box = dict(x_col="gfp_mean_intensity", y_col="mcherry_mean_intensity", x0=0.0, x1=999.0, y0=50.0, y1=999.0)
    gating.scatter_gates = [dict(box, name="High"), dict(box, name="Other")]
    gating.use_scatter_thresh, gating.thresh_choices = True, {"High"}
    for own in (None, 88.0):
        if own:
            gating.thresh_frac_on["gfp"] = own
        got = ask(ctx)
        assert values(got["groups"][0]) == pytest.approx(by_hand(plate, CTRL, above=None, floor=("mcherry", 50.0)))
        assert got["cutoff"] == {"on_above": None, "on_inside_gates": ["High"],
                                 "is": "A cell is ON when it lies inside a scatter gate: High."}
        assert got["statistic_is"] == "the mean gfp of each well's ON cells"
        assert ask(ctx, statistic="fraction_on")["groups"][0]["replicates"][0]["cells_on"] > 0


def test_a_channel_a_well_was_not_measured_in_is_the_reason(ctx):
    from review.data.data_loading import get_rows

    get_rows(ctx, "B01")["gfp_mean_intensity"] = float("nan")
    del get_rows(ctx, "B02")["gfp_mean_intensity"]
    said = str(refusal(ctx))
    assert "B01: its 13 cells at 24 h have no gfp value" in said and "B02: its 13 cells at 24 h have no gfp value" in said


# ── several comparisons ──────────────────────────────────────────────────────
def test_three_groups_are_adjusted_and_two_are_not(ctx, plate):
    got = ask(ctx, groups=GROUPS)
    rows = got["comparisons"]
    assert [(r["a"], r["b"]) for r in rows] == [("Ctrl", "Drug"), ("Ctrl", "Mid"), ("Drug", "Mid")]
    assert [r["p_adjusted"] for r in rows] == pytest.approx(list(scipy.stats.false_discovery_control([r["p"] for r in rows])))
    assert rows[0]["p_adjusted"] > rows[0]["p"]
    assert got["adjustment"] == {"applied": True, "method": "Benjamini-Hochberg (false discovery rate)", "p_values": 3}
    assert rows[1]["direction"] == "the mean of Ctrl is higher than that of Mid"
    hand = [list(by_hand(plate, w).values()) for w in (CTRL, DRUG, MID)]
    want = scipy.stats.f_oneway(*hand)
    overall = got["overall_test"]
    assert (overall["test"], overall["statistic_name"], overall["df_between"], overall["df_within"]) == ("One-way ANOVA", "F", 2, 6)
    assert (overall["statistic"], overall["p"]) == pytest.approx((want.statistic, want.pvalue))
    ranked = ask(ctx, groups=GROUPS, test="Wilcoxon rank-sum")
    assert (ranked["overall_test"]["test"], ranked["comparisons"][0]["statistic_name"]) == ("Kruskal-Wallis", "W")
    assert ranked["overall_test"]["p"] == pytest.approx(scipy.stats.kruskal(*hand).pvalue)

    two = ask(ctx)
    assert two["overall_test"] is None and two["comparisons"][0]["p_adjusted"] is None
    assert two["comparisons"][0]["in_words"] == "p = 0.0197"
    assert two["adjustment"] == {"applied": False, "method": None, "why": (
        "No adjustment was applied: 1 of 1 comparisons gave a p-value, and an adjustment needs two.")}


def _constant(ctx, **levels) -> None:
    """Every GFP value of a group set to one number."""
    from review.data.data_loading import get_rows

    for group in GROUPS:
        if group["name"] in levels:
            for well in group["wells"]:
                get_rows(ctx, well)["gfp_mean_intensity"] = levels[group["name"]]


def test_what_cannot_be_computed_is_null_with_the_reason(ctx):
    _constant(ctx, Ctrl=70.0, Drug=70.0, Mid=70.0)
    got = ask(ctx, groups=GROUPS)
    row = got["comparisons"][0]
    assert [row[k] for k in ("statistic", "p", "p_adjusted")] == [None] * 3 and row["in_words"] == ""
    assert "nothing to test" in row["not_computed"]
    assert row["effect_size"] == {"name": "Hedges' g", "value": None,
                                  "not_computed": "both groups are constant, so g has no pooled SD"}
    assert row["direction"] == "the means of Ctrl and Drug are equal"
    assert got["groups"][0]["spread"] == 0.0, "replicates that agree have a measured spread of zero"
    assert got["adjustment"]["why"].startswith("No adjustment was applied: 0 of 3 comparisons")
    assert got["overall_test"]["p"] is None and "no variance to partition" in got["overall_test"]["not_computed"]


def test_an_infinite_statistic_is_null_and_said_to_be(ctx):
    _constant(ctx, Ctrl=70.0, Drug=80.0)
    row = ask(ctx)["comparisons"][0]
    assert (row["statistic"], row["p"], row["in_words"]) == (None, 0.0, "p < 5e-324")
    assert row["statistic_note"] == "t is infinite: each group holds one constant value, and they differ."
    assert "statistic_note" not in ask(ctx, timepoint_h=24, channel="mcherry")["comparisons"][0]


# ── what a reader must be told ───────────────────────────────────────────────
def test_fields_are_said_not_to_be_independent(ctx):
    assert C.FIELDS_ARE_NOT_SAMPLES in ask(ctx, replicate_unit="field")["notes"]
    assert "not independent samples" in C.FIELDS_ARE_NOT_SAMPLES
    assert C.FIELDS_ARE_NOT_SAMPLES not in ask(ctx)["notes"]


def test_a_nanowell_run_says_the_subset_was_not_applied(ctx):
    assert C.NOT_BY_NANOWELL not in ask(ctx)["notes"]
    ctx.state.dataset.pipeline_info = {**ctx.state.dataset.pipeline_info, "nanowell": {"scheme_version": 1}}
    assert C.NOT_BY_NANOWELL in ask(ctx)["notes"]


def test_a_well_with_unusable_field_labels_is_one_replicate_and_said_so(ctx):
    from review.domain.fov_integrity import FovIntegrity

    ctx.state.dataset.fov_integrity["A01"] = FovIntegrity(trusted=False, reason="3 images share one label")
    got = ask(ctx, replicate_unit="field")
    ctrl = got["groups"][0]
    assert [(r["well"], r["field"]) for r in ctrl["replicates"]] == [("A03", "1"), ("A03", "2"), ("A01", None), ("A02", "1")]
    assert [r["field"] for r in ctrl["without_a_value"]] == ["2"], "its fields are not listed as missing"
    assert any("A01" in note and "3 images share one label" in note for note in got["notes"])


# ── refusals ─────────────────────────────────────────────────────────────────
def test_an_unknown_test_is_refused_with_every_test_of_the_page(ctx):
    from review.features.stats.controller import TEST_LABELS

    said = refusal(ctx, test="t-test")
    assert str(said).startswith("Unknown test 't-test'. Available: t-test (Welch") and said.available == list(TEST_LABELS)


@pytest.mark.parametrize(("asked", "says", "available"), [
    ({"channel": "cy5"}, "Unknown channel 'cy5'. Available: gfp, mcherry, dapi.", ["gfp", "mcherry", "dapi"]),
    ({"timepoint_h": 36}, "Unknown timepoint in hours 36.0. Available: 0.0, 24.0, 48.0.", [0.0, 24.0, 48.0]),
    ({"groups": [GROUPS[0], {"name": "Drug", "wells": ["B01", "H12"]}]}, "Unknown well in group 'Drug' 'H12'. Available: A01, ", None),
    ({"groups": [GROUPS[0], {"name": "Drug", "wells": ["B01", "A01"]}]},
     "A01 is in two groups, 'Ctrl' and 'Drug'. A well can be in one.", None),
    ({"groups": [GROUPS[0], {"name": "Drug", "wells": ["B01", "B01"]}]}, "Group 'Drug' lists B01 more than once.", None),
    ({"groups": [GROUPS[0], {"name": "Ctrl", "wells": ["B01"]}]}, "Two groups are named 'Ctrl'. Give each its own name.", None),
    ({"groups": [GROUPS[0], {"name": "Drug", "wells": []}]}, "Group 'Drug' has no wells.", None),
    ({"groups": [GROUPS[0], {"name": " ", "wells": ["B01"]}]}, "groups[1] needs a name.", None),
    ({"groups": [GROUPS[0]]}, "A comparison needs two or more groups, not 1.", None),
])
def test_a_name_that_cannot_be_used_is_refused_by_name(ctx, asked, says, available):
    said = refusal(ctx, **asked)
    assert str(said).startswith(says)
    if available is not None:
        assert said.available == available


def test_too_few_replicates_states_n_for_every_group(ctx):
    said = str(refusal(ctx, groups=[GROUPS[0], {"name": "Drug", "wells": ["B03", "B02"]}, {"name": "One", "wells": ["C01"]}]))
    assert said == ("Every group needs at least 2 replicates, and with wells as replicates they have: 'Ctrl' n = 3, 'Drug' n = 1, "
                    "'One' n = 1. No value from B03: no cell was measured at 24 h.")
    said = str(refusal(ctx, replicate_unit="field", groups=[GROUPS[0], {"name": "Drug", "wells": ["B03"]}]))
    assert "with fields as replicates" in said and "'Drug' n = 0" in said and "B03 field 2: no cell was measured" in said
    said = str(refusal(ctx, groups=[{"name": "One", "wells": ["C01"]}, {"name": "Two", "wells": ["C02"]}]))
    assert said.endswith("'One' n = 1, 'Two' n = 1."), "nothing was silent, so nothing is said to be"


def test_a_refusal_names_a_dozen_silent_replicates_and_counts_the_rest(ctx):
    ctx.state.cell_gating.fluor_gates["mcherry"] = 79.9
    said = str(refusal(ctx, replicate_unit="field", groups=GROUPS))
    assert said.count(" at 24 h") == C.MAX_REASONS and said.endswith("; and 8 more.")


def test_a_build_without_statistics_says_so(ctx, monkeypatch):
    get = type(ctx.features).get
    monkeypatch.setattr(type(ctx.features), "get", lambda self, name: None if name == "Statistics" else get(self, name))
    assert str(refusal(ctx)) == "This build of All-Well cannot compare groups: it has no Statistics page."


# ── the app is as it was ─────────────────────────────────────────────────────
def _state(ctx) -> dict:
    slices = {name: getattr(ctx.state, name) for name in ("plot", "channel", "selection", "cell_gating", "cell_sets")}
    slices["stats"] = ctx.state.feature_slice("stats")
    return {f"{name}.{f.name}": repr(getattr(s, f.name)) for name, s in slices.items() for f in dataclasses.fields(s)}


def test_nothing_of_the_app_is_read_or_changed(ctx, monkeypatch):
    """The page's own choices neither reach what the request names nor move, answered, refused or crashed."""
    from review.domain.batch_models import BarGroup

    plain = ask(ctx)
    stats, channel = ctx.state.feature_slice("stats"), ctx.state.channel
    stats.set_groups([BarGroup("Mine", solo_wells=["C01", "C02"]), BarGroup("Other", solo_wells=["A01"])])
    stats.timepoint, stats.statistic, stats.test, stats.channel = "48", "Fraction above threshold", STUDENT, "MCHERRY"
    stats.tp_options = ["0", "24", "48"]
    stats.record_run([{"a": "Mine", "b": "Other", "p": 0.5, "val_col": "gfp_mean_intensity", "target_t": 24.0, "stat": "mean"}])
    ctx.state.plot.use_fov_replicates = True
    channel.active_channel = "mcherry"
    channel.sync_val_col()
    before = _state(ctx)
    assert ask(ctx) == {**plain, "statistics_page_replicate_unit": "field"}
    assert _state(ctx) == before
    refusal(ctx, timepoint_h=5)
    refusal(ctx, groups=[GROUPS[0], {"name": "One", "wells": ["B01"]}])
    assert _state(ctx) == before

    def crash(*_args):
        raise ZeroDivisionError
    monkeypatch.setattr(C, "_adjust", crash)
    with pytest.raises(ZeroDivisionError):
        ask(ctx)
    assert _state(ctx) == before


# ── a person pressing Run test ───────────────────────────────────────────────
@pytest.fixture
def page(qtbot, plate):
    """The Statistics page, with the window's collaborators its runner reads bound to what ``ReviewApp`` binds them to."""
    from review.features.stats import controller as S

    ctx, window, _frame, _bands = build_page(qtbot, "Statistics", plate, size=(1640, 980))
    window._use_fov_spread_active = lambda: bool(ctx.state.plot.use_fov_replicates)
    window._col_for_scatter_entry = lambda entry: f"{entry.lower()}_mean_intensity"
    window._stats_active_val_col = lambda: S.stats_active_val_col(ctx)
    window._stats_active_threshold = lambda: S.stats_active_threshold(ctx)
    window._stats_active_statistic = lambda: S.stats_active_statistic(ctx)
    window._stats_collect_group_values = lambda g, t: S.stats_collect_group_values_shim(ctx, g, t)
    window._stats_write_result = lambda text: S._stats_write_result(ctx, text)
    window._stats_draw_ks_cdf = None
    window._stats_fig_frame = SimpleNamespace(setVisible=lambda on: None)
    window._event_bus = ctx.bus
    ctx.runtime.stats.run = lambda: S.stats_run_shim(ctx)
    S.stats_update_tp_menu(ctx)
    return ctx


def pressed(ctx, *, groups, test, label, unit, timepoint="24", channel="GFP") -> tuple[list, list, list, str]:
    """The records, both tables and the report after a person sets the page up and presses *Run test*."""
    from review.domain.batch_models import BarGroup

    stats = ctx.state.feature_slice("stats")
    stats.set_groups([BarGroup(g["name"], solo_wells=list(g["wells"])) for g in groups])
    stats.timepoint, stats.statistic, stats.test, stats.channel = timepoint, label, test, channel
    ctx.state.plot.use_fov_replicates = unit == "field"
    ctx.widgets.get("_stats_run_btn").click()

    def cells(key):
        table = ctx.widgets.get(key)
        return [[table.item(r, c).text() for c in range(table.columnCount())] for r in range(table.rowCount())]
    return stats.latest_run(), cells("_stats_groups_table"), cells("_stats_pairs_table"), ctx.widgets.get("_stats_result_text").toPlainText()


@pytest.mark.parametrize("unit", ["well", "field"])
@pytest.mark.parametrize("test", [WELCH, STUDENT, "Wilcoxon rank-sum", "Mann-Whitney U"])
@pytest.mark.parametrize(("own", "statistic"), [(None, "mean"), (60.0, "mean"), (60.0, "median"), (60.0, "fraction_on")])
def test_a_person_pressing_run_test_gets_the_same_numbers(page, unit, test, own, statistic):
    from review.domain.significance import p_phrase

    if own:
        page.state.cell_gating.thresh_frac_on["gfp"] = own
    page.state.cell_gating.fluor_gates["mcherry"] = 30.0
    got = ask(page, groups=GROUPS, test=test, replicate_unit=unit, statistic=statistic)
    records, groups, pairs, report = pressed(page, groups=GROUPS, test=test, label=got["statistics_page_setting"], unit=unit)
    assert len(records) == 3 and all(r["p_adj_applied"] for r in records)
    assert [(r["a"], r["b"], r["p"], r["p_adj"]) for r in records] == [
        (r["a"], r["b"], r["p"], r["p_adjusted"]) for r in got["comparisons"]]
    assert groups == [[g["name"], str(g["n"]), f"{g['mean']:.4g}",
                       f"{statistics.median(r['value'] for r in g['replicates']):.4g}", f"{g['spread']:.4g}"] for g in got["groups"]]
    for shown, r in zip(pairs, got["comparisons"], strict=True):
        assert shown[1:4] == [f"{r['statistic_name']} = {r['statistic']:.4f}", p_phrase(r["p"]), p_phrase(r["p_adjusted"], adjusted=True)]
        diff = r["difference_of_means"]
        assert shown[5] == (f"g = {r['effect_size']['value']:.3g}   Δ = {diff['value']:.3g} "
                            f"[95% CI {diff['low']:.3g}, {diff['high']:.3g}]")
    overall = got["overall_test"]
    assert (f"{overall['test']}   {overall['statistic_name']}({overall['df_between']}, {overall['df_within']}) = "
            f"{overall['statistic']:.4g}   {p_phrase(overall['p'])}") in report


def test_a_well_with_no_on_cell_is_no_sample_on_the_page_either(page):
    page.state.cell_gating.thresh_frac_on["gfp"] = 82.0
    got = ask(page)
    assert [g["n"] for g in got["groups"]] == [2, 2]
    assert got["groups"][0]["without_a_value"] == [{"well": "A02", "why": "none of its 9 counted cells at 24 h is ON"}]
    records, groups, _pairs, _report = pressed(page, groups=TWO, test=WELCH, label="Mean (above threshold)", unit="well")
    assert [r["p"] for r in records] == [got["comparisons"][0]["p"]] and [row[1] for row in groups] == ["2", "2"]
