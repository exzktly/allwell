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


def _card(ctx):
    return ctx.widgets.get("_tr_card")


def _publication(ctx):
    from review.features.tracking import controller

    ctx.widgets.get("_tr_card").setPlotTheme("publication")
    controller.tr_redraw(ctx)


# ── the theme, as drawn ────────────────────────────────────────────────────────────────────────────────────


def _screen_ink():
    from widgets.plot_card import plot_tokens

    return _rgb(plot_tokens("screen")[2])


def _screen_fg():
    from widgets.plot_card import plot_tokens

    return _rgb(plot_tokens("screen")[1])


def _fg():
    from ui import theme

    return _rgb(theme.CPub.text)


def _pub_muted():
    from ui import theme

    return _rgb(theme.CPub.text_muted)


def test_the_focused_track_is_the_focus_yellow_on_screen_and_the_foreground_on_the_publication_theme(page):
    from ui import theme

    ctx = page
    assert _rgb(_artist(ctx, "focus:A01:6").get_color()) == _rgb(theme.Colors.focused_cell)
    _publication(ctx)
    assert _rgb(_artist(ctx, "focus:A01:6").get_color()) == _fg()
    # the marks stay the yellow, filled inside a dark casing, on both themes
    for gid in ("focus-start", "focus-end"):
        mark = _artist(ctx, gid)
        assert (_rgb(mark.get_color()), _rgb(mark.get_markeredgecolor())) == (
            _rgb(theme.Colors.focused_cell), _rgb(theme.CPub.label_group))


def test_a_capture_gives_the_focus_line_the_publication_colour_and_puts_the_screen_one_back(page):
    from ui import theme

    ctx = page
    with _card(ctx)._publication_capture():
        assert _rgb(_artist(ctx, "focus:A01:6").get_color()) == _fg()
    assert _rgb(_artist(ctx, "focus:A01:6").get_color()) == _rgb(theme.Colors.focused_cell)


def test_a_capture_turns_the_warning_into_a_plain_foreground_warning_and_puts_the_amber_back(page):
    """The real ``_publication_capture``, which flips the theme with the redraw suppressed."""
    from ui import theme

    ctx = page
    screen_lines = _caption(ctx).get_text().count("\n")
    assert _caption(ctx).get_text().startswith("1 of 3 selected wells are not drawn")
    assert _rgb(_caption(ctx).get_color()) == _rgb(theme.Colors.warn)
    with _card(ctx)._publication_capture():
        caption = _caption(ctx)
        assert caption.get_text().startswith("Warning: 1 of 3 selected wells are not drawn")
        assert _rgb(caption.get_color()) == _fg()
        assert caption.get_text().count("\n") == screen_lines                        # one line count on both themes
    assert _caption(ctx).get_text().startswith("1 of 3 selected wells")
    assert _rgb(_caption(ctx).get_color()) == _rgb(theme.Colors.warn)


def test_the_warning_line_follows_a_theme_change_with_a_redraw_too(page):
    from ui import theme

    ctx = page
    _publication(ctx)
    assert _caption(ctx).get_text().startswith("Warning: 1 of 3")
    assert _rgb(_caption(ctx).get_color()) == _fg()
    assert not _caption(ctx, 1).get_text().startswith("Warning")             # only the first line is the warning
    _card(ctx).setPlotTheme("screen")
    assert _rgb(_caption(ctx).get_color()) == _rgb(theme.Colors.warn)


def _group_colours(ctx) -> dict:
    from review.features.tracking import collect

    return {g.name: g.colour for g in collect.selection_groups(ctx)}


def _ends(ctx, prefix):
    return {t.get_gid()[len(prefix):]: t for ax in _fig(ctx).axes for t in ax.texts
            if (t.get_gid() or "").startswith(prefix)}


def test_divisions_names_each_group_at_its_line_end_in_its_colour_on_screen_and_the_foreground_on_publication(page):
    from review.features.tracking import controller

    ctx = page
    controller.set_view(ctx, "divisions")
    colours = _group_colours(ctx)
    names = _ends(ctx, "end:")
    assert names and set(names) <= set(colours)
    assert {n: _rgb(t.get_color()) for n, t in names.items()} == {n: _rgb(colours[n]) for n in names}
    with _card(ctx)._publication_capture():                                      # a capture, no redraw
        assert {_rgb(t.get_color()) for t in _ends(ctx, "end:").values()} == {_fg()}
    assert {n: _rgb(t.get_color()) for n, t in _ends(ctx, "end:").items()} == {n: _rgb(colours[n]) for n in names}
    _publication(ctx)                                                            # a redraw on publication
    assert {_rgb(t.get_color()) for t in _ends(ctx, "end:").values()} == {_fg()}


def test_motility_names_each_group_at_its_curve_end_in_its_colour_on_screen_and_the_foreground_on_publication(page):
    from review.features.tracking import controller

    ctx = page
    controller.set_view(ctx, "motility")
    colours = _group_colours(ctx)
    names = _ends(ctx, "end:msd:")
    assert names
    assert {n: _rgb(t.get_color()) for n, t in names.items()} == {n: _rgb(colours[n]) for n in names}
    with _card(ctx)._publication_capture():
        assert {_rgb(t.get_color()) for t in names.values()} == {_fg()}
    assert {n: _rgb(t.get_color()) for n, t in names.items()} == {n: _rgb(colours[n]) for n in names}


