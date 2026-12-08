"""Row J6: the Divisions view. What it computes from the collected wells, what it says, and what the page draws.

The pure tests run on ``collect.collect_wells``' own output for J13's tracked dataset (``wells=("A01",)``, one field, no
gap): its per-track table is the one the writers made, so ``cycle_frames`` is the writers' (4 for track 6, the track of
nucleus 3, born at index 4 and dividing after index 7: a cell seen in four consecutive frames) and the interval is 0.5 h.
Tables that must hold what the dataset does not (three complete cycles of four born) are built by hand as real
``collect.WellData``, never as a stand-in object. The page tests build through ``tests/_minimal_shell.py::build_page``
and read back what reached the figure: each artist's ``gid``, the caption texts, the status label.

**A length is ``cycle_frames`` times the interval.** Row J6's own test line says ``lengths == [1.5]`` for that cycle;
that is last index minus first index (3 steps) times 0.5 h, which is what the same row says a cycle length is *not*
("never recomputed from the hours of its first and last timepoints"), and what row H4 says outright: "a cell seen in N
consecutive frames counts as N intervals". Four frames at 0.5 h is 2.0 h, which is asserted here.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests._minimal_shell import build_page
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

COLUMN = "gfp_mean_intensity"
BIAS = "Most cycles were cut off by the end of the movie, so this estimate is biased short."
HEAD = "Cell-cycle length counts only cycles seen from one division to the next:"
SHORT = "1 cycle shorter than 4.0 h left out (most often one division linked as two)."
MARKS = ("Bar: the mean of the wells' values, ± SD across wells. Large points: wells (cycle length: each well's "
         "median). Small points: single cycles.")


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


def _page(qtbot, tmp_path, **kwargs):
    kwargs.setdefault("wells", ("A01",))
    kwargs.setdefault("fovs", ("001",))
    kwargs.setdefault("gap_fov", None)
    ds = build_tracked_dataset(tmp_path / "ds", **kwargs)
    return build_page(qtbot, "Tracking", ds.out_dir)[0]


def _show(qtbot, ctx, *wells, **settings):
    """Select *wells*, open the Divisions view with the given settings and wait for the collection that follows."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller

    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"]
    st.view = "divisions"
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


def _caption(ctx) -> str:
    """The caption's lines in order, each unwrapped to one line (the figure breaks a line to its own width)."""
    texts = sorted((t for t in _fig(ctx).texts if (t.get_gid() or "").startswith("caption:")),
                   key=lambda t: t.get_gid())
    return "\n".join(" ".join(t.get_text().split()) for t in texts)


def _by_gid(ctx, prefix):
    return {a.get_gid(): a for ax in _fig(ctx).axes for a in [*ax.get_lines(), *ax.texts]
            if (a.get_gid() or "").startswith(prefix)}


def _made_well(rows, *, hours_per_frame=0.5, n=12, tokens=None):
    """A usable ``WellData`` holding *rows* ``(track_id, start, fate, cycle_frames, last_index)`` as its per-track table,
    with the units the page would make for an interval of *hours_per_frame* hours."""
    from review.domain.track_time import Interval
    from review.features.tracking import collect, units_compute

    table = pd.DataFrame(rows, columns=["track_id", "start", "fate", "cycle_frames", "last_index"])
    table["cycle_frames"] = table["cycle_frames"].astype("Int64")
    table["last_index"] = table["last_index"].astype("Int64")
    table["first_timepoint"] = "00h00m"
    table["any_included"] = True
    tokens = tuple(tokens) if tokens is not None else tuple(f"t{i}" for i in range(n))
    return collect.WellData(
        status=collect.WellStatus("usable"), timepoints=tokens,
        hours=tuple(i * hours_per_frame for i in range(len(tokens))),
        units=units_compute.make_units(None, "", Interval(hours_per_frame, "timepoints", False)), table=table)


# ── the numbers ──────────────────────────────────────────────────────────────────────────────────────────


