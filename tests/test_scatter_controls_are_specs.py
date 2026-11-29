"""Scatter Plot's Layout and Color by time are rendered from specs (``review/features/scatter/controls.py``), driven
through the registry's real builder in the minimal shell, and offered only in the mode they belong to.

Layout used to live only in its combo box, which the renderer read by its text; it is ``ScatterState.layout`` now,
so the assertions are on the state and on the figure the state draws.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def page(qtbot, mini_dataset):
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Scatter Plot", mini_dataset)
    ctx.state.selection.selected_wells = set(sorted(ctx.state.dataset.well_paths)[:2])
    ctx.runtime.scatter.set_mode("cells")
    return ctx


def test_choosing_separate_axes_reaches_the_state_and_stacks_the_panels(page):
    from review.features.scatter.controller import redraw_scatter_orchestrate

    combo = page.widgets.get("_scatter_layout_cb")
    redraw_scatter_orchestrate(page)
    overlaid = len(page.widgets.get("_scatter_fig").axes)
    combo.setCurrentText("Separate axes")
    assert page.state.scatter.layout == "Separate axes"
    stacked = len(page.widgets.get("_scatter_fig").axes)
    assert stacked == 2 and stacked > overlaid, (overlaid, stacked)


def test_a_mode_change_offers_only_that_mode_s_controls(page):
    binder = page.widgets.get("_scatter_binder")
    layout = binder.bound("layout")
    assert layout.widget.property("specWanted")
    page.runtime.scatter.set_mode("aggregate")
    assert not layout.widget.property("specWanted") and layout.widget.isHidden()
    page.runtime.scatter.set_mode("cells")
    assert layout.widget.property("specWanted") and not layout.widget.isHidden()


def test_color_by_time_set_elsewhere_moves_its_switch(page):
    from review.features.scatter import view_state_io

    switch = page.widgets.get("_scatter_color_by_tp_btn")
    assert not switch.isChecked() and switch.knobPosition == 0.0
    view_state_io.apply_scatter(page, {"color_by_tp": True})      # a restored view
    assert page.state.scatter.color_by_tp is True
    assert switch.isChecked() and switch.knobPosition == 1.0


def test_cells_in_gates_narrows_the_cloud_and_says_so(page):
    """*Cells: All | In gates* (it was the *Apply gates* switch on the band, which the design language allows only
    in an inspector row). In gates reaches the state the collector reads, and the figure says gate-filtered."""
    from review.features.scatter.controller import redraw_scatter_orchestrate

    seg = page.widgets.get("_scatter_apply_gates_btn")
    assert seg.currentData() is False
    seg.setCurrentIndex(1)
    assert page.state.scatter.apply_gates_to_points is True
    redraw_scatter_orchestrate(page)
    fig = page.widgets.get("_scatter_fig")
    texts = [t.get_text() for t in fig.texts] + [ax.get_title() for ax in fig.axes] + \
            [ax.get_xlabel() for ax in fig.axes]
    assert any("gate-filtered" in t for t in texts), texts


# ── the eight axis pickers ───────────────────────────────────────────────────

def _entries(combo):
    return [combo.itemText(i) for i in range(combo.count()) if combo.itemData(i) is not None and
            not str(combo.itemData(i)).startswith("header:")]


def _settle(page):
    """Let the Axes page that just left be deleted, and the binder drop its records."""
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    page.widgets.get("_scatter_binder").refresh()


def test_every_axis_picker_is_rendered_by_a_spec(page):
    """Each page's Axes page is built for the inspector when its row is pressed and deleted when it leaves: with the
    per-cell one open the binder holds every spec but the aggregate page's pickers, and the other way round."""
    from review.features.scatter.controls import AXIS_PATHS, NW_PATHS, SPECS
    from tests._scatter_axes import open_axes

    binder = page.widgets.get("_scatter_binder")
    assert len([s for s in SPECS if s.bind in AXIS_PATHS]) == 8 and len([s for s in SPECS if s.bind in NW_PATHS]) == 8
    agg_pickers = {s.id for s in SPECS if s.id.startswith("agg_") and s.id != "agg_timepoints"
                   and (s.bind in AXIS_PATHS or s.bind in NW_PATHS)}
    cell_pickers = {s.id for s in SPECS if (s.bind in AXIS_PATHS or s.bind in NW_PATHS)} - agg_pickers
    open_axes(page, "cells")
    assert {b.spec.id for b in binder.controls()} == {s.id for s in SPECS} - agg_pickers
    open_axes(page, "aggregate")
    _settle(page)
    assert {b.spec.id for b in binder.controls()} == {s.id for s in SPECS} - cell_pickers


