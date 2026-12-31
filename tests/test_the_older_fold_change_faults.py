"""Six older faults of Fold change, each against the numbers worked out from the plate's own cells.

The Bar tab, Batch Export's bars and Line Graphs are read at the same settings. The plates are written from a rule
``(well, timepoint, field, cell) -> intensity or None``, so a test states exactly what each well holds: A01 is the
control, and a cell is ON above :data:`CUT`.
"""
from __future__ import annotations

import csv
import math

import numpy as np
import pytest

from domain.selections_format import make_selection
from review.domain import fold_change as fc
from review.domain.batch_models import BarGroup, ReplicateSet
from review.domain.control_ref import ControlRef
from review.features.barplot.collect import collect_bar_items, collect_bar_items_for_group
from review.features.barplot.controller import ordered_bar_keys
from review.features.lineplot.controller import collect_line_series
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.mini_dataset import build_mini_dataset

CUT = 30.0
TPS = [0.0, 24.0, 48.0]
WELLS = ["A01", "A02", "B01", "B02"]


def _plate(dest, rule, *, n_fovs: int = 2):
    plate = build_mini_dataset(dest, n_fovs=n_fovs)
    for well in WELLS:
        path = plate / f"mini_{well}.csv"
        with path.open(newline="") as fh:
            rows = list(csv.DictReader(fh))
        kept = []
        for row in rows:
            value = rule(well, int(row["timepoint"][:-1]), int(row["fov"]), int(row["nucleus_id"]))
            if value is not None:
                row["gfp_mean_intensity"] = value
                kept.append(row)
        with path.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(kept)
    return plate


def _values(plate, well: str, t: int) -> list[float]:
    with (plate / f"mini_{well}.csv").open(newline="") as fh:
        return [float(r["gfp_mean_intensity"]) for r in csv.DictReader(fh) if r["timepoint"] == f"{t}h"]


@pytest.fixture
def shell(qtbot, tmp_path):
    """``shell(rule, groups=(), wells=(…), **plot settings) -> (ctx, plate, batch group)``. vs control A01, ratio."""
    built = []

    def make(rule, *, groups=(), wells=("A01", "A02"), n_fovs=2, **settings):
        plate = _plate(tmp_path / f"p{len(built)}", rule, n_fovs=n_fovs)
        ctx, window = minimal_shell(qtbot)
        built.append(window)
        window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
        load_dataset(ctx, plate)
        ctx.state.cell_gating.thresh_frac_on["gfp"] = CUT
        ctx.state.selection.selections = [make_selection(name=n, wells=w) for n, w in groups]
        ctx.state.selection.selected_wells = set(wells)
        ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
        ctx.runtime.barplot.well_display_label = lambda well: well
        plot = ctx.state.plot
        plot.use_sem, plot.fc_vs_control_on, plot.fc_control = True, True, ControlRef.for_well("A01")
        for name, value in settings.items():
            setattr(plot, name, value)
        group = BarGroup("g", members=[ReplicateSet(n, w) for n, w in groups], solo_wells=[] if groups else list(wells))
        return ctx, plate, group

    return make


def _tab(ctx) -> dict:
    return {(i.key, i.tp): i for i in collect_bar_items(ctx, TPS)[1]}


def _batch(ctx, group) -> dict:
    items = collect_bar_items_for_group(
        ctx, group, TPS, val_col="gfp_mean_intensity", threshold=CUT, use_sem=True,
        per_fov_spread=ctx.state.plot.use_fov_replicates, fc_state=fc.fold_change_state(ctx))
    return {(i.key, i.tp): i for i in items}


def _line(ctx) -> dict:
    series = collect_line_series(ctx, threshold=CUT, use_sem=True, include_cdf=False)[0]
    return {(s.key, p.t): p for s in series for p in s.points}


def _three(point) -> tuple:
    return point.mean, point.frac, point.n_above


# ── 1. A control with cells but none ON blanks only the panel it has no value for ────────────────


