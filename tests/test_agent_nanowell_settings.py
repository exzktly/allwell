"""The Nanowells page's settings, given to ``agent.draw_nanowells`` and ``agent.test_nanowells`` (``_agent_page.py``).

Each is held against the page itself: a real Nanowells page is built, its own controls are set, and what it draws or tests
is compared with the answer. The plate is built so that a setting ignored, or taken another way, gives other numbers. Its
five timepoints are unevenly spaced; the counts zigzag, so no average equals the value it replaces; B02 starts at 3 h; one
nanowell is missing at one timepoint and another at the first; and the starting cells differ between 0 h and 3 h.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell import controls  # noqa: E402
from tests._minimal_shell import load_dataset, minimal_shell  # noqa: E402
from tests.test_agent_nanowells import answer, page_state, refused  # noqa: E402
from tests import test_nanowell_page  # noqa: E402
from tests.test_nanowell_page import _loaded, _page, _write_nanowell_dataset  # noqa: E402

CONTROL, DRUG = ["A03", "A01", "A02", "A04"], ["B03", "B01", "B02"]
GROUPS = [{"name": "Drug", "wells": DRUG}, {"name": "Untreated", "wells": CONTROL}]
TPS = {"t_0": "2026-03-01T09:00:00", "t_3": "2026-03-01T12:00:00", "t_5": "2026-03-01T14:00:00",
       "t_10": "2026-03-01T19:00:00", "t_24": "2026-03-02T09:00:00"}
RINGS = 14


def zigzag(well: str, i: int, q: int) -> list[int | None]:
    """The cells of one nanowell at the five timepoints."""
    start = 6 + (q + i) % 5
    counts: list[int | None] = [start, start + 4, start + 1 + q % 3, start + 9, start + 2 + (q * 7 + i) % 6]
    if well in DRUG and q in (3, 8, 11):
        counts[4] = [70, 20, 75][(3, 8, 11).index(q)]
        counts[3] = [5, 60, 66][(3, 8, 11).index(q)]
    if q == 5:
        counts[2] = None
    if q == 6:
        counts[0] = None
    return counts


#: ``well -> timepoint -> cells per ring``.
COUNTS = {w: {tp: [zigzag(w, i, q)[t] for q in range(RINGS)] for t, tp in enumerate(TPS) if (w, tp) != ("B02", "t_0")}
          for i, w in enumerate(sorted(CONTROL + DRUG))}


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(test_nanowell_page, "STARTS", TPS)
        out = _write_nanowell_dataset(tmp_path_factory.mktemp("zigzag"), counts=COUNTS)
    (out / "persistence.json").unlink()
    return out


@pytest.fixture
def ctx(qtbot, plate):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, plate)
    return ctx


@pytest.fixture
def page(qtbot, plate, monkeypatch):
    """The Nanowells page over the same groups, as a person sees it."""
    from review.domain import plot_members
    from review.domain.batch_models import ReplicateSet

    monkeypatch.setattr(plot_members, "plot_replicate_sets",
                        lambda _ctx: [ReplicateSet(g["name"], list(g["wells"])) for g in GROUPS])
    ctx = _page(qtbot, plate)
    ctx.state.selection.selected_wells = {*CONTROL, *DRUG}
    _loaded(qtbot, ctx)
    return ctx


def put(qtbot, page, **values):
    """Set *values* with the page's own controls (``spec id -> value``), and wait for what that computes."""
    store = controls.NanowellStore(page)
    paths = {s.id: s.bind for s in controls.SPECS}
    for name, value in values.items():
        store.write(paths[name], value)
        qtbot.waitUntil(lambda: not page_state(page).computing, timeout=20000)
    return page_state(page)


def figure(ctx, settings=None, **asked) -> dict:
    return answer(ctx, "draw_nanowells", **{"groups": GROUPS, "metric": "n", "timepoint_h": 24, "settings": settings or {}, **asked})


