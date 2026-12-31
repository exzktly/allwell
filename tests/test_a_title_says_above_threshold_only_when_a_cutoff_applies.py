"""``(above threshold)`` is written only where a cutoff chose the cells.

Reported: a Bar Plots title said it of a shape and of a spot count nobody had set a cutoff for, where every included cell
was in the mean. The same words stood on the other plots, the heat map, the Statistics report and an exported CSV.
"""

from __future__ import annotations

import ast
import dataclasses
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from review.core.threshold_note import cut_applies  # noqa: E402
from tests._repo_scan import parse_source  # noqa: E402
from tests.test_an_unset_on_cut_is_not_drawn_as_data import _draw, _draw_lines, bar_ctx, line_ctx  # noqa: E402, F401

SAID = "(above threshold)"


def _title(ax) -> str:
    return " ".join((ax.get_title() or ax.get_title(loc="left")).split())


def _gate_on(ctx) -> None:
    """A thresholding gate chosen: membership picks the cells, whatever the column."""
    ctx.state.cell_gating.use_scatter_thresh = True
    ctx.state.cell_gating.scatter_gates = [{"name": "g", "x0": 0, "x1": 1, "y0": 0, "y1": 1, "x_col": "a", "y_col": "b"}]


def test_what_a_cutoff_applies_to(bar_ctx):  # noqa: F811
    ctx, cells = bar_ctx, bar_ctx.state.cell_gating
    assert cut_applies(ctx, "gfp_mean_intensity"), "a readout channel's starting cutoff is a real one"
    assert not cut_applies(ctx, "phase_mean_intensity"), "nobody set it, and it cuts nothing"
    cells.thresh_frac_on["phase"] = 0.0
    assert cut_applies(ctx, "phase_mean_intensity"), "a stored zero is a choice"
    assert not cut_applies(ctx, "shape_area")
    assert not cut_applies(ctx, "gfp_smfish_count"), "it starts below any tally"
    cells.thresh_count_on["gfp"] = 0.0
    assert cut_applies(ctx, "gfp_smfish_count"), "cells with no spot are left out"
    cells.thresh_frac_on["gfp"] = float("nan")
    assert not cut_applies(ctx, "gfp_mean_intensity")
    _gate_on(ctx)
    assert cut_applies(ctx, "shape_area")


def test_the_bar_plots_title(bar_ctx):  # noqa: F811
    _draw(bar_ctx, "gfp")
    assert SAID in _title(bar_ctx.widgets.get("_ax_bar_mean"))
    _draw(bar_ctx, "phase")
    title = _title(bar_ctx.widgets.get("_ax_bar_mean"))
    assert title.startswith("PHASE") and "above" not in title


def test_the_line_graphs_title(line_ctx):  # noqa: F811
    _draw_lines(line_ctx, "gfp")
    assert SAID in _title(line_ctx.widgets.get("_line_ax_mean"))
    _draw_lines(line_ctx, "phase")
    title = _title(line_ctx.widgets.get("_line_ax_mean"))
    assert title.startswith("PHASE") and "above" not in title


def test_the_heat_map_title_and_color_bar(bar_ctx):  # noqa: F811
    from review.features.heatmap.controller import METRIC_FRACTION, METRIC_MEAN, METRIC_MEAN_ALL, _metric_axis_label, _metric_words

    channel = bar_ctx.state.channel
    channel.active_channel, channel.active_val_col = "gfp", "gfp_mean_intensity"
    assert _metric_words(METRIC_MEAN, bar_ctx) == METRIC_MEAN and "above threshold" in _metric_axis_label(METRIC_MEAN, bar_ctx)
    channel.active_channel, channel.active_val_col = "phase", "phase_mean_intensity"
    assert _metric_words(METRIC_MEAN, bar_ctx) == METRIC_MEAN_ALL
    assert _metric_axis_label(METRIC_MEAN, bar_ctx).endswith("(mean of all cells)")
    assert _metric_words(METRIC_FRACTION, bar_ctx) == METRIC_FRACTION
    assert _metric_words(METRIC_MEAN, bar_ctx, nw=object()) == METRIC_MEAN, "a nanowell grid names its own metric"


def test_the_response_curves_title():
    from review.features.response.controller import response_measurement_title

    asked = {"channel": "gfp", "metric_label": "Mean Intensity", "draws_fraction": False, "use_sem": True}
    data = SimpleNamespace(events=False, normalised=False, y_metric="mean")
    with_cut = response_measurement_title(data, **asked, above_threshold=True)
    without = response_measurement_title(data, **asked, above_threshold=False)
    assert SAID in with_cut and without == with_cut.replace(" " + SAID, "")


def test_the_statistics_report():
    from review.features.stats.controller import _build_header_lines, _statistic_words

    assert SAID in _statistic_words("mean", True) and "(all cells)" in _statistic_words("mean", False)
    assert _statistic_words("fraction", False) == _statistic_words("fraction", True)
    asked = {"test": "t", "channel_lbl": "PHASE", "stat_lbl": "Mean", "threshold": 0.0, "tp_str": "24", "is_ks": False,
             "use_fov": False}
    assert "Threshold:  0.00" in _build_header_lines(**asked, cut=True)
    assert "Threshold:  none (every included cell counts)" in _build_header_lines(**asked, cut=False)


def test_the_exported_cells_csv(bar_ctx):  # noqa: F811
    from review.features.export.cell_scope_compute import CellScope
    from review.features.export.service import _scope_block

    needed = {f.name: None for f in dataclasses.fields(CellScope)
              if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}
    for column, rule in (("gfp_mean_intensity", "gfp_mean_intensity > 50"),
                         ("phase_mean_intensity", "none (no cutoff applies to this column, so every included cell counts)")):
        scope = CellScope(**{**needed, "plot": "Bar Plots", "val_col": column, "threshold": 50.0, "timepoints": (24.0,)})
        lines = "\n".join(_scope_block(bar_ctx, scope, wells=[("", "A01")], missing_verdicts=(), header_len=1))
        assert f"# above-threshold rule: {rule}" in lines


def test_every_title_asks_whether_a_cutoff_applies():
    """The batch figures build their titles inside a run: each site passes ``cut_applies``' answer, not a guess."""
    asks = {}
    for path in ("barplot/_bar_panels.py", "lineplot/controller.py", "batch_export/base_panel.py", "batch_export/bar_panel.py",
                 "batch_export/response_panel.py", "response/controller.py", "stats/controller.py", "heatmap/controller.py"):
        from tests._repo_scan import REPO_ROOT
        tree = parse_source(REPO_ROOT / "review" / "features" / path)
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
        named = [getattr(c.func, "id", "") for c in calls]
        for call in calls:
            if getattr(call.func, "id", "") == "threshold_qualifier":
                assert isinstance(call.args[0], (ast.Call, ast.Name)), path
                if isinstance(call.args[0], ast.Call):
                    assert call.args[0].func.id == "cut_applies", path
        asks[path] = named.count("cut_applies")
    assert min(asks.values()) >= 1, asks
