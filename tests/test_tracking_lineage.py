"""Row J5: the Lineage view. Where its branches go, which lineage it shows, what colours it, what it says, and what the
page draws.

Pure tests run on ``collect.collect_wells``' own output for J13's tracked dataset (``A01``, field ``001``, no gap): its
second lineage, root 2, is five tracks, 2 -> (6, 7) and 6 -> (8, 9), with the leaves 8, 9 and 7 in that order; roots 1,
3, 4 and 5 are single tracks. ``gfp_mean_intensity`` of a cell is ``base + 10 * index + n`` (the fixture's script), so
track 6 (timepoint indices 4 to 7) reads 143, 153, 163, 173. The page tests build through
``tests/_minimal_shell.py::build_page`` and read back the figure: the artists' ``gid``, their data and the label text.

The test that a focused track's outline is drawn in the Lineage view (the artist ``focus:A01:6``) lands with the row that
finishes J10, beside the click that reaches it.
"""

from __future__ import annotations

import numpy as np
import pytest

from tests.test_tracking_traces import _collected, _page, _show

pytest.importorskip("tifffile")

CAPTION = ("Lineage 2 in A01 · field 001: 5 tracks over 3 generations, 2 divisions. "
           "Ends: 3 present at end, 0 lost, 0 left the field.")


@pytest.fixture(autouse=True)
def _the_figures_rc_the_app_pins():
    """Figures drawn against the rc values the app pins (``startup.mpl_rc``): a machine whose site ``matplotlibrc`` says
    ``figure.dpi: 200`` (this container's does) halves every figure's inches, and a figure under ``NARROW_IN`` is laid out
    as a phone's."""
    import matplotlib

    from startup import mpl_rc

    with matplotlib.rc_context(mpl_rc.APP_RC):
        yield


@pytest.fixture(autouse=False)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


def _hours(wd):
    return lambda i: float(wd.hours[i])


def _layout(wd, root=2):
    from review.features.tracking import lineage_compute

    return lineage_compute.layout_lineage(wd.table, root, _hours(wd))


def _lineage_page(qtbot, tmp_path, *wells, **kw):
    ctx = _page(qtbot, tmp_path, wells=wells or ("A01",))
    st = _show(qtbot, ctx, *(wells or ("A01",)), min_steps=0, view="lineage", **kw)
    from review.features.tracking import controller

    controller.tr_redraw(ctx)
    return ctx, st


def _fig(ctx):
    return ctx.widgets.get("_tr_fig")


def _branches(ctx) -> dict:
    return {c.get_gid(): c for ax in _fig(ctx).axes for c in ax.collections if (c.get_gid() or "").startswith("branch:")}


def _caption(ctx, k=0) -> str:
    text = next(t for t in _fig(ctx).texts if t.get_gid() == f"caption:{k}")
    return " ".join(text.get_text().split())


# ── layout_lineage ───────────────────────────────────────────────────────────────────────────────────────


def test_leaves_take_consecutive_rows_in_a_depth_first_walk_and_a_fork_sits_between_its_daughters(qtbot, tmp_path,
                                                                                                 clean_memo):
    wd = _collected(_page(qtbot, tmp_path))["A01"]
    layout = _layout(wd)
    assert layout.leaf_order == [8, 9, 7]                  # not track-id order, which is 7, 8, 9
    assert {t: layout.branches[t][2] for t in (8, 9, 6, 7, 2)} == {8: 0.0, 9: 1.0, 6: 0.5, 7: 2.0, 2: 1.25}
    assert layout.branches[6][:2] == (2.0, 3.5)             # timepoint indices 4 and 7 at 0.5 h each
    assert ((1.5, 0.5), (1.5, 2.0)) in layout.connectors     # the fork of track 2 is at its own last x
    assert ((3.5, 0.0), (3.5, 1.0)) in layout.connectors
    assert ((1.5, 0.5), (2.0, 0.5)) in layout.connectors     # and a branch runs from it to the daughter's first x
    assert len(layout.connectors) == 2 + 4                   # two forks, four daughters
    assert (layout.generations, layout.divisions, layout.counted) == (3, 2, 5)
    assert layout.ends == {"present_at_end": 3}


def test_a_single_track_is_a_lineage_of_one_branch(qtbot, tmp_path, clean_memo):
    wd = _collected(_page(qtbot, tmp_path))["A01"]
    layout = _layout(wd, root=1)
    assert (layout.leaf_order, layout.connectors, layout.generations, layout.divisions) == ([1], [], 1, 0)
    assert layout.branches == {1: (0.0, 5.5, 0.0)}


def test_the_branch_values_are_the_cells_values_in_timepoint_order_whatever_the_row_order(qtbot, tmp_path, clean_memo):
    from dataclasses import replace

    from review.features.tracking import lineage_compute

    wd = _collected(_page(qtbot, tmp_path))["A01"]
    shuffled = replace(wd, cells=wd.cells.sample(frac=1.0, random_state=3).reset_index(drop=True))
    values = lineage_compute.branch_values(shuffled.cells, _layout(shuffled))
    assert values[6][0].tolist() == [2.0, 2.5, 3.0, 3.5]
    assert values[6][1].tolist() == [143, 153, 163, 173]
    assert lineage_compute.branch_timepoints(shuffled.cells, _layout(shuffled))[6] == (
        "02h00m", "02h30m", "03h00m", "03h30m")


def test_the_colour_range_is_the_second_to_the_ninety_eighth_percentile_of_what_is_present():
    from review.features.tracking import lineage_compute

    assert lineage_compute.colour_range([np.arange(1.0, 102.0)]) == (3.0, 99.0)
    assert lineage_compute.colour_range([np.array([1.0, np.nan]), np.array([np.nan, 101.0])]) == pytest.approx(
        (1 + 0.02 * 100, 1 + 0.98 * 100))
    assert lineage_compute.colour_range([np.array([np.nan])]) is None
    assert lineage_compute.colour_range([]) is None


