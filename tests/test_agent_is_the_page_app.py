"""An agent's figure or test, with nothing asked beyond what it needs, is what the app's own page draws or tests.

Every kind of plot and every test the app offers, from the app's own rosters, so one added later is compared here or fails here.
Each is asked of a worker, and then its page is opened in the same app as a person opens it, on a dataset with settings saved in it
and on one with none. Compared are what is on the two figures (every line, bar, dot and word), what is read off them, and the
results of the tests, each taken from the page where the page shows it.

Slow lane: one app for the plots and the tests, one for the nanowells.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from agent.protocol import (  # noqa: E402
    CompareGroups, DrawNanowells, DrawPlot, Group, NanowellTest, NanowellView, OpenDataset, Refused, jsonable)
from review.features.agent._same_as_page import asked_both, differ, go_to, on, pairs_of, seen_at  # noqa: E402
from review.features.nanowell._agent_check import (  # noqa: E402
    apart, as_an_answer_says, of_extremes, of_view, open_as, until_idle, without_what_only_one_can_say)
from tests.fixtures.compare_dataset import CTRL, DRUG, MID  # noqa: E402
from tests.fixtures.rules_dataset import DONOR, build_rules_dataset  # noqa: E402

pytestmark = [pytest.mark.slow, pytest.mark.timeout(600)]

GROUPS = {"zeta": CTRL, "alpha": DRUG, "mid": MID}
RATIO = "ratio:per spot"
RATIOS = [{"name": "per spot", "numerator_channel": "gfp", "numerator_metric": "max_intensity", "denominator_channel": "gfp",
           "denominator_metric": "smfish_count"}]
DOSE = {"A03": "low", "A01": "high", "A02": "high", "B02": "low", "B01": "high", "C01": "low", "C04": "low", "C02": "high",
        "C03": "low"}
#: Every combination with a dose, and some of them twice, so that a two-way ANOVA has something to test against.
OF = {**DONOR, "C01": "x", "C02": "y", "C03": "z", "C04": "x"}


# ── the plots ────────────────────────────────────────────────────────────────
def _definitions() -> dict:
    selections = [{"id": f"s{i}", "name": name, "wells": wells, "color": colour, "hidden": False, "replicates": None, "source": "user"}
                  for i, ((name, wells), colour) in enumerate(zip(GROUPS.items(), ("#CC2244", "#22CC44", "#2244CC")))]
    selections.append({**selections[0], "id": "s9", "name": "put away", "wells": ["B03"], "hidden": True})
    return {
        "sample_definitions": {"schema_version": 2, "well_labels": {}, "notes": "", "plot_groups": [], "current_id": None,
                               "selections": selections},
        "variables": {"schema_version": 1, "variables": [
            {"id": "donor", "name": "Donor", "kind": "text", "unit": "", "values": [{"id": v, "label": v} for v in "xyz"]},
            {"id": "dose", "name": "Dose", "kind": "number", "unit": "uM", "values": [
                {"id": "low", "label": "1", "number": 1.0}, {"id": "high", "label": "10", "number": 10.0}]},
            {"id": "days", "name": "Days", "kind": "number", "unit": "d", "values": [
                {"id": name, "label": str(n), "number": float(n)} for n, name in enumerate(GROUPS, 1)]}],
            "assignments": {"donor": OF, "dose": DOSE, "days": {w: name for name, wells in GROUPS.items() for w in wells}}}}


def _cells_plate(folder: Path, **info) -> Path:
    build_rules_dataset(folder, **_definitions(), **info)
    (folder / "persistence.json").write_text(json.dumps({"schema_version": 1, "ratios": RATIOS}))
    return folder


def _open(worker, folder: Path):
    worker.open_dataset(OpenDataset(str(folder)))
    return worker.app._ctx


def _with_a_view(worker, folder: Path) -> Path:
    """*folder* with a view saved in it that has something other than the app's own in every page's settings."""
    from review.core import channel_state_controller as csc
    from review.features.stats.controller import TESTS
    from review.core import view_state_controller as view_state

    ctx = _open(worker, folder)
    for kind in (*ctx.features.sub_leaves("Plotting"), "Statistics"):
        go_to(ctx, kind)
    csc.set_active_channel(ctx, "mcherry")
    plot = ctx.state.plot
    plot.use_fov_replicates, plot.use_sem, plot.fc_vs_t0_on, plot.focus_timepoint = True, False, True, 48.0
    plot.colour_by_variable = "dose"
    ctx.state.scatter.ch_x, ctx.state.scatter.ch_y = "MCHERRY", "GFP"
    ctx.state.response.channel, ctx.state.response.x_variable_id = "MCHERRY", "days"
    ctx.state.heatmap.active_layout_name = "Plate (default)"
    ctx.state.export_prefs.axis_prefs = {"bar": {"y_lim_max": "9"}}
    stats = ctx.state.feature_slice("stats")
    stats.control, stats.var_a, stats.var_b, stats.test = "alpha", "donor", "dose", TESTS[5]["label"]
    saved = view_state.snapshot(ctx)
    saved["tabs"]["Bar Plots"]["timepoint_selections"] = {"0": False, "24": True, "48": True}
    text = json.dumps({"schema_version": 1, "ratios": RATIOS, "view_state": json.loads(json.dumps(saved, default=str))})
    # Written with another dataset open, since an open one is written on the way out.
    _open(worker, _cells_plate(folder.parent / "between"))
    (folder / "persistence.json").write_text(text)
    return folder


def _plots(worker, folder: Path) -> dict[str, tuple]:
    """``{kind: (the agent's figure, the page's, what each reads)}``: the agent's first, before any page was visited."""
    from review.features.agent import draw
    from review.features.agent._draw_values import READERS

    ctx = _open(worker, folder)
    kinds = ctx.features.sub_leaves("Plotting")
    pages = {}

    def ask(kind):
        with seen_at(draw, "_picture", lambda _png, ctx, params: on(draw._card(ctx, params.kind).figure)) as figures:
            try:
                return worker.ask("agent.draw_plot", DrawPlot(kind=kind))["drawn"], figures.pop()
            except Refused as why:              # a page with nothing on it: see _hold
                return str(why), None

    asked = {kind: ask(kind) for kind in kinds}
    for kind in kinds:
        go_to(ctx, kind)
        shown = READERS[kind](ctx)
        pages[kind] = jsonable(shown.values), on(draw._card(ctx, kind).figure), shown.empty or draw._nothing_shown(ctx, kind)
    # Again, with every page visited: nothing of a page or of a request before it is in the answer.
    for kind in reversed(kinds):
        assert ask(kind)[0] == asked[kind][0], kind
    return {kind: (asked[kind], pages[kind]) for kind in kinds}