def test_the_axis_the_user_picks_is_the_one_the_plot_and_the_export_read(page):
    from review.data.metric_labels import METRIC_LABEL_TO_KEY
    from review.features.scatter.controller import scatter_axis_channel, scatter_axis_metric_key

    from tests._scatter_axes import open_axes

    reg = open_axes(page)
    ch_x, metric_y = reg.get("_scatter_ch_x_cb"), reg.get("_scatter_metric_y_cb")
    channels = _entries(ch_x)
    assert len(channels) >= 2, channels
    ch_x.setCurrentIndex(ch_x.findText(channels[1]))
    assert page.state.scatter.ch_x == channels[1] and scatter_axis_channel(page, "x") == channels[1]
    wanted = next(label for label in _entries(metric_y)
                  if METRIC_LABEL_TO_KEY.get(label) not in (None, "mean_intensity"))
    metric_y.setCurrentIndex(metric_y.findText(wanted))
    assert page.state.scatter.metric_y == wanted
    assert scatter_axis_metric_key(page, "y") == METRIC_LABEL_TO_KEY[wanted], "the choice reached the state, not the plot"


def test_the_aggregate_page_offers_the_fraction_and_reads_it_back_as_its_key(page):
    from review.data.metric_labels import FRACTION_LABEL, FRACTION_METRIC_KEY
    from review.features.scatter.controller import scatter_axis_metric_key

    from tests._scatter_axes import open_axes

    combo = open_axes(page, "aggregate").get("_scatter_agg_metric_x_cb")
    assert FRACTION_LABEL in _entries(combo)
    combo.setCurrentIndex(combo.findText(FRACTION_LABEL))
    assert page.state.scatter.agg_metric_x == FRACTION_LABEL
    assert scatter_axis_metric_key(page, "x", agg=True) == FRACTION_METRIC_KEY


def test_a_restored_view_moves_the_axis_pickers_and_a_gone_choice_is_left_alone(page):
    from review.features.scatter import view_state_io as io

    from tests._scatter_axes import open_axes

    ch_y = open_axes(page).get("_scatter_ch_y_cb")
    channels = _entries(ch_y)
    io.apply_scatter(page, {"ch_y": channels[0].lower(), "agg_ch_x": "NOT-A-CHANNEL"})   # case drift; a name not offered
    assert page.state.scatter.ch_y == channels[0] and ch_y.currentText() == channels[0]
    assert page.state.scatter.agg_ch_x != "NOT-A-CHANNEL", "a name the dataset does not offer reached the state"
    saved = io.snapshot_scatter(page)
    assert saved["ch_y"] == channels[0]
    assert {"ch_x", "metric_x", "metric_y", "agg_ch_y", "agg_metric_y", "mode"} <= set(saved)


def test_under_nanowells_the_cell_pickers_are_hidden_and_come_back(page, monkeypatch):
    from review.domain.observation import NANOWELLS
    from review.features.scatter import controls

    from tests._scatter_axes import open_axes

    open_axes(page)
    binder = page.widgets.get("_scatter_binder")
    picker = binder.bound("ch_x")
    assert picker.widget.property("specWanted")
    monkeypatch.setattr(controls, "effective_observations", lambda _ctx, _leaf: NANOWELLS)
    binder.refresh()
    assert not picker.widget.property("specWanted"), "a cell axis picker stayed offered beside the nanowell metrics"
    monkeypatch.undo()
    binder.refresh()
    assert picker.widget.property("specWanted")


def test_reset_puts_the_axes_back_to_the_defaults(page):
    from tests._scatter_axes import open_axes

    ch_x = open_axes(page).get("_scatter_ch_x_cb")
    channels = _entries(ch_x)
    ch_x.setCurrentIndex(ch_x.findText(channels[-1]))
    assert page.features.call("scatter.reset_view", page) is True
    assert page.state.scatter.ch_x == "" and ch_x.currentText() == channels[0]


def test_highlight_saved_cells_lists_the_sets_and_choosing_one_highlights_it(page):
    """A choice over the saved sets: it re-lists when a set is saved elsewhere (``cell_sets.REFRESH_KEYS`` names the
    binder), and picking one reaches ``cell_sets`` — the state the figure's rings and its title read."""
    from review.core.cell_sets import add_set
    from review.features.scatter.controls import NO_HIGHLIGHT

    combo = page.widgets.get("_scatter_highlight_cb")
    assert [combo.itemText(i) for i in range(combo.count())] == [NO_HIGHLIGHT]
    saved = add_set(page, [("A01", "1", "24h", 2)])
    assert [combo.itemText(i) for i in range(combo.count())] == [NO_HIGHLIGHT, saved.name]
    combo.setCurrentIndex(1)
    assert page.state.cell_sets.highlight == saved.name
    combo.setCurrentIndex(0)
    assert page.state.cell_sets.highlight is None
