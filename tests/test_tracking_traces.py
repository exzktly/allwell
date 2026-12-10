"""Row J4: the Traces view. What it computes from the collected wells, what it says, and what the page draws.

Pure tests run on ``collect.collect_wells``' own output for J13's tracked dataset (``wells=("A01",)``, one field, no gap
unless stated); the page tests build through ``tests/_minimal_shell.py::build_page`` and read back what reached the
figure: the lines' ``gid`` and data, the caption texts, the status label.

``gfp_mean_intensity`` of a cell is ``base + 10 * index + n`` (the fixture's script), so every value asserted below is
the one the script gives, and every test that reads it chooses the GFP channel itself: the default channel is DAPI,
whose mean is 50 for every cell.
"""

from __future__ import annotations

import numpy as np
import pytest

from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

COLUMN = "gfp_mean_intensity"
OOM = "tracking failed (out of memory)"


@pytest.fixture(autouse=False)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


def _page(qtbot, tmp_path, **kwargs):
    kwargs.setdefault("wells", ("A01",))
    kwargs.setdefault("fovs", ("001",))
    kwargs.setdefault("gap_fov", None)
    ds = build_tracked_dataset(tmp_path / "ds", **kwargs)
    return build_page(qtbot, "Tracking", ds.out_dir)[0]


def _show(qtbot, ctx, *wells, min_steps=None, **settings):
    """Select *wells*, choose GFP and the given settings, and wait for the collection that follows."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller

    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"]
    st.min_steps = min_steps
    for name, value in settings.items():
        setattr(st, name, value)
    ctx.state.selection.selected_wells = set(wells)
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and set(wells) <= set(st.data), timeout=10000)
    return st


def _collected(ctx, wells=("A01",)):
    """``collect_wells`` for *wells* on the page's dataset, with the GFP column."""
    from review.features.tracking import collect

    return collect.collect_wells(ctx, list(wells), COLUMN)


def _traces(data, groups=None, **kw):
    from review.features.tracking import traces_compute

    groups = groups if groups is not None else [("A01", ["A01"])]
    kw.setdefault("x_mode", "time")
    kw.setdefault("tracks", "all")
    kw.setdefault("min_steps", 0)
    kw.setdefault("max_lines", 300)
    return traces_compute.collect_traces(data, groups, **kw)


def _shuffled(data, well="A01"):
    """The same collection with the cells frame shuffled out of time order: nothing may depend on the row order."""
    from dataclasses import replace

    wd = data[well]
    return {**data, well: replace(wd, cells=wd.cells.sample(frac=1.0, random_state=3).reset_index(drop=True))}


# ── collect_wells ────────────────────────────────────────────────────────────────────────────────────────


