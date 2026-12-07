"""Row J11: the Tracking page's figures take the Properties sidebar, the export style and the plot card's theme.

Every test drives the real page (``tests/_minimal_shell.py::build_page``) and reads the drawn figure back by the ``gid``
of its artists. The dataset is the three-well fixture with B01 failed, so the figures are drawn from two of three
selected wells and the first caption line is the partial-state warning. Focus is set on ``A01`` track 6, the nucleus-3
segment of the fixture.
"""

from __future__ import annotations

import pytest

from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

FOCUS = ("A01", 6)


@pytest.fixture(autouse=False)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


@pytest.fixture
def page(qtbot, tmp_path, clean_memo):
    """The built page with A01, A02 and B01 (failed) selected and collected, and the focus on A01 track 6."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02", "B01"), fovs=("001",), gap_fov=None,
                               failed=("B01",))
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    wells = ("A01", "A02", "B01")
    ctx.state.selection.selected_wells = set(wells)
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and set(wells) <= set(st.data), timeout=10000)
    controller.set_focus(ctx, *FOCUS)
    return ctx


def _fig(ctx):
    return ctx.widgets.get("_tr_fig")


def _artist(ctx, gid):
    found = [a for ax in _fig(ctx).axes for a in (*ax.lines, *ax.collections, *ax.texts) if a.get_gid() == gid]
    assert len(found) == 1, f"{gid}: {len(found)} artists"
    return found[0]


def _rgb(colour):
    from matplotlib.colors import to_hex

    return to_hex(colour).lower()


def _caption(ctx, k=0):
    return next(t for t in _fig(ctx).texts if t.get_gid() == f"caption:{k}")


def _publication(ctx):
    from review.features.tracking import controller

    ctx.widgets.get("_tr_card").setPlotTheme("publication")
    controller.tr_redraw(ctx)


# ── the theme ──────────────────────────────────────────────────────────────────────────────────────────────


def test_the_focused_track_is_the_focus_yellow_on_screen_and_the_foreground_on_the_publication_theme(page):
    from ui import theme
    from widgets.plot_card import plot_tokens

    ctx = page
    line = _artist(ctx, "focus:A01:6")
    assert _rgb(line.get_color()) == _rgb(theme.Colors.focused_cell)
    _publication(ctx)
    line = _artist(ctx, "focus:A01:6")
    assert _rgb(line.get_color()) == _rgb(plot_tokens("publication")[1]) != _rgb(theme.Colors.focused_cell)
    # the marks stay the yellow, filled inside a dark casing, on both themes
    for gid in ("focus-start", "focus-end"):
        mark = _artist(ctx, gid)
        assert (_rgb(mark.get_color()), _rgb(mark.get_markeredgecolor())) == (
            _rgb(theme.Colors.focused_cell), _rgb(theme.CPub.label_group))


def test_a_capture_that_flips_the_theme_without_a_redraw_repaints_the_focus_line(page):
    """``PlotCard.setPlotTheme`` repaints paired artists in place; the capture path suppresses the redraw."""
    from widgets.plot_card import plot_tokens, repaint_theme_pairs

    ctx = page
    line = _artist(ctx, "focus:A01:6")
    for ax in _fig(ctx).axes:
        repaint_theme_pairs(ax, "publication")
    assert _rgb(line.get_color()) == _rgb(plot_tokens("publication")[1])


def test_the_warning_line_is_amber_on_screen_and_a_plain_warning_in_the_foreground_on_the_publication_theme(page):
    from ui import theme

    ctx = page
    screen = _caption(ctx)
    assert screen.get_text().startswith("1 of 3 selected wells are not drawn")
    assert _rgb(screen.get_color()) == _rgb(theme.Colors.warn)
    _publication(ctx)
    pub = _caption(ctx)
    assert pub.get_text().startswith("Warning: 1 of 3")
    assert _rgb(pub.get_color()) == _rgb(theme.CPub.text)
    assert not _caption(ctx, 1).get_text().startswith("Warning")             # only the first line is the warning


def test_group_names_at_line_ends_take_the_foreground_on_the_publication_theme(page):
    """Divisions names each group at the end of its thick line, in the group's colour on screen."""
    from review.features.tracking import controller
    from ui import theme

    ctx = page
    controller.set_view(ctx, "divisions")
    names = [t for ax in _fig(ctx).axes for t in ax.texts if (t.get_gid() or "").startswith("end:")]
    assert names
    colours = {n.get_gid()[4:]: _rgb(n.get_color()) for n in names}
    assert all(c != _rgb(theme.CPub.text) for c in colours.values())
    _publication(ctx)
    names = [t for ax in _fig(ctx).axes for t in ax.texts if (t.get_gid() or "").startswith("end:")]
    assert [_rgb(n.get_color()) for n in names] == [_rgb(theme.CPub.text)] * len(names)


