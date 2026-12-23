"""Every setting ``draw_plot`` takes, on a real app: given in a request it does what the app's own control does.

For each setting of each plot the control the page has (or, where its page has not been opened, the one the app builds of the
same spec) is moved as a person moves it, and the state it leaves is written down as a saved plot's record. The same value
given in ``settings`` must leave that record, and the figure drawn of it must differ from the one without. The settings are
those the plot lists, so a control that is added is tried here with no edit; :data:`GIVEN` holds the value for one that a
value picked by rule says nothing about, and what must be set for it to be there or to show.
"""

from __future__ import annotations

import csv
import gc

import pytest

from agent.protocol import DrawPlot, Group, ListSettings, Refused, SavePlot
from tests.test_agent_draw_plot_app import (
    GROUPS,
    WELLS,
    _assert_same,
    _dataset,
    _files,
    _leave_a_busy_view,
    _let_saves_run_out,
    _live,
)

pytest.importorskip("PySide6")

REQUESTS = {
    "Bar Plots": {}, "Line Graphs": {}, "Distribution": {"timepoints_h": [24.0]}, "Scatter Plot": {"channel_y": "gfp"},
    "Heat Map": {"timepoints_h": [24.0], "groups": [], "replicate_unit": "field"},
    "Response Curves": {"variable": "Dose", "groups": [Group(w, [w]) for w in WELLS]},
}
_LOG = "%.3f"
_BINS, _BEES = {"show": "histogram"}, {"show": "beeswarm"}
#: ``{setting: (value, what else is set on both sides)}``, for every plot or, as ``(plot, setting)``, for one.
GIVEN: dict = {
    "plotting_on_cutoff": (100.0, {}), "plotting_metric": ("Max Intensity", {}),
    ("Distribution", "plotting_on_cutoff"): (100.0, {"threshold_line": True}),
    "smooth": (40, {"show": "violin"}), "bins": (12, _BINS), ("Distribution", "bins"): (12, {}),
    "decor_sub_split_by": ("dose", {"decor_split_by": "line"}),
    "fc_op_ctrl": ("subtract", {"fc_control": "alpha"}), "fc_op_t0": ("subtract", {"fc_baseline": "earliest"}),
    "fc_order": ("t0_first", {"fc_control": "alpha", "fc_baseline": "earliest", "fc_op_ctrl": "subtract"}),
    "fc_render": ("hidden", {"fc_control_of:zeta": "alpha"}), "fc_control": ("alpha", {}),
    "bar_rel_variable": ("other", {}),
    "bar_width": (0.3, {"bar_auto": False}), "swarm_auto": (False, _BEES), "swarm_spacing": (3.0, {**_BEES, "swarm_auto": False}),
    "value_format": (_LOG, {"value_labels": True}), "heatmap_value_format": (_LOG, {}),
    "x_log_base": ("2", {"x_log": True}), "y_log_base": ("2", {"y_log": True}),
    ("Scatter Plot", "x_log_base"): ("2", {"scatter_x_log": True}), ("Scatter Plot", "y_log_base"): ("2", {"scatter_y_log": True}),
    "x_lim_min": ("1", {}), "x_lim_max": ("30", {}), "y_lim_min": ("1", {}), "y_lim_max": ("300", {}),
    "show_error": (True, {}), ("Heat Map", "stat_spread"): (False, {"show_error": True}),
    ("Heat Map", "err_kind"): ("ci95", {"show_error": True}),
    "repset_avg": (True, {"grid_rows": 1, "grid_cols": 2, "hm_wells_row_0": "B01+B02, A02"}),
    "scale": ("Fixed", {}), "vmin": ("100", {"scale": "Fixed"}), "vmax": ("300", {"scale": "Fixed"}),
    "fit_top": ("400", {"fit_model": "4pl"}), "fit_bottom": ("5", {"fit_model": "4pl"}),
    "agg_metric_x": ("Max Intensity", {"plotting_points": "aggregate"}),
    "agg_metric_y": ("Max Intensity", {"plotting_points": "aggregate"}),
    ("Scatter Plot", "stat_spread"): (False, {"plotting_points": "aggregate"}),
}
#: Settings with no control to move, each with a test of its own below.
NO_CONTROL = ("group_by", "bar_order", "fc_control_of:", "hm_layout", "hm_wells_row_")
#: A setting no figure of the fixture can show, for the reason given. It must still leave what its control leaves.
SHOWS_NOTHING: dict = {
    "layout_constrained": "each renderer already asks for this layout, so it is the one with neither switch on",
}


