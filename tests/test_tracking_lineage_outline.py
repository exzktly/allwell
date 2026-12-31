"""The outline round the focused branch of the Lineage view, measured in the pixels of the drawn figure.

The lineage is made by hand so that its branches differ: a root of 4 frames that divides, a daughter of 4 frames that
divides again, a daughter of 8 frames, a leaf of 4 and a leaf of **one** frame. ``long`` stretches the frames so that
half a step is narrower than an end mark. Every distance below is in points, from the drawn pixels.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import to_rgb
from matplotlib.figure import Figure

from review.features.tracking import _focus_outline, lineage_compute, renderer
from ui import theme
from widgets.plot_card import plot_tokens, repaint_theme_pairs_on_figure

#: track, parent, first frame, last frame, generation
FAMILY = ((1, -1, 0, 3, 0), (2, 1, 4, 7, 1), (3, 1, 4, 11, 1), (4, 2, 8, 11, 2), (5, 2, 8, 8, 2))


@pytest.fixture(autouse=True)
def _the_figures_rc_the_app_pins():
    import matplotlib

    from startup import mpl_rc

    # the screen theme: the renderer reads it off the figure's ground, which a plot card sets and a bare figure does not
    with matplotlib.rc_context({**mpl_rc.APP_RC, "figure.facecolor": plot_tokens("screen")[0]}):
        yield


def _layout(families=1, long=1, fate="present_at_end"):
    out = []
    for k in range(families):
        rows = [{"track_id": t + 5 * k, "parent_track_id": p + 5 * k if p > 0 else -1, "root_track_id": 1 + 5 * k,
                 "first_index": a * long, "last_index": (b + 1) * long - 1, "generation": g, "fate": fate}
                for t, p, a, b, g in FAMILY]
        out.append(lineage_compute.layout_lineage(pd.DataFrame(rows), 1 + 5 * k, lambda i: i * 0.5))
    return out


def _draw(focus, *, field=False, height=6.4, width=9.0, dpi=100, families=1, long=1, fate="present_at_end", painted=True):
    layouts = _layout(families, long, fate)
    layout = lineage_compute.stack_layouts(layouts) if field else layouts[0]
    values = {}
    for track, (x0, x1, _y) in layout.branches.items():
        x = np.arange(x0, x1 + 0.25, 0.5)
        values[track] = (x, np.full(len(x), 20.0))
    fig = Figure(figsize=(width, height), dpi=dpi)
    FigureCanvasAgg(fig)
    renderer.draw_lineage(fig, layout, well="A01", values=values, timepoints={}, colour=(0.0, 100.0), focus=focus,
                          labels=renderer.LineageLabels("Lineage", "Time (h)", "GFP", ("a caption",)),
                          height_in=height, roots=frozenset(range(1, 5 * families, 5)) if field else None)
    if painted:
        fig.canvas.draw()
    return fig, layout


def _pixels(fig) -> np.ndarray:
    fig.canvas.draw()
    return np.asarray(fig.canvas.buffer_rgba())[::-1, :, :3].astype(float) / 255     # row 0 at the bottom


def _inked(image) -> np.ndarray:
    return np.abs(image - to_rgb(theme.Colors.focused_cell)).max(axis=2) < 0.12


def _strip_box(fig, layout, track):
    """Left, right and middle of the strip of *track*, in pixels."""
    x0, x1, y = layout.branches[track]
    (left, mid), (right, _) = fig.axes[0].transData.transform([(x0 - layout.step / 2, y), (x1 + layout.step / 2, y)])
    return left, right, mid


def _clear(inked, column, row, step, axis) -> float:
    """How far from ``(column, row)``, going *step*, the outline's color begins: pixels to the near edge of the first
    pixel of it, pixel *n* covering *n* to *n* + 1."""
    start = column if axis == "x" else row
    for n in range(200):
        at = int(np.floor(start)) + n * step
        if inked[int(np.floor(row)), at] if axis == "x" else inked[at, int(np.floor(column))]:
            return at - start if step > 0 else start - (at + 1)
    raise AssertionError(f"no outline going {axis} {step:+d} from {column:.0f}, {row:.0f}")


def _sides(fig, layout, track) -> dict:
    """The outline's distance outside the strip on each side, in points; top and bottom at five places each."""
    inked = _inked(_pixels(fig))
    left, right, mid = _strip_box(fig, layout, track)
    half = (renderer.FIELD_STRIP_PT if len(layout.branches) > 5 else renderer.STRIP_PT) / 2
    pt = 72 / fig.dpi
    along = np.linspace(left + 1, right - 1, 5)
    return {"left": [_clear(inked, left, mid, -1, "x") * pt], "right": [_clear(inked, right, mid, 1, "x") * pt],
            "top": [_clear(inked, c, mid, 1, "y") * pt - half for c in along],
            "bottom": [_clear(inked, c, mid, -1, "y") * pt - half for c in along]}


