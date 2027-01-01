"""Every timepoint a Scatter figure writes is in the hours Properties ▸ Time gives it, with the correction said on the figure
once: in its title, or at the foot of a stack of panels, which has none. With no correction the words are the plain ones.
"""
from __future__ import annotations

import pytest
from matplotlib.text import Text

from domain.selections_format import make_selection
from review.features.export.style import style_sidebar
from review.features.scatter import controller
from tests._minimal_shell import build_page
from tests.fixtures.mini_dataset import build_mini_dataset

MARK = "filename value × 4 + 2"
COLS = ("gfp_mean_intensity", "mcherry_mean_intensity")
#: Holds every cell of 24 h and none of 48 h on either well.
GATE = {"name": "g", "x0": 100.0, "x1": 190.0, "y0": 50.0, "y1": 150.0, "x_col": COLS[0], "y_col": COLS[1]}
PLAIN, CORRECTED = {24: "24 h", 48: "48 h"}, {24: "98 h", 48: "194 h"}


@pytest.fixture
def ctx(qtbot, tmp_path):
    ctx, window, *_ = build_page(qtbot, "Scatter Plot", build_mini_dataset(tmp_path / "plate"))
    ctx.state.selection.selections = [make_selection(name="low", wells=["A01"]), make_selection(name="high", wells=["B02"])]
    controller.update_scatter_menus(ctx)
    ctx.state.cell_gating.scatter_gates = [dict(GATE)]
    ctx.runtime.scatter.agg_tp_selections = {"24": True, "48": True}
    return ctx


def _correct(ctx) -> None:
    ctx.state.plot.time_scale, ctx.state.plot.time_offset = 4.0, 2.0


def _texts(fig) -> list[str]:
    fig.canvas.draw()
    return [t.get_text().replace("\n", " ") for t in fig.findobj(Text) if t.get_visible() and t.get_text().strip()]


def _cells(ctx, hours, *, color=False, layout="Overlay") -> list[str]:
    live = ctx.runtime.scatter.tp_selections
    ctx.runtime.scatter.tp_selections = {tp: float(tp) in hours for tp in live}
    ctx.state.scatter.color_by_tp, ctx.state.scatter.layout = color, layout
    controller.redraw_scatter_orchestrate(ctx)
    return _texts(ctx.widgets.get("_scatter_fig"))


def _has_no_filename_hour(texts) -> bool:
    return not any(PLAIN[24] in t or PLAIN[48] in t for t in texts)


def test_the_title_of_one_cloud(ctx):
    title = "Scatter: GFP Mean Intensity vs MCHERRY Mean Intensity"
    assert f"{title} (48 h)" in _cells(ctx, {48}) and f"{title} (24 h–48 h, 2 tps)" in _cells(ctx, {24, 48})
    _correct(ctx)
    assert f"{title} (194 h, {MARK})" in _cells(ctx, {48})
    both = _cells(ctx, {24, 48})
    assert f"{title} (98 h–194 h, 2 tps; {MARK})" in both and _has_no_filename_hour(both)


@pytest.mark.parametrize("corrected", [False, True])
@pytest.mark.parametrize("more", [{}, {"color": True}, {"layout": "Separate axes"}], ids=["overlay", "by time", "separate"])
def test_the_key_the_gate_and_the_foot_of_the_stack(ctx, more, corrected):
    if corrected:
        _correct(ctx)
    said, texts = CORRECTED if corrected else PLAIN, _cells(ctx, {24, 48}, **more)
    # A gate's rows, once a group; the key of a cloud colored by time, once a panel.
    assert [texts.count(f"{said[24]}: 100.0%"), texts.count(f"{said[48]}: 0.0%")] == [2, 2]
    assert [texts.count(said[24]), texts.count(said[48])] == ([2, 2] if more.get("color") else [0, 0])
    assert sum(MARK in t for t in texts) == (1 if corrected else 0)
    if more:
        foot = "GFP Mean Intensity  (log₁₀, +1)" + (f" · hours: {MARK}" if corrected else "")
        assert foot in texts
    assert _has_no_filename_hour(texts) == corrected


def test_a_stack_that_writes_no_hour_says_nothing_of_the_correction(ctx):
    _correct(ctx)
    assert not any(MARK in t for t in _cells(ctx, {48}, layout="Separate axes"))
    assert any(MARK in t for t in _cells(ctx, {48}, color=True))