def _hold(found: dict[str, tuple]) -> None:
    apart = {}
    for kind, ((drawn, mine), (values, theirs, said)) in found.items():
        if mine is None:            # refused, for a page that shows a sentence and no value: the refusal has the sentence
            whole = said and not any(row.get("value") for row in values) and said in drawn
            apart[kind] = "" if whole else f"{drawn!r}, not {said!r}"
        else:
            apart[kind] = ("" if drawn["values"] == values else "other values. ") + differ(mine, theirs)
    assert not any(apart.values()), apart


@pytest.fixture
def worker(viewer_app):
    """An agent's worker around the test's own window, which is still there after the test.

    pytest-qt asks for the window's deletion as a test ends, and the next test's first ``settle`` carries out every
    deletion asked for in the process. Deleting a whole ``ReviewApp`` that way sometimes crashed the interpreter inside
    shiboken, in the next test. A worker outside the tests has one window and never deletes it, so neither does this.
    """
    import allwell_agent
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    from review.core.headless_session import _pump

    yield allwell_agent.Worker(build=lambda: viewer_app)
    QCoreApplication.removePostedEvents(viewer_app, QEvent.Type.DeferredDelete.value)
    _pump()
    assert shiboken6.isValid(viewer_app), "the next test's first open would have deleted this test's whole window"