def test_a_complete_cycle_is_a_born_track_that_divided_and_is_four_frames_at_half_an_hour(qtbot, tmp_path, clean_memo):
    from review.features.tracking import divisions_compute as dc

    well = _well(_page(qtbot, tmp_path))
    c = dc.cycles(well, 0)
    assert (c.lengths, c.n_born, c.n_complete, c.n_short) == ([2.0], 4, 1, 0)
    assert (c.track_ids, c.first_timepoints) == ([6], ["02h00m"])        # the track of nucleus 3, which is born and divides


def test_the_default_filter_removes_the_cycle_after_it_was_counted(qtbot, tmp_path, clean_memo):
    from review.features.tracking import divisions_compute as dc

    well = _well(_page(qtbot, tmp_path))
    c = dc.cycles(well, 8)                                              # 4.0 h at 0.5 h a frame
    assert (c.lengths, c.n_born, c.n_complete, c.n_short) == ([], 4, 1, 1)
    assert dc.well_cycle_median(c) is None
    assert dc.well_cycle_median(dc.cycles(well, 4)) == 2.0               # exactly the filter is kept, not cut


def test_a_cycle_is_in_frames_when_the_movie_has_no_interval(qtbot, tmp_path, clean_memo):
    from review.features.tracking import divisions_compute as dc

    well = _well(_page(qtbot, tmp_path))
    assert dc.cycles(well, 0, in_hours=False).lengths == [4.0]


def test_a_track_present_at_the_first_frame_that_divides_is_not_a_complete_cycle(qtbot, tmp_path, clean_memo):
    from review.features.tracking import divisions_compute as dc

    c = dc.cycles(_well(_page(qtbot, tmp_path)), 0)
    assert c.n_complete == 1 and c.n_born == 4                           # track 2 divides too: it was never born


def test_the_fraction_divided_and_the_divisions_over_time_of_the_dataset(qtbot, tmp_path, clean_memo):
    from review.features.tracking import divisions_compute as dc

    well = _well(_page(qtbot, tmp_path))
    assert dc.fraction_divided(well) == (1, 4)
    x, y, tokens = dc.divisions_over_time(well)
    assert tokens == well.timepoints
    assert x.tolist() == [i * 0.5 for i in range(12)]
    # track 2 divides at index 3 (1.5 h); the born track 6 at index 7 (3.5 h): both count, over the four starting cells
    assert y.tolist() == [0.0, 0.0, 0.0, 0.25, 0.25, 0.25, 0.25, 0.5, 0.5, 0.5, 0.5, 0.5]
    assert dc.divisions_over_time(well, in_hours=False)[0].tolist() == list(range(12))


def test_a_well_with_no_starting_cell_has_no_fraction_and_no_curve():
    from review.features.tracking import divisions_compute as dc

    well = _made_well([(1, "born", "divided", 6, 7), (2, "appeared", "lost", None, 3)])
    assert dc.fraction_divided(well) == (0, 0)
    assert dc.divisions_over_time(well) is None
    data = dc.collect_divisions({"X": well}, [("X", ["X"])], min_cycle_steps=0)
    assert (data.no_start, data.well_fraction["X"], data.well_curve["X"]) == (["X"], None, None)
    assert data.median["X"] == 3.0                                        # the cycle panel still has the well


def test_a_track_with_no_included_cell_is_in_no_count():
    from review.features.tracking import divisions_compute as dc

    well = _made_well([(1, "born", "divided", 6, 7), (2, "born", "divided", 8, 9), (3, "first_frame", "divided", None, 2)])
    well.table.loc[well.table["track_id"] == 2, "any_included"] = False
    well.table.loc[well.table["track_id"] == 3, "any_included"] = False
    c = dc.cycles(well, 0)
    assert (c.lengths, c.n_born, c.n_complete) == ([3.0], 1, 1)
    assert dc.fraction_divided(well) == (0, 0)


