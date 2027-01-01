"""Batch Export's page-level commands are specs (``review/features/batch_export/controls.py``), built through the real
panel in the minimal shell, in a mode of each kind: Add group adds one, Clear all is greyed — saying why — while there
is none, and Sync from app pulls the replicate sets.
"""

from __future__ import annotations

import pytest
from review.features.batch_export import _axes_block
from review.features.batch_export import _output

pytest.importorskip("PySide6")


def _button(panel, text):
    from PySide6.QtWidgets import QAbstractButton

    return next(b for b in panel.findChildren(QAbstractButton) if b.text() == text)


@pytest.mark.parametrize("name", ["LineBatchExportPanel", "BarBatchExportPanel"])
def test_add_group_clear_all_and_sync_from_app_are_bound_to_the_panel(qtbot, name):
    from review.features import batch_export
    from review.features.batch_export.controls import NO_GROUPS
    from tests._minimal_shell import minimal_shell

    ctx, _window = minimal_shell(qtbot)
    panel = getattr(batch_export, name)(ctx, None, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    clear = _button(panel, "Clear all")
    assert not panel._groups
    assert not clear.isEnabled() and clear.toolTip().endswith(NO_GROUPS)
    _button(panel, "Add group").click()
    assert len(panel._groups) == 1 and clear.isEnabled()
    assert _button(panel, "Sync from app").property("variant") == "quiet"
    assert _button(panel, "Export").property("variant") == "primary"


def _panel(qtbot, name="LineBatchExportPanel"):
    from review.features import batch_export
    from tests._minimal_shell import minimal_shell

    ctx, _window = minimal_shell(qtbot)
    panel = getattr(batch_export, name)(ctx, None, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    return panel


@pytest.mark.parametrize("name", ["LineBatchExportPanel", "BarBatchExportPanel"])
def test_the_output_form_writes_the_state_the_runner_reads(qtbot, name):
    from review.features.batch_export.state import FORMAT_HINTS

    panel = _panel(qtbot, name)
    out = panel._out
    fmt = panel._fmt_cb
    fmt.setCurrentText("svg")
    assert out.fmt == "svg" and panel._fmt_hint.text() == FORMAT_HINTS["svg"]
    edit = panel._out_dir_edit
    edit.setText("/tmp/somewhere")
    edit.editingFinished.emit()
    assert out.out_dir == "/tmp/somewhere" and panel._resolve_out_dir is not None
    panel._cell_rows_cb.setChecked(True)
    assert out.cell_rows is True and "cells" in _output.ticked_destinations(panel)
    panel._to_files_cb.setChecked(False)
    assert out.to_files is False and "files" not in _output.ticked_destinations(panel)


def test_a_state_set_elsewhere_reaches_the_form_and_greys_what_it_makes_unnecessary(qtbot):
    from review.features.batch_export.controls import NO_FILES_FOR_FORMAT, NO_FILES_FOR_CELLS

    panel = _panel(qtbot)
    panel._out.to_files = False
    panel._cmd_binder.refresh()
    assert not panel._to_files_cb.isChecked()
    assert not panel._fmt_cb.isEnabled() and panel._fmt_cb.toolTip().endswith(NO_FILES_FOR_FORMAT)
    assert not panel._cell_rows_cb.isEnabled() and panel._cell_rows_cb.toolTip().endswith(NO_FILES_FOR_CELLS)


def test_the_destination_boxes_are_locked_for_a_run_and_say_so(qtbot):
    from review.features.batch_export.controls import RUNNING

    panel = _panel(qtbot)
    _output.set_destination_row_enabled(panel, False)
    assert not panel._to_files_cb.isEnabled() and panel._to_files_cb.toolTip().endswith(RUNNING)
    assert panel._fmt_cb.isEnabled(), "the format is not part of the lock"
    _output.set_destination_row_enabled(panel, True)
    assert panel._to_files_cb.isEnabled()


@pytest.mark.parametrize("name, attr", [("LineBatchExportPanel", "_line_channel_cb"), ("BarBatchExportPanel", "_bar_channel_cb")])
def test_the_channel_and_property_rows_write_the_pair_the_run_reads(qtbot, name, attr):
    panel = _panel(qtbot, name)
    channel, prop = getattr(panel, attr), getattr(panel, f"{attr}_metric")
    pick = panel._picks[attr]
    assert channel.currentText() == pick.channel.upper() and prop.currentText() == pick.metric
    prop.setCurrentText("Total Intensity")
    assert pick.metric == "Total Intensity"
    assert panel._selected_export_metric_key(attr) == "total_intensity"
    panel._ctx.state.channel.fluor_channels = ["gfp", "mcherry"]
    panel._refresh_channel_combos()
    # Written as every other page writes a channel, the token kept as the value (UX review U10).
    assert [channel.itemText(i) for i in range(channel.count())] == ["GFP", "MCHERRY"]
    channel.setCurrentText("MCHERRY")
    assert pick.channel == "mcherry" and panel._export_val_col_for(attr) == "mcherry_total_intensity"


def test_a_ratio_s_label_is_listed_as_it_was_written(qtbot):
    """Only a channel's token is written upper-case ("gfp" → "GFP"). A ratio's label is already how the user wrote
    it, and upper-casing it too turned "GFP/mCherry [my ratio]" into "GFP/MCHERRY [MY RATIO]"."""
    from types import SimpleNamespace

    panel = _panel(qtbot)
    panel._ctx.state.channel.fluor_channels = ["gfp", "mcherry"]
    panel._ctx.state.channel.ratio_metrics = [SimpleNamespace(display_label=lambda: "GFP/mCherry [my ratio]")]
    panel._refresh_channel_combos()
    channel = panel._line_channel_cb
    assert [channel.itemText(i) for i in range(channel.count())] == ["GFP", "MCHERRY", "GFP/mCherry [my ratio]"]


def test_a_ratio_channel_leaves_the_property_one_entry_and_a_real_one_gets_the_list_back(qtbot):
    from review.data.metric_labels import CALCULATED_VAL_LABEL

    panel = _panel(qtbot)
    attr = "_line_channel_cb"
    combo = getattr(panel, f"{attr}_metric")
    full = [combo.itemText(i) for i in range(combo.count())]
    assert len(full) > 1 and CALCULATED_VAL_LABEL not in full
    panel._ctx.state.channel.label_to_channel_key["GFP/MCHERRY"] = "ratio:gfp_mcherry"
    panel._ctx.state.channel.ratio_metrics = []
    panel._cmd_binder.write(f"pick.{attr}.channel", "GFP/MCHERRY")
    assert [combo.itemText(i) for i in range(combo.count())] == [CALCULATED_VAL_LABEL]
    assert panel._picks[attr].metric == CALCULATED_VAL_LABEL


def test_the_fold_change_row_writes_the_state_the_run_normalises_by(qtbot):
    from review.domain.control_ref import ControlRef

    panel = _panel(qtbot)
    panel._ctx.state.dataset.well_paths = {"A01": "/x", "B01": "/y"}
    panel._cmd_binder.refresh()
    ctrl, baseline = panel._fc_ctrl_combo, panel._fc_baseline_combo
    assert ctrl.currentText() == panel._FC_NO_CONTROL_LABEL and panel._fc_state().control is None
    ctrl.setCurrentText("B01")
    assert panel._fc_control == ControlRef.for_well("B01") and panel._fc_state().vs_control_on is True
    baseline.setCurrentText(panel._FC_T0_LABEL)
    assert panel._fc_state().vs_t0_on is True
    baseline.setCurrentText(panel._FC_NO_BASELINE_LABEL)
    assert panel._fc_state().vs_t0_on is False
    ctrl.setCurrentIndex(0)
    assert panel._fc_control is None and panel._fc_state().vs_control_on is False


def test_picking_a_control_drops_an_inherited_per_sample_mapping_and_its_entry(qtbot):
    from review.domain.control_ref import ControlRef

    panel = _panel(qtbot)
    panel._ctx.state.dataset.well_paths = {"A01": "/x", "B01": "/y"}
    panel._fc_control_mode, panel._fc_control_map = "per_sample", {"S1": ControlRef.for_well("A01")}
    panel._cmd_binder.refresh()
    assert panel._fc_ctrl_combo.currentText() == panel._FC_PER_SAMPLE_LABEL
    panel._fc_ctrl_combo.setCurrentText("B01")
    texts = [panel._fc_ctrl_combo.itemText(i) for i in range(panel._fc_ctrl_combo.count())]
    assert panel._FC_PER_SAMPLE_LABEL not in texts
    assert panel._fc_control_mode == "single" and not panel._fc_control_map


def test_the_axes_block_writes_the_fields_the_run_parses_once(qtbot):
    from review.features.batch_export.controls import NOT_DRAWN

    panel = _panel(qtbot)
    keys = [p.key for p in panel._PANELS]
    assert len(keys) > 1 and panel._x_min_edit is not None
    first, last = panel._panel_rows[keys[0]], panel._panel_rows[keys[-1]]
    box, lo, hi, scale = first
    panel._x_min_edit.setText("0")
    panel._x_min_edit.editingFinished.emit()
    lo.setText("1")
    lo.editingFinished.emit()
    from PySide6.QtTest import QTest
    hi.clear()
    QTest.keyClicks(hi, "2500")     # typed and not finished: another control's change does not erase it, and the run sees it
    scale.setCurrentIndex(2)
    assert hi.text() == "2500"
    assert panel._axes.x.low == "0" and panel._axes.panels[keys[0]].low == "1" and panel._axes.panels[keys[0]].scale == 2
    spec = _axes_block.snapshot_axes(panel)
    axis = spec.for_panel(keys[0])
    assert (spec.x_min, axis.y_min, axis.y_max, axis.y_log) == (0.0, 1.0, 2500.0, True)
    last[0].setChecked(False)
    assert not panel._axes.panels[keys[-1]].included
    assert not last[1].isEnabled() and last[1].toolTip().endswith(NOT_DRAWN)
    assert not _axes_block.snapshot_axes(panel).for_panel(keys[-1]).included
    assert box.isEnabled() and lo.isEnabled()


def test_the_timepoints_list_writes_the_state_the_run_reads_in_the_list_s_order(qtbot):
    panel = _panel(qtbot, "BarBatchExportPanel")
    panel._set_timepoints(["0", "24", "48"])
    assert panel._tp_lb.keys() == ["0", "24", "48"] and panel._selected_tps() == ["0", "24", "48"], "all by default"
    panel._tp_lb.setAll(False)
    assert panel._selected_tps() == []
    boxes = panel._tp_lb.boxes()
    boxes[2].setChecked(True)
    boxes[0].setChecked(True)
    assert panel._tps.chosen == frozenset({"0", "48"}) and panel._selected_tps() == ["0", "48"]
    panel._set_timepoints(["12"])
    assert panel._tp_lb.keys() == ["12"] and panel._selected_tps() == ["12"], "a new dataset re-offers all of its own"


def test_the_bar_layout_and_display_rows_write_the_options_a_run_reads(qtbot):
    from review.features.batch_export.controls import NOT_SPANNING

    panel = _panel(qtbot, "BarBatchExportPanel")
    bar = panel._bar
    assert (bar.multi_tp, bar.cluster, bar.pool_reps, bar.display) == (False, "well", True, "bar")
    assert not panel._group_mode_cb.isEnabled() and panel._group_mode_cb.toolTip().endswith(NOT_SPANNING)
    panel._multi_tp_cb.setChecked(True)
    assert bar.multi_tp and panel._group_mode_cb.isEnabled()
    panel._group_mode_cb.setCurrentIndex(panel._group_mode_cb.findData("timepoint"))
    panel._pool_reps_cb.setChecked(False)
    assert (bar.cluster, bar.pool_reps) == ("timepoint", False)
    assert panel._summary_figure_lead() == "One figure spanning every selected timepoint"


def test_the_scatter_axis_rows_write_the_pairs_the_run_snapshots(qtbot):
    from review.features.batch_export import ScatterBatchExportPanel

    panel = _scatter(qtbot, "aggregate")
    panel._ctx.state.channel.fluor_channels = ["gfp", "mcherry"]
    panel._refresh_pick_channels(panel._axis_attrs)
    x, y = panel._axis_attrs
    panel._sc_agg_x_cb.setCurrentText("MCHERRY")
    panel._sc_agg_metric_x_cb.setCurrentText("Total Intensity")
    assert panel._picks[x].channel == "mcherry" and panel._picks[x].metric == "Total Intensity"
    assert panel._scatter_metric_key(x) == "total_intensity"
    assert "Fraction above threshold" in [panel._sc_agg_metric_y_cb.itemText(i) for i in range(panel._sc_agg_metric_y_cb.count())]
    axes = panel._snapshot_scatter_axes()
    assert axes.mode == "aggregate" and "mcherry" in axes.stat_x.lower() and "total" in axes.stat_x.lower()
    assert isinstance(panel, ScatterBatchExportPanel) and panel._picks[y].include_fraction


def _scatter(qtbot, mode):
    from review.features.batch_export import ScatterBatchExportPanel
    from tests._minimal_shell import minimal_shell

    ctx, _window = minimal_shell(qtbot)
    panel = ScatterBatchExportPanel(ctx, None, scatter_mode=mode, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    return panel


def test_the_scatter_display_rows_write_the_options_a_job_reads(qtbot):
    cells = _scatter(qtbot, "cells")
    opts = cells._scat
    assert (opts.split_tp, opts.density, opts.xlog, opts.ylog, opts.color_tp, opts.gates, opts.layout) == (
        True, False, True, True, False, True, "overlay")
    cells._sc_density_cb.setChecked(True)
    cells._sc_ylog_cb.setChecked(False)
    cells._sc_layout_cb.setCurrentText("Separate axes")
    cells._scatter_split_tp_cb.setChecked(False)
    assert (opts.density, opts.ylog, opts.layout, opts.split_tp) == (True, False, "separate", False)
    assert cells._summary_figure_lead() == "One scatter figure spanning every selected timepoint"
    agg = _scatter(qtbot, "aggregate")
    assert not hasattr(agg, "_sc_density_cb") and not agg._scat.agg_xlog
    agg._sc_agg_xlog_cb.setChecked(True)
    assert agg._scat.agg_xlog and agg._agg_axis_labels("a", "b", agg._scat)[0] != "a"


def _response(qtbot, variables):

    from review.features.batch_export.response_panel import ResponseBatchExportPanel
    from tests._minimal_shell import minimal_shell

    ctx, _window = minimal_shell(qtbot)
    from review.domain.sample_variables import VariableSet

    ctx.state.selection.variables = VariableSet(tuple(variables), {})
    panel = ResponseBatchExportPanel(ctx, None, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    return panel


def test_the_response_rows_write_the_options_a_run_reads(qtbot):
    from review.domain.sample_variables import NUMBER, Variable

    dose = Variable("v1", "Dose", kind=NUMBER)
    other = Variable("v2", "Other", kind=NUMBER)
    cell = Variable("v3", "Cell line", kind="text")
    panel = _response(qtbot, [dose, other, cell])
    resp = panel._resp
    assert resp.x_var == "v1" and resp.series == "", "the first Number variable, and no series"
    assert [panel._x_var_cb.itemText(i) for i in range(panel._x_var_cb.count())] == ["Dose", "Other"]
    assert [panel._series_var_cb.itemText(i) for i in range(panel._series_var_cb.count())] == [
        "None", "Other", "Cell line"], "every variable but the one on the x axis"
    panel._series_var_cb.setCurrentText("Cell line")
    assert resp.series == "v3"
    panel._x_var_cb.setCurrentText("Other")
    assert resp.x_var == "v2" and resp.series == "v3"
    panel._series_var_cb.setCurrentText("Dose")
    panel._x_var_cb.setCurrentText("Dose")
    assert resp.series == "", "a series that became the axis is dropped"
    assert panel._selected_fit()[0] == panel._fit_models[0]
    panel._fit_model_cb.setCurrentIndex(1)
    panel._fit_top_edit.setText("100")      # typed, not finished: the run still sees it
    _axes_block.flush_text_fields(panel)
    assert panel._selected_fit() == (panel._fit_models[1], 100.0, None)


def test_export_is_the_pages_one_primary_and_is_greyed_with_its_reason_for_a_run(qtbot, monkeypatch):
    from review.features.batch_export.controls import RUNNING

    panel = _panel(qtbot)
    button = panel._run_btn
    assert button.text() == "Export" and button.property("variant") == "primary" and button.isEnabled()
    pressed = []
    monkeypatch.setattr(panel, "_run_batch", lambda: pressed.append(True))
    button.click()
    assert pressed == [True]
    _output.set_destination_row_enabled(panel, False)
    assert not button.isEnabled() and button.toolTip().endswith(RUNNING)
    _output.set_destination_row_enabled(panel, True)
    assert button.isEnabled()