#: Settings the app's saved view leaves out, so a plot saved by a person loses them too. An agent's is kept as a picture.
NOT_IN_A_SAVED_PLOT: tuple = ()


def _more_columns(folder) -> None:
    """A second measured property, whose order among the wells is not that of the mean."""
    for path in folder.glob("mini_*.csv"):
        rows = list(csv.DictReader(path.open()))
        for i, row in enumerate(rows):
            for channel in ("gfp", "mcherry"):
                row[f"{channel}_max_intensity"] = 500.0 - float(row[f"{channel}_mean_intensity"]) / 2 + i % 7
        with path.open("w", newline="") as out:
            writer = csv.DictWriter(out, rows[0])
            writer.writeheader()
            writer.writerows(rows)


def _give_variables(ctx) -> None:
    from review.domain.sample_variables import NUMBER, TEXT, Variable, VariableSet, VariableValue

    doses = {"A01": 1.0, "A02": 10.0, "B01": 100.0, "B02": 1000.0}
    line = Variable("line", "Line", TEXT, "", (VariableValue("h", "HeLa"), VariableValue("k", "K562")))
    ctx.state.selection.variables = VariableSet(
        (line, Variable("dose", "Dose", NUMBER, "uM", tuple(VariableValue(w, f"{x:g}", x) for w, x in doses.items())),
         Variable("other", "Other dose", NUMBER, "uM", (VariableValue("p", "5", 5.0), VariableValue("q", "7", 7.0)))),
        {"line": {"A01": "h", "A02": "h", "B01": "k", "B02": "k"}, "dose": {w: w for w in WELLS},
         "other": {"A01": "p", "A02": "q", "B01": "p", "B02": "p"}})


@pytest.fixture
def plate(viewer_app, tmp_path):
    folder = _dataset(tmp_path / "plate", gated=True)
    _more_columns(folder)
    viewer_app._load_path(folder)
    _give_variables(viewer_app._ctx)
    return viewer_app._ctx, folder


def _request(kind, **settings) -> DrawPlot:
    return DrawPlot(kind=kind, **{"channel": "mcherry", "groups": GROUPS, **REQUESTS[kind]}, settings=settings)


def _another(row: dict):
    """A value of *row* that is not the one it has."""
    now, kind = row["value"], row["kind"]
    if kind in ("switch", "checkbox"):
        return not now
    if "choices" in row:
        values = [c.get("value") if isinstance(c, dict) else c for c in row["choices"] if not isinstance(c, dict) or "not_now" not in c]
        return next((v for v in reversed(values) if v != now), None)
    if kind == "number":
        places = row.get("decimals", 0)
        middle = round((row["minimum"] + row["maximum"]) / 2, places) if row["maximum"] < 1000 else now + 2
        return next(v for v in (middle, row["maximum"], row["minimum"]) if v != now)
    return list(reversed(now)) if isinstance(now, list) else "Words"


def _control(ctx, setting):
    """The page's own control of *setting*, else one the app's builder makes of its spec on the page's store."""
    from ui.controls.binding import Binder
    from ui.controls.build import build_control

    store = setting.source.store
    binders = [b for b in gc.get_objects() if type(b) is Binder and b.store is store] or [
        b for b in gc.get_objects() if type(b) is Binder and type(b.store) is type(store) and getattr(b.store, "ctx", None) is ctx]
    for binder in binders:
        for bound in binder.controls():
            if bound.spec.id == setting.name and bound.alive():
                return bound
    binder = Binder(store)
    widget, adapter = build_control(setting.spec, None, store=store)
    bound = binder.attach(setting.spec, widget, adapter)
    binder.refresh()
    bound.kept = binder
    return bound


