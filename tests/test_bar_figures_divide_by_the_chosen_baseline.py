"""A bar is the number Line Graphs draws at that timepoint: on the Bar tab, in Batch Export's figure and in its CSV.

Line Graphs takes each member against its own point at the chosen **Baseline**, else its earliest, after normalising
the points to their controls. The plate is uneven on purpose: B02 has nothing at 24 h, and the control is measured
whole, without 24 h, with no ON cell at 24 h, with a mean of zero at 24 h, or with no ON cell at 0 h and 24 h. In the
``raw…`` plates it is a member that is zero at 24 h (B01: no ON cell, or a mean of zero), and A02 equals the control
there. The two operations are chosen separately.

Each plate is built once, and each is read under only the settings that can tell a right answer from a wrong one there.
Line Graphs is compared with the collectors' bars; the CSV costs a figure per timepoint, so it is compared under fewer.
"""
from __future__ import annotations

import csv
import math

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

WELLS = ("A01", "A02", "B01", "B02")
TPS = [0.0, 24.0, 48.0]
GROUPS = [("ctl", ["A01"]), ("mix", ["A02", "B01"]), ("low", ["B02"])]
#: Every member on its own, for the plates whose oddity is in one member.
ALONE = [("ctl", ["A01"]), ("same", ["A02"]), ("zero", ["B01"]), ("low", ["B02"])]


def _plate(dest, variant: str):
    plate = build_mini_dataset(dest, n_fovs=2)
    for wi, well in enumerate(WELLS):
        path = plate / f"mini_{well}.csv"
        with path.open(newline="") as fh:
            rows = list(csv.DictReader(fh))
        kept = []
        control_rows: dict = {}
        if well == "A02" and variant.startswith("raw"):
            with (plate / "mini_A01.csv").open(newline="") as fh:
                control_rows = {(r["timepoint"], r["fov"], r["nucleus_id"]): r for r in csv.DictReader(fh)}
        for row in rows:
            tp, cell, fov = int(row["timepoint"][:-1]), int(row["nucleus_id"]), int(row["fov"])
            row["gfp_mean_intensity"] = 10 + (wi * 7 + tp // 24 * 13 + cell * 11 + fov * 3 + cell * cell) % 61
            if (well == "B02" and tp == 24) or (well == "A01" and variant == "norows24" and tp == 24):
                continue
            if well == "A01" and tp in {"off24": (24,), "mean0": (24,), "off_first": (0, 24)}.get(variant, ()):
                row["gfp_mean_intensity"] = 0
            if variant.startswith("raw") and tp == 24:
                if well == "B01":
                    row["gfp_mean_intensity"] = 0
                if well == "A02":
                    row["gfp_mean_intensity"] = control_rows[row["timepoint"], row["fov"], row["nucleus_id"]][
                        "gfp_mean_intensity"]
            kept.append(row)
        with path.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(kept)
    return plate


@pytest.fixture(scope="module")
def plates(tmp_path_factory):
    """``variant -> plate folder``, each built the first time it is asked for. No test writes into one."""
    built: dict = {}

    def get(variant: str):
        if variant not in built:
            built[variant] = _plate(tmp_path_factory.mktemp(variant) / "plate", variant)
        return built[variant]

    return get


def _shell(qtbot, plates, variant: str, grouped: bool):
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, plates(variant))
    # With the cutoff under every value, the zeros of ``mean0`` are ON cells whose mean is zero.
    cut = -1.0 if variant in ("mean0", "rawmean0") else 30.0
    ctx.state.cell_gating.thresh_frac_on["gfp"] = cut
    groups = (ALONE if variant.startswith("raw") else GROUPS) if grouped else []
    ctx.state.selection.selections = [make_selection(name=n, wells=w) for n, w in groups]
    ctx.state.selection.selected_wells = set(WELLS)
    ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
    ctx.runtime.barplot.well_display_label = lambda well: well
    ctx.state.plot.use_sem = True
    group = BarGroup("g", members=[ReplicateSet(n, w) for n, w in groups], solo_wells=[] if grouped else list(WELLS))
    return ctx, group, cut


