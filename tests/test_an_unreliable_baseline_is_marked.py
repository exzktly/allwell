"""A fold change whose baseline is smaller than its own SEM is drawn and exported as it was, and marked.

The plates are written from a rule, so each well's baseline and its SEM are known. At 0 h, the baseline, **weak** sits
barely above the control and far inside its own error, **firm** sits well above both, and both are measured the same
way at 48 h. Every expected mark is worked out here from the plate's own cells.
"""
from __future__ import annotations

import csv
import math
from unittest import mock

import numpy as np
import pytest

from review.domain import fold_change as fc
from review.domain.baseline_reliability import MARK, NONE_WEAK, NOTE, REASON, below_its_sem, weak_baseline
from review.domain.control_ref import ControlRef
from review.features.barplot.collect import FC_STATE_OFF, collect_bar_items, collect_bar_items_for_group
from review.features.lineplot.controller import collect_line_series
from tests.test_batch_export_cell_plots_follow_fold_change import _page, _shape
from tests.test_the_older_fold_change_faults import CUT, TPS, _values, shell  # noqa: F401 - a fixture
from review.features.batch_export._run import read_export_column

WEAK, FIRM = "A02", "B01"
BOTH = ("A01", WEAK, FIRM)


def _rule(well, t, fov, cell):
    """Cells spread over 40 units. At 0 h A02 is the control plus 1, B01 the control plus 60; by 48 h both are +90."""
    above = {"A01": 0, WEAK: 1 if t == 0 else 90, FIRM: 60 if t == 0 else 90, "B02": 62 if t == 0 else 95}[well]
    return 50 + 7 * cell + fov + above


SUBTRACT = dict(fc_op_ctrl="subtract", fc_op_t0="ratio", fc_order="ctrl_first", fc_vs_t0_on=True, fc_baseline_tp="0")


def _tab(ctx) -> dict:
    return {(i.key, i.tp): i for i in collect_bar_items(ctx, TPS)[1]}


def _lines(ctx, use_sem=True) -> dict:
    return {s.key: s for s in collect_line_series(ctx, threshold=CUT, use_sem=use_sem, include_cdf=False)[0]}


def _batch(ctx, group, use_sem=True) -> dict:
    items = collect_bar_items_for_group(
        ctx, group, TPS, val_col="gfp_mean_intensity", threshold=CUT, use_sem=use_sem,
        per_fov_spread=ctx.state.plot.use_fov_replicates, fc_state=fc.fold_change_state(ctx),
        fc_baseline_tp=fc.parse_baseline_tp(ctx))
    return {(i.key, i.tp): i for i in items}


# ── the rule ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("value, sem, weak", [
    (30.0, 4.2, False), (5.0, 4.2, False), (1.0, 4.2, True), (-1.0, 4.2, True), (-5.0, 4.2, False),
    (4.2, 4.2, False), (4.2, 4.2 * (1 + 1e-15), False), (4.2, 4.21, True), (0.0, 4.2, False), (1.0, 0.0, False), (math.nan, 4.2, False), (1.0, math.nan, False),
])
def test_a_baseline_is_weak_when_its_sem_exceeds_it(value, sem, weak):
    assert below_its_sem(value, sem) is weak


def test_what_is_judged_is_what_the_value_was_divided_by():
    """Controlled first, the baseline is the difference with both errors in it; baseline first, either one divides."""
    member, control = (101.0, 3.0), (100.0, 3.0)
    kw = dict(op_ctrl="subtract", op_t0="ratio")
    assert weak_baseline(member, control, order="ctrl_first", **kw)
    assert not weak_baseline(member, control, order="t0_first", **kw)
    assert not weak_baseline(member, None, order="ctrl_first", **kw)
    assert weak_baseline((2.0, 3.0), control, order="t0_first", **kw)
    assert weak_baseline(member, (2.0, 3.0), order="t0_first", **kw)
    assert not weak_baseline(member, control, order="ctrl_first", op_ctrl="ratio", op_t0="ratio")
    assert not weak_baseline(member, control, order="ctrl_first", op_ctrl="subtract", op_t0="subtract")
    # 4 apart, with 3 of error on each side: 4.24 together, so neither error alone would say it.
    assert weak_baseline((104.0, 3.0), control, order="ctrl_first", **kw)