def _move(bound, setting, given) -> None:
    """Put *given* in the control through its own widget, whose signal is what writes it."""
    value = setting.read_given(given)
    if hasattr(bound.widget, "applied"):                    # a list put in order, then its Apply
        bound.widget.applied.emit(value)
        return
    if setting.spec.kind == "text" and hasattr(bound.widget, "setText"):
        bound.widget.setText((setting.spec.to_text or str)(value))
        bound.widget.editingFinished.emit()
        bound.widget.returnPressed.emit()
        return
    bound.adapter.set_value(value)


def _said(record) -> dict:
    """What *record* says of the figure. Reading a figure's preferences makes an empty entry for it."""
    prefs = {k: v for k, v in (record.params.get("export_axis_prefs") or {}).items() if v}
    return {**record.params, "export_axis_prefs": prefs, "thresholds": record.thresholds}


@pytest.mark.parametrize("kind", list(REQUESTS))
def test_a_setting_does_what_the_apps_control_does(plate, kind):
    from review.features.agent import _settings_pages
    from review.features.agent._draw_state import held_view
    from review.features.agent._settings import InForce
    from review.features.agent.draw import drawing

    ctx, _folder = plate
    wrong, right, idle, lost = [], [], [], []
    pictures: dict = {}
    with drawing(ctx, _request(kind)) as d:
        page = d.page
        page.ready()
        force = InForce.on(page, {})
        rows = {row["name"]: row for g in page.settings.groups() for row in page.settings.in_group(g["group"], force.defaults)}
        plain = _said(d.record_as_set())

        def after(do, *, first: dict):
            """What *do* answers with the plain figure's state and *first* in force; the state is plain again after it."""
            with held_view(ctx, kind):
                page.ready()
                assert _said(d.record_as_set()) == plain, "the setting before this one was left in force"
                page.settings.apply(first)
                return do()

        def by_hand():
            setting = page.settings.offered()[name]
            assert setting.said() != value, "the value is the one it has"
            _move(_control(ctx, setting), setting, value)
            return d.record_as_set()

        def drawn_in_force():
            png = d.render(d.record_as_set()).png
            page.ready()
            page.settings.need_held({**others, name: value})
            return png

        for name, row in rows.items():
            if name.startswith(NO_CONTROL):
                continue
            value, others = GIVEN.get((kind, name)) or GIVEN.get(name) or (_another(row), {})
            if value is None:
                wrong.append(f"{name}: nothing to try; add it to GIVEN")
                continue
            try:
                if repr(others) not in pictures:
                    pictures[repr(others)] = after(lambda: d.render(d.record_as_set()).png, first=others)
                mine = _said(after(by_hand, first=others))
                asked = after(d.record_as_set, first={**others, name: value})
                if (theirs := _said(asked)) != mine:
                    wrong.append(f"{name} = {value!r}: (its control, the request) left "
                                 f"{str({k: (mine.get(k), theirs.get(k)) for k in mine | theirs if mine.get(k) != theirs.get(k)})[:600]}")
                # The record alone, on a page that has none of it: what the gallery and a report draw of the saved plot.
                if after(lambda: d.render(asked).png, first={}) != pictures[repr(others)]:  # noqa: B023
                    right.append(name)
                elif after(drawn_in_force, first={**others, name: value}) != pictures[repr(others)]:
                    lost.append(name)
                else:
                    idle.append(name)
            except (Refused, AssertionError) as exc:
                wrong.append(f"{name} = {value!r}: {type(exc).__name__} {str(exc)[:300]}")
    wrong += [f"{name}: it changes nothing on the figure" for name in idle if name not in SHOWS_NOTHING]
    wrong += [f"{name}: a saved plot does not carry it" for name in lost if name not in NOT_IN_A_SAVED_PLOT]
    assert not wrong, f"{len(right)} of {len(rows)} are right, {lost} only until saved\n" + "\n".join(wrong)
    assert len(right) >= 25 and set(_settings_pages.FIELDS[kind]).isdisjoint(rows)


def _ask(ctx, kind, **settings) -> dict:
    return ctx.features.query("agent.draw_plot", ctx, _request(kind, **settings))["drawn"]


def _in_force(drawn, *, by="the request") -> dict:
    return {row["name"]: row["value"] for row in drawn["settings_in_force"] if row["from"] == by}


