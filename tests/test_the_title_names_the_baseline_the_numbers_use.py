"""What Fold change calls the baseline is what the numbers were divided by.

A member with nothing measured at the chosen **Baseline** timepoint is divided by its own first measured point. The
list, the row, the figure titles, Batch Export and ``draw_plot``'s words say so. Every page is built by its real
builder; the expected numbers are worked out here from the plain values the same page draws.
"""
from __future__ import annotations

import csv
import json

import pytest

from domain.selections_format import make_selection
from review.core import fold_change_specs
from review.core.fold_change_controls_view import fold_change_summary
from review.core.plot_orchestrator import redraw_app
from review.domain import fold_change as fc
from review.data.metric_labels import EVENTS_LABEL, FRACTION_LABEL
from review.domain import sample_variables as sv
from review.domain.batch_models import BarGroup, ReplicateSet
from review.domain.control_ref import ControlRef
from review.features.agent._draw_values import READERS
from review.features.barplot.controller import redraw_bars
from review.features.lineplot.controller import collect_line_series
from review.features.response.controller import redraw_response
from tests import test_fold_change_order_and_hidden_controls_reach_every_plot as pages
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.mini_dataset import build_mini_dataset
from dataclasses import replace
from review.features.batch_export._run import read_export_column

TABS = list(pages.SCOPE)
TITLE_AX = {"Bar Plots": "_ax_bar_mean", "Line Graphs": "_line_ax_mean", "Response Curves": "_response_ax"}


def _rewrite(plate, well: str, change) -> None:
    path = plate / f"mini_{well}.csv"
    with path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(change(rows))


def _plate(dest):
    """The mini plate with nothing measured in B01 and B02 at 24 h, and a 72 h that only the sidecar lists."""
    plate = build_mini_dataset(dest)
    for well in ("B01", "B02"):
        _rewrite(plate, well, lambda rows: [r for r in rows if r["timepoint"] != "24h"])
    info = json.loads((plate / "pipeline_info.json").read_text())
    info["available_timepoints"].append("72h")
    (plate / "pipeline_info.json").write_text(json.dumps(info))
    return plate


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "build_mini_dataset", _plate)
    return lambda tab: pages._page(qtbot, tmp_path, tab)


def _against(ctx, hours: str) -> None:
    ctx.state.plot.fc_vs_t0_on, ctx.state.plot.fc_baseline_tp = True, hours


def _redraw(ctx, tab) -> None:
    {"Bar Plots": redraw_bars, "Line Graphs": redraw_app, "Response Curves": redraw_response}[tab](ctx)


def _drawn(ctx, tab):
    """``(values, axis title, the words draw_plot gives)``."""
    _redraw(ctx, tab)
    shown = READERS[tab](ctx)
    values = {(r["group"], r["timepoint_h"]): r["value"] for r in shown.values if r["value"] is not None}
    ax = ctx.widgets.get_or_none(TITLE_AX[tab])
    title = f"{ax.get_title()} | {ax.get_ylabel()}"
    return values, title, shown.normalization


def _first(tab: str) -> str:
    return "first ticked timepoint" if tab == "Response Curves" else "first timepoint"


def _says(title: str, words: str) -> bool:
    """Whether the title or axis label ends its Fold change clause with *words*."""
    return f"(fold change {words})" in " ".join(title.split())


@pytest.mark.parametrize("tab", TABS)
@pytest.mark.parametrize("stored", ["6", "72"], ids=["not-in-the-run", "listed-but-never-measured"])
def test_a_timepoint_with_nothing_measured_is_the_first_timepoint_everywhere(page, tab, stored):
    ctx = page(tab)
    plain, _title, _words = _drawn(ctx, tab)
    _against(ctx, stored)
    values, title, words = _drawn(ctx, tab)
    assert values["low", 48.0] == pytest.approx(plain["low", 48.0] / plain["low", 0.0])
    assert values["ctl", 48.0] == pytest.approx(plain["ctl", 48.0] / plain["ctl", 0.0])
    assert title.split(" | ")[0].count(f"vs {_first(tab)} (ratio)") == 1, title
    assert _says(title.split(" | ")[1], f"vs {_first(tab)} (ratio)"), title
    assert f"{stored} h" not in title
    assert words.rstrip(")") == f"fold change vs {_first(tab)} (ratio"
    assert fold_change_summary(ctx, pages.SCOPE[tab]) == "vs earliest"
    assert ctx.state.plot.fc_baseline_tp == stored