def test_every_plot_and_every_test_is_the_pages(worker, tmp_path):
    from review.features.agent._draw_params import KINDS
    from review.features.agent._draw_values import READERS

    plain = _cells_plate(tmp_path / "plain")
    mine = _with_a_view(worker, _cells_plate(tmp_path / "mine", cell_gating={
        "fluor_gates": {"dapi": 60.0}, "thresh_frac_on": {"gfp": 62.0, "mcherry": 61.0, RATIO: 32.5}}))
    ctx = worker.app._ctx
    assert list(KINDS) and set(KINDS) == set(READERS) == set(ctx.features.sub_leaves("Plotting")), (
        "a plot was added that no agent can ask for")

    first = _plots(worker, plain)
    _hold(first)
    saved = _plots(worker, mine)
    _hold(saved)
    tested = _tests(worker, ctx)
    # Again, after the other: nothing of that one is in it.
    fresh = _plots(worker, plain)
    assert [kind for kind in fresh if fresh[kind] != first[kind]] == []
    untouched = _tests(worker, ctx)
    # The settings saved in the one are on its figures: none of them is the other's.
    assert [kind for kind in saved if saved[kind][0][1] in (None, fresh[kind][0][1])] == []
    assert [kind for kind in fresh if fresh[kind][0][1] is None] == ["Heat Map", "Response Curves"], (
        "those pages open on an empty layout, and on a variable with two values in each group")
    assert saved["Bar Plots"][0][0]["timepoints_h"] == [24.0, 48.0] and fresh["Bar Plots"][0][0]["timepoints_h"] == [0.0]
    assert (saved["Bar Plots"][0][0]["channel"], fresh["Bar Plots"][0][0]["channel"]) == ("mcherry", "gfp")
    assert [test for test in tested if tested[test] == untouched[test]] == []
    # And the first again, after the other: the same.
    assert _plots(worker, mine) == saved


# ── the tests of the Statistics page ─────────────────────────────────────────
#: What a kind of test needs named: the names of its settings, and what they are in the request and on the page.
_NEEDS = {"control": "alpha", "pairing": ("var_a", "donor", "Donor"), "factor_a": ("var_a", "donor", "Donor"),
          "factor_b": ("var_b", "dose", "Dose")}


def _tests(worker, ctx) -> dict[str, list]:
    """Each test of the page by *Run test*, held against ``compare_groups``: ``{test and channel: its numbers}``."""
    from review.features.stats import controller

    go_to(ctx, "Statistics")
    out = {}
    for channel in ("gfp", RATIO):
        for spec in controller.TESTS:
            out[spec["label"], channel] = _tested(worker, ctx, controller, spec, channel)
    return out


def _tested(worker, ctx, controller, spec: dict, channel: str) -> list:
    of_wells = {"zeta": ["A03"], "alpha": ["B02"]} if spec["kind"] == "ks" else GROUPS
    settings, page = {}, {}
    for need in spec["needs"]:
        if need == "control":
            settings["control"] = page["control"] = _NEEDS[need]
        else:
            name, variable, shown = _NEEDS[need]
            settings[name], page[name] = shown, variable
    unit = "field" if ctx.state.plot.use_fov_replicates else "well"
    asked = CompareGroups(groups=[Group(n, w) for n, w in of_wells.items()], channel=channel, timepoint_h=24.0, test=spec["label"],
                          replicate_unit=unit, settings=settings)
    got, agents, pages, report = asked_both(ctx, worker.ask, asked, of_wells, page)
    if spec["kind"] in ("pairwise", "ks"):
        assert not pages + agents
        mine, theirs = pairs_of(ctx, got)
        assert mine == theirs and mine, spec["label"]
        assert all(r["in_words"].split("   ")[0] in report for r in got["comparisons"]), report
        return mine
    # Twice as text, since a number that could not be computed is not equal to itself.
    assert repr(agents) == repr(pages) and len(pages) == 1 and not pages[0].declined, (spec["label"], agents, pages, report)
    return [jsonable(got.get("comparisons")), jsonable(got.get("two_way"))]


