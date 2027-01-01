"""``agent.draw_plot`` on a real app: what each plot states against the fixture's closed-form numbers.

One app for everything, because each costs about 40 MB that is never given back. The dataset is made so that right and
wrong answers differ: three fields a well, so wells and fields are different replicates; a saved gate and ON cutoff that
each split a group; a well with no cells at one timepoint; groups asked for against plate order.
"""

from __future__ import annotations

import base64
import copy
import csv
import io
import json
import math
import statistics

import pytest

from agent.protocol import DrawPlot, Group, Refused
from tests.fixtures.mini_dataset import CELLS_PER_TP, build_mini_dataset, cell_gfp, cell_mcherry
from review.core.selection_controller import sel_add

FLOOR, CUTOFF = 165.0, 86.0
DIMMER = 45.0
WELLS = ("A01", "A02", "B01", "B02")
#: Against plate order, and against each other's: a figure that sorted either would differ.
GROUPS = [Group("zeta", ["B02", "B01"]), Group("alpha", ["A02"])]
DOSES = {"A02": 10.0, "B01": 1.0, "B02": 1.0}


def _dataset(folder, *, gated: bool):
    build_mini_dataset(folder, n_fovs=3)
    if not gated:
        # Most of its mCherry is under 50, which is where the app starts a cutoff, so whether that is applied shows.
        for path in folder.glob("mini_*.csv"):
            rows = list(csv.DictReader(path.open()))
            for row in rows:
                row["mcherry_mean_intensity"] = float(row["mcherry_mean_intensity"]) - DIMMER
            with path.open("w", newline="") as out:
                writer = csv.DictWriter(out, rows[0])
                writer.writeheader()
                writer.writerows(rows)
        return folder
    info = json.loads((folder / "pipeline_info.json").read_text())
    info["cell_gating"] = {"fluor_gates": {"gfp": FLOOR}, "thresh_frac_on": {"mcherry": CUTOFF}}
    (folder / "pipeline_info.json").write_text(json.dumps(info))
    path = folder / "mini_A02.csv"
    rows = list(csv.DictReader(path.open()))
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, rows[0])
        writer.writeheader()
        writer.writerows(r for r in rows if r["timepoint"] != "48h")
    return folder


def _cells(well, tp, fov=None, *, floor=FLOOR):
    """``(gfp, mcherry)`` of the cells that count, from the fixture's formulas."""
    if well == "A02" and tp == 48.0 and floor is not None:
        return []
    out = []
    for f in (1, 2, 3) if fov is None else (fov,):
        for c in range(1, CELLS_PER_TP + 1):
            g, m = cell_gfp(well, tp, c) + (f - 1) * 3.0, cell_mcherry(well, tp, c) + (f - 1) * 3.0
            if floor is None or g > floor:
                out.append((g, m))
    return out


def _replicates(wells, tp, unit, **kw):
    if unit == "well":
        return [_cells(w, tp, **kw) for w in wells]
    return [_cells(w, tp, f, **kw) for w in wells for f in (1, 2, 3)]


def _expected(wells, tp, unit="well", cutoff=CUTOFF, **kw):
    """``(mean, sem, n, fraction, cells on)`` as the app defines them."""
    reps = [[m for _g, m in rep] for rep in _replicates(wells, tp, unit, **kw) if rep]
    on = [[m for m in rep if m > cutoff] for rep in reps]
    means = [statistics.fmean(r) for r in on if r]
    if not reps:
        return None, None, 0, None, None
    sem = statistics.stdev(means) / math.sqrt(len(means)) if len(means) > 1 else None
    return (statistics.fmean(means) if means else None, sem, len(means),
            statistics.fmean(len(o) / len(r) for o, r in zip(on, reps, strict=True)),
            statistics.fmean(len(o) for o in on))


def _close(got, want):
    assert (got is None) == (want is None), (got, want)
    assert got is None or got == pytest.approx(want), (got, want)