# ── what is marked, and that nothing else moves ──────────────────────────────


def test_bars_lines_and_batch_mark_the_weak_well_only_and_not_its_own_baseline(shell):  # noqa: F811
    ctx, plate, group = shell(_rule, wells=BOTH, **SUBTRACT)
    diff = {w: np.mean(_values(plate, w, 0)) - np.mean(_values(plate, "A01", 0)) for w in (WEAK, FIRM)}
    sem = np.std(_values(plate, "A01", 0), ddof=1) / math.sqrt(len(_values(plate, "A01", 0)))
    assert abs(diff[WEAK]) < sem < diff[FIRM], "the plate must hold one of each"
    for bars in (_tab(ctx), _batch(ctx, group)):
        assert {k: i.weak[0] for k, i in bars.items() if k[0] != "A01"} == {
            (WEAK, 0.0): False, (WEAK, 24.0): True, (WEAK, 48.0): True,
            (FIRM, 0.0): False, (FIRM, 24.0): False, (FIRM, 48.0): False}
        assert bars[WEAK, 48.0].mean == pytest.approx(
            (np.mean(_values(plate, WEAK, 48)) - np.mean(_values(plate, "A01", 48))) / diff[WEAK])
    assert {k: s.weak[0] for k, s in _lines(ctx).items() if k != "A01"} == {WEAK: True, FIRM: False}


@pytest.mark.parametrize("change", [
    {"fc_vs_t0_on": False}, {"fc_op_t0": "subtract"}, {"fc_op_ctrl": "ratio"}, {"fc_order": "t0_first"},
    {"fc_vs_control_on": False}], ids=str)
def test_a_setting_that_does_not_divide_by_the_small_difference_marks_nothing(shell, change):  # noqa: F811
    ctx, _plate_dir, group = shell(_rule, wells=BOTH, **(SUBTRACT | change))
    assert {i.weak for i in (*_tab(ctx).values(), *_batch(ctx, group).values())} == {NONE_WEAK}
    assert {s.weak for s in _lines(ctx).values()} == {NONE_WEAK}


def test_sd_and_sem_mark_the_same_values(shell):  # noqa: F811
    """A02 is 9 above the control: outside its SEM and well inside its SD, so a rule reading the bars' SD marks it."""
    def rule(well, t, fov, cell):
        return _rule(well, t, fov, cell) + (11 if well == WEAK and t == 0 else 0)

    ctx, plate, group = shell(rule, wells=BOTH, **SUBTRACT)
    diff = np.mean(_values(plate, WEAK, 0)) - np.mean(_values(plate, "A01", 0))
    sd = np.std(_values(plate, WEAK, 0), ddof=1)
    assert sd / math.sqrt(len(_values(plate, WEAK, 0))) * math.sqrt(2) < diff < sd * math.sqrt(2)
    for use_sem in (True, False):
        ctx.state.plot.use_sem = use_sem
        assert not _tab(ctx)[WEAK, 48.0].weak[0] and not _batch(ctx, group, use_sem)[WEAK, 48.0].weak[0]
        assert not _lines(ctx, use_sem)[WEAK].weak[0]


@pytest.mark.parametrize("use_sem", [True, False])
@pytest.mark.parametrize("pair, weak", [((32, -28), True), ((52, 6), False)])
def test_a_set_is_judged_by_its_replicates(shell, use_sem, pair, weak):  # noqa: F811
    """Two wells either side of the control: each is far from it, and their mean is not. In the second case the mean is
    29 above it, outside the pair's SEM (23) and inside its SD (32.5), so the bars' SD must not decide."""
    def rule(well, t, fov, cell):
        above = {"A01": 0, WEAK: pair[0], FIRM: pair[1], "B02": 60}[well] if t == 0 else 90 * (well != "A01")
        return 80 + 2 * cell + fov + above

    groups = (("pair", [WEAK, FIRM]), ("one", ["B02"]))
    ctx, _plate_dir, group = shell(rule, groups=groups, wells=(*BOTH, "B02"), use_sem=use_sem, **SUBTRACT)
    for bars in (_tab(ctx), _batch(ctx, group, use_sem)):
        assert bars["pair", 48.0].weak[0] is weak and not bars["one", 48.0].weak[0]
    lines = _lines(ctx, use_sem)
    assert lines["pair"].weak[0] is weak and not lines["one"].weak[0]