#: From the strip to the first pixel of the line: the gap and the part of the casing that shows inside the line.
INSIDE_PT = _focus_outline.GAP_PT + _focus_outline.CASING_PT / 2


@pytest.mark.parametrize("field", [False, True], ids=["one-lineage", "all-in-field"])
@pytest.mark.parametrize("height", [6.4, 13.0])
@pytest.mark.parametrize("track", [1, 2, 3, 5], ids=["root", "parent", "leaf", "one-frame"])
def test_the_outline_surrounds_the_strip_a_few_points_out_at_any_height(field, height, track):
    fig, layout = _draw(track, field=field, height=height, families=2 if field else 1)
    for side, found in _sides(fig, layout, track).items():
        assert found == [pytest.approx(INSIDE_PT, abs=1.1)] * len(found), side


@pytest.mark.parametrize("dpi", [72, 200])
def test_the_outline_keeps_its_distance_after_a_resize_and_at_another_resolution(dpi):
    fig, layout = _draw(2)
    fig.set_size_inches(3.9, 5.0)       # a phone's figure
    fig.set_dpi(dpi)
    for side, found in _sides(fig, layout, 2).items():
        assert found == [pytest.approx(INSIDE_PT, abs=1.1)] * len(found), side


@pytest.mark.parametrize("field", [False, True], ids=["one-lineage", "all-in-field"])
def test_a_leaf_s_end_mark_is_inside_the_outline_where_the_frames_are_many(field):
    """60 frames a branch: half a step is about 1 pt, and the end mark (smaller in *All in field*) reaches further past
    the last frame."""
    fig, layout = _draw(3, long=15, width=6.0, field=field, families=2 if field else 1)
    x0, x1, y = layout.branches[3]
    end = fig.axes[0].transData.transform((x1, y))[0]
    _left, right, mid = _strip_box(fig, layout, 3)
    mark_half = ((renderer.FIELD_MARK_PT if field else renderer.MARK_PT) + renderer.MARK_EDGE_PT) / 2
    assert (right - end) * 72 / fig.dpi < mark_half / 2                       # the case the rule is for
    from_end = _clear(_inked(_pixels(fig)), end, mid, 1, "x") * 72 / fig.dpi
    assert from_end == pytest.approx(mark_half + INSIDE_PT, abs=1.1)


@pytest.mark.parametrize(("track", "fate"), [(1, "present_at_end"), (3, "")], ids=["not-a-leaf", "no-mark"])
def test_a_branch_with_no_end_mark_gets_no_room_for_one(track, fate):
    fig, layout = _draw(track, long=15, width=6.0, fate=fate)
    _left, right, mid = _strip_box(fig, layout, track)
    assert _clear(_inked(_pixels(fig)), right, mid, 1, "x") * 72 / fig.dpi == pytest.approx(INSIDE_PT, abs=1.1)