def _check_rows(drawn, tps, unit="well", **kw):
    assert [(r["group"], r["timepoint_h"]) for r in drawn["values"]] == [(g.name, t) for g in GROUPS for t in tps]
    wells = {g.name: g.wells for g in GROUPS}
    for row in drawn["values"]:
        mean, sem, n, frac, on = _expected(wells[row["group"]], row["timepoint_h"], unit, **kw)
        for key, want in (("value", mean), ("spread", sem), ("n", n), ("fraction_on", frac), ("cells_on", on)):
            _close(row[key], want)
        if unit == "well" and len(wells[row["group"]]) == 1:
            assert (row["fraction_on_spread"], row["cells_on_spread"]) == (None, None)


def _live(ctx):
    """What a request must leave as it found it."""
    from review.features.saved_plots.state import get_store
    from review.core import view_state_controller as view_state

    snap = view_state.snapshot(ctx)
    cg = ctx.state.cell_gating
    flat = {f"view.{k}": v for k, v in snap.items() if k != "tabs"} | {f"tab.{k}": v for k, v in snap["tabs"].items()}
    # Reading a figure's preferences makes an empty entry for it.
    flat["view.export_axis_prefs"] = {k: v for k, v in flat["view.export_axis_prefs"].items() if v}
    names = ("selections", "selected wells", "solo wells", "gates", "cutoffs", "starting cutoffs", "scatter",
             "scatter timepoints", "response", "layouts", "layout", "observations", "records", "reads")
    return flat | dict(zip(names, copy.deepcopy((
        ctx.state.selection.selections, sorted(ctx.state.selection.selected_wells),
        sorted(ctx.state.selection.active_solo_wells), cg.fluor_gates, cg.thresh_frac_on, cg.starting_cutoffs,
        vars(ctx.state.scatter), ctx.runtime.scatter.tp_selections, vars(ctx.state.response),
        [lay.name for lay in ctx.runtime.heatmap.layouts], ctx.state.heatmap.active_layout_name,
        ctx.state.plot.observations, [r.to_dict() for r in get_store(ctx).records], ctx.runtime.reads is None)), strict=True))


def _assert_same(ctx, before, after=""):
    now = _live(ctx)
    assert {k: (before.get(k), now.get(k)) for k in before.keys() | now.keys() if before.get(k) != now.get(k)} == {}, after


def _files(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and ".aw_parquet" not in p.parts}


def _let_saves_run_out():
    """Until every debounced save there is has been written, one asked for by a draw included."""
    import time

    from PySide6.QtWidgets import QApplication

    until = time.monotonic() + 1.5
    while time.monotonic() < until:
        QApplication.processEvents()
        time.sleep(0.02)


def _ink(png: str) -> float:
    """The share of the picture that is not its background."""
    import numpy as np
    from PIL import Image

    px = np.asarray(Image.open(io.BytesIO(base64.b64decode(png))).convert("RGB")).reshape(-1, 3)
    return float((px != px[0]).any(axis=1).mean())


def _give_doses(ctx):
    from review.domain.sample_variables import NUMBER, TEXT, Variable, VariableSet, VariableValue

    values = (VariableValue("low", "1", 1.0), VariableValue("high", "10", 10.0))
    line = Variable("line", "Line", TEXT, "", (VariableValue("h", "HeLa"),))
    ctx.state.selection.variables = VariableSet(
        (line, Variable("dose", "Dose", NUMBER, "uM", values),
         Variable("other", "Other dose", NUMBER, "uM", (VariableValue("o", "5", 5.0),))),
        {"dose": {w: "high" if x == 10.0 else "low" for w, x in DOSES.items()}, "other": {w: "o" for w in WELLS}})


def _leave_a_busy_view(ctx):
    """A person's saved view that names other groups, wells, timepoints, channels and another unit than a request does."""
    sel_add(ctx, name="zeta", wells=["A01"], replicates=None, source="user", make_current=True)
    sel_add(ctx, name="kept", wells=["A02", "B01"], replicates=None, source="user", make_current=True)
    ctx.state.selection.selections[-1]["hidden"] = True
    ctx.state.selection.selected_wells = {"A01"}
    ctx.state.selection.active_solo_wells = {"A01"}
    plot = ctx.state.plot
    plot.group_by_variable = "line"
    plot.time_scale = 2.0
    plot.use_fov_replicates = True
    plot.focus_timepoint = 48.0
    ctx.state.scatter.ch_x = "DAPI"
    ctx.state.response.channel, ctx.state.response.x_variable_id = "DAPI", "other"


