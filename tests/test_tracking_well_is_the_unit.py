"""Row J9: the well is the unit in every group statistic.

A group's value is the mean of its wells' values, never a statistic over its pooled cells or tracks, and never a
median of its wells. Each case below is built so that the mean over wells, the median over wells and the value over
pooled tracks are three different numbers, and asserts the first.

The rule lives in ``divisions_compute.group_value`` (Divisions' and Motility's bars) and ``traces_compute._group_mean``
(Traces' curve); the last tests hold every module of the page to making no other summary.
"""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tests._minimal_shell import build_page
from tests._repo_scan import parse_source
from tests.fixtures.tracked_dataset import build_tracked_dataset

pytest.importorskip("tifffile")

COLUMN = "gfp_mean_intensity"
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield track_store
    track_store.clear_memo()


# 1. Traces ------------------------------------------------------------------------------------------------------


def _pooled_first_value(wells, members, kw):
    """The mean at x = 0 of every track of *members* taken together: the rule the page must not follow."""
    from review.features.tracking import traces_compute

    found = [traces_compute._well_tracks(wells[w], x_mode=kw["x_mode"], tracks=kw["tracks"], min_steps=kw["min_steps"],
                                         counts=dict.fromkeys(traces_compute.COUNT_KEYS, 0)) for w in members]
    values = [y[k == 0][0] for f in found for (_x, y, _t, k) in f.values() if (k == 0).any() and np.isfinite(y[k == 0][0])]
    return float(np.mean(values))


def test_the_traces_group_mean_is_the_mean_of_the_wells_not_of_the_pooled_tracks(qtbot, tmp_path, clean_memo):
    from review.features.tracking import collect, traces_compute

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02", "B01"), fovs=("001",), gap_fov=None)
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    wells = collect.collect_wells(ctx, ["A01", "A02", "B01"], COLUMN)
    kw = dict(x_mode="time", tracks="all", min_steps=0, max_lines=300)
    got = traces_compute.collect_traces(wells, [("g", ["A02", "B01"])], **kw)
    x, mean, _sd, n = got.group_means["g"]
    assert mean[0] == pytest.approx(254.5), (
        "the group mean at x = 0 must be the mean of the two wells' means, 254.5; pooling every track of both wells "
        "would give 295.41, and a grouping that ignored membership and took all three wells would give 204.5")
    # A02 holds ten copies of the block, B01 one: the wells' means at x = 0 are 304.5 and 204.5
    assert [got.well_means[w][1][0] for w in ("A02", "B01")] == [304.5, 204.5]
    assert n == 2 and x[0] == 0
    # the numbers the message names are the real alternatives on this dataset
    assert _pooled_first_value(wells, ["A02", "B01"], kw) == pytest.approx(295.41, abs=0.01)
    everyone = traces_compute.collect_traces(wells, [("all", ["A01", "A02", "B01"])], **kw)
    assert everyone.group_means["all"][1][0] == pytest.approx(204.5)


def _trace_well(value: float, tracks: int):
    """A usable ``WellData`` of *tracks* tracks, every cell of which reads *value*."""
    well = _motility_well([1.0] * tracks)
    well.cells["value"] = float(value)
    return well


def test_the_traces_group_mean_is_not_a_median_or_a_pooled_value_of_three_skewed_wells():
    from review.features.tracking import traces_compute

    # J13's three wells are symmetric (100, 200, 300 apart), so the mean and the median of its wells coincide: here the
    # wells read 100 (1 track), 200 (10 tracks) and 600 (3 tracks)
    wells = {"X": _trace_well(100, 1), "Y": _trace_well(200, 10), "Z": _trace_well(600, 3)}
    got = traces_compute.collect_traces(wells, [("g", ["X", "Y", "Z"])], x_mode="time", tracks="all", min_steps=0,
                                        max_lines=300)
    assert got.group_means["g"][1].tolist() == pytest.approx([300.0] * 6), (
        "the group mean is the mean of the wells' means, 300; the median of the wells would be 200 and the mean of "
        "the pooled tracks 278.57")


