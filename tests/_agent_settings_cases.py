"""Every setting ``draw_plot`` takes, on a real app: given in a request it does what the app's own control does.

For each setting of each plot the control the page has (or, where its page has not been opened, the one the app builds of the
same spec) is moved as a person moves it, and the state it leaves is written down as a saved plot's record. The same value
given in ``settings`` must leave that record, and the figure drawn of it must differ from the one without. The settings are
those the plot lists, so a control that is added is tried here with no edit; :data:`GIVEN` holds the value for one that a
value picked by rule says nothing about, and what must be set for it to be there or to show.

A plot takes minutes, so each has a test file of its own (``test_agent_settings_of_<plot>_app.py``), which the slow lane
deals out among its batches; :func:`every_setting_does_what_its_control_does` is what each of them runs.
``test_agent_settings_cover_the_app.py`` holds that every plot of :data:`REQUESTS` has one.
"""

from __future__ import annotations

import csv
import gc

import pytest

from agent.protocol import DrawPlot, Group, Refused
from domain.selections_format import make_selection
from tests.test_agent_draw_plot_app import GROUPS, WELLS, _dataset

REQUESTS = {
    "Bar Plots": {"timepoints_h": [0.0, 24.0, 48.0]}, "Line Graphs": {}, "Distribution": {"timepoints_h": [24.0]}, "Scatter Plot": {"channel_y": "gfp"},
    "Heat Map": {"timepoints_h": [24.0], "groups": [], "replicate_unit": "field"},
    "Response Curves": {"variable": "Dose", "timepoints_h": [24.0, 48.0], "groups": [Group(w, [w]) for w in WELLS]},
}
_LOG = "%.3f"
_OWN_CONTROLS = {"fc_control_of:zeta": "alpha", "fc_control_of:alpha": "alpha"}
_BINS, _BEES = {"show": "histogram"}, {"show": "beeswarm"}
#: Whatever the setting offers, once those set beside it are in force, that is not what it has.
ANOTHER = object()
#: ``{setting: (value, what else is set on both sides)}``, for every plot or, as ``(plot, setting)``, for one.
GIVEN: dict = {
    "plotting_on_cutoff": (100.0, {}), "plotting_metric": ("Max Intensity", {}),
    ("Distribution", "plotting_on_cutoff"): (100.0, {"threshold_line": True}),
    "smooth": (40, {"show": "violin"}), "bins": (12, _BINS), ("Distribution", "bins"): (12, {}),
    "decor_sub_split_by": ("dose", {"decor_split_by": "line"}),
    "fc_op_ctrl": ("subtract", {"fc_control": "alpha"}), "fc_op_t0": ("subtract", {"fc_baseline": "earliest"}),
    "fc_order": ("t0_first", {"fc_control": "alpha", "fc_baseline": "earliest", "fc_op_ctrl": "subtract"}),
    "fc_control": ("alpha", {}),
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
    ("Scatter Plot", "value_format"): (_LOG, {"value_labels": True, "plotting_points": "aggregate"}),
    "fc_render": ("hidden", _OWN_CONTROLS),
    "bar_rel_variable": ("other", _OWN_CONTROLS), "bar_rel_value": (ANOTHER, {**_OWN_CONTROLS, "bar_rel_variable": "other"}),
    "bar_rel_within": (["dose"], {**_OWN_CONTROLS, "bar_rel_variable": "other"}),
    **{("Bar Plots", name): (value, {"decor_colour_by": "line"}) for name, value in (
        ("legend_show", False), ("legend_font_size", 20), ("legend_loc", "lower left"))},
    **{("Response Curves", name): (value, {"series": ["line"]}) for name, value in (
        ("legend_show", False), ("legend_font_size", 20), ("legend_loc", "lower left"))},
    ("Bar Plots", "x_log"): (True, _BINS), ("Bar Plots", "x_log_base"): ("2", {**_BINS, "x_log": True}),
    ("Response Curves", "fc_control"): ("A02", {}), ("Response Curves", "fc_op_ctrl"): ("subtract", {"fc_control": "A02"}),
    ("Response Curves", "fc_op_t0"): ("subtract", {"fc_baseline": "48"}),
    ("Response Curves", "fc_order"): ("t0_first", {"fc_control": "B02", "fc_baseline": "48", "fc_op_ctrl": "subtract"}),
    ("Response Curves", "fc_render"): ("hidden", {"fc_control_of:A01": "A02", "fc_control_of:A02": "A02"}),
    **{("Bar Plots", name): (value, {"show_mode": "all_pts"}) for name, value in (
        ("marker_style", "^"), ("marker_size", 15.0), ("marker_edge_width", 4.0))},
    ("Bar Plots", "line_style"): (":", {"show": "violin"}), ("Bar Plots", "line_width"): (7.0, {"show": "violin"}),
    "hm_label_col_1": ("Words", {"grid_rows": 2, "grid_cols": 3}),
}
#: Settings with no control to move, each with a test of its own in ``test_agent_settings_app.py``.
NO_CONTROL = ("group_by", "panel_keys", "fc_control_of:", "hm_layout", "hm_wells_row_", "compare")
#: One text field a row and a column of the grid, all one spec: the first of each and the second column stand for them.
REST_OF_A_LINE = {f"hm_label_{line}_{i}" for line in ("row", "col") for i in range(2 if line == "col" else 1, 12)}
#: A setting no figure of the fixture can show, for the reason given. It must still leave what its control leaves.
SHOWS_NOTHING: dict = {
    "scale": "Fixed starts at the range the data have, and vmin and vmax then move it",
    ("Response Curves", "line_style"): "with two timepoints drawn the dashes tell them apart; the test of compare draws one",
    "layout_constrained": "each renderer already asks for this layout, so it is the one with neither switch on",
}