def test_the_aggregate_s_title_and_its_key(ctx):
    def drawn():
        controller.redraw_scatter_agg_orchestrate(ctx)
        return _texts(ctx.widgets.get("_scatter_agg_fig"))

    plain = drawn()
    assert {"Per-well aggregate (24 h to 48 h)", "24 h", "48 h"} <= set(plain)
    _correct(ctx)
    texts = drawn()
    assert {f"Per-well aggregate (98 h to 194 h; {MARK})", "98 h", "194 h"} <= set(texts) and _has_no_filename_hour(texts)


@pytest.mark.parametrize("plot", ["scatter_cells", "scatter_agg"])
def test_properties_offers_the_correction_and_its_box_changes_the_figure(ctx, plot):
    from PySide6.QtWidgets import QWidget

    _cells(ctx, {48})
    controller.redraw_scatter_agg_orchestrate(ctx)
    # The page on show and its view, which is what a change of the correction draws again.
    ctx.window._current_centre_tab = lambda: "Scatter Plot"
    ctx.state.scatter.mode = "cells" if plot == "scatter_cells" else "aggregate"
    panel = style_sidebar(ctx.window, plot)
    (box,) = [w for w in panel.findChildren(QWidget) if w.property("specId") == "time_shift"]
    box.stepBy(2)
    assert ctx.state.plot.time_offset == 2.0
    texts = _texts(ctx.widgets.get("_scatter_fig" if plot == "scatter_cells" else "_scatter_agg_fig"))
    assert any(("50 h, filename value + 2" if plot == "scatter_cells" else "26 h to 50 h; filename value + 2") in t for t in texts)


@pytest.mark.parametrize("corrected", [False, True])
def test_batch_export_says_the_same_over_several_timepoints(ctx, tmp_path, monkeypatch, corrected):
    from review.domain.batch_models import BarGroup
    from review.features.batch_export.scatter_panel import ScatterAxes, ScatterBatchExportPanel

    if corrected:
        _correct(ctx)
    said, tail = (CORRECTED, f"; {MARK}") if corrected else (PLAIN, "")
    panel, figures = ScatterBatchExportPanel(ctx, None, use_sidebar_groups=False), {}
    panel._scat.color_tp = True
    monkeypatch.setattr(panel, "_save_figure", lambda fig, *_a, title="", **_k: figures.update({title: _texts(fig)}))
    group, csv = BarGroup("G", members=[], solo_wells=["A01", "B02"]), tmp_path / "agg.csv"
    axes = ScatterAxes(mode="cells", col_x=COLS[0], col_y=COLS[1], ch_x_base="gfp", ch_y_base="mcherry",
                       figure_options=panel._scat)
    assert panel._run_scatter_cells_multi_tp_job(group, [24.0, 48.0], None, tmp_path / "a", "png", axes) is None
    stat = [f"Mean Fluorescence {c} (Mean Intensity)" for c in ("GFP", "MCHERRY")]
    axes = ScatterAxes(mode="aggregate", stat_x=stat[0], stat_y=stat[1])
    assert panel._run_scatter_agg_multi_tp_job(group, [24.0, 48.0], csv, tmp_path / "b", "png", axes) is None
    cells, points = (figures[f"G — Scatter {what} (all selected tps{tail})"] for what in ("Cells", "Aggregate"))
    assert [cells.count(said[24]), cells.count(said[48])] == [2, 2]
    assert [cells.count(f"{said[24]}: 100.0%"), cells.count(f"{said[48]}: 0.0%")] == [2, 2]
    assert {f"{w} ({said[t]})" for w in ("A01", "B02") for t in (24, 48)} <= set(points)
    assert panel._run_scatter_agg_job(group, 48.0, None, tmp_path / "c", "png", axes) is None
    (one,) = [texts for title, texts in figures.items() if title.startswith("G — Scatter Aggregate (") and "all" not in title]
    assert {f"A01 ({said[48]})", f"B02 ({said[48]})"} <= set(one)
    # The file beside it keeps the hours of the file names, which its timepoint column is in.
    assert "A01 (24 h)" in csv.read_text() and "98 h" not in csv.read_text()
