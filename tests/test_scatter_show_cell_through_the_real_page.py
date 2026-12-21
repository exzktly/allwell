"""The Cell Inspector's *Show in Scatter Plot* (``scatter.show_cell``) through the real Scatter page and its real redraw.

``tests/test_cell_inspector_app.py`` drives the card's button over a stand-in redraw (the page needs a whole plate); this file
drives the service itself over a real Scatter tab on the nanowell fixture dataset, so the ring is the one the page's own redraw
and ``paint_focus_ring`` put on the axes the page drew, and nothing on the way is stubbed (CLAUDE.md §7.8 rule 3)."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from tests.test_scatter_draws_nanowell_observations import scatter_ctx  # noqa: E402,F401


def _ring_points(ax):
    from review.features.scatter._cell_rings import RING_GID

    return [tuple(map(float, (ln.get_xdata()[0], ln.get_ydata()[0]))) for ln in ax.lines if ln.get_gid() == RING_GID]


def _plotted(ctx):
    from review.data.data_loading import get_rows
    from review.features.scatter.controller import redraw_scatter_orchestrate
    from tests._scatter_axes import open_axes

    reg = open_axes(ctx)
    reg.get("_scatter_ch_x_cb").setCurrentText("GFP")
    reg.get("_scatter_ch_y_cb").setCurrentText("GFP")
    redraw_scatter_orchestrate(ctx)
    pts = ctx.runtime.scatter.interaction_cache["axes_points"][0][1]
    out = []
    for x, y, (well, _f, nid, row) in pts:
        r = get_rows(ctx, well).iloc[row]
        out.append(((float(x), float(y)), (well, str(r["fov"]), str(r["timepoint"]), nid)))
    return out


def test_show_cell_rings_exactly_the_asked_cell_on_the_page_s_own_redraw(scatter_ctx):
    from review.core.cell_focus import focused_cell
    from review.features.scatter.controller import show_cell

    ctx = scatter_ctx
    plotted = _plotted(ctx)
    assert len(plotted) > 2
    # the last point, not the first: a ring painted on the first point drawn is the wrong answer here
    point, (well, fov, tp, nid) = plotted[-1]
    assert point != plotted[0][0]
    # the plot as the page holds it before it was ever drawn: nothing on the axes, nothing to ring until the service redraws
    ctx.runtime.scatter.interaction_cache = {}
    ctx.widgets.get("_ax_scatter").cla()
    assert show_cell(ctx, well, fov, tp, nid) == ""
    assert _ring_points(ctx.widgets.get("_ax_scatter")) == [point]          # one ring, on that cell's point
    assert focused_cell(ctx).nucleus_id == int(nid) and focused_cell(ctx).well == well


def test_show_cell_says_not_plotted_for_a_cell_the_page_did_not_draw(scatter_ctx):
    from review.features.scatter.controller import NOT_PLOTTED, show_cell

    ctx = scatter_ctx
    plotted = _plotted(ctx)
    _point, (well, fov, tp, _nid) = plotted[0]
    absent = 1 + max(int(n) for _p, (_w, _f, _t, n) in plotted)            # a nucleus id no point carries
    assert show_cell(ctx, well, fov, tp, absent) == NOT_PLOTTED
    assert _ring_points(ctx.widgets.get("_ax_scatter")) == []


def test_show_cell_while_the_plots_are_held_says_it_waits_and_does_not_redraw(scatter_ctx, monkeypatch):
    """While a load holds every plot the page's redraw draws nothing, so "not plotted" would be a guess about a plot that does
    not exist yet; the service says it waits, and the redraw that ends the hold rings the focused cell."""
    from review.core import plot_hold
    from review.features.scatter import controller
    from review.features.scatter.controller import NOT_PLOTTED, PLOT_HELD, show_cell

    ctx = scatter_ctx
    plotted = _plotted(ctx)
    point, (well, fov, tp, nid) = plotted[-1]
    redraws = []
    real = controller.redraw_scatter_orchestrate
    monkeypatch.setattr(controller, "redraw_scatter_orchestrate", lambda c: redraws.append(1) or real(c))
    plot_hold.hold(ctx, plot_hold.HOLD_LOADING)
    said = show_cell(ctx, well, fov, tp, nid)
    assert said == PLOT_HELD and said != NOT_PLOTTED and redraws == []
    plot_hold.release(ctx)
    real(ctx)
    assert _ring_points(ctx.widgets.get("_ax_scatter")) == [point]