def test_a_figure_with_settings_is_saved_drawn_again_and_leaves_the_app_as_it_was(plate):
    """Over a person's busy view: the values read off the figure, what is filed, what is refused, and nothing left behind."""
    ctx, folder = plate
    draw = ctx.features.service("agent.draw_plot")
    _leave_a_busy_view(ctx)
    _let_saves_run_out()
    before, files = _live(ctx), _files(folder)

    plain = _ask(ctx, "Bar Plots")
    values = {(r["group"], r["timepoint_h"]): r["value"] for r in plain["values"]}
    assert _in_force(plain) == {} and _in_force(plain, by="the dataset") == {"plotting_on_cutoff": 86.0}

    # Two that depend on each other, in either order: the same figure, and the numbers of a fold change.
    both = {"fc_op_ctrl": "subtract", "fc_control": "alpha"}
    ahead, behind = (draw(ctx, _request("Bar Plots", **{n: both[n] for n in order})) for order in (both, reversed(both)))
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
    turned = draw(ctx, _request("Bar Plots", bar_order=["alpha"]))
    assert [r["group"] for r in turned["drawn"]["values"]][0] == "alpha" != plain["values"][0]["group"]

    # A cutoff given is that figure's own: 50 too, which the app would otherwise take for its own starting one.
    for cutoff in (50.0, 120.0):
        drawn = _ask(ctx, "Bar Plots", plotting_on_cutoff=cutoff)
        assert drawn["cells_counted"]["on_cutoff"] == cutoff and _in_force(drawn) == {"plotting_on_cutoff": cutoff}
    assert ctx.state.cell_gating.thresh_frac_on == {"mcherry": 86.0}

    # What does nothing on this figure is said to.
    idle = _ask(ctx, "Bar Plots", swarm_auto=False, title_size=30)["settings_in_force"]
    assert {r["name"]: r.get("changed_nothing", False) for r in idle if r["from"] == "the request"} == {
        "swarm_auto": True, "title_size": False}

    # A panel of its own, the dataset's own grouping variable, and another grid of wells.
    limits = _ask(ctx, "Line Graphs", y_lim_max={"1": 400})
    assert _in_force(limits) == {"y_lim_max": {"1": 400}}
    grouped = ctx.features.query("agent.draw_plot", ctx, DrawPlot(
        kind="Bar Plots", channel="mcherry", settings={"group_by": "line"}))["drawn"]
    assert {g["name"]: sorted(g["wells"]) for g in grouped["groups"]} == {"HeLa": ["A01", "A02"], "K562": ["B01", "B02"]}
    grid = _ask(ctx, "Heat Map", grid_rows=1, grid_cols=2, hm_wells_row_0="B01+B02, A02", hm_label_row_0="mine")
    assert [(sorted(r["wells"]), r["row"], r["column"]) for r in grid["values"]] == [(["B01", "B02"], 0, 0), (["A02"], 0, 1)]
    assert grid["layout"] == "Plate (default), changed"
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

    # Filed as a plot that draws itself again, with what was set in its words.
    for answer in (ahead, turned):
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
            ("Bar Plots", {"gate_names": ["a"]}, "it renames the dataset's own gates"),
            ("Bar Plots", {"heatmap_value_format": "%.1f"}, "The cell number format is the heat map's"),
            ("Bar Plots", {"value_format": "{}", "value_labels": True}, "it is not a printf format"),
            ("Bar Plots", {"layout_tight": True, "layout_constrained": True}, "they cannot hold together"),
            ("Bar Plots", {"plotting_on_cutoff": 1e8}, "Bar Plots has nothing on it"),
            ("Distribution", {"bins": 10**9}, "bins must be from 2 to 5000"),
            ("Heat Map", {"hm_wells_row_0": "A01"}, "it names 1 squares and the grid has 12 columns."),
            ("Scatter Plot", {"agg_metric_x": "Mean Intensity"}, "set plotting_points to aggregate"),
            ("Scatter Plot", {"time_shift": 2.0}, "This feature never reads the time rescale")):
        with pytest.raises(Refused) as said:
            _ask(ctx, kind, **settings)
        assert words in str(said.value), (kind, settings)
        _assert_same(ctx, before, f"after {settings} was refused")
