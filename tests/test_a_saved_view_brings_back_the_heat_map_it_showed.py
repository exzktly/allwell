"""A saved Heat Map comes back as it was saved: its aggregation, its grid and its error bars.

Driven through the page's real builder and controls: save, change all three, restore, and compare the figure's own
texts and squares. The grid the user has by then is their own and is kept, one press away.
"""
from __future__ import annotations

import json

import pytest

from domain.selections_format import make_selection
from review.domain.heatmap_metrics import METRIC_COUNT, METRIC_MEAN, METRIC_MEAN_ALL
from review.features.heatmap import controller as hc
from review.features.heatmap.layout_view import grid_summary
from review.features.heatmap.models import HeatmapLayout
from review.features.saved_plots._describe import read
from review.features.saved_plots.collect import capture_params
from review.features.saved_plots.controller import absent_wells, restore_saved_plot, save_plot_from_card
from review.persistence import view_state
from review.persistence.heatmap_layouts import load_from_data_dir
from tests._minimal_shell import build_page
from tests.fixtures.mini_dataset import build_mini_dataset

TAB = "Heat Map"


@pytest.fixture
def heat(qtbot, tmp_path):
    ctx, *_ = build_page(qtbot, TAB, build_mini_dataset(tmp_path / "plate"))
    ctx.state.selection.selections = [
        make_selection(name="one", wells=["A01", "A02"]), make_selection(name="two", wells=["B01", "B02"])]
    ctx.state.selection.selected_wells = {"A01", "A02", "B01", "B02"}
    store = ctx.widgets.get("_heatmap_binder").store
    store.write("heatmap.repset_avg", True)
    store.write("heatmap.show_error", True)
    store.write("heatmap.grid_rows", 2)
    store.write("heatmap.grid_cols", 2)
    ctx.widgets.get("_heatmap_layout_autopop_btn").click()
    return ctx


def _drawn(ctx) -> tuple:
    """What the figure shows: its title, and each square's words where they stand."""
    hc.redraw_heatmap(ctx)
    ax = ctx.widgets.get("_heatmap_canvas").figure.axes[0]
    return ax.get_title(), [(t.get_text(), t.get_position()) for t in ax.texts], [t.get_text() for t in ax.get_yticklabels()]


def _change_everything(ctx) -> None:
    store = ctx.widgets.get("_heatmap_binder").store
    store.write("heatmap.aggregation", METRIC_MEAN_ALL)
    store.write("heatmap.grid_rows", 3)
    store.write("heatmap.label.row.0", "mine")
    store.transpose()
    ctx.state.plot.bar_err_kind = "none"


def _own_grids(ctx) -> list[dict]:
    return [lay.to_dict() for lay in ctx.runtime.heatmap.layouts]


def _saved(ctx) -> dict:
    return json.loads(json.dumps(capture_params(ctx, TAB)[0]))


def _restore(ctx, params) -> None:
    view_state.restore(ctx, params)
    view_state.apply_pending_tab_state(ctx, TAB)


def test_a_saved_plot_is_drawn_again_with_its_aggregation_grid_and_error_bars(heat):
    ctx = heat
    ctx.state.heatmap.aggregation, ctx.state.plot.bar_err_kind = METRIC_COUNT, "sd"
    counted = _drawn(ctx)
    ctx.state.heatmap.aggregation = METRIC_MEAN
    before = _drawn(ctx)
    assert before != counted and any("±" in words for words, _at in before[1])
    assert save_plot_from_card(ctx, TAB, b"\x89PNG", "mine").startswith("Saved")
    record = ctx.runtime.saved_plots.store.records[-1]

    _change_everything(ctx)
    after, own = _drawn(ctx), _own_grids(ctx)
    assert after != before and not any("±" in words for words, _at in after[1])

    restore_saved_plot(ctx, record.id)
    assert _drawn(ctx) == before
    assert (ctx.state.heatmap.aggregation, ctx.state.plot.bar_err_kind) == (METRIC_MEAN, "sd")

    # What the user made of the grid since is theirs, untouched, and one press away.
    assert _own_grids(ctx) == own
    button = ctx.widgets.get("_heatmap_layout_own_grid_btn")
    assert not button.isHidden() and ctx.widgets.get("_heatmap_layout_rows_spin").value() == 2
    button.click()
    ctx.state.heatmap.aggregation, ctx.state.plot.bar_err_kind = METRIC_MEAN_ALL, "none"
    assert _drawn(ctx) == after and button.isHidden()


def test_editing_a_restored_grid_changes_the_figure_and_neither_the_record_nor_the_user_s_grid(heat):
    ctx = heat
    params = _saved(ctx)
    was = json.dumps(params)
    _change_everything(ctx)
    own = _own_grids(ctx)
    _restore(ctx, params)
    before = _drawn(ctx)
    assert (own[0]["rows"], own[0]["cols"]) == (2, 3) and grid_summary(ctx) == "2 × 2, restored"
    store = ctx.widgets.get("_heatmap_binder").store
    store.write("heatmap.label.col.1", "treated")
    store.transpose()
    assert _drawn(ctx)[1] != before[1] and _drawn(ctx)[2] == ["1", "treated"]
    assert _own_grids(ctx) == own and json.dumps(params) == was
    ctx.widgets.get("_heatmap_layout_own_grid_btn").click()
    assert grid_summary(ctx) == "2 × 3"