# 2. Divisions ---------------------------------------------------------------------------------------------------


def _division_well(starting: int, divided: int):
    """A usable ``WellData`` of *starting* cells present at the first frame, *divided* of which divided."""
    from review.domain.track_time import Interval
    from review.features.tracking import collect, units_compute

    rows = [(i, "first_frame", "divided" if i < divided else "ended", None, 5 if i < divided else None)
            for i in range(starting)]
    table = pd.DataFrame(rows, columns=["track_id", "start", "fate", "cycle_frames", "last_index"])
    table["cycle_frames"] = table["cycle_frames"].astype("Int64")
    table["last_index"] = table["last_index"].astype("Int64")
    table["first_timepoint"] = "00h00m"
    table["any_included"] = True
    tokens = tuple(f"t{i}" for i in range(12))
    return collect.WellData(
        status=collect.WellStatus("usable"), timepoints=tokens, hours=tuple(i * 0.5 for i in range(12)),
        units=units_compute.make_units(None, "", Interval(0.5, "timepoints", False)), table=table)


def test_the_divided_fraction_of_a_group_is_the_mean_of_its_wells_fractions():
    from review.features.tracking import divisions_compute as dc

    wells = {"X": _division_well(2, 1), "Y": _division_well(20, 2), "Z": _division_well(4, 0)}
    two = dc.collect_divisions(wells, [("g", ["X", "Y"])], min_cycle_steps=0)
    mean, _sd, n = two.fraction_value["g"]
    assert mean == pytest.approx(0.3), (
        "wells X (1 of 2 divided: 0.5) and Y (2 of 20: 0.1) average to 0.3; pooling the cells gives 3/22 = 0.136")
    assert n == 2
    # the pooled counts are still kept, for the caption, and are not the value
    assert (two.counts["g"].divided, two.counts["g"].starting) == (3, 22)
    # a third, skewed well: 0.5, 0.1 and 0.0 have mean 0.2, median 0.1, and pool to 3/26
    three = dc.collect_divisions(wells, [("g", ["X", "Y", "Z"])], min_cycle_steps=0)
    assert three.fraction_value["g"][0] == pytest.approx(0.2), (
        "the mean of the wells' fractions 0.5, 0.1 and 0.0 is 0.2; their median would be 0.1 and the pooled cells 3/26")


def test_group_value_is_the_mean_of_what_it_is_given_and_not_its_median():
    from review.features.tracking import divisions_compute as dc

    assert dc.group_value([1.0, 2.0, 6.0])[0] == 3.0          # the median is 2.0
    assert dc.group_value([1.0, None, 6.0, 2.0])[2] == 3      # a well with no value is not counted
    assert dc.group_value([]) == (None, None, 0)


# 3. Motility ----------------------------------------------------------------------------------------------------


def _motility_well(speeds, straightness=None):
    """A usable ``WellData`` with one track per entry of *speeds*, each moving that many pixels a frame for six
    frames; *straightness* is each track's table value (1.0 when not given)."""
    from review.domain.track_time import Interval
    from review.features.tracking import collect, units_compute

    straightness = straightness or [1.0] * len(speeds)
    tokens = tuple(f"t{i}" for i in range(12))
    cells, rows = [], []
    for tid, (speed, straight) in enumerate(zip(speeds, straightness), start=1):
        for i in range(6):
            cells.append({"fov": "001", "timepoint": tokens[i], "index": i, "nucleus_id": tid, "track_id": tid,
                          "corrected_row_px": 10.0 * tid, "corrected_col_px": speed * i,
                          "step_px": np.nan if i == 0 else speed, "included": True, "value": 1.0})
        rows.append({"fov": "001", "track_id": tid, "first_timepoint": tokens[0], "first_index": 0,
                     "start": "first_frame", "spans_movie": True, "steps": 5, "any_included": True,
                     "all_included": True, "straightness": straight})
    table = pd.DataFrame(rows)
    table["track_id"] = table["track_id"].astype("int64")
    table["steps"] = table["steps"].astype("Int64")
    interval = Interval(0.5, "timepoints", False)
    return collect.WellData(
        status=collect.WellStatus("usable"), timepoints=tokens, hours=tuple(i * 0.5 for i in range(12)),
        interval=interval, units=units_compute.make_units(None, "", interval), drift_corrected=True, table=table,
        cells=pd.DataFrame(cells), column=COLUMN)


