"""A Line Graphs panel's key is shown or hidden by a right-click on the panel, and stays so at every later draw.

The style pass that runs at the end of each draw set every legend of the figure visible, over what the renderer had just
decided for the panel. A key hidden by a click came back with the next redraw, and the Fraction and N panels, whose keys
are off until asked for (``plot_state.default_legend``), drew them all along. Driven through the page's own builder, its
own redraw and a real mouse press on the panel.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

PANELS = {"mean": "_line_ax_mean", "frac": "_line_ax_frac", "n": "_line_ax_n", "cdf": "_line_ax_cdf"}


@pytest.fixture
def page(qtbot, mini_dataset_shape):
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset_shape)
    ctx.state.selection.selected_wells = {"A01", "A02"}
    _redraw(ctx)
    return ctx


def _redraw(ctx) -> None:
    from review.core.plot_orchestrator import redraw_app

    redraw_app(ctx)
    ctx.widgets.get("_line_fig").canvas.draw()


def _keys(ctx) -> dict[str, bool]:
    return {name: ctx.widgets.get(ax).get_legend().get_visible() for name, ax in PANELS.items()}


def _right_click(ctx, panel: str) -> str:
    """Press the right button in the middle of *panel*, and answer the status line."""
    from matplotlib.backend_bases import MouseEvent

    said: list[str] = []
    ctx.window._set_status = said.append
    canvas, ax = ctx.widgets.get("_line_canvas"), ctx.widgets.get(PANELS[panel])
    x, y = ax.transAxes.transform((0.5, 0.5))
    canvas.callbacks.process("button_press_event", MouseEvent("button_press_event", canvas, x, y, 3))
    return said[-1]


def test_the_fraction_and_n_panels_draw_no_key_until_one_is_asked_for(page):
    assert _keys(page) == {"mean": True, "frac": False, "n": False, "cdf": True}


def test_a_click_holds_at_the_next_draw(page):
    assert _right_click(page, "mean") == "Legend for 'mean' plot hidden  (right-click to toggle)"
    assert _right_click(page, "n") == "Legend for 'n' plot shown  (right-click to toggle)"
    asked = {"mean": False, "frac": False, "n": True, "cdf": True}
    assert _keys(page) == asked
    _redraw(page)
    assert _keys(page) == asked, "the next draw did not keep what the clicks set"
    _right_click(page, "mean")
    _redraw(page)
    assert _keys(page) == {**asked, "mean": True}


def test_show_legend_off_hides_every_key_and_a_click_says_so(page):
    from review.core.plot_style import figure_prefs

    prefs = figure_prefs(page, page.widgets.get("_line_fig"))
    prefs["legend_show"] = False
    _redraw(page)
    assert _keys(page) == dict.fromkeys(PANELS, False)
    assert _right_click(page, "frac") == "Legend for 'frac' plot is on, but Show legend is off in Appearance"
    assert _keys(page) == dict.fromkeys(PANELS, False)
    prefs["legend_show"] = True
    _redraw(page)
    assert _keys(page) == {"mean": True, "frac": True, "n": False, "cdf": True}      # the click counted, and only it


def test_batch_export_draws_the_keys_the_page_starts_with(page):
    """It hands the painter no choice of its own, so its figure has the page's first look (``plot_state.default_legend``)."""
    from types import SimpleNamespace

    from matplotlib.figure import Figure

    from review.core.plot_style import DEFAULT_EXPORT_STYLE_PREFS, apply_export_style_prefs
    from review.features.lineplot import controller

    fig = Figure()
    axes = dict(zip(("mean", "frac", "n", "cdf"), fig.subplots(4, 1), strict=True))
    for ax in axes.values():
        ax.plot([0, 1], [1, 2], label="A01")
        ax.plot([0, 1], [2, 1], label="A02")
    controller._finalize_line_axes(
        SimpleNamespace(**axes), any_ts=True, any_cdf=True, any_n=True, fov_active=False, fc_active=False,
        legend_kw={}, threshold=0.0, warn="red", muted_fg="grey", legend_visible=None)
    first_look = {"mean": True, "frac": False, "n": False, "cdf": True}
    assert {k: ax.get_legend().get_visible() for k, ax in axes.items()} == first_look
    apply_export_style_prefs(fig, dict(DEFAULT_EXPORT_STYLE_PREFS))
    assert {k: ax.get_legend().get_visible() for k, ax in axes.items()} == first_look


def test_an_agent_sets_what_the_clicks_set(page):
    """``panel_keys`` of ``draw_plot`` leaves the page as the right-clicks do, and reads what they left."""
    from review.features.agent._settings_extra import ExtraStore, specs

    store = ExtraStore(page, "Line Graphs")
    spec = next(s for s in specs(store) if s.id == "panel_keys")
    assert [(o.value, o.label) for o in spec.options_for(store)] == [
        ("mean", "Mean"), ("frac", "Fraction"), ("n", "N"), ("cdf", "CDF")]
    assert store.read(spec.bind) == ["mean", "cdf"]
    _right_click(page, "frac")
    assert store.read(spec.bind) == ["mean", "frac", "cdf"]
    store.write(spec.bind, ["n", "frac"])
    _redraw(page)
    assert _keys(page) == {"mean": False, "frac": True, "n": True, "cdf": False}
    assert "panel_keys" not in {s.id for s in specs(ExtraStore(page, "Distribution"))}