def _control_off_at_48(well, t, fov, cell):
    if well == "A01" and t == 48:
        return 10
    if well == "B01":
        return 45 + 9 * cell + t // 12 if cell < 4 + fov else 12     # ON cells differ by field
    return 20 + 10 * cell + t // 12 + (5 if well == "A02" else 0)


@pytest.mark.parametrize("groups", [(), (("ctl", ["A01"]), ("set", ["A02", "B01"]))], ids=["wells", "sets"])
@pytest.mark.parametrize("baseline", [False, True], ids=["control", "control+baseline"])
def test_a_control_with_no_on_cell_keeps_the_fraction_and_events_line_graphs_draws(shell, groups, baseline):
    ctx, plate, group = shell(_control_off_at_48, groups=groups, wells=("A01", "A02", "B01"), fc_op_ctrl="subtract",
                              fc_vs_t0_on=baseline, fc_op_t0="subtract", fc_baseline_tp="24")
    member = "set" if groups else "B01"
    tab, batch, line = _tab(ctx), _batch(ctx, group), _line(ctx)
    wells = dict(groups).get(member, [member])
    on = {t: [sum(v > CUT for v in _values(plate, w, t)) for w in wells] for t in (24, 48)}
    frac = {t: np.mean([sum(v > CUT for v in _values(plate, w, t)) / len(_values(plate, w, t)) for w in wells])
            for t in (24, 48)}
    off = {t: sum(v > CUT for v in _values(plate, "A01", t)) for t in (24, 48)}
    want_frac = frac[48] - 0.0
    want_n = np.mean(on[48]) - 0.0
    if baseline:    # each against its baseline at 24 h, itself less the control there
        want_frac -= frac[24] - off[24] / len(_values(plate, "A01", 24))
        want_n -= np.mean(on[24]) - off[24]
    for bars in (tab, batch):
        bar = bars[member, 48.0]
        assert math.isnan(bar.mean) and not bar.has_mean and bar.spread == 0.0
        assert bar.frac == pytest.approx(want_frac) and bar.has_frac
        assert bar.n_above == pytest.approx(want_n)
        assert (bar.frac, bar.n_above) == pytest.approx((line[member, 48.0].frac, line[member, 48.0].n_above))
        assert math.isfinite(bars[member, 24.0].mean)     # the control has a mean there
    assert math.isnan(line[member, 48.0].mean)


@pytest.mark.parametrize("groups", [(), (("ctl", ["A01"]), ("set", ["A02", "B01"]))], ids=["wells", "sets"])
def test_under_a_ratio_the_control_with_no_on_cell_still_divides_nothing(shell, groups):
    """Its fraction and events are 0, which no ratio can be taken over."""
    ctx, _plate_dir, group = shell(_control_off_at_48, groups=groups, wells=("A01", "A02", "B01"))
    member = "set" if groups else "B01"
    for bars in (_tab(ctx), _batch(ctx, group)):
        assert all(math.isnan(v) for v in _three(bars[member, 48.0]))


def test_a_control_that_names_nothing_loaded_blanks_all_three(shell):
    ctx, _plate_dir, group = shell(_control_off_at_48, fc_control=ControlRef.for_well("H12"), fc_vs_t0_on=True)
    for bars in (_tab(ctx), _batch(ctx, group)):
        bar = bars["A02", 48.0]
        assert all(math.isnan(v) for v in _three(bar)) and bar.baseline_ts == (None, None, None)


# ── 2. The cells of a violin, beeswarm or histogram, with both axes on ──────────────────────────