def test_the_list_offers_only_the_timepoints_something_was_measured_at(page):
    ctx = page("Bar Plots")
    assert [o.label for o in fold_change_specs.baseline_options(ctx)][2:] == ["0 h", "24 h", "48 h"]
    assert ctx.state.dataset.all_timepoints_cache == [0.0, 24.0, 48.0, 72.0]


def test_the_list_follows_the_dataset_that_is_loaded(qtbot, tmp_path):
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    all_three, without = build_mini_dataset(tmp_path / "a"), build_mini_dataset(tmp_path / "b")
    for well in ("A01", "A02", "B01", "B02"):
        _rewrite(without, well, lambda rows: [r for r in rows if r["timepoint"] != "24h"])
    ctx.state.plot.fc_vs_t0_on, ctx.state.plot.fc_baseline_tp = True, "24"
    seen = []
    for plate in (all_three, without, all_three):
        load_dataset(ctx, plate)
        seen.append((fold_change_summary(ctx, "bar"), fc.baseline_words(ctx)))
    assert seen == [("vs 24 h", "24 h"), ("vs earliest", "first timepoint"), ("vs 24 h", "24 h")]


@pytest.mark.parametrize("tab", TABS)
def test_the_title_counts_the_members_taken_against_their_first_timepoint(page, tab):
    ctx = page(tab)
    plain, _title, _words = _drawn(ctx, tab)
    _against(ctx, "24")
    values, title, words = _drawn(ctx, tab)
    assert values["ctl", 48.0] == pytest.approx(plain["ctl", 48.0] / plain["ctl", 24.0])
    for group in ("low", "high"):     # nothing at 24 h
        assert values[group, 48.0] == pytest.approx(plain[group, 48.0] / plain[group, 0.0])
    heading, label = title.split(" | ")
    assert _says(heading, f"vs 24 h; {_first(tab)} for 2 of 3 (ratio)"), title
    assert _says(label, "vs 24 h (ratio)"), title
    assert words.rstrip(")") == f"fold change vs 24 h; {_first(tab)} for 2 of 3 (ratio"


@pytest.mark.parametrize("tab", TABS)
def test_wells_with_no_groups_are_counted_one_by_one(page, tab):
    ctx = page(tab)
    ctx.state.selection.selections = []
    if tab == "Response Curves":
        ctx.state.selection.variables = sv.VariableSet(
            variables=ctx.state.selection.variables.variables,
            assignments={"dose": {"A01": "d0", "B01": "d1", "B02": "d2", "A02": "d0"}})
    plain, _title, _words = _drawn(ctx, tab)
    _against(ctx, "24")
    values, title, words = _drawn(ctx, tab)
    assert _says(title.split(" | ")[0], f"vs 24 h; {_first(tab)} for 2 of 4 (ratio)"), title
    assert words.rstrip(")") == f"fold change vs 24 h; {_first(tab)} for 2 of 4 (ratio"


def test_response_counts_the_property_it_draws(qtbot, tmp_path, monkeypatch):
    """Under subtract the fraction of a B01 with no ON cell at 24 h is measured there, and its mean is not."""
    monkeypatch.setattr(pages, "build_mini_dataset", _with_no_on_cell_at_24_h)
    ctx = pages._page(qtbot, tmp_path, "Response Curves")
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 50.0
    ctx.state.plot.fc_op_t0 = "subtract"
    _against(ctx, "24")
    assert _says(_drawn(ctx, "Response Curves")[1].split(" | ")[0], "vs 24 h; first ticked timepoint for 1 of 3 (subtraction)")
    for label in (FRACTION_LABEL, EVENTS_LABEL):
        ctx.state.feature_slice("response").metric_label = label
        _values, title, words = _drawn(ctx, "Response Curves")
        assert _says(title, "vs 24 h (subtraction)"), title
        assert words.rstrip(")") == "fold change vs 24 h (subtraction"