def _csv_values(ctx, group, out, monkeypatch) -> dict:
    """``{(member, t): (fold change, its SEM)}`` as the bar export writes them."""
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
    values = {}
    for path in out.glob("*.csv"):
        with path.open(newline="") as fh:
            for row in csv.DictReader(fh):
                t = next(float(v) for k, v in row.items() if k.startswith("timepoint"))
                values[row["member"], t] = tuple(float(row[k]) if row[k] else math.nan
                                                 for k in ("fold_change_mean", "fold_change_sem"))
        path.unlink()
    return values


def _six(item) -> tuple:
    return (item.mean, item.spread, item.frac, item.frac_spread, item.n_above, item.n_above_spread)


def _line(ctx, cut: float) -> dict:
    series, _band = collect_line_series(ctx, threshold=cut, use_sem=True, include_cdf=False)
    by_field = ctx.state.plot.use_fov_replicates
    return {(s.key, p.t): (p.mean, p.spread, p.frac, p.frac_spread,
                           *((p.n_above_pf_mean, p.n_above_pf_spread) if by_field else (p.n_above, p.n_above_spread)))
            for s in series for p in s.points}


def _same(got, want, where) -> None:
    """Values and spreads, pair by pair; an undefined value's spread says nothing."""
    for i in range(0, len(want), 2):
        assert got[i] == pytest.approx(want[i], nan_ok=True, abs=1e-6), (where, i)
        if not math.isnan(want[i]):
            assert got[i + 1] == pytest.approx(want[i + 1], nan_ok=True, abs=1e-6), (where, i + 1)


#: A setting: (Baseline timepoint, control's operation, baseline's operation, order). No control operation: vs control off.
BOTH = ("24", "ratio", "ratio", "ctrl_first")
MIXED = ("24", "subtract", "ratio", "ctrl_first")
SUBTRACT = ("24", "subtract", "subtract", "ctrl_first")
EARLIEST = ("", "ratio", "ratio", "ctrl_first")
T0_FIRST = ("24", "ratio", "subtract", "t0_first")
ALONE_T0 = ("24", None, "ratio", "ctrl_first")
SETTINGS = {
    "whole": (ALONE_T0,),
    "norows24": (BOTH, T0_FIRST),
    "off24": (BOTH, SUBTRACT),
    "mean0": (BOTH, MIXED),
    "off_first": (EARLIEST,),
    "rawzero": (MIXED,),
    "rawmean0": (MIXED,),
}
#: The settings whose export is run too.
EXPORTED = {("norows24", BOTH), ("rawzero", MIXED)}


@pytest.mark.parametrize("grouped", [True, False], ids=["sets", "wells"])
@pytest.mark.parametrize("variant", SETTINGS)
def test_the_bar_tab_the_exported_bars_and_their_csv_are_line_graphs_numbers(qtbot, plates, tmp_path, monkeypatch,
                                                                            variant, grouped):
    ctx, group, cut = _shell(qtbot, plates, variant, grouped)
    plot = ctx.state.plot
    plot.fc_vs_t0_on, plot.fc_control = True, ControlRef.for_well("A01")
    # The events spread has its own series when fields are the replicates; one plate is enough to read it.
    by_fields = (False, True) if variant == "whole" else (False,)
    for by_field, setting in ((f, s) for f in by_fields for s in SETTINGS[variant]):
        chosen, op_ctrl, op_t0, order = setting
        vs_control = op_ctrl is not None
        plot.use_fov_replicates, plot.fc_baseline_tp, plot.fc_vs_control_on = by_field, chosen, vs_control
        plot.fc_op_ctrl, plot.fc_op_t0 = op_ctrl or op_t0, op_t0
        plot.fc_order = order
        line = _line(ctx, cut)
        tab = {(i.key, i.tp): _six(i) for i in collect_bar_items(ctx, TPS)[1]}
        batch = {(i.key, i.tp): _six(i) for i in collect_bar_items_for_group(
            ctx, group, TPS, val_col="gfp_mean_intensity", threshold=cut, use_sem=True, per_fov_spread=by_field,
            fc_state=fc.fold_change_state(ctx))}
        written = None
        if (variant, setting) in EXPORTED:
            written = _csv_values(ctx, group, tmp_path / "out", monkeypatch)
            assert set(written) == set(tab)
        assert set(tab) == set(batch) >= set(line) and line
        for key, want in line.items():
            where = (key, by_field, setting)
            for bar in (tab[key], batch[key]):
                # A control with no mean at the bar's own timepoint blanks all three of its panels, where Line
                # Graphs keeps the fraction and the events: a difference in what is drawn, not in the baseline.
                blank = vs_control and math.isnan(bar[0]) and math.isnan(bar[2]) and math.isnan(bar[4])
                _same(bar[:2] if blank else bar, want[:2] if blank else want, where)
            if written is not None:
                _same(written[key], want[:2], where)