def draw(ctx, settings=None, **asked) -> dict:
    return figure(ctx, settings, **asked)["drawn"]


def rare(ctx, settings=None, **asked) -> dict:
    return answer(ctx, "test_nanowells", **{"groups": GROUPS, "control": "Untreated", "metric": "n", "direction": "higher",
                                            "timepoint_h": 24, "settings": settings or {}, **asked})["drawn"]


def of_the_page(st) -> dict:
    """``{(group, well, timepoint): (n, median, min, max)}`` of the page's figure."""
    import numpy as np

    return {(s.group, s.well, st.model.timepoint if st.model.axis == "wells" else s.label): (
        len(s.values), *(pytest.approx(float(f(s.values))) for f in (np.median, np.min, np.max)))
        for s in st.model.swarms() if len(s.values)}


def of_the_answer(drawn: dict) -> dict:
    names = {0.0: "t_0", 3.0: "t_3", 5.0: "t_5", 10.0: "t_10", 24.0: "t_24", None: ""}
    return {(r["group"], r["well"], names[r["timepoint_h"]]): (r["nanowells"], r["median"], r["min"], r["max"])
            for r in drawn["values"] if r["nanowells"]}


#: ``name: (settings, other fields of the request, what a person sets on the page)``.
NUMBERS = {
    "moving average": ({"moving": 3}, {}, {"moving": 3}),
    "centered moving average": ({"moving_kind": True, "moving": 3}, {"timepoint_h": 10},
                                {"moving": 3, "moving_kind": True, "timepoint": "t_10"}),
    "moving average over time": ({"moving": 2, "cohort": True}, {"axis": "time", "timepoint_h": None},
                                 {"moving": 2, "cohort": True, "axis": "time"}),
    "fold change": ({}, {"metric": "count_fc"}, {"metric": "count_fc"}),
    "fold change, moving average": ({"moving": 2}, {"metric": "count_fc"}, {"metric": "count_fc", "moving": 2}),
    "fold change from a later first timepoint": ({}, {"metric": "count_fc", "first_timepoint_h": 3},
                                                 {"metric": "count_fc", "baseline": "tp:t_3"}),
    "baseline window": ({"moving": 2, "baseline_moving": 2}, {"metric": "count_fc", "first_timepoint_h": 3},
                        {"metric": "count_fc", "baseline": "tp:t_3", "moving": 2, "baseline_moving": 2}),
    "baseline each nanowell's own": ({"baseline": "First measurable"}, {"metric": "count_fc"},
                                     {"metric": "count_fc", "baseline": "first_measurable"}),
    "fixed cohort": ({"cohort": True}, {}, {"cohort": True}),
    "excluded wells": ({"excluded_wells": ["B01", "A04"]}, {}, {}),
    "another channel's metric": ({"moving": 3}, {"metric": "brightness", "channel": "GFP"}, {"metric": "brightness", "channel": "GFP", "moving": 3}),
}


@pytest.mark.parametrize("name", NUMBERS)
def test_a_setting_that_changes_the_numbers_gives_the_pages_own_figure(qtbot, ctx, page, name):
    settings, asked, on_the_page = NUMBERS[name]
    st = put(qtbot, page, **{"axis": "wells", "timepoint": "t_24", **on_the_page})
    for well in settings.get("excluded_wells", ()):
        nwc.set_well_excluded(page, well, True)
    got = draw(ctx, settings, **asked)
    assert of_the_answer(got) == of_the_page(st)
    if settings:
        assert of_the_answer(got) != of_the_answer(draw(ctx, **asked)), "the plate cannot tell this setting from none"
    assert {r["name"] for r in got["settings_in_force"]} >= set(settings)
    assert not any(r.get("changed_nothing") for r in got["settings_in_force"])