def test_each_panel_is_judged_on_its_own(shell):  # noqa: F811
    """At 0 h the pair's ON cells are far brighter than the control's, and its share of ON cells is about the same."""
    lit = {"A01": 3, WEAK: 5, FIRM: 2}

    def rule(well, t, fov, cell):
        if t == 0:
            return (90 if well == "A01" else 150) + 2 * cell + fov if cell <= lit[well] else 5
        return 60 + cell + fov + 10 * (well != "A01") if cell <= (2 if well == "A01" else 6) else 5

    ctx, _plate_dir, group = shell(lambda w, *a: rule(w if w in lit else FIRM, *a), groups=(("pair", [WEAK, FIRM]),),
                                   wells=BOTH, **SUBTRACT)
    raw = {(i.key, i.tp): i for i in collect_bar_items(ctx, TPS, fc_state=FC_STATE_OFF)[1]}["pair", 0.0]
    assert abs(raw.frac - 0.5) < raw.frac_spread and raw.mean - 97 > raw.spread
    assert _tab(ctx)["pair", 48.0].weak == _batch(ctx, group)["pair", 48.0].weak == (False, True, True)
    assert _lines(ctx)["pair"].weak == (False, True, True)


# ── what the figure shows ────────────────────────────────────────────────────


def _ticks(ax) -> list[str]:
    return [t.get_text() for t in ax.get_xticklabels()]


def _footer(fig) -> str:
    from review.core.observation_band import FOOTER_GID

    return "\n".join(t.get_text() for t in fig.texts if t.get_gid() == FOOTER_GID)


def test_the_bar_figure_marks_the_name_and_says_why_and_a_redraw_forgets_it(qtbot, tmp_path):
    from review.features.barplot.controller import redraw_bars

    ctx, _plate_dir = _page(qtbot, tmp_path, (), (WEAK, FIRM), rule=_rule, fc_vs_control_on=True,
                            fc_control=ControlRef.for_well("A01"), **SUBTRACT)
    redraw_bars(ctx)
    mean, frac = ctx.widgets.get("_ax_bar_mean"), ctx.widgets.get("_ax_bar_frac")
    marks = {t.split()[0]: MARK in t for t in _ticks(mean)}
    assert marks == {WEAK: True, FIRM: False}
    assert not any(MARK in t for t in _ticks(frac))
    assert NOTE in _footer(ctx.runtime.barplot.fig)
    ctx.state.plot.fc_vs_t0_on = False
    redraw_bars(ctx)
    assert NOTE not in _footer(ctx.runtime.barplot.fig) and not any(MARK in t for t in _ticks(mean))


@pytest.mark.parametrize("shape", ["violin", "beeswarm", "histogram"])
def test_the_cell_plots_mark_the_column_on_the_tab_and_in_batch_export(qtbot, tmp_path, monkeypatch, shape):
    from review.domain.batch_models import BarGroup
    from review.features.barplot.controller import redraw_bars
    from review.features.batch_export import BarBatchExportPanel

    ctx, _plate_dir = _page(qtbot, tmp_path, (), (WEAK, FIRM), rule=_rule, fc_vs_control_on=True,
                            fc_control=ControlRef.for_well("A01"), **SUBTRACT)
    _shape(ctx, shape)
    redraw_bars(ctx)
    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    monkeypatch.setattr(panel, "_export_val_col_for", lambda _cb: "gfp_mean_intensity")
    with panel._app_val_col_scope("gfp_mean_intensity"):
        exported = panel._render_bar_group_figure(
            BarGroup("g", solo_wells=[WEAK, FIRM]), [48.0], ["48"], CUT, True, "SEM", fc_state=panel._fc_state(),
            display_mode=shape, violin_bw=ctx.state.bar.violin_smooth / 100.0, column=read_export_column(panel, "_bar_channel_cb"))
    for fig in (ctx.runtime.barplot.fig, exported):
        assert {t.split()[0]: MARK in t for t in _ticks(fig.axes[0])} == {WEAK: True, FIRM: False}
        assert NOTE in _footer(fig)