@pytest.mark.parametrize("tab", TABS)
def test_baseline_first_against_a_control_counts_the_same_members(page, tab):
    ctx = page(tab)
    plot = ctx.state.plot
    plain, _title, _words = _drawn(ctx, tab)
    plot.fc_vs_control_on, plot.fc_control = True, ControlRef.for_replicate_set("ctl")
    plot.fc_order = "t0_first"
    plot.fc_op_t0 = "subtract"
    _against(ctx, "24")
    values, title, words = _drawn(ctx, tab)
    # low less its own first point, over ctl less its value at that same timepoint
    assert values["low", 48.0] == pytest.approx(
        (plain["low", 48.0] - plain["low", 0.0]) / (plain["ctl", 48.0] - plain["ctl", 0.0]))
    assert f"{_first(tab)} for 2 of 3" in " ".join(title.split()), title
    assert f"{_first(tab)} for 2 of 3" in words, words


@pytest.mark.parametrize("tab", TABS)
def test_members_that_are_not_drawn_are_not_counted(page, tab):
    ctx = page(tab)
    _against(ctx, "24")
    selection = ctx.state.selection
    selection.selected_wells = {"A01", "A02", "B01"}
    selection.selections = [make_selection(name="ctl", wells=["A01", "A02"]), make_selection(name="low", wells=["B01"])]
    assert _says(_drawn(ctx, tab)[1].split(" | ")[0], f"vs 24 h; {_first(tab)} for 1 of 2 (ratio)")


@pytest.mark.parametrize("tab", TABS)
def test_with_every_member_measured_the_title_names_the_timepoint_alone(page, tab):
    ctx = page(tab)
    plain, _title, _words = _drawn(ctx, tab)
    _against(ctx, "48")
    values, title, words = _drawn(ctx, tab)
    for group in ("ctl", "low", "high"):
        assert values[group, 0.0] == pytest.approx(plain[group, 0.0] / plain[group, 48.0])
    assert _says(title, "vs 48 h (ratio)"), title
    assert words.rstrip(")") == "fold change vs 48 h (ratio"


def _ylabel(ctx, tab) -> str:
    _redraw(ctx, tab)
    return ctx.widgets.get_or_none(TITLE_AX[tab]).get_ylabel()


@pytest.mark.parametrize("tab", TABS)
def test_the_count_leaves_the_axis_label_as_long_as_without_it(qtbot, tmp_path, monkeypatch, tab):
    labels = []
    for name, build in (("some", _plate), ("all", build_mini_dataset)):
        monkeypatch.setattr(pages, "build_mini_dataset", build)
        ctx = pages._page(qtbot, tmp_path / name, tab)
        _against(ctx, "24")
        labels.append(_ylabel(ctx, tab))
    assert labels[0] == labels[1] and "24 h" in labels[0], labels


def test_a_baseline_response_does_not_draw_is_its_first_ticked_timepoint(page):
    ctx = page("Response Curves")
    plain, _title, _words = _drawn(ctx, "Response Curves")
    ctx.state.response.tp_selections = {"24": True, "48": True}
    _against(ctx, "0")
    values, title, words = _drawn(ctx, "Response Curves")
    assert values["ctl", 48.0] == pytest.approx(plain["ctl", 48.0] / plain["ctl", 24.0])
    # ``low`` and ``high`` have nothing at 24 h either, so theirs is 48 h, and the title says which.
    assert title.count("vs first ticked timepoint for 1 of 3; 48 h for 2 of 3 (ratio)") == 1, title
    assert "vs first ticked timepoint / 48 h (ratio)" in title, title
    assert "0 h;" not in title
    assert words.rstrip(")") == "fold change vs first ticked timepoint for 1 of 3; 48 h for 2 of 3 (ratio"


@pytest.mark.parametrize("tab", TABS)
def test_when_every_drawn_member_lacks_the_timepoint_it_is_not_named(page, tab):
    ctx = page(tab)
    _against(ctx, "24")     # A01 and A02 have it, and are not drawn
    selection = ctx.state.selection
    selection.selected_wells = {"B01", "B02"}
    selection.selections = [make_selection(name="low", wells=["B01"]), make_selection(name="high", wells=["B02"])]
    title = _drawn(ctx, tab)[1]
    for text in title.split(" | "):
        assert _says(text, f"vs {_first(tab)} (ratio)"), title