@pytest.mark.parametrize("track", [2, 3, 7])
def test_no_strip_and_no_end_mark_is_covered_on_a_crowded_figure(track):
    """9 lineages, 27 rows, in the height of a short figure: rows closer than the outline is high."""
    plain, layout = _draw(None, field=True, families=9, height=5.0)
    focused, _ = _draw(track, field=True, families=9, height=5.0)
    before, after = _pixels(plain), _pixels(focused)
    to_pixels = plain.axes[0].transData
    for other, (x0, x1, y) in layout.branches.items():
        for x in np.arange(x0, x1 + 0.25, 0.5):        # the cells' middles: a seam between two cells is see-through
            column, row = (int(round(v)) for v in to_pixels.transform((x, y)))
            assert np.array_equal(before[row - 1:row + 2, column - 1:column + 2],
                                  after[row - 1:row + 2, column - 1:column + 2]), (other, x)


@pytest.mark.parametrize("track", [2, 5])
def test_the_name_stands_above_the_branch_and_clear_of_the_outline(track):
    fig, layout = _draw(track)
    name = next(t for t in fig.axes[0].texts if t.get_gid() == f"id:A01:{track}")
    box = name.get_window_extent(fig.canvas.get_renderer())
    middle = _strip_box(fig, layout, track)[2]
    outer = middle + _focus_outline.reach(renderer.STRIP_PT, renderer.FOCUS_PT) * fig.dpi / 72
    assert outer + 0.5 < box.y0 < outer + 0.04 * fig.dpi
    other = next(t for t in fig.axes[0].texts if t.get_gid() == "id:A01:3")     # an unfocused name has not moved
    assert other.xyann == (0, 7)


def test_the_focused_root_s_name_in_all_in_field_stands_left_of_the_outline():
    fig, layout = _draw(1, field=True, families=2)
    names = {t.get_gid(): t for t in fig.axes[0].texts if t.get_gid()}
    box = names["id:A01:1"].get_window_extent(fig.canvas.get_renderer())
    left = _strip_box(fig, layout, 1)[0]
    casing_outer = (_focus_outline.GAP_PT + renderer.FOCUS_PT + _focus_outline.CASING_PT) * fig.dpi / 72
    assert left - casing_outer - 0.04 * fig.dpi < box.x1 < left - casing_outer - 0.5
    assert names["id:A01:6"].xyann == (-4, 0)


def test_the_outline_is_one_closed_line_over_its_dark_casing():
    fig, _layout_ = _draw(2)
    drawn = {c.get_gid(): c for c in fig.axes[0].collections if (c.get_gid() or "").startswith("focus")}
    assert sorted(drawn) == ["focus-casing", "focus:A01:2"]
    casing, line = drawn["focus-casing"], drawn["focus:A01:2"]
    assert (float(casing.get_linewidths()[0]), float(line.get_linewidths()[0])) == pytest.approx((3.8, 2.2))
    assert np.allclose(casing.get_edgecolor()[0][:3], to_rgb(theme.CPub.label_group))
    assert line.get_facecolor().size == 0 and casing.zorder < line.zorder
    over = [*(c for c in fig.axes[0].collections if (c.get_gid() or "").startswith("branch:")),
            *(ln for ln in fig.axes[0].lines if (ln.get_gid() or "").startswith("end:"))]
    assert over and line.zorder < min(a.zorder for a in over)                            # no neighbor is ever hidden
    (path,) = line.get_paths()
    assert len(path.vertices) == 5 and path.codes[-1] == path.CLOSEPOLY