def the_pages_test(qtbot, page, monkeypatch, **values):
    """The Rare responders result the page's figure is of, once it is drawn under *values*."""
    from review.features.nanowell import _rare_controller as rc
    from review.features.nanowell.tab_view import VIEWS
    from tests.test_nanowell_rare_responders_page import _choose

    drawn: list = []
    after_draw = rc.after_draw
    monkeypatch.setattr(rc, "after_draw", lambda ctx, st, model: (drawn.append(model), after_draw(ctx, st, model)))
    st = put(qtbot, page, **values)
    page.widgets.get("_nw_view_bar").setCurrentIndex([k for k, _l in VIEWS].index("statistics"))
    _choose(page, "_nw_tp_cb", values.get("timepoint", "t_24"))
    _choose(page, "_nw_stats_test_cb", "rare")
    _choose(page, "_nw_control_cb", "Untreated")
    qtbot.waitUntil(lambda: not st.fetching and isinstance(drawn[-1], rc.RareResult), timeout=30000)
    return drawn[-1]


@pytest.mark.parametrize("name", ["moving average", "centered moving average", "fold change, moving average", "baseline window",
                                  "baseline each nanowell's own", "excluded wells"])
def test_the_exceedance_test_takes_each_setting_as_the_page_does(qtbot, ctx, page, monkeypatch, name):
    settings, asked, on_the_page = NUMBERS[name]
    for well in settings.get("excluded_wells", ()):
        nwc.set_well_excluded(page, well, True)
    want = the_pages_test(qtbot, page, monkeypatch, **{"timepoint": "t_24", **on_the_page})
    (unit,) = want.units
    got = rare(ctx, settings, **asked)
    (drug,) = got["treatments"]
    kept = want.prepared.kept
    assert drug["cutoff"]["value"] == unit.thresholds["all"]
    assert (drug["exceedance"]["p"], drug["relabeling"]["p"]) == (unit.primary.p, unit.primary.perm.p)
    assert {r["well"]: r["nanowells"] for r in drug["by_well"]} == kept.groupby("well_id").size().to_dict()
    # Beside the nanowells past it, the answer names a control well's own, which the other control wells' cutoff decides.
    assert [r["value"] for r in drug["nanowells_past_cutoff"]["listed"] if r["group"] == "Drug"] == pytest.approx(
        sorted(kept[(kept["condition"] == "Drug") & (kept["fc"] > unit.thresholds["all"])]["fc"], reverse=True))
    plain = rare(ctx, **asked)
    assert (drug["cutoff"], drug["by_well"]) != (plain["treatments"][0]["cutoff"], plain["treatments"][0]["by_well"])
    assert not any(r.get("changed_nothing") for r in got["settings_in_force"])


# ── the other tests ──────────────────────────────────────────────────────────
OTHERS = {
    "welch by group": ({"test": "welch", "compare": "groups"}, {"moving": 2}),
    "student against a control": ({"test": "student", "compare": "groups", "control": "Untreated"}, {}),
    "mann-whitney by well, a fixed cohort": ({"test": "mannwhitney", "compare": "wells", "control": "A03"}, {"cohort": True}),
    "ks by well": ({"test": "ks", "compare": "wells", "control": "B01"}, {}),
    "dunnett by well, wells excluded": ({"test": "dunnett", "compare": "wells", "control": "A03"}, {"excluded_wells": ["B02", "A01"]}),
}