def test_the_group_value_is_the_mean_and_sample_sd_of_the_wells_that_have_one():
    from review.features.tracking import divisions_compute as dc

    mean, sd, n = dc.group_value([2.0, 4.0])
    assert (mean, round(sd, 6), n) == (3.0, round(2 ** 0.5, 6), 2)
    assert dc.group_value([2.0, None]) == (2.0, None, 1)
    assert dc.group_value([None, None]) == (None, None, 0)


def test_the_groups_fraction_is_the_mean_of_its_wells_and_not_the_pooled_cells():
    from review.features.tracking import divisions_compute as dc

    x = _made_well([(i, "first_frame", "divided" if i == 0 else "lost", None, 3) for i in range(2)])
    y = _made_well([(i, "first_frame", "divided" if i < 2 else "lost", None, 3) for i in range(20)])
    data = dc.collect_divisions({"X": x, "Y": y}, [("G", ["X", "Y"])], min_cycle_steps=0)
    mean, sd, n = data.fraction_value["G"]
    assert (round(mean, 6), n) == (0.3, 2), "pooled cells would give 3/22 = 0.136"
    assert round(sd, 6) == round(0.2 * 2 ** 0.5, 6)                      # the sample SD of 0.5 and 0.1


def test_a_group_curve_matches_wells_on_the_timepoint_token_not_the_hours_of_a_real_clock():
    from review.features.tracking import divisions_compute as dc

    a = (np.array([0.0, 0.5, 1.0]), np.array([0.0, 0.2, 0.4]), ("t0", "t1", "t2"))
    b = (np.array([0.0, 0.5003, 1.0007, 1.5]), np.array([0.0, 0.4, 0.6, 0.8]), ("t0", "t1", "t2", "t3"))   # seconds off
    x, y = dc.group_curve([a, b])
    assert y.tolist() == pytest.approx([0.0, 0.3, 0.5])                    # the three timepoints both have
    assert x.tolist() == pytest.approx([0.0, 0.50015, 1.00035])
    assert dc.group_curve([]) is None


def test_a_group_curve_has_only_the_timepoints_every_well_has_and_does_not_slide_a_gap_shut():
    from review.features.tracking import divisions_compute as dc

    a = (np.array([0.0, 0.5, 1.0]), np.array([0.0, 0.2, 0.4]), ("t0", "t1", "t2"))
    b = (np.array([0.0, 1.0, 1.5]), np.array([0.0, 0.6, 0.8]), ("t0", "t2", "t3"))     # lacks t1
    x, y = dc.group_curve([a, b])
    assert x.tolist() == [0.0, 1.0] and y.tolist() == pytest.approx([0.0, 0.5])         # t0 and t2; by position: 0.4
    assert dc.group_curve([a, (np.array([2.0]), np.array([1.0]), ("t9",))]) is None


def test_a_group_of_two_wells_sums_its_counts_and_averages_its_curve():
    from review.features.tracking import caption_compute as cc
    from review.features.tracking import divisions_compute as dc

    # X: 4 starting cells, one divides at index 3; 3 born, two complete cycles (8 frames) that divide at 7 and 9
    x = _made_well([(i, "first_frame", "divided" if i == 0 else "lost", None, 3 if i == 0 else 2) for i in range(4)]
                   + [(10, "born", "divided", 8, 7), (11, "born", "divided", 8, 9), (12, "born", "lost", None, 5)])
    # Y: 2 starting cells that divide at 5 and 6; 2 born that are lost
    y = _made_well([(0, "first_frame", "divided", None, 5), (1, "first_frame", "divided", None, 6),
                    (10, "born", "lost", None, 4), (11, "born", "lost", None, 4)])
    data = dc.collect_divisions({"X": x, "Y": y}, [("G", ["X", "Y"])], min_cycle_steps=0)
    counts = data.counts["G"]
    assert (cc.cycle_note(counts), cc.fraction_note(counts)) == ("2 complete of 5 born", "3 of 6 starting cells")
    assert (data.n_born, data.n_complete, data.divisions) == (5, 2, 5)
    cx, cy = data.curve["G"]
    # X is 0 until index 3, 0.25 until 6, 0.5 at 7 and 8, 0.75 from 9; Y is 0 until 4, 0.5 at 5, 1.0 from 6
    assert cy.tolist() == pytest.approx([0, 0, 0, 0.125, 0.125, 0.375, 0.625, 0.75, 0.75, 0.875, 0.875, 0.875])
    assert cx.tolist() == pytest.approx([i * 0.5 for i in range(12)])


