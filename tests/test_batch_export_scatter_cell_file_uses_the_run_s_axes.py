"""A batch per-cell CSV is cut as the export drew: on its axes and its display, not the source tab's.

Real panels on a minimal shell holding the mini dataset, driven through the panel's Run button. The Scatter page is
set to the columns the export does *not* plot, and each channel has its own floor and ON cutoff, so a file taking
either from the page differs in its header and in its marker values.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from review.domain.batch_models import BarGroup, ReplicateSet  # noqa: E402

GFP, MCHERRY = "gfp_mean_intensity", "mcherry_mean_intensity"
#: Inside the group's values (GFP 101..126 at 0 h, mCherry 50.5..63), so each splits them.
GFP_FLOOR, MCHERRY_FLOOR = 103.5, 55.75
GFP_ON, MCHERRY_ON = 113.5, 61.25
WELLS = {"A01", "A02", "B01"}


@pytest.fixture
def shell(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from tests._minimal_shell import load_dataset, minimal_shell
    from tests.fixtures.mini_dataset import build_mini_dataset

    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: 0))
    ctx, window = minimal_shell(qtbot, saves=True)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, build_mini_dataset(tmp_path / "mini"))
    gating = ctx.state.cell_gating
    gating.fluor_gates.update(gfp=GFP_FLOOR, mcherry=MCHERRY_FLOOR)
    gating.thresh_frac_on.update(gfp=GFP_ON, mcherry=MCHERRY_ON)
    return ctx


def _build_scatter_page(ctx):
    """The real Scatter page, with X = mCherry and Y = GFP: the reverse of what the export plots."""
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.core.ui_helpers import PLOTTING_BAND_KEY
    from review.features.scatter.controller import scatter_axis_channel, scatter_axis_metric_key
    from review.features.scatter.tab_view import build_scatter_tab
    from widgets.control_band import ControlBand

    frame, band_host = QWidget(), QWidget()
    QHBoxLayout(band_host)
    ctx.widgets.register(PLOTTING_BAND_KEY, ControlBand(band_host))
    build_scatter_tab(ctx, frame)
    st = ctx.state.scatter
    st.ch_x, st.ch_y, st.agg_ch_x, st.agg_ch_y = "MCHERRY", "GFP", "MCHERRY", "GFP"
    assert [scatter_axis_channel(ctx, "x", agg=agg) for agg in (False, True)] == ["MCHERRY", "MCHERRY"]
    # A Property of its own too: the aggregate export plots Mean, so the page's must not reach its file.
    st.agg_metric_x = "Total Intensity"
    assert scatter_axis_metric_key(ctx, "x", agg=True) == "total_intensity"
    return frame, band_host


def _run(qtbot, ctx, mode, out_dir, *, split_tp):
    from review.features.batch_export import ScatterBatchExportPanel

    panel = ScatterBatchExportPanel(ctx, None, scatter_mode=mode, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    x_attr, y_attr = panel._axis_attrs
    panel._picks[x_attr].channel, panel._picks[y_attr].channel = "gfp", "mcherry"
    panel._groups = [BarGroup("Cond1", members=[ReplicateSet("RepA", ["A01", "A02"])], solo_wells=["B01"])]
    panel._out_dir_edit.setText(str(out_dir))
    panel._out_dir_edit.editingFinished.emit()
    panel._cell_rows_cb.setChecked(True)
    panel._scatter_split_tp_cb.setChecked(split_tp)
    for box, key in zip(panel._tp_lb.boxes(), panel._tp_lb.keys(), strict=True):
        box.setChecked(key == "0.0")
    panel._run_btn.click()
    qtbot.waitUntil(lambda: panel._export_run is None, timeout=60000)
    return panel


def _read(path):
    lines = path.read_text().splitlines()
    notes = [line for line in lines if line.startswith("#")]
    rows = list(csv.DictReader(io.StringIO("\n".join(line for line in lines if not line.startswith("#")))))
    return notes, rows


def _cells_file(out_dir):
    found = sorted(out_dir.glob("*_cells.csv"))
    assert len(found) == 1, f"one group, one per-cell file; the folder holds {sorted(p.name for p in out_dir.iterdir())}"
    return found[0]


def _note(notes, key):
    return [line for line in notes if line.startswith(f"# {key}:")]


def _flags(rows, marker, col, cut):
    """``marker`` as the file has it, and as *col* against *cut* says it should be."""
    return [int(r[marker]) for r in rows], [int(float(r[col]) > cut) for r in rows]


@pytest.mark.parametrize("page_built", [True, False], ids=["page on other axes", "page never built"])
@pytest.mark.parametrize("split_tp", [True, False], ids=["per timepoint", "all timepoints"])
def test_the_per_cell_file_of_a_cells_export_is_cut_on_the_export_s_axes(qtbot, shell, tmp_path, page_built, split_tp):
    ctx = shell
    page = _build_scatter_page(ctx) if page_built else None
    out = tmp_path / "out"
    panel = _run(qtbot, ctx, "cells", out, split_tp=split_tp)

    assert "per-cell" not in panel._prog_lbl.text(), panel._prog_lbl.text()
    cells = _cells_file(out)
    notes, rows = _read(cells)
    assert _note(notes, "plot") == ["# plot: scatter_cells"]
    assert _note(notes, "axes") == [f"# axes: x={GFP}, y={MCHERRY}"]
    assert {r["well_label"] for r in rows} == WELLS and {r["timepoint_hours"] for r in rows} == {"0.0"}
    for marker, col, cut in (("plot_x_above_floor", GFP, GFP_FLOOR), ("plot_y_above_floor", MCHERRY, MCHERRY_FLOOR),
                             ("plot_above_threshold", GFP, GFP_ON)):
        got, want = _flags(rows, marker, col, cut)
        assert got == want and 0 < sum(want) < len(want), marker

    # The file's marked rows are the figure's points: same cells, same x and y.
    _, figure_rows = _read(out / cells.name.replace("_cells.csv", ".csv"))
    drawn = {(r["well_label"], int(r["nucleus_id"]), float(r[GFP]), float(r[MCHERRY])) for r in rows
             if r["plot_x_above_floor"] == r["plot_y_above_floor"] == r["plot_axes_finite"] == "1"}
    assert drawn == {(r["well"], int(r["nucleus_id"]), float(r["x"]), float(r["y"])) for r in figure_rows}
    assert drawn
    assert page is None or ctx.state.scatter.ch_x == "MCHERRY", "the export moved the page's axis"


@pytest.mark.parametrize("page_built", [True, False], ids=["page on another axis", "page never built"])
@pytest.mark.parametrize("split_tp", [True, False], ids=["per timepoint", "all timepoints"])
def test_the_per_cell_file_of_an_aggregate_export_is_cut_on_the_export_s_x(qtbot, shell, tmp_path, page_built,
                                                                           split_tp):
    ctx = shell
    page = _build_scatter_page(ctx) if page_built else None
    out = tmp_path / "out"
    panel = _run(qtbot, ctx, "aggregate", out, split_tp=split_tp)

    assert "per-cell" not in panel._prog_lbl.text(), panel._prog_lbl.text()
    notes, rows = _read(_cells_file(out))
    assert _note(notes, "plot") == ["# plot: scatter_aggregate"]
    assert _note(notes, "x axis") == [f"# x axis: aggregated from {GFP}"]
    assert {r["well_label"] for r in rows} == WELLS and {r["timepoint_hours"] for r in rows} == {"0.0"}
    got, want = _flags(rows, "plot_above_threshold", GFP, GFP_ON)
    assert got == want and 0 < sum(want) < len(want)
    assert page is None or ctx.state.scatter.agg_ch_x == "MCHERRY", "the export moved the page's axis"


def test_the_per_cell_file_of_an_aggregate_export_is_cut_on_the_export_s_property(qtbot, shell, tmp_path, monkeypatch):
    """The export's X Property is Total Intensity while the Scatter page's is Mean: the file takes the export's."""
    from review.features.batch_export import ScatterBatchExportPanel

    build = ScatterBatchExportPanel.__init__

    def total_on_x(self, *args, **kwargs):
        build(self, *args, **kwargs)
        self._picks[self._axis_attrs[0]].metric = "Total Intensity"

    monkeypatch.setattr(ScatterBatchExportPanel, "__init__", total_on_x)
    # A total of its own, twice each cell's mean, so the two Properties give different numbers.
    from tests._minimal_shell import load_dataset

    data_dir = Path(shell.state.dataset.data_dir)
    for table in data_dir.glob("*.csv"):
        rows = list(csv.DictReader(table.open()))
        if rows and GFP in rows[0]:
            for row in rows:
                row["gfp_total_intensity"] = str(float(row[GFP]) * 2)
            with table.open("w", newline="") as handle:
                writer = csv.DictWriter(handle, rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
    load_dataset(shell, data_dir)
    out = tmp_path / "out"
    panel = _run(qtbot, shell, "aggregate", out, split_tp=True)

    assert list(out.glob("*_cells.csv")), panel._prog_lbl.text()
    notes, _rows = _read(_cells_file(out))
    assert _note(notes, "x axis") == ["# x axis: aggregated from gfp_total_intensity"]


@pytest.mark.parametrize("shape", ["bars", "violins", "beeswarm", "histogram"])
def test_the_bar_per_cell_file_says_what_the_run_drew_not_what_the_bar_tab_shows(qtbot, shell, tmp_path, shape):
    from tests.test_batch_export_modes_run_off_the_gui_thread import _bar

    ctx = shell
    panel = _bar(ctx)
    qtbot.addWidget(panel)
    panel._bar.display = {"bars": "bar", "violins": "violin"}.get(shape, shape)
    ctx.state.bar.violin = shape == "bars"            # the tab shows the other
    panel._cell_rows_cb.setChecked(True)
    panel._groups = [BarGroup("One", members=[], solo_wells=["A01"])]
    panel._out_dir_edit.setText(str(tmp_path / "out"))
    panel._out_dir_edit.editingFinished.emit()
    panel._run_btn.click()
    qtbot.waitUntil(lambda: panel._export_run is None, timeout=60000)

    (cells,) = (tmp_path / "out").glob("*_cells.csv")
    (said,) = [line for line in _read(cells)[0] if line.startswith("# overlay:")]
    assert ("overlay is drawing them" in said) is (shape != "bars"), said