@pytest.mark.parametrize("name", OTHERS)
def test_another_test_is_the_pages_own(qtbot, ctx, page, monkeypatch, name):
    """Its samples, statistic and p values are those of the page's own figure, set by its own controls."""
    asked, settings = OTHERS[name]
    for well in settings.get("excluded_wells", ()):
        nwc.set_well_excluded(page, well, True)
    from review.features.nanowell.tab_view import VIEWS

    page.widgets.get("_nw_view_bar").setCurrentIndex([k for k, _l in VIEWS].index("statistics"))
    st = put(qtbot, page, timepoint="t_24", stats_test=asked["test"],
             stats_unit={"groups": "wells", "wells": "nanowells"}[asked["compare"]],
             **{k: v for k, v in settings.items() if k != "excluded_wells"})
    nwc.set_control(page, asked.get("control", ""))
    qtbot.waitUntil(lambda: not st.computing and not st.fetching, timeout=20000)
    drawn, real = [], nwc.draw_view
    monkeypatch.setattr(nwc, "draw_view", lambda *a, **kw: drawn.append(real(*a, **kw)) or drawn[-1])
    nwc.redraw(page)
    want = drawn[-1][1]
    got = answer(ctx, "test_nanowells", **{"groups": GROUPS, "metric": "n", "timepoint_h": 24, "settings": settings, **asked})["drawn"]
    assert [(s["name"], s["n"], s["mean"]) for s in got["samples"]] == [(s.name, s.n, s.mean()) for s in want.samples]
    assert [(c["a"], c["b"], c.get("p"), c.get("value"), c.get("p_adjusted")) for c in got["comparisons"]] == [
        (c.a, c.b, *((c.p, c.stat, c.p_adj if c.adjusted else None) if c.ok else (None,) * 3)) for c in want.comparisons]
    assert got["comparisons"] and got["compares"] == asked["compare"]
    assert got["replicate_unit"] == {"groups": "well", "wells": "nanowell"}[asked["compare"]]
    assert got["control"] == asked.get("control")
    assert not any(r.get("changed_nothing") for r in got["settings_in_force"])


def test_an_overall_test_and_its_effect_sizes_are_stated(ctx):
    three = [{"name": "Drug", "wells": DRUG}, {"name": "Two", "wells": ["A03", "A01"]}, {"name": "More", "wells": ["A02", "A04"]}]
    got = answer(ctx, "test_nanowells", groups=three, metric="n", timepoint_h=24, test="welch", compare="groups")["drawn"]
    assert got["omnibus"]["test"] and got["omnibus"]["df_between"] == 2 and got["omnibus"]["p"] is not None
    computed, last = got["comparisons"][:2], got["comparisons"][2]
    assert all(c["p_adjusted"] >= c["p"] for c in computed) and computed[0]["p_adjusted"] > computed[0]["p"]
    # Two and More have two equal values each, so a t-test of them has no result, and says so in place of a p.
    assert last == {"a": "Two", "b": "More", "not_computed": "the test returned no finite result"}
    first = got["comparisons"][0]
    mean = {s["name"]: s["mean"] for s in got["samples"]}
    assert first["difference_of_means"] == pytest.approx(mean[first["a"]] - mean[first["b"]])
    assert first["difference_low"] < first["difference_of_means"] < first["difference_high"]
    assert got["report"][0].startswith("t-test (Welch") and "compares the conditions behind the groups" in got["values_are"]


def test_an_overall_test_that_cannot_be_run_says_so(ctx):
    """One well to a group leaves the groups no spread to compare."""
    lone = [{"name": "Drug", "wells": ["B01", "B03"]}, {"name": "Two", "wells": ["A03"]}, {"name": "More", "wells": ["A02"]}]
    got = answer(ctx, "test_nanowells", groups=lone, metric="n", timepoint_h=24, test="welch", compare="groups")["drawn"]
    assert list(got["omnibus"]) == ["not_run"] and got["omnibus"]["not_run"]


def other_test(ctx, **asked):
    return answer(ctx, "test_nanowells", **{"groups": GROUPS, "metric": "n", "timepoint_h": 24, **asked})["drawn"]


@pytest.mark.parametrize("asked, words", [
    ({}, "needs compare"),
    ({"direction": "higher", "control": "Untreated", "compare": "wells"}, "compare does not apply"),
    ({"test": "welch"}, "says nothing of the treatments. The page is set to wells."),
    ({"test": "welch", "compare": "groups", "direction": "higher"}, "direction is of the Rare responders test"),
    ({"test": "welch", "compare": "groups", "stratify_by": "none"}, "stratify_by is of the Rare responders test"),
    ({"test": "welch", "compare": "groups", "control": "A01"}, "Unknown control group 'A01'"),
    ({"test": "welch", "compare": "wells", "control": "Drug"}, "Unknown control well 'Drug'"),
    ({"test": "dunnett", "compare": "groups"}, "compares each sample against a control"),
])
def test_a_test_asked_for_wrongly_says_what_it_needs(ctx, asked, words):
    assert words in refused(other_test, ctx, **asked)


