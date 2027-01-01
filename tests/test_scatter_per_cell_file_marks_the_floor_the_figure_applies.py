"""The scatter per-cell file's floor markers pick the cells the figure drew.

A floor of 0 is off, and a floor is a minimum on the channel's mean intensity, so it says nothing about a total. Both
writers of the file are driven on a minimal shell holding the mini dataset: the Scatter tab's Save menu and the Batch
Export panel's Run button. The expected cells are read from the dataset's values with plain comparisons, and from the
figure's own CSV.
"""
from __future__ import annotations

import csv

import pytest

pytest.importorskip("PySide6")

from review.domain.batch_models import BarGroup, ReplicateSet  # noqa: E402
from tests.test_batch_export_scatter_cell_file_uses_the_run_s_axes import _build_scatter_page, _read  # noqa: E402

MEAN, TOTAL, MCHERRY = "gfp_mean_intensity", "gfp_total_intensity", "mcherry_mean_intensity"
MCHERRY_FLOOR = 51.0        # above only the lowest mCherry values, so cells with a GFP at or below zero stay drawn
WELLS = ["A01", "A02", "B01"]

#: id -> (GFP floor, what is subtracted from every GFP mean, the X property, the X column)
CASES = {
    "floor off, values at and below zero": (0.0, 103.0, "Mean Intensity", MEAN),
    "a floor on the mean, X a total": (103.5, 0.0, "Total Intensity", TOTAL),
    "a floor on the mean, X the mean": (103.5, 0.0, "Mean Intensity", MEAN),
}


@pytest.fixture(params=list(CASES), ids=list(CASES))
def case(request, qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from tests._minimal_shell import load_dataset, minimal_shell
    from tests.fixtures.mini_dataset import build_mini_dataset

    floor, shift, metric, col = CASES[request.param]
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: 0))
    data = build_mini_dataset(tmp_path / "mini")
    for path in data.glob("*.csv"):
        with open(path, newline="") as fh:
            rows = list(csv.DictReader(fh))
        if not rows or MEAN not in rows[0]:
            continue
        for row in rows:
            row[TOTAL] = str(float(row[MEAN]) / 2)      # a total below every floor on the mean
            row[MEAN] = str(float(row[MEAN]) - shift)
        with open(path, "w", newline="") as fh:
            writer = csv.DictWriter(fh, rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    ctx, window = minimal_shell(qtbot, saves=True)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, data)
    ctx.state.cell_gating.fluor_gates.update(gfp=floor, mcherry=MCHERRY_FLOOR)
    return ctx, floor, metric, col


def _check(rows, figure_cells, floor, col):
    """*rows* of the per-cell file against the values themselves, and against the figure's own cells when the figure's
    file names them."""
    judged = floor != 0.0 and col == MEAN
    assert [int(r["plot_x_above_floor"]) for r in rows] == [
        int(float(r[col]) > floor) if judged else 1 for r in rows]
    assert [int(r["plot_y_above_floor"]) for r in rows] == [int(float(r[MCHERRY]) > MCHERRY_FLOOR) for r in rows]
    assert 0 < sum(int(r["plot_y_above_floor"]) for r in rows) < len(rows)
    if floor == 0.0:
        assert any(float(r[col]) <= 0 and r["plot_y_above_floor"] == "1" for r in rows)
    marked = {(r["well_label"], int(r["nucleus_id"]), float(r[col]), float(r[MCHERRY])) for r in rows
              if r["plot_x_above_floor"] == r["plot_y_above_floor"] == r["plot_axes_finite"] == "1"}
    assert marked and (figure_cells is None or marked == figure_cells)


def test_the_batch_export_s_per_cell_file_marks_its_figure_s_cells(qtbot, case, tmp_path):
    from review.features.batch_export import ScatterBatchExportPanel

    ctx, floor, metric, col = case
    panel = ScatterBatchExportPanel(ctx, None, scatter_mode="cells", use_sidebar_groups=False)
    qtbot.addWidget(panel)
    x_attr, y_attr = panel._axis_attrs
    panel._picks[x_attr].channel, panel._picks[y_attr].channel = "gfp", "mcherry"
    panel._picks[x_attr].metric = metric
    panel._groups = [BarGroup("Cond1", members=[ReplicateSet("RepA", ["A01", "A02"])], solo_wells=["B01"])]
    out = tmp_path / "out"
    panel._out_dir_edit.setText(str(out))
    panel._out_dir_edit.editingFinished.emit()
    panel._cell_rows_cb.setChecked(True)
    panel._scatter_split_tp_cb.setChecked(True)
    for box, key in zip(panel._tp_lb.boxes(), panel._tp_lb.keys(), strict=True):
        box.setChecked(key == "0.0")
    panel._run_btn.click()
    qtbot.waitUntil(lambda: panel._export_run is None, timeout=60000)

    (cells,) = out.glob("*_cells.csv")
    figure = {(r["well"], int(r["nucleus_id"]), float(r["x"]), float(r["y"]))
              for r in _read(out / cells.name.replace("_cells.csv", ".csv"))[1]}
    _check(_read(cells)[1], figure, floor, col)


def test_the_scatter_tab_s_save_cell_data_marks_the_drawn_cells(qtbot, case, tmp_path, monkeypatch):
    from PySide6.QtGui import QAction

    from review.core.ui_helpers import SAVE_CELL_DATA_LABEL
    from review.features.export import service

    ctx, floor, metric, col = case
    frame, band_host = _build_scatter_page(ctx)
    st = ctx.state.scatter
    st.ch_x, st.ch_y, st.metric_x, st.metric_y = "GFP", "MCHERRY", metric, "Mean Intensity"
    ctx.state.selection.selected_wells = set(WELLS)
    ctx.runtime.scatter.tp_selections = {"0.0": True}
    saved = []

    def _ask(_ctx, title, _default):
        saved.append(tmp_path / f"{len(saved)}.csv")
        return str(saved[-1])

    monkeypatch.setattr(service, "ask_save_csv", _ask)
    actions: dict = {}      # the per-cell page is built first, so its entry is the first of each name
    for action in band_host.findChildren(QAction) + frame.findChildren(QAction):
        actions.setdefault(action.text(), action)
    said = []
    monkeypatch.setattr(service, "_warn", lambda *a: said.append(a[1:]))
    monkeypatch.setattr(service, "_error", lambda *a: said.append(a[1:]))
    actions["Save plot data…"].trigger()
    actions[SAVE_CELL_DATA_LABEL].trigger()
    assert len(saved) == 2, said
    qtbot.waitUntil(lambda: saved[1].exists() and ctx.runtime.export.cell_cancel is None, timeout=30000)

    _, plotted = _read(saved[0])        # no nucleus id in this file: the cells are compared by their values
    _, rows = _read(saved[1])
    drawn = sorted((float(r[col]), float(r[MCHERRY])) for r in plotted)
    _check(rows, None, floor, col)
    assert drawn == sorted((float(r[col]), float(r[MCHERRY])) for r in rows
                           if r["plot_x_above_floor"] == r["plot_y_above_floor"] == r["plot_axes_finite"] == "1")