def _moving_control(well, t, fov, cell):
    """Every well differs at every timepoint, the control by a factor of its own; all cells ON but one of B01's."""
    if well == "B01" and cell == 1:
        return 7
    return {"A01": 40 + t // 4, "A02": 55 + t, "B01": 70 + t // 2, "B02": 90 + t // 3}[well] + 3 * cell + fov


def _cells_mean(ctx, plate, well: str, t: int, *, scale_for) -> float | None:
    spec = scale_for(well, float(t))
    if spec.missing:
        return None
    on = np.array([v for v in _values(plate, well, t) if v > CUT])
    return float(np.mean(fc.apply_cell_scale(on, spec)))


def _cell_scale(ctx, *wells):
    from review.core.channel_state_controller import get_all_fluor_gates

    plot, state = ctx.state.plot, fc.fold_change_state(ctx)
    control = state.control
    return fc.build_cell_scaling(
        ctx, list(wells), fc_state=state, threshold=ctx.state.cell_gating.thresh_frac_on["gfp"], val_col="gfp_mean_intensity", use_sem=True,
        per_fov_spread=plot.use_fov_replicates, fluor_gates=get_all_fluor_gates(ctx),
        op_ctrl=plot.fc_op_ctrl, op_t0=plot.fc_op_t0, order=plot.fc_order,
        baseline_tp=fc.parse_baseline_tp(ctx), control_by_member={w: control for w in wells})


def _mean_on(plate, well, t) -> float:
    return float(np.mean([v for v in _values(plate, well, t) if v > CUT]))


@pytest.mark.parametrize("order", ["ctrl_first", "t0_first"])
@pytest.mark.parametrize("op_t0", ["ratio", "subtract"])
@pytest.mark.parametrize("op_ctrl", ["ratio", "subtract"])
def test_with_both_axes_the_cells_mean_is_the_wells_bar(shell, order, op_ctrl, op_t0):
    ctx, plate, _group = shell(_moving_control, wells=("A01", "A02", "B01"), fc_vs_t0_on=True, fc_baseline_tp="24",
                               fc_op_ctrl=op_ctrl, fc_op_t0=op_t0, fc_order=order)
    scale_for = _cell_scale(ctx, "A02", "B01")
    bars = _tab(ctx)
    for well in ("A02", "B01"):
        x, xb = _mean_on(plate, well, 48), _mean_on(plate, well, 24)
        c, cb = _mean_on(plate, "A01", 48), _mean_on(plate, "A01", 24)

        def step(a, b, op):
            return a / b if op == "ratio" else a - b

        if order == "ctrl_first":
            want = step(step(x, c, op_ctrl), step(xb, cb, op_ctrl), op_t0)
        else:
            want = step(step(x, xb, op_t0), step(c, cb, op_t0), op_ctrl)
        got = _cells_mean(ctx, plate, well, 48, scale_for=scale_for)
        assert c != cb and x != xb
        assert got == pytest.approx(want), well
        assert got == pytest.approx(bars[well, 48.0].mean), well


def test_a_raw_zero_baseline_is_usable_once_the_control_is_subtracted_from_it(shell):
    def rule(well, t, fov, cell):
        if well == "A02" and t == 24:
            return 0
        return _moving_control(well, t, fov, cell)

    ctx, plate, _group = shell(rule, fc_vs_t0_on=True, fc_baseline_tp="24", fc_op_ctrl="subtract")
    ctx.state.cell_gating.thresh_frac_on["gfp"] = -1.0
    bar = collect_bar_items(ctx, TPS)[1]
    got = {(i.key, i.tp): i.mean for i in bar}["A02", 48.0]
    spec = _cell_scale(ctx, "A02")("A02", 48.0)
    assert not spec.missing
    assert spec.t0_mean == pytest.approx(-np.mean(_values(plate, "A01", 24)))
    assert np.mean(fc.apply_cell_scale(np.array(_values(plate, "A02", 48)), spec)) == pytest.approx(got)


@pytest.mark.parametrize("order", ["ctrl_first", "t0_first"])
def test_a_control_with_no_value_at_the_baseline_leaves_the_cells_as_it_leaves_the_bar(shell, order):
    """Control first takes the baseline at a timepoint the control has; Baseline first cannot, and draws nothing."""
    def rule(well, t, fov, cell):
        return 10 if well == "A01" and t == 24 else _moving_control(well, t, fov, cell)

    ctx, plate, _group = shell(rule, fc_vs_t0_on=True, fc_baseline_tp="24", fc_op_t0="subtract", fc_order=order)
    spec = _cell_scale(ctx, "A02")("A02", 48.0)
    bar = _tab(ctx)["A02", 48.0]
    if order == "t0_first":
        assert spec.missing and math.isnan(bar.mean)
        return
    assert not spec.missing and spec.baseline_t == 0.0 == bar.baseline_ts[0]
    assert _cells_mean(ctx, plate, "A02", 48, scale_for=_cell_scale(ctx, "A02")) == pytest.approx(bar.mean)


@pytest.mark.parametrize("order", ["ctrl_first", "t0_first"])
def test_a_stacked_divisor_of_zero_blanks_the_cells(shell, order):
    """The control moves exactly as A02 does, or not at all: the divisor of the second step is zero."""
    def rule(well, t, fov, cell):
        if order == "t0_first" and well == "A01":
            return 40 + 3 * cell + fov                      # C(t) - C(b) == 0, the divisor under a ratio
        if order == "ctrl_first" and t == 24 and well in ("A01", "A02"):
            return 50 + 3 * cell + fov                      # X(b) - C(b) == 0
        return _moving_control(well, t, fov, cell)

    ctx, _plate_dir, _group = shell(
        rule, fc_vs_t0_on=True, fc_baseline_tp="24", fc_order=order,
        fc_op_ctrl="ratio" if order == "t0_first" else "subtract",
        fc_op_t0="subtract" if order == "t0_first" else "ratio")
    assert _cell_scale(ctx, "A02")("A02", 48.0).missing
    assert math.isnan(_tab(ctx)["A02", 48.0].mean)


# ── 3. A subtracted difference that is only rounding error is zero ─────────────────────────────


def _same_mean_other_order(well, t, fov, cell):
    """At 0 h A02 holds the control's values in another order and one more of their mean: equal means, not equal bits."""
    if t == 0 and well in ("A01", "A02"):
        held = [50.1, 60.2, 70.3] if well == "A01" else [70.3, 50.1, 60.2, 60.2]
        return held[cell - 1] if cell <= len(held) else None
    return {"A01": 45, "A02": 80, "B01": 80, "B02": 80}[well] + 3 * cell + t // 12


@pytest.mark.parametrize("order", ["ctrl_first", "t0_first"])
def test_a_rounding_residue_is_not_divided_by(shell, order):
    ctx, plate, group = shell(_same_mean_other_order, n_fovs=1, fc_vs_t0_on=True, fc_baseline_tp="0",
                              fc_op_ctrl="subtract", fc_order=order)
    a, c = np.mean(_values(plate, "A02", 0)), np.mean(_values(plate, "A01", 0))
    assert a == pytest.approx(c)
    line = _line(ctx)
    if order == "ctrl_first":     # the divisor is X(0) - C(0), a residue of nothing
        for bars in (_tab(ctx), _batch(ctx, group)):
            assert math.isnan(bars["A02", 24.0].mean)
        assert math.isnan(line["A02", 24.0].mean)
        assert _cell_scale(ctx, "A02")("A02", 24.0).missing
    else:                          # X(t)/X(0) - C(t)/C(0): nothing to refuse
        assert math.isfinite(_tab(ctx)["A02", 24.0].mean)


def test_a_baseline_that_is_small_but_real_still_divides(shell):
    def rule(well, t, fov, cell):
        base = _same_mean_other_order(well, t, fov, cell)
        return base + 0.001 if base is not None and well == "A02" and t == 0 else base

    ctx, plate, group = shell(rule, n_fovs=1, fc_vs_t0_on=True, fc_baseline_tp="0", fc_op_ctrl="subtract")
    small = np.mean(_values(plate, "A02", 0)) - np.mean(_values(plate, "A01", 0))
    want = (np.mean(_values(plate, "A02", 24)) - np.mean(_values(plate, "A01", 24))) / small
    assert 0 < small < 0.01
    assert _tab(ctx)["A02", 24.0].mean == pytest.approx(want)
    assert _batch(ctx, group)["A02", 24.0].mean == pytest.approx(want)
    assert _line(ctx)["A02", 24.0].mean == pytest.approx(want)


@pytest.mark.parametrize("value, shift, want", [
    (60.2 + 2 ** -46, 60.2, 0.0), (1.0 + 2e-12, 1.0, 2e-12), (1.0 + 5e-13, 1.0, 0.0),
    (-60.2, -60.2 - 2 ** -46, 0.0), (5e-20, 0.0, 5e-20), (3.0, 1.0, 2.0), (math.inf, 1.0, math.inf)])
def test_what_counts_as_no_difference(value, shift, want):
    assert fc.difference(value, shift) == pytest.approx(want, rel=1e-3, abs=0.0)
    assert math.isnan(fc.difference(math.nan, shift))


def test_line_graphs_fraction_and_events_snap_a_residue_too():
    point = (0.0, 5.0, 1.0, 0.1 + 0.2, 0.1 + 0.2, 6, 0.0, 0.0, 0.0)
    out = fc.normalize_pts([point], control_stats={0.0: (1.0, 0.0)}, control_frac_stats={0.0: (0.3, 0.0)},
                           control_n_stats={0.0: (0.3, 0.0)}, normalize_frac_n=True, op_ctrl="subtract")[0]
    assert (out[3], out[4]) == (0.0, 0.0)


#: Each well's value by timepoint; its cells all hold it. The set of the other three is level with A01 at 24 h, and with
#: its own start at 48 h.
_LEVEL = {"A01": {0: 40, 24: 60, 48: 64}, "A02": {0: 70, 24: 60, 48: 70}, "B01": {0: 75, 24: 65, 48: 75},
          "B02": {0: 65, 24: 55, 48: 65}}


@pytest.mark.parametrize("order, tp, want", [
    ("ctrl_first", 24.0, 5 / math.sqrt(3) / (70 - 40)),
    ("t0_first", 48.0, math.hypot(5 / math.sqrt(3), 5 / math.sqrt(3)) / (64 - 40))])
def test_a_difference_of_zero_keeps_its_error_when_it_is_divided(shell, order, tp, want):
    """Wrong implementation: the error taken as a share of the value, which for a value of 0 is an error of 0."""
    ctx, _plate_dir, group = shell(
        lambda well, t, fov, cell: _LEVEL[well][t], groups=(("set", ["A02", "B01", "B02"]),), wells=tuple(WELLS),
        fc_vs_t0_on=True, fc_baseline_tp="0", fc_op_ctrl="subtract" if order == "ctrl_first" else "ratio",
        fc_op_t0="ratio" if order == "ctrl_first" else "subtract", fc_order=order)
    for items in (_tab(ctx), _batch(ctx, group), _line(ctx)):
        assert (items["set", tp].mean, items["set", tp].spread) == pytest.approx((0.0, want))


@pytest.mark.parametrize("value", [0.3, 0.1 + 0.2], ids=["exact", "rounding-residue"])
@pytest.mark.parametrize("divisor", [2.0, -2.0])
def test_the_error_and_the_sign_of_a_zero_that_is_divided(value, divisor):
    mean, spread = fc.scale_bar_value(value, 0.5, control_mean=0.3, control_spread=0.0, t0_mean=divisor,
                                      t0_spread=0.0, op_ctrl="subtract", op_t0="ratio")
    assert (mean, spread) == pytest.approx((0.0, 0.5 / 2.0)) and math.copysign(1, mean) == 1
    point = (24.0, 0.0, 0.5, 0.0, 0.0, 6, 0.4, 0.0, 0.0)
    out = fc.normalize_pts([point], control_stats={24.0: (divisor, 0.7)}, control_frac_stats={24.0: (divisor, 0.7)},
                           control_n_stats={24.0: (divisor, 0.0)}, normalize_frac_n=True, op_ctrl="ratio")[0]
    assert (out[1], out[2], out[3], out[6]) == pytest.approx((0.0, 0.25, 0.0, 0.2))
    assert [math.copysign(1, out[i]) for i in (1, 3, 4)] == [1, 1, 1]


# ── 4. A title names the timepoint that was used ──────────────────────────────────────────────


@pytest.mark.parametrize("chosen, fell, count, want", [
    ("", [], True, "first timepoint"),
    ("", [(24.0, 3)], True, "24 h"),
    ("", [(24.0, 1)], True, "first timepoint; 24 h for 1 of 3"),
    ("", [(24.0, 1)], False, "first timepoint"),
    ("", [(24.0, 2), (48.0, 1)], True, "24 h for 2 of 3; 48 h for 1 of 3"),
    ("", [(24.0, 2), (48.0, 1)], False, "24 h / 48 h"),
    ("24", [], True, "24 h"),
    ("48", [(None, 1)], True, "48 h; first timepoint for 1 of 3"),
    ("48", [(None, 3)], True, "first timepoint"),
    ("48", [(24.0, 3)], True, "24 h"),
    ("48", [(24.0, 1)], True, "48 h; 24 h for 1 of 3"),
    ("48", [(24.0, 1)], False, "48 h"),
    ("48", [(None, 1), (24.0, 1)], True, "48 h; first timepoint for 1 of 3; 24 h for 1 of 3"),
    ("48", [(None, 2), (24.0, 1)], True, "first timepoint for 2 of 3; 24 h for 1 of 3"),
])
def test_the_words_for_the_baselines_used(shell, chosen, fell, count, want):
    ctx, _plate_dir, _group = shell(_moving_control, fc_vs_t0_on=True, fc_baseline_tp=chosen)
    named = float(chosen) if chosen else 0.0
    used = [(f"w{k}-{i}", 0.0 if tp is None else tp) for k, (tp, n) in enumerate(fell) for i in range(n)]
    used += [(f"kept{i}", named) for i in range(3 - len(used))] + [("unbased", None)]
    counted = fc.baseline_fallbacks(ctx, used + used)        # a member drawn at two timepoints counts once
    assert counted.drawn == 3 and counted.fell == sum(n for _tp, n in fell)
    assert fc.baseline_words(ctx, counted, count=count) == want
    named = f"{chosen} h" if chosen else "first timepoint"
    assert fc.baseline_words(ctx, fc.baseline_fallbacks(ctx, [("unbased", None)]), count=count) == named


def _off_at_the_start(well, t, fov, cell):
    """B01 has no ON cell at 0 h, so its first measured timepoint is 24 h."""
    return 10 if well == "B01" and t == 0 else _moving_control(well, t, fov, cell)


def _redrawn(qtbot, plate, tab, wells):
    """``(title, axis label)`` of *tab*'s value panel, drawn by the page itself with *vs first timepoint* on."""
    from review.features.barplot.controller import redraw_bars
    from tests._minimal_shell import build_page

    name = {"bar": "Bar Plots", "line": "Line Graphs"}[tab]
    ctx = build_page(qtbot, name, plate)[0]
    ctx.state.cell_gating.thresh_frac_on["gfp"] = CUT
    ctx.state.selection.selected_wells = set(wells)
    ctx.state.plot.fc_vs_t0_on = True
    if tab == "bar":
        ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
        ctx.runtime.barplot.well_display_label = lambda well: well
        ctx.state.bar.tp_selections = {"48": True}
        redraw_bars(ctx)
        ax = ctx.widgets.get_or_none("_ax_bar_mean")
    else:
        from review.core.plot_orchestrator import redraw_app

        redraw_app(ctx)
        ax = ctx.widgets.get_or_none("_line_ax_mean")
    return ax.get_title(), ax.get_ylabel()


@pytest.mark.parametrize("wells, heading", [(("A02", "B01"), "first timepoint; 24 h for 1 of 2"), (("B01",), "24 h")],
                         ids=["one-of-two", "all"])
@pytest.mark.parametrize("tab", ["bar", "line"])
def test_the_pages_title_names_the_later_timepoint_a_well_was_taken_against(qtbot, tmp_path, tab, wells, heading):
    title, label = _redrawn(qtbot, _plate(tmp_path / "p", _off_at_the_start), tab, wells)
    assert f"(fold change vs {heading} (ratio))" in " ".join(title.split()), title
    assert f"(fold change vs {'first timepoint' if len(wells) > 1 else '24 h'} (ratio))" in " ".join(label.split())


# ── 5. One replicate at the baseline still carries the control's error there ───────────────────


def _one_replicate_at_the_start(well, t, fov, cell):
    """B01 has no rows at 0 h, so the set of A02 and B01 has one replicate there and two later. Cells and fields differ
    in every well, some OFF, and the control is two wells, so its value, fraction and events all have a spread."""
    if well == "B01" and t == 0:
        return None
    if cell <= (2 if fov == 1 else 1) + (well == "B01") + 2 * (well == "B02"):
        return 12
    return {"A01": 40, "B02": 52, "A02": 70, "B01": 95}[well] + t // 4 * (2 if well == "B01" else 1) + 7 * cell + 3 * fov


@pytest.mark.parametrize("by_field", [False, True], ids=["by-well", "by-field"])
@pytest.mark.parametrize("op_ctrl, op_t0", [("ratio", "ratio"), ("ratio", "subtract"), ("subtract", "ratio"),
                                            ("subtract", "subtract")])
@pytest.mark.parametrize("order", ["ctrl_first", "t0_first"])
def test_the_lines_spread_is_the_bars_with_one_replicate_at_the_baseline(shell, by_field, op_ctrl, op_t0, order):
    ctx, _plate_dir, _group = shell(
        _one_replicate_at_the_start, groups=(("ctl", ["A01", "B02"]), ("set", ["A02", "B01"])), wells=tuple(WELLS),
        fc_control=ControlRef.for_replicate_set("ctl"), fc_vs_t0_on=True, fc_baseline_tp="0", fc_op_ctrl=op_ctrl, fc_op_t0=op_t0, fc_order=order,
        use_fov_replicates=by_field)
    bar, point = _tab(ctx)["set", 48.0], _line(ctx)["set", 48.0]
    events = (point.n_above_pf_mean, point.n_above_pf_spread) if by_field else (point.n_above, point.n_above_spread)
    assert (point.mean, point.frac, events[0]) == pytest.approx((bar.mean, bar.frac, bar.n_above), nan_ok=True)
    for value, drawn, want in ((bar.mean, point.spread, bar.spread), (bar.frac, point.frac_spread, bar.frac_spread),
                               (bar.n_above, events[1], bar.n_above_spread)):
        if math.isfinite(value):     # an undefined value's spread says nothing
            assert drawn == pytest.approx(want, nan_ok=True)
    assert math.isfinite(point.spread) and point.spread > 0


# ── 6. Not computed stays blank, and a computed zero is written as zero ────────────────────────


def _no_rows_and_no_on_cell(well, t, fov, cell):
    """At 24 h A02 has no rows and B01 is imaged with no ON cell. B02 has two ON cells throughout."""
    if well == "A02" and t == 24:
        return None
    if well == "B01" and t == 24:
        return 12
    return 90 if cell <= 2 else 12


def _bar_rows(ctx, out, monkeypatch, group) -> dict:
    """``{(member or well, t): the row}`` of Batch Export's bar CSV, or with *group* ``None`` of the Bar tab's."""
    if group is None:
        from review.features.export import service

        monkeypatch.setattr(service, "ask_save_csv", lambda *a, **k: str(out / "tab.csv"))
        out.mkdir(exist_ok=True)
        ctx.state.bar.tp_selections = {f"{t:.4g}": True for t in TPS}
        service.export_bar_plot_data(ctx)
    else:
        from review.features.batch_export import BarBatchExportPanel

        panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
        jobs: dict = {}
        monkeypatch.setattr(panel, "_groups_for_export", lambda: [group])
        monkeypatch.setattr(panel, "_selected_tps", lambda: [f"{t:g}" for t in TPS])
        monkeypatch.setattr(panel, "_resolve_out_dir", lambda: out)
        monkeypatch.setattr(panel, "_export_val_col_for", lambda _cb: "gfp_mean_intensity")
        monkeypatch.setattr(panel, "_save_figure", lambda *a, **k: None)
        monkeypatch.setattr(panel, "_write_cell_rows_for", lambda *a, **k: None)
        monkeypatch.setattr(panel, "_run_batch_jobs", lambda **kw: jobs.update(kw))
        panel._run_batch()
        out.mkdir(exist_ok=True)
        for job in jobs["jobs"]:
            assert jobs["run_job_fn"](job, out) is None
    found = {}
    for path in out.glob("*.csv"):
        with path.open(newline="") as fh:
            for row in csv.DictReader(line for line in fh if not line.startswith("#")):
                name = next(row[k] for k in ("member", "name", "well") if row.get(k))
                found[name, float(row["timepoint_h"])] = row
    return found


@pytest.mark.parametrize("by_field", [False, True], ids=["by-well", "by-field"])
@pytest.mark.parametrize("surface", ["tab", "batch"])
@pytest.mark.parametrize("groups", [(), (("set", ["B01"]), ("gone", ["A02"]))], ids=["wells", "sets"])
def test_the_bar_csv_and_the_bar_tell_a_zero_from_nothing(shell, tmp_path, monkeypatch, groups, surface, by_field):
    ctx, _plate_dir, group = shell(_no_rows_and_no_on_cell, groups=groups, wells=("A02", "B01", "B02"),
                                   fc_vs_control_on=False, use_fov_replicates=by_field)
    off, gone = ("set", "gone") if groups else ("B01", "A02")
    bars = _tab(ctx) if surface == "tab" else _batch(ctx, group)
    assert math.isnan(bars[gone, 24.0].n_above) and math.isnan(bars[gone, 24.0].frac)
    assert (bars[off, 24.0].n_above, bars[off, 24.0].frac) == (0.0, 0.0)
    rows = _bar_rows(ctx, tmp_path / "out", monkeypatch, None if surface == "tab" else group)
    cells = ("mean", "fraction_above_threshold", "events_total", "events_per_replicate_mean",
             "events_per_replicate_sem", "replicate_unit")
    zero, nothing = rows[off, 24.0], rows[gone, 24.0]
    mean_column = next(k for k in zero if k.startswith("mean_"))
    assert zero[mean_column] == "" and nothing[mean_column] == ""
    assert float(zero["fraction_above_threshold"]) == 0.0
    assert float(zero["events_total"]) == 0.0 and float(zero["events_per_replicate_mean"]) == 0.0
    assert zero["replicate_unit"] == ("fov" if by_field else "well" if groups else "")
    assert zero["fraction_sem"] == ("" if math.isnan(bars[off, 24.0].frac_spread) else "0.000000")
    assert zero["events_per_replicate_sem"] == ("0.000000" if by_field else "")     # two fields agreed; one well: none
    assert [nothing[k] for k in cells[1:]] == ["", "", "", "", ""], nothing
    assert nothing["fraction_sem"] == ""
    there = rows[off, 0.0]
    assert float(there["events_total"]) > 0 and there[mean_column] != ""


def test_a_set_with_nothing_measured_has_no_bar_and_no_events(shell):
    ctx, _plate_dir, _group = shell(_no_rows_and_no_on_cell, groups=(("gone", ["A02"]),), wells=("A02",),
                                    fc_vs_control_on=False)
    assert math.isnan(_tab(ctx)["gone", 24.0].n_above)