def _motility(wells, members):
    from review.features.tracking import motility_compute as mc

    return mc.collect_motility(wells, [("g", members)], min_steps=0, msd_min_steps=2, max_lag_steps=3, in_hours=False)


def test_the_speed_of_a_group_is_the_mean_of_its_wells_medians():
    # Y has mixed tracks (median 6, mean 10.2), so neither a mean of means (6.1) nor a pooled median (6.0) is 4.0
    wells = {"X": _motility_well([2.0]), "Y": _motility_well([6.0] * 7 + [20.0] * 3), "Z": _motility_well([16.0])}
    two = _motility(wells, ["X", "Y"])
    # the page's unit is pixels per frame here, so the values are the pixel steps themselves
    assert (two.speed_median["X"], two.speed_median["Y"]) == (2.0, 6.0)
    assert two.speed_value["g"][0] == 4.0, (
        "X has one track at 2 px a step and Y ten (seven at 6, three at 20): the mean of the wells' medians 2 and 6 "
        "is 4.0; the pooled median of the 11 tracks would be 6.0, the pooled mean 9.45 and the mean of the wells' "
        "means 6.1")
    assert (two.speed_value["g"][2], two.n_speed["g"], two.n_straightness["g"]) == (2, 11, 11)
    # a third well at 16: the medians 2, 6 and 16 have mean 8.0 and median 6.0
    three = _motility(wells, ["X", "Y", "Z"])
    assert three.speed_value["g"][0] == 8.0, "the mean of the wells' medians 2, 6 and 16 is 8.0, their median 6.0"


def test_the_straightness_of_a_group_is_the_mean_of_its_wells_medians():
    wells = {"X": _motility_well([2.0], [0.2]), "Y": _motility_well([2.0] * 10, [1.0] * 10),
             "Z": _motility_well([2.0], [0.5])}
    two = _motility(wells, ["X", "Y"])
    assert two.straightness_value["g"][0] == pytest.approx(0.6), (
        "X has one track at 0.2 and Y ten at 1.0: the group's straightness is 0.6; the pooled median would be 1.0")
    three = _motility(wells, ["X", "Y", "Z"])
    assert three.straightness_value["g"][0] == pytest.approx((0.2 + 1.0 + 0.5) / 3), (
        "the mean of the wells' medians 0.2, 1.0 and 0.5 is 0.567, their median 0.5")


# 4. No module summarises anything itself ------------------------------------------------------------------------

#: Every call that makes a summary. ``sum(...) / len(...)`` is a mean this vocabulary cannot see: it is not decidable
#: from the syntax tree and is not covered, so the compute modules' tests above are what hold it.
STATISTICS = frozenset({"mean", "median", "nanmean", "nanmedian", "fmean", "average", "std", "nanstd", "stdev",
                        "percentile", "nanpercentile", "quantile", "agg"})

