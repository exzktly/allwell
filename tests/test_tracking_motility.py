"""Row J7: the Motility view. What it computes from the collected wells, what it says, and what the page draws.

The pure tests that name tracks run on ``collect.collect_wells``' own output for J13's tracked dataset (``wells=("A01",)``,
one field, no gap), whose nine tracks are described in the tracker: track 1 walks 2 px a frame for twelve frames, track
3 (nucleus 7) walks 7 px a frame for six, tracks 4 and 7 are born from track 2 and do not move, tracks 2, 6, 8 and 9 are
shorter than the default four steps. The frame interval is 0.5 h, so every px/frame below is twice that in px/h.

Cases the dataset cannot hold (a step across a skipped timepoint, wells with different movies, a group of wells with
different track counts, a well with no speed, a hundred tracks) are built by hand as real ``collect.WellData``, never as a
stand-in object, with positions chosen so that the right answer and the tempting wrong one differ.
"""

from __future__ import annotations

import dataclasses
import json

import numpy as np
import pandas as pd
import pytest

from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

COLUMN = "gfp_mean_intensity"
SPEED_LINE = ("Speed and straightness: 4 of 9 tracks; 5 shorter than 2.5 h left out. "
              "Displacement: 1 track; 8 shorter than 5.0 h left out.")
LAG_LINE = "Displacement is drawn to a lag of 2.5 h, half the movie, not the 10.0 h asked for."
MARKS = ("Bar: the mean of the wells' medians, ± SD across wells (n = 1). Large points: wells. Small points: single "
         "tracks; n is the number of tracks.")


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


def _page(qtbot, tmp_path, drift=None, **kwargs):
    kwargs.setdefault("wells", ("A01",))
    kwargs.setdefault("fovs", ("001",))
    kwargs.setdefault("gap_fov", None)
    ds = build_tracked_dataset(tmp_path / "ds", **kwargs)
    if drift is not None:                                    # the record says whether the step corrected drift
        for path in (ds.out_dir / "tracks").glob("*_record.json"):
            record = json.loads(path.read_text())
            record["provenance"]["drift_correction"] = drift
            path.write_text(json.dumps(record))
    return build_page(qtbot, "Tracking", ds.out_dir)[0]


def _show(qtbot, ctx, *wells, **settings):
    """Select *wells*, open the Motility view with the given settings and wait for the collection that follows."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller

    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"]
    st.view = "motility"
    for name, value in settings.items():
        setattr(st, name, value)
    ctx.state.selection.selected_wells = set(wells)
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and set(wells) <= set(st.data), timeout=10000)
    return st


def _well(ctx, well="A01"):
    from review.features.tracking import collect

    return collect.collect_wells(ctx, [well], COLUMN)[well]


def _fig(ctx):
    return ctx.widgets.get("_tr_fig")


def _caption(ctx) -> list[str]:
    """The caption's lines in order, each unwrapped to one line (the figure breaks a line to its own width)."""
    texts = sorted((t for t in _fig(ctx).texts if (t.get_gid() or "").startswith("caption:")),
                   key=lambda t: t.get_gid())
    return [" ".join(t.get_text().split()) for t in texts]


def _lines(ctx):
    return {a.get_gid(): a for ax in _fig(ctx).axes for a in ax.get_lines() if a.get_gid()}


def _made_well(tracks, *, n=12, hours_per_frame=0.5, drift=True, pixel=None, tokens=None, excluded=()):
    """A usable ``WellData`` of hand-made *tracks*: ``{track_id: [(index, row, col), …]}`` in corrected pixels.

    ``step_px`` is the distance from the track's previous cell (missing for its first), ``straightness`` the table's
    net over path of the counted steps (missing for a track that did not move), ``steps`` last index minus first.
    *excluded* is ``(track_id, index)`` cells that are not included.
    """
    from review.domain.track_time import Interval
    from review.features.tracking import collect, units_compute

    tokens = tuple(tokens) if tokens is not None else tuple(f"t{i}" for i in range(n))
    cells, rows = [], []
    for tid, points in tracks.items():
        steps = [None] + [float(np.hypot(b[1] - a[1], b[2] - a[2])) for a, b in zip(points, points[1:])]
        adjacent = [False] + [b[0] - a[0] == 1 for a, b in zip(points, points[1:])]
        for (i, r, c), s in zip(points, steps):
            cells.append({"fov": "001", "timepoint": tokens[i], "index": i, "nucleus_id": tid, "track_id": tid,
                          "corrected_row_px": float(r), "corrected_col_px": float(c),
                          "step_px": np.nan if s is None else round(s, 3), "included": (tid, i) not in excluded,
                          "value": 1.0})
        path = sum(s for s, ok in zip(steps, adjacent) if ok)
        net = float(np.hypot(points[-1][1] - points[0][1], points[-1][2] - points[0][2]))
        all_in = all((tid, i) not in excluded for i, _r, _c in points)
        rows.append({"fov": "001", "track_id": tid, "first_timepoint": tokens[points[0][0]],
                     "steps": points[-1][0] - points[0][0], "any_included": True, "all_included": all_in,
                     "straightness": net / path if path > 0 and all(adjacent[1:]) else np.nan})
    table = pd.DataFrame(rows)
    table["track_id"] = table["track_id"].astype("int64")
    table["steps"] = table["steps"].astype("Int64")
    cells = pd.DataFrame(cells)
    interval = None if hours_per_frame is None else Interval(hours_per_frame, "timepoints", False)
    return collect.WellData(
        status=collect.WellStatus("usable"), timepoints=tokens,
        hours=None if hours_per_frame is None else tuple(i * hours_per_frame for i in range(len(tokens))),
        interval=interval, units=units_compute.make_units(pixel, "", interval), drift_corrected=drift, table=table,
        cells=cells, column=COLUMN)


def _walk(speed, frames, *, start=0, row=10.0, col=0.0):
    """A track that moves *speed* pixels a frame to the right for *frames* frames from index *start*."""
    return [(start + i, row, col + speed * i) for i in range(frames)]


# ── the numbers, on J13's dataset ───────────────────────────────────────────────────────────────────────────


def test_speeds_are_the_mean_counted_step_of_the_kept_tracks_and_a_daughter_does_not_carry_its_mothers_jump(
        qtbot, tmp_path, clean_memo):
    from review.features.tracking import motility_compute as mc

    well = _well(_page(qtbot, tmp_path))
    speeds = mc.track_speeds(well, 5).to_dict()
    # tracks 4 and 7 are born from track 2, 6 px away: their first cell's step is that jump and belongs to no path
    assert speeds == {1: 2.0, 3: 7.0, 4: 0.0, 7: 0.0}
    assert mc.median_or_none(mc.track_speeds(well, 5)) == 1.0
    shown, label = mc.display_speeds(mc.track_speeds(well, 5), well.units)
    assert (label, shown.median()) == ("Speed (px/h)", 2.0)               # 1.0 px a frame at 0.5 h a frame


def test_straightness_is_the_tables_for_kept_tracks_that_moved(qtbot, tmp_path, clean_memo):
    from review.features.tracking import motility_compute as mc

    well = _well(_page(qtbot, tmp_path))
    assert mc.track_straightness(well, 5).to_dict() == {1: 1.0, 3: 1.0}   # 4 and 7 did not move: not computed, not 0


def test_a_track_shorter_than_the_box_is_left_out_and_counted(qtbot, tmp_path, clean_memo):
    from review.features.tracking import motility_compute as mc

    well = _well(_page(qtbot, tmp_path))
    seen, kept = mc.kept_tracks(well, 5)
    assert (len(seen), sorted(kept["track_id"])) == (9, [1, 3, 4, 7])
    assert sorted(mc.track_speeds(well, 0).index) == [1, 2, 3, 4, 6, 7, 8, 9]    # track 5 is one cell: no step at all