def test_the_legend_s_swatch_is_a_hollow_box_wider_than_high_that_follows_the_theme():
    fig, _layout_ = _draw(2)
    handle = fig.legends[0].get_lines()[-1]
    assert [t.get_text() for t in fig.legends[0].get_texts()][-1] == "Focused track"

    def look():
        image = _pixels(fig)
        points = handle.get_transform().transform(np.column_stack(handle.get_data()))
        (x0, y0), (x1, y1) = points.min(axis=0), points.max(axis=0)
        assert (x1 - x0) > 1.8 * (y1 - y0) and (y1 - y0) * 72 / fig.dpi > 3 * renderer.FOCUS_PT / 2
        middle = image[int((y0 + y1) / 2), int((x0 + x1) / 2)]
        edges = [image[int(y0), int((x0 + x1) / 2)], image[int(y1), int((x0 + x1) / 2)],
                 image[int((y0 + y1) / 2), int(x0)], image[int((y0 + y1) / 2), int(x1)]]
        return middle, edges

    middle, edges = look()
    assert np.abs(middle - to_rgb(fig.get_facecolor())).max() < 0.02                       # hollow
    assert all(np.abs(e - to_rgb(theme.Colors.focused_cell)).max() < 0.25 for e in edges), edges
    repaint_theme_pairs_on_figure(fig, "publication")                                      # what a capture does
    _middle, edges = look()
    assert all(np.abs(e - to_rgb(plot_tokens("publication")[1])).max() < 0.35 for e in edges), edges


def test_the_page_s_own_figure_after_its_style_pass_has_the_outline_round_the_focused_branch(qtbot, tmp_path):
    from review.data import track_store
    from review.features.tracking import controller
    from tests.test_tracking_lineage import _lineage_page

    track_store.clear_memo()
    ctx, _st = _lineage_page(qtbot, tmp_path)
    controller.set_focus(ctx, "A01", 6)
    fig = ctx.widgets.get("_tr_fig")
    fig.canvas.draw()
    ax = fig.axes[0]
    drawn = {c.get_gid(): c for c in ax.collections}
    ends = ax.transData.transform(np.concatenate(drawn["branch:A01:6"].get_segments()))
    (path,) = drawn["focus:A01:6"].get_paths()
    around = ax.transData.transform(path.vertices)
    pt = fig.dpi / 72
    side = (_focus_outline.GAP_PT + (renderer.FOCUS_PT + _focus_outline.CASING_PT) / 2) * pt
    high = renderer.STRIP_PT / 2 * pt + side
    assert around[:, 0].min() == pytest.approx(ends[:, 0].min() - side, abs=0.01)
    assert around[:, 0].max() == pytest.approx(ends[:, 0].max() + side, abs=0.01)
    assert around[:, 1].min() == pytest.approx(ends[0, 1] - high, abs=0.01)
    assert around[:, 1].max() == pytest.approx(ends[0, 1] + high, abs=0.01)
    assert float(drawn["focus:A01:6"].get_linewidths()[0]) == pytest.approx(2.2)        # the style pass left it
    track_store.clear_memo()


def _assert_closed_inside_the_axes(fig, layout, track, field):
    """All four sides of the outline are drawn where they belong, and no part of its casing is past the axes."""
    found = _sides(fig, layout, track)
    x1 = layout.branches[track][1]
    right = _strip_box(fig, layout, track)[1]
    past = 0.0                                       # how far a leaf's end mark reaches past the strip, in points
    if track in layout.leaf_order:
        mark = (renderer.FIELD_MARK_PT if field else renderer.MARK_PT) + renderer.MARK_EDGE_PT
        end = fig.axes[0].transData.transform((x1, 0))[0]
        past = max(0.0, (end - right) * 72 / fig.dpi + mark / 2)
    for side, got in found.items():
        want = INSIDE_PT + (past if side == "right" else 0.0)
        assert got == [pytest.approx(want, abs=1.1)] * len(got), side
    casing = next(c for c in fig.axes[0].collections if c.get_gid() == "focus-casing")
    around = fig.axes[0].transData.transform(casing.get_paths()[0].vertices)
    half = casing.get_linewidths()[0] / 2 * fig.dpi / 72
    inside = fig.axes[0].get_window_extent()
    assert around[:, 0].min() - half >= inside.x0 and around[:, 0].max() + half <= inside.x1