def _leave_settings_that_apply(ctx):
    """What a request says nothing of, so every figure of the dataset has it."""
    from review.domain.control_ref import ControlRef

    plot = ctx.state.plot
    plot.fc_vs_control_on, plot.fc_control = True, ControlRef.legacy("alpha")
    plot.use_sem = False
    ctx.state.export_prefs.axis_prefs = {"bar": {"y_lim_min": "0", "y_lim_max": "3"}}


@pytest.fixture
def ask(viewer_app):
    ctx = viewer_app._ctx

    def _ask(kind, channel="mcherry", **params):
        return ctx.features.query("agent.draw_plot", ctx, DrawPlot(kind=kind, channel=channel, **params))
    return _ask


@pytest.mark.timeout(300)
def test_each_plot_states_what_it_drew_and_leaves_nothing_behind(viewer_app, ask, tmp_path, monkeypatch):
    gated, plain = _dataset(tmp_path / "gated", gated=True), _dataset(tmp_path / "plain", gated=False)
    ctx = viewer_app._ctx
    viewer_app._load_path(gated)

    # Nothing selected and no group: the app's own sentence, before anything is drawn.
    with pytest.raises(Refused, match="No wells selected"):
        ask("Bar Plots", timepoints_h=[24.0])

    _give_doses(ctx)
    _leave_a_busy_view(ctx)
    _let_saves_run_out()
    before, files = _live(ctx), _files(gated)

    both = {"groups": GROUPS, "timepoints_h": [24.0, 48.0]}
    told: list[bool] = []
    ctx.runtime.fov.observers.append(told.append)
    first = ask("Bar Plots", replicate_unit="well", **both)
    assert told[-1] is True, "the replicate control was left showing the request's unit"
    drawn = first["drawn"]
    assert (drawn["channel"], drawn["timepoints_h"], drawn["replicate_unit"]) == ("mcherry", [24.0, 48.0], "well")
    assert [(g["name"], sorted(g["wells"])) for g in drawn["groups"]] == [("zeta", ["B01", "B02"]), ("alpha", ["A02"])]
    _check_rows(drawn, [24.0, 48.0])
    empty = drawn["values"][-1]
    assert (empty["n"], empty["n_cells"], empty["value"], empty["cells_on"]) == (0, 0, None, None)
    assert drawn["observation"] == "cell" and drawn["nanowell_subset"] is None and drawn["normalization"] is None
    assert {(r["name"], r["value"]) for r in drawn["settings_in_force"] if r["from"] == "the dataset"} == {
        ("time_interval", 48.0), ("plotting_on_cutoff", CUTOFF)}
    counted = drawn["cells_counted"]
    assert counted["inclusion_floors"] == {"gfp": FLOOR} and counted["on_cutoff"] == CUTOFF and counted["saved"]
    assert counted["in_words"] == ["A cell counts only when its gfp is > 165.", "A cell is ON when its mcherry is > 86."]
    _assert_same(ctx, before)

    # The dataset's own replicate unit when none is asked for: fields, and it says so.
    lines = ask("Line Graphs", groups=GROUPS)
    assert lines["drawn"]["replicate_unit"] == "field"
    _check_rows(lines["drawn"], [0.0, 24.0, 48.0], "field")
    _assert_same(ctx, before)
    _check_rows(ask("Bar Plots", replicate_unit="field", **both)["drawn"], [24.0, 48.0], "field")

    spread = ask("Distribution", groups=GROUPS, timepoints_h=[24.0])
    for row, group in zip(spread["drawn"]["values"], GROUPS, strict=True):
        values = [m for w in group.wells for _g, m in _cells(w, 24.0)]
        assert (row["group"], row["n_cells"]) == (group.name, len(values))
        for key, want in (("median", statistics.median(values)), ("min", min(values)), ("max", max(values))):
            _close(row[key], want)
    assert spread["drawn"]["timepoints_h"] == [24.0] and spread["drawn"]["replicate_unit"] is None

    points = ask("Scatter Plot", channel_y="gfp", **both)
    assert (points["drawn"]["channel"], points["drawn"]["channel_y"]) == ("mcherry", "gfp")
    for row in points["drawn"]["values"]:
        wells = {g.name: g.wells for g in GROUPS}[row["group"]]
        cells = [c for w in wells for c in _cells(w, row["timepoint_h"])]
        assert row["points"] == len(cells)
        _close(row["x_median"], statistics.median(m for _g, m in cells) if cells else None)
        _close(row["y_median"], statistics.median(g for g, _m in cells) if cells else None)
    _assert_same(ctx, before)

    grid = ask("Heat Map", timepoints_h=[24.0], replicate_unit="field", settings={"hm_layout": "Plate (default)"})
    assert grid["drawn"]["layout"] == "Plate (default)" and grid["drawn"]["groups"] is None
    assert [(r["wells"], r["row"], r["column"]) for r in grid["drawn"]["values"]] == [
        (["A01"], 0, 0), (["A02"], 0, 1), (["B01"], 1, 0), (["B02"], 1, 1)]
    for row in grid["drawn"]["values"]:
        mean, sem, n, _frac, _on = _expected(row["wells"], 24.0, "field")
        _close(row["value"], mean)
        _close(row["spread"], sem)
        assert row["n"] == n
    _assert_same(ctx, before)

    curve = ask("Response Curves", variable="Dose", replicate_unit="field", **both)
    assert curve["drawn"]["variable"] == "Dose" and curve["drawn"]["unit"] == "uM"
    got = {(r["group"], r["timepoint_h"]): r for r in curve["drawn"]["values"]}
    assert set(got) == {(g.name, t) for g in GROUPS for t in (24.0, 48.0)}
    for (name, tp), row in got.items():
        wells = {g.name: g.wells for g in GROUPS}[name]
        mean, sem, n, _frac, _on = _expected(wells, tp, "field")
        _close(row["value"], mean)
        _close(row["spread"], sem)
        assert row["n"] == n and row["x"] == (DOSES[wells[0]] if mean is not None else None)
    _assert_same(ctx, before)
    _let_saves_run_out()
    assert _files(gated) == files

    for answer in (first, lines, spread, points, grid, curve):
        assert _ink(answer["png"]) > 0.02, answer["drawn"]["kind"]

    # The same request again, after five others and one whose "zeta" is another well: the same answer.
    other = ask("Bar Plots", groups=[Group("zeta", ["B02"])], timepoints_h=[24.0], replicate_unit="well")
    assert other["drawn"]["values"][0]["value"] == pytest.approx(statistics.fmean(m for _g, m in _cells("B02", 24.0) if m > CUTOFF))
    assert other["drawn"]["groups"] == [{"name": "zeta", "wells": ["B02"]}]
    assert ask("Bar Plots", replicate_unit="well", **both) == first

    # One well a square and wells as replicates: no square has a spread, and none is said to be 0.
    ones = ask("Heat Map", timepoints_h=[24.0], replicate_unit="well", settings={"hm_layout": "Plate (default)"})["drawn"]["values"]
    assert [(row["n"], row["spread"]) for row in ones] == [(_expected([w], 24.0)[2], None) for w in WELLS]
    ones = ask("Response Curves", variable="Dose", groups=GROUPS[1:], timepoints_h=[24.0], replicate_unit="well")
    assert [(row["n"], row["spread"]) for row in ones["drawn"]["values"]] == [(1, None)]
    _what_a_hold_holds(ctx, before, files, gated)

    _refusals(ctx, ask, monkeypatch, before)
    # The timepoint the page is on, where one is needed and none is named.
    assert ask("Distribution", groups=GROUPS)["drawn"]["timepoints_h"] == [48.0]
    _what_the_dataset_has_saved(ctx, ask, first, both)
    _what_the_app_would_plot(ctx, ask)

    # A dataset with nothing saved, opened after one with a gate: no gate, the cutoff the app starts at, and it says so.
    viewer_app._load_path(plain)
    bare = ask("Bar Plots", replicate_unit="well", **both)["drawn"]
    assert bare["cells_counted"]["in_words"] == [
        "This dataset has no gates, so none were applied.", "A cell is ON when its mcherry is > 50.",
        "This dataset has no ON cutoff saved for mcherry, so the one All-Well starts it at, 50, is in force."]
    assert bare["cells_counted"]["on_cutoff"] == 50.0 and not bare["cells_counted"]["saved"]
    assert bare["observation"] == "cell" and bare["replicate_unit"] == "well"
    for row in bare["values"]:
        wells = {g.name: g.wells for g in GROUPS}[row["group"]]
        mean, sem, n, frac, on = _expected(wells, row["timepoint_h"], floor=None, cutoff=50.0 + DIMMER)
        _close(row["value"], None if mean is None else mean - DIMMER)
        _close(row["spread"], sem)
        assert row["n"] == n and (row["fraction_on"], row["cells_on"]) == pytest.approx((frac, on))
        assert row["n_cells"] == 18 * len(wells)
    assert len({row["fraction_on"] for row in bare["values"]}) > 1, "the cutoff cuts some"
    assert ctx.state.cell_gating.starting_cutoffs is True