def _labelled(dest):
    """The mini plate whose timepoints are words: no number to read, so they are drawn at 0, 1 and 2 (mid, post, pre)."""
    plate = build_mini_dataset(dest)
    words = {"0h": "pre", "24h": "mid", "48h": "post"}
    for well in ("A01", "A02", "B01", "B02"):
        _rewrite(plate, well, lambda rows: [dict(r, timepoint=words[r["timepoint"]], timepoint_hours="") for r in rows])
    info = json.loads((plate / "pipeline_info.json").read_text())
    info["available_timepoints"] = list(words.values())
    (plate / "pipeline_info.json").write_text(json.dumps(info))
    return plate


def test_labels_with_no_number_are_named_by_the_positions_they_are_drawn_at(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "build_mini_dataset", _labelled)
    ctx = pages._page(qtbot, tmp_path, "Line Graphs")

    def low() -> dict:     # asked of the collector: the timepoint menus read numbers, and there are none here
        series, _band = collect_line_series(ctx, threshold=0.0, use_sem=False, include_cdf=False)
        return {point.t: point.mean for one in series if one.key == "low" for point in one.points}

    plain = low()
    assert sorted(plain) == [0.0, 1.0, 2.0] and plain[1.0] != pytest.approx(plain[0.0])
    _against(ctx, "1")
    assert low()[2.0] == pytest.approx(plain[2.0] / plain[1.0])
    redraw_app(ctx)
    title = ctx.widgets.get_or_none("_line_ax_mean").get_title()
    assert _says(title, "vs 1 h (ratio)"), title
    assert [o.label for o in fold_change_specs.baseline_options(ctx)][2:] == ["0 h", "1 h", "2 h"]
    assert fold_change_summary(ctx, "line") == "vs 1 h"


def _with_no_on_cell_at_24_h(dest):
    """The mini plate whose B01 has cells at 24 h, none of them above a GFP cut of 50."""
    plate = build_mini_dataset(dest)
    _rewrite(plate, "B01", lambda rows: [dict(r, gfp_mean_intensity="1") if r["timepoint"] == "24h" else r for r in rows])
    return plate


@pytest.mark.parametrize("tab", ["Bar Plots", "Line Graphs"])
@pytest.mark.parametrize("per_fov", [False, True], ids=["wells", "fields"])
def test_each_panel_counts_its_own_baselines(qtbot, tmp_path, monkeypatch, tab, per_fov):
    """Under subtract a B01 with no ON cell at 24 h has a fraction (0) and a count there, and no mean."""
    monkeypatch.setattr(pages, "build_mini_dataset", _with_no_on_cell_at_24_h)
    ctx = pages._page(qtbot, tmp_path, tab)
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 50.0
    ctx.state.plot.use_fov_replicates = per_fov
    ctx.state.plot.fc_op_t0 = "subtract"
    _against(ctx, "24")
    _redraw(ctx, tab)
    names = {"Bar Plots": ("_ax_bar_mean", "_ax_bar_frac", "_ax_bar_n"),
             "Line Graphs": ("_line_ax_mean", "_line_ax_frac", "_line_ax_n")}[tab]
    mean, frac, events = (ctx.widgets.get_or_none(name) for name in names)
    assert _says(mean.get_title(), "vs 24 h; first timepoint for 1 of 3 (subtraction)"), mean.get_title()
    assert _says(mean.get_ylabel(), "vs 24 h (subtraction)"), mean.get_ylabel()
    assert _says(frac.get_title(), "vs 24 h (subtraction)"), frac.get_title()
    assert _says(events.get_title(), "vs 24 h (subtraction)"), events.get_title()


@pytest.mark.parametrize("cells", ["violin", "swarm", "histogram"])
def test_the_cells_figures_count_the_columns_they_draw(page, cells):
    ctx = page("Bar Plots")
    setattr(ctx.state.bar, cells, True)
    _against(ctx, "24")
    ctx.state.bar.tp_selections = {"48": True}
    redraw_bars(ctx)
    ax = ctx.widgets.get_or_none("_ax_bar_mean")
    assert _says(ax.get_title(), "vs 24 h; first timepoint for 2 of 3 (ratio)"), ax.get_title()
    assert _says(ax.get_ylabel(), "vs 24 h (ratio)"), ax.get_ylabel()