@pytest.mark.parametrize("wrong", ["test", "control", "unit", "timepoint", "values", "well values"])
def test_another_test_than_the_one_asked_for_is_refused(ctx, monkeypatch, wrong):
    real = nwc.draw_view

    def other(fig, view, metrics, data, **kw):
        if "values" in wrong:
            metrics = metrics[metrics["nw_q"] < 8]
        elif wrong == "unit":
            kw["stats_unit"] = "nanowells"
        elif wrong != "values":
            kw.update({"test": {"stats_test": "student"}, "control": {"control": "Drug"}, "timepoint": {"timepoint": "t_10"}}[wrong])
        return real(fig, view, metrics, data, **kw)

    asked = {"test": "welch", "compare": "wells" if wrong == "well values" else "groups",
             "groups": [{"name": "Drug", "wells": DRUG[1:]}, {"name": "Untreated", "wells": CONTROL[1:3]}]}
    other_test(ctx, **asked)
    monkeypatch.setattr(nwc, "draw_view", other)
    assert "The app tested other" in refused(other_test, ctx, **asked)


# ── what is refused, and what is said ────────────────────────────────────────
@pytest.mark.parametrize("settings, asked, words", [
    ({"movin": 3}, {}, "Unknown setting of Nanowells 'movin'"),
    ({"moving": 99}, {}, "moving must be from 1 to"),
    ({"moving": 3}, {"metric": "growth_rate", "timepoint_h": None}, "one value per nanowell"),
    ({"baseline_moving": 3}, {"metric": "count_fc"}, "Turn on the Moving average first"),
    ({"baseline": "First measurable"}, {}, "measured from a baseline"),
    ({"baseline": "First measurable"}, {"metric": "count_fc", "first_timepoint_h": 3}, "set by the request's own first_timepoint_h"),
    ({"responding": "9"}, {"responding_above": 7}, "set by the request's own responding_above"),
    ({"metric": "n"}, {}, "set by the request's own metric"),
    ({"dist_smooth": 40}, {"style": "beeswarm"}, "which draws no violins"),
    ({"dist_bins": 12}, {"style": "violin"}, "histogram"),
    ({"excluded_wells": DRUG}, {}, "Every well of 'Drug' is excluded on the Nanowells page (excluded_wells). Leave the group out"),
    ({"excluded_wells": ["H12"]}, {}, "Unknown choice of excluded_wells 'H12'"),
    ({"layer_cells": True}, {}, 'a setting of nanowell_view with view "array"'),
    ({"popout_layout": "hex"}, {}, 'nanowell_view with view "gallery"'),
    ({"moving_kind": True, "moving": 4}, {"timepoint_h": 10}, "moving was asked to be 4 and reads 3 once moving_kind is set too"),
    ({"moving_kind": True, "moving": 3, "baseline_moving": 4}, {"metric": "count_fc", "timepoint_h": 10, "first_timepoint_h": 3},
     "the baseline average is now over 3 timepoints"),
    ({"goto": "nanowell 2,0"}, {}, "nanowell_image shows nanowells by their addresses"),
    ({"decor_colour_by": "Dose"}, {}, "this dataset has no sample variables"),
])
def test_a_setting_with_no_effect_there_is_refused_in_the_apps_words(ctx, settings, asked, words):
    assert words in refused(figure, ctx, settings, **asked)


