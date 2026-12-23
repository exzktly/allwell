"""A plot a person saves is drawn again with the observations, the nanowell metric and the pooling it was drawn with.

These three are the window's, not the saved view's, so a record that leaves them out is drawn with whatever they are set
to by then: a figure of cells per nanowell came back as a figure of cell brightness under the title it was saved with.

Through the real builders, the page's own Save, and the replay the deck and the headless report use, reading the drawn
artists. In the fixture the median number of cells per nanowell is 1 then 3 in A01 and 1 then 1 in B01; the brightness of
the cells is another figure altogether, and so is the occupied share.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.features.saved_plots.collect import capture_params  # noqa: E402
from review.features.saved_plots.state import get_store  # noqa: E402
from tests.test_plots_draw_nanowell_well_medians import _shell  # noqa: E402
from tests.test_scatter_draws_nanowell_observations import scatter_ctx  # noqa: E402, F401

COUNTS_OVER_TIME = {"A01": [1.0, 3.0], "B01": [1.0, 1.0]}


def _line_page(qtbot, tmp_path):
    ctx = _shell(qtbot, tmp_path, "review.features.lineplot.tab_view.build_line_graphs_tab", "line")
    ctx.features.redraw(ctx, "Line Graphs")
    return ctx


def _lines(ctx) -> dict:
    return {ln.get_label(): ln.get_ydata().tolist() for ln in ctx.widgets.get("_line_ax_mean").lines}


def _save(ctx, tab: str, title: str = "mine"):
    from review.features.saved_plots.controller import save_plot_from_card

    save_plot_from_card(ctx, tab, b"\x89PNG", title)
    return next(r for r in get_store(ctx).records if r.title == title or not title)


def _said(ctx, monkeypatch) -> list[str]:
    said: list[str] = []
    monkeypatch.setattr(ctx.notify, "set_status", lambda text, *a, **k: said.append(str(text)))
    return said


def test_a_line_graph_of_nanowells_stays_one_when_the_window_shows_cells(qtbot, tmp_path):
    from review.features.saved_plots._render import render_saved_plot

    ctx = _line_page(qtbot, tmp_path)
    assert _lines(ctx) == COUNTS_OVER_TIME
    rec = _save(ctx, "Line Graphs")
    assert {k: rec.params[k] for k in ("observations", "nanowell_metric", "pool_replicates")} == {
        "observations": "nanowells", "nanowell_metric": "n", "pool_replicates": True}
    ctx.state.plot.observations, ctx.state.plot.nanowell_metric = "cells", "occupied"
    ctx.features.redraw(ctx, "Line Graphs")
    assert _lines(ctx) != COUNTS_OVER_TIME
    drawn = render_saved_plot(ctx, rec)
    assert not drawn.reason and drawn.note == "" and _lines(ctx) == COUNTS_OVER_TIME


def test_another_metric_chosen_since_is_not_drawn_under_the_saved_title(qtbot, tmp_path):
    from review.features.saved_plots.controller import restore_saved_plot

    ctx = _line_page(qtbot, tmp_path)
    rec = _save(ctx, "Line Graphs")
    ctx.state.plot.nanowell_metric = "occupied"
    ctx.features.redraw(ctx, "Line Graphs")
    assert _lines(ctx) != COUNTS_OVER_TIME
    restore_saved_plot(ctx, rec.id)
    assert _lines(ctx) == COUNTS_OVER_TIME


def test_a_plot_of_cells_stays_one_when_the_window_shows_nanowells(qtbot, tmp_path):
    from review.features.saved_plots.controller import restore_saved_plot

    ctx = _line_page(qtbot, tmp_path)
    ctx.state.plot.observations = "cells"
    ctx.features.redraw(ctx, "Line Graphs")
    of_cells = _lines(ctx)
    rec = _save(ctx, "Line Graphs")
    assert rec.params["observations"] == "cells" and "nanowell_metric" not in rec.params
    ctx.state.plot.observations = "nanowells"
    ctx.features.redraw(ctx, "Line Graphs")
    assert _lines(ctx) == COUNTS_OVER_TIME
    restore_saved_plot(ctx, rec.id)
    assert _lines(ctx) == of_cells


@pytest.mark.parametrize("pooled", [True, False])
def test_pooling_is_the_saved_plots_own(qtbot, tmp_path, pooled):
    from review.features.saved_plots.controller import restore_saved_plot

    ctx = _line_page(qtbot, tmp_path)
    ctx.state.plot.bar_pool_replicates = pooled
    rec = _save(ctx, "Line Graphs")
    ctx.state.plot.bar_pool_replicates = not pooled
    restore_saved_plot(ctx, rec.id)
    assert ctx.state.plot.bar_pool_replicates is pooled


def test_an_older_record_is_drawn_as_the_window_is_and_says_so(qtbot, tmp_path, monkeypatch):
    from review.features.saved_plots._render import render_saved_plot
    from review.features.saved_plots.controller import restore_saved_plot

    ctx = _line_page(qtbot, tmp_path)
    rec = _save(ctx, "Line Graphs")
    for key in ("observations", "nanowell_metric", "nanowell_metric_label", "pool_replicates"):
        rec.params.pop(key)
    said = _said(ctx, monkeypatch)
    ctx.state.plot.nanowell_metric, ctx.state.plot.bar_pool_replicates = "n", False
    restore_saved_plot(ctx, rec.id)
    assert _lines(ctx) == COUNTS_OVER_TIME and ctx.state.plot.bar_pool_replicates is False
    sentence = ("It does not say whether it showed cells or nanowells, so it is drawn with what Observations is set to now "
                "({}). Save it again to keep the choice.")
    assert said[-1].endswith(sentence.format("nanowells"))
    ctx.state.plot.observations = "cells"
    assert render_saved_plot(ctx, rec).note == sentence.format("cells")


def test_a_dataset_without_nanowells_has_nothing_unsaid(shell_ctx):
    from types import SimpleNamespace

    from review.features.saved_plots.controller import unrecorded_observations_sentence

    ctx, _window = shell_ctx
    # The switch is left on from another plate; this one has cells only, so cells are what was drawn.
    ctx.state.plot.observations = "nanowells"
    params, _gates = capture_params(ctx, "Line Graphs")
    assert params["observations"] == "cells" and "nanowell_metric" not in params
    assert "observations" not in capture_params(ctx, "Image Table")[0]
    assert unrecorded_observations_sentence(ctx, SimpleNamespace(tab="Line Graphs", params={"x": 1})) == ""


def test_the_scatter_s_two_nanowell_axes_come_back(scatter_ctx):
    from review.features.saved_plots.controller import restore_saved_plot

    ctx = scatter_ctx
    ctx.state.plot.observations = "nanowells"
    ctx.features.redraw(ctx, "Scatter Plot")
    st, store = ctx.state.scatter, ctx.widgets.get("_scatter_binder").store
    offered = [o.value for o in store.nw_metric_options("cells")]
    default = store.nw_axes("cells")
    mine = next((x, y) for x in offered for y in offered if x != y and (x, y) != default)
    st.nw_x, st.nw_y = mine
    ctx.features.redraw(ctx, "Scatter Plot")
    rec = _save(ctx, "Scatter Plot")
    st.nw_x, st.nw_y = "", ""
    restore_saved_plot(ctx, rec.id)
    assert store.nw_axes("cells") == mine != default
    labels = {o.value: o.label for o in store.nw_metric_options("cells")}
    assert rec.summary.splitlines()[2:5] == [f"x: {labels[mine[0]]}", f"y: {labels[mine[1]]}", "One dot is: a nanowell"]
    # And a plot saved with the page's default pair does not take a pair chosen since.
    st.nw_x, st.nw_y = "", ""
    plain = _save(ctx, "Scatter Plot", "plain")
    st.nw_x, st.nw_y = mine
    restore_saved_plot(ctx, plain.id)
    assert store.nw_axes("cells") == default


def test_a_scatter_of_stacked_panels_comes_back_stacked(scatter_ctx):
    from review.features.saved_plots.controller import restore_saved_plot

    ctx = scatter_ctx
    ctx.state.plot.observations = "cells"
    ctx.features.redraw(ctx, "Scatter Plot")
    layout, fig = ctx.widgets.get("_scatter_layout_cb"), ctx.widgets.get("_scatter_fig")
    overlaid = _save(ctx, "Scatter Plot", "overlaid")
    assert len(fig.axes) == 1
    layout.setCurrentText("Separate axes")
    assert len(fig.axes) == 2, "one panel for each of the two wells"
    stacked = _save(ctx, "Scatter Plot", "stacked")
    restore_saved_plot(ctx, overlaid.id)
    assert (len(fig.axes), layout.currentText()) == (1, "Overlay")
    restore_saved_plot(ctx, stacked.id)
    assert (len(fig.axes), layout.currentText()) == (2, "Separate axes")
    # A plot saved before the layout was kept, and one with a layout this version does not know, leave it as it is.
    for block in (overlaid.params["tabs"]["Scatter Plot"], stacked.params["tabs"]["Scatter Plot"]):
        block.pop("layout")
    restore_saved_plot(ctx, overlaid.id)
    assert layout.currentText() == "Separate axes"
    overlaid.params["tabs"]["Scatter Plot"]["layout"] = "Spiral"
    restore_saved_plot(ctx, overlaid.id)
    assert (ctx.state.feature_slice("scatter").layout, layout.currentText()) == ("Separate axes", "Separate axes")


def test_the_caption_names_the_nanowell_metric_and_not_the_cells_channel(qtbot, tmp_path):
    ctx = _line_page(qtbot, tmp_path)
    rec = _save(ctx, "Line Graphs", "")
    assert rec.title == "Cell count over time by well"
    assert rec.summary.splitlines() == [
        "Tab: Line Graphs", "Wells (2): A01, B01", "Observations: nanowells", "Measurement: Cell count", "Error band: SEM"]


def test_redrawing_for_the_deck_leaves_the_window_as_it_was(qtbot, tmp_path):
    """The deck replays the plots it needs a vector of, and puts everything back: these choices, and every cutoff."""
    from review.features.saved_plots.controller import _LiveState, restore_saved_plot

    ctx = _line_page(qtbot, tmp_path)
    ctx.state.plot.observations = "cells"
    rec = _save(ctx, "Line Graphs")
    plot, gating = ctx.state.plot, ctx.state.cell_gating
    plot.observations, plot.nanowell_metric, plot.bar_pool_replicates = "nanowells", "occupied", False
    gating.thresh_count_on = {"gfp": 7.0}
    gate = {"name": "G1", "x0": 0.0, "y0": 0.0, "x1": 1.0, "y1": 1.0, "x_col": "a", "y_col": "b"}
    # Drawn, and one of them chosen, but not in use.
    gating.scatter_gates, gating.gating_choices = [gate], {"G1"}
    live = _LiveState(ctx)
    restore_saved_plot(ctx, rec.id, adopt_groups=True)
    assert plot.observations == "cells" and gating.thresh_count_on.get("gfp") != 7.0 and not gating.scatter_gates
    live.restore(ctx)
    assert (plot.observations, plot.nanowell_metric, plot.bar_pool_replicates) == ("nanowells", "occupied", False)
    assert gating.thresh_count_on["gfp"] == 7.0 and gating.gating_choices == {"G1"} and gating.scatter_gates == [gate]