def _named_axes(ctx):
    from widgets.plot_card import THEME_TICKS_ATTR

    return [ax for ax in _fig(ctx).axes if getattr(ax, THEME_TICKS_ATTR, None)]


def _name_colours(axes):
    return {_rgb(t.get_color()) for ax in axes for t in ax.get_xticklabels() if t.get_text()}


@pytest.mark.parametrize("view", ["divisions", "motility"])
def test_group_names_under_the_columns_are_the_foreground_on_publication_and_the_tick_ink_on_screen(page, view):
    from review.features.tracking import controller

    ctx = page
    controller.set_view(ctx, view)
    named = _named_axes(ctx)
    assert len(named) == 2
    assert _name_colours(named) == {_screen_ink()}                                  # screen is not inked
    with _card(ctx)._publication_capture():
        assert _name_colours(named) == {_fg()}
    assert _name_colours(named) == {_screen_ink()}
    _publication(ctx)
    assert _name_colours(_named_axes(ctx)) == {_fg()}


def test_group_names_under_the_columns_survive_a_properties_style_pass_with_no_redraw(page):
    """``prepare_sidebar`` and ``_on_fields_changed`` re-run the style pass and nothing else."""
    from review.core.plot_style import apply_export_style_to_current
    from review.features.tracking import controller

    ctx = page
    controller.set_view(ctx, "divisions")
    _publication(ctx)
    apply_export_style_to_current(ctx, _fig(ctx), ctx.widgets.get("_tr_canvas"))
    assert _name_colours(_named_axes(ctx)) == {_fg()}
    _card(ctx).setPlotTheme("screen")
    apply_export_style_to_current(ctx, _fig(ctx), ctx.widgets.get("_tr_canvas"))
    assert _name_colours(_named_axes(ctx)) == {_screen_ink()}


def test_the_lineage_outline_the_id_label_and_the_legend_swatch_follow_the_theme(page):
    from review.features.tracking import controller
    from ui import theme

    ctx = page
    controller.set_view(ctx, "lineage")

    def ink():
        outline = _rgb(_artist(ctx, "focus:A01:6").get_edgecolor()[0])
        label = _rgb(_artist(ctx, "id:A01:6").get_color())
        swatch = _rgb(_fig(ctx).legends[0].get_lines()[-1].get_color())
        return outline, label, swatch

    yellow = _rgb(theme.Colors.focused_cell)
    assert ink() == (yellow, yellow, yellow)
    with _card(ctx)._publication_capture():
        assert ink() == (_fg(), _fg(), _fg())
    assert ink() == (yellow, yellow, yellow)
    _publication(ctx)
    assert ink() == (_fg(), _fg(), _fg())


def test_the_traces_legend_swatch_is_the_focus_line_s_own_colour_on_both_themes(page):
    ctx = page

    def pair():
        return (_rgb(_artist(ctx, "focus:A01:6").get_color()), _rgb(_fig(ctx).legends[0].get_lines()[-1].get_color()))

    colour, swatch = pair()
    assert swatch == colour
    _publication(ctx)
    colour, swatch = pair()
    assert swatch == colour == _fg()
    _card(ctx).setPlotTheme("screen")
    with _card(ctx)._publication_capture():
        colour, swatch = pair()
        assert swatch == colour == _fg()


@pytest.mark.parametrize("view", ["traces", "lineage"])
def test_the_legend_text_is_the_plot_s_ink_on_screen_and_not_matplotlib_black(page, view):
    from review.features.tracking import controller

    ctx = page
    controller.set_view(ctx, view)
    texts = [t for legend in _fig(ctx).legends for t in legend.get_texts()]
    assert texts
    assert {_rgb(t.get_color()) for t in texts} == {_screen_ink()}
    with _card(ctx)._publication_capture():
        assert {_rgb(t.get_color()) for t in texts} == {_pub_muted()}


@pytest.mark.parametrize("view, want", [("traces", 3), ("lineage", 3)])
def test_the_legend_s_sample_lines_that_follow_the_theme_are_repainted_in_a_capture(page, view, want):
    """matplotlib's legend copies a handle without its tags, so a swatch drawn in the plot's ink kept the screen ink on
    white paper (Traces' Single track / Well mean / Group mean, Lineage's fate markers)."""
    from review.features.tracking import controller
    from widgets.plot_card import THEME_INK_ATTR

    ctx = page
    controller.set_view(ctx, view)
    lines = [ln for ln in _fig(ctx).legends[0].get_lines() if getattr(ln, THEME_INK_ATTR, None)]
    assert len(lines) >= want
    assert {_rgb(ln.get_color()) for ln in lines} <= {_rgb(c) for c in (_screen_fg(), _screen_ink())}
    with _card(ctx)._publication_capture():
        assert {_rgb(ln.get_color()) for ln in lines} <= {_fg(), _pub_muted()}
        assert not {_rgb(ln.get_color()) for ln in lines} & {_screen_fg(), _screen_ink()}
    assert {_rgb(ln.get_color()) for ln in lines} <= {_screen_fg(), _screen_ink()}


