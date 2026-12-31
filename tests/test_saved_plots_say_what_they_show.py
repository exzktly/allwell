"""A saved plot's title and caption name what its figure shows, and nothing it did not use.

The reported report titled two nanowell figures "Nanowells" and wrote "Channel · metric: gfp · mean_intensity" under a
figure of cell counts: the caption printed the app's shared settings whichever tab had drawn the plot.
"""

from __future__ import annotations

import pytest

from review.features.saved_plots import _describe as D
from review.features.saved_plots.collect import build_summary
from review.features.saved_plots.state import SavedPlot

#: Every shared setting on, as a dataset holds them whatever tab is showing.
SHARED = {
    "active_channel": "gfp", "active_metric": "total_intensity", "use_sem": False, "use_fov_replicates": True,
    "show_significance": True, "selected_wells": ["A01", "A02", "B01"],
    "fold_change": {"vs_control_on": True, "control_label": "DMSO", "op_ctrl": "ratio"},
    "stats": {"use_fov": False, "test": "t"},
    "selections": [{"id": "s1", "name": "DMSO", "wells": ["A01", "A02"]}, {"id": "s2", "name": "Drug", "wells": ["B01"]},
                   {"id": "s3", "name": "Off", "wells": ["C01"]}],
    "selection_visibility": {"hidden_ids": ["s3"], "solo_wells": []},
}
CUTS = {"thresh_frac_on": {"gfp": 12.5, "rfp": 3.0}, "fluor_gates": {"dapi": 100.0}}
GROUPS = "Groups (2): DMSO (A01, A02); Drug (B01)"


def _params(tab="", block=None, **changed):
    return {**SHARED, "tabs": {tab: block or {}, "Bar Plots": {"bar_err_kind": "ci95"}, **({tab: block} if block else {})},
            **changed}


def _said(tab, block=None, thresholds=CUTS, **changed):
    params = _params(tab, block, **changed)
    title = D.derived_title(tab, params)
    first, *rest = build_summary(tab, params, thresholds).splitlines()
    assert first == f"Tab: {tab}"
    return title, rest


GATE, CUT = "FluorGating[dapi]: 100", "ThreshFracOn[gfp]: 12.5"
FOLD, MEASURED = "Fold change: vs DMSO (ratio)", "Measurement: GFP Total Intensity"