def _what_a_hold_holds(ctx, before, files, folder):
    """Nothing is written and nothing is read behind the draw, even when the body raises."""
    from review.features.agent._draw_state import held_view

    ctx.runtime.reads = reads = object() if ctx.runtime.reads is None else ctx.runtime.reads
    with pytest.raises(ZeroDivisionError), held_view(ctx, "Distribution"):
        assert ctx.runtime.reads is None
        ctx.state.selection.selections = []
        ctx.persistence.save("plot_groups")
        ctx.persistence.save("view_state")
        1 / 0  # noqa: B018
    assert ctx.runtime.reads is reads
    if before["reads"]:
        ctx.runtime.reads = None
    _let_saves_run_out()
    assert _files(folder) == files
    _assert_same(ctx, before)


def _refusals(ctx, ask, monkeypatch, before):
    """Every refusal that needs the app, with its words, and the state after each."""
    group = [Group("zeta", ["B01"])]
    for message, kind, params in (
        ("Unknown channel 'cy5'. Available: gfp, mcherry, dapi.", "Bar Plots", {"channel": "cy5", "groups": group}),
        ("Unknown channel_y 'cy5'.", "Scatter Plot", {"channel_y": "cy5", "groups": group}),
        ("Unknown well in group 'zeta' 'H12'.", "Bar Plots", {"groups": [Group("zeta", ["H12"])]}),
        ("Unknown timepoint 25.0. Available: 0.0, 24.0, 48.0.", "Bar Plots", {"groups": group, "timepoints_h": [25.0]}),
        ("Unknown numeric variable 'Line'. Available: Dose, Other dose.", "Response Curves",
         {"variable": "Line", "groups": group}),
        # A02 has no cells at 48 h, so nothing is on the figure, and the app says why in its own words.
        ("Bar Plots has nothing on it. No well has a mean intensity to draw. It is of 48 h; timepoints_h can also name 0 h, 24 h.",
          "Bar Plots", {"groups": [Group("a", ["A02"])], "timepoints_h": [48.0]}),
        ("Response Curves has nothing on it. No group has a Dose value", "Response Curves",
         {"variable": "Dose", "groups": [Group("a", ["A01"])], "timepoints_h": [24.0]}),
    ):
        with pytest.raises(Refused) as refused:
            ask(kind, **params)
        assert message in str(refused.value)
        _assert_same(ctx, before, message)

    # The app drawing something else is a refusal naming both, not an answer.
    from review.features.agent import draw

    real = draw._tab_block
    monkeypatch.setattr(draw, "_tab_block", lambda plan, have, **how: {**real(plan, have, **how), "timepoint_selections": {"0": True}})
    with pytest.raises(Refused, match="drew other timepoints: asked for 24 h, drew .*0 h"):
        ask("Bar Plots", groups=group, timepoints_h=[24.0])
    monkeypatch.setattr(draw, "_tab_block", real)

    # A draw that fails is the app's failure, and the made-up record is gone all the same.
    query = ctx.features.query
    from types import SimpleNamespace

    def broken(key, *args, **kw):
        return SimpleNamespace(reason="out of ink") if key == "saved_plots.render" else query(key, *args, **kw)
    monkeypatch.setattr(ctx.features, "query", broken)
    with pytest.raises(RuntimeError, match="Bar Plots: out of ink"):
        draw.draw_plot(ctx, DrawPlot(kind="Bar Plots", channel="gfp", groups=group, timepoints_h=[24.0]))
    monkeypatch.setattr(ctx.features, "query", query)
    _assert_same(ctx, before)

    # A build without the plot refuses it by name.
    get = ctx.features.get
    monkeypatch.setattr(ctx.features, "get", lambda name: None if name == "Heat Map" else get(name))
    with pytest.raises(Refused, match="This build of All-Well has no Heat Map. Available: Bar Plots, "):
        ask("Heat Map", timepoints_h=[24.0])
    monkeypatch.setattr(ctx.features, "get", get)

    # Long answers are cut, and the cut is counted.
    monkeypatch.setattr(draw, "MAX_ROWS", 2)
    cut = ask("Bar Plots", groups=GROUPS, timepoints_h=[0.0, 24.0, 48.0])["drawn"]
    assert len(cut["values"]) == 2 and cut["values_cut"] == 4
    monkeypatch.undo()


