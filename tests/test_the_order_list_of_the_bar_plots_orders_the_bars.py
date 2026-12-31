"""The *Replicate set order* and *Well order* lists of Bar Plots ▸ Appearance are the order of its bars: moving a row and
pressing Apply is the same act as dragging a bar, and the list follows a drag and a *Reset order*. The order the other plots
share is neither read nor written there."""
from __future__ import annotations

import pytest

from domain.selections_format import make_selection
from review.core.plot_orchestrator import redraw_app
from review.domain.viewer_state import parse_rc
from review.features.agent._draw_values import READERS
from review.features.barplot._drag_reorder import bar_reset_order
from review.features.barplot.controller import ordered_bar_keys, rep_sets_active
from review.features.barplot.controller import redraw_bars
from review.features.export.style import style_sidebar
from tests._minimal_shell import build_page
from tests.fixtures.mini_dataset import build_mini_dataset

GROUPS = {"alpha": ["A01"], "beta": ["A02"], "gamma": ["B01", "B02"]}
WELLS = ["A01", "A02", "B01", "B02"]


def _panel(qtbot, tmp_path, grouped: bool):
    ctx, window, *_ = build_page(qtbot, "Bar Plots", build_mini_dataset(tmp_path / "plate"))
    selection, plot = ctx.state.selection, ctx.state.plot
    selection.selected_wells = set(WELLS)
    if grouped:
        selection.selections = [make_selection(name=n, wells=w) for n, w in GROUPS.items()]
    # An order the other plots draw in, which the bars have no part in.
    plot.line_order_rsets, plot.line_order_wells = ["gamma", "beta", "alpha"], ["B02", "B01", "A02", "A01"]
    ctx.state.bar.tp_selections = {"0": False, "24": True, "48": False}
    window._rep_sets_active, window._parse_rc = lambda: rep_sets_active(ctx), parse_rc    # these three lines: what the app's shell wires
    ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
    ctx.runtime.barplot.well_display_label = lambda well: well
    redraw_bars(ctx)
    panel = style_sidebar(window, "bar")
    return ctx, panel._line_order_lists["rsets" if grouped else "wells"]


def _rows(order) -> list[str]:
    return [token for token, _label in order.pairs()]


def _drawn(ctx) -> list[str]:
    return [row["group"] for row in READERS["Bar Plots"](ctx).values]


@pytest.mark.parametrize("grouped", [True, False], ids=["replicate sets", "wells"])
def test_a_row_moved_and_applied_moves_its_bar(qtbot, tmp_path, grouped):
    ctx, order = _panel(qtbot, tmp_path, grouped)
    plot, start = ctx.state.plot, list(GROUPS) if grouped else WELLS
    assert _rows(order) == _drawn(ctx) == start and not order.isHidden()
    values = {row["group"]: row["value"] for row in READERS["Bar Plots"](ctx).values}

    order.list.setCurrentRow(0)
    order.move(+1)
    assert _drawn(ctx) == start and plot.bar_order is None            # staged, not applied
    order.apply_button.click()
    moved = [start[1], start[0], *start[2:]]
    assert _drawn(ctx) == plot.bar_order == _rows(order) == moved
    assert {row["group"]: row["value"] for row in READERS["Bar Plots"](ctx).values} == values
    assert (plot.line_order_rsets, plot.line_order_wells) == (["gamma", "beta", "alpha"], ["B02", "B01", "A02", "A01"])


@pytest.mark.parametrize("grouped", [True, False], ids=["replicate sets", "wells"])
def test_the_list_follows_a_dragged_bar_and_reset_order(qtbot, tmp_path, grouped):
    ctx, order = _panel(qtbot, tmp_path, grouped)
    start = list(GROUPS) if grouped else WELLS
    ctx.state.plot.bar_order = [*start[1:], start[0]]                 # what a drop writes
    redraw_bars(ctx)
    assert _rows(order) == ordered_bar_keys(ctx) == [*start[1:], start[0]]
    bar_reset_order(ctx)
    assert _rows(order) == _drawn(ctx) == start


@pytest.mark.parametrize("tab", ["Bar Plots", "Line Graphs"])
def test_an_order_not_applied_is_dropped_once_its_rows_are_gone(qtbot, tmp_path, tab):
    """Left in the list, its Apply would order bars that are no longer there and leave out what is."""
    if tab == "Bar Plots":
        ctx, order = _panel(qtbot, tmp_path, True)
        draw = redraw_bars
    else:
        ctx, window, *_ = build_page(qtbot, tab, build_mini_dataset(tmp_path / "plate"))
        ctx.state.selection.selected_wells = set(WELLS)
        ctx.state.selection.selections = [make_selection(name=n, wells=w) for n, w in GROUPS.items()]
        window._rep_sets_active, window._parse_rc = lambda: rep_sets_active(ctx), parse_rc
        draw = redraw_app
        draw(ctx)
        order = style_sidebar(window, "line")._line_order_lists["rsets"]
    order.list.setCurrentRow(0)
    order.move(+1)
    draw(ctx)
    assert _rows(order) == ["beta", "alpha", "gamma"]           # a plain redraw leaves it
    ctx.state.selection.selections = [s for s in ctx.state.selection.selections if s["name"] != "beta"]
    draw(ctx)
    assert _rows(order) == ["alpha", "gamma"]