@pytest.mark.parametrize("tab, block, title, lines", [
    ("Bar Plots", {"timepoint": "24", "bar_err_kind": "ci95"}, "GFP Total Intensity at 24 h by group",
     [GROUPS, MEASURED, "Timepoints: 24 h", FOLD, "Error band: 95% CI · per-FOV", "Stats replicates: per-well", GATE, CUT]),
    ("Bar Plots", {"timepoint_selections": {"0": True, "6": False, "24": True}, "swarm": True, "bar_err_kind": "sem"},
     "GFP Total Intensity at 0 h, 24 h by group, beeswarm",
     [GROUPS, MEASURED, "Timepoints: 0 h, 24 h", "Drawn as: beeswarm, one value per cell", FOLD,
      "Stats replicates: per-well", GATE, CUT]),
    ("Bar Plots", {"bar_err_kind": "none", "relative_to": "v1"}, "GFP Total Intensity by group",
     [GROUPS, MEASURED, "Then relative to: one value of a sample variable", FOLD, "Stats replicates: per-well", GATE, CUT]),
    ("Bar Plots", {"bar_err_kind": "sem", "bar_show_mode": "mean"}, "GFP Total Intensity by group",
     [GROUPS, MEASURED, FOLD, "Stats replicates: per-well", GATE, CUT]),
    ("Line Graphs", None, "GFP Total Intensity over time by group",
     [GROUPS, MEASURED, FOLD, "Error band: SD · per-FOV", GATE, CUT]),
    ("Response Curves", {"channel": "rfp", "metric_label": "Mean Intensity", "tp_selections": [48.0], "fit_model": "4pl"},
     "Response curve: RFP Mean Intensity at 48 h",
     [GROUPS, "Measurement: RFP Mean Intensity", "Timepoints: 48 h", "Fit: 4PL", FOLD, "Error band: SD · per-FOV", GATE,
      "ThreshFracOn[rfp]: 3"]),
    ("Scatter Plot", {"mode": "cells", "ch_x": "gfp", "metric_x": "Mean Intensity", "ch_y": "rfp",
                      "metric_y": "Max Intensity", "tp_selections": [24.0]},
     "RFP Max Intensity against GFP Mean Intensity at 24 h",
     [GROUPS, "x: GFP Mean Intensity", "y: RFP Max Intensity", "One dot is: a cell", "Timepoints: 24 h", GATE, CUT,
      "ThreshFracOn[rfp]: 3"]),
    ("Scatter Plot", {"mode": "aggregate", "agg_ch_x": "gfp", "agg_metric_x": "Mean Intensity", "agg_ch_y": "gfp",
                      "agg_metric_y": "Max Intensity", "ch_x": "zzz", "agg_tp_selections": [24.0]},
     "GFP Max Intensity against GFP Mean Intensity at 24 h",
     [GROUPS, "x: GFP Mean Intensity", "y: GFP Max Intensity", "One dot is: a group", "Timepoints: 24 h",
      "Error band: SD · per-FOV", GATE, CUT]),
    ("Distribution", {"mode": "Violin", "timepoint": 24.0, "log_y": True}, "Distribution of GFP Total Intensity at 24 h by group",
     [GROUPS, MEASURED, "Drawn as: Violin, one value per cell", "Timepoint: 24 h", "Log scale: y", GATE, CUT]),
    ("Heat Map", {"tp_value": 24.0, "active_layout_name": "Plate", "log_scale": True, "show_error": True},
     "Heat map: GFP Total Intensity at 24 h",
     [MEASURED, "Timepoint: 24 h", "Layout: Plate", "Color scale: logarithmic", "Error band: 95% CI · per-FOV", GATE, CUT]),
    ("Heat Map", {"show_error": False}, "Heat map: GFP Total Intensity", [MEASURED, GATE, CUT]),
    ("Image Table", {"rows": 2, "cols": 3, "cells": [[{"well": "A01", "chan": "gfp", "tp": "0"}, {}],
                                                    [{"well": "B01", "chan": "gfp", "tp": "24"}, None]]},
     "Image table, 2 × 3", ["Wells: A01, B01", "Channels: gfp", "Timepoints: 0 h, 24 h"]),
    ("Tracking", {"view": "traces", "channel": "gfp", "metric": "mean_intensity"}, "Tracking, traces: GFP Mean Intensity",
     [GROUPS, "Measurement: GFP Mean Intensity", GATE]),
    ("Tracking", {"view": "film", "channel": "gfp", "metric": "mean_intensity"}, "Tracking, film", [GROUPS, GATE]),
    ("Spatial", None, "Spatial", [GROUPS, GATE]),
])
def test_each_tab_is_described_by_what_it_used(tab, block, title, lines):
    assert _said(tab, block) == (title, lines)


def test_a_heat_map_told_to_draw_no_error_bars_names_none():
    params = _params("Heat Map", {"show_error": True})
    params["tabs"]["Bar Plots"]["bar_err_kind"] = "none"
    assert "Error band" not in build_summary("Heat Map", params, {})


@pytest.mark.parametrize("channel, metric, bank, words, cut", [
    ("ratio:gfp/rfp", "mean_intensity", {"thresh_frac_on": {"ratio:gfp/rfp": 2.0}}, "Ratio gfp/rfp", ["ThreshFracOn[ratio:gfp/rfp]: 2"]),
    ("shape_area", "shape_area", {"thresh_frac_on": {"shape_area": 9.0}}, "Shape area", []),
    ("gfp", "smfish_count", {"thresh_frac_on": {"gfp": 9.0}, "thresh_count_on": {"gfp": 4.0}}, "GFP smFISH Count", ["ThreshCountOn[gfp]: 4"])])