def test_a_session_comes_back_on_the_grid_it_was_left_on(heat):
    """A restored grid still drawn is in the next session's view; the user's own grid is the dataset's file's."""
    ctx = heat
    assert "layout" not in view_state.snapshot(ctx)["tabs"][TAB]
    params = _saved(ctx)
    _change_everything(ctx)
    _restore(ctx, params)
    drawn = _drawn(ctx)
    session = json.loads(json.dumps(view_state.snapshot(ctx)))
    ctx.widgets.get("_heatmap_layout_own_grid_btn").click()
    ctx.state.heatmap.aggregation = METRIC_COUNT
    assert _drawn(ctx) != drawn
    _restore(ctx, session)
    assert _drawn(ctx) == drawn
    # A view saved on the user's own grid says nothing of one, and going back to it leaves the restored one.
    ctx.state.heatmap.restored_layout = None
    plain = view_state.snapshot(ctx)
    _restore(ctx, params)
    assert ctx.state.heatmap.restored_layout is not None
    _restore(ctx, plain)
    assert ctx.state.heatmap.restored_layout is None


def test_the_same_grid_is_not_a_second_one(heat):
    ctx = heat
    _restore(ctx, _saved(ctx))
    assert ctx.state.heatmap.restored_layout is None
    assert ctx.widgets.get("_heatmap_layout_own_grid_btn").isHidden()


def test_a_grid_the_user_still_has_is_drawn_as_theirs(heat):
    ctx, hm = heat, heat.state.heatmap
    hm.active_layout_name = "Plate (default)"           # which is in no list of layouts
    _restore(ctx, _saved(ctx))
    assert (hm.restored_layout, hm.active_layout_name) == (None, "Plate (default)")

    first, second = (HeatmapLayout(name=name, rows=1, cols=1) for name in ("first", "second"))
    first.assign(0, 0, ["A01"])
    second.assign(0, 0, ["B01"])
    ctx.runtime.heatmap.layouts, hm.active_layout_name = [*ctx.runtime.heatmap.layouts, first, second], "second"
    params = _saved(ctx)
    hm.active_layout_name = "first"
    _restore(ctx, params)
    assert (hm.restored_layout, hm.active_layout_name) == (None, "second")
    second.assign(0, 0, ["B02"])                # the same name, and no longer the same grid
    _restore(ctx, params)
    assert hm.restored_layout.cells == {(0, 0): ["B01"]}


def test_the_next_dataset_does_not_open_on_the_last_one_s_grid(heat):
    ctx = heat
    params = _saved(ctx)
    _change_everything(ctx)
    _restore(ctx, params)
    assert ctx.state.heatmap.restored_layout is not None
    load_from_data_dir(ctx)
    assert ctx.state.heatmap.restored_layout is None


def test_a_view_waiting_for_the_page_is_kept_whole_by_the_next_save(heat):
    """Restored from another page and saved again before the Heat Map is opened, the view still has what it said."""
    ctx = heat
    ctx.state.heatmap.aggregation = METRIC_COUNT
    params = {**_saved(ctx), "active_centre_tab": ""}
    _change_everything(ctx)
    view_state.restore(ctx, params)
    waiting = view_state.snapshot(ctx)["tabs"][TAB]
    assert waiting == params["tabs"][TAB] and waiting["aggregation"] == METRIC_COUNT


def test_the_error_bars_are_every_plot_s_and_do_not_wait_for_the_bar_page(heat):
    ctx, plot = heat, heat.state.plot
    plot.bar_err_kind, plot.bar_show_mode = "ci95", "mean"
    now = view_state.snapshot(ctx)
    assert (now["err_kind"], now["show_mode"]) == ("ci95", "mean")
    # A view written before it said so has them in the Bar page's own block.
    older = {k: v for k, v in now.items() if k not in ("err_kind", "show_mode")}
    older["tabs"] = {**now["tabs"], "Bar Plots": {"bar_err_kind": "sd", "bar_show_mode": "all_pts", "bar_width": 0.5}}
    for view, expected in ((now, ("ci95", "mean")), (older, ("sd", "all_pts"))):
        plot.bar_err_kind, plot.bar_show_mode = "sem", "mean_spread"
        view_state.restore(ctx, {**view, "active_centre_tab": ""})
        assert (plot.bar_err_kind, plot.bar_show_mode) == expected
        # Chosen since, and the Bar page opened after that: the choice stands.
        plot.bar_err_kind, plot.bar_show_mode = "none", "mean_spread"
        waiting = ctx.runtime.view_state.pending.get("Bar Plots", {})
        assert not {"bar_err_kind", "bar_show_mode"} & waiting.keys()
    assert waiting == {"bar_width": 0.5}


def test_a_grid_of_wells_the_dataset_does_not_have_is_said_and_described(heat):
    ctx = heat
    plot = ctx.state.plot
    plot.bar_err_kind = "ci95"
    ctx.state.heatmap.aggregation = METRIC_COUNT
    save_plot_from_card(ctx, TAB, b"\x89PNG", "mine")
    record = ctx.runtime.saved_plots.store.records[-1]
    assert absent_wells(ctx, record) == []
    said = read(record.tab, record.params)
    assert f"Each square: {METRIC_COUNT}" in said.lines and "95" in said.band
    record.params["tabs"][TAB]["layout"]["cells"][0]["wells"] = ["H12"]
    assert absent_wells(ctx, record) == ["H12"]
    # The view's own word on the bars comes before the Bar page's block, which only an older record needs.
    bars = record.params["tabs"].setdefault("Bar Plots", {})
    bars["bar_err_kind"] = "none"
    assert "95" in read(record.tab, record.params).band
    del record.params["err_kind"]
    assert read(record.tab, record.params).band == ""
    bars["bar_err_kind"] = "ci95"
    assert "95" in read(record.tab, record.params).band
    record.params["show_mode"] = "mean"
    assert read(record.tab, record.params).band == ""
