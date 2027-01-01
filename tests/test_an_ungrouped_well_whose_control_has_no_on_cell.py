"""Line Graphs draws and exports wells whose control has no ON cell at any timepoint.

The control's mean is then undefined everywhere, so **vs control** blanks each well's mean and nothing else. A single
well's point carries no events spread, which a replicate set's does.
"""
from __future__ import annotations

import csv
import math

import pytest
from matplotlib.figure import Figure

from domain.selections_format import make_selection
from review.domain.batch_models import BarGroup
from review.domain.control_ref import ControlRef
from review.features.batch_export._line_series_runner import collect_line_series_for_group
from review.features.export import service
from review.features.lineplot.controller import collect_line_series, redraw_line_plots
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.mini_dataset import build_mini_dataset

CUT = 30.0
NAN = math.nan


def _plate(dest):
    """A01, the control, has no cell over the cutoff. A02 has two ON cells of four per field at 0 h and four at 24 h."""
    plate = build_mini_dataset(dest, n_fovs=2)
    for well in ("A01", "A02"):
        path = plate / f"mini_{well}.csv"
        with path.open(newline="") as fh:
            rows = list(csv.DictReader(fh))
        for row in rows:
            on = well == "A02" and (row["timepoint"] == "24h" or int(row["nucleus_id"]) % 2 == 0)
            row["gfp_mean_intensity"] = 50 if on else 10
        with path.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    return plate


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return _plate(tmp_path_factory.mktemp("no_on_control") / "plate")


@pytest.fixture
def ctx(qtbot, plate):
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, plate)
    ctx.state.cell_gating.thresh_frac_on["gfp"] = CUT
    ctx.state.selection.selections = []
    ctx.state.selection.selected_wells = {"A02"}
    fc = ctx.state.plot
    fc.fc_vs_control_on, fc.fc_vs_t0_on, fc.fc_control = True, False, ControlRef.for_well("A01")
    return ctx


def _values(series, by_field: bool) -> list:
    """The mean, fraction and events the panels draw: with fields as replicates the events are the fields' mean."""
    return [v for p in series.points for v in (p.mean, p.frac, p.n_above_pf_mean if by_field else p.n_above)]


#: Per operation: the fraction and the events per field at 0, 24 and 48 h. A ratio over nothing ON is undefined;
#: subtracting the control's zero fraction and zero events is not. Without fields the events are the two fields'.
WANT = {"ratio": [(NAN, NAN)] * 3, "subtract": [(0.5, 3.0), (1.0, 6.0), (0.5, 3.0)]}


def _want(op: str, by_field: bool) -> list:
    return [v for frac, n in WANT[op] for v in (NAN, frac, n if by_field else 2 * n)]


@pytest.mark.parametrize("by_field", [False, True])
@pytest.mark.parametrize("op", WANT)
def test_the_tab_and_the_batch_lines_collect_the_well(ctx, op, by_field):
    ctx.state.plot.fc_op_ctrl, ctx.state.plot.use_fov_replicates = op, by_field
    tab, _ = collect_line_series(ctx, threshold=CUT, use_sem=True, include_cdf=False)
    batch = collect_line_series_for_group(
        ctx, BarGroup("g", solo_wells=["A02"]), threshold=CUT, use_sem=True, val_col="gfp_mean_intensity",
        fluor_gates={}, fc_state=(True, "A01", False))
    for series in (tab, batch):
        assert [s.key for s in series] == ["A02"]
        assert _values(series[0], by_field) == pytest.approx(_want(op, by_field), nan_ok=True)
        # A well has no events spread; the fields' is measured, and undefined beside an undefined count.
        assert [p.n_above_spread for p in series[0].points] == [0.0] * 3


@pytest.mark.parametrize("op, drawn", [("ratio", ([], [], [])),
                                      ("subtract", ([], [0.5, 1.0, 0.5], [6.0, 12.0, 6.0]))])
def test_the_page_draws_and_reports_no_fold_change_shortfall(ctx, op, drawn, monkeypatch):
    ctx.state.plot.fc_op_ctrl = op
    fig = Figure()
    axes = fig.subplots(1, 4)
    for name, ax in zip(("_line_ax_mean", "_line_ax_frac", "_line_ax_n", "_line_ax_cdf"), axes):
        ctx.widgets.register(name, ax)
    ctx.widgets.register("_line_fig", fig)
    ctx.widgets.register("_line_canvas", type("Canvas", (), {"draw_idle": lambda self: None})())
    said: list = []
    monkeypatch.setattr(type(ctx.notify), "set_status", lambda _self, text: said.append(text))

    def redraw() -> list:
        redraw_line_plots(ctx, apply_ax_style=lambda *a, **k: None, all_fluor_values=None,
                          all_fluor_values_filtered=None, warn="#000000")
        return [[float(y) for line in ax.lines for y in line.get_ydata()] for ax in axes[:3]]

    assert redraw() == list(drawn)
    assert said[-1].startswith("1 well(s)  |  ")
    ctx.state.selection.selections = [make_selection(name="one", wells=["A02"])]
    assert redraw() == list(drawn)
    assert said[-1] == "1 replicate set(s)  ·  1 well(s)"


def test_the_csv_leaves_the_undefined_cells_empty(ctx, tmp_path, monkeypatch):
    out = tmp_path / "line.csv"
    monkeypatch.setattr(service, "ask_save_csv", lambda *a, **k: str(out))
    service.export_plot_data(ctx)
    with out.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["fold_change_mean"], r["fold_change_sem"]) for r in rows] == [("", "")] * 3


def test_batch_export_draws_and_writes_the_lines(ctx, tmp_path, monkeypatch):
    from review.features.batch_export.line_panel import LineBatchExportPanel

    ctx.state.plot.fc_op_ctrl = "subtract"
    panel = LineBatchExportPanel(ctx, None, use_sidebar_groups=False)
    jobs: dict = {}
    drawn: list = []
    monkeypatch.setattr(panel, "_groups_for_export", lambda: [BarGroup("g", solo_wells=["A02"])])
    monkeypatch.setattr(panel, "_resolve_out_dir", lambda: tmp_path)
    monkeypatch.setattr(panel, "_export_val_col_for", lambda _cb: "gfp_mean_intensity")
    monkeypatch.setattr(panel, "_save_figure", lambda fig, *a, **k: drawn.extend(
        [float(y) for line in ax.lines for y in line.get_ydata()] for ax in fig.axes))
    monkeypatch.setattr(panel, "_write_cell_rows_for", lambda *a, **k: None)
    monkeypatch.setattr(panel, "_run_batch_jobs", lambda **kw: jobs.update(kw))
    panel._run_batch()
    assert [jobs["run_job_fn"](job, tmp_path) for job in jobs["jobs"]] == [None]
    (path,) = tmp_path.glob("*.csv")
    with path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["fold_change_mean"], r["fold_change_sem"]) for r in rows] == [("", "")] * 3
    assert [0.5, 1.0, 0.5] in drawn and [6.0, 12.0, 6.0] in drawn


def test_the_agent_reads_the_lines(ctx):
    from review.features.agent._draw_values import lines

    ctx.state.plot.fc_op_ctrl = "subtract"
    rows = lines(ctx).values
    assert [(r["value"], r["fraction_on"], r["cells_on"]) for r in rows] == [
        (None, 0.5, 6.0), (None, 1.0, 12.0), (None, 0.5, 6.0)]