def test_a_measurement_is_named_as_the_plots_name_it(channel, metric, bank, words, cut):
    title, lines = _said("Line Graphs", None, bank, active_channel=channel, active_metric=metric)
    assert title == f"{words} over time by group" and f"Measurement: {words}" in lines
    assert [line for line in lines if line.startswith("Thresh")] == cut


def test_a_measurement_whose_metric_is_not_recorded_keeps_every_cutoff_of_its_channel():
    cuts = {"thresh_frac_on": {"gfp": 9.0, "rfp": 1.0}, "thresh_count_on": {"gfp": 4.0}}
    assert D.cutoff_lines([("gfp", "")], cuts) == ["ThreshFracOn[gfp]: 9", "ThreshCountOn[gfp]: 4"]


def test_corrected_hours_are_marked_as_they_are_on_the_plot():
    title, _lines = _said("Bar Plots", {"timepoint": 6.0}, time_scale=4.0)
    assert title == "GFP Total Intensity at 24 h, filename value × 4 by group"


MARK = "filename value × 4 + 2"
_NW_AT_24 = {"view": "statistics", "stats_test": "rare", "metric": "n", "control": "DMSO", "baseline": "tp:6h"}


@pytest.mark.parametrize("tab, block, title, line", [
    ("Bar Plots", {"timepoint_selections": {"6": True, "24": True}}, f"GFP Total Intensity at 26 h, 98 h; {MARK} by group",
     f"Timepoints: 26 h, 98 h; {MARK}"),
    ("Response Curves", {"tp_selections": [24.0]}, f"Response curve: GFP Total Intensity at 98 h, {MARK}", f"Timepoints: 98 h, {MARK}"),
    ("Scatter Plot", {"ch_x": "gfp", "metric_x": "Mean Intensity", "ch_y": "rfp", "metric_y": "Mean Intensity", "timepoint": "24"},
     f"RFP Mean Intensity against GFP Mean Intensity at 98 h, {MARK}", f"Timepoints: 98 h, {MARK}"),
    ("Distribution", {"timepoint": "24"}, f"Distribution of GFP Total Intensity at 98 h, {MARK} by group", f"Timepoint: 98 h, {MARK}"),
    ("Heat Map", {"tp_value": 24.0}, f"Heat map: GFP Total Intensity at 98 h, {MARK}", f"Timepoint: 98 h, {MARK}"),
    ("Image Table", {"rows": 1, "cols": 2, "cells": [[{"tp": "24"}, {"tp": "last"}]]}, "Image table, 1 × 2",
     f"Timepoints: 98 h, {MARK}, last"),
    ("Nanowells", {**_NW_AT_24, "timepoint": "24h"}, f"Rare responders: Cell count at 98 h, {MARK}, against DMSO",
     f"Timepoint: 98 h, {MARK}"),
    ("Nanowells", {**_NW_AT_24, "timepoint": "24h", "metric": "count_fc"}, None, f"Baseline: 26 h, {MARK}"),
    ("Nanowells", {**_NW_AT_24, "timepoint": "last"}, "Rare responders: Cell count at last, against DMSO", "Timepoint: last"),
])
def test_every_figure_is_described_in_corrected_hours(tab, block, title, line):
    """An interval of 4 h and an offset of 2 h: the filename's 24 is the plate's 98 h, on every kind of plot."""
    got, lines = _said(tab, block, time_scale=4.0, time_offset=2.0)
    assert title is None or got == title
    assert line in lines


def test_a_numbered_timepoint_is_not_given_an_hour_it_never_claimed():
    """``T1`` names a position. With no correction in force it stays ``T1``; an interval says what it stands for."""
    block = {"rows": 1, "cols": 1, "cells": [[{"tp": "T1"}]]}
    assert "Timepoints: T1" in _said("Image Table", block)[1]
    assert "Timepoints: 4 h, filename value × 4" in _said("Image Table", block, time_scale=4.0)[1]