def test_a_track_with_no_included_cell_keeps_its_place_and_is_left_out_of_every_count(qtbot, tmp_path, clean_memo):
    from review.features.tracking import lineage_compute

    ctx = _page(qtbot, tmp_path)
    rows = ctx.state.dataset.cache["A01"]
    rows.loc[rows["nucleus_id"] == 5, "Included"] = 0           # track 8: every cell of nucleus 5
    wd = _collected(ctx)["A01"]
    layout = _layout(wd)
    assert layout.leaf_order == [8, 9, 7] and layout.branches[8][2] == 0.0      # the tree is the same
    assert (layout.counted, layout.generations, layout.divisions) == (4, 3, 2)
    assert layout.ends == {"present_at_end": 2}
    entries = lineage_compute.lineage_entries({"A01": wd}, ["A01"])
    assert [(e.root, e.tracks) for e in entries][0] == (2, 4)
    values = lineage_compute.branch_values(wd.cells, layout)
    assert np.isnan(values[8][1]).all() and np.isfinite(values[9][1]).all()


# ── which lineage ────────────────────────────────────────────────────────────────────────────────────────


def test_lineages_are_listed_largest_first_ties_by_well_order_then_root(qtbot, tmp_path, clean_memo):
    from review.features.tracking import lineage_compute

    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"))
    data = _collected(ctx, ("A01", "B01"))
    entries = lineage_compute.lineage_entries(data, ["A01", "B01"])
    assert [lineage_compute.entry_label(e) for e in entries] == [
        "Lineage 2 · A01 · field 001 · 5 tracks", "Lineage 2 · B01 · field 001 · 5 tracks",
        *(f"Lineage {root} · {well} · field 001 · 1 track" for well in ("A01", "B01") for root in (1, 3, 4, 5))]
    assert [e.root for e in entries if e.divides] == [2, 2]
    assert lineage_compute.lineage_entries(data, ["B01", "A01"])[0].well == "B01"


def test_the_subject_is_the_chosen_lineage_else_the_focused_tracks_else_the_largest(qtbot, tmp_path, clean_memo):
    from review.features.tracking import lineage_compute

    data = _collected(_page(qtbot, tmp_path))
    entries = lineage_compute.lineage_entries(data, ["A01"])
    choose = lambda chosen, focus: lineage_compute.choose_entry(entries, chosen, focus, data)   # noqa: E731
    assert [(e.root, of) for e, of in (choose(None, None),)] == [(2, False)]
    entry, of_focus = choose(None, ("A01", 1))
    assert (entry.root, of_focus) == (1, True)
    entry, of_focus = choose(("A01", 3), ("A01", 1))                 # a chosen lineage wins over the focus
    assert (entry.root, of_focus) == (3, False)
    entry, of_focus = choose(("B01", 3), ("A01", 8))                 # a chosen lineage no longer listed: the focus
    assert (entry.root, of_focus) == (2, True)
    assert choose(None, ("A01", 99))[0].root == 2                    # a focus in no listed lineage: the largest


def test_a_dataset_with_no_lineage_has_no_subject():
    from review.features.tracking import lineage_compute

    assert lineage_compute.choose_entry([], None, ("A01", 1), {}) == (None, False)


# ── what it says ─────────────────────────────────────────────────────────────────────────────────────────


def test_the_caption_says_what_the_lineage_holds_how_it_ends_and_what_the_colour_means(qtbot, tmp_path, clean_memo):
    from review.features.tracking import lineage_compute

    layout = _layout(_collected(_page(qtbot, tmp_path))["A01"])
    lines = lineage_compute.lineage_caption(layout, root=2, well="A01", fov="001",
                                              colour_text="Color runs over the 2nd to 98th percentile of this lineage's values.")
    assert lines == [
        CAPTION,
        "A branch is one track; it forks where the cell divided. Lost means the link ends: a missed link, a missed "
        "segmentation, or death, which tracking cannot tell apart.",
        "Color runs over the 2nd to 98th percentile of this lineage's values."]
    assert len(lineage_compute.lineage_caption(layout, root=2, well="A01", fov="001", colour_text=None)) == 2


def test_a_lineage_that_ends_in_every_way_names_each_end_and_a_single_track_is_singular():
    from review.features.tracking import lineage_compute

    layout = lineage_compute.LineageLayout(
        branches={}, connectors=[], leaf_order=[], generations=1, divisions=0, counted=1,
        ends={"present_at_end": 1, "lost": 2, "left_field": 3, "before_gap": 4})
    assert lineage_compute.lineage_caption(layout, root=7, well="B02", fov="", colour_text=None)[0] == (
        "Lineage 7 in B02 · field : 1 track over 1 generation, 0 divisions. "
        "Ends: 1 present at end, 2 lost, 3 left the field, 4 before a gap.")


def test_the_status_line_says_whose_lineage_it_is():
    from review.features.tracking import lineage_compute

    entry = lineage_compute.LineageEntry("A01", 2, 5)
    assert lineage_compute.lineage_status(entry, of_focus=True, place=3, total=26) == (
        "The lineage of the focused track (3 of 26, largest first) · Click a branch to open that track")
    assert lineage_compute.lineage_status(entry, of_focus=False, place=1, total=26) == (
        "Lineage 2 in A01 (1 of 26, largest first) · Click a branch to open that track")


def test_the_figure_is_never_compressed_it_grows_with_the_leaves():
    from review.features.tracking import renderer

    assert renderer.figure_height(3) == renderer.BASE_HEIGHT_IN == 6.4
    assert renderer.figure_height(20) == pytest.approx(2.6 + 0.32 * 20)
    assert renderer.figure_height(40) - renderer.figure_height(20) == pytest.approx(0.32 * 20)