#: The functions entitled to a summary, each with why it is not a group value made over pooled cells or tracks. A
#: group's value is made in ``divisions_compute.group_value`` and ``traces_compute._group_mean`` alone (tested
#: above); everything else here summarises something that is one well, one track or one lineage.
ALLOWED = {
    ("divisions_compute.py", "well_cycle_median"): "One well's median cycle length; the group's value is group_value's.",
    ("divisions_compute.py", "group_value"): "The rule itself: the mean over wells of the wells' values.",
    ("divisions_compute.py", "group_curve"): "The mean over wells of the wells' curves at each timepoint they share.",
    ("traces_compute.py", "_group_mean"): "The rule itself: the mean over wells of the wells' means.",
    ("motility_compute.py", "track_speeds"): "One track's mean counted step; not a statistic over tracks.",
    ("motility_compute.py", "median_or_none"): "One well's median over its tracks; the group's is group_value.",
    ("lineage_compute.py", "layout_lineage"): "One lineage's geometry: a mother's row among its daughters, a gap step.",
    ("editor_lineage_compute.py", "place_lineage"): "The editor's lineage band, by layout_lineage's rule: a mother's row is the mean of her daughters' rows, geometry of one lineage, no value of any cell.",
    ("lineage_compute.py", "colour_range"): "The colour limits of one drawn lineage's values; no group is drawn.",
    ("_page_reads.py", "TrackingReads.interval_hours"): "The median interval of one well, for the box's unit only.",
    ("film_compute.py", "track_window"): "One track's display range over its own frames' pixels; no value is made for a group.",
    ("editor_view.py", "read_frame"): "One frame's grey display range over its own pixels, for the editor's picture; no value is made.",
}


def _statistic_calls(tree: ast.AST) -> list[tuple[str, int, str]]:
    """``(function, line, call)`` for each call of the :data:`STATISTICS` vocabulary; the function is the dotted
    class and function names around it, ``<module>`` outside any."""
    found = []

    def walk(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                walk(child, [*scope, child.name])
                continue
            if isinstance(child, ast.Call):
                f = child.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                if name in STATISTICS:
                    found.append((".".join(scope) or "<module>", child.lineno, name))
            walk(child, scope)

    walk(tree, [])
    return found


def _violations(trees: dict) -> list[tuple[str, str, int, str]]:
    """The calls in *trees* (``{module file name: tree}``) that are not in :data:`ALLOWED`."""
    return [(mod, func, line, name) for mod, tree in trees.items() for func, line, name in _statistic_calls(tree)
            if (mod, func) not in ALLOWED]


def _tracking_trees() -> dict:
    return {p.name: parse_source(p) for p in sorted((ROOT / "review" / "features" / "tracking").glob("*.py"))}


def test_no_tracking_module_makes_a_summary_outside_the_functions_that_are_entitled_to():
    assert _violations(_tracking_trees()) == [], (
        "a module of the Tracking page computes a summary in a function that is not entitled to one (module, "
        "function, line, call); a group's value is made by group_value and _group_mean, where the tests above hold it")


def test_every_allowed_function_still_exists_and_still_makes_a_summary():
    live = {(mod, func) for mod, tree in _tracking_trees().items() for func, _line, _name in _statistic_calls(tree)}
    assert sorted(set(ALLOWED) - live) == [], "an allowlist entry names a function that no longer makes a summary"


@pytest.mark.parametrize("source, module", [
    ("import numpy as np\ndef f(y):\n    return np.nanmean(y) + y.mean() + median(y) + np.nanmedian(y)\n", "renderer.py"),
    ("import statistics\ndef f(y):\n    return statistics.fmean(y)\n", "renderer.py"),
    ("import numpy as np\ndef f(y, w):\n    return np.average(y, weights=w)\n", "_motility_page.py"),
    ("def f(df):\n    return df.groupby('a').agg('mean')\n", "_table_page.py"),
    ("import numpy as np\nclass C:\n    def f(self, y):\n        return np.quantile(y, 0.5)\n", "tab_view.py"),
])
def test_the_check_sees_a_statistic_it_is_meant_to_forbid(source, module):
    """Not vacuous: given a module that summarises outside the allowlist, the same walk reports it."""
    assert _violations({module: ast.parse(source)}) != []


def test_the_check_lets_an_allowed_function_through_and_only_in_its_own_module():
    tree = ast.parse("import statistics\ndef group_value(v):\n    return statistics.fmean(v)\n")
    assert _violations({"divisions_compute.py": tree}) == []
    assert _violations({"traces_compute.py": tree}) != []
