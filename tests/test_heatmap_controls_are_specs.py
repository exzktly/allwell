"""Plotting › Heat Map's controls are rendered from specs (``review/features/heatmap/controls.py``), driven through
the real page builder in the minimal shell (CLAUDE.md §7.8 rule 3).

The Timepoint was an index into a combo the page rebuilt, the Aggregation lived only in its combo (the renderer, the
export and the cell scope each read its text), and the Display switches and limit fields were synced by hand. They are
state now — the shared focus timepoint, ``HeatmapState.aggregation`` and the display fields — so what is asserted is
that the user's choice reaches the state *and* the figure, and that a state set elsewhere (a restored view, a
timepoint chosen on Distribution) reaches the control.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def saved():
    """The names of the sections the page asked to have saved."""
    return []


@pytest.fixture
def page(qtbot, mini_dataset, monkeypatch, saved):
    """The real Heat Map page over the mini dataset and a 2 × 2 grid of wells; its saves go to *saved*."""
    from review.features.heatmap.layout_view import _ensure_sidebar_layout
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Heat Map", mini_dataset)
    layout = _ensure_sidebar_layout(ctx)
    layout.resize(2, 2)
    for rc, well in (((0, 0), "A01"), ((0, 1), "A02"), ((1, 0), "B01"), ((1, 1), "B02")):
        layout.assign(*rc, [well])
    # The minimal shell has no persistence registry; the page's saves are recorded here instead.
    from types import SimpleNamespace
    object.__setattr__(ctx, "persistence", SimpleNamespace(schedule_save=saved.append))   # a frozen context, discarded after
    from review.features.heatmap.controller import redraw_heatmap
    redraw_heatmap(ctx)
    return ctx


def _title(ctx) -> str:
    return ctx.widgets.get("_heatmap_ax").get_title()


def _tp_label(ctx, tp: float) -> str:
    from review.domain.time_rescale import figure_timepoint_label, rescale_for

    return figure_timepoint_label(tp, rescale_for(ctx.state.plot))


def test_choosing_a_timepoint_sets_the_shared_focus_and_the_figure(page):
    from review.features.heatmap.controller import shown_timepoint

    tps = [float(t) for t in page.state.heatmap.tp_values]
    assert len(tps) == 3, "the mini dataset needs three timepoints, so the first, the middle and the last differ"
    combo = page.widgets.get("_heatmap_tp_cb")
    assert [combo.itemText(i) for i in range(combo.count())] == [f"{t:g} h" for t in tps]
    combo.setCurrentIndex(2)
    assert page.state.plot.focus_timepoint == tps[2] and shown_timepoint(page) == tps[2]
    assert _tp_label(page, tps[2]) in _title(page)
    assert _tp_label(page, tps[0]) not in _title(page)


def test_a_timepoint_chosen_elsewhere_is_the_one_this_page_shows(page):
    """Distribution publishes the shared focus timepoint; this page follows it at its next draw and its control says
    so — the combo is read from the state, not the state from the combo."""
    from review.core.timepoint_sync import set_focus_tp
    from review.features.heatmap.controller import redraw_heatmap

    tps = [float(t) for t in page.state.heatmap.tp_values]
    set_focus_tp(page, tps[1], emit=False)
    redraw_heatmap(page)
    assert page.widgets.get("_heatmap_tp_cb").currentText() == f"{tps[1]:g} h"
    assert _tp_label(page, tps[1]) in _title(page)


def test_the_aggregation_reaches_the_state_and_the_figure(page):
    from review.domain.heatmap_metrics import METRIC_MEAN, METRIC_MEAN_ALL

    from tests._fold_change_page import open_row

    open_row(page, "Statistics")                # Aggregation is on the page built when its row opens
    combo = page.widgets.get("_heatmap_metric_cb")
    assert page.state.heatmap.aggregation == METRIC_MEAN and combo.currentText() == METRIC_MEAN
    combo.setCurrentText(METRIC_MEAN_ALL)
    assert page.state.heatmap.aggregation == METRIC_MEAN_ALL
    assert METRIC_MEAN_ALL in _title(page)


def test_an_aggregation_set_on_the_state_is_the_one_the_control_shows(page):
    from review.domain.heatmap_metrics import METRIC_COUNT
    from review.features.heatmap.controller import redraw_heatmap

    from tests._fold_change_page import open_row

    open_row(page, "Statistics")
    page.state.heatmap.aggregation = METRIC_COUNT
    redraw_heatmap(page)
    assert page.widgets.get("_heatmap_metric_cb").currentText() == METRIC_COUNT
    assert METRIC_COUNT in _title(page)


def test_a_property_with_no_cutoff_greys_the_threshold_aggregations_and_says_why(page):
    from review.core.channel_state_controller import refresh_heatmap_aggregation_options
    from review.domain.heatmap_metrics import METRIC_FRACTION, METRIC_MEAN, METRIC_MEAN_ALL
    from review.features.heatmap.controls import NO_CUTOFF

    from tests._fold_change_page import open_row

    open_row(page, "Statistics")
    combo = page.widgets.get("_heatmap_metric_cb")
    page.state.channel.active_metric = "total_intensity"        # a total has no cutoff of its own
    refresh_heatmap_aggregation_options(page)
    assert page.state.heatmap.aggregation == METRIC_MEAN_ALL and combo.currentText() == METRIC_MEAN_ALL
    for label in (METRIC_MEAN, METRIC_FRACTION):
        row = combo.findText(label)
        assert not combo.model().item(row).isEnabled()
        assert combo.itemData(row, 3) == NO_CUTOFF           # Qt.ToolTipRole
    page.state.channel.active_metric = "mean_intensity"
    refresh_heatmap_aggregation_options(page)
    assert combo.model().item(combo.findText(METRIC_MEAN)).isEnabled()


def test_typing_a_limit_fixes_the_scale_and_reaches_the_figure(page, saved):
    edit = page.widgets.get("_heatmap_vmin_edit")
    scale = page.widgets.get("_heatmap_scale_cb")
    assert scale.currentText() == "Auto" and edit.text() == ""
    edit.setText("5")
    edit.editingFinished.emit()
    assert page.state.heatmap.vmin == 5.0 and page.state.heatmap.scale_mode == "Fixed"
    assert scale.currentText() == "Fixed"
    assert float(page.widgets.get("_heatmap_ax").images[0].get_clim()[0]) == 5.0
    assert "heatmap_layouts" in saved


def test_a_cleared_limit_field_is_blank_and_hands_the_end_back_to_the_data(page):
    edit = page.widgets.get("_heatmap_vmin_edit")
    edit.setText("5")
    edit.editingFinished.emit()
    edit.setText("")
    edit.editingFinished.emit()
    import math

    assert math.isnan(page.state.heatmap.vmin) and edit.text() == ""
    assert float(page.widgets.get("_heatmap_ax").images[0].get_clim()[0]) != 5.0


def test_choosing_fixed_with_blank_limits_seeds_them_from_the_drawn_range(page):
    page.runtime.heatmap.global_vmin, page.runtime.heatmap.global_vmax = 100.0, 250.0
    page.widgets.get("_heatmap_scale_cb").setCurrentText("Fixed")
    assert (page.state.heatmap.vmin, page.state.heatmap.vmax) == (100.0, 250.0)
    assert page.widgets.get("_heatmap_vmin_edit").text() == "100"
    assert page.widgets.get("_heatmap_vmax_edit").text() == "250"


@pytest.mark.parametrize("name,field", [
    ("_heatmap_log_scale_cb", "log_scale"), ("_heatmap_repset_avg_cb", "repset_avg"),
    ("_heatmap_show_error_cb", "show_error"), ("_heatmap_sample_labels_cb", "label_from_sample_map"),
])
def test_each_switch_writes_its_own_field_and_saves(page, saved, name, field):
    from tests._fold_change_page import open_row

    open_row(page, "Statistics")                # Rep-set avg is on the page built when its row opens
    switch = page.widgets.get(name)
    others = {f: getattr(page.state.heatmap, f)
              for f in ("log_scale", "repset_avg", "show_error", "label_from_sample_map") if f != field}
    before = getattr(page.state.heatmap, field)
    switch.setChecked(not before)
    assert getattr(page.state.heatmap, field) is (not before)
    assert {f: getattr(page.state.heatmap, f) for f in others} == others, "a switch wrote a field that is not its own"
    assert "heatmap_layouts" in saved


def test_a_restored_view_reaches_the_controls_and_the_saved_block_keeps_its_format(page):
    from review.features.heatmap import view_state_io as io

    tps = [float(t) for t in page.state.heatmap.tp_values]
    io.apply_heatmap(page, {"scale_mode": "Fixed", "vmin": 3.0, "vmax": 9.0, "log_scale": True, "show_error": True,
                            "repset_avg": True, "label_from_sample_map": False, "tp_value": tps[1]})
    from tests._fold_change_page import open_row

    open_row(page, "Statistics")
    w = page.widgets.get
    assert (w("_heatmap_scale_cb").currentText(), w("_heatmap_vmin_edit").text(), w("_heatmap_vmax_edit").text()) \
        == ("Fixed", "3", "9")
    assert [w(n).isChecked() for n in ("_heatmap_log_scale_cb", "_heatmap_show_error_cb", "_heatmap_repset_avg_cb",
                                       "_heatmap_sample_labels_cb")] == [True, True, True, False]
    assert w("_heatmap_tp_cb").currentText() == f"{tps[1]:g} h"
    block = io.snapshot_heatmap(page)
    assert {k: block[k] for k in ("scale_mode", "vmin", "vmax", "log_scale", "show_error", "repset_avg",
                                  "label_from_sample_map", "tp_value", "tp_index")} == {
        "scale_mode": "Fixed", "vmin": 3.0, "vmax": 9.0, "log_scale": True, "show_error": True,
        "repset_avg": True, "label_from_sample_map": False, "tp_value": tps[1], "tp_index": 1}


def test_the_export_and_the_cell_scope_read_the_page_s_state(page):
    """Neither reads a control: the shown timepoint comes through the registry, the aggregation off the slice."""
    from review.domain.heatmap_metrics import METRIC_MEAN_ALL
    from review.features.heatmap.cell_scope_compute import cell_scope

    tps = [float(t) for t in page.state.heatmap.tp_values]
    from tests._fold_change_page import open_row

    open_row(page, "Statistics")
    page.widgets.get("_heatmap_tp_cb").setCurrentIndex(2)
    page.widgets.get("_heatmap_metric_cb").setCurrentText(METRIC_MEAN_ALL)
    assert page.features.query("heatmap.shown_timepoint", page, default=None) == tps[2]
    scope = cell_scope(page)
    assert scope is not None and tuple(scope.timepoints) == (tps[2],)
    assert dict(scope.notes)["drawn metric"] == METRIC_MEAN_ALL


# ── the Layout page's commands ──────────────────────────────────────────────

def test_clear_and_empty_cell_act_on_the_grid_and_empty_cell_says_why_it_is_greyed(page):
    from review.features.heatmap.controls import NO_SELECTED_WELL
    from review.features.heatmap.layout_view import _ensure_sidebar_layout

    from review.features.heatmap.layout_view import refresh_heatmap_layout_panel

    layout = _ensure_sidebar_layout(page)
    refresh_heatmap_layout_panel(page)          # the grid as the panel shows it once opened
    empty = page.widgets.get("_heatmap_layout_empty_cell_btn")
    assert not empty.isEnabled() and empty.toolTip().endswith(NO_SELECTED_WELL)
    page.widgets.get("_heatmap_layout_table").setCurrentCell(0, 1)
    assert empty.isEnabled()
    empty.click()
    assert (0, 1) not in layout.cells and (0, 0) in layout.cells
    page.widgets.get("_heatmap_layout_clear_btn").click()
    assert not layout.cells


def test_transpose_swaps_the_grid(page):
    from review.features.heatmap.layout_view import _ensure_sidebar_layout

    layout = _ensure_sidebar_layout(page)
    layout.resize(2, 3)
    layout.assign(0, 2, ["B02"])
    page.widgets.get("_heatmap_binder").widget("transpose").click()
    assert (layout.rows, layout.cols) == (3, 2)
    assert layout.cells[(2, 0)] == ["B02"]


def test_the_grid_size_boxes_are_specs_on_the_layout_s_own_size(page, saved):
    from review.features.heatmap.layout_view import _ensure_sidebar_layout

    layout = _ensure_sidebar_layout(page)
    rows, cols = page.widgets.get("_heatmap_layout_rows_spin"), page.widgets.get("_heatmap_layout_cols_spin")
    binder = page.widgets.get("_heatmap_binder")
    assert binder.widget("grid_rows") is rows and binder.widget("grid_cols") is cols
    assert (rows.value(), cols.value()) == (2, 2), "they show the layout's size, not a default of their own"
    assert (rows.minimum(), rows.maximum(), cols.minimum(), cols.maximum()) == (1, 32, 1, 32)
    rows.setValue(3)
    cols.setValue(4)
    assert (layout.rows, layout.cols) == (3, 4) and "heatmap_layouts" in saved
    layout.resize(5, 6)                       # a layout changed elsewhere (auto-populate, a restore)
    from review.features.heatmap.layout_view import refresh_heatmap_layout_panel

    refresh_heatmap_layout_panel(page)
    assert (rows.value(), cols.value()) == (5, 6)


def test_the_colour_map_picker_is_bound_to_the_state_through_its_adapter(page, saved):
    from review.features.heatmap.controller import selected_cmap

    picker = page.widgets.get("_heatmap_cmap_cb")
    assert page.widgets.get("_heatmap_binder").widget("cmap") is picker
    assert page.state.heatmap.cmap_name == "" and selected_cmap(page) == "viridis" and picker.lut() == "viridis"
    saved.clear()
    picker.setLut("magma", True)              # the user's pick (or its reverse toggle)
    assert page.state.heatmap.cmap_name == "magma_r" and selected_cmap(page) == "magma_r"
    assert saved, "the pick is saved with the page's settings"
    page.state.heatmap.cmap_name = "Greys"    # set elsewhere: the picker follows on the next refresh
    page.widgets.get("_heatmap_binder").refresh()
    assert picker.lut() == "Greys" and not picker.isReversed()


def test_reading_the_grid_size_leaves_the_chosen_layout_active():
    """The grid-size specs read the Sidebar layout's size on every refresh. A read that made the Sidebar layout when it
    was missing also made it the active one, so every refresh switched the page off a layout the user had chosen onto
    an empty grid (the cell export then found no grid to export)."""
    from types import SimpleNamespace

    from review.features.heatmap import layout_view as lv
    from review.features.heatmap.controls import HeatmapStore
    from review.features.heatmap.models import HeatmapLayout

    plate = HeatmapLayout(name="Plate", rows=2, cols=3)
    ctx = SimpleNamespace(runtime=SimpleNamespace(heatmap=SimpleNamespace(layouts=[plate])),
                          state=SimpleNamespace(heatmap=SimpleNamespace(active_layout_name="Plate", restored_layout=None)))
    store = HeatmapStore(ctx)
    assert (store.read("heatmap.grid_rows"), store.read("heatmap.grid_cols")) == lv.DEFAULT_GRID
    assert ctx.state.heatmap.active_layout_name == "Plate" and ctx.runtime.heatmap.layouts == [plate]


def test_the_layout_row_s_summary_leaves_the_chosen_layout_active():
    """The band's Layout row re-reads its ``8 × 12`` summary on every refresh of the band — each time the inspector
    leaves a page, among others. That read went through ``_ensure_sidebar_layout``, which made the Sidebar layout and
    made it the active one, so pressing any other row switched the page onto an empty grid: the Heat Map drew nothing
    and its cell export found no grid to export (the slow lane's
    ``test_cell_export_round_trip.py::test_heatmap_count_cells_recompute_from_the_exported_cells``)."""
    from types import SimpleNamespace

    from review.features.heatmap import layout_view as lv
    from review.features.heatmap.models import HeatmapLayout

    plate = HeatmapLayout(name="Plate", rows=2, cols=3)
    ctx = SimpleNamespace(runtime=SimpleNamespace(heatmap=SimpleNamespace(layouts=[plate])),
                          state=SimpleNamespace(heatmap=SimpleNamespace(active_layout_name="Plate", restored_layout=None)))
    assert lv.grid_summary(ctx) == f"{lv.DEFAULT_GRID[0]} × {lv.DEFAULT_GRID[1]}"
    assert ctx.state.heatmap.active_layout_name == "Plate" and ctx.runtime.heatmap.layouts == [plate]

    sidebar = HeatmapLayout(name=lv.SIDEBAR_LAYOUT_NAME, rows=4, cols=5)
    ctx.runtime.heatmap.layouts = [plate, sidebar]
    assert lv.grid_summary(ctx) == "4 × 5"            # the editor's grid, when it exists
    assert ctx.state.heatmap.active_layout_name == "Plate"


def test_the_labels_row_s_summary_leaves_the_chosen_layout_active():
    """The Labels row's summary is re-read on the same refreshes as the Layout row's, and read through
    ``_ensure_sidebar_layout`` it switched the page off the chosen layout the same way."""
    from types import SimpleNamespace

    from review.features.heatmap import labels_view
    from review.features.heatmap.models import HeatmapLayout

    plate = HeatmapLayout(name="Plate", rows=2, cols=3)
    ctx = SimpleNamespace(runtime=SimpleNamespace(heatmap=SimpleNamespace(layouts=[plate])),
                          state=SimpleNamespace(heatmap=SimpleNamespace(active_layout_name="Plate", restored_layout=None)))
    assert labels_view.summary(ctx) == "" and labels_view.label_text(ctx, "row", 1) == "2"
    assert ctx.state.heatmap.active_layout_name == "Plate" and ctx.runtime.heatmap.layouts == [plate]