# ── the page ─────────────────────────────────────────────────────────────────────────────────────────────


def test_with_no_focus_the_view_draws_the_largest_lineage_one_artist_per_branch(qtbot, tmp_path, clean_memo):
    ctx, st = _lineage_page(qtbot, tmp_path)
    assert sorted(_branches(ctx)) == [f"branch:A01:{t}" for t in (2, 6, 7, 8, 9)]
    assert _caption(ctx) == CAPTION
    assert _fig(ctx).axes[0].get_title(loc="left") == "Lineage 2 · A01 · field 001"
    assert ctx.widgets.get("_tr_status").text() == "Lineage 2 in A01 (1 of 5, largest first) · Click a branch to open that track"
    assert _fig(ctx).axes[0].get_xlabel() == "Time (h)"
    hit = next(h for h in st.hits if h.key == ("A01", 6))
    assert hit.xy_data.tolist() == [[2.0, 0.5], [2.5, 0.5], [3.0, 0.5], [3.5, 0.5]]
    assert hit.timepoints == ("02h00m", "02h30m", "03h00m", "03h30m")
    assert sorted(h.key[1] for h in st.hits) == [2, 6, 7, 8, 9]


def test_the_last_of_focusing_a_track_and_choosing_a_lineage_decides_what_is_drawn(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _lineage_page(qtbot, tmp_path)
    controller.set_focus(ctx, "A01", 1)
    assert sorted(_branches(ctx)) == ["branch:A01:1"]
    assert ctx.widgets.get("_tr_status").text() == "The lineage of the focused track (2 of 5, largest first) · Click a branch to open that track"
    ctx.widgets.get("_tr_binder").write("lineage", "A01:3")
    assert sorted(_branches(ctx)) == ["branch:A01:3"] and st.lineage == ("A01", 3)
    assert ctx.widgets.get("_tr_status").text() == "Lineage 3 in A01 (3 of 5, largest first) · Click a branch to open that track"
    controller.set_focus(ctx, "A01", 7)                              # focused after the choice: its family, not lineage 3
    assert st.lineage is None and sorted(_branches(ctx)) == [f"branch:A01:{t}" for t in (2, 6, 7, 8, 9)]
    controller.set_focus(ctx, "A01", 1)
    controller.clear_focus(ctx)                                      # letting the track go does not leave its lineage
    assert st.focus is None and sorted(_branches(ctx)) == ["branch:A01:1"]


def test_the_lineage_control_lists_the_lineages_and_shows_the_one_drawn(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, st = _lineage_page(qtbot, tmp_path)
    combo = ctx.widgets.get("_tr_lineage_cb")
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Lineage 2 · A01 · field 001 · 5 tracks", *(f"Lineage {r} · A01 · field 001 · 1 track" for r in (1, 3, 4, 5))]
    assert combo.currentText() == "Lineage 2 · A01 · field 001 · 5 tracks"      # nothing is focused: it names what is drawn
    combo.setCurrentIndex(2)                                 # the user's choice
    assert st.lineage == ("A01", 3) and sorted(_branches(ctx)) == ["branch:A01:3"]
    assert combo.currentText() == "Lineage 3 · A01 · field 001 · 1 track"
    controller.set_focus(ctx, "A01", 1)                      # a focus made elsewhere reaches the list too
    assert combo.currentText() == "Lineage 1 · A01 · field 001 · 1 track"


def test_the_controls_that_choose_a_lineage_are_in_the_row_and_the_others_in_the_band(qtbot, tmp_path, clean_memo):
    from ui.controls import spec as k

    from review.features.tracking import controls

    ctx, _st = _lineage_page(qtbot, tmp_path)
    store = controls.TrackingStore(ctx)

    def shown(row):
        return [s.label_for(store) for s in controls.SPECS
                if s.place.home == k.BAND and (s.place.group == controls.LINEAGE_ROW) is row and s.visible(store)]

    assert shown(False) == ["Channel", "Property", "Color by"]
    assert shown(True) == ["Show", "Lineage"]
    ctx.widgets.get("_tr_binder").write("lineage_show", "field")
    assert shown(True) == ["Show", "Field", "Only lineages that divide"]


def test_colored_branches_run_over_the_lineages_percentiles_with_a_color_bar_that_properties_can_set(qtbot, tmp_path,
                                                                                                   clean_memo):
    ctx, _st = _lineage_page(qtbot, tmp_path)
    wd = _collected(ctx)["A01"]
    lineage_values = wd.cells[wd.cells["track_id"].isin([2, 6, 7, 8, 9])]["value"].to_numpy()
    low, high = np.percentile(lineage_values, [2, 98])
    strips = _branches(ctx)
    six = strips["branch:A01:6"]
    assert six.get_array().tolist() == [143.0, 153.0, 163.0, 173.0]       # each cell's own value, one segment each
    assert [seg.tolist() for seg in six.get_segments()] == [[[x - 0.25, 0.5], [x + 0.25, 0.5]] for x in (2.0, 2.5, 3.0, 3.5)]
    assert (six.norm.vmin, six.norm.vmax) == pytest.approx((low, high))
    assert six.get_linewidths() == [5.0]                              # a branch is 5 pt wide (DESIGN §3.2)
    assert strips["branch:A01:8"].norm is six.norm                    # one scale for the whole lineage
    bars = [ax for ax in _fig(ctx).axes if getattr(ax, "_aw_colorbar", False)]
    assert len(bars) == 1 and bars[0].get_title(loc="right").replace("\n", " ") == "GFP Mean Intensity"
    assert bars[0].get_ylabel() == ""                                 # headed by the measurement, not labelled at its side
    assert _caption(ctx, 2) == "Color runs over the 2nd to 98th percentile of this lineage's values."
    from review.core.plot_style import _apply_colour_limits, colour_mapped

    assert colour_mapped(_fig(ctx)) == [strips["branch:A01:2"]]       # the one the color bar was made from
    _apply_colour_limits(_fig(ctx), {"c_lim_min": "100", "c_lim_max": "200"})     # Properties → Color limits
    assert (six.norm.vmin, six.norm.vmax) == (100.0, 200.0)             # every branch is on that one scale


def test_color_by_none_draws_every_branch_grey_with_no_scale_and_no_color_bar_and_no_sentence(qtbot, tmp_path,
                                                                                              clean_memo):
    ctx, st = _lineage_page(qtbot, tmp_path)
    ctx.widgets.get("_tr_binder").write("colour_by", "none")
    assert st.colour_by == "none"
    strips = _branches(ctx)
    assert sorted(strips) == [f"branch:A01:{t}" for t in (2, 6, 7, 8, 9)]
    assert all(s.get_array() is None for s in strips.values())
    assert not [ax for ax in _fig(ctx).axes if getattr(ax, "_aw_colorbar", False)]
    assert len(_fig(ctx).axes) == 1
    assert not [t for t in _fig(ctx).texts if t.get_gid() == "caption:2"]


def test_a_branch_of_one_cell_is_one_segment_of_one_step(qtbot, tmp_path, clean_memo):
    ctx, _st = _lineage_page(qtbot, tmp_path)
    ctx.widgets.get("_tr_binder").write("lineage", "A01:5")          # root 5 is nucleus 9, present at one timepoint only
    strip = _branches(ctx)["branch:A01:5"]
    assert [seg.tolist() for seg in strip.get_segments()] == [[[1.25, 0.0], [1.75, 0.0]]]
    assert strip.get_array().tolist() == [139.0]


def test_the_leaves_are_marked_by_how_they_end_and_a_gap_is_in_the_legend_only_when_one_is_drawn(qtbot, tmp_path,
                                                                                               clean_memo):
    ctx, _st = _lineage_page(qtbot, tmp_path)
    ends = {ln.get_gid(): ln for ax in _fig(ctx).axes for ln in ax.get_lines() if (ln.get_gid() or "").startswith("end:")}
    assert sorted(ends) == ["end:present_at_end"]
    assert ends["end:present_at_end"].get_marker() == ">"
    assert ends["end:present_at_end"].get_xdata().tolist() == [5.5, 5.5, 5.5]   # tracks 8, 9 and 7 all run to the last timepoint
    labels = [t.get_text() for leg in _fig(ctx).legends for t in leg.get_texts()]
    assert labels == ["Present at end", "Left the field", "Lost"]


def test_the_card_is_pinned_to_the_lineage_s_height_and_let_go_on_leaving_the_view(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller, renderer

    ctx, _st = _lineage_page(qtbot, tmp_path)
    canvas = ctx.widgets.get("_tr_canvas")
    wanted = int(renderer.BASE_HEIGHT_IN * _fig(ctx).dpi)
    assert canvas.minimumHeight() >= wanted
    # The Table never pins the card. (Traces does when its figure is narrower than ``renderer.NARROW_IN``, as the stacked
    # panels of a phone's are, and the figure of this shell is.)
    controller.set_view(ctx, "table")
    assert canvas.minimumHeight() == 0
    controller.set_view(ctx, "lineage")
    assert canvas.minimumHeight() >= wanted
    controller.set_view(ctx, "divisions")                                 # every other view lets the tall card go
    assert canvas.minimumHeight() == 0


def test_choosing_the_channel_collects_again_and_the_color_by_and_lineage_choices_only_redraw(qtbot, tmp_path,
                                                                                            clean_memo, monkeypatch):
    from review.features.tracking import collect

    ctx, st = _lineage_page(qtbot, tmp_path)
    calls = []
    real = collect.collect_wells
    monkeypatch.setattr(collect, "collect_wells", lambda *a, **k: calls.append(a[2]) or real(*a, **k))
    binder = ctx.widgets.get("_tr_binder")
    binder.write("colour_by", "none")
    binder.write("lineage", "A01:3")
    assert calls == []
    binder.write("metric", "Max Intensity")
    qtbot.waitUntil(lambda: st.bridge is None and bool(calls), timeout=10000)
    assert calls == ["gfp_max_intensity"]
    qtbot.waitUntil(lambda: _branches(ctx) and all(
        c.get_array() is None for c in _branches(ctx).values()) and st.data["A01"].column == "gfp_max_intensity",
        timeout=10000)


def test_properties_offers_the_color_limits_for_the_lineage_view_alone():
    from review.features.tracking._style_facets import style_facets

    facets = style_facets()["_tr_fig"]
    assert "colour_limits" in facets.has and "colour_limits" not in facets.lacks
    withheld = {view: sorted(reasons) for view, reasons in facets.views.items()}
    assert "colour_limits" not in withheld["lineage"]
    assert all("colour_limits" in withheld[v] for v in ("traces", "divisions", "motility", "table"))




# ── a hand-built table: structure that the fixture's tree does not have ──────────────────────────────────


def _knotted_table():
    """1 -> (2, 3); 2 -> (4, 5), the daughters starting at indices 6 and 7; 5 -> 6. Track 2 (a fork, internal) and track
    6 (the deepest leaf) have no included cell; the fixture has neither."""
    import pandas as pd

    return pd.DataFrame({
        "track_id": [1, 2, 3, 4, 5, 6], "parent_track_id": pd.array([pd.NA, 1, 1, 2, 2, 5], dtype="Int64"),
        "root_track_id": pd.array([1] * 6, dtype="Int64"), "generation": [0, 1, 1, 2, 2, 3],
        "first_index": [0, 3, 3, 6, 7, 10], "last_index": [2, 5, 8, 9, 9, 11],
        "fate": ["divided", "divided", "present_at_end", "lost", "divided", "left_field"],
        "any_included": [True, False, True, True, True, False]})


def test_a_fork_with_daughters_starting_at_different_times_runs_each_to_its_own_start():
    from review.features.tracking import lineage_compute

    layout = lineage_compute.layout_lineage(_knotted_table(), 1, float)
    assert layout.leaf_order == [4, 6, 3]
    assert {t: b[2] for t, b in layout.branches.items()} == {4: 0.0, 6: 1.0, 5: 1.0, 2: 0.5, 3: 2.0, 1: 1.25}
    assert ((5.0, 0.0), (6.0, 0.0)) in layout.connectors and ((5.0, 1.0), (7.0, 1.0)) in layout.connectors
    assert ((5.0, 0.0), (5.0, 1.0)) in layout.connectors


def test_an_excluded_fork_and_an_excluded_deepest_leaf_are_counted_nowhere():
    from review.features.tracking import lineage_compute

    layout = lineage_compute.layout_lineage(_knotted_table(), 1, float)
    assert layout.counted == 4
    assert layout.generations == 3                       # tracks 1, 3, 4, 5 reach generation 2; track 6 (3) is not counted
    assert layout.divisions == 1                         # track 1; track 2 forks too but has no included cell
    assert layout.ends == {"lost": 1, "present_at_end": 1}
    assert layout.step == 1.0


def test_a_cell_s_segment_is_as_wide_as_the_step_between_timepoints_whatever_the_clock():
    from review.features.tracking import lineage_compute

    hours = [0.0, 0.5, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0]
    layout = lineage_compute.layout_lineage(_knotted_table(), 1, lambda i: hours[i])
    assert layout.step == 0.5                            # the median of the gaps, not their mean (0.5455) or the first


# ── cells, color and the focus on the page ───────────────────────────────────────────────────────────────


def test_an_excluded_cell_greys_its_own_segment_and_no_other(qtbot, tmp_path, clean_memo):
    import matplotlib.colors as mcolors

    from review.core.plot_style import tokens_for

    ctx = _page(qtbot, tmp_path)
    rows = ctx.state.dataset.cache["A01"]
    rows.loc[(rows["timepoint"] == "02h30m") & (rows["nucleus_id"] == 3), "Included"] = 0      # track 6, its second cell
    _show(qtbot, ctx, "A01", min_steps=0, view="lineage")
    strip = _branches(ctx)["branch:A01:6"]
    assert strip.get_array().tolist()[0] == 143 and np.isnan(np.ma.filled(strip.get_array().astype(float), np.nan)[1])
    assert strip.get_array().tolist()[2:] == [163, 173]
    strip.update_scalarmappable()
    colours = strip.get_colors()
    grey = mcolors.to_rgba(tokens_for(_fig(ctx).axes[0])[2])
    assert tuple(colours[1]) == pytest.approx(grey)             # the bad color is the ink, not matplotlib's transparent
    assert [tuple(c) == pytest.approx(grey) for c in colours] == [False, True, False, False]


def test_the_default_dataset_s_second_field_draws_a_lineage_that_ends_before_its_gap(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, fovs=("001", "002"), gap_fov="002")
    st = _show(qtbot, ctx, "A01", min_steps=0, view="lineage", lineage=("A01", 11))
    assert _fig(ctx).axes[0].get_title(loc="left") == "Lineage 11 · A01 · field 002"
    ends = {ln.get_gid() for ax in _fig(ctx).axes for ln in ax.get_lines() if (ln.get_gid() or "").startswith("end:")}
    assert "end:before_gap" in ends
    labels = [t.get_text() for leg in _fig(ctx).legends for t in leg.get_texts()]
    assert "Before a gap" in labels
    assert sorted(h.key[1] for h in st.hits) == sorted(
        int(g.rsplit(":", 1)[1]) for g in _branches(ctx))
    assert ctx.widgets.get("_tr_status").text() == "Lineage 11 in A01 (2 of 13, largest first) · Click a branch to open that track"


def test_the_focus_is_drawn_only_in_its_own_well_s_lineage(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"))
    st = _show(qtbot, ctx, "A01", "B01", min_steps=0, view="lineage")
    controller.set_focus(ctx, "B01", 6)                                 # track 6 exists in both wells
    ctx.widgets.get("_tr_binder").write("lineage", "A01:2")
    assert sorted(_branches(ctx)) == [f"branch:A01:{t}" for t in (2, 6, 7, 8, 9)]
    assert not [c for ax in _fig(ctx).axes for c in ax.collections if (c.get_gid() or "").startswith("focus")]
    labels = [t.get_text() for leg in _fig(ctx).legends for t in leg.get_texts()]
    assert "Focused track" not in labels
    controller.set_focus(ctx, "A01", 6)
    assert [c.get_gid() for ax in _fig(ctx).axes for c in ax.collections if c.get_gid() == "focus:A01:6"] == ["focus:A01:6"]
    assert "Focused track" in [t.get_text() for leg in _fig(ctx).legends for t in leg.get_texts()]
    assert st.focus == ("A01", 6)


def test_a_typed_color_limit_is_drawn_and_is_what_the_caption_says(qtbot, tmp_path, clean_memo):
    from review.core.plot_style import figure_prefs
    from review.features.tracking import controller

    ctx, _st = _lineage_page(qtbot, tmp_path)
    prefs = figure_prefs(ctx, _fig(ctx))
    prefs["c_lim_min"], prefs["c_lim_max"] = "100", "200"
    controller.tr_redraw(ctx)
    assert {(s.norm.vmin, s.norm.vmax) for s in _branches(ctx).values()} == {(100.0, 200.0)}
    assert _caption(ctx, 2) == "Color runs over 100 to 200, the limits set in Properties."
    prefs["c_lim_min"], prefs["c_lim_max"] = "", "130"                  # one end typed: the other stays the percentile
    controller.tr_redraw(ctx)
    low = _branches(ctx)["branch:A01:6"].norm.vmin
    assert _caption(ctx, 2) == f"Color runs over {low:g} to 130, the limits set in Properties."
    prefs["c_lim_min"], prefs["c_lim_max"] = "300", "200"                # no range: the percentiles are drawn and said
    controller.tr_redraw(ctx)
    assert _caption(ctx, 2) == "Color runs over the 2nd to 98th percentile of this lineage's values."


# ── the card's height ────────────────────────────────────────────────────────────────────────────────────


def test_the_pin_is_in_logical_pixels_on_a_screen_with_a_device_pixel_ratio(qtbot, tmp_path, clean_memo, monkeypatch):
    import math

    from review.features.tracking import controller, renderer

    ctx, _st = _lineage_page(qtbot, tmp_path)
    canvas = ctx.widgets.get("_tr_canvas")
    monkeypatch.setattr(type(canvas), "device_pixel_ratio", property(lambda self: 2.0), raising=False)
    controller.tr_redraw(ctx)
    assert canvas.minimumHeight() == math.ceil(renderer.BASE_HEIGHT_IN * _fig(ctx).dpi / 2)


def test_a_lineage_with_many_leaves_pins_the_card_taller_than_the_base(qtbot, tmp_path, clean_memo, monkeypatch):
    import math

    from review.features.tracking import controller, renderer

    ctx, _st = _lineage_page(qtbot, tmp_path)
    monkeypatch.setattr(renderer, "PITCH_IN", 2.0)                      # three leaves now need 2.6 + 6.0 inches
    controller.tr_redraw(ctx)
    assert ctx.widgets.get("_tr_canvas").minimumHeight() == math.ceil(8.6 * _fig(ctx).dpi)


def test_a_view_with_nothing_to_draw_lets_the_pinned_card_go(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx = _page(qtbot, tmp_path, wells=("A01", "A02"), untracked=("A02",))
    st = _show(qtbot, ctx, "A01", min_steps=0)
    card = ctx.widgets.get("_tr_canvas")
    controller.set_view(ctx, "table")                 # not Traces: its narrow figure pins the card too (a phone's stacked panels)
    unpinned = card.minimumHeight()
    controller.set_view(ctx, "lineage")
    assert card.minimumHeight() > unpinned and card.property("trHeightPinned")
    ctx.state.selection.selected_wells = {"A02"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and "A02" in (st.data or {}), timeout=10000)
    assert controller.tracking_empty_reason(ctx) is not None
    assert (card.minimumHeight(), card.property("trHeightPinned")) == (unpinned, False)


# ── a phone's width ──────────────────────────────────────────────────────────────────────────────────────


def test_the_legend_and_the_color_bar_stay_inside_a_432_pixel_figure():
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from review.features.tracking import lineage_compute, renderer

    table = _knotted_table()
    table.loc[table["track_id"] == 3, "fate"] = "before_gap"
    layout = lineage_compute.layout_lineage(table, 1, float)
    values = {t: (np.arange(a, b + 1, dtype=float), np.arange(a, b + 1, dtype=float) * 10)
              for t, (a, b) in layout.spans.items()}
    fig = Figure(figsize=(4.32, 6.4), dpi=100)
    FigureCanvasAgg(fig)
    labels = renderer.LineageLabels("Lineage 1 · A01 · field 001", "Time (h)", "GFP Mean Intensity", ("a caption",))
    renderer.draw_lineage(fig, layout, well="A01", values=values, timepoints={}, labels=labels, colour=(0.0, 100.0),
                          focus=4, height_in=6.4)
    fig.canvas.draw()
    renderer_ = fig.canvas.get_renderer()
    wide = fig.bbox.width
    assert wide == 432
    bar = next(ax for ax in fig.axes if getattr(ax, "_aw_colorbar", False))
    legend = fig.legends[0]
    texts = [t.get_text() for t in legend.get_texts()]
    assert texts == ["Present at end", "Left the field", "Lost", "Before a gap", "Focused track"]
    boxes = {"legend": legend.get_window_extent(renderer_), "bar title": bar._right_title.get_window_extent(renderer_),
             "bar and its tick labels": bar.get_tightbbox(renderer_)}
    for name, box in boxes.items():
        assert 0 <= box.x0 and box.x1 <= wide, (name, box.x0, box.x1)
    assert legend._ncols < 5                                              # it wrapped rather than ran off both sides


# ── the row over the figure ──────────────────────────────────────────────────────────────────────────────


def _row(ctx):
    return ctx.widgets.get("_tr_lineage_row")


def test_the_arrows_step_the_list_and_stop_at_its_ends(qtbot, tmp_path, clean_memo):
    from PySide6.QtCore import Qt

    ctx, st = _lineage_page(qtbot, tmp_path)
    row = _row(ctx)
    press = lambda button: qtbot.mouseClick(button, Qt.LeftButton)      # noqa: E731
    assert row.isVisible() and row.count.text() == "1 of 5"
    assert (row.previous.isEnabled(), row.following.isEnabled()) == (False, True)
    assert row.following.toolTip() == "Next lineage"
    press(row.following)
    assert sorted(_branches(ctx)) == ["branch:A01:1"] and row.count.text() == "2 of 5"
    assert (row.previous.isEnabled(), row.following.isEnabled()) == (True, True)
    for _ in range(3):
        press(row.following)
    assert sorted(_branches(ctx)) == ["branch:A01:5"] and row.count.text() == "5 of 5"
    assert (row.previous.isEnabled(), row.following.isEnabled()) == (True, False)
    press(row.previous)
    assert st.lineage == ("A01", 4)


def test_the_row_stays_on_screen_while_the_track_viewer_has_the_inspector(qtbot, tmp_path, clean_memo):
    """What was reported: a focused track turns the inspector to Detail, and the only way to another lineage was in Data."""
    from review.core import inspector_service
    from review.features.tracking import controller

    ctx, _st = _lineage_page(qtbot, tmp_path)
    controller.set_focus(ctx, "A01", 6)
    assert inspector_service.inspector(ctx).currentTab() == "detail"
    assert _row(ctx).isVisible() and ctx.widgets.get("_tr_lineage_cb").isVisible()
    _row(ctx).following.click()
    assert sorted(_branches(ctx)) == ["branch:A01:1"]


def test_the_row_is_shown_on_the_lineage_view_alone_and_not_with_nothing_drawn(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, _st = _lineage_page(qtbot, tmp_path)
    for view in ("traces", "cells", "divisions", "motility", "table"):
        controller.set_view(ctx, view)
        assert _row(ctx).isHidden(), view
    controller.set_view(ctx, "lineage")
    assert not _row(ctx).isHidden()
    ctx.state.selection.selected_wells = set()
    controller.tr_on_selection_changed(ctx)
    assert _row(ctx).isHidden()


# ── all in field ─────────────────────────────────────────────────────────────────────────────────────────


def _field_page(qtbot, tmp_path, *wells, dividing=True, **dataset):
    """The Lineage view of *wells* with *All in field* pressed, two blocks of cells a well unless said otherwise."""
    wells = wells or ("A01",)
    dataset.setdefault("copies", {"A01": 2})
    ctx = _page(qtbot, tmp_path, wells=wells, **dataset)
    st = _show(qtbot, ctx, *wells, min_steps=0, view="lineage")
    ctx.widgets.get("_tr_lineage_show_seg").setCurrentIndex(1)
    if not dividing:
        ctx.widgets.get("_tr_lineage_dividing_cb").click()
    return ctx, st


def _roots_named(ctx) -> list[str]:
    from matplotlib.text import Annotation

    return [t.get_text() for t in _fig(ctx).axes[0].texts if isinstance(t, Annotation)]


def test_all_in_field_stacks_every_dividing_lineage_and_says_how_many_it_leaves_out(qtbot, tmp_path, clean_memo):
    ctx, st = _field_page(qtbot, tmp_path)
    table = st.data["A01"].table
    sizes = table.groupby("root_track_id").size()
    dividing = [int(r) for r in sizes[sizes == 5].index]
    assert len(dividing) == 2 and len(sizes) == 10
    drawn = {int(g.rsplit(":", 1)[1]) for g in _branches(ctx)}
    assert drawn == set(table[table["root_track_id"].isin(dividing)]["track_id"].astype(int)) and len(drawn) == 10
    assert _roots_named(ctx) == [f"#{r}" for r in dividing]                   # only the roots are named
    rows = {h.key[1]: h.xy_data[0][1] for h in st.hits}
    first, second = (sorted(y for t, y in rows.items() if t in set(table[table["root_track_id"] == r]["track_id"]))
                     for r in dividing)
    assert (first[0], first[-1]) == (0.0, 2.0) and (second[0], second[-1]) == pytest.approx((3.6, 5.6))   # never interleaved
    assert _fig(ctx).axes[0].get_title(loc="left") == "A01 · field 001 · 2 of 10 lineages"
    assert _caption(ctx) == "Field 001 of A01: 2 of 10 lineages drawn, largest first. 8 that never divide are left out."
    assert _caption(ctx, 1) == "Drawn: 10 tracks, 4 divisions. Ends: 6 present at end, 0 lost, 0 left the field."
    assert _caption(ctx, 3) == "Color runs over the 2nd to 98th percentile of these lineages' values."
    assert ctx.widgets.get("_tr_status").text() == (
        "A01 · field 001 · 2 of 10 lineages drawn · Click a branch to open that track")
    norms = {id(c.norm) for c in _branches(ctx).values()}
    assert len(norms) == 1                                                  # one color scale over every tree


def test_unticking_only_lineages_that_divide_draws_them_all(qtbot, tmp_path, clean_memo):
    ctx, st = _field_page(qtbot, tmp_path, dividing=False)
    assert st.lineage_dividing is False
    assert {int(g.rsplit(":", 1)[1]) for g in _branches(ctx)} == set(st.data["A01"].table["track_id"].astype(int))
    assert _caption(ctx) == "Field 001 of A01: 10 of 10 lineages drawn, largest first."


def test_stepping_and_choosing_a_field_go_through_the_wells_fields_and_one_lineage_stays_in_the_field(
        qtbot, tmp_path, clean_memo):
    ctx, st = _field_page(qtbot, tmp_path, "A01", "B01", fovs=("001", "002"))
    combo, row = ctx.widgets.get("_tr_lineage_field_cb"), _row(ctx)
    assert [combo.itemText(i) for i in range(combo.count())] == [
        f"{w} · field {f} · {combo.itemText(i).rsplit(' · ', 1)[1]}"
        for i, (w, f) in enumerate([("A01", "001"), ("A01", "002"), ("B01", "001"), ("B01", "002")])]
    assert combo.itemText(0) == "A01 · field 001 · 10 lineages"
    assert row.count.text() == "1 of 4" and row.following.toolTip() == "Next field"
    row.following.click()
    assert _fig(ctx).axes[0].get_title(loc="left").startswith("A01 · field 002 · ")
    combo.setCurrentIndex(3)
    assert _fig(ctx).axes[0].get_title(loc="left").startswith("B01 · field 002 · ") and row.count.text() == "4 of 4"
    ctx.widgets.get("_tr_lineage_show_seg").setCurrentIndex(0)
    assert _fig(ctx).axes[0].get_title(loc="left").endswith(" · B01 · field 002")       # the field's largest lineage


def test_a_click_in_all_in_field_focuses_that_track_and_one_lineage_then_shows_its_family(qtbot, tmp_path, clean_memo):
    from types import SimpleNamespace

    from review.features.tracking import controller

    ctx, st = _field_page(qtbot, tmp_path)
    table = st.data["A01"].table
    second = [int(r) for r, n in table.groupby("root_track_id").size().items() if n == 5][1]
    leaf = int(table[table["root_track_id"] == second]["track_id"].max())
    hit = next(h for h in st.hits if h.key == ("A01", leaf))
    x, y = hit.ax.transData.transform(hit.xy_data[1])
    controller.on_press(ctx, SimpleNamespace(button=1, x=x, y=y, canvas=None, inaxes=hit.ax))
    assert st.focus == ("A01", leaf)
    gids = [c.get_gid() for c in _fig(ctx).axes[0].collections]
    assert f"focus:A01:{leaf}" in gids and len(_branches(ctx)) == 10         # still every tree, that branch marked
    assert [t.get_text() for t in _fig(ctx).legends[0].get_texts()][-1] == f"Focused track · #{leaf}"
    ctx.widgets.get("_tr_lineage_show_seg").setCurrentIndex(0)
    assert _fig(ctx).axes[0].get_title(loc="left") == f"Lineage {second} · A01 · field 001"


def test_a_focused_track_whose_lineage_is_left_out_is_said_to_be_missing(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx, _st = _field_page(qtbot, tmp_path)
    controller.set_focus(ctx, "A01", 1)                                      # a track that never divides
    assert "The focused track's lineage is not drawn" in ctx.widgets.get("_tr_status").text()
    ctx.widgets.get("_tr_lineage_dividing_cb").click()
    assert "not drawn" not in ctx.widgets.get("_tr_status").text()


def test_a_field_in_which_nothing_divides_is_drawn_whole_and_a_crowded_one_is_cut_and_both_are_said(monkeypatch):
    from review.features.tracking import lineage_compute as lc

    flat = [lc.LineageEntry("A01", r, 1, "001", False) for r in (1, 2, 3)]
    assert lc.drawn_of_field(flat, only_dividing=True) == flat
    layout = lc.LineageLayout({}, [], [], 1, 0, {}, 3)
    say = lambda **kw: lc.field_caption(layout, well="A01", fov="001", colour_text=None, **kw)[0]    # noqa: E731
    assert say(entries=flat, wanted=flat, drawn=3, only_dividing=True) == (
        "Field 001 of A01: 3 of 3 lineages drawn, largest first. None of them divides, so none is left out for that.")
    assert say(entries=flat, wanted=flat, drawn=1, only_dividing=False) == (
        "Field 001 of A01: 1 of 3 lineages drawn, largest first. 2 more are left out because the figure holds at most 300 rows.")
    tree = lc.LineageEntry("A01", 4, 3, "001", True)
    assert say(entries=[tree, flat[0]], wanted=[tree], drawn=1, only_dividing=True).endswith("1 that never divides is left out.")


def test_the_figure_holds_at_most_max_field_rows_and_always_the_largest(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.features.tracking import controller, lineage_compute

    ctx, _st = _field_page(qtbot, tmp_path, dividing=False)
    monkeypatch.setattr(lineage_compute, "MAX_FIELD_ROWS", 7)                # two trees of three leaves and one single track
    controller.tr_redraw(ctx)
    assert len(_branches(ctx)) == 11
    assert "3 of 10 lineages drawn" in _caption(ctx) and "7 more are left out" in _caption(ctx)
    monkeypatch.setattr(lineage_compute, "MAX_FIELD_ROWS", 1)
    controller.tr_redraw(ctx)
    assert len(_branches(ctx)) == 5


def test_the_step_of_stacked_lineages_is_not_that_of_one_that_ends_in_the_first_frame():
    from review.features.tracking import lineage_compute as lc

    long = lc.LineageLayout({1: (0.0, 1.0, 0.0)}, [], [1], 1, 0, {}, 1, {1: (0, 2)}, {}, float, 0.5)
    short = lc.LineageLayout({2: (0.0, 0.0, 0.0)}, [], [2], 1, 0, {}, 1, {2: (0, 0)}, {}, float, 1.0)
    for order in ((long, short), (short, long)):
        assert lc.stack_layouts(order).step == 0.5


def test_a_tall_field_figure_grows_with_its_rows_and_writes_the_times_at_both_ends(qtbot, tmp_path, clean_memo):
    from review.features.tracking import renderer

    assert renderer.field_height(3) == renderer.BASE_HEIGHT_IN
    assert renderer.field_height(100) == pytest.approx(2.6 + 18.0)
    ctx, _st = _field_page(qtbot, tmp_path, copies={"A01": 12})
    assert ctx.widgets.get("_tr_canvas").minimumHeight() >= int((2.6 + 0.18 * (36 + 0.6 * 11)) * _fig(ctx).dpi)
    ax = _fig(ctx).axes[0]
    _fig(ctx).canvas.draw()
    assert ax.xaxis.get_major_ticks()[1].label1.get_visible() and ax.xaxis.get_major_ticks()[1].label2.get_visible()
    shown = _fig(ctx).canvas.get_renderer()
    bar_title = next(a for a in _fig(ctx).axes if getattr(a, "_aw_colorbar", False))._right_title.get_window_extent(shown)
    times = [tick.label2.get_window_extent(shown) for tick in ax.xaxis.get_major_ticks() if tick.label2.get_text()]
    assert times and not [t for t in times if t.overlaps(bar_title)]         # the last time ran into the color bar's title
    assert not ax._left_title.get_window_extent(shown).overlaps(bar_title)