def test_the_band_swatch_of_the_legend_is_repainted_in_a_capture(page):
    """The "± SD of wells" patch, in the legend when the groups share one panel and one of them has replicate wells (the
    fixture's groups hold one well each, so the legend is built for a group of two)."""
    from matplotlib.patches import Patch

    from review.features.tracking import renderer
    from widgets.plot_card import THEME_INK_ATTR

    ctx = page
    fig = _fig(ctx)
    renderer._legend(fig, tracks=False, wells=False, band=True, focused=False, together=[("G", "#336699", 2)], top=0.9)
    patches = [p for p in fig.legends[-1].get_patches() if isinstance(p, Patch) and getattr(p, THEME_INK_ATTR, None)]
    assert len(patches) == 1
    assert _rgb(patches[0].get_facecolor()[:3]) == _screen_ink()
    with _card(ctx)._publication_capture():
        assert _rgb(patches[0].get_facecolor()[:3]) == _pub_muted()
    assert _rgb(patches[0].get_facecolor()[:3]) == _screen_ink()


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


def _widths(ctx) -> dict:
    out = {}
    for line in _fig(ctx).axes[0].lines:
        out.setdefault((line.get_gid() or "").split(":")[0], set()).add(round(line.get_linewidth(), 6))
    return out


def test_the_line_hierarchy_is_designs_at_the_default_and_scales_with_line_width(page):
    """DESIGN §3.1: 0.6 / 1.0 / 2.6 pt for a track, a well's mean and a group's mean, 2.2 pt for the focus over a 3.8 pt
    casing. Line width scales the first three and leaves the focus and its casing fixed."""
    from review.core.plot_style import figure_prefs
    from review.features.tracking import controller

    ctx = page
    controller.tr_redraw(ctx)
    keys = ("track", "well", "group", "focus", "focus-casing")
    got = _widths(ctx)
    assert {k: got[k] for k in keys} == {"track": {0.6}, "well": {1.0}, "group": {2.6}, "focus": {2.2},
                                         "focus-casing": {3.8}}
    figure_prefs(ctx, _fig(ctx))["line_width"] = 3.6                                   # twice the default
    controller.tr_redraw(ctx)
    got = _widths(ctx)
    assert {k: got[k] for k in keys} == {"track": {1.2}, "well": {2.0}, "group": {5.2}, "focus": {2.2},
                                         "focus-casing": {3.8}}


def test_the_divisions_and_motility_curves_keep_their_hierarchy_under_line_width(page):
    from review.core.plot_style import figure_prefs
    from review.features.tracking import controller

    ctx = page
    for view, well_gid, group_gid in (("divisions", "well:steps", "group:steps"), ("motility", "well:msd", "group:msd")):
        controller.set_view(ctx, view)
        for width, (well, group) in ((1.8, (1.0, 2.6)), (3.6, (2.0, 5.2))):
            figure_prefs(ctx, _fig(ctx))["line_width"] = width
            controller.tr_redraw(ctx)
            lines = [ln for ax in _fig(ctx).axes for ln in ax.lines]
            assert {round(ln.get_linewidth(), 6) for ln in lines if (ln.get_gid() or "").startswith(well_gid)} == {well}
            assert {round(ln.get_linewidth(), 6) for ln in lines if (ln.get_gid() or "").startswith(group_gid)} == {group}


def test_the_motility_focus_point_keeps_its_dark_edge_through_the_style_pass(page):
    from review.features.tracking import controller
    from ui import theme

    ctx = page
    controller.set_view(ctx, "motility")
    points = [ln for ax in _fig(ctx).axes for ln in ax.lines
              if (ln.get_gid() or "").startswith("focus:") and ln.get_gid().count(":") == 3]
    assert points
    assert {(_rgb(p.get_markerfacecolor()), _rgb(p.get_markeredgecolor())) for p in points} == {
        (_rgb(theme.Colors.focused_cell), _rgb(theme.CPub.label_group))}


def test_the_motility_height_counts_the_warning_lead_so_both_themes_have_one_height():
    from matplotlib.figure import Figure

    from review.features.tracking import renderer
    from ui import theme

    fig = Figure(figsize=(8.0, 6.0), facecolor=theme.Colors.plot_bg)
    chars = max(20, int(fig.get_figwidth() * 72 * 0.94 / (0.6 * theme.PlotType.caption)))
    caption = (" ".join(["abcdefgh"] * 40)[:chars - 3].rstrip(),)
    assert len(caption[0]) <= chars
    plain = renderer.motility_height(fig, caption, 1, False)
    warned = renderer.motility_height(fig, caption, 1, True)
    assert warned - plain == pytest.approx(renderer.CAPTION_LINE_IN)              # the lead takes a second line


def test_the_declared_facets_hold_together():
    from review.features.tracking._style_facets import style_facets

    assert style_facets()["_tr_fig"].problems() == []