def test_a_setting_that_happens_to_change_nothing_says_so(ctx):
    """No rim of this plate was found out of focus, so how sharp one must be decides nothing."""
    rows = {r["name"]: r for r in draw(ctx, {"rim_pct": 40, "moving": 3})["settings_in_force"]}
    assert rows["rim_pct"].get("changed_nothing") is True and "changed_nothing" not in rows["moving"]


def test_the_rare_test_says_which_setting_changed_nothing(ctx):
    asked = {"metric": "count_fc", "first_timepoint_h": None, "settings": {"baseline": "First measurable"}}
    every = {"conditions": [{"field": "n", "op": "ge", "a": 0, "at": "every"}]}
    (row,) = [r for r in rare(ctx, **asked, rules=every)["settings_in_force"] if r["name"] == "baseline"]
    assert row["changed_nothing"] is True


def test_what_was_excluded_is_said_and_not_counted(ctx):
    got = draw(ctx, {"excluded_wells": ["B01", "A04"]})
    assert "Excluded, as asked: A04, B01." in got["notes"]
    assert [[w["well"] for w in g["wells"]] for g in got["nanowells"]] == [["B03", "B02"], ["A03", "A01", "A02"]]


@pytest.mark.parametrize("name", NUMBERS)
def test_what_the_dataset_has_saved_gives_what_the_same_request_would(ctx, name):
    """The other way round of :data:`NUMBERS`: the settings lie in the dataset, and the request names none of them."""
    settings, asked, on_the_page = NUMBERS[name]
    want = draw(ctx, settings, **asked)
    st = page_state(ctx)
    paths = {s.id: s.bind.split(".")[-1] for s in controls.SPECS}
    for key, value in on_the_page.items():
        setattr(st, paths[key], value)
    st.excluded_wells = list(settings.get("excluded_wells", ()))
    before = st.to_config()
    at = {k: v for k, v in asked.items() if k in ("timepoint_h", "axis")}
    got = answer(ctx, "draw_nanowells", **{"groups": GROUPS, "timepoint_h": 24, **at})["drawn"]
    assert of_the_answer(got) == of_the_answer(want)
    assert {r["name"] for r in got["settings_in_force"]} >= set(settings)
    assert all(r["from"] == "the dataset" for r in got["settings_in_force"])
    assert st.to_config() == before


def test_one_setting_of_the_request_leaves_the_saved_others_in_force(ctx):
    page_state(ctx).cohort = True
    got = draw(ctx, {"moving": 3})
    assert {(r["name"], r["from"]) for r in got["settings_in_force"]} == {("cohort", "the dataset"), ("moving", "the request")}
    assert of_the_answer(got) == of_the_answer(_after(ctx, lambda st: setattr(st, "cohort", False), {"moving": 3, "cohort": True}))


def _after(ctx, change, settings):
    change(page_state(ctx))
    return draw(ctx, settings)


def test_the_exceedance_test_says_that_it_does_not_use_a_fixed_cohort(ctx):
    from review.features.nanowell import _rare_controller as rc

    plain, got = rare(ctx), rare(ctx, {"cohort": True})
    assert rc.NOT_APPLIED in got["notes"] and rc.NOT_APPLIED not in plain["notes"]
    assert got["treatments"] == plain["treatments"]
    (row,) = got["settings_in_force"]
    assert row["name"] == "cohort"


def test_what_a_fold_change_is_measured_from_is_said(ctx):
    said = lambda *a, **kw: draw(ctx, *a, metric="count_fc", **kw)["rules"]["first_timepoint"]["is"]  # noqa: E731
    assert said({"baseline": "First measurable"}) == "each nanowell's own first timepoint at which it was measured"
    assert said(first_timepoint_h=3) == "the first timepoint asked for"
    assert "differs between these wells" in said()


# ── appearance ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("style, name, value", [("violin", "dist_smooth", 40), ("histogram", "dist_bins", 9)])
def test_the_appearance_of_the_marks_changes_the_picture_and_no_number(ctx, style, name, value):
    plain = figure(ctx, style=style)
    got = figure(ctx, {name: value}, style=style)
    assert got["png"] != plain["png"] and got["drawn"]["values"] == plain["drawn"]["values"]
    (row,) = [r for r in got["drawn"]["settings_in_force"] if r["name"] == name]
    assert row["value"] == value and "changed_nothing" not in row


