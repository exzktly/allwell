"""``draw_plot``'s settings on a real app, beyond what each control does (``test_agent_settings_of_<plot>_app.py``): the values
read off a figure, what is filed, what is refused, what a control the app gains becomes, and nothing left behind.
"""

from __future__ import annotations

import csv
import dataclasses

import pytest

from agent.protocol import DrawPlot, Group, ListSettings, Refused, SavePlot
from tests._agent_settings_cases import _BINS, REQUESTS, plate, request  # noqa: F401 - plate is a fixture
from tests.test_agent_draw_plot_app import _assert_same, _dataset, _files, _leave_a_busy_view, _let_saves_run_out, _live

pytest.importorskip("PySide6")


def _ask(ctx, kind, **settings) -> dict:
    return ctx.features.query("agent.draw_plot", ctx, request(kind, **settings))["drawn"]


def _in_force(drawn, *, by="the request") -> dict:
    return {row["name"]: row["value"] for row in drawn["settings_in_force"] if row["from"] == by}


@pytest.mark.timeout(1200)
def test_a_figure_with_settings_is_saved_drawn_again_and_leaves_the_app_as_it_was(plate):
    """Over a person's busy view: the values read off the figure, what is filed, what is refused, and nothing left behind."""
    ctx, folder = plate
    draw = ctx.features.service("agent.draw_plot")
    _leave_a_busy_view(ctx)
    _let_saves_run_out()
    before, files = _live(ctx), _files(folder)

    plain = _ask(ctx, "Bar Plots")
    values = {(r["group"], r["timepoint_h"]): r["value"] for r in plain["values"]}
    assert _in_force(plain) == {} and _in_force(plain, by="the dataset") == {"plotting_on_cutoff": 86.0, "time_interval": 48.0}

    # Two that depend on each other, in either order: the same figure, and the numbers of a fold change.
    both = {"fc_op_ctrl": "subtract", "fc_control": "alpha"}
    ahead, behind = (draw(ctx, request("Bar Plots", **{n: both[n] for n in order})) for order in (both, reversed(both)))
    assert ahead["png"] == behind["png"] and ahead["drawn"]["values"] == behind["drawn"]["values"]
    fold = {(r["group"], r["timepoint_h"]): r["value"] for r in ahead["drawn"]["values"]}
    assert fold["zeta", 24.0] == pytest.approx(values["zeta", 24.0] - values["alpha", 24.0])
    assert ahead["drawn"]["normalization"] and plain["normalization"] is None
    assert set(_in_force(ahead["drawn"])) == set(both)
    _assert_same(ctx, before, "after a fold change")

    # One group's own control, and bars in an order of the request's.
    own = _ask(ctx, "Bar Plots", **{"fc_control_of:zeta": "alpha"})
    zeta = {r["timepoint_h"]: r["value"] for r in own["values"] if r["group"] == "zeta"}
    assert zeta[24.0] == pytest.approx(values["zeta", 24.0] / values["alpha", 24.0])
    turned = draw(ctx, request("Bar Plots", line_order_rsets=["alpha"]))
    assert [r["group"] for r in turned["drawn"]["values"]][0] == "alpha" != plain["values"][0]["group"]

    # A cutoff given is that figure's own: 50 too, which the app would otherwise take for its own starting one.
    for cutoff in (50.0, 120.0):
        drawn = _ask(ctx, "Bar Plots", plotting_on_cutoff=cutoff)
        assert drawn["cells_counted"]["on_cutoff"] == cutoff and _in_force(drawn) == {"plotting_on_cutoff": cutoff}
    assert ctx.state.cell_gating.thresh_frac_on["mcherry"] == 86.0

    # What does nothing on this figure is said to.
    idle = _ask(ctx, "Bar Plots", swarm_auto=False, title_size=30)["settings_in_force"]
    assert {r["name"]: r.get("changed_nothing", False) for r in idle if r["from"] == "the request"} == {
        "swarm_auto": True, "title_size": False}

    # A panel of its own, the dataset's own grouping variable, and another grid of wells.
    limits = _ask(ctx, "Line Graphs", y_lim_max={"1": 400})
    assert _in_force(limits) == {"y_lim_max": {"1": 400}}
    grouped = ctx.features.query("agent.draw_plot", ctx, DrawPlot(
        kind="Bar Plots", channel="mcherry", timepoints_h=[24.0, 48.0], settings={"group_by": "line"}))["drawn"]
    assert {g["name"]: sorted(g["wells"]) for g in grouped["groups"]} == {"HeLa": ["A01", "A02"], "K562": ["B01", "B02"]}
    grid = draw(ctx, request("Heat Map", grid_rows=1, grid_cols=2, hm_wells_row_0="B01+B02, A02", hm_label_row_0="mine"))
    assert [(sorted(r["wells"]), r["row"], r["column"]) for r in grid["drawn"]["values"]] == [(["B01", "B02"], 0, 0), (["A02"], 0, 1)]
    assert grid["drawn"]["layout"] == "Plate (default), changed"
    # The plate takes no groups from a request, so what it averages over are the dataset's own: by Line, B01 is with B02.
    alone, averaged, joined = ([r["value"] for r in _ask(
        ctx, "Heat Map", grid_rows=1, grid_cols=1, hm_wells_row_0=wells, **more)["values"]]
        for wells, more in (("B01", {}), ("B01", {"repset_avg": True}), ("B01+B02", {})))
    assert averaged == joined != alone
    _assert_same(ctx, before, "after settings of the other plots")

    _refusals(ctx, before)

    # Listing is a question: it draws, and leaves nothing.
    for kind in REQUESTS:
        listed = ctx.features.query("agent.list_settings", ctx, ListSettings(kind=kind))
        assert {"Axes", "Grid"} <= {g["group"] for g in listed["groups"]} and "settings" not in listed
    given = ctx.features.query("agent.list_settings", ctx, ListSettings(kind="Bar Plots", group="Display", settings={"show": "histogram"}))
    bins = next(s for s in given["settings"] if s["name"] == "bins")
    assert (bins["value"], bins["minimum"], bins.get("not_now")) == (30, 2, None)
    _assert_same(ctx, before, "after listing")
    _let_saves_run_out()
    assert _files(folder) == files

    # Filed as a plot that draws itself again, with what was set in its words: a grid of wells of its own too.
    for answer in (ahead, turned, grid):
        saved = ctx.features.query("agent.save_plot", ctx, SavePlot(answer["figure_id"], "mine"))
        assert saved["saved_as"] == "plot", saved["saved_as_picture_because"]
        assert "Set for this figure:" in saved["description"]


