"""An agent's figure or test, with nothing asked beyond what it needs, is what the app's own page draws or tests.

Every kind of plot and every test the app offers, from the app's own rosters, so one added later is compared here or fails here.
Each is asked of a worker, and then its page is opened in the same app as a person opens it, on a dataset with settings saved in it
and on one with none. Compared are what is on the two figures (every line, bar, dot and word), what is read off them, and the
results of the tests, each taken from the page where the page shows it.

Slow lane: one app for the plots and the tests, one for the nanowells.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from agent.protocol import (  # noqa: E402
    CompareGroups, DrawNanowells, DrawPlot, Group, NanowellTest, NanowellView, OpenDataset, Refused, jsonable)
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


# ── what is on a figure ──────────────────────────────────────────────────────
def on(fig) -> list:
    """Every mark and word of *fig* as it is seen, and the axes they are on; not where on the paper an axes lies, which the size
    decides. A hidden page is not painted by itself, and labels are thinned and marks colored as a figure is."""
    from matplotlib.collections import Collection, QuadMesh
    from matplotlib.colors import to_hex
    from matplotlib.image import AxesImage
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.text import Text

    def hexes(colours) -> list:
        return [to_hex(c, keep_alpha=True) for c in np.atleast_2d(colours)] if len(colours) else []

    def of(artist):
        if not artist.get_visible():
            return None
        if isinstance(artist, Line2D):
            return "line", _nums(artist.get_xydata()), to_hex(artist.get_color()), artist.get_marker()
        if isinstance(artist, Text):
            return ("text", " ".join(artist.get_text().split())) if artist.get_text().strip() else None
        if isinstance(artist, Patch):
            return ("patch", _nums(artist.get_path().vertices), to_hex(artist.get_facecolor(), keep_alpha=True),
                    None if artist.axes is None else _nums(_data_box(artist)))
        if isinstance(artist, AxesImage):
            return "image", _nums(artist.get_array()), _nums(artist.get_extent()), _nums(artist.get_clim())
        if isinstance(artist, Collection):
            grid = _nums(artist.get_array()) if isinstance(artist, QuadMesh) else None
            return ("collection", _nums(artist.get_offsets()), [_nums(p.vertices) for p in artist.get_paths()][:50],
                    hexes(artist.get_facecolor()), grid)
        return None

    for _until_it_settles in range(6):
        fig.canvas.draw()
    out = [found for a in fig.texts if (found := of(a))]
    for ax in fig.axes:
        marks = [found for a in (*ax.get_children(), *(ax.get_legend().get_texts() if ax.get_legend() else ()))
                 if (found := of(a))]
        out.append((*(" ".join(label.split()) for label in (ax.get_xlabel(), ax.get_ylabel())), _nums(ax.get_xlim()), _nums(ax.get_ylim()), ax.get_yscale(),
                    [t.get_text() for t in ax.get_xticklabels()], marks))
    return out


def _data_box(patch):
    corners = patch.get_patch_transform().transform(patch.get_path().vertices)
    return np.concatenate([corners.min(axis=0), corners.max(axis=0)])


def _nums(values):
    """To six digits, a mark of no value being ``None``."""
    array = np.ma.filled(np.ma.asarray(values, dtype=float), np.nan)
    return [None if np.isnan(v) else float(f"{v:.6g}") for v in array.ravel()]


def differ(agent: list, page: list) -> str:
    """Where the two first differ, or ``""``."""
    def walk(a, b, at):
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b):
            return next((said for i, (x, y) in enumerate(zip(a, b)) if (said := walk(x, y, [*at, i]))), "")
        return "" if a == b else f"at {at}: the agent has {str(a)[:400]}, the page {str(b)[:400]}"
    return walk(agent, page, [])


@contextmanager
def seen_at(module, name: str, look: Callable):
    """What *look* finds each time *module*'s *name* has run, with its arguments and its result."""
    real, found = getattr(module, name), []

    def spied(*args, **kwargs):
        got = real(*args, **kwargs)
        found.append(look(got, *args, **kwargs))
        return got

    setattr(module, name, spied)
    try:
        yield found
    finally:
        setattr(module, name, real)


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


def _go_to(ctx, page: str) -> None:
    from review.core.headless_session import settle
    from review.persistence import view_state

    view_state._activate_tab(ctx, page)
    settle(ctx)


def _with_a_view(worker, folder: Path) -> Path:
    """*folder* with a view saved in it that has something other than the app's own in every page's settings."""
    from review.core import channel_state_controller as csc
    from review.features.stats.controller import TESTS
    from review.persistence import view_state

    ctx = _open(worker, folder)
    for kind in (*ctx.features.sub_leaves("Plotting"), "Statistics"):
        _go_to(ctx, kind)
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
        _go_to(ctx, kind)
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
    import allwell_agent

    return allwell_agent.Worker(build=lambda: viewer_app)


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

    _go_to(ctx, "Statistics")
    out = {}
    for channel in ("gfp", RATIO):
        for spec in controller.TESTS:
            out[spec["label"], channel] = _tested(worker, ctx, controller, spec, channel)
    return out