@pytest.fixture
def with_variables(ctx):
    """Two sample variables, one value to a group. By dose the control comes first, and the request names it last."""
    from review.domain import sample_variables as sv

    line = sv.Variable(id="v1", name="Cell line", kind=sv.TEXT, unit="",
                       values=(sv.VariableValue("h", "HeLa", None), sv.VariableValue("u", "U2OS", None)))
    dose = sv.Variable(id="v2", name="Dose", kind=sv.TEXT, unit="",
                       values=(sv.VariableValue("lo", "low", None), sv.VariableValue("hi", "high", None)))
    ctx.state.selection.variables = sv.VariableSet(variables=(line, dose), assignments={
        "v1": {w: "h" if w in DRUG else "u" for w in DRUG + CONTROL}, "v2": {w: "hi" if w in DRUG else "lo" for w in DRUG + CONTROL}})
    return ctx


def test_color_by_and_split_by_are_the_datasets_then_the_requests_and_move_no_number(with_variables, monkeypatch):
    from review.core.decoration_specs import FIELDS

    ctx = with_variables
    given, real = [], nwc.draw_view
    monkeypatch.setattr(nwc, "draw_view", lambda *a, **kw: (given.append(kw["decoration"]), real(*a, **kw))[1])
    plain = figure(ctx)
    ctx.state.plot.colour_by_variable = "v2"                    # a person's own, saved with the dataset's view
    own = figure(ctx)
    assert given.pop().colour_name == "Dose" and own["png"] != plain["png"]
    assert [(r["value"], r["reads"], r["from"]) for r in own["drawn"]["settings_in_force"]] == [("v2", "Dose", "the dataset")]
    names = [row["name"] for g in answer(ctx, "list_settings", kind="Nanowells")["groups"] if g["group"] == "Color & split"
             for row in g["settings"]]
    color, split, then = names
    assert not given[0].inks and not given[0].bands
    got = figure(ctx, {split: "Dose", color: "Cell line", then: "Cell line"})
    asked_for = given[1]
    assert asked_for.colour_name == "Cell line" and set(asked_for.bands.values()) == {"low", "high"}
    assert set(asked_for.sub_bands.values()) == {"HeLa", "U2OS"}
    assert got["png"] != plain["png"]
    assert (plain["drawn"]["values"][0]["group"], got["drawn"]["values"][0]["group"]) == ("Drug", "Untreated"), "by band"
    order = lambda drawn: sorted((r["group"], r["well"], r["nanowells"], r["median"]) for r in drawn["values"])  # noqa: E731
    assert order(got["drawn"]) == order(plain["drawn"])
    assert {r["name"] for r in got["drawn"]["settings_in_force"]} == {color, split, then}
    assert "Choose a Split by variable first" in refused(figure, ctx, {then: "Dose"})
    assert [getattr(ctx.state.plot, name) for name in FIELDS] == ["v2", "", ""]


def test_without_sample_variables_there_is_nothing_to_color_by(ctx):
    assert "this dataset has no sample variables" in refused(figure, ctx, {"decor_colour_by": "Dose"})


