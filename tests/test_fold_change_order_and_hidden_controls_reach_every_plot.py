"""The Fold change card's *Order* and *Controls: hide* do on Line Graphs and Response Curves what they do on Bar Plots.

Each page is built by its real builder and its own controls are pressed; the numbers are read off what the page draws, and
the expected ones are worked out here from the plain values the same page draws.
"""
from __future__ import annotations

import math

import pytest

from domain.selections_format import make_selection
from review.core.plot_orchestrator import redraw_app
from review.domain import sample_variables as sv
from review.domain.control_ref import ControlRef
from review.domain.fold_change import normalize_pts
from review.features.agent._draw_values import READERS
from review.features.barplot.controller import ordered_bar_keys
from tests._fold_change_page import open_row, spec_widget
from tests._minimal_shell import build_page
from tests.fixtures.mini_dataset import TIMEPOINTS, build_mini_dataset

GROUPS = {"ctl": ["A01", "A02"], "low": ["B01"], "high": ["B02"]}
SCOPE = {"Bar Plots": "bar", "Line Graphs": "line", "Response Curves": "response"}
HOURS = [hours for _label, hours in TIMEPOINTS]
RATIO, LESS = "ratio", "subtract"


def _page(qtbot, tmp_path, tab):
    ctx, *_ = build_page(qtbot, tab, build_mini_dataset(tmp_path / "plate"))
    selection = ctx.state.selection
    selection.selections = [make_selection(name=n, wells=w) for n, w in GROUPS.items()]
    selection.selected_wells = {w for wells in GROUPS.values() for w in wells}
    selection.variables = sv.VariableSet(
        variables=(sv.Variable(id="dose", name="Dose", kind=sv.NUMBER, unit="µM", values=tuple(
            sv.VariableValue(f"d{i}", f"{i + 1}", float(i + 1)) for i in range(3))),),
        assignments={"dose": {w: f"d{i}" for i, wells in enumerate(GROUPS.values()) for w in wells}})
    if tab == "Response Curves":
        ctx.state.response.x_variable_id = "dose"
        ctx.state.response.tp_selections = {f"{h:g}": True for h in HOURS}
    if tab == "Bar Plots":
        ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)      # these two lines: what the shell wires
        ctx.runtime.barplot.well_display_label = lambda well: well
        ctx.state.bar.tp_selections = {f"{h:.4g}": True for h in HOURS}
    ctx.state.plot.bar_err_kind = "sd"
    ctx.state.plot.use_sem = False
    return ctx


def _choose(ctx, spec_id: str, words: str) -> None:
    """Open the page's own Fold change row and choose *words* in its control *spec_id*."""
    combo = spec_widget(open_row(ctx, "Fold change"), spec_id)
    index = combo.findText(words)
    assert index >= 0, [combo.itemText(i) for i in range(combo.count())]
    combo.setCurrentIndex(index)
    combo.activated.emit(index)


def _values(ctx, tab) -> dict:
    redraw_app(ctx)
    return {(r["group"], r["timepoint_h"]): (r["value"], r["spread"]) for r in READERS[tab](ctx).values}


def _step(value: float, by: float, op: str) -> float:
    return value / by if op == RATIO else value - by


def _expected(plain: dict, group: str, hours: float, *, ctrl: str, t0: str, order: str) -> float:
    x, x0, c, c0 = (plain[g, h][0] for g in (group, "ctl") for h in (hours, 0.0))
    if order == "t0_first":
        return _step(_step(x, x0, t0), _step(c, c0, t0), ctrl)
    return _step(_step(x, c, ctrl), _step(x0, c0, ctrl), t0)


@pytest.mark.parametrize("tab", SCOPE)
def test_the_order_chosen_on_the_page_is_the_order_its_numbers_are_worked_out_in(qtbot, tmp_path, tab):
    ctx = _page(qtbot, tmp_path, tab)
    plot, plain = ctx.state.plot, _values(ctx, tab)
    assert plain["high", 48.0][0] - plain["low", 48.0][0] == pytest.approx(10.0)     # B02 over B01, off the fixture
    plot.fc_vs_control_on, plot.fc_control = True, ControlRef.for_replicate_set("ctl")
    plot.fc_vs_t0_on, plot.fc_baseline_tp = True, "0"
    for ctrl, t0 in ((LESS, RATIO), (RATIO, LESS), (RATIO, RATIO)):
        plot.fc_op_ctrl, plot.fc_op_t0 = ctrl, t0
        seen = {}
        for order, words in (("ctrl_first", "Control first"), ("t0_first", "Baseline first")):
            _choose(ctx, "fc_order", words)
            assert plot.fc_order == order
            seen[order] = _values(ctx, tab)
            for group in ("low", "high"):
                for hours in HOURS[1:]:
                    assert seen[order][group, hours][0] == pytest.approx(
                        _expected(plain, group, hours, ctrl=ctrl, t0=t0, order=order)), (ctrl, t0, order, group, hours)
        differ = abs(seen["ctrl_first"]["high", 48.0][0] - seen["t0_first"]["high", 48.0][0])
        assert (differ > 1e-3) == (ctrl != t0)
        # A difference from itself divides nothing: the baseline's own point is undefined, not 0 or 1.
        at_base = seen["t0_first"].get(("high", 0.0), (None, None))[0]
        assert at_base == (None if (ctrl, t0) == (RATIO, LESS) else pytest.approx({LESS: 0.0, RATIO: 1.0}[ctrl]))