def test_a_usable_well_holds_what_the_views_draw_from(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    wd = _collected(ctx)["A01"]
    assert wd.timepoints[:3] == ("00h00m", "00h30m", "01h00m")
    assert wd.hours == tuple(i * 0.5 for i in range(12))
    assert (wd.interval.hours, wd.interval.source) == (0.5, "timepoints")
    assert (wd.units.length, wd.units.time) == ("px", "h")
    assert wd.drift_corrected is True
    assert wd.column == COLUMN
    table = wd.table.set_index("track_id")
    assert table.loc[6, ["first_index", "last_index", "steps"]].tolist() == [4, 7, 3]
    assert table["spans_movie"].to_dict()[1] is True or bool(table.loc[1, "spans_movie"])
    assert not bool(table.loc[2, "spans_movie"])
    assert bool(table["all_included"].all()) and bool(table["any_included"].all())
    cells = wd.cells[wd.cells["track_id"] == 6].sort_values("index")
    assert cells["index"].tolist() == [4, 5, 6, 7]
    assert cells["value"].tolist() == [143, 153, 163, 173]
    # corrected positions come from the links, by the cell's address
    assert cells["corrected_col_px"].tolist() == [12.0] * 4
    assert cells["corrected_row_px"].tolist() == [20.0] * 4


def test_a_well_that_is_not_usable_holds_its_status_and_nothing_else(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"), failed=("B01",))
    wd = _collected(ctx, ("A01", "B01"))["B01"]
    assert (wd.status.kind, wd.status.reason) == ("failed", OOM)
    assert (wd.table, wd.cells, wd.hours, wd.timepoints) == (None, None, None, ())


def test_an_excluded_cell_keeps_its_row_and_loses_its_value(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    rows = ctx.state.dataset.cache["A01"]
    hit = (rows["timepoint"] == "01h30m") & (rows["nucleus_id"] == 1)
    rows.loc[hit, "Included"] = 0
    wd = _collected(ctx)["A01"]
    cell = wd.cells[(wd.cells["track_id"] == 1) & (wd.cells["index"] == 3)]
    assert len(cell) == 1 and bool(cell["included"].iloc[0]) is False
    assert np.isnan(cell["value"].iloc[0])
    assert bool(wd.table.set_index("track_id").loc[1, "all_included"]) is False
    assert bool(wd.table.set_index("track_id").loc[1, "any_included"]) is True


# ── what collect_traces computes ─────────────────────────────────────────────────────────────────────────


def test_a_track_is_drawn_against_time_in_timepoint_order_whatever_the_row_order(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    data = _shuffled(_collected(ctx))
    time = _traces(data, x_mode="time")
    assert time.tracks[("A01", 6)][0].tolist() == [2.0, 2.5, 3.0, 3.5]
    assert time.tracks[("A01", 6)][1].tolist() == [143, 153, 163, 173]
    birth = _traces(data, x_mode="since_birth")
    assert birth.tracks[("A01", 6)][0].tolist() == [0, 0.5, 1.0, 1.5]
    assert birth.tracks[("A01", 6)][1].tolist() == [143, 153, 163, 173]
    assert time.timepoints[("A01", 6)] == ("02h00m", "02h30m", "03h00m", "03h30m")


def test_the_default_shortest_track_keeps_every_track_seen_in_four_frames_and_counts_the_one_frame_one(
        qtbot, tmp_path, clean_memo):
    from review.features.tracking.time_compute import resolve_steps

    ctx = _page(qtbot, tmp_path)
    data = _collected(ctx)
    steps = resolve_steps(None, "min_steps", data["A01"].interval)
    assert steps == 4
    got = _traces(data, min_steps=steps)
    # tracks 2, 6, 8 and 9 have three steps: they are seen in four frames, so the box's 4 keeps them (a cell cycle of
    # four frames is kept by a 4 as well); only track 5, one frame long, is left out
    assert sorted(t for _w, t in got.tracks) == [1, 2, 3, 4, 6, 7, 8, 9]
    assert (got.counts["kept"], got.counts["one_frame"], got.counts["short"]) == (8, 1, 0)
    assert (got.counts["no_birth"], got.counts["not_whole_movie"], got.counts["excluded"]) == (0, 0, 0)


def test_since_birth_leaves_out_every_track_that_did_not_begin_with_a_division(qtbot, tmp_path, clean_memo):
    got = _traces(_collected(_page(qtbot, tmp_path)), x_mode="since_birth", min_steps=0)
    assert sorted(t for _w, t in got.tracks) == [6, 7, 8, 9]
    assert (got.counts["one_frame"], got.counts["no_birth"], got.counts["kept"]) == (1, 4, 4)


def test_the_whole_movie_filter_keeps_only_a_track_that_spans_it(qtbot, tmp_path, clean_memo):
    got = _traces(_collected(_page(qtbot, tmp_path)), tracks="whole_movie")
    assert sorted(t for _w, t in got.tracks) == [1]
    assert (got.counts["not_whole_movie"], got.counts["one_frame"]) == (7, 1)


def test_a_sample_of_lines_is_the_same_on_a_second_call_and_the_means_use_every_track(qtbot, tmp_path, clean_memo):
    from dataclasses import replace

    data = _collected(_page(qtbot, tmp_path))
    wd = data["A01"]
    # one of the nine tracks is excluded as one frame (track 5): eight are kept
    first = _traces(data, max_lines=3)
    again = _traces(data, max_lines=3)
    assert len(first.drawn) == 3 and first.drawn == again.drawn
    assert first.drawn == sorted(first.drawn) and set(first.drawn) < set(first.tracks)
    assert (first.counts["drawn"], first.counts["kept"]) == (3, 8)
    everything = _traces(data, max_lines=300)
    assert np.array_equal(first.well_means["A01"][1], everything.well_means["A01"][1])
    # the sample depends on the selection: another set of tracks draws another set of lines
    fewer = _traces({"A01": replace(wd, cells=wd.cells[wd.cells["track_id"] != 4])}, max_lines=3)
    assert fewer.drawn != first.drawn
    # a focused track is drawn in addition to the sample
    focused = _traces(data, max_lines=3, focus=("A01", next(t for _w, t in first.tracks if ("A01", t) not in
                                                            first.drawn)))
    assert len(focused.drawn) == 4 and focused.counts["drawn"] == 3


def test_a_since_birth_mean_needs_five_tracks_of_the_well(qtbot, tmp_path, clean_memo):
    one = _collected(_page(qtbot, tmp_path))
    assert len(_traces(one, x_mode="since_birth").well_means["A01"][0]) == 0          # four born tracks
    many = _collected(_page(qtbot, tmp_path / "copies", copies={"A01": 2}))
    x, mean = _traces(many, x_mode="since_birth").well_means["A01"]
    assert x.tolist() == [0.0, 0.5, 1.0, 1.5]                                           # eight born tracks, x 0 to 1.5
    assert len(mean) == 4
    # in time a mean exists wherever one track has a value
    assert len(_traces(one, x_mode="time").well_means["A01"][0]) == 12


def test_a_cell_that_is_not_included_leaves_a_gap_and_the_mean_is_of_the_others(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    rows = ctx.state.dataset.cache["A01"]
    at = (rows["timepoint"] == "00h00m")
    rows.loc[at & (rows["nucleus_id"] == 1), "Included"] = 0
    got = _traces(_collected(ctx))
    y = got.tracks[("A01", 1)][1]
    assert np.isnan(y[0]) and y[1] == 111
    # at index 0 the cells of tracks 2, 3, 4 are included: n = 2, 7, 8 -> 102, 107, 108
    assert got.well_means["A01"][1][0] == pytest.approx((102 + 107 + 108) / 3)


def test_a_group_mean_is_the_mean_of_its_wells_means_and_its_spread_is_across_wells(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, wells=("A01", "A02", "B01"))
    data = _collected(ctx, ("A01", "A02", "B01"))
    got = _traces(data, [("two", ["A02", "B01"]), ("one", ["A01"])], min_steps=0, tracks="whole_movie")
    # track 1 is the only whole-movie track: its values are base + 10 * i + 1, base 300 for A02 and 200 for B01
    x, mean, sd, n = got.group_means["two"]
    assert (x.tolist(), n) == ([i * 0.5 for i in range(12)], 2)
    assert mean.tolist() == [250 + 10 * i + 1 for i in range(12)]
    assert sd.tolist() == pytest.approx([np.std([300 + 10 * i + 1, 200 + 10 * i + 1], ddof=1) for i in range(12)])
    assert got.group_means["one"][2] is None                                  # one well: no spread
    assert got.group_wells["two"] == ["A02", "B01"]
    assert got.group_tracks["two"] == 11             # A02 has ten copies of the block, B01 one: track 1 of each


def test_a_group_with_no_usable_well_has_no_mean(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"), failed=("B01",))
    got = _traces(_collected(ctx, ("A01", "B01")), [("a", ["A01"]), ("b", ["B01"])])
    assert set(got.group_means) == {"a"} and set(got.well_means) == {"A01"}


# ── what is said ─────────────────────────────────────────────────────────────────────────────────────────


def _caption(counts, **kw):
    from review.features.tracking import caption_compute as cc

    kw.setdefault("cover", None)
    kw.setdefault("group_sizes", [1])
    kw.setdefault("x_mode", "time")
    kw.setdefault("short_text", "2.0 h")
    kw.setdefault("min_tracks_for_mean", 5)
    return cc.traces_caption(counts, **kw)


def test_the_default_caption_says_what_is_drawn_and_what_is_left_out(qtbot, tmp_path, clean_memo):
    data = _collected(_page(qtbot, tmp_path))
    got = _traces(data, min_steps=5)
    lines = _caption(got.counts, short_text="2.5 h")
    assert lines[0] == "All 4 tracks drawn."
    assert lines[1] == "5 tracks left out: 1 one frame long, 4 shorter than 2.5 h."
    assert lines[2] == ("Thick line: the mean of the group's well means (n = 1 well). One well: no spread. "
                        "Thin lines: single tracks.")
    assert len(lines) == 3


def test_a_one_frame_track_is_not_counted_as_short(qtbot, tmp_path, clean_memo):
    counts = _traces(_collected(_page(qtbot, tmp_path)), min_steps=5).counts
    assert _caption(counts)[1].startswith("5 tracks left out: 1 one frame long, 4 shorter")
    assert "5 shorter" not in _caption(counts)[1]


def test_a_sampled_figure_says_so_and_since_birth_adds_its_own_sentences():
    counts = {"kept": 660, "drawn": 300, "one_frame": 34, "short": 31, "no_birth": 214, "not_whole_movie": 0,
              "excluded": 0}
    lines = _caption(counts, group_sizes=[3, 3], x_mode="since_birth")
    assert lines[0] == "300 of 660 tracks drawn: a random sample that stays the same on a redraw. The means use all 660."
    assert lines[1] == ("279 tracks left out: 34 one frame long, 31 shorter than 2.0 h, 214 with no birth in the "
                        "movie.")
    assert lines[2] == ("Thick line: the mean of the group's well means (n = 3 wells). Band: ± SD across wells. "
                        "Thin lines: single tracks.")
    assert lines[3] == ("Time since birth starts each track at the division that made it. A mean stops where fewer "
                        "than 5 tracks of a well remain.")


def test_the_shortest_track_is_written_as_the_box_shows_it():
    from review.features.tracking import caption_compute as cc

    assert (cc.length_text(4, 0.5), cc.length_text(4, None), cc.length_text(1, None)) == ("2.0 h", "4 frames",
                                                                                          "1 frame")


# ── the page ─────────────────────────────────────────────────────────────────────────────────────────────


def _fig(ctx):
    return ctx.widgets.get("_tr_fig")


def _lines(ctx, prefix):
    return [ln for ax in _fig(ctx).axes for ln in ax.get_lines() if (ln.get_gid() or "").startswith(prefix)]


def _caption_texts(ctx):
    return [t.get_text() for t in sorted((t for t in _fig(ctx).texts if (t.get_gid() or "").startswith("caption:")),
                                         key=lambda t: t.get_gid())]


def test_the_page_draws_track_one_as_a_line_of_its_twelve_values(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    _show(qtbot, ctx, "A01", min_steps=0)
    by_gid = {ln.get_gid(): ln for ln in _lines(ctx, "track:")}
    assert "track:A01:1" in by_gid, sorted(by_gid)
    line = by_gid["track:A01:1"]
    assert line.get_ydata().tolist() == [101 + 10 * i for i in range(12)]
    assert line.get_xdata().tolist() == [i * 0.5 for i in range(12)]


def test_the_page_draws_exactly_the_four_kept_tracks_and_says_what_it_shows(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    _show(qtbot, ctx, "A01", min_steps=5)
    assert sorted(ln.get_gid() for ln in _lines(ctx, "track:")) == [f"track:A01:{t}" for t in (1, 3, 4, 7)]
    assert ctx.widgets.get("_tr_status").text() == (
        "1 well in 1 group · 12 timepoints, 0 to 5.5 h · 9 tracks in 5 lineages · Click a line to follow that cell")
    assert _caption_texts(ctx)[:2] == ["All 4 tracks drawn.",
                                       "5 tracks left out: 1 one frame long, 4 shorter than 2.5 h."]
    ax = _fig(ctx).axes[0]
    assert (ax.get_xlabel(), ax.get_ylabel()) == ("Time (h)", "GFP Mean Intensity")


def test_only_the_channel_and_the_property_collect_again_and_every_other_control_redraws(qtbot, tmp_path, clean_memo,
                                                                                         monkeypatch):
    from review.features.tracking import collect

    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01", min_steps=0)
    binder = ctx.widgets.get("_tr_binder")
    calls = []
    real = collect.collect_wells
    monkeypatch.setattr(collect, "collect_wells", lambda *a, **k: calls.append(a[2]) or real(*a, **k))
    for path, value in (("tracks", "whole_movie"), ("x_mode", "since_birth"), ("min_steps", 1),
                        ("show_tracks", False)):
        binder.write(path, value)
    assert calls == []                                            # nothing was read again
    assert _lines(ctx, "track:") == []                            # and the last write redrew
    binder.write("metric", "Max Intensity")
    qtbot.waitUntil(lambda: st.bridge is None and bool(calls), timeout=10000)
    assert calls == ["gfp_max_intensity"]


def test_the_shortest_track_box_is_in_hours_and_stores_steps(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01")
    binder = ctx.widgets.get("_tr_binder")
    assert ctx.widgets.get("_tr_min_steps_spin").value() == 2.0
    binder.write("min_steps", 3.5)       # 3.5 h at 0.5 h a frame: 7 frames, so track 3 (5 steps, 6 frames) goes
    qtbot.waitUntil(lambda: st.bridge is None, timeout=10000)
    assert st.min_steps == 7
    assert sorted(ln.get_gid() for ln in _lines(ctx, "track:")) == ["track:A01:1", "track:A01:4", "track:A01:7"]


def test_the_controls_the_row_names_are_on_the_band_and_the_display_page(qtbot, tmp_path, clean_memo):
    from ui.controls import spec as k

    from review.features.tracking import controls

    ctx = _page(qtbot, tmp_path)
    _show(qtbot, ctx, "A01")
    store = controls.TrackingStore(ctx)
    assert [s.label_for(store) for s in controls.SPECS if s.place.home == k.BAND and s.visible(store)] == [
        "Channel", "Property", "Time axis", "Tracks", "Shortest track (h)"]       # the view is Traces: no other view's
    assert [s.label for s in controls.SPECS if s.place.home == k.APPEARANCE] == [
        "Correct tracks in", "Panels", "Lines drawn at most", "Single tracks", "Well means",
        "Band: ± SD across wells"]                                     # the editor choice heads the Display page
    assert ctx.widgets.get("_tr_channel_cb").currentText() == "GFP"


def test_the_status_line_is_written_through_the_summary(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01")
    status = ctx.widgets.get("_tr_status")
    assert status.text() == st.summary != ""
    st.summary = "Something else"
    controller.refresh_status(ctx)
    assert status.text() == "Something else"
    ctx.widgets.register("_tr_roundtrip", type("T", (), {"status_text": lambda self: "A return is waiting"})())
    controller.refresh_status(ctx)
    assert status.text() == "Something else · A return is waiting"


# ── the Display page and the band, driven through the real widgets ──────────────────────────────────────────


def _two_groups(qtbot, tmp_path):
    """A01 and B01, each in a group of its own: every control has something to change."""
    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"))
    _show(qtbot, ctx, "A01", "B01", min_steps=0)
    return ctx


def _artists(ctx, prefix):
    return [a for ax in _fig(ctx).axes for a in (*ax.get_lines(), *ax.collections) if (a.get_gid() or "").startswith(prefix)]


def test_the_panels_control_puts_every_group_in_one_panel_or_one_each(qtbot, tmp_path, clean_memo):
    ctx = _two_groups(qtbot, tmp_path)
    seg = ctx.widgets.get("_tr_panels_seg")
    assert len(_fig(ctx).axes) == 2
    seg.setCurrentByData("together")
    assert ctx.state.feature_slice("tracking").panels == "together"
    assert len(_fig(ctx).axes) == 1
    assert {ln.get_gid().split(":")[1] for ln in _lines(ctx, "track:")} == {"A01", "B01"}
    seg.setCurrentByData("per_group")
    assert len(_fig(ctx).axes) == 2


def test_the_lines_drawn_at_most_box_limits_the_lines_and_the_caption_says_so(qtbot, tmp_path, clean_memo):
    ctx = _two_groups(qtbot, tmp_path)
    every = len(_lines(ctx, "track:"))
    ctx.widgets.get("_tr_max_lines_spin").setValue(3)
    assert len(_lines(ctx, "track:")) == 3 < every
    assert _caption_texts(ctx)[0].startswith(f"3 of {every} tracks drawn")
    assert len(_lines(ctx, "well:")) == 2                               # the means still use every track
    ctx.widgets.get("_tr_max_lines_spin").setValue(0)
    assert _lines(ctx, "track:") == []
    assert _caption_texts(ctx)[0].startswith("No single track is drawn: the most lines drawn is 0.")


def test_the_well_means_switch_removes_the_well_means_and_nothing_else(qtbot, tmp_path, clean_memo):
    ctx = _two_groups(qtbot, tmp_path)
    assert len(_lines(ctx, "well:")) == 2
    ctx.widgets.get("_tr_show_well_means").setChecked(False)
    assert _lines(ctx, "well:") == [] and _lines(ctx, "track:") and _lines(ctx, "group:")


def test_the_single_tracks_switch_removes_the_lines_and_their_caption_clauses(qtbot, tmp_path, clean_memo):
    ctx = _two_groups(qtbot, tmp_path)
    ctx.widgets.get("_tr_show_tracks").setChecked(False)
    texts = _caption_texts(ctx)
    assert _lines(ctx, "track:") == [] and _lines(ctx, "well:")
    assert texts[0].startswith("No single track is drawn: single tracks are switched off. The means use all ")
    assert "Thin lines" not in " ".join(texts) and "tracks drawn" not in " ".join(texts)


def test_the_band_is_drawn_for_a_group_of_several_wells_and_only_while_it_is_on(qtbot, tmp_path, clean_memo,
                                                                               monkeypatch):
    from review.features.tracking import collect

    ctx = _page(qtbot, tmp_path, wells=("A01", "A02"))
    monkeypatch.setattr(collect, "selection_groups",
                        lambda c: [collect.Group("Pair", "#336699", ("A01", "A02"))])
    _show(qtbot, ctx, "A01", "A02", min_steps=0)
    assert [a.get_gid() for a in _artists(ctx, "band:")] == ["band:Pair"]
    assert "Band: ± SD across wells" in " ".join(_caption_texts(ctx))
    ctx.widgets.get("_tr_show_band").setChecked(False)
    assert _artists(ctx, "band:") == []
    assert "Band" not in " ".join(_caption_texts(ctx))


def test_the_time_axis_tracks_and_channel_controls_change_the_figure(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01", min_steps=0)
    assert _fig(ctx).axes[0].get_xlabel() == "Time (h)"
    ctx.widgets.get("_tr_x_seg").setCurrentByData("since_birth")
    assert _fig(ctx).axes[0].get_xlabel() == "Time since birth (h)"
    assert {ln.get_gid() for ln in _lines(ctx, "track:")} <= {f"track:A01:{t}" for t in range(1, 10)}
    ctx.widgets.get("_tr_x_seg").setCurrentByData("time")
    cb = ctx.widgets.get("_tr_tracks_cb")
    cb.setCurrentIndex(cb.findData("whole_movie"))
    assert sorted(ln.get_gid() for ln in _lines(ctx, "track:")) == ["track:A01:1"]
    channel = ctx.widgets.get("_tr_channel_cb")
    channel.setCurrentIndex(channel.findText("DAPI"))
    qtbot.waitUntil(lambda: st.bridge is None and st.channel == "DAPI", timeout=10000)
    qtbot.waitUntil(lambda: _fig(ctx).axes[0].get_ylabel().startswith("DAPI"), timeout=10000)
    assert set(_lines(ctx, "track:")[0].get_ydata().tolist()) == {50.0}


# ── no frame interval, a stale status, a deselected well, a real clock ──────────────────────────────────────


def test_a_movie_with_no_interval_is_drawn_in_frames(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.domain import track_time

    monkeypatch.setattr(track_time, "frame_interval", lambda *a, **k: None)
    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01", min_steps=0)
    by_gid = {ln.get_gid(): ln for ln in _lines(ctx, "track:")}
    assert "track:A01:1" in by_gid, sorted(by_gid)
    assert by_gid["track:A01:1"].get_xdata().tolist() == [float(i) for i in range(12)]
    assert _fig(ctx).axes[0].get_xlabel() == "Frame"
    assert ctx.widgets.get("_tr_status").text() == (
        "1 well in 1 group · 12 frames · 9 tracks in 5 lineages · Click a line to follow that cell")
    ctx.widgets.get("_tr_x_seg").setCurrentByData("since_birth")
    assert _fig(ctx).axes[0].get_xlabel() == "Frames since birth"
    assert ctx.widgets.get("_tr_min_steps_spin").decimals() == 0
    assert st.min_steps == 0


def test_the_status_line_is_emptied_when_the_empty_state_takes_the_page(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, wells=("A01", "A02"), untracked=("A02",))
    _show(qtbot, ctx, "A01")
    assert ctx.widgets.get("_tr_status").text() != ""
    from review.features.tracking import controller

    ctx.state.selection.selected_wells = {"A02"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: ctx.widgets.get("_tr_status").text() == "", timeout=10000)
    assert _fig(ctx).axes == []


def test_a_deselected_well_is_gone_at_once_and_a_new_one_waits_for_its_tracks(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"))
    st = _show(qtbot, ctx, "A01", min_steps=0)
    assert _lines(ctx, "track:A01:")
    ctx.state.selection.selected_wells = {"B01"}
    controller.tr_redraw(ctx)                                  # B01 is chosen and not read yet
    assert _lines(ctx, "track:") == [] and ctx.widgets.get("_tr_status").text() == ""
    controller.tr_recompute(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and "B01" in (st.data or {}), timeout=10000)
    assert {ln.get_gid().split(":")[1] for ln in _lines(ctx, "track:")} == {"B01"}


def test_wells_on_a_real_clock_are_averaged_at_the_same_step_not_the_same_second():
    from review.features.tracking import collect, traces_compute

    def well(birth):
        import pandas as pd

        clock = [0, 0.5011, 1.0019, 1.5032, 2.0040, 2.5051, 3.0063, 3.5070]
        cells = pd.DataFrame({"track_id": [1] * 4, "index": [birth + i for i in range(4)],
                              "value": [10.0, 20.0, 30.0, 40.0]})
        table = pd.DataFrame({"track_id": [1], "first_index": [birth], "last_index": [birth + 3], "steps": [3],
                              "start": ["born"], "spans_movie": [False], "any_included": [True]})
        return collect.WellData(status=collect.WellStatus("usable"), timepoints=tuple(f"t{i}" for i in range(8)),
                        hours=tuple(clock), table=table, cells=cells)

    got = traces_compute.collect_traces({"A": well(1), "B": well(3)}, [("g", ["A", "B"])], x_mode="since_birth",
                                        tracks="all", min_steps=0, max_lines=10, min_tracks_for_mean=1)
    x, mean, sd, n = got.group_means["g"]
    assert mean.tolist() == [10.0, 20.0, 30.0, 40.0] and n == 2           # 4 points, none dropped for a clock's drift
    assert sd.tolist() == [0.0, 0.0, 0.0, 0.0]
    assert len(x) == 4 and x[0] == 0.0
    # step 1 is 1.0019 - 0.5011 after A's birth and 2.0040 - 1.5032 after B's: both 0.5008 h
    assert x[1] == pytest.approx(0.5008, abs=1e-9)


def test_a_group_mean_exists_only_where_every_well_has_one():
    from review.features.tracking import collect, traces_compute

    import pandas as pd

    def well(last):
        n = last + 1
        cells = pd.DataFrame({"track_id": [1] * n, "index": list(range(n)), "value": [float(i) for i in range(n)]})
        table = pd.DataFrame({"track_id": [1], "first_index": [0], "last_index": [last], "steps": [last],
                              "start": ["first_frame"], "spans_movie": [True], "any_included": [True]})
        return collect.WellData(status=collect.WellStatus("usable"), timepoints=tuple(f"t{i}" for i in range(6)),
                                hours=tuple(float(i) for i in range(6)), table=table, cells=cells)

    got = traces_compute.collect_traces({"A": well(5), "B": well(2)}, [("g", ["A", "B"])], x_mode="time",
                                        tracks="all", min_steps=0, max_lines=10)
    assert got.group_means["g"][0].tolist() == [0.0, 1.0, 2.0]          # B has no value after index 2
    assert got.group_means["g"][1].tolist() == [0.0, 1.0, 2.0]


def test_a_track_that_is_short_and_excluded_is_counted_as_short():
    import pandas as pd

    from review.features.tracking import collect, traces_compute

    table = pd.DataFrame({"track_id": [1, 2], "first_index": [0, 0], "last_index": [1, 5], "steps": [1, 5],
                          "start": ["first_frame"] * 2, "spans_movie": [True, True], "any_included": [False, False]})
    cells = pd.DataFrame({"track_id": [1], "index": [0], "value": [1.0]})
    wd = collect.WellData(status=collect.WellStatus("usable"), timepoints=tuple("abcdef"),
                          hours=tuple(float(i) for i in range(6)), table=table, cells=cells)
    got = traces_compute.collect_traces({"A": wd}, [("g", ["A"])], x_mode="time", tracks="all", min_steps=3,
                                        max_lines=10)
    assert (got.counts["short"], got.counts["excluded"]) == (1, 1)         # track 1 is short, track 2 excluded


def test_the_caption_wraps_to_the_figure_it_is_drawn_in(qtbot, tmp_path, clean_memo):
    """Drawn by the renderer alone, with no style pass after it: that pass breaks a long single line on a phone itself,
    so only the renderer's own lines show whether the caption was wrapped to the figure's width."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from review.features.tracking import caption_compute, renderer

    ctx = _page(qtbot, tmp_path)
    data = _traces(_collected(ctx))
    counts = data.counts
    caption = tuple(caption_compute.traces_caption(
        counts, cover=None, group_sizes=[1], x_mode="since_birth", short_text="2.0 h", min_tracks_for_mean=5))
    assert max(len(line) for line in caption) > 120
    longest = []
    for width in (432, 320, 240):                                  # a phone, a narrow one, and narrower
        fig = Figure(figsize=(width / 100, 7), dpi=100)
        canvas = FigureCanvasAgg(fig)
        renderer.draw_traces(fig, data, [("A01", ["A01"])], colours={"A01": "#336699"},
                             labels=renderer.TraceLabels("Time (h)", "GFP", caption),
                             options=renderer.TraceOptions())
        canvas.draw()
        texts = [t for t in fig.texts if (t.get_gid() or "").startswith("caption:")]
        for text in texts:
            extent = text.get_window_extent(canvas.get_renderer())
            assert extent.x1 <= fig.bbox.x1, (width, text.get_text(), extent.x1)
        longest.append(max(len(line) for t in texts for line in t.get_text().split("\n")))
    assert longest[0] > longest[1] > longest[2], longest


def test_only_refresh_status_writes_the_status_line():
    import ast
    from pathlib import Path

    from tests._repo_scan import parse_source

    offenders = []
    for path in sorted(Path("review/features/tracking").glob("*.py")):
        for fn in ast.walk(parse_source(path)):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if (isinstance(node, ast.Attribute) and node.attr in ("setText", "setHtml", "setPlainText")
                        and "_tr_status" in ast.unparse(node.value)
                        and not (path.name == "controller.py" and fn.name == "refresh_status")):
                    offenders.append(f"{path.name}:{node.lineno} in {fn.name}")
    assert offenders == []


def test_a_track_and_a_cycle_seen_in_the_same_frames_have_one_length_and_one_verdict_at_the_boundary(
        qtbot, tmp_path, clean_memo):
    """Row J4 against H4 and J6: track 6 is born at timepoint 4, divides, and is seen in frames 4 to 7. Its track length
    and its cell cycle are the same four frames (2.0 h at 0.5 h a frame), so a box value of 4 keeps both, 5 leaves both
    out, and the Traces, Motility and Divisions filters agree at each value. Counting the track by last index minus
    first (3) would leave the track out at 4, where the cycle is kept."""
    from review.features.tracking import divisions_compute as dc
    from review.features.tracking import motility_compute as mc
    from review.features.tracking import units_compute

    well = _collected(_page(qtbot, tmp_path))["A01"]
    row = well.table.set_index("track_id").loc[6]
    assert (int(row["span_frames"]), int(row["cycle_frames"]), int(row["steps"])) == (4, 4, 3)
    shown, _labels = units_compute.to_display(well.table, well.units)
    shown = shown.set_index("track_id").loc[6]
    assert (shown["span"], shown["cycle"]) == (2.0, 2.0)
    for box, kept in ((3, True), (4, True), (5, False)):
        in_traces = 6 in {t for _w, t in _traces({"A01": well}, min_steps=box).tracks}
        in_motility = 6 in set(mc.kept_tracks(well, box)[1]["track_id"])
        cycle_kept = 6 in dc.cycles(well, box).track_ids
        assert (in_traces, in_motility, cycle_kept) == (kept, kept, kept), box