@pytest.mark.parametrize("order, mean", [("ctrl_first", "value"), ("t0_first", "undefined")])
def test_a_control_without_the_baseline_timepoint(qtbot, plates, order, mean):
    """*Control first* takes the earliest timepoint the control has; *Baseline first* has nothing to divide by."""
    ctx, _group, _cut = _shell(qtbot, plates, "norows24", True)
    plot = ctx.state.plot
    plot.fc_vs_t0_on, plot.fc_vs_control_on, plot.fc_order = True, True, order
    plot.fc_baseline_tp, plot.fc_control = "24", ControlRef.for_well("A01")
    bar = next(i for i in collect_bar_items(ctx, TPS)[1] if (i.key, i.tp) == ("mix", 48.0))
    if mean == "value":
        assert bar.baseline_ts == (0.0, 0.0, 0.0) and bar.has_mean and bar.has_frac
    else:
        assert not bar.has_mean and not bar.has_frac and math.isnan(bar.n_above)


@pytest.mark.parametrize("grouped", [True, False])
@pytest.mark.parametrize("variant,panels", [("rawzero", ((1, "frac"), (2, "n_above"))), ("rawmean0", ((0, "mean"),))])
def test_a_subtracted_control_makes_a_raw_zero_a_baseline_and_an_equal_member_none(
        qtbot, plates, variant, panels, grouped):
    """Control subtracted, baseline a ratio: B01's zero at 24 h is ``0 - control``, which divides; A02, equal to the
    control there, leaves ``0``, which does not. Grouped and ungrouped wells resolve their baselines separately."""
    ctx, group, cut = _shell(qtbot, plates, variant, grouped)
    zero, same = ("zero", "same") if grouped else ("B01", "A02")
    plot = ctx.state.plot
    plot.fc_vs_t0_on, plot.fc_vs_control_on = True, True
    plot.fc_baseline_tp, plot.fc_control = "24", ControlRef.for_well("A01")
    plot.fc_op_ctrl, plot.fc_op_t0 = "subtract", "ratio"
    line = _line(ctx, cut)
    drawn = [collect_bar_items(ctx, TPS)[1]]
    if grouped:
        drawn.append(collect_bar_items_for_group(
            ctx, group, TPS, val_col="gfp_mean_intensity", threshold=cut, use_sem=True, per_fov_spread=False,
            fc_state=fc.fold_change_state(ctx)))
    for bars in drawn:
        at = {(i.key, i.tp): i for i in bars}
        for axis, field in panels:
            assert getattr(at[zero, 48.0], field) == pytest.approx(line[zero, 48.0][2 * axis])
            assert math.isfinite(getattr(at[zero, 48.0], field))
            assert math.isnan(getattr(at[same, 48.0], field)) and math.isnan(line[same, 48.0][2 * axis])