#: One the app never offers a figure of named groups, which an agent's always is.
NEVER = {"line_order_wells": "Well order"}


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

    doses = {"A01": 1.0, "A02": 10.0, "B01": 0.0, "B02": 1000.0}
    line = Variable("line", "Line", TEXT, "", (VariableValue("h", "HeLa"), VariableValue("k", "K562")))
    ctx.state.selection.variables = VariableSet(
        (line, Variable("dose", "Dose", NUMBER, "uM", tuple(VariableValue(w, f"{x:g}", x) for w, x in doses.items())),
         Variable("other", "Other dose", NUMBER, "uM", (VariableValue("p", "5", 5.0), VariableValue("q", "7", 7.0)))),
        {"line": {"A01": "h", "A02": "h", "B01": "k", "B02": "k"}, "dose": {w: w for w in WELLS},
         "other": {"A01": "p", "A02": "q", "B01": "p", "B02": "p"}})


@pytest.fixture
def plate(viewer_app, tmp_path):
    from review.core import cell_sets

    folder = _dataset(tmp_path / "plate", gated=True)
    _more_columns(folder)
    viewer_app._load_path(folder)
    _give_variables(viewer_app._ctx)
    viewer_app._ctx.state.heatmap.active_layout_name = "Plate (default)"        # a new layout is empty, and so is its page
    with (folder / "mini_B01.csv").open() as cells:
        cell_sets.add_set(viewer_app._ctx, [("B01", r["fov"], r["timepoint"], r["nucleus_id"]) for r in csv.DictReader(cells)],
                          name="Kept cells")
    return viewer_app._ctx, folder


def request(kind, **settings) -> DrawPlot:
    return DrawPlot(kind=kind, **{"channel": "mcherry", "groups": GROUPS, **REQUESTS[kind]}, settings=settings)


