"""``compare_groups`` asked of the real worker process, beside a person pressing *Run test* in the same app.

Slow lane: it starts the app once.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import scipy.stats

from tests._agent_worker import AgentProcess
from tests.fixtures.compare_dataset import CTRL, DRUG, build_compare_dataset, by_hand

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

GROUPS = [{"name": "Ctrl", "wells": CTRL}, {"name": "Drug", "wells": DRUG}]
WELCH = "t-test (Welch, unequal var)"

#: The worker as it is, with ``describe_dataset`` replaced by a person at the Statistics page: the groups and the page's
#: settings are chosen, *Run test* is pressed, and the comparison the page recorded is the answer.
_WITH_A_PERSON = """
import sys
import allwell_agent as A
from tests.fixtures.compare_dataset import CTRL, DRUG
def pressed(worker, params):
    from PySide6.QtWidgets import QApplication
    from review.domain.batch_models import BarGroup
    ctx = worker.app._ctx
    if not ctx.widgets.has("_stats_run_btn"):
        ctx.runtime.centre.build_pending("Statistics")
    stats = ctx.state.feature_slice("stats")
    mine = {"groups": list(stats.groups), "timepoint": stats.timepoint, "statistic": stats.statistic, "test": stats.test,
            "unit": ctx.state.plot.use_fov_replicates}
    stats.set_groups([BarGroup("Ctrl", solo_wells=CTRL), BarGroup("Drug", solo_wells=DRUG)])
    stats.timepoint, stats.channel, stats.test = "24", "GFP", "t-test (Welch, unequal var)"
    gated = bool(ctx.state.cell_gating.fluor_gates.get("mcherry"))
    stats.statistic = "Mean (above threshold)" if gated else "Mean (all cells)"
    ctx.widgets.get("_stats_run_btn").click()
    got = {"p": stats.latest_run()[0]["p"], "before": mine}
    stats.set_groups([])
    return got