def test_a_one_frame_track_is_kept_only_by_a_box_of_zero(qtbot, tmp_path, clean_memo):
    """Track 5 is one cell: it has no speed. A box of 1 frame (0.5 h here) or more must not keep it, as in Traces; a box
    of 0 is "no filter" and keeps it, which is how a lone cell is drawn as a mark."""
    from review.features.tracking import motility_compute as mc

    well = _well(_page(qtbot, tmp_path))
    assert sorted(mc.kept_tracks(well, 0)[1]["track_id"]) == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    for box in (1, 2):
        seen, kept = mc.kept_tracks(well, box)
        assert (len(seen), sorted(kept["track_id"])) == (9, [1, 2, 3, 4, 6, 7, 8, 9]), box
    units = mc.page_units({"A01": well}, in_hours=True)
    found, count = mc.paths({"A01": well}, [("A01", ["A01"])], units, min_steps=1)
    assert count == {"A01": 8} and 5 not in {k[1] for k in (p.key for p in found["A01"])}


def test_displacement_uses_only_the_tracks_the_second_box_keeps_and_is_four_sixteen_thirty_six(qtbot, tmp_path,
                                                                                               clean_memo):
    from review.features.tracking import motility_compute as mc

    well = _well(_page(qtbot, tmp_path))
    msd = mc.well_msd(well, 10, 20)
    assert msd["lag"].tolist() == [1, 2, 3, 4, 5]                          # twenty asked, half of twelve frames drawn
    assert msd["msd_px2"].tolist()[:3] == [4.0, 16.0, 36.0]               # track 1 alone, 2 px a frame
    assert msd["n_tracks"].tolist() == [1] * 5                              # kept in the data, not drawn
    assert mc.well_msd(well, 5, 20)["n_tracks"].tolist()[0] == 4          # tracks 1, 3, 4 and 7


def test_the_lag_is_never_beyond_half_the_movie_and_never_below_one():
    from review.features.tracking import motility_compute as mc

    well = _made_well({1: _walk(1.0, 12)})
    assert [mc.effective_lag(well, asked) for asked in (20, 5, 3, 1)] == [5, 5, 3, 1]
    short = _made_well({1: _walk(1.0, 2)}, n=2)
    assert mc.effective_lag(short, 20) == 1                                # (2 - 1) // 2 is 0: at least one frame


def test_the_path_of_track_one_ends_two_pixels_a_frame_to_the_right_of_its_start(qtbot, tmp_path, clean_memo):
    from review.features.tracking import motility_compute as mc

    well = _well(_page(qtbot, tmp_path))
    units = mc.page_units({"A01": well}, in_hours=True)
    found, kept = mc.paths({"A01": well}, [("A01", ["A01"])], units, min_steps=5)
    by_key = {p.key: p for p in found["A01"]}
    one = by_key[("A01", 1)]
    assert (one.x[-1], one.y[-1], len(one.x), one.pieces) == (22.0, 0.0, 12, 1)    # (30, 8) if not moved to its start
    assert (one.x[0], one.y[0]) == (0.0, 0.0) and one.timepoints[0] == "00h00m"
    assert kept == {"A01": 4} and sorted(k[1] for k in by_key) == [1, 3, 4, 7]
    three = by_key[("A01", 3)]                                            # nucleus 7: up the image, row 40 down to 5
    assert (three.x[-1], three.y[-1]) == (0.0, -35.0)


def test_an_excluded_cell_mid_track_leaves_the_speed_gives_no_straightness_and_breaks_the_path(qtbot, tmp_path,
                                                                                              clean_memo):
    from review.features.tracking import motility_compute as mc

    well = _well(_page(qtbot, tmp_path))
    cells = well.cells.copy()
    mine = (cells["track_id"] == 1) & (cells["index"] == 5)
    cells.loc[mine, "included"] = False
    # the steps into and out of the excluded cell would make 2.0 into something else if they were counted
    cells.loc[(cells["track_id"] == 1) & cells["index"].isin([5, 6]), "step_px"] = 100.0
    table = well.table.copy()
    table.loc[table["track_id"] == 1, "all_included"] = False
    edited = dataclasses.replace(well, cells=cells, table=table)
    counted = mc.counted_steps(edited.cells)
    assert int(counted[counted["track_id"] == 1]["counted"].sum()) == 9      # eleven steps, two touch the excluded cell
    assert mc.track_speeds(edited, 5).to_dict()[1] == 2.0
    assert 1 not in mc.track_straightness(edited, 5) and 3 in mc.track_straightness(edited, 5)
    units = mc.page_units({"A01": edited}, in_hours=True)
    found, _kept = mc.paths({"A01": edited}, [("A01", ["A01"])], units, min_steps=5)
    path = {p.key: p for p in found["A01"]}[("A01", 1)]
    assert (path.pieces, int(np.isfinite(path.x).sum())) == (2, 11)          # two pieces, the excluded cell not drawn
    assert path.x[-1] == 22.0                                                # still measured from the track's own start


def test_a_track_that_loses_its_excluded_cell_is_still_counted_and_one_with_no_included_cell_is_not(qtbot, tmp_path,
                                                                                                   clean_memo):
    from review.features.tracking import motility_compute as mc

    well = _well(_page(qtbot, tmp_path))
    table = well.table.copy()
    table.loc[table["track_id"] == 3, "any_included"] = False
    seen, kept = mc.kept_tracks(dataclasses.replace(well, table=table), 5)
    assert (len(seen), sorted(kept["track_id"])) == (8, [1, 4, 7])


# ── the numbers, on hand-made wells ─────────────────────────────────────────────────────────────────────────


def test_a_step_across_a_skipped_timepoint_is_not_counted_in_a_speed_nor_a_path():
    from review.features.tracking import motility_compute as mc

    # indices 0, 1, 3: the step from 1 to 3 is 50 px and spans a skipped timepoint (a link made after a correction)
    well = _made_well({1: [(0, 0.0, 0.0), (1, 0.0, 2.0), (3, 0.0, 52.0), (4, 0.0, 54.0)]})
    assert mc.track_speeds(well, 0).to_dict() == {1: 2.0}                   # two counted steps of 2, not (2 + 50 + 2) / 3
    assert mc.track_straightness(well, 0).empty                              # net 54 over a path of 4 describes nothing
    found, _kept = mc.paths({"A": well}, [("G", ["A"])], mc.page_units({"A": well}, in_hours=True), min_steps=0)
    path = found["G"][0]
    assert (path.pieces, path.x[~np.isnan(path.x)].tolist()) == (2, [0.0, 2.0, 52.0, 54.0])


def test_a_track_with_no_counted_step_has_no_speed_and_a_well_with_none_has_none_not_zero():
    from review.features.tracking import motility_compute as mc

    still = _made_well({1: [(0, 0.0, 0.0), (1, 0.0, 0.0), (2, 0.0, 0.0), (3, 0.0, 0.0)]})        # moves 0 px: speed 0
    assert mc.track_speeds(still, 0).to_dict() == {1: 0.0}
    one_cell = _made_well({1: [(0, 0.0, 0.0)], 2: [(5, 3.0, 3.0)]})
    assert mc.track_speeds(one_cell, 0).empty
    assert mc.median_or_none(mc.track_speeds(one_cell, 0)) is None
    data = mc.collect_motility({"A": one_cell}, [("A", ["A"])], min_steps=0, msd_min_steps=0, max_lag_steps=3)
    assert data.speed_median["A"] is None and data.speed_value["A"] == (None, None, 0)