def _what_the_dataset_has_saved(ctx, ask, first, both):
    """Settings the request does not name are the dataset's, one at a time, and are said to be."""
    from review.domain.control_ref import ControlRef

    def figure(owner, **values):
        kept = {name: getattr(owner, name) for name in values}
        for name, value in values.items():
            setattr(owner, name, value)
        got = ask("Bar Plots", replicate_unit="well", **both)
        for name, value in kept.items():
            setattr(owner, name, value)
        return got, {r["name"] for r in got["drawn"]["settings_in_force"] if r["from"] == "the dataset"} - usual

    usual = {r["name"] for r in first["drawn"]["settings_in_force"]}
    was = {(r["group"], r["timepoint_h"]): r for r in first["drawn"]["values"]}
    plot = ctx.state.plot
    got, named = figure(plot, use_sem=False)
    assert named == {"spread_kind"} or len(named) == 1, named
    for row in got["drawn"]["values"]:
        sem = was[row["group"], row["timepoint_h"]]["spread"]
        _close(row["spread"], None if sem is None else sem * math.sqrt(row["n"]))
    got, named = figure(plot, fc_vs_control_on=True, fc_control=ControlRef.legacy("alpha"))
    now = {(r["group"], r["timepoint_h"]): r["value"] for r in got["drawn"]["values"]}
    assert now["zeta", 24.0] == pytest.approx(was["zeta", 24.0]["value"] / was["alpha", 24.0]["value"])
    assert "fc_control" in named and got["drawn"]["normalization"]
    got, named = figure(plot, bar_pool_replicates=False)
    assert {tuple(g["wells"]) for g in got["drawn"]["groups"]} == {("B01",), ("B02",), ("A02",)} and len(named) == 1
    # The same numbers, on the axis the person set.
    got, named = figure(ctx.state.export_prefs, axis_prefs={"bar": {"y_lim_min": "0", "y_lim_max": "400"}})
    assert got["png"] != first["png"] and got["drawn"]["values"] == first["drawn"]["values"]
    assert named == {"y_lim_min", "y_lim_max"}
    assert ask("Bar Plots", replicate_unit="well", **both) == first