@pytest.mark.parametrize("field", [False, True], ids=["one-lineage", "all-in-field"])
@pytest.mark.parametrize("width", [3.9, 3.4])
@pytest.mark.parametrize("track", [3, 1], ids=["end-leaf", "root"])
def test_the_outline_stays_closed_on_a_narrow_figure_of_a_long_time_lapse(field, width, track):
    fig, layout = _draw(track, field=field, width=width, long=15, families=2 if field else 1)
    _assert_closed_inside_the_axes(fig, layout, track, field)


@pytest.mark.parametrize("field", [False, True], ids=["one-lineage", "all-in-field"])
@pytest.mark.parametrize("track", [3, 1], ids=["end-leaf", "root"])
def test_the_outline_stays_closed_when_a_wide_figure_is_made_narrow_without_a_redraw(field, track):
    fig, layout = _draw(track, field=field, width=9.0, long=15, families=2 if field else 1)
    wide = fig.axes[0].get_xlim()
    fig.set_size_inches(3.9, 6.4)
    _assert_closed_inside_the_axes(fig, layout, track, field)
    fig.set_size_inches(9.0, 6.4)
    fig.canvas.draw()
    assert fig.axes[0].get_xlim() == pytest.approx(wide)                   # and widened again, the axis is as it was


def test_the_room_is_there_whether_or_not_a_track_is_focused_and_a_wide_figure_keeps_its_axis():
    narrow = [_draw(focus, width=3.9, long=15)[0].axes[0].get_xlim() for focus in (None, 3, 1)]
    assert narrow[1] == pytest.approx(narrow[0]) and narrow[2] == pytest.approx(narrow[0])
    fig, layout = _draw(3, width=9.0, long=15)
    first = min(b[0] for b in layout.branches.values()) - layout.step / 2
    last = max(b[1] for b in layout.branches.values()) + layout.step / 2
    pad = max((last - first) * 0.03, 0.5 * layout.step)
    assert fig.axes[0].get_xlim() == pytest.approx((first - pad, last + pad))


@pytest.mark.parametrize("painted", [False, True], ids=["before-the-first-paint", "after-a-paint"])
def test_limits_set_by_someone_else_are_left_alone(painted):
    fig, _layout_ = _draw(3, width=3.9, long=15, painted=painted)          # the style pass types them before a paint
    fig.axes[0].set_xlim(2.0, 9.0)                                         # what a typed limit does
    fig.canvas.draw()
    assert fig.axes[0].get_xlim() == (2.0, 9.0)


@pytest.mark.parametrize("field", [False, True], ids=["one-lineage", "all-in-field"])
def test_a_figure_with_no_end_marks_keeps_room_for_the_outline_and_none_for_a_mark(field):
    families = 2 if field else 1
    fig, layout = _draw(3, width=3.4, long=15, field=field, families=families, fate="")
    casing = next(c for c in fig.axes[0].collections if c.get_gid() == "focus-casing")
    edge = fig.axes[0].transData.transform(casing.get_paths()[0].vertices)[:, 0].max()
    assert edge + casing.get_linewidths()[0] / 2 * fig.dpi / 72 <= fig.axes[0].get_window_extent().x1
    marked = _draw(3, width=3.4, long=15, field=field, families=families)[0].axes[0].get_xlim()[1]
    assert fig.axes[0].get_xlim()[1] < marked - 0.5


def test_the_automatic_limits_of_another_width_are_fitted_again():
    """The toolbar's Home puts back the limits of the width the figure had when it was first drawn."""
    fig, _layout_ = _draw(3, width=9.0, long=15)
    ax = fig.axes[0]
    wide = ax.get_xlim()
    fig.set_size_inches(3.9, 6.4)
    fig.canvas.draw()
    narrow = ax.get_xlim()
    assert narrow != wide, "the fixture's widths need no different room"
    ax.set_xlim(*wide)
    fig.canvas.draw()
    assert ax.get_xlim() == narrow