def test_a_groups_speed_is_the_mean_of_its_wells_medians_and_not_a_pool_of_tracks():
    from review.features.tracking import motility_compute as mc

    x = _made_well({1: _walk(2.0, 8)})                                        # one track at 2 px a frame
    y = _made_well({i: _walk(6.0, 8, row=10.0 * i) for i in range(1, 11)})  # ten tracks at 6 px a frame
    data = mc.collect_motility({"X": x, "Y": y}, [("G", ["X", "Y"])], min_steps=0, msd_min_steps=0, max_lag_steps=3)
    mean, sd, n = data.speed_value["G"]                                    # 4 px/h and 12 px/h at 0.5 h a frame
    assert (round(mean, 6), n) == (8.0, 2), "the pooled median of the eleven tracks would be 12.0 px/h"
    assert round(sd, 6) == round(32 ** 0.5, 6)                               # the sample SD of the two wells' medians
    assert (data.n_speed["G"], data.n_straightness["G"]) == (11, 11)


def test_a_group_of_wells_with_different_movies_matches_the_displacement_on_the_lags_every_well_has():
    from review.features.tracking import motility_compute as mc

    # X has twelve frames (lags up to 5), Y has six (lags up to 2): the group's curve has lags 1 and 2 only, as the mean
    x = _made_well({1: _walk(2.0, 12)}, hours_per_frame=0.5)                    # msd lag 1 is 4, lag 2 is 16
    y = _made_well({1: _walk(4.0, 6)}, n=6, hours_per_frame=0.5)                # msd lag 1 is 16, lag 2 is 64
    data = mc.collect_motility({"X": x, "Y": y}, [("G", ["X", "Y"])], min_steps=0, msd_min_steps=0, max_lag_steps=10)
    lag, msd = data.msd_curve["G"]
    assert (lag.tolist(), msd.tolist()) == ([0.5, 1.0], [10.0, 40.0])           # in hours: lags of 1 and 2 frames
    assert data.lag_steps == (2, 10) and data.lag_capped()


def test_every_wells_value_is_in_the_pages_unit_whatever_the_wells_know():
    from review.features.tracking import motility_compute as mc

    known = _made_well({1: _walk(2.0, 8)}, pixel=0.5, hours_per_frame=0.5)
    pixels = _made_well({1: _walk(2.0, 8)}, hours_per_frame=0.5)               # no pixel size
    both = mc.collect_motility({"K": known, "P": pixels}, [("G", ["K", "P"])], min_steps=0, msd_min_steps=0,
                               max_lag_steps=3)
    assert (both.speed_label, both.length_unit) == ("Speed (px/h)", "px")      # one wrong label would be µm/h
    assert both.speed_median == {"K": 4.0, "P": 4.0}
    alone = mc.collect_motility({"K": known}, [("K", ["K"])], min_steps=0, msd_min_steps=0, max_lag_steps=3)
    assert (alone.speed_label, alone.speed_median["K"]) == ("Speed (µm/h)", 2.0)    # 2 px * 0.5 µm / 0.5 h
    frames = mc.collect_motility({"K": known}, [("K", ["K"])], min_steps=0, msd_min_steps=0, max_lag_steps=3,
                                 in_hours=False)
    assert (frames.speed_label, frames.speed_median["K"]) == ("Speed (µm/frame)", 1.0)


def test_paths_are_sampled_like_the_traces_lines_the_same_on_a_redraw_and_the_focus_is_added():
    from review.features.tracking import motility_compute as mc

    well = _made_well({i: _walk(1.0, 6, row=float(i)) for i in range(1, 101)})
    units = mc.page_units({"A": well}, in_hours=True)
    groups = [("G", ["A"])]
    first, kept = mc.paths({"A": well}, groups, units, min_steps=0)
    again, _k = mc.paths({"A": well}, groups, units, min_steps=0)
    assert (len(first["G"]), kept["G"]) == (60, 100)
    assert [p.key for p in first["G"]] == [p.key for p in again["G"]]
    assert [p.key for p in first["G"]] != [("A", i) for i in range(1, 61)]    # a sample, not the first sixty
    missing = next(i for i in range(1, 101) if ("A", i) not in {p.key for p in first["G"]})
    focused, _k = mc.paths({"A": well}, groups, units, min_steps=0, focus=("A", missing))
    assert len(focused["G"]) == 61 and ("A", missing) in {p.key for p in focused["G"]}
    assert mc.collect_motility({"A": well}, groups, min_steps=0, msd_min_steps=0, max_lag_steps=2).sampled()


def test_two_fields_and_a_gap_give_the_same_tracks_in_every_panel(qtbot, tmp_path, clean_memo):
    from review.features.tracking import motility_compute as mc

    ctx = _page(qtbot, tmp_path, fovs=("001", "002"), gap_fov="002")
    well = _well(ctx)
    speeds = mc.track_speeds(well, 5)
    fields = well.table.set_index("track_id")["fov"].astype(str)
    by_field = {f: sorted(float(v) for t, v in speeds.items() if fields[int(t)] == f) for f in ("001", "002")}
    # field 002's nucleus 1 is two tracks (before and after the gap), each at 2 px a frame; a track that joined them would
    # count the 4 px jump across the gap as a step and give 2.2; its nucleus 4 and 8 stand still and its nucleus 7 walks 7
    assert by_field == {"001": [0.0, 0.0, 2.0, 7.0], "002": [0.0, 0.0, 2.0, 2.0, 7.0]}
    found, _kept = mc.paths({"A01": well}, [("A01", ["A01"])], mc.page_units({"A01": well}, in_hours=True), min_steps=5)
    ends = sorted((fields[p.key[1]], float(p.x[-1])) for p in found["A01"] if p.y[-1] == 0.0 and p.x[-1] > 0)
    assert ends == [("001", 22.0), ("002", 8.0), ("002", 10.0)]               # the pieces end at 5 and 4 steps of 2 px


# ── the words ───────────────────────────────────────────────────────────────────────────────────────────


def test_the_caption_omits_a_clause_that_left_nothing_out_and_says_one_well_has_no_spread():
    from review.features.tracking import caption_compute as cc

    lines = cc.motility_caption(
        cover=None, counts={"all": 3, "kept": 3, "msd_kept": 3}, short_text="2.0 h", msd_short_text="5.0 h", lag=None,
        sampled=False, max_paths=60, drift_corrected=True, bar_ns=[2, 3], one_well=True)
    assert lines[0] == "Speed and straightness: 3 of 3 tracks. Displacement: 3 tracks."
    assert lines[-1].endswith("± SD across wells (n = 2 to 3). Large points: wells. Small points: single tracks; n is "
                              "the number of tracks. One well: no spread.")


def test_the_paths_sentence_says_sampled_or_all_and_says_when_positions_are_not_drift_corrected():
    from review.features.tracking import caption_compute as cc

    def paths_line(**kw):
        args = dict(cover=None, counts={"all": 9, "kept": 9, "msd_kept": 9}, short_text="2.0 h",
                    msd_short_text="5.0 h", lag=None, sampled=False, max_paths=60, drift_corrected=True,
                    bar_ns=[1], one_well=False)
        return cc.motility_caption(**{**args, **kw})[1]

    assert paths_line(sampled=True) == (
        "Paths: 60 per group, each drawn from its own start at the cross: a random sample that stays the same on a "
        "redraw. y runs down, as in the image. Positions are drift-corrected.")
    assert paths_line() == "All paths drawn, each from its own start at the cross. y runs down, as in the image."
    assert paths_line(sampled=True, drift_corrected=False).endswith("as in the image. Positions are not drift-corrected.")
    assert paths_line(drift_corrected=False).endswith("as in the image. Positions are not drift-corrected.")
    assert cc.motility_status(cc.coverage([], {}), drift_corrected=False).split(" · ")[1] == (
        "positions are not drift-corrected")