def test_wells_groups_and_wells_shown_alone():
    assert D.samples_lines(_params(selections=[])) == ["Wells (3): A01, A02, B01"]
    assert D.samples_lines(_params(selections=[], active_solo_wells=["D04"])) == ["Wells (1): D04"]
    assert D.samples_lines(_params(active_solo_wells=["D04"])) == [GROUPS, "Wells shown alone (1): D04"]
    assert D.samples_lines(_params(group_by_variable="v1")) == ["Grouped by: a sample variable"]
    many = [{"id": str(n), "name": f"g{n}", "wells": [f"A{w:02}" for w in range(1, 10)]} for n in range(30)]
    line, = D.samples_lines(_params(selections=many))
    assert line.startswith("Groups (30): g0 (A01, A02, A03, A04, A05, A06 (+3)); g1") and line.endswith(" and 6 more")
    assert D.samples_lines({}) == []


# ── a nanowell figure, which has settings of its own ─────────────────────────

NW = {"view": "statistics", "stats_test": "rare", "metric": "n", "timepoint": "24h", "control": "DMSO", "baseline": "earliest"}


@pytest.mark.parametrize("change, title, has, lacks", [
    ({}, "Rare responders: Cell count at 24 h, against DMSO",
     ["Test: Rare responders (vs control, wells as units)", "Looks for: nanowells above the control's", "Metric: Cell count",
      "Timepoint: 24 h", "Control group: DMSO"], ["Compared:"]),
    ({"rare_direction": "lower"}, "Rare responders: Cell count at 24 h, against DMSO",
     ["Looks for: nanowells below the control's"], []),
    ({"view": "distribution", "axis": "wells", "dist_style": "beeswarm"}, "Cell count at 24 h by group, beeswarm",
     ["Metric: Cell count", "Control group: DMSO"], ["Test:", "Looks for"]),
    ({"view": "distribution", "axis": "time", "dist_style": "auto"}, "Cell count over time by group", ["Metric: Cell count"],
     ["Timepoint:", "Control group"]),
    ({"view": "trajectories", "excluded_wells": ["C03"]}, "Trajectories: Cell count",
     ["Wells left out by hand: C03"], ["Timepoint:", "Control"]),
    ({"view": "qc"}, "Nanowell QC at 24 h", ["Timepoint: 24 h"], ["Metric", "Subset", "Baseline", "Control"]),
    ({"view": "array"}, "Array: Cell count at 24 h", ["Metric: Cell count"], ["Control", "Responding"]),
])
def test_a_nanowell_figure_is_named_by_its_view_and_its_own_metric(change, title, has, lacks):
    got, lines = _said("Nanowells", {**NW, **change})
    assert got == title
    assert [line for line in has if line not in lines] == []
    assert not [line for line in lines for word in [*lacks, "Measurement", "Fold change", "Error band", "GFP", "ThreshFracOn"]
                if word in line]


def test_a_nanowell_fluorescence_metric_names_the_channel_it_followed():
    title, _ = _said("Nanowells", {**NW, "view": "array", "metric": "signal"})
    assert "GFP" in title
    title, _ = _said("Nanowells", {**NW, "view": "array", "metric": "signal", "channel": "rfp"})
    assert "RFP" in title and "GFP" not in title


def test_a_nanowell_figure_says_how_its_values_were_averaged_and_cut():
    block = {**NW, "view": "distribution", "axis": "wells", "moving": 3, "cohort": True, "thresholds": {"n": 7.0, "x": 1}}
    lines = _said("Nanowells", block)[1]
    assert "Moving average over 3 timepoints (trailing)" in lines and "Responding above: 7" in lines
    assert "Fixed cohort: only nanowells with a value at every timepoint" in lines
    stats = _said("Nanowells", {**block, "view": "statistics"})[1]
    assert "Moving average over 3 timepoints (trailing)" in stats and "Responding above: 7" not in stats