def test_the_line_figure_marks_the_curve_and_its_name(qtbot, tmp_path):
    from review.core.plot_orchestrator import redraw_app
    from tests._minimal_shell import build_page
    from tests.test_the_older_fold_change_faults import _plate

    ctx = build_page(qtbot, "Line Graphs", _plate(tmp_path / "plate", _rule))[0]
    ctx.state.cell_gating.thresh_frac_on["gfp"] = CUT
    ctx.state.selection.selected_wells = {WEAK, FIRM}
    for name, value in (SUBTRACT | {"fc_vs_control_on": True, "fc_control": ControlRef.for_well("A01")}).items():
        setattr(ctx.state.plot, name, value)
    redraw_app(ctx)
    ax = next(a for a in ctx.widgets.get("_line_fig").axes if any(MARK in t.get_text() for t in a.texts))
    labels = {ln.get_label().split()[0]: MARK in ln.get_label() for ln in ax.lines if not ln.get_label().startswith("_")}
    assert labels == {WEAK: True, FIRM: False}
    point = next(t for t in ax.texts if t.get_text() == MARK)
    curve = next(ln for ln in ax.lines if MARK in ln.get_label())
    assert tuple(point.xy) == pytest.approx((curve.get_xdata()[-1], curve.get_ydata()[-1]))
    assert NOTE in _footer(ctx.widgets.get("_line_fig"))
    ctx.state.plot.fc_vs_t0_on = False
    redraw_app(ctx)
    assert NOTE not in _footer(ctx.widgets.get("_line_fig"))


# ── what the files say ───────────────────────────────────────────────────────


def _rows(path) -> list[dict]:
    with path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows
    return rows


def _hour(row: dict) -> float:
    return next(float(v) for k, v in row.items() if k.startswith("timepoint"))


@pytest.mark.parametrize("kind", ["bar", "line"])
def test_the_tab_csv_says_why_beside_the_value_and_changes_no_value(shell, tmp_path, kind):  # noqa: F811
    from review.features.export import service

    ctx, _plate_dir, _group = shell(_rule, wells=BOTH, **SUBTRACT)
    ctx.state.bar.tp_selections = {f"{t:g}": True for t in TPS}
    out = tmp_path / "tab.csv"
    with mock.patch.object(service, "ask_save_csv", return_value=str(out)):
        (service.export_bar_plot_data if kind == "bar" else service.export_plot_data)(ctx)
    rows = _rows(out)
    got = {(next(r[k] for k in ("member", "well", "name") if k in r), _hour(r)): r for r in rows}
    bars = _tab(ctx)
    for (well, t), row in got.items():
        assert row["fold_change_unreliable"] == (REASON if well == WEAK and t > 0 else ""), (well, t)
        if row["fold_change_mean"]:
            assert float(row["fold_change_mean"]) == pytest.approx(bars[well, t].mean, abs=1e-5)
    assert {w for w, _t in got} >= {WEAK, FIRM}


def test_the_batch_bar_csv_says_it_too(shell, tmp_path, monkeypatch):  # noqa: F811
    from tests.test_bar_figures_divide_by_the_chosen_baseline import _csv_values

    ctx, _plate_dir, group = shell(_rule, wells=BOTH, **SUBTRACT)
    seen: dict = {}
    real = csv.DictReader

    def reading(fh, *a, **k):
        rows = list(real(fh, *a, **k))
        seen.update({(r["member"], _hour(r)): r.get("fold_change_unreliable") for r in rows if "member" in r})
        return rows

    monkeypatch.setattr("tests.test_bar_figures_divide_by_the_chosen_baseline.csv.DictReader", reading)
    _csv_values(ctx, group, tmp_path / "out", monkeypatch)
    assert {k for k, said in seen.items() if said} == {(WEAK, 24.0), (WEAK, 48.0)}
    assert set(seen.values()) == {"", REASON}