def test_a_group_value_of_one_well_is_what_says_no_spread_in_either_panel():
    from review.features.tracking import divisions_compute as dc

    done = [(0, "first_frame", "divided", None, 3), (1, "born", "divided", 8, 7)]
    none = [(0, "first_frame", "lost", None, 3), (1, "born", "lost", None, 5)]
    # two usable wells, one with no complete cycle: the cycle panel's group is made from one well
    data = dc.collect_divisions({"X": _made_well(done), "Y": _made_well(none)}, [("G", ["X", "Y"])], min_cycle_steps=0)
    assert data.cycle_value["G"] == (4.0, None, 1) and data.fraction_value["G"][2] == 2
    assert data.one_well() is True
    # two usable wells, one with no cell at the first timepoint: the fraction panel's group is made from one well
    late = [(1, "born", "divided", 8, 7)]
    data = dc.collect_divisions({"X": _made_well(done), "Y": _made_well(late)}, [("G", ["X", "Y"])], min_cycle_steps=0)
    assert data.cycle_value["G"][2] == 2 and data.fraction_value["G"] == (1.0, None, 1)
    assert data.one_well() is True
    # two wells in each panel: nothing to say, whatever the number of wells in the group
    data = dc.collect_divisions({"X": _made_well(done), "Y": _made_well(done)}, [("G", ["X", "Y"])], min_cycle_steps=0)
    assert data.one_well() is False


def test_the_bias_sentence_is_in_the_caption_exactly_when_fewer_than_half_the_born_cells_completed():
    from review.features.tracking import caption_compute as cc

    def caption(complete, born):
        return cc.divisions_caption(cover=None, n_born=born, n_complete=complete, n_short=0, short_text="4.0 h",
                                    one_well=False, no_start=[])[0]

    assert caption(1, 4) == f"{HEAD} 1 of 4 cells born. {BIAS}"
    assert caption(2, 4) == f"{HEAD} 2 of 4 cells born."                  # exactly half is not "fewer than half"
    assert caption(3, 4) == f"{HEAD} 3 of 4 cells born."


def test_a_well_with_no_cell_at_the_first_timepoint_is_named_in_the_caption_and_one_well_says_no_spread():
    from review.features.tracking import caption_compute as cc

    lines = cc.divisions_caption(cover=None, n_born=4, n_complete=3, n_short=0, short_text="4.0 h", one_well=True,
                                 no_start=["B01", "C02"])
    assert lines == [f"{HEAD} 3 of 4 cells born.", MARKS + " One well: no spread.",
                     "B01: no cell at the first timepoint. C02: no cell at the first timepoint."]


def test_three_complete_of_four_born_on_a_made_table_says_nothing_of_bias():
    from review.features.tracking import caption_compute as cc
    from review.features.tracking import divisions_compute as dc

    rows = [(i, "born", "divided", 6, 7) for i in range(3)] + [(3, "born", "lost", None, 5)]
    data = dc.collect_divisions({"X": _made_well(rows)}, [("X", ["X"])], min_cycle_steps=0)
    assert (data.n_complete, data.n_born) == (3, 4)
    lines = cc.divisions_caption(cover=None, n_born=data.n_born, n_complete=data.n_complete, n_short=0,
                                 short_text="0 frames", one_well=False, no_start=[])
    assert lines[0] == f"{HEAD} 3 of 4 cells born."
    assert not any("biased" in line for line in lines)