# ── the Nanowells page ───────────────────────────────────────────────────────
#: The page's views an agent has no request for, with the reason. A view added to the page is here or is compared.
NO_REQUEST = {
    "qc": "the plate's run records, which describe_dataset and get_run_errors report",
    "trajectories": "no request draws it yet", "position": "no request draws it yet",
    "identity": "the identity check's own pictures, which no request draws yet",
}
NAMED = {"Drug": ["B03", "B01", "B02"], "Untreated": ["A03", "A01", "A02", "A04"], "Weak": ["C02", "C01"]}


def _nanowells_plate(folder: Path, saved: dict | None) -> Path:
    from tests.test_agent_nanowells import COUNTS
    from tests.test_nanowell_page import _write_nanowell_dataset

    out = _write_nanowell_dataset(folder, counts=COUNTS)
    info = json.loads((out / "pipeline_info.json").read_text())
    info["sample_definitions"] = {**_definitions()["sample_definitions"], "selections": [
        {"id": name, "name": name, "wells": wells, "color": colour, "hidden": False, "replicates": None, "source": "user"}
        for (name, wells), colour in zip(NAMED.items(), ("#CC2244", "#22CC44", "#2244CC"))]}
    (out / "pipeline_info.json").write_text(json.dumps(info))
    (out / "persistence.json").unlink()
    if saved:
        (out / "persistence.json").write_text(json.dumps({"schema_version": 1, **saved}))
    return out


ONE_WELL = "A01"
#: Every kind of setting the page keeps, each other than the app starts it.
SAVED = {"nanowell": {
    "metric": "n", "axis": "wells", "timepoint": "t_d", "baseline": "tp:t_a", "moving": 2, "cohort": True, "control": "Drug",
    "excluded_wells": ["B01"], "dist_style": "violin", "violin_smooth": 60, "thresholds": {"n": 9.0}, "rare_direction": "lower",
    "well": "A02", "subset": {"match": "any", "conditions": [{"field": "ring", "op": "ge", "a": 4}]},
    "layers": {"values": False, "addresses": False}}}