# ── Then relative to ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("use_sem", [True, False])
@pytest.mark.parametrize("wells, weak", [((-0.5, 1.0, 2.5), False), ((-4.0, 1.0, 6.0), True)])
def test_then_relative_to_marks_a_bar_whose_baseline_bar_is_within_its_sem(monkeypatch, use_sem, wells, weak):
    """Mut-veh, the baseline of Mut-drug, is 1 over a control of 100. In the first case 1 is outside its SEM (0.87) and
    inside its SD (1.5), so a rule reading the SD the bars show would mark it."""
    from tests import test_bar_relative_to as rel

    monkeypatch.setitem(rel._GROUPS, "Mut-veh", ("C", "Mut", "Vehicle", 1.0))
    values, real = iter(wells), rel.make_agg
    monkeypatch.setattr(rel, "make_agg", lambda t, mean: real(t, next(values) if mean == 1.0 else mean))
    ctx, ids = rel._app(factors=(1.0, 1.0, 1.0))
    rel._on(ctx, ids)
    ctx.state.plot.use_sem = use_sem
    bar = ctx.state.feature_slice("bar")
    drug = rel._items(ctx)["Mut-drug"]
    assert bar.rel_applied and drug.has_mean and drug.weak[0] is weak
    assert drug.mean == pytest.approx((150 / 200) / (1 / 100))


# ── Response Curves ──────────────────────────────────────────────────────────


def test_a_response_point_is_marked_on_the_figure_in_the_caption_and_in_the_csv(shell, monkeypatch):  # noqa: F811
    from review.domain import sample_variables as sv
    from review.features.response import controller
    from review.features.response.collect import collect_response, omission_caption

    ctx, _plate_dir, _group = shell(_rule, wells=BOTH, **SUBTRACT)
    vset, dose = sv.new_variable(sv.VariableSet(), "Dose", kind=sv.NUMBER)
    for well, label in zip((WEAK, FIRM), ("1", "10")):
        vset = sv.add_value(vset, dose, label)
        vset = sv.assign(vset, dose, [well], next(v.id for v in vset.by_id(dose).values if v.label == label))
    ctx.state.selection.variables = vset
    data = collect_response(ctx, dose, [0.0, 48.0], val_col="gfp_mean_intensity")
    points = {(p.member, c.timepoint): p for c in data.curves for p in c.points}
    assert {k: p.weak for k, p in points.items()} == {
        (WEAK, 0.0): False, (WEAK, 48.0): True, (FIRM, 0.0): False, (FIRM, 48.0): False}
    bars = _tab(ctx)
    assert all(p.y == pytest.approx(bars[k].mean) for k, p in points.items())
    assert NOTE in omission_caption(data)

    written: dict = {}
    monkeypatch.setattr(controller, "response_data", lambda _ctx: data)
    monkeypatch.setattr(controller, "_fit_rows", lambda _ctx, _data: [["fit (4pl)", "", "0", *[""] * 6, "flat"]])
    monkeypatch.setattr(controller, "write_csv_rows", lambda _ctx, _stem, header, rows: written.update(h=header, r=rows))
    controller.export_response_csv(ctx)
    rows = [dict(zip(written["h"], r, strict=True)) for r in written["r"]]
    assert [(r["member"], r["timepoint"]) for r in rows if r["unreliable"] == REASON] == [(WEAK, "48")]
    assert rows[-1]["reason"] == "flat" and {r["unreliable"] for r in rows} == {"", REASON}

    from matplotlib.figure import Figure

    from review.features.response.renderer import draw_response

    ax = Figure().add_subplot()
    draw_response(ctx, ax, data, ylabel="y")
    at = [t.xy for t in ax.texts if t.get_text() == MARK]
    assert at == [(1.0, points[WEAK, 48.0].y)]