def test_a_sample_with_no_control_stays_undefined(qtbot, plates):
    """Per-sample controls, and B01 assigned none: nothing is subtracted from its raw zero."""
    ctx, group, cut = _shell(qtbot, plates, "rawzero", True)
    plot = ctx.state.plot
    plot.fc_vs_t0_on, plot.fc_vs_control_on = True, True
    plot.fc_baseline_tp, plot.fc_control = "24", None
    plot.fc_control_mode, plot.fc_control_map = "per_member", {"same": ControlRef.for_well("A01")}
    plot.fc_op_ctrl, plot.fc_op_t0 = "subtract", "ratio"
    line = _line(ctx, cut)
    for bars in (collect_bar_items(ctx, TPS)[1], collect_bar_items_for_group(
            ctx, group, TPS, val_col="gfp_mean_intensity", threshold=cut, use_sem=True, per_fov_spread=False,
            fc_state=fc.fold_change_state(ctx))):
        at = {(i.key, i.tp): i for i in bars}
        assert at["zero", 48.0].fc_outcome == "unmapped"
        assert math.isnan(at["zero", 48.0].frac) and math.isnan(at["zero", 48.0].n_above)
        assert math.isnan(line["zero", 48.0][2])


def test_a_control_with_no_value_anywhere_leaves_the_member_s_points_as_they_were():
    points = [(0.0, 5.0), (24.0, 6.0)]
    assert fc.where_control_divides(points, {0.0: (0.0, 0.0), 24.0: (0.0, 0.0)}, "ratio") == points
    assert fc.where_control_divides(points, {24.0: (0.0, 0.0)}, "subtract") == points[1:]


def test_each_exported_panel_names_the_baseline_its_own_numbers_use(qtbot, plates):
    """No ON cell in the control at 24 h: there is no mean to subtract, but a fraction and a count of zero are
    there, so only the mean panel moves off 24 h."""
    ctx, group, cut = _shell(qtbot, plates, "off24", True)
    plot = ctx.state.plot
    plot.fc_vs_t0_on, plot.fc_vs_control_on = True, True
    plot.fc_baseline_tp, plot.fc_control = "24", ControlRef.for_well("A01")
    plot.fc_op_ctrl = plot.fc_op_t0 = "subtract"
    from review.features.batch_export import BarBatchExportPanel

    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    panel._export_val_col_for = lambda _cb: "gfp_mean_intensity"
    with panel._app_group_scope(group), panel._app_val_col_scope("gfp_mean_intensity"):
        fig = panel._render_bar_group_figure(group, 48.0, "48", cut, True, "SEM", fc_state=panel._fc_state())
    titles = [" ".join(ax.get_title().split()) for ax in fig.axes[:3]]
    assert "vs first timepoint (subtraction)" in titles[0], titles
    # B02 has nothing at 24 h at all, so it is the one of three taken against its first timepoint.
    for title in titles[1:]:
        assert "vs 24 h; first timepoint for 1 of 3 (subtraction)" in title, titles
    assert "vs 24 h (subtraction)" in " ".join(fig.axes[1].get_ylabel().split())


def test_the_export_leaves_the_raw_columns_alone(qtbot, plates, tmp_path, monkeypatch):
    ctx, group, _cut = _shell(qtbot, plates, "off24", True)
    plot = ctx.state.plot
    rows = {}
    for chosen in ("", "24"):
        plot.fc_vs_t0_on, plot.fc_baseline_tp = True, chosen
        from review.features.batch_export import BarBatchExportPanel

        panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
        jobs: dict = {}
        out = tmp_path / f"out{chosen or 0}"
        out.mkdir()
        monkeypatch.setattr(panel, "_groups_for_export", lambda: [group])
        monkeypatch.setattr(panel, "_selected_tps", lambda: ["48"])
        monkeypatch.setattr(panel, "_resolve_out_dir", lambda out=out: out)
        monkeypatch.setattr(panel, "_save_figure", lambda *a, **k: None)
        monkeypatch.setattr(panel, "_write_cell_rows_for", lambda *a, **k: None)
        monkeypatch.setattr(panel, "_run_batch_jobs", lambda **kw: jobs.update(kw))
        panel._run_batch()
        assert jobs["run_job_fn"](jobs["jobs"][0], out) is None
        with next(out.glob("*.csv")).open(newline="") as fh:
            rows[chosen] = list(csv.DictReader(fh))
    assert [r["fold_change_mean"] for r in rows[""]] != [r["fold_change_mean"] for r in rows["24"]]
    raw = [[{k: v for k, v in r.items() if not k.startswith("fold_change")} for r in rows[c]] for c in ("", "24")]
    assert raw[0] == raw[1]
