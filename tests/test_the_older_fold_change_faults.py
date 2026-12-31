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