def test_only_a_member_with_something_drawn_on_the_panel_is_counted():
    nan = float("nan")

    class Point:
        mean, frac, n_above, n_above_pf_mean = nan, 0.5, 3.0, nan

    class Item:
        key, mean, frac, n_above, baseline_ts = "a", nan, 0.5, 3.0, (0.0, 24.0, 48.0)

    class Series:
        key, points, baseline_ts = "a", [Point()], (0.0, 24.0, 48.0)

    assert [list(fc.bar_baselines_used([Item], panel)) for panel in range(3)] == [[], [("a", 24.0)], [("a", 48.0)]]
    assert [list(fc.line_baselines_used([Series], panel, per_fov=False)) for panel in range(3)] == [
        [], [("a", 24.0)], [("a", 48.0)]]
    assert list(fc.line_baselines_used([Series], 2, per_fov=True)) == []


def _batch(qtbot, tmp_path):
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, _plate(tmp_path / "plate"))
    return ctx, BarGroup("G", members=[], solo_wells=["A01", "B01"])


def _batch_line(ctx, grp):
    from review.features.batch_export import LineBatchExportPanel

    panel = LineBatchExportPanel(ctx, None, use_sidebar_groups=False)
    with panel._app_group_scope(grp), panel._app_val_col_scope("gfp_mean_intensity"):
        return panel._render_group_figure(grp, 0.0, True, "SEM", column=replace(read_export_column(panel, "_line_channel_cb"), val_col="gfp_mean_intensity"),
                                          fc_state=panel._fc_state())


@pytest.mark.parametrize("stored, words", [("24", "vs 24 h; first timepoint for 1 of 2 (subtraction)"),
                                           ("72", "vs first timepoint (subtraction)"),
                                           ("48", "vs 48 h (subtraction)")])
def test_the_exported_line_figure_says_what_it_was_taken_against(qtbot, tmp_path, stored, words):
    ctx, grp = _batch(qtbot, tmp_path)
    ctx.state.plot.fc_op_t0 = "subtract"
    _against(ctx, stored)
    fig = _batch_line(ctx, grp)
    for ax in fig.axes[:3]:
        assert _says(ax.get_title(), words), ax.get_title()
        assert _says(ax.get_ylabel(), words.replace("; first timepoint for 1 of 2", "")), ax.get_ylabel()


def test_each_exported_line_panel_counts_what_it_draws(qtbot, tmp_path):
    """Fields on, ratios: B01 has no ON cell at 24 h, so its fraction and count there cannot divide and are not drawn,
    and its mean is taken against 0 h; B02 has no 24 h at all."""
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    plate = _with_no_on_cell_at_24_h(tmp_path / "plate")
    _rewrite(plate, "B02", lambda rows: [r for r in rows if r["timepoint"] != "24h"])
    load_dataset(ctx, plate)
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 50.0
    ctx.state.plot.use_fov_replicates = True
    _against(ctx, "24")
    grp = BarGroup("G", members=[], solo_wells=["A01", "B01", "B02"])
    from review.features.batch_export import LineBatchExportPanel

    panel = LineBatchExportPanel(ctx, None, use_sidebar_groups=False)
    with panel._app_group_scope(grp), panel._app_val_col_scope("gfp_mean_intensity"):
        fig = panel._render_group_figure(grp, 50.0, True, "SEM", column=replace(read_export_column(panel, "_line_channel_cb"), val_col="gfp_mean_intensity"), fc_state=panel._fc_state())
    for ax, words in zip(fig.axes, ("2 of 3", "1 of 2", "1 of 2")):
        assert _says(ax.get_title(), f"vs 24 h; first timepoint for {words} (ratio)"), ax.get_title()


def _against_a01(ctx) -> None:
    ctx.state.plot.fc_vs_control_on, ctx.state.plot.fc_control = True, ControlRef.for_well("A01")
    ctx.state.plot.fc_op_ctrl = "subtract"


def test_the_exported_line_figure_names_the_control_s_operation(qtbot, tmp_path):
    ctx, grp = _batch(qtbot, tmp_path)
    _against_a01(ctx)
    _against(ctx, "24")
    title = _batch_line(ctx, grp).axes[0].get_title()
    assert "vs A01 (subtraction)" in " ".join(title.split()), title