# ── the page, through its real builder ───────────────────────────────────────────────────────────────────


def test_the_motility_page_draws_four_tracks_and_says_what_it_left_out(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01", min_steps=5)
    assert _caption(ctx) == [SPEED_LINE, LAG_LINE,
                             "All paths drawn, each from its own start at the cross. y runs down, as in the image.",
                             MARKS + " One well: no spread."]
    assert ctx.widgets.get("_tr_status").text() == (
        "1 well in 1 group · positions are drift-corrected · Click a path to follow that cell")
    speed, straight, msd, paths = _fig(ctx).axes
    assert speed.get_ylabel() == "Speed (px/h)" and straight.get_ylabel() == "Straightness (net ÷ path)"
    assert (msd.get_xlabel(), msd.get_ylabel()) == ("Lag (h)", "MSD (px²)")
    assert (paths.get_xlabel(), paths.get_ylabel()) == ("x from start (px)", "y from start (px)")
    by_gid = {ln.get_gid(): ln for ln in speed.get_lines()}
    assert sorted(g for g in by_gid if g.startswith("point:")) == ["point:A01:1", "point:A01:3", "point:A01:4",
                                                                    "point:A01:7"]
    assert by_gid["point:A01:3"].get_ydata().tolist() == [14.0]              # 7 px a frame is 14 px an hour
    assert by_gid["bar:speed:A01"].get_ydata().tolist() == [2.0, 2.0]        # the median of 4, 14, 0 and 0 px/h is 2
    assert [t.get_text() for t in speed.get_xticklabels()] == ["A01\nn = 4"]
    assert [t.get_text() for t in straight.get_xticklabels()] == ["A01\nn = 2"]
    assert sorted(ln.get_gid() for ln in paths.get_lines() if ln.get_gid().startswith("path:")) == [
        "path:A01:1", "path:A01:3", "path:A01:4", "path:A01:7"]
    assert [t.get_text() for t in paths.texts if t.get_gid() == "corner:A01"] == ["4 of 4 paths"]
    assert paths.get_ylim()[0] > paths.get_ylim()[1]                          # y runs down
    line = {ln.get_gid(): ln for ln in msd.get_lines()}["well:msd:A01"]
    assert line.get_xdata().tolist() == [0.5, 1.0, 1.5, 2.0, 2.5]
    assert line.get_ydata().tolist() == [4.0, 16.0, 36.0, 64.0, 100.0]
    assert st.hits and {h.key[0] for h in st.hits} == {"A01"}


def test_the_hits_are_a_point_per_track_in_each_column_panel_and_a_path_with_its_timepoints(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01", min_steps=5)
    singles = [h for h in st.hits if len(h.xy_data) == 1]
    first = {1: "00h00m", 3: "00h00m", 4: "00h00m", 7: "02h00m"}              # track 7 is born at index 4
    assert sorted((h.key[1], h.timepoints) for h in singles) == sorted(
        [(t, (first[t],)) for t in (1, 3, 4, 7)] + [(t, (first[t],)) for t in (1, 3)])   # four speeds, two straightnesses
    path = next(h for h in st.hits if h.key == ("A01", 1) and len(h.xy_data) > 1)
    assert path.xy_data.shape == (12, 2) and path.xy_data[-1].tolist() == [22.0, 0.0]
    assert path.timepoints[0] == "00h00m" and path.timepoints[-1] == "05h30m"


def test_the_two_shortest_track_boxes_and_the_lag_box_are_in_hours_store_steps_and_redraw_without_collecting(
        qtbot, tmp_path, clean_memo, monkeypatch):
    from ui.controls import spec as k

    from review.features.tracking import collect, controller, controls

    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01")
    store = controls.TrackingStore(ctx)
    assert [s.label_for(store) for s in controls.SPECS if s.place.home == k.BAND and s.visible(store)] == [
        "Shortest track (h)", "Shortest for displacement (h)", "Displacement up to\u00a0(h)"]
    shortest = ctx.widgets.get("_tr_min_steps_spin")
    displacement = ctx.widgets.get("_tr_msd_min_steps_spin")
    lag = ctx.widgets.get("_tr_max_lag_steps_spin")
    assert (shortest.value(), displacement.value(), lag.value()) == (2.0, 5.0, 10.0)
    assert lag.minimum() == 0.5                                            # one frame, in the box's own unit
    calls = []
    real = collect.collect_wells
    monkeypatch.setattr(collect, "collect_wells", lambda *a, **kw: calls.append(a) or real(*a, **kw))
    displacement.setValue(1.0)                                             # 1 h at 0.5 h a frame: 2 steps
    lag.setValue(1.0)
    shortest.setValue(0.0)
    assert (st.msd_min_steps, st.max_lag_steps, st.min_steps) == (2, 2, 0) and calls == []
    caption = _caption(ctx)
    assert caption[0] == ("Speed and straightness: 9 of 9 tracks. Displacement: 8 tracks; 1 shorter than 1.0 h left out.")
    assert not any(line.startswith("Displacement is drawn") for line in caption)     # one hour is under half the movie
    msd = {ln.get_gid(): ln for ln in _fig(ctx).axes[2].get_lines()}["well:msd:A01"]
    assert msd.get_xdata().tolist() == [0.5, 1.0]
    controller.set_view(ctx, "traces")
    assert shortest.isVisibleTo(ctx.window) and not displacement.isVisibleTo(ctx.window)
    assert not lag.isVisibleTo(ctx.window)
    ctx.widgets.get("_tr_binder").write("max_lag_steps", 0.1)               # less than a frame is the frame, never 0
    assert st.max_lag_steps == 1


def test_a_movie_with_no_interval_has_its_speeds_lags_and_boxes_in_frames(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.domain import track_time

    monkeypatch.setattr(track_time, "frame_interval", lambda *a, **k: None)
    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01", min_steps=5)
    speed, _straight, msd, _paths = _fig(ctx).axes
    assert speed.get_ylabel() == "Speed (px/frame)" and (msd.get_xlabel(), msd.get_ylabel()) == ("Lag (frames)", "MSD (px²)")
    assert {ln.get_gid(): ln for ln in speed.get_lines()}["bar:speed:A01"].get_ydata().tolist() == [1.0, 1.0]
    assert _caption(ctx)[0] == ("Speed and straightness: 4 of 9 tracks; 5 shorter than 5 frames left out. "
                                "Displacement: 1 track; 8 shorter than 10 frames left out.")
    assert _caption(ctx)[1] == "Displacement is drawn to a lag of 5 frames, half the movie, not the 20 frames asked for."
    assert ctx.widgets.get("_tr_max_lag_steps_spin").decimals() == 0
    assert ctx.widgets.get("_tr_max_lag_steps_spin").minimum() == 1
    assert st.max_lag_steps is None


def test_a_record_that_did_not_correct_drift_says_so_in_the_status_and_the_caption(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, drift=False)
    _show(qtbot, ctx, "A01")
    assert "positions are not drift-corrected" in ctx.widgets.get("_tr_status").text()
    assert "drift-corrected" not in ctx.widgets.get("_tr_status").text().replace("not drift-corrected", "")
    assert _caption(ctx)[2].endswith("y runs down, as in the image. Positions are not drift-corrected.")


def test_a_failed_well_is_named_first_and_the_other_is_drawn(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"), failed=("B01",))
    _show(qtbot, ctx, "A01", "B01", min_steps=5)
    lines = _caption(ctx)
    assert lines[0] == "1 of 2 selected wells are not drawn: B01 (tracking failed (out of memory))."
    assert lines[1] == SPEED_LINE
    assert ctx.widgets.get("_tr_status").text().startswith("1 of 2 selected wells in 2 groups · positions are drift")
    assert [t.get_text() for t in _fig(ctx).axes[0].get_xticklabels()] == ["A01\nn = 4"]


def test_a_view_with_nothing_to_draw_clears_the_status_and_lets_the_card_go(qtbot, tmp_path, clean_memo):
    from review.features.tracking import controller

    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01")
    canvas = ctx.widgets.get("_tr_canvas")
    assert canvas.property("trHeightPinned") and canvas.minimumHeight() > 700       # nine inches and more, pinned
    assert ctx.widgets.get("_tr_status").text()
    ctx.state.selection.selected_wells = set()
    controller.tr_on_selection_changed(ctx)
    assert ctx.widgets.get("_tr_status").text() == "" and st.summary == ""
    assert not canvas.property("trHeightPinned") and canvas.minimumHeight() == 0
    assert _fig(ctx).axes == []                                                      # the old drawing is not left behind
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: ctx.widgets.get("_tr_status").text() != "", timeout=10000)
    assert canvas.property("trHeightPinned")
    controller.set_view(ctx, "table")      # the Table never pins; a narrow Traces figure does (stacked panels)
    assert not canvas.property("trHeightPinned") and canvas.minimumHeight() == 0


def test_the_pinned_height_is_in_logical_pixels_on_a_screen_with_a_device_pixel_ratio(qtbot, tmp_path, clean_memo,
                                                                                    monkeypatch):
    from review.features.tracking import controller

    ctx = _page(qtbot, tmp_path)
    _show(qtbot, ctx, "A01")
    canvas = ctx.widgets.get("_tr_canvas")
    plain = canvas.minimumHeight()
    monkeypatch.setattr(type(canvas), "device_pixel_ratio", property(lambda self: 2.0), raising=False)
    controller.tr_redraw(ctx)
    assert 0 <= 2 * canvas.minimumHeight() - plain <= 2                              # the same inches, half the pixels


def test_a_narrow_figure_stacks_its_three_column_panels_and_a_wide_one_puts_them_in_a_row():
    from matplotlib.figure import Figure

    from review.features.tracking import motility_compute as mc
    from review.features.tracking import renderer

    well = _made_well({1: _walk(2.0, 12)})
    groups = [("G", ["A"])]
    data = mc.collect_motility({"A": well}, groups, min_steps=0, msd_min_steps=0, max_lag_steps=3)
    labels = renderer.MotilityLabels(y_speed="Speed (px/h)", x_lag="Lag (h)", y_msd="MSD (px²)", x_path="x", y_path="y",
                                     caption=("one", "two"))
    heights = {}
    for width in (4.5, 10.0):
        fig = Figure(figsize=(width, 6.0))
        renderer.draw_motility(fig, data, groups, colours={"G": "#112233"}, labels=labels)
        # A narrow figure writes the unit in each title ("Speed (px/h)") instead of turning a label on its side.
        top = [ax for ax in fig.axes if ax.get_title(loc="left").startswith(("Speed", "Straightness", "Displacement"))]
        lefts = {round(ax.get_position().x0, 3) for ax in top}
        heights[width] = renderer.motility_height(fig, labels.caption, 1)
        assert len(lefts) == (1 if width == 4.5 else 3)
        assert all(ax.get_position().x1 <= 1.0 and ax.get_position().y0 >= 0.0 for ax in fig.axes)
    assert heights[4.5] > heights[10.0] + 4.0                                          # two more rows of panels


def test_a_group_of_two_wells_draws_a_whisker_and_the_well_with_no_speed_is_the_words_not_a_point(qtbot):
    from matplotlib.figure import Figure

    from review.features.tracking import motility_compute as mc
    from review.features.tracking import renderer

    x = _made_well({1: _walk(2.0, 8)})
    y = _made_well({1: _walk(6.0, 8), 2: _walk(6.0, 8, row=20.0)})
    z = _made_well({1: [(0, 0.0, 0.0)], 2: [(3, 5.0, 5.0)]})                          # two cells of no step: no speed
    groups = [("G", ["X", "Y"]), ("Solo", ["Z"])]
    data = mc.collect_motility({"X": x, "Y": y, "Z": z}, groups, min_steps=0, msd_min_steps=0, max_lag_steps=3)
    fig = Figure(figsize=(10, 8))
    labels = renderer.MotilityLabels(y_speed="Speed (px/h)", x_lag="Lag (h)", y_msd="MSD (px²)", x_path="x", y_path="y",
                                     caption=("c",))
    hits = renderer.draw_motility(fig, data, groups, colours={"G": "#112233", "Solo": "#445566"}, labels=labels)
    speed = fig.axes[0]
    drawn = {ln.get_gid(): ln for ln in speed.get_lines()}
    assert drawn["bar:speed:G"].get_ydata().tolist() == [8.0, 8.0]                    # 4 and 12 px/h: the mean of medians
    low, high = drawn["whisker:speed:G"].get_ydata()[:2]
    assert (round(low, 6), round(high, 6)) == (round(8 - 32 ** 0.5, 6), round(8 + 32 ** 0.5, 6))   # one SD of the wells
    assert "bar:speed:Solo" not in drawn and "well:speed:Z" not in drawn              # nothing at 0 for Z
    assert [t.get_text() for t in speed.texts if t.get_gid() == "none:speed:Z"] == ["no speed"]
    ys = sorted(h.key for h in hits if len(h.xy_data) == 1 and h.key[0] == "Y")
    assert ys == [("Y", 1), ("Y", 1), ("Y", 2), ("Y", 2)]                            # a point in each of the two panels
    assert not [h for h in hits if h.key[0] == "Z" and h.ax in fig.axes[:2]]         # no point in the column panels


def test_a_group_says_no_spread_when_the_value_drawn_is_one_wells_whatever_the_groups_size():
    from review.features.tracking import motility_compute as mc

    walks = _made_well({1: _walk(2.0, 8)})
    nothing = _made_well({1: [(0, 0.0, 0.0)], 2: [(3, 5.0, 5.0)]})                    # tracks of no step: no speed
    only_one = mc.collect_motility({"X": walks, "Z": nothing}, [("G", ["X", "Z"])], min_steps=0, msd_min_steps=0,
                                   max_lag_steps=3)
    assert len(only_one.group_wells["G"]) == 2 and only_one.speed_value["G"][2] == 1
    assert only_one.one_well() is True                                                # two wells, one value in two panels
    both = mc.collect_motility({"X": walks, "Y": _made_well({1: _walk(6.0, 8)})}, [("G", ["X", "Y"])], min_steps=0,
                               msd_min_steps=0, max_lag_steps=3)
    assert both.one_well() is False
    alone = mc.collect_motility({"X": walks}, [("X", ["X"])], min_steps=0, msd_min_steps=0, max_lag_steps=3)
    assert alone.one_well() is True


def test_the_focused_path_is_added_to_a_sample_and_drawn_last_in_the_focus_colour_with_its_name():
    from matplotlib.figure import Figure

    from review.features.tracking import motility_compute as mc
    from review.features.tracking import renderer
    from ui import theme

    well = _made_well({i: _walk(1.0, 6, row=float(i)) for i in range(1, 101)})
    groups = [("G", ["A"])]
    sample = mc.collect_motility({"A": well}, groups, min_steps=0, msd_min_steps=0, max_lag_steps=2).paths["G"]
    missing = next(i for i in range(1, 101) if ("A", i) not in {p.key for p in sample})
    data = mc.collect_motility({"A": well}, groups, min_steps=0, msd_min_steps=0, max_lag_steps=2, focus=("A", missing))
    fig = Figure(figsize=(10, 8), facecolor=theme.Colors.plot_bg)     # a bare figure reads its theme from its ground
    labels = renderer.MotilityLabels(y_speed="s", x_lag="l", y_msd="m", x_path="x", y_path="y", caption=("c",))
    renderer.draw_motility(fig, data, groups, colours={"G": "#112233"}, labels=labels, focus=("A", missing))
    paths = fig.axes[3]
    assert [t.get_text() for t in paths.texts if t.get_gid() == "corner:G"] == ["61 of 100 paths"]
    drawn = {ln.get_gid(): ln for ln in paths.get_lines()}
    assert drawn[f"focus:A:{missing}"].get_color() == theme.Colors.focused_cell
    assert f"path:A:{missing}" not in drawn                                           # not drawn twice
    assert [a.get_text() for a in paths.texts if a.get_text() == f"A · #{missing}"] == [f"A · #{missing}"]


def test_one_well_without_an_interval_puts_every_drawn_well_in_frames_not_hours(monkeypatch):
    from types import SimpleNamespace

    from review.features.tracking import _motility_page, collect, controller
    from review.features.tracking import motility_compute as mc

    timed = _made_well({1: _walk(2.0, 8)}, hours_per_frame=0.5)
    untimed = _made_well({1: _walk(2.0, 8)}, hours_per_frame=None)
    wells = {"T": timed, "U": untimed}
    assert controller._hours_known(wells, ["T", "U"]) is False                         # what the page tells the plan
    units = mc.page_units(wells, in_hours=False)
    assert [(units[w].time, units[w].hours_per_frame) for w in ("T", "U")] == [("frame", None), ("frame", None)]
    asked = {}

    class Stop(Exception):
        pass

    def spy(*args, **kwargs):
        asked.update(kwargs)
        raise Stop

    monkeypatch.setattr(mc, "collect_motility", spy)
    store = SimpleNamespace(min_steps=0, msd_min_steps=0, max_lag_steps=3, interval_hours=0.5)
    with pytest.raises(Stop):
        _motility_page.plan_motility(None, SimpleNamespace(data=wells, focus=None), store,
                                     [collect.Group("G", "#112233", ("T", "U"))], None, hours_known=False)
    assert asked["in_hours"] is False                                                  # True would draw T in hours, U in frames


# ── the fix round: the layout, the focus, the words ─────────────────────────────────────────────────────────

LONG_NAMES = ("Wild type untreated 1", "Knockout treated drug 2", "Rescue construct clone 3")     # about 20 characters


def _heading_for(speed, sx, sy, frames, row=40.0, col=40.0):
    return [(i, row + sy * speed * i, col + sx * speed * i) for i in range(frames)]


def _layout_data(*, names=LONG_NAMES, frames=9, alike=False):
    """Three groups of two wells of tracks that go every way; the last well's tracks are too short for a displacement."""
    from review.features.tracking import motility_compute as mc

    wells, groups = {}, []
    for gi, name in enumerate(names):
        members = []
        for wi in range(2):
            well = f"{'ABC'[gi]}0{wi + 1}"
            short = well == "C02"
            tracks = {t + 1: _heading_for(0.6 + 0.35 * t + (0 if alike else gi), (-1) ** t, (-1) ** (t // 2), 4 if short else frames,
                                           row=30.0 + 9 * t, col=20.0 + 7 * t) for t in range(6)}
            wells[well] = _made_well(tracks, n=12)
            members.append(well)
        groups.append((name, members))
    data = mc.collect_motility(wells, groups, min_steps=2, msd_min_steps=5, max_lag_steps=4)
    return wells, groups, data


def _layout_labels(names=LONG_NAMES):
    from review.features.tracking import renderer

    return renderer.MotilityLabels(
        y_speed="Speed (µm/h)", x_lag="Lag (h)", y_msd="MSD (µm²)", x_path="x from start (µm)",
        y_path="y from start (µm)", caption=("Speed and straightness: 36 of 36 tracks. Displacement: 30 tracks.",
                                              "All paths drawn, each from its own start at the cross.",
                                              "Bar: the mean of the wells' medians (n = 2)."),
        speed_notes={n: "n = 12" for n in names}, straightness_notes={n: "n = 12" for n in names},
        group_lines={names[1]: "drawn from 1 of 2 wells"})


def _drawn_figure(width_in, *, names=LONG_NAMES, focus=None, alike=False):
    from matplotlib.figure import Figure

    from review.features.tracking import renderer

    _wells, groups, data = _layout_data(names=names, alike=alike)
    labels = _layout_labels(names)
    fig = Figure(figsize=(width_in, 8.0), dpi=100)
    fig.set_size_inches(width_in, renderer.motility_height(fig, labels.caption, len(groups)))
    colours = {n: c for n, c in zip(names, ("#1b9e77", "#d95f02", "#7570b3"))}
    renderer.draw_motility(fig, data, groups, colours=colours, labels=labels, focus=focus)
    return fig, data


def _texts(fig):
    """Every text the figure draws and its extent in pixels; a tick label counts when its tick is in view."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.text import Text

    FigureCanvasAgg(fig).draw()
    renderer = fig.canvas.get_renderer()
    ticks, kept = set(), []
    for ax in fig.axes:
        for axis in (ax.xaxis, ax.yaxis):
            low, high = sorted(axis.get_view_interval())
            for tick in axis.get_major_ticks():
                ticks.update((id(tick.label1), id(tick.label2)))
                if low - 1e-9 <= tick.get_loc() <= high + 1e-9 and tick.label1.get_visible() and tick.label1.get_text():
                    kept.append(tick.label1)
    kept += [t for t in fig.findobj(Text) if id(t) not in ticks and t.get_visible() and t.get_text().strip()]
    return [(t, t.get_window_extent(renderer)) for t in kept]


def _outside(fig):
    width, height = fig.bbox.width, fig.bbox.height
    return [(t.get_text(), [round(v) for v in b.extents]) for t, b in _texts(fig)
            if b.x0 < -0.5 or b.y0 < -0.5 or b.x1 > width + 0.5 or b.y1 > height + 0.5]


def _touching(fig):
    boxes = _texts(fig)
    return [(a.get_text(), b.get_text()) for i, (a, ba) in enumerate(boxes) for b, bb in boxes[i + 1:]
            if min(ba.x1, bb.x1) - max(ba.x0, bb.x0) > 1 and min(ba.y1, bb.y1) - max(ba.y0, bb.y0) > 1]


def test_on_a_phone_every_text_is_inside_the_figure_and_the_paths_are_one_column_of_squares():
    fig, data = _drawn_figure(4.32)
    assert _outside(fig) == []
    paths = [ax for ax in fig.axes if ax.get_gid() is None and ax.get_title(loc="left").startswith("Paths")]
    assert len(paths) == 3
    assert len({round(ax.get_position().x0, 3) for ax in paths}) == 1                 # one column, not two
    for ax in paths:
        width, height = ax.get_position().width * fig.get_figwidth(), ax.get_position().height * fig.get_figheight()
        assert abs(width - height) < 0.01                                              # the cell is the equal-aspect box
    rows = sorted(ax.get_position().y0 for ax in paths)
    assert all(rows[i + 1] - rows[i] > paths[0].get_position().height for i in range(2))   # one above the next


def test_on_a_desk_with_long_group_names_no_two_texts_touch_and_all_are_inside():
    fig, _data = _drawn_figure(10.0)
    assert _outside(fig) == []
    assert _touching(fig) == []


def test_on_a_phone_with_long_group_names_no_two_texts_touch():
    fig, _data = _drawn_figure(4.32)
    assert _touching(fig) == []


def test_groups_whose_curves_end_together_still_have_names_that_do_not_touch():
    fig, data = _drawn_figure(10.0, alike=True)
    ends = [data.msd_curve[n][1][-1] for n in LONG_NAMES]
    assert max(ends) - min(ends) < 0.01 * max(ends)                                   # one height for three names
    assert _touching(fig) == [] and _outside(fig) == []


def test_the_displacement_names_each_group_at_its_curve_in_its_colour_wrapped_and_the_well_with_no_curve_in_a_note():
    fig, data = _drawn_figure(10.0)
    msd = fig.axes[2]
    ends = {t.get_gid(): t for t in msd.texts if (t.get_gid() or "").startswith("end:msd:")}
    assert sorted(ends) == sorted(f"end:msd:{n}" for n in LONG_NAMES)
    assert ends[f"end:msd:{LONG_NAMES[2]}"].get_text().splitlines()[-1] == "mean of 1 of 2 wells"   # C02 has no curve
    assert not any("mean of" in ends[f"end:msd:{n}"].get_text() for n in LONG_NAMES[:2])
    assert all(len(line) <= 14 for t in ends.values() for line in t.get_text().splitlines()[:-1] or ["x"])
    none = [t for t in msd.texts if t.get_gid() == "none:msd"]
    assert [t.get_text() for t in none] == ["C02: no displacement"]
    assert data.msd["C02"] is None


def test_the_focused_track_is_drawn_in_the_focus_colour_in_every_panel():
    from ui import theme

    fig, _data = _drawn_figure(10.0, focus=("B01", 3))
    speed, straight, msd, *rest = fig.axes
    for ax, kind in ((speed, "speed"), (straight, "straightness")):
        drawn = {ln.get_gid(): ln for ln in ax.get_lines()}
        assert f"focus:{kind}:B01:3" in drawn
        assert drawn[f"focus:{kind}:B01:3"].get_color() == theme.Colors.focused_cell
        assert "point:B01:3" not in drawn                                             # one mark, not two
    assert any(ln.get_gid() == "focus:B01:3" for ax in rest for ln in ax.get_lines())


def test_a_path_starts_at_the_cross_at_its_first_included_cell_not_an_excluded_first_cell():
    from review.features.tracking import motility_compute as mc

    well = _made_well({1: [(0, 10.0, 100.0), (1, 10.0, 0.0), (2, 10.0, 3.0), (3, 10.0, 6.0)]}, excluded=((1, 0),))
    found, _count = mc.paths({"A": well}, [("G", ["A"])], mc.page_units({"A": well}, in_hours=True), min_steps=0)
    (line,) = found["G"]
    assert line.x.tolist() == [0.0, 3.0, 6.0] and line.y.tolist() == [0.0, 0.0, 0.0]
    assert line.timepoints == ("t1", "t2", "t3")


def test_a_track_of_one_cell_is_drawn_as_a_mark_and_so_is_a_piece_of_one_cell():
    from matplotlib.figure import Figure

    from review.features.tracking import motility_compute as mc
    from review.features.tracking import renderer

    well = _made_well({1: _walk(1.0, 6), 2: [(3, 20.0, 5.0)], 3: [(0, 10.0, 0.0), (1, 10.0, 2.0), (3, 10.0, 6.0)]})
    groups = [("G", ["A"])]
    data = mc.collect_motility({"A": well}, groups, min_steps=0, msd_min_steps=0, max_lag_steps=2)
    fig = Figure(figsize=(6, 8))
    labels = renderer.MotilityLabels(y_speed="s", x_lag="l", y_msd="m", x_path="x", y_path="y", caption=("c",))
    renderer.draw_motility(fig, data, groups, colours={"G": "#112233"}, labels=labels)
    lone = {ln.get_gid(): ln for ln in fig.axes[3].get_lines() if (ln.get_gid() or "").startswith("lone:")}
    assert sorted(lone) == ["lone:A:2", "lone:A:3"]
    assert lone["lone:A:2"].get_xdata().tolist() == [0.0]                              # the track's one cell is the cross
    assert lone["lone:A:3"].get_xdata().tolist() == [6.0]                              # the piece after the gap


def test_a_step_never_joins_two_tracks_even_when_the_track_before_ends_the_frame_before_the_next_starts():
    from review.features.tracking import motility_compute as mc

    mother = _walk(1.0, 4)                                            # indices 0 to 3, ends at column 3
    daughter = _walk(0.0, 4, start=4, col=9.0)                         # index 4 at column 9: 6 px from its mother's end
    well = _made_well({1: mother, 2: daughter})
    cells = well.cells.copy()
    cells.loc[(cells["track_id"] == 2) & (cells["index"] == 4), "step_px"] = 6.0     # what the table holds for a daughter
    well = dataclasses.replace(well, cells=cells)
    assert mc.track_speeds(well, 0).to_dict() == {1: 1.0, 2: 0.0}


def test_the_paths_are_the_sample_the_traces_view_would_take_of_the_groups_sorted_keys():
    from review.features.tracking import motility_compute as mc
    from review.features.tracking.traces_compute import sample_keys

    a = _made_well({i: _walk(1.0, 6, row=float(i)) for i in range(1, 61)})
    b = _made_well({i: _walk(1.0, 6, row=float(i)) for i in range(1, 61)})
    keys = sorted((w, i) for w in "AB" for i in range(1, 61))
    found, count = mc.paths({"A": a, "B": b}, [("G", ["B", "A"])], mc.page_units({"A": a, "B": b}, in_hours=True),
                            min_steps=0)
    expected = sample_keys(keys, 60)
    assert count == {"G": 120} and expected != keys[:60]
    assert sorted(p.key for p in found["G"]) == sorted(expected)


def test_a_focus_that_is_not_one_of_the_groups_kept_tracks_adds_no_path_and_the_corner_counts_the_kept():
    from matplotlib.figure import Figure

    from review.features.tracking import motility_compute as mc
    from review.features.tracking import renderer

    well = _made_well({1: _walk(1.0, 8), 2: _walk(1.0, 8, row=3.0), 3: _walk(1.0, 8, row=6.0), 4: _walk(1.0, 8, row=9.0),
                       5: _walk(1.0, 2, row=12.0)})
    groups = [("G", ["A"])]
    data = mc.collect_motility({"A": well}, groups, min_steps=3, msd_min_steps=3, max_lag_steps=2, focus=("A", 5))
    assert sorted(p.key for p in data.paths["G"]) == [("A", 1), ("A", 2), ("A", 3), ("A", 4)]
    fig = Figure(figsize=(8, 8))
    labels = renderer.MotilityLabels(y_speed="s", x_lag="l", y_msd="m", x_path="x", y_path="y", caption=("c",))
    renderer.draw_motility(fig, data, groups, colours={"G": "#112233"}, labels=labels, focus=("A", 5))
    assert [t.get_text() for t in fig.axes[3].texts if t.get_gid() == "corner:G"] == ["4 of 4 paths"]
    assert not [ln for ln in fig.axes[3].get_lines() if (ln.get_gid() or "").startswith("focus:")]


def test_a_broken_paths_hit_has_a_timepoint_for_every_vertex_it_holds():
    from matplotlib.figure import Figure

    from review.features.tracking import motility_compute as mc
    from review.features.tracking import renderer

    well = _made_well({1: _walk(2.0, 8)}, excluded=((1, 3),))
    groups = [("G", ["A"])]
    data = mc.collect_motility({"A": well}, groups, min_steps=0, msd_min_steps=0, max_lag_steps=2)
    fig = Figure(figsize=(8, 8))
    labels = renderer.MotilityLabels(y_speed="s", x_lag="l", y_msd="m", x_path="x", y_path="y", caption=("c",))
    hits = renderer.draw_motility(fig, data, groups, colours={"G": "#112233"}, labels=labels)
    (hit,) = [h for h in hits if h.key == ("A", 1) and len(h.xy_data) > 1]
    assert hit.xy_data.shape == (7, 2) and hit.timepoints == ("t0", "t1", "t2", "t4", "t5", "t6", "t7")
    assert hit.xy_data[:, 0].tolist() == [0.0, 2.0, 4.0, 8.0, 10.0, 12.0, 14.0]


def test_the_displacement_ignores_a_cell_that_is_excluded():
    from review.features.tracking import motility_compute as mc

    track = [(i, 10.0, 2.0 * i) for i in range(10)]
    track[3] = (3, 10.0, 900.0)                                                   # a cell that is not in the track
    clean = mc.well_msd(_made_well({1: track}, excluded=((1, 3),)), 0, 3)
    assert clean["msd_px2"].tolist() == [4.0, 16.0, 36.0]
    assert mc.well_msd(_made_well({1: track}), 0, 3)["msd_px2"].tolist() != [4.0, 16.0, 36.0]


def test_positions_are_not_drift_corrected_when_any_one_wells_record_did_not_correct_them():
    from review.features.tracking import caption_compute as cc
    from review.features.tracking import motility_compute as mc

    corrected = _made_well({1: _walk(1.0, 6)}, drift=True)
    raw = _made_well({1: _walk(1.0, 6)}, drift=False)
    for wells in ({"A": corrected, "B": raw}, {"B": raw, "A": corrected}):
        data = mc.collect_motility(wells, [("G", list(wells))], min_steps=0, msd_min_steps=0, max_lag_steps=2)
        assert data.drift_corrected is False
        line = cc.motility_caption(cover=None, counts=data.counts, short_text="1", msd_short_text="1", lag=None,
                                   sampled=False, max_paths=60, drift_corrected=data.drift_corrected,
                                   bar_ns=data.bar_ns(), one_well=False)[1]
        assert line.endswith("Positions are not drift-corrected.")
    both = mc.collect_motility({"A": corrected}, [("G", ["A"])], min_steps=0, msd_min_steps=0, max_lag_steps=2)
    assert both.drift_corrected is True


def test_the_lag_note_says_drawn_to_a_lag_only_when_every_well_reached_it():
    from review.features.tracking import caption_compute as cc
    from review.features.tracking import motility_compute as mc

    long_movie, short_movie = _made_well({1: _walk(1.0, 12)}, n=12), _made_well({1: _walk(1.0, 8)}, n=8)
    both = {"X": long_movie, "Y": short_movie}
    groups = [("G", ["X", "Y"])]
    data = mc.collect_motility(both, groups, min_steps=0, msd_min_steps=0, max_lag_steps=20)
    assert data.lag_reach == (3, 5, 1) and data.lag_capped()
    assert cc.lag_note(*data.lag_reach, 20, 0.5) == (
        "Displacement is drawn up to a lag of 2.5 h; shorter in 1 well whose movie is shorter, not the 10.0 h asked for.")
    asked_four = mc.collect_motility(both, groups, min_steps=0, msd_min_steps=0, max_lag_steps=4)
    assert asked_four.lag_reach == (3, 4, 1)
    assert cc.lag_note(*asked_four.lag_reach, 4, 0.5) == (
        "Displacement is drawn up to a lag of 2.0 h; shorter in 1 well whose movie is shorter.")
    alone = mc.collect_motility({"X": long_movie}, [("X", ["X"])], min_steps=0, msd_min_steps=0, max_lag_steps=20)
    assert cc.lag_note(*alone.lag_reach, 20, 0.5) == (
        "Displacement is drawn to a lag of 2.5 h, half the movie, not the 10.0 h asked for.")
    assert cc.lag_note(2, 5, 3, 20, None).startswith("Displacement is drawn up to a lag of 5 frames; shorter in 3 wells "
                                                     "whose movies are shorter")


def test_the_bars_n_is_the_number_of_wells_it_is_made_from_not_the_number_the_group_has():
    from review.features.tracking import caption_compute as cc
    from review.features.tracking import motility_compute as mc

    wells = {"X": _made_well({1: _walk(1.0, 8)}), "Y": _made_well({1: _walk(3.0, 8)}),
             "Z": _made_well({1: [(0, 0.0, 0.0)], 2: [(3, 5.0, 5.0)]})}                 # Z has no speed
    data = mc.collect_motility(wells, [("G", ["X", "Y", "Z"])], min_steps=0, msd_min_steps=0, max_lag_steps=3)
    assert data.bar_ns() == [2, 2] and len(data.group_wells["G"]) == 3
    line = cc.motility_caption(cover=None, counts=data.counts, short_text="1", msd_short_text="1", lag=None,
                               sampled=False, max_paths=60, drift_corrected=True, bar_ns=data.bar_ns(),
                               one_well=False)[-1]
    assert "(n = 2)." in line


def test_a_track_whose_steps_are_not_known_is_not_counted_as_too_short():
    from review.features.tracking import caption_compute as cc
    from review.features.tracking import motility_compute as mc

    well = _made_well({1: _walk(1.0, 8), 2: _walk(1.0, 8, row=3.0)})
    table = well.table.copy()
    table["steps"] = table["steps"].astype("Int64")
    table.loc[table["track_id"] == 2, "steps"] = pd.NA
    well = dataclasses.replace(well, table=table)
    data = mc.collect_motility({"A": well}, [("G", ["A"])], min_steps=2, msd_min_steps=2, max_lag_steps=2)
    assert (data.counts["all"], data.counts["kept"]) == (1, 1)
    line = cc.motility_caption(cover=None, counts=data.counts, short_text="1.0 h", msd_short_text="1.0 h", lag=None,
                               sampled=False, max_paths=60, drift_corrected=True, bar_ns=[1], one_well=True)[0]
    assert line == "Speed and straightness: 1 of 1 track. Displacement: 1 track."


def test_the_boxes_unit_is_frames_when_one_drawn_well_has_no_interval():
    from types import SimpleNamespace

    from review.features.tracking import _page_reads, controls

    timed = _made_well({1: _walk(1.0, 6)}, hours_per_frame=0.5)
    untimed = _made_well({1: _walk(1.0, 6)}, hours_per_frame=None)

    def reads(data):
        st = SimpleNamespace(data=data, min_steps=None, msd_min_steps=None, max_lag_steps=None, min_cycle_steps=None)
        return _page_reads.TrackingReads(SimpleNamespace(state=SimpleNamespace(feature_slice=lambda _name: st)))

    assert reads({"T": timed}).interval_hours == 0.5
    assert controls._longest_lag_label(reads({"T": timed})) == "Displacement up to\u00a0(h)"
    mixed = reads({"T": timed, "U": untimed})
    assert mixed.interval_hours is None
    assert controls._longest_lag_label(mixed) == "Displacement up to\u00a0(frames)"
    assert controls._shortest_displacement_label(mixed) == "Shortest for displacement (frames)"
    assert mixed.read("max_lag_steps") == 20                                               # steps, not hours