def _refusals(ctx, before) -> None:
    for kind, settings, words in (
            ("Bar Plots", {"title_siz": 30}, "Unknown setting of Bar Plots 'title_siz'. Closest: title_size"),
            ("Bar Plots", {"title_size": 900}, "title_size must be from 1 to 128, not 900."),
            ("Bar Plots", {"title_size": 30, "bins": 12}, "bins (Bins) cannot be set on this figure"),
            ("Bar Plots", {"timepoints": [24]}, "timepoints is set by the request's own timepoints_h"),
            ("Bar Plots", {"group_by": "line"}, "the request names its groups"),
            ("Bar Plots", {"axis_target": "1"}, "Give those a value for each panel instead"),
            ("Bar Plots", {"gate_names": ["a"]}, "it gives the dataset's gates other names on one figure"),
            ("Bar Plots", {"heatmap_value_format": "%.1f"}, "The cell number format is the heat map's"),
            ("Bar Plots", {"value_format": "{}", "value_labels": True}, "it is not a printf format"),
            ("Bar Plots", {"layout_tight": True, "layout_constrained": True}, "they cannot hold together"),
            ("Bar Plots", {"plotting_on_cutoff": 1e8}, "Bar Plots has nothing on it"),
            ("Distribution", {"bins": 5001}, "bins must be from 2 to 5000"),
            ("Heat Map", {"hm_wells_row_0": "A01"}, "it names 1 squares and the grid has 12 columns."),
            ("Scatter Plot", {"agg_metric_x": "Mean Intensity"}, "set plotting_points to aggregate"),
            ("Scatter Plot", {"group_label_size": 20}, "sizes the bar plot's timepoint group labels")):
        with pytest.raises(Refused) as said:
            _ask(ctx, kind, **settings)
        assert words in str(said.value), (kind, settings)
        _assert_same(ctx, before, f"after {settings} was refused")