# ── the page, through its real builder ───────────────────────────────────────────────────────────────────


def test_the_divisions_page_says_one_of_four_born_and_the_bias_and_leaves_the_short_cycle_out(qtbot, tmp_path,
                                                                                               clean_memo):
    ctx = _page(qtbot, tmp_path)
    _show(qtbot, ctx, "A01")
    assert _caption(ctx).split("\n") == [f"{HEAD} 1 of 4 cells born. {BIAS}", SHORT, MARKS + " One well: no spread."]
    assert ctx.widgets.get("_tr_status").text() == (
        "1 well in 1 group · 2 divisions · The well is the unit: each group's value is taken across its wells")
    cycle, steps, fraction = _fig(ctx).axes
    # the only cycle is shorter than the 4.0 h filter: the well is the words in its place, and nothing sits at 0
    assert [t.get_text() for t in cycle.texts if t.get_gid() == "none:A01"] == ["no complete cycle"]
    assert [ln.get_gid() for ln in cycle.get_lines()] == []
    assert [t.get_text() for t in cycle.get_xticklabels()] == ["A01\n0 complete\nof 4 born"]
    assert cycle.get_ylabel() == "Cell cycle (h)"
    # the other two panels do not depend on that filter
    assert steps.get_lines()[0].get_gid() == "well:steps:A01"
    assert steps.get_lines()[0].get_ydata().tolist()[:8] == [0.0, 0.0, 0.0, 0.25, 0.25, 0.25, 0.25, 0.5]
    assert [t.get_text() for t in fraction.get_xticklabels()] == ["A01\n1 of 4\nstarting cells"]
    drawn = {ln.get_gid(): ln.get_ydata().tolist() for ln in fraction.get_lines()}
    assert drawn == {"bar:fraction:A01": [0.25, 0.25], "well:fraction:A01": [0.25]}      # one well: a bar, no whisker


def test_the_shortest_cycle_box_is_in_hours_stores_steps_and_redraws_without_collecting(qtbot, tmp_path, clean_memo,
                                                                                       monkeypatch):
    from review.features.tracking import collect

    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01")
    spin = ctx.widgets.get("_tr_min_cycle_steps_spin")
    assert spin.value() == 4.0 and spin.isVisibleTo(ctx.window)
    calls = []
    real = collect.collect_wells
    monkeypatch.setattr(collect, "collect_wells", lambda *a, **k: calls.append(a) or real(*a, **k))
    spin.setValue(1.0)                                                   # 1 h at 0.5 h a frame: 2 steps
    assert st.min_cycle_steps == 2 and calls == []
    cycle = _fig(ctx).axes[0]
    point = {ln.get_gid(): ln for ln in cycle.get_lines()}
    assert point["well:cycle:A01"].get_ydata().tolist() == [2.0]
    assert point["cycles:A01"].get_ydata().tolist() == [2.0]
    assert [t.get_text() for t in cycle.get_xticklabels()] == ["A01\n1 complete\nof 4 born"]
    caption = _caption(ctx).split("\n")
    assert caption[0] == f"{HEAD} 1 of 4 cells born. {BIAS}" and SHORT not in caption   # nothing was left out now
    # a click on the small point finds its track and the timepoint it starts at
    assert [(h.key, h.timepoints, h.xy_data[0][1]) for h in st.hits] == [(("A01", 6), ("02h00m",), 2.0)]


def test_the_shortest_cycle_box_is_on_the_band_only_in_the_divisions_view(qtbot, tmp_path, clean_memo):
    from ui.controls import spec as k

    from review.features.tracking import controller, controls

    ctx = _page(qtbot, tmp_path)
    _show(qtbot, ctx, "A01")
    store = controls.TrackingStore(ctx)
    assert [s.label_for(store) for s in controls.SPECS if s.place.home == k.BAND and s.visible(store)] == [
        "Shortest cycle counted (h)"]
    controller.set_view(ctx, "traces")
    assert not ctx.widgets.get("_tr_min_cycle_steps_spin").isVisibleTo(ctx.window)