# ── the subsets saved on the page ────────────────────────────────────────────
def test_a_saved_subset_narrows_what_the_request_keeps(ctx):
    from review.features.nanowell import subset_compute as ss

    st = page_state(ctx)
    st.saved_subsets = {"Near": ss.Subset((ss.Condition("ring", "le", 9.0), ss.Condition("ring", "ge", 22.0)), "any"),
                        "Many": ss.Subset((ss.Condition("n", "ge", 11.0, at="tp:t_24"),), "all")}
    kept = lambda drawn: {w["well"]: w["kept"] for g in drawn["nanowells"] for w in g["wells"]}  # noqa: E731
    unasked, near = kept(draw(ctx)), kept(draw(ctx, rules={"saved": ["Near"]}))
    got = draw(ctx, rules={"saved": ["Near", "Many"], "conditions": [{"field": "ring", "op": "ge", "a": 2}]})
    both = kept(got)
    assert all(both[w] < near[w] < unasked[w] for w in both), (both, near, unasked)
    # Ring 0 to 9 without the nanowell that has no starting count; then from ring 2 only.
    assert near["A01"] == 9 and kept(draw(ctx, rules={"saved": ["Near"], "conditions": [{"field": "ring", "op": "ge", "a": 2}]}))["A01"] == 7
    assert [(r["name"], r["match"]) for r in got["rules"]["saved"]] == [("Near", "any"), ("Many", "all")]
    assert any("(the saved subset 'Near')" in note for note in got["notes"])
    assert rare(ctx, rules={"saved": ["Near"]})["rules"]["saved"][0]["name"] == "Near"
    assert "names 'Near' twice" in refused(draw, ctx, rules={"saved": ["Near", "Near"]})
    assert "Unknown saved subset in rules.saved 'Far'. Available: Many, Near." in refused(draw, ctx, rules={"saved": ["Far"]})


# ── what can be set ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("kind, has, has_not", [
    ("Nanowells", {"moving", "cohort", "dist_smooth", "excluded_wells"}, {"layer_cells", "popout_layout", "crop_cells"}),
    ("Nanowell test", {"moving", "cohort", "excluded_wells"}, {"dist_smooth", "layer_cells"}),
    ("Nanowell array", {"layer_cells", "array_image"}, {"moving", "excluded_wells", "popout_layout", "cohort", "baseline_moving"}),
    ("Nanowell extremes", {"extremes_n", "crop_cells"}, {"moving", "layer_cells", "cohort", "baseline_moving"}),
    ("Nanowell gallery", {"popout_layout", "popout_colour", "moving", "crop_cells"}, {"layer_cells", "extremes_n"}),
])
def test_each_picture_lists_its_own_settings(ctx, kind, has, has_not):
    got = answer(ctx, "list_settings", kind=kind)
    names = {row["name"] for group in got["groups"] for row in group["settings"]}
    assert has <= names and not has_not & names, names
    assert {"metric", "channel"} <= set(got["set_by_a_field"]) and not names & set(got["set_by_a_field"])


def test_a_build_without_the_page_lists_none_of_its_settings(ctx, monkeypatch):
    monkeypatch.setattr(ctx.features, "query", lambda key, *_a, default=None, **_kw: default)
    from agent.protocol import ListSettings
    from review.features.agent.list_settings import list_settings

    assert "has no Nanowells page" in refused(list_settings, ctx, ListSettings(kind="Nanowells"))


def test_a_group_of_settings_gives_ranges_and_reasons(ctx):
    got = answer(ctx, "list_settings", kind="Nanowells", group="Smoothing")
    rows = {row["name"]: row for row in got["settings"]}
    assert rows["moving"]["minimum"] == 1 and rows["moving"]["default"] in (0, 1)
    assert "channel" in refused(answer, ctx, "list_settings", kind="Nanowells", channel="GFP")


def test_what_the_page_has_saved_is_listed_as_what_a_request_starts_from(ctx):
    page_state(ctx).moving = 5
    (row,) = [r for r in answer(ctx, "list_settings", kind="Nanowells", group="Smoothing")["settings"] if r["name"] == "moving"]
    assert (row["value"], row["default"]) == (5, 1)
    got = answer(ctx, "list_settings", kind="Nanowells", group="Smoothing", settings={"moving": 3})
    (row,) = [r for r in got["settings"] if r["name"] == "moving"]
    assert [(r["name"], r["value"]) for r in got["settings_in_force"]] == [("moving", 3)]
    assert row["value"] == 3