def test_group_names_under_the_columns_take_the_foreground_on_the_publication_theme(page):
    from review.features.tracking import controller
    from ui import theme

    ctx = page
    controller.set_view(ctx, "divisions")
    _publication(ctx)
    named = [ax for ax in _fig(ctx).axes if getattr(ax, "_aw_column_names", False)]
    assert len(named) == 2                                             # the cycle and fraction panels
    labels = [t for ax in named for t in ax.get_xticklabels() if t.get_text()]
    assert labels
    assert {_rgb(t.get_color()) for t in labels} == {_rgb(theme.CPub.text)}
    steps = [t for ax in _fig(ctx).axes if ax not in named for t in ax.get_xticklabels() if t.get_text()]
    assert steps and {_rgb(t.get_color()) for t in steps} == {_rgb(theme.CPub.text_muted)}   # the time axis is no name


def test_the_lineage_rails_follow_the_theme_like_the_traces_line(page):
    from review.features.tracking import controller
    from ui import theme

    ctx = page
    controller.set_view(ctx, "lineage")
    rails = _artist(ctx, "focus:A01:6")
    assert _rgb(rails.get_edgecolor()[0]) == _rgb(theme.Colors.focused_cell)
    _publication(ctx)
    assert _rgb(_artist(ctx, "focus:A01:6").get_edgecolor()[0]) == _rgb(theme.CPub.text)


# ── the style pass ─────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("view", ["traces", "lineage", "divisions", "motility"])
def test_every_figure_view_ends_a_redraw_with_the_style_pass_once(page, monkeypatch, view):
    from review.core import plot_style
    from review.features.tracking import controller

    ctx = page
    controller.set_view(ctx, view)
    calls = []
    real = plot_style.apply_export_style_to_current
    monkeypatch.setattr(plot_style, "apply_export_style_to_current",
                        lambda c, fig, canvas: (calls.append(view), real(c, fig, canvas))[1])
    controller.tr_redraw(ctx)
    assert calls == [view]


def test_each_view_stamps_itself_on_the_figure_for_the_properties_panel(page):
    from review.features.tracking import controller
    from review.features.tracking.state import VIEWS

    ctx = page
    seen = {}
    for view in VIEWS:
        controller.set_view(ctx, view)
        seen[view] = getattr(_fig(ctx), "_aw_style_view", None)
    assert seen == {view: view for view in VIEWS}


def test_the_properties_grid_toggle_reaches_the_traces_panels(page):
    from review.core.plot_style import figure_prefs
    from review.features.tracking import controller

    ctx = page
    fig = _fig(ctx)

    def visible():
        return [any(line.get_visible() for line in ax.get_xgridlines()) for ax in fig.axes[:1]]

    assert visible() == [True]
    figure_prefs(ctx, fig)["grid_show"] = False
    controller.tr_redraw(ctx)
    assert visible() == [False]
    figure_prefs(ctx, fig)["grid_show"] = True
    controller.tr_redraw(ctx)
    assert visible() == [True]


def test_the_declared_facets_hold_together():
    from review.features.tracking._style_facets import style_facets

    assert style_facets()["_tr_fig"].problems() == []