def test_the_exported_line_figure_counts_a_replicate_set_as_one(qtbot, tmp_path):
    ctx, _grp = _batch(qtbot, tmp_path)
    grp = BarGroup("G", members=[ReplicateSet("ab", ["B01", "B02"])], solo_wells=["A01", "A02"])
    _against(ctx, "24")
    title = _batch_line(ctx, grp).axes[0].get_title()
    assert _says(title, "vs 24 h; first timepoint for 1 of 3 (ratio)"), title


def test_the_exported_bar_figure_takes_the_chosen_baseline_and_counts_who_cannot(qtbot, tmp_path):
    """A01 is taken against 24 h; B01, with nothing there, against its first timepoint."""
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.core.ui_helpers import PLOTTING_BAND_KEY
    from review.features.barplot.collect import bar_well_display_label
    from review.features.barplot.controller import ordered_bar_keys
    from review.features.barplot.tab_view import build_bar_plots_tab
    from review.features.batch_export import BarBatchExportPanel
    from widgets.control_band import ControlBand

    ctx, grp = _batch(qtbot, tmp_path)
    frame = QWidget()
    qtbot.addWidget(frame)
    QHBoxLayout(frame)
    ctx.widgets.register(PLOTTING_BAND_KEY, ControlBand(frame))
    build_bar_plots_tab(ctx, frame)
    ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
    ctx.runtime.barplot.well_display_label = lambda label: bar_well_display_label(ctx, label)
    ctx.state.plot.fc_op_t0 = "subtract"
    _against(ctx, "24")     # before the panel, which takes its Fold change from the tab when it is built
    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    panel._export_val_col_for = lambda _cb: "gfp_mean_intensity"
    with panel._app_group_scope(grp), panel._app_val_col_scope("gfp_mean_intensity"):
        fig = panel._render_bar_group_figure(grp, 48.0, "48.0", 0.0, True, "SEM", fc_state=panel._fc_state(), column=read_export_column(panel, "_bar_channel_cb"))
    heights = [p.get_height() for p in fig.axes[0].patches]
    assert heights == pytest.approx([48.0, 96.0])     # 48 h less 24 h (2 per hour), and B01 less 0 h
    for ax in fig.axes[:3]:
        assert _says(ax.get_title(), "vs 24 h; first timepoint for 1 of 2 (subtraction)"), ax.get_title()
        assert _says(ax.get_ylabel(), "vs 24 h (subtraction)"), ax.get_ylabel()


def test_the_exported_bar_figure_names_the_control_s_operation(qtbot, tmp_path):
    """With a control too, the title names what was done about it."""
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.core.ui_helpers import PLOTTING_BAND_KEY
    from review.features.barplot.collect import bar_well_display_label
    from review.features.barplot.controller import ordered_bar_keys
    from review.features.barplot.tab_view import build_bar_plots_tab
    from review.features.batch_export import BarBatchExportPanel
    from widgets.control_band import ControlBand

    ctx, grp = _batch(qtbot, tmp_path)
    frame = QWidget()
    qtbot.addWidget(frame)
    QHBoxLayout(frame)
    ctx.widgets.register(PLOTTING_BAND_KEY, ControlBand(frame))
    build_bar_plots_tab(ctx, frame)
    ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
    ctx.runtime.barplot.well_display_label = lambda label: bar_well_display_label(ctx, label)
    ctx.state.plot.fc_op_t0 = "subtract"
    _against_a01(ctx)
    _against(ctx, "24")     # before the panel, which takes its Fold change from the tab when it is built
    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    panel._export_val_col_for = lambda _cb: "gfp_mean_intensity"
    with panel._app_group_scope(grp), panel._app_val_col_scope("gfp_mean_intensity"):
        fig = panel._render_bar_group_figure(grp, 48.0, "48.0", 0.0, True, "SEM", fc_state=panel._fc_state(), column=read_export_column(panel, "_bar_channel_cb"))
    title = " ".join(fig.axes[0].get_title().split())
    assert "vs A01 (subtraction), vs 24 h; first timepoint for 1 of 2 (subtraction)" in title, title