def _tested(worker, ctx, controller, spec: dict, channel: str) -> list:
    from review.domain.batch_models import BarGroup
    from review.features.agent import _other_tests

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
    with seen_at(_other_tests, "_run", lambda got, *_a, **_k: got) as agents:
        got = worker.ask("agent.compare_groups", asked)
    with seen_at(controller, "other_test", lambda got, *_a, **_k: got) as pages:
        stats = ctx.state.feature_slice("stats")
        stats.set_groups([BarGroup(n, solo_wells=list(w)) for n, w in of_wells.items()])
        controller.stats_update_tp_menu(ctx)
        stats.timepoint, stats.test, stats.statistic = "24", spec["label"], "Mean (above threshold)"
        stats.channel = next(o for o in controller.channel_options(ctx)
                             if ctx.state.channel.label_to_channel_key.get(o, o).lower() == channel)
        for name, value in page.items():
            setattr(stats, name, value)
        stats.runs.clear()
        ctx.widgets.get("_stats_run_btn").click()
    report = ctx.widgets.get("_stats_result_text").toPlainText()
    if spec["kind"] in ("pairwise", "ks"):
        assert not pages + agents
        mine = [(r["a"], r["b"], r["p"], r["p_adjusted"]) for r in got["comparisons"]]
        theirs = [(r["a"], r["b"], r["p"], r["p_adj"] if r["p_adj_applied"] else None) for r in stats.latest_run()]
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


def said_by(model) -> object:
    """What *model*, a result the page draws from, holds: every field, table and number in it."""
    import dataclasses

    import pandas as pd

    if dataclasses.is_dataclass(model) and not isinstance(model, type):
        return {f.name: said_by(getattr(model, f.name)) for f in dataclasses.fields(model)}
    if isinstance(model, pd.DataFrame):
        return {str(c): said_by(model[c].tolist()) for c in model}
    if isinstance(model, np.ndarray):
        return said_by(model.tolist())
    if isinstance(model, dict):
        return {str(k): said_by(v) for k, v in model.items()}
    if isinstance(model, (list, tuple, set, frozenset)):
        return [said_by(v) for v in (sorted(model) if isinstance(model, (set, frozenset)) else model)]
    if isinstance(model, (float, np.floating)):
        return None if np.isnan(model) else float(f"{model:.9g}")
    return model.item() if isinstance(model, np.generic) else model if isinstance(model, (int, str, bool, type(None))) else type(model).__name__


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


def _nanowell_page(ctx, view: str, **settings) -> None:
    """The page as a person has it who chose *view* and gave *settings* there."""
    from review.core.headless_session import settle
    from review.features.nanowell import controls

    _go_to(ctx, "Nanowells")
    bar = ctx.widgets.get("_nw_view_bar")
    bar.setCurrentIndex([key for key, _label in controls.VIEWS].index(view))
    store = controls.NanowellStore(ctx)
    paths = {s.id: s.bind for s in controls.SPECS}
    _until_idle(ctx, True)
    for name, value in settings.items():
        store.write(paths[name], value)
    settle(ctx)
    _until_idle(ctx, True)


def _until_idle(ctx, drawn) -> None:
    """Until the page has read and computed all it has to, and something is in *drawn*."""
    import time

    from PySide6.QtWidgets import QApplication

    st, until = ctx.state.feature_slice("nanowell"), time.monotonic() + 60
    while st.metrics is None or st.computing or st.fetching or not drawn:
        assert time.monotonic() < until, (st.load_error, st.computing, st.fetching)
        QApplication.processEvents()
        time.sleep(0.01)


def _nanowells(worker, folder: Path) -> dict:
    """Each view and each test, asked for and then on the page: ``{what: what the page's own drawing made of it}``."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell import controls
    from review.features.nanowell._rare_controller import NOT_APPLIED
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

    def of_view(got, *_args, layers=None, **_more):
        # Of an array, what it shows and its layers: how much of the plate is in view follows the shape of the figure.
        return said_by(got[1] if layers is None else (got[1].scene, got[1].label, got[1].look_only, layers))

    def of_extremes(got, *_args, **_more):
        return said_by(got)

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
            _nanowell_page(ctx, what[0], **chosen, **({"control": ONE_WELL} if what[-1] == "nanowells" else {}))
            made.clear()
            nwc._redraw(ctx)
            _until_idle(ctx, made)
            page = made[-1]
            # The page names its button for bringing a well back, which an answer has no use for.
            words = json.dumps(page).replace("Excluded on this page: B01 (restore from Excluded on the band).",
                                             "Excluded, as saved on the Nanowells page: B01.")
            page = json.loads(words)
            # An answer says of a setting that a test does not use it, which the page says in Details.
            out[what] = json.loads(json.dumps(out[what]).replace(f"{NOT_APPLIED} ", ""))
            assert page == out[what], (what, _apart(out[what], page))
    return out


def _apart(a, b, at="") -> str:
    if isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys():
        return next((said for k in a if (said := _apart(a[k], b[k], f"{at}.{k}"))), "")
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return next((said for i, (x, y) in enumerate(zip(a, b)) if (said := _apart(x, y, f"{at}[{i}]"))), "")
    return "" if a == b else f"{at}: the agent's {str(a)[:300]}, the page's {str(b)[:300]}"


def test_every_nanowell_view_and_test_is_the_pages(worker, tmp_path):
    mine, plain = _nanowells_plate(tmp_path / "mine", SAVED), _nanowells_plate(tmp_path / "plain", None)
    saved = _nanowells(worker, mine)
    fresh = _nanowells(worker, plain)
    assert [what for what in saved if saved[what] == fresh[what]] == []
    assert _nanowells(worker, mine) == saved