def _nanowells(worker, folder: Path) -> dict:
    """Each view and each test, asked for and then on the page: ``{what: what the page's own drawing made of it}``."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell import controls
    from review.features.nanowell.statistics_compute import TESTS

    assert {key for key, _label in controls.VIEWS} == {"distribution", "statistics", "array", "extremes", *NO_REQUEST}
    asked = {("distribution",): ("agent.draw_nanowells", DrawNanowells()), ("array",): ("agent.nanowell_view", NanowellView(view="array")),
             ("extremes",): ("agent.nanowell_view", NanowellView(view="extremes"))}
    for test in TESTS:
        for compare, unit in ((None, "wells"),) if test["kind"] == "rare" else (("groups", "wells"), ("wells", "nanowells")):
            # Nine wells make more pairs than the page draws, so single wells are each held against one.
            asked["statistics", test["key"], unit] = "agent.test_nanowells", NanowellTest(
                test=test["key"], compare=compare, control=ONE_WELL if compare == "wells" else None)
    ctx = _open(worker, folder)
    out = {}
    with seen_at(nwc, "draw_view", of_view) as drawn, seen_at(nwc, "compose_extremes", of_extremes) as extremes:
        for what, (service, params) in asked.items():
            made = extremes if what == ("extremes",) else drawn
            made.clear()
            try:
                worker.ask(service, params)
            except Refused as why:           # a test the page cannot run either, in the page's words
                assert made[-1]["undefined"] and made[-1]["undefined"] in str(why), what
            out[what] = json.loads(json.dumps(made[-1]))
        for what in sorted(asked, key=lambda what: what[-1] == "nanowells"):       # last, since they change the page's control
            made = extremes if what == ("extremes",) else drawn
            chosen = {"stats_test": what[1], "stats_unit": what[2]} if len(what) > 1 else {}
            open_as(ctx, what[0], **chosen, **({"control": ONE_WELL} if what[-1] == "nanowells" else {}))
            made.clear()
            nwc._redraw(ctx)
            until_idle(ctx, made)
            page = as_an_answer_says(made[-1])
            out[what] = without_what_only_one_can_say(out[what])
            assert page == out[what], (what, apart(out[what], page))
    return out


def test_every_nanowell_view_and_test_is_the_pages(worker, tmp_path):
    mine, plain = _nanowells_plate(tmp_path / "mine", SAVED), _nanowells_plate(tmp_path / "plain", None)
    saved = _nanowells(worker, mine)
    fresh = _nanowells(worker, plain)
    assert [what for what in saved if saved[what] == fresh[what]] == []
    assert _nanowells(worker, mine) == saved


def test_the_check_a_person_runs_sees_a_page_that_is_not_the_agents(worker, tmp_path, monkeypatch):
    """``agent.same_as_page``, by which ``allwell_check.py`` compares: the same where nothing is wrong, and said where one is."""
    from review.features.agent import _same_as_page as check

    ctx = _open(worker, _cells_plate(tmp_path / "plain"))
    plot, test = {"plot": "Bar Plots"}, {"test": "t-test (Welch, unequal var)", "channel": "gfp", "timepoint_h": 24.0}

    def same(asked: dict) -> tuple:
        told = ctx.features.query("agent.same_as_page", ctx, asked)
        return told["same"], told["says"]

    assert same(plot) == (True, "The same marks, words and values.") and same(test) == (True, "The same numbers.")
    really = check.go_to

    def another(ctx, page):
        really(ctx, page)
        if page == "Bar Plots":
            check.draw._card(ctx, page).figure.axes[0].set_title("Something else")

    monkeypatch.setattr(check, "go_to", another)
    told, says = same(plot)
    assert told is False and "Something else" in says
    monkeypatch.setattr(check, "pairs_of", lambda _ctx, got: ([("a", "b", 0.5, None)], [("a", "b", 0.51, None)]))
    assert same(test)[0] is False


def test_a_picture_of_a_plot_can_be_made_without_its_names():
    from matplotlib.figure import Figure
    from matplotlib.text import Text

    from review.features.agent._same_as_page import picture_without_names

    fig = Figure()
    ax = fig.add_subplot()
    ax.bar([0, 1], [1, 2], label="Zorbinol")
    ax.set_xticks([0, 1], ["Zorbinol", "B01"])
    ax.set_title("Zorbinol, 24 h")
    ax.legend()
    assert picture_without_names(fig, lambda text: text.replace("Zorbinol", "group 1")).startswith(b"\x89PNG")
    words = [text.get_text() for text in fig.findobj(Text)]
    assert not [word for word in words if "Zorbinol" in word] and {"group 1", "B01", "group 1, 24 h"} <= set(words)


def test_the_check_a_person_runs_compares_every_nanowell_view_and_test(worker, tmp_path, monkeypatch):
    from review.features.nanowell import _agent_check as check
    from review.features.nanowell.statistics_compute import TEST_KEYS

    ctx = _open(worker, _nanowells_plate(tmp_path / "mine", SAVED))

    def same(asked: dict) -> tuple:
        told = ctx.features.query("agent.nanowells_same_as_page", ctx, asked)
        return told["same"], told["says"]

    asked = [*({"view": view} for view in ("distribution", "array", "extremes")), *({"test": key} for key in TEST_KEYS)]
    assert [(what, told) for what in asked if (told := same(what))[0] is not True] == []
    really = check.open_as
    # The page with another setting than the answer was made with.
    monkeypatch.setattr(check, "open_as", lambda ctx, view, **chosen: really(ctx, view, **{**chosen, "moving": 1}))
    assert same({"view": "distribution"})[0] is False