def _another(row: dict):
    """A value of *row* that is not the one it has."""
    now, kind = row["value"], row["kind"]
    if kind in ("switch", "checkbox"):
        return not now
    if kind == "multi":
        return [c.get("value") if isinstance(c, dict) else c for c in row["choices"]][-1:]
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
    from review.features.export._order_lists_view import OrderedList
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
    if setting.name.startswith("line_order_"):              # the one list a panel builds by hand
        widget = OrderedList(setting.spec.label)
        adapter = widget.bindingAdapter()
    else:
        widget, adapter = build_control(setting.spec, None, store=store)
    bound = binder.attach(setting.spec, widget, adapter)
    binder.refresh()
    bound.kept = binder
    return bound


def _move(bound, setting, given) -> None:
    """Put *given* in the control through its own widget, whose signal is what writes it."""
    from PySide6.QtWidgets import QWidget

    value = setting.read_given(given)
    if setting.name.startswith("line_order_"):              # a list put in order, then its Apply
        lists = [bound.widget, *bound.widget.findChildren(QWidget)]
        rows = next(w for w in lists if hasattr(w, "applied"))
        rows.setPairs(value)
        rows.applied.emit(value)
        return
    if setting.spec.kind == "text" and hasattr(bound.widget, "setText"):
        bound.widget.setText((setting.spec.to_text or str)(value))
        bound.widget.editingFinished.emit()
        bound.widget.returnPressed.emit()
        return
    bound.adapter.set_value(value)
    if setting.spec.kind == "multi":
        bound.widget.changed.emit(value)


def _said(record) -> dict:
    """What *record* says of the figure. Reading a figure's preferences makes an empty entry for it."""
    prefs = {k: v for k, v in (record.params.get("export_axis_prefs") or {}).items() if v}
    return {**record.params, "export_axis_prefs": prefs, "thresholds": record.thresholds}


def every_setting_does_what_its_control_does(plate, kind: str) -> None:
    from review.features.agent import _settings_pages
    from review.features.agent._draw_state import held_view
    from review.features.agent._settings import InForce
    from review.features.agent.draw import drawing

    ctx, _folder = plate
    if kind == "Heat Map":      # it takes no groups from a request, so what Rep-set avg averages over is the dataset's own
        ctx.state.selection.selections = [make_selection(name="joined", wells=["B01", "A02"])]
    wrong, right, idle, lost = [], [], [], []
    pictures: dict = {}
    with drawing(ctx, request(kind)) as d:
        page = d.page
        page.ready()
        force = InForce.on(page, {})
        rows = {row["name"]: row for g in page.settings.groups() for row in page.settings.in_group(g["group"], force.defaults)}
        plain = _said(d.record_as_set())

        def after(do, *, first: dict):
            """What *do* answers with the plain figure's state and *first* in force; the state is plain again after it."""
            with held_view(ctx, kind):
                if kind == "Response Curves":       # whether its axis is logarithmic is read off the figure
                    d.render(d.record)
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
            if name.startswith(NO_CONTROL) or name in REST_OF_A_LINE:
                continue
            if name in NEVER:
                assert "not_now" in row, f"{name} can be set after all: give it a value"
                continue
            value, others = GIVEN.get((kind, name)) or GIVEN.get(name) or (_another(row), {})
            if value is ANOTHER:
                value = _another(after(lambda: page.settings.offered()[name].described(None), first=others))  # noqa: B023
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
    wrong += [f"{name}: it changes nothing on the figure" for name in idle if not {name, (kind, name)} & SHOWS_NOTHING.keys()]
    wrong += [f"{name}: it does change the figure; take it off SHOWS_NOTHING" for name in right if (kind, name) in SHOWS_NOTHING]
    wrong += [f"{name}: a saved plot does not carry it" for name in lost]
    assert not wrong, f"{len(right)} of {len(rows)} are right, {lost} only until saved\n" + "\n".join(wrong)
    assert len(right) >= 25 and set(_settings_pages.FIELDS[kind]).isdisjoint(rows)