def test_the_panels_of_line_graphs_that_draw_a_key_are_a_request_s_to_choose(plate):
    """A right-click on each panel in the app, and part of the plot that is saved."""
    ctx, _folder = plate
    before = _live(ctx)
    draw = ctx.features.service("agent.draw_plot")
    plain, keyed = draw(ctx, request("Line Graphs")), draw(ctx, request("Line Graphs", panel_keys=["frac", "n"]))
    assert _in_force(keyed["drawn"]) == {"panel_keys": ["frac", "n"]} and keyed["png"] != plain["png"]
    assert keyed["drawn"]["values"] == plain["drawn"]["values"]
    _assert_same(ctx, before, "after the keys were chosen")
    saved = ctx.features.query("agent.save_plot", ctx, SavePlot(keyed["figure_id"], "keys"))
    assert saved["saved_as"] == "plot", saved["saved_as_picture_because"]


def test_a_control_the_app_gains_is_one_an_agent_can_set(plate, monkeypatch):
    """Nothing of the agent's knows the page's controls by name: a new one is listed and set as it is, help and range too."""
    from review.features.barplot import controls

    ctx, _folder = plate
    bins = next(s for s in controls.SPECS if s.id == "bins")
    new = dataclasses.replace(bins, id="slices", label="Slices", tooltip="How finely the cells are cut.", help="", maximum=77)
    monkeypatch.setattr(controls, "SPECS", (*controls.SPECS, new))
    listed = ctx.features.query("agent.list_settings", ctx, ListSettings(kind="Bar Plots", group="Display", settings=_BINS))
    row = next(r for r in listed["settings"] if r["name"] == "slices")
    assert (row["label"], row["help"], row["maximum"]) == ("Slices", "How finely the cells are cut.", 77)
    with pytest.raises(Refused, match="slices must be from 2 to 77, not 78"):
        _ask(ctx, "Bar Plots", slices=78, **_BINS)
    assert _in_force(_ask(ctx, "Bar Plots", slices=12, **_BINS))["slices"] == 12


def test_a_curve_is_compared_with_the_one_a_request_names(viewer_app, tmp_path):
    """Two dose series of six wells, which is what a fit, and so a comparison of two, needs."""
    from review.domain.sample_variables import NUMBER, TEXT, Variable, VariableSet, VariableValue

    folder = _dataset(tmp_path / "doses", gated=True)
    rows = list(csv.DictReader((folder / "mini_B01.csv").open()))
    wells = [f"{row}{column:02d}" for row in "CD" for column in range(1, 7)]
    for i, well in enumerate(wells):
        dose, middle = 10.0 ** (i % 6 - 2), 1.0 if well[0] == "C" else 8.0
        with (folder / f"mini_{well}.csv").open("w", newline="") as out:
            writer = csv.DictWriter(out, rows[0])
            writer.writeheader()
            writer.writerows({**r, "well": well, "mcherry_mean_intensity": 100 + 400 * dose / (dose + middle)
                              + float(r["mcherry_mean_intensity"]) / 50} for r in rows)
    viewer_app._load_path(folder)
    ctx = viewer_app._ctx
    ctx.state.selection.variables = VariableSet(
        (Variable("line", "Line", TEXT, "", (VariableValue("C", "HeLa"), VariableValue("D", "K562"))),
         Variable("dose", "Dose", NUMBER, "uM", tuple(VariableValue(str(i), f"1e{i - 2}", 10.0 ** (i - 2)) for i in range(6)))),
        {"line": {w: w[0] for w in wells}, "dose": {w: str(i % 6) for i, w in enumerate(wells)}})

    def draw(**settings):
        return ctx.features.query("agent.draw_plot", ctx, DrawPlot(
            kind="Response Curves", channel="mcherry", variable="Dose", timepoints_h=[24.0],
            groups=[Group(w, [w]) for w in wells], settings={"series": ["line"], **settings}))

    with pytest.raises(Refused, match="compare .* cannot be set on this figure"):
        draw(compare="HeLa")
    plain = draw(fit_model="4pl")
    with pytest.raises(Refused, match="Unknown choice of compare 'U2OS'. Available: None, HeLa, K562."):
        draw(fit_model="4pl", compare="U2OS")
    compared = draw(fit_model="4pl", compare="HeLa")
    assert _in_force(compared["drawn"])["compare"] == "C" and compared["png"] != plain["png"]
    # With one timepoint the dashes are not what tells the timepoints apart, so they are the request's to choose.
    assert draw(fit_model="4pl", line_style=":")["png"] != plain["png"]