def _what_the_app_would_plot(ctx, ask):
    """No groups asked for: the app's own members, hidden and soloed ones as the app has them, named in the answer."""
    from review.domain.plot_members import plot_replicate_sets

    ctx.state.plot.group_by_variable = ""
    members = [(rs.name, sorted(rs.wells)) for rs in plot_replicate_sets(ctx)]
    assert members and "kept" not in dict(members)
    drawn = ask("Bar Plots", "gfp", timepoints_h=[48.0])["drawn"]
    assert [(g["name"], sorted(g["wells"])) for g in drawn["groups"]] == members
    ctx.state.selection.selections = []
    ctx.state.selection.active_solo_wells = set()
    ctx.state.selection.selected_wells = {"B02", "A01"}
    drawn = ask("Bar Plots", "gfp", timepoints_h=[48.0])["drawn"]
    assert drawn["groups"] == [{"name": "A01", "wells": ["A01"]}, {"name": "B02", "wells": ["B02"]}]
    # Nothing left to plot, after figures that wrote on their axes: still the tab's sentence, not theirs.
    ctx.state.selection.selected_wells = {"H12"}
    with pytest.raises(Refused) as refused:
        ask("Bar Plots", "gfp", timepoints_h=[48.0])
    assert str(refused.value).endswith("The dataset has no group or selected well; name groups.")
    assert str(refused.value).startswith("No wells selected")