def test_a_nanowell_figure_names_only_the_settings_its_metric_and_view_read():
    chosen = {"moving": 3, "cohort": True, "baseline": "tp:24h"}
    averaged = ("Moving average over 3 timepoints (trailing)", "Fixed cohort: only nanowells with a value at every timepoint")
    for change, baseline, average in (({"view": "trajectories"}, False, True), ({"view": "array"}, False, False),
                                      ({"view": "array", "metric": "count_fc"}, True, False),
                                      ({"view": "extremes"}, True, False),
                                      ({"view": "distribution", "metric": "growth_rate"}, False, False)):
        lines = _said("Nanowells", {**NW, **chosen, **change})[1]
        assert ("Baseline: 24 h" in lines, averaged[0] in lines, averaged[1] in lines) == (baseline, average, average), change


def test_a_metric_this_version_does_not_know_leaves_the_plot_under_its_tab():
    title, lines = _said("Nanowells", {**NW, "metric": "from_a_later_version"})
    assert title == "Nanowells" and GROUPS in lines


def test_a_nanowell_test_other_than_the_rare_one_says_what_was_compared():
    from review.features.nanowell.statistics_compute import TESTS
    key = next(t["key"] for t in TESTS if t["kind"] != "rare")
    assert key == "welch"
    title, lines = _said("Nanowells", {**NW, "stats_test": key, "stats_unit": "wells"})
    assert title == "t-test: Cell count at 24 h", "it compares every pair, so none is against the control"
    assert any(line.startswith("Compared: ") for line in lines) and not any("Looks for" in line for line in lines)


# ── records already saved ────────────────────────────────────────────────────

def _record(**changed):
    return SavedPlot.from_dict({"id": "p", "tab": "Nanowells", "title": "Nanowells", "params": _params("Nanowells", NW),
                                "summary": "Tab: Nanowells\nChannel · metric: gfp · total_intensity\nSettings: view=statistics",
                                **changed})


def test_an_old_record_is_named_and_captioned_as_one_saved_now():
    rec = _record()
    assert rec.title == "Rare responders: Cell count at 24 h, against DMSO"
    assert "Metric: Cell count" in rec.summary and "Channel · metric" not in rec.summary


def test_what_a_person_or_an_agent_wrote_is_kept():
    rec = _record(title="My figure", summary="Cells per nanowell, 5 wells.")
    assert (rec.title, rec.summary) == ("My figure", "Cells per nanowell, 5 wells.")
    assert _record(title="").title.startswith("Rare responders")


@pytest.mark.parametrize("params", [{}, {"tabs": {"Nanowells": {"view": "distribution", "thresholds": "?"}}}, {"tabs": {"Nanowells": 3}},
                                    {"tabs": None}])
def test_a_record_that_does_not_say_still_opens_under_its_tab(params):
    rec = _record(params=params)
    assert rec.title == "Nanowells" and rec.summary.startswith("Tab: Nanowells")


def test_a_build_without_nanowells_still_lists_the_plot(monkeypatch):
    from review.core.lazy import lazy
    monkeypatch.setattr(D, "_describe_nanowells", lazy("review.features.nanowell.not_in_this_build", "describe_saved"))
    assert _record().title == "Nanowells"


def test_a_plot_saved_without_a_name_is_filed_under_what_it_shows(tmp_path):
    from review.features.saved_plots.controller import save_figure_to_gallery
    from review.features.saved_plots.state import get_store
    from tests.test_saved_plots import _app

    ctx = _app(tmp_path)._ctx
    said = save_figure_to_gallery(ctx, tab="Nanowells", title=" ", png_bytes=b"x", params=_params("Nanowells", NW), refresh=False)
    save_figure_to_gallery(ctx, tab="Nanowells", title="Mine", png_bytes=b"x", params=_params("Nanowells", NW), refresh=False)
    named, mine = get_store(ctx).records
    assert named.title == "Rare responders: Cell count at 24 h, against DMSO" and named.title in said.message and mine.title == "Mine"