A.METHODS_HERE["describe_dataset"] = pressed
sys.exit(A.main())
"""


def _snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def _p(folder: Path, **cells) -> float:
    a, b = (list(by_hand(folder, wells, **cells).values()) for wells in (CTRL, DRUG))
    return float(scipy.stats.ttest_ind(a, b, equal_var=False).pvalue)


def test_the_worker_compares_as_the_page_does_and_carries_no_gate_over(tmp_path):
    gated = build_compare_dataset(tmp_path / "gated", cell_gating={
        "fluor_gates": {"mcherry": 35.0}, "thresh_frac_on": {"gfp": 60.0}})
    plain = build_compare_dataset(tmp_path / "plain")
    before = _snapshot(gated), _snapshot(plain)
    want = {"gated": _p(gated, above=60.0, floor=("mcherry", 35.0)), "plain": _p(plain)}
    assert abs(want["gated"] - want["plain"]) > 1e-3
    asked = dict(groups=GROUPS, channel="gfp", timepoint_h=24, test=WELCH, replicate_unit="well")
    with AgentProcess(tmp_path, _WITH_A_PERSON) as worker:
        assert "compare_groups" in worker.hello["methods"]
        assert worker.ask("compare_groups", **asked)["error"]["message"].startswith("No dataset is open.")
        assert worker.ask("open_dataset", path=str(gated))["ok"]
        first = worker.ask("compare_groups", **asked)["result"]
        assert first["comparisons"][0]["p"] == pytest.approx(want["gated"])
        assert first["gates"] == [{"kind": "fluorescence", "channel": "mcherry", "keeps_above": 35.0}]
        assert first["cutoff"]["on_above"] == 60.0
        assert worker.ask("compare_groups", **asked, statistic="fraction_on")["ok"]
        assert worker.ask("compare_groups", **{**asked, "replicate_unit": "field"})["result"]["groups"][1]["n"] == 4
        assert worker.ask("compare_groups", **{**asked, "timepoint_h": 5})["error"]["available"] == [0.0, 24.0, 48.0]
        person = worker.ask("describe_dataset")["result"]
        assert person["p"] == first["comparisons"][0]["p"]
        assert person["before"]["groups"] == [] and person["before"]["unit"] is False, "the requests left nothing on the page"

        assert worker.ask("open_dataset", path=str(plain))["ok"]
        second = worker.ask("compare_groups", **asked)["result"]
        assert second["comparisons"][0]["p"] == pytest.approx(want["plain"])
        assert (second["gates"], second["cutoff"]["on_above"]) == ([], None), "the last dataset's are not this one's"
        assert "fraction_on needs a cutoff" in worker.ask("compare_groups", **asked, statistic="fraction_on")["error"]["message"]
        assert worker.ask("describe_dataset")["result"]["p"] == second["comparisons"][0]["p"]
        # And back: the first dataset's own are in force again.
        assert worker.ask("open_dataset", path=str(gated))["ok"]
        assert worker.ask("compare_groups", **asked)["result"] == first
    assert (_snapshot(gated), _snapshot(plain)) == before


@pytest.mark.parametrize("statistic, page_word", [("mean", "Mean (above threshold)"), ("fraction_on", "Fraction above threshold")])
def test_a_ratio_is_tested_as_the_page_s_run_button_tests_it(viewer_app, qtbot, tmp_path, statistic, page_word):
    """Peak brightness for each spot, which is above 50 in some cells of every well, and the cutoffs Cell Gating has are others."""
    import json

    from agent.protocol import CompareGroups, Group
    from review.domain.batch_models import BarGroup
    from tests.fixtures.rules_dataset import build_rules_dataset, per_well
    from tests.test_agent_draw_plot_app import _let_saves_run_out

    ratio = "ratio:per spot"
    folder = build_rules_dataset(tmp_path / "plate", cell_gating={"thresh_frac_on": {"gfp": 60.0, ratio: 90.0}})
    (folder / "ratios.json").write_text(json.dumps([{
        "name": "per spot", "numerator_channel": "gfp", "numerator_metric": "max_intensity", "denominator_channel": "gfp",
        "denominator_metric": "smfish_count"}]))
    viewer_app._load_path(folder)
    _let_saves_run_out()
    ctx = viewer_app._ctx
    assert ctx.state.cell_gating.thresh_frac_on[ratio] == 90.0
    # A01 has no cell above 50, so it gives a mean of nothing.
    of_wells = {"Ctrl": ["A03", "A02"], "Drug": ["B02", "B01"]}
    groups = [Group(name, wells) for name, wells in of_wells.items()]
    asked = CompareGroups(groups=groups, channel=ratio, timepoint_h=24, test=WELCH, replicate_unit="well", statistic=statistic)
    got = ctx.features.query("agent.compare_groups", ctx, asked)
    ctx.runtime.centre.build_pending("Statistics")
    from review.features.agent._stats_page import channel_entries

    stats = ctx.state.feature_slice("stats")
    stats.set_groups([BarGroup(name, solo_wells=wells) for name, wells in of_wells.items()])
    stats.timepoint, stats.channel, stats.test, stats.statistic = "24", channel_entries(ctx)[ratio], WELCH, page_word
    ctx.widgets.get("_stats_run_btn").click()
    assert stats.latest_run()[0]["p"] == got["comparisons"][0]["p"]
    # By hand, from the files: ON above 50, and not above 90 nor by the channel's own 60.
    value = lambda c: c["gfp_max_intensity"] / c["gfp_smfish_count"] if c["gfp_smfish_count"] else float("nan")  # noqa: E731
    cells = [per_well(folder, wells, value, keep=lambda c: c["gfp_smfish_count"] > 0) for wells in of_wells.values()]
    of = {"mean": lambda v: sum(x for x in v if x > 50) / sum(x > 50 for x in v), "fraction_on": lambda v: sum(x > 50 for x in v) / len(v)}
    a, b = ([of[statistic](v) for v in arm.values()] for arm in cells)
    assert all(0 < sum(x > 50 for x in v) < len(v) for arm in cells for v in arm.values()), "some cells of every well are left out"
    assert got["comparisons"][0]["p"] == pytest.approx(scipy.stats.ttest_ind(a, b, equal_var=False).pvalue)