def test_bars_and_lines_carry_one_number_and_one_error_bar_in_either_order(qtbot, tmp_path):
    drawn = {}
    for tab in ("Bar Plots", "Line Graphs"):
        ctx = _page(qtbot, tmp_path / SCOPE[tab], tab)
        plot = ctx.state.plot
        ctx.state.selection.selections = [make_selection(name="ctl", wells=["A01", "A02"]),
                                          make_selection(name="both", wells=["B01", "B02"])]
        plot.fc_vs_control_on, plot.fc_control = True, ControlRef.for_replicate_set("ctl")
        plot.fc_vs_t0_on, plot.fc_baseline_tp = True, "24"
        plot.fc_op_ctrl, plot.fc_op_t0 = LESS, RATIO
        for order in ("ctrl_first", "t0_first"):
            plot.fc_order = order
            drawn[tab, order] = _values(ctx, tab)
    for order in ("ctrl_first", "t0_first"):
        bars, lines = drawn["Bar Plots", order], drawn["Line Graphs", order]
        assert bars.keys() == lines.keys() and len(bars) == 6
        for key, (value, spread) in bars.items():
            assert lines[key] == (pytest.approx(value), pytest.approx(spread)), (order, key)
        assert bars["both", 24.0][1] == 0.0 < bars["both", 48.0][1]
    assert drawn["Bar Plots", "ctrl_first"]["both", 48.0] != pytest.approx(drawn["Bar Plots", "t0_first"]["both", 48.0])


def test_the_fraction_and_the_count_follow_the_order_too():
    """Each panel against its own control and its own baseline; the per-field count when that is what is drawn."""
    points = [(0.0, 10.0, 1.0, 0.2, 4, 20, 0.02, 2.0, 0.2, 0.4), (24.0, 30.0, 3.0, 0.5, 9, 20, 0.05, 6.0, 0.6, 0.9)]
    control = {name: {0.0: (a, 0.1), 24.0: (b, 0.1)} for name, a, b in (("m", 5.0, 8.0), ("f", 0.4, 0.5), ("n", 3.0, 7.0))}
    for per_field, slot in ((False, 4), (True, 7)):
        out = normalize_pts(points, control_stats=control["m"], control_frac_stats=control["f"], control_n_stats=control["n"],
                            normalize_frac_n=True, n_per_fov=per_field, use_t0=True, baseline_tp=0.0, op_ctrl=LESS,
                            op_t0=RATIO, order="t0_first")
        assert [out[1][i] for i in (1, 3, slot)] == pytest.approx(
            [30 / 10 - 8 / 5, 0.5 / 0.2 - 0.5 / 0.4, points[1][slot] / points[0][slot] - 7 / 3])
        left_alone = 7 if slot == 4 else 4
        assert out[1][left_alone] == points[1][left_alone]


def test_a_panel_without_a_control_series_is_taken_against_its_baseline_alone():
    points = [(0.0, 10.0, 1.0, 0.2, 4, 20), (24.0, 30.0, 3.0, 0.5, 9, 20)]
    out = normalize_pts(points, control_stats={0.0: (5.0, 0.1), 24.0: (8.0, 0.1)}, normalize_frac_n=True, use_t0=True,
                        baseline_tp=0.0, op_ctrl=LESS, op_t0=RATIO, order="t0_first")
    assert [out[1][i] for i in (1, 3, 4)] == pytest.approx([30 / 10 - 8 / 5, 0.5 / 0.2, 9 / 4])