def test_a_failed_well_is_named_first_in_the_caption_and_the_other_is_drawn(qtbot, tmp_path, clean_memo):
    ctx = _page(qtbot, tmp_path, wells=("A01", "B01"), failed=("B01",))
    _show(qtbot, ctx, "A01", "B01", min_cycle_steps=0)
    lines = _caption(ctx).split("\n")
    assert lines[0] == "1 of 2 selected wells are not drawn: B01 (tracking failed (out of memory))."
    assert lines[1] == f"{HEAD} 1 of 4 cells born. {BIAS}"
    assert ctx.widgets.get("_tr_status").text().startswith("1 of 2 selected wells in 2 groups · 2 divisions · ")
    assert [t.get_text() for t in _fig(ctx).axes[0].get_xticklabels()] == ["A01\n1 complete\nof 4 born"]


def test_a_group_of_two_wells_draws_the_mean_of_their_medians_with_a_whisker_and_a_group_of_one_has_none():
    from matplotlib.figure import Figure

    from review.features.tracking import divisions_compute as dc
    from review.features.tracking import renderer

    # X has one cycle of 4 h; Y has three of 6 h: the mean of the wells' medians is 5.0, the mean of the cycles 5.5
    x = _made_well([(1, "born", "divided", 8, 9)])
    y = _made_well([(i, "born", "divided", 12, 9) for i in range(3)])
    z = _made_well([(1, "born", "divided", 10, 9)])
    groups = [("G", ["X", "Y"]), ("Solo", ["Z"])]
    data = dc.collect_divisions({"X": x, "Y": y, "Z": z}, groups, min_cycle_steps=0)
    fig = Figure(figsize=(8, 6.4))
    labels = renderer.DivisionsLabels(y_cycle="Cell-cycle length (h)", x_time="Time (h)")
    hits = renderer.draw_divisions(fig, data, groups, colours={"G": "#112233", "Solo": "#445566"}, labels=labels)
    lines = {ln.get_gid(): ln for ax in fig.axes for ln in ax.get_lines()}
    assert lines["bar:cycle:G"].get_ydata().tolist() == [5.0, 5.0]
    whisker = lines["whisker:cycle:G"].get_ydata()
    assert (round(whisker[0], 6), round(whisker[1], 6)) == (round(5 - 2 ** 0.5, 6), round(5 + 2 ** 0.5, 6))
    assert lines["bar:cycle:Solo"].get_ydata().tolist() == [5.0, 5.0] and "whisker:cycle:Solo" not in lines
    assert sorted(h.key for h in hits) == [("X", 1), ("Y", 0), ("Y", 1), ("Y", 2), ("Z", 1)]
    assert lines["well:cycle:X"].get_ydata().tolist() == [4.0] and lines["well:cycle:Y"].get_ydata().tolist() == [6.0]


def test_a_movie_with_no_interval_has_its_cycles_and_its_filter_in_frames(qtbot, tmp_path, clean_memo, monkeypatch):
    from review.domain import track_time

    monkeypatch.setattr(track_time, "frame_interval", lambda *a, **k: None)
    ctx = _page(qtbot, tmp_path)
    st = _show(qtbot, ctx, "A01")
    cycle = _fig(ctx).axes[0]
    assert cycle.get_ylabel() == "Cell cycle (frames)" and _fig(ctx).axes[1].get_xlabel() == "Frame"
    assert ("1 cycle shorter than 8 frames left out (most often one division linked as two)."
            in _caption(ctx).split("\n"))
    assert ctx.widgets.get("_tr_min_cycle_steps_spin").decimals() == 0
    ctx.widgets.get("_tr_binder").write("min_cycle_steps", 0)
    point = {ln.get_gid(): ln for ln in _fig(ctx).axes[0].get_lines()}["well:cycle:A01"]
    assert point.get_ydata().tolist() == [4.0] and st.min_cycle_steps == 0         # four frames, not two hours