def test_batch_export_s_lines_are_in_the_order_the_page_has(qtbot, tmp_path):
    from review.domain.batch_models import BarGroup
    from review.domain.fold_change import fold_change_state
    from review.domain.selections_model import active_replicate_sets
    from review.features.batch_export._line_series_runner import collect_line_series_for_group

    ctx = _page(qtbot, tmp_path, "Line Graphs")
    plot, seen = ctx.state.plot, {}
    plot.fc_vs_control_on, plot.fc_control = True, ControlRef.for_replicate_set("ctl")
    plot.fc_vs_t0_on, plot.fc_baseline_tp, plot.fc_op_ctrl, plot.fc_op_t0 = True, "0", LESS, RATIO
    group = BarGroup("G", members=list(active_replicate_sets(
        ctx.state.selection.selections, ctx.state.dataset.well_paths)))
    for plot.fc_order in ("ctrl_first", "t0_first"):
        on_page = _values(ctx, "Line Graphs")
        series = collect_line_series_for_group(ctx, group, threshold=0.0, use_sem=False, val_col=ctx.state.channel.active_val_col,
                                               fluor_gates=None, fc_state=fold_change_state(ctx))
        seen[plot.fc_order] = {(s.key, p.t): p.mean for s in series for p in s.points}
        assert len(seen[plot.fc_order]) == 9
        for key, mean in seen[plot.fc_order].items():
            assert (None if math.isnan(mean) else mean) == pytest.approx(on_page[key][0]), (plot.fc_order, key)
        assert on_page["high", 48.0][0] is not None
    assert seen["ctrl_first"]["high", 48.0] != pytest.approx(seen["t0_first"]["high", 48.0])


def test_a_control_not_measured_at_the_baseline_leaves_the_point_undefined_and_is_reported():
    points = [(0.0, 10.0, 1.0, 0.2, 4, 20), (24.0, 30.0, 3.0, 0.5, 9, 20), (48.0, 40.0, 3.0, 0.5, 9, 20)]
    missed: set[float] = set()
    out = normalize_pts(points, control_stats={24.0: (8.0, 0.1)}, use_t0=True, baseline_tp=0.0, op_ctrl=LESS,
                        op_t0=RATIO, order="t0_first", miss_sink=missed)
    assert [math.isnan(p[1]) for p in out] == [True, True, True] and missed == {0.0, 48.0}


@pytest.mark.parametrize("tab", SCOPE)
def test_a_control_hidden_from_the_plot_is_off_it(qtbot, tmp_path, tab):
    ctx = _page(qtbot, tmp_path, tab)
    plot, control, plain = ctx.state.plot, ControlRef.for_replicate_set("ctl"), _values(ctx, tab)
    plot.fc_vs_control_on, plot.fc_control_mode = True, "per_member"
    plot.fc_control_map = dict.fromkeys(GROUPS, control)
    shown = _values(ctx, tab)
    assert shown["ctl", 24.0][0] == pytest.approx(1.0)
    _choose(ctx, "fc_render", "Controls: hide from plot")
    assert plot.fc_control_render == "hidden"
    hidden = _values(ctx, tab)
    assert hidden["ctl", 24.0][0] is None
    for group in ("low", "high"):
        assert hidden[group, 24.0] == shown[group, 24.0] and hidden[group, 24.0][0] == pytest.approx(
            plain[group, 24.0][0] / plain["ctl", 24.0][0])


def test_a_hidden_control_leaves_the_curve_and_what_is_written_under_it(qtbot, tmp_path):
    from review.features.response.collect import omission_caption, collect_response

    ctx = _page(qtbot, tmp_path, "Response Curves")
    # A control with no dose of its own: named as left out while it is shown, and not once it is hidden.
    ctx.state.selection.variables.assignments["dose"].pop("A01")
    plot = ctx.state.plot
    plot.fc_vs_control_on, plot.fc_control_mode = True, "per_member"
    plot.fc_control_map = dict.fromkeys(GROUPS, ControlRef.for_replicate_set("ctl"))
    seen = {}
    for plot.fc_control_render in ("self", "hidden"):
        data = collect_response(ctx, variable_id="dose", timepoints=[24.0])
        seen[plot.fc_control_render] = ([p.member for p in data.curves[0].points], data.placed, "ctl" in omission_caption(data))
    assert seen == {"self": (["low", "high"], 2, True), "hidden": (["low", "high"], 2, False)}


def test_the_curve_says_why_a_control_less_its_own_baseline_divides_nothing(qtbot, tmp_path):
    from review.features.response.collect import collect_response

    ctx = _page(qtbot, tmp_path, "Response Curves")
    plot = ctx.state.plot
    plot.fc_vs_control_on, plot.fc_control = True, ControlRef.for_replicate_set("ctl")
    plot.fc_vs_t0_on, plot.fc_baseline_tp, plot.fc_op_ctrl, plot.fc_op_t0, plot.fc_order = True, "0", RATIO, LESS, "t0_first"
    data = collect_response(ctx, variable_id="dose", timepoints=HOURS)
    assert sorted(data.zero_control) == [("ctl", 0.0), ("high", 0.0), ("low", 0.0)] and data.control_gaps == []
