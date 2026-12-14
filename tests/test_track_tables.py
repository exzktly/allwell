"""The tables a tracked well is made of (``pipeline/track_tables.py``): derive, per-track table, files, key, ids.

Every table here is built by hand, with rows deliberately out of time, field and id order, so a function that
trusts the row order, or numbers by the wrong rule, produces other ids than the literals asserted.
"""

from __future__ import annotations

import gzip
import json
import time

import numpy as np
import pandas as pd
import pytest

from pipeline import track_tables as tt

WELL_TIMEPOINTS = ["T1", "T2", "T3", "T4", "T5", "T6"]

# (fov, timepoint, nucleus_id, prev_timepoint, prev_nucleus_id, row, col), one tuple per cell. The fields are
# "10" and "9": as strings "10" sorts first, as numbers it sorts second. They reuse the same nucleus ids at the
# same timepoints, and "10" holds more tracks than "9".
#
# Field "10":
#   A  (T1,1) (T2,1)                       divides at T3 into
#   B  (T3,1) (T4,1)                       which divides at T5 into
#   D  (T5,1)   and   E (T5,2)
#   C  (T3,2) (T4,2)                       A's other daughter
#   F  (T1,2) -> (T2,2) -> (T6,2)          a link that skips T3 to T5
#   G  (T2,3)                              no link at all
# Field "9":
#   H  (T1,1) (T2,1) (T3,1)
#   I  (T1,2) (T2,2)
# The nucleus id 1 is at five timepoints of field "10", in three different tracks.
_CELLS = [
    ("10", "T5", 2, "T4", 1, 40.0, 41.0),  # E
    ("9", "T2", 2, "T1", 2, 11.0, 12.0),
    ("10", "T3", 1, "T2", 1, 6.0, 8.0),  # B first cell: a daughter, 5 px from its mother
    ("9", "T1", 1, None, None, 5.0, 5.0),
    ("10", "T2", 1, "T1", 1, 3.0, 4.0),  # A second cell: 5 px from the first
    ("10", "T6", 2, "T2", 2, 30.0, 31.0),  # F, after the skip
    ("10", "T1", 1, None, None, 0.0, 0.0),  # A first cell
    ("10", "T4", 2, "T3", 2, 20.0, 21.0),  # C second cell
    ("9", "T3", 1, "T2", 1, 7.0, 7.0),
    ("10", "T2", 3, None, None, 50.0, 60.0),  # G
    ("10", "T1", 2, None, None, 9.0, 9.0),  # F first cell
    ("10", "T4", 1, "T3", 1, 10.0, 12.0),  # B second cell
    ("9", "T2", 1, "T1", 1, 6.0, 6.0),
    ("10", "T3", 2, "T2", 1, 15.0, 16.0),  # C first cell: the other daughter of A
    ("10", "T2", 2, "T1", 2, 10.0, 10.5),
    ("9", "T1", 2, None, None, 8.0, 8.0),
    ("10", "T5", 1, "T4", 1, 13.0, 14.0),  # D
]


def make_links(cells=_CELLS) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "fov": pd.array([c[0] for c in cells], dtype="string"),
            "timepoint": pd.array([c[1] for c in cells], dtype="string"),
            "nucleus_id": pd.array([c[2] for c in cells], dtype="Int64"),
            "prev_timepoint": pd.array([c[3] for c in cells], dtype="string"),
            "prev_nucleus_id": pd.array([c[4] for c in cells], dtype="Int64"),
            "corrected_row_px": np.array([c[5] for c in cells], dtype="float64"),
            "corrected_col_px": np.array([c[6] for c in cells], dtype="float64"),
        }
    )


def derived(cells=_CELLS, **kwargs) -> pd.DataFrame:
    return tt.derive_track_columns(make_links(cells), WELL_TIMEPOINTS, **kwargs)


def cell(frame: pd.DataFrame, fov: str, timepoint: str, nucleus_id: int) -> pd.Series:
    hit = frame[(frame.fov == fov) & (frame.timepoint == timepoint) & (frame.nucleus_id == nucleus_id)]
    assert len(hit) == 1, (fov, timepoint, nucleus_id)
    return hit.iloc[0]


# --- C7: derive_track_columns ------------------------------------------------------------------------------


def test_the_result_has_every_column_dtype_and_a_fresh_index():
    out = derived()
    assert list(out.columns) == list(tt.LINK_COLUMNS)
    assert dict(out.dtypes.astype(str)) == {
        "fov": "string", "timepoint": "string", "nucleus_id": "Int64",
        "prev_timepoint": "string", "prev_nucleus_id": "Int64",
        "corrected_row_px": "float64", "corrected_col_px": "float64",
        "track_id": "Int64", "parent_track_id": "Int64", "root_track_id": "Int64",
        "generation": "Int64", "track_n_cells": "Int64", "spans_movie": "boolean", "step_px": "float64",
    }
    assert list(out.index) == list(range(len(_CELLS)))
    # Ordered by field as a string, then timepoint index, then nucleus id.
    key = list(zip(out.fov, out.timepoint, out.nucleus_id))
    assert key[:4] == [("10", "T1", 1), ("10", "T1", 2), ("10", "T2", 1), ("10", "T2", 2)]
    assert key[-3:] == [("9", "T2", 1), ("9", "T2", 2), ("9", "T3", 1)]


def test_named_cells_get_their_exact_track_ids():
    out = derived()
    # Field "10" is numbered first (string order), by first timepoint then nucleus id:
    # A=1 (T1,1)  F=2 (T1,2)  G=3 (T2,3)  B=4 (T3,1)  C=5 (T3,2)  D=6 (T5,1)  E=7 (T5,2); then field "9": H=8, I=9.
    expected = {
        # (fov, tp, id): (track, parent, root, generation, track_n_cells)
        ("10", "T1", 1): (1, None, 1, 0, 2),
        ("10", "T2", 1): (1, None, 1, 0, 2),
        ("10", "T1", 2): (2, None, 2, 0, 3),
        ("10", "T2", 2): (2, None, 2, 0, 3),
        ("10", "T6", 2): (2, None, 2, 0, 3),
        ("10", "T2", 3): (3, None, 3, 0, 1),
        ("10", "T3", 1): (4, 1, 1, 1, 2),
        ("10", "T4", 1): (4, 1, 1, 1, 2),
        ("10", "T3", 2): (5, 1, 1, 1, 2),
        ("10", "T4", 2): (5, 1, 1, 1, 2),
        ("10", "T5", 1): (6, 4, 1, 2, 1),
        ("10", "T5", 2): (7, 4, 1, 2, 1),
        ("9", "T1", 1): (8, None, 8, 0, 3),
        ("9", "T3", 1): (8, None, 8, 0, 3),
        ("9", "T1", 2): (9, None, 9, 0, 2),
        ("9", "T2", 2): (9, None, 9, 0, 2),
    }
    for (fov, tp, nid), (track, parent, root, generation, n_cells) in expected.items():
        row = cell(out, fov, tp, nid)
        assert int(row.track_id) == track, (fov, tp, nid)
        if parent is None:
            assert pd.isna(row.parent_track_id), (fov, tp, nid)
        else:
            assert int(row.parent_track_id) == parent, (fov, tp, nid)
        assert int(row.root_track_id) == root, (fov, tp, nid)
        assert int(row.generation) == generation, (fov, tp, nid)
        assert int(row.track_n_cells) == n_cells, (fov, tp, nid)
    assert sorted(out.track_id.unique()) == list(range(1, 10))


def test_changing_one_link_changes_the_ids_on_both_sides():
    before = derived()
    assert int(cell(before, "10", "T2", 1).track_id) == 1  # A's second cell continues A

    # Cut the link of A's second cell: it now starts a track of its own, and everything numbered after it moves.
    cut = [(*c[:3], None, None, *c[5:]) if c[:3] == ("10", "T2", 1) else c for c in _CELLS]
    after = derived(cut)
    assert int(cell(after, "10", "T1", 1).track_id) == 1  # the cell before the cut keeps its id
    assert int(cell(after, "10", "T2", 1).track_id) == 3  # the cell after the cut is a new track, numbered
    # by its first timepoint: A=1, F=2, then the cell at (T2,1)=3, G=4, B=5, C=6, D=7, E=8.
    b = cell(after, "10", "T3", 1)
    assert (int(b.track_id), int(b.parent_track_id), int(b.root_track_id), int(b.generation)) == (5, 3, 3, 1)
    assert int(cell(after, "10", "T5", 2).track_id) == 8
    assert int(cell(after, "10", "T1", 1).track_n_cells) == 1


def test_step_px_is_the_distance_to_the_predecessor():
    out = derived()
    assert pd.isna(cell(out, "10", "T1", 1).step_px)  # no link
    assert cell(out, "10", "T2", 1).step_px == 5.0  # (0,0) -> (3,4)
    assert cell(out, "10", "T3", 1).step_px == 5.0  # a daughter's first cell, from its mother (3,4) -> (6,8)
    assert cell(out, "10", "T3", 2).step_px == round(float(np.hypot(15.0 - 3.0, 16.0 - 4.0)), 3)
    assert out.step_px.isna().sum() == 5  # the five cells with no link


def test_the_result_does_not_depend_on_row_order():
    base = derived()
    rng = np.random.default_rng(7)
    for _ in range(3):
        order = rng.permutation(len(_CELLS))
        shuffled = derived([_CELLS[i] for i in order])
        pd.testing.assert_frame_equal(shuffled, base, check_dtype=True)


def test_the_input_is_not_modified_and_stale_derived_columns_are_recomputed():
    links = make_links()
    links["track_id"] = 999
    links["step_px"] = -1.0
    snapshot = links.copy()
    out = tt.derive_track_columns(links, WELL_TIMEPOINTS)
    pd.testing.assert_frame_equal(links, snapshot)
    assert int(cell(out, "10", "T1", 1).track_id) == 1
    assert pd.isna(cell(out, "10", "T1", 1).step_px)


def test_an_empty_table_gives_an_empty_frame_with_every_column():
    out = tt.derive_track_columns(make_links([]), WELL_TIMEPOINTS)
    assert len(out) == 0 and list(out.columns) == list(tt.LINK_COLUMNS)


def test_a_cell_named_in_an_error_reads_fov_timepoint_id():
    assert tt.cell_text("001", "T2", 5) == "('001', 'T2', 5)"


def _refused(cells, *needles, links=None):
    with pytest.raises(tt.TrackFormatError) as err:
        tt.derive_track_columns(links if links is not None else make_links(cells), WELL_TIMEPOINTS)
    for needle in needles:
        assert needle in str(err.value), str(err.value)


def test_a_link_to_a_cell_that_is_not_there_is_refused():
    cells = [("10", "T1", 1, None, None, 0.0, 0.0), ("10", "T2", 4, "T1", 9, 1.0, 1.0)]
    _refused(cells, "('10', 'T2', 4)", "('10', 'T1', 9)")


def test_a_link_to_a_cell_of_another_field_is_not_a_link_to_this_one():
    cells = [("9", "T1", 1, None, None, 0.0, 0.0), ("10", "T2", 1, "T1", 1, 1.0, 1.0)]
    _refused(cells, "('10', 'T2', 1)")


def test_a_missing_column_is_named():
    links = make_links().drop(columns=["corrected_col_px"])
    _refused(None, "corrected_col_px", links=links)


def test_two_rows_with_one_address_are_refused():
    cells = [("10", "T1", 1, None, None, 0.0, 0.0), ("10", "T1", 1, None, None, 2.0, 2.0)]
    _refused(cells, "('10', 'T1', 1)")


def test_a_timepoint_outside_the_well_is_refused():
    _refused([("10", "T9", 3, None, None, 0.0, 0.0)], "('10', 'T9', 3)")


def test_a_prev_timepoint_outside_the_well_is_refused():
    cells = [("10", "T1", 1, None, None, 0.0, 0.0), ("10", "T2", 2, "T0", 1, 1.0, 1.0)]
    _refused(cells, "('10', 'T2', 2)")


def test_a_link_with_one_half_missing_is_refused():
    cells = [("10", "T1", 1, None, None, 0.0, 0.0), ("10", "T2", 1, "T1", None, 1.0, 1.0)]
    _refused(cells, "('10', 'T2', 1)")
    cells = [("10", "T1", 1, None, None, 0.0, 0.0), ("10", "T2", 1, None, 1, 1.0, 1.0)]
    _refused(cells, "('10', 'T2', 1)")


def test_a_link_to_a_cell_that_is_not_earlier_is_refused():
    cells = [("10", "T2", 1, "T2", 2, 0.0, 0.0), ("10", "T2", 2, None, None, 1.0, 1.0)]
    _refused(cells, "('10', 'T2', 1)")
    cells = [("10", "T1", 1, "T3", 1, 0.0, 0.0), ("10", "T3", 1, None, None, 1.0, 1.0)]
    _refused(cells, "('10', 'T1', 1)")


def test_spans_movie_uses_the_record_s_timepoints_when_given():
    cells = [
        ("1", "T2", 1, None, None, 0.0, 0.0),
        ("1", "T3", 1, "T2", 1, 1.0, 1.0),
    ]
    without = tt.derive_track_columns(make_links(cells), WELL_TIMEPOINTS)
    assert bool(without.spans_movie.iloc[0]) is True  # first and last among the rows
    with_record = tt.derive_track_columns(
        make_links(cells), WELL_TIMEPOINTS, field_timepoints={"1": ["T1", "T2", "T3"]}
    )
    assert bool(with_record.spans_movie.iloc[0]) is False  # the field's first frame holds no cell of this track
    exact = tt.derive_track_columns(make_links(cells), WELL_TIMEPOINTS, field_timepoints={"1": ["T2", "T3"]})
    assert bool(exact.spans_movie.iloc[0]) is True


def test_spans_movie_in_the_hand_built_table():
    out = derived()
    spans = {(r.fov, int(r.track_id)): bool(r.spans_movie) for r in out.itertuples()}
    assert spans[("10", 2)] is True  # F: T1 .. T6, the field's own first and last
    assert spans[("10", 1)] is False  # A: T1 .. T2
    assert spans[("9", 8)] is True  # H: T1 .. T3, field "9" has rows at T1 .. T3 only
    assert spans[("9", 9)] is False  # I: T1 .. T2


def test_four_hundred_thousand_cells_derive_in_bounded_time():
    """A tripwire for a quadratic loop, which takes minutes; the function runs this in about a second."""
    n_chains, length = 20_000, 20
    chain = np.repeat(np.arange(n_chains), length)
    t = np.tile(np.arange(length), n_chains)
    fov = (chain % 50).astype(str)
    nid = chain // 50 + 1
    big = pd.DataFrame(
        {
            "fov": fov, "timepoint": [f"T{i}" for i in t], "nucleus_id": nid,
            "prev_timepoint": np.where(t > 0, [f"T{i - 1}" for i in t], None),
            "prev_nucleus_id": np.where(t > 0, nid, None),
            "corrected_row_px": t * 1.0, "corrected_col_px": chain * 0.5,
        }
    )
    # A division in one chain in twenty: a second cell links to the chain's cell at T9 and carries on.
    parents = big[(big.timepoint == "T9") & (big.fov.astype(int) % 5 == 0) & (big.nucleus_id % 4 == 0)]
    extra = []
    for tp in range(10, length):
        e = parents.copy()
        e["timepoint"] = f"T{tp}"
        e["nucleus_id"] = parents.nucleus_id + 10_000
        e["prev_timepoint"] = f"T{tp - 1}" if tp > 10 else "T9"
        e["prev_nucleus_id"] = parents.nucleus_id + 10_000 if tp > 10 else parents.nucleus_id
        extra.append(e)
    big = pd.concat([big, *extra], ignore_index=True)
    assert len(big) > 400_000
    big["prev_timepoint"] = big["prev_timepoint"].astype("string")
    big["prev_nucleus_id"] = big["prev_nucleus_id"].astype("Int64")
    timepoints = [f"T{i}" for i in range(length)]
    started = time.perf_counter()
    out = tt.derive_track_columns(big, timepoints)
    assert time.perf_counter() - started < 30
    assert len(out) == len(big)
    assert int(out.generation.max()) == 1
    # Each division ends its mother's track at T9 and starts two daughters.
    assert out.track_id.nunique() == n_chains + 2 * len(parents)


# --- C9: add_positions -------------------------------------------------------------------------------------


def _one_cell_over_three_timepoints():
    """One cell at raw (10, 20) at T1..T3, each linked to the one before; the drift is what moves it."""
    cells = [
        ("001", "T1", 1, None, None, 0.0, 0.0),
        ("001", "T2", 1, "T1", 1, 0.0, 0.0),
        ("001", "T3", 1, "T2", 1, 0.0, 0.0),
    ]
    links = make_links(cells)[["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id"]]
    centroids = pd.DataFrame(
        {
            "fov": ["001"] * 3,
            "timepoint": ["T1", "T2", "T3"],
            "nucleus_id": [1, 1, 1],
            "row": [10.0] * 3,
            "col": [20.0] * 3,
        }
    )
    return links, centroids


def test_corrected_is_raw_plus_cumulative_drift():
    links, centroids = _one_cell_over_three_timepoints()
    drift = {"001": {"T1": [0, 0], "T2": [3, -1], "T3": [6, -2]}}
    out = tt.add_positions(links, centroids, drift)
    assert list(out.corrected_row_px) == [10.0, 13.0, 16.0]
    assert list(out.corrected_col_px) == [20.0, 19.0, 18.0]
    assert "step_px" not in out.columns  # that is derive_track_columns' column
    steps = tt.derive_track_columns(out, WELL_TIMEPOINTS).step_px
    assert pd.isna(steps.iloc[0]) and list(steps.iloc[1:]) == [3.162, 3.162]

    still = {"001": {"T1": [0, 0], "T2": [0, 0], "T3": [0, 0]}}
    steps = tt.derive_track_columns(tt.add_positions(links, centroids, still), WELL_TIMEPOINTS).step_px
    assert pd.isna(steps.iloc[0]) and list(steps.iloc[1:]) == [0.0, 0.0]


def test_drift_is_cumulative_not_per_frame():
    links, centroids = _one_cell_over_three_timepoints()
    drift = {"001": {"T1": [0, 0], "T2": [3, -1], "T3": [6, -2]}}
    out = tt.add_positions(links, centroids, drift)
    third = (out.corrected_row_px.iloc[2], out.corrected_col_px.iloc[2])
    assert third == (16.0, 18.0)  # read as per-frame increments it would be (19.0, 17.0)


def test_positions_are_rounded_and_follow_the_link_table_s_row_order():
    links, centroids = _one_cell_over_three_timepoints()
    links = links.iloc[::-1].reset_index(drop=True)  # T3, T2, T1
    centroids = centroids.assign(row=[10.12345, 11.0, 12.0], col=[20.0, 21.0, 22.0])
    out = tt.add_positions(links, centroids, {"001": {"T1": [0, 0], "T2": [0, 0], "T3": [0, 0]}})
    assert list(out.timepoint) == ["T3", "T2", "T1"]
    assert list(out.corrected_row_px) == [12.0, 11.0, 10.123]


def test_a_drift_that_is_not_a_whole_number_of_pixels_is_added_as_it_is():
    links, centroids = _one_cell_over_three_timepoints()
    drift = {"001": {"T1": [0.0, 0.0], "T2": [0.2, -0.4], "T3": [0.4, -0.801]}}
    out = tt.add_positions(links, centroids, drift)
    assert list(out.corrected_row_px) == [10.0, 10.2, 10.4]
    assert list(out.corrected_col_px) == [20.0, 19.6, 19.199]


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_drift_that_is_not_finite_is_refused_naming_its_field_and_timepoint(bad):
    links, centroids = _one_cell_over_three_timepoints()
    drift = {"001": {"T1": [0.0, 0.0], "T2": [0.0, bad], "T3": [0.0, 0.0]}}
    with pytest.raises(tt.TrackFormatError) as err:
        tt.add_positions(links, centroids, drift)
    assert "field '001' timepoint 'T2'" in str(err.value) and "not finite" in str(err.value)
    # The per-track table reads the same entries and refuses them the same way.
    rows = [("001", "T1", 1, None, None, 50.0, 100.0), ("001", "T2", 1, "T1", 1, 50.0, 100.0)]
    cells, _ = tracked(rows, {"001": field_entry(["T1", "T2"])})
    broken = {"001": field_entry(["T1", "T2"], drift={"T1": [0.0, 0.0], "T2": [bad, 0.0]})}
    with pytest.raises(tt.TrackFormatError, match="field '001' timepoint 'T2'.*not finite"):
        tt.track_table(cells, well_timepoints=WELL_TIMEPOINTS, fields=broken)


@pytest.mark.parametrize("bad", ["1.5", ["1.5", "2"], [1.0, 2.0, 3.0], [1.0], [True, 0.0], [None, 1.0], {"row": 1.0}])
def test_a_drift_entry_that_is_not_a_pair_of_numbers_is_refused_with_a_sentence(bad):
    links, centroids = _one_cell_over_three_timepoints()
    drift = {"001": {"T1": [0.0, 0.0], "T2": bad, "T3": [0.0, 0.0]}}
    with pytest.raises(tt.TrackFormatError) as err:
        tt.add_positions(links, centroids, drift)
    assert "field '001' timepoint 'T2'" in str(err.value) and "not a [row, col] pair of numbers" in str(err.value)
    rows = [("001", "T1", 1, None, None, 50.0, 100.0), ("001", "T2", 1, "T1", 1, 50.0, 100.0)]
    cells, _ = tracked(rows, {"001": field_entry(["T1", "T2"])})
    broken = {"001": field_entry(["T1", "T2"], drift={"T1": [0.0, 0.0], "T2": bad})}
    with pytest.raises(tt.TrackFormatError, match="not a \\[row, col\\] pair of numbers"):
        tt.track_table(cells, well_timepoints=WELL_TIMEPOINTS, fields=broken)


def test_a_drift_entry_may_be_a_tuple_or_numpy_numbers():
    links, centroids = _one_cell_over_three_timepoints()
    drift = {"001": {"T1": (0, 0), "T2": (np.float32(0.5), np.int64(-1)), "T3": np.array([1.0, -2.0])}}
    out = tt.add_positions(links, centroids, drift)
    assert list(out.corrected_row_px) == [10.0, 10.5, 11.0]
    assert list(out.corrected_col_px) == [20.0, 19.0, 18.0]


def test_a_cell_with_no_centroid_is_named():
    links, centroids = _one_cell_over_three_timepoints()
    drift = {"001": {"T1": [0, 0], "T2": [0, 0], "T3": [0, 0]}}
    with pytest.raises(tt.TrackFormatError) as err:
        tt.add_positions(links, centroids[centroids.timepoint != "T2"], drift)
    assert "('001', 'T2', 1)" in str(err.value)


def test_a_cell_with_no_drift_entry_is_named():
    links, centroids = _one_cell_over_three_timepoints()
    with pytest.raises(tt.TrackFormatError) as err:
        tt.add_positions(links, centroids, {"001": {"T1": [0, 0], "T3": [0, 0]}})
    assert "('001', 'T2', 1)" in str(err.value)
    with pytest.raises(tt.TrackFormatError) as err:
        tt.add_positions(links, centroids, {"002": {"T1": [0, 0], "T2": [0, 0], "T3": [0, 0]}})
    assert "('001', 'T1', 1)" in str(err.value)


# --- H1, H2, H3, C8: the per-track table -------------------------------------------------------------------


def field_entry(timepoints, *, shape=(100, 200), drift=None, gaps=()):
    """A record's ``fields[fov]`` entry with just what ``track_table`` reads."""
    return {
        "timepoints": list(timepoints),
        "gaps": list(gaps),
        "shape_px": list(shape) if shape is not None else None,
        "drift": drift if drift is not None else {t: [0, 0] for t in timepoints},
    }


def tracked(rows, fields, well_timepoints=WELL_TIMEPOINTS):
    """Link table -> positions -> derived columns -> per-track table, as the step runs them.

    *rows* are ``(fov, timepoint, nucleus_id, prev_timepoint, prev_nucleus_id, raw_row, raw_col)``; the raw
    centroids are moved by each field's cumulative drift exactly as the step moves them.
    """
    links = make_links(rows)[["fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id"]]
    centroids = pd.DataFrame(
        {
            "fov": [r[0] for r in rows], "timepoint": [r[1] for r in rows], "nucleus_id": [r[2] for r in rows],
            "row": [r[5] for r in rows], "col": [r[6] for r in rows],
        }
    )
    drift = {fov: entry["drift"] for fov, entry in fields.items()}
    positioned = tt.add_positions(links, centroids, drift)
    cells = tt.derive_track_columns(
        positioned, well_timepoints, field_timepoints={f: e["timepoints"] for f, e in fields.items()}
    )
    table = tt.track_table(cells, well_timepoints=well_timepoints, fields=fields)
    return cells, table


def row_of(table: pd.DataFrame, track_id: int) -> pd.Series:
    hit = table[table.track_id == track_id]
    assert len(hit) == 1, track_id
    return hit.iloc[0]


# Field "001", 100 rows by 200 columns, no image at T4. Cumulative drift moves every cell from T3 on, and by
# +3 at T5, so a cell's raw position is its corrected one minus 3 and a test that forgets to remove the drift
# classifies the edge cases below the other way.
_DRIFT = {"T1": [0, 0], "T2": [0, 0], "T3": [1, 2], "T5": [3, 3], "T6": [5, 4]}
_H1_FIELD = field_entry(["T1", "T2", "T3", "T5", "T6"], drift=_DRIFT, gaps=["T4"])
_H1_CELLS = [
    # P: first frame, divides at T3 into Q and R, across the gap
    ("001", "T1", 1, None, None, 40.0, 50.0),
    ("001", "T2", 1, "T1", 1, 40.0, 51.0),
    ("001", "T3", 1, "T2", 1, 40.0, 52.0),
    ("001", "T5", 1, "T3", 1, 42.0, 60.0),  # Q: born; runs to the last frame
    ("001", "T6", 1, "T5", 1, 42.0, 61.0),
    ("001", "T5", 2, "T3", 1, 60.0, 100.0),  # R: born; ends mid-frame at T5
    # S: appears at T2, ends at T3 right before the gap, with its last cell 5 px from the left edge
    ("001", "T2", 2, None, None, 70.0, 6.0),
    ("001", "T3", 2, "T2", 2, 70.0, 5.0),
    # U: appears at T5 right after the gap, runs to the last frame
    ("001", "T5", 7, None, None, 80.0, 120.0),
    ("001", "T6", 7, "T5", 7, 80.0, 121.0),
    # Seven tracks that appear at T3 and end at T5 (neither the last frame nor before the gap), whose last cell's
    # raw position is at the edge or one step inside it. m = 15, rows 100, columns 200, so left_field is
    # column < 15 or > 184, row < 15 or > 84.
    ("001", "T3", 11, None, None, 50.0, 100.0), ("001", "T5", 11, "T3", 11, 50.0, 14.0),
    ("001", "T3", 12, None, None, 50.0, 100.0), ("001", "T5", 12, "T3", 12, 50.0, 15.0),
    ("001", "T3", 13, None, None, 50.0, 100.0), ("001", "T5", 13, "T3", 13, 50.0, 185.0),
    ("001", "T3", 14, None, None, 50.0, 100.0), ("001", "T5", 14, "T3", 14, 50.0, 184.0),
    ("001", "T3", 15, None, None, 50.0, 100.0), ("001", "T5", 15, "T3", 15, 14.0, 100.0),
    ("001", "T3", 16, None, None, 50.0, 100.0), ("001", "T5", 16, "T3", 16, 85.0, 100.0),
    ("001", "T3", 17, None, None, 50.0, 100.0), ("001", "T5", 17, "T3", 17, 84.0, 100.0),
]


def test_every_start_and_every_fate():
    cells, table = tracked(_H1_CELLS, {"001": _H1_FIELD})
    # Track ids by first timepoint then nucleus id: P=1, S=2, the seven T3 tracks 3..9, Q=10, R=11, U=12.
    expected = {
        1: ("first_frame", "divided"),
        2: ("appeared", "before_gap"),
        3: ("appeared", "left_field"),  # last raw column 14.0
        4: ("appeared", "lost"),  # 15.0: the comparison is strict
        5: ("appeared", "left_field"),  # 185.0 > 200 - 1 - 15
        6: ("appeared", "lost"),  # 184.0
        7: ("appeared", "left_field"),  # last raw row 14.0
        8: ("appeared", "left_field"),  # 85.0
        9: ("appeared", "lost"),  # 84.0
        10: ("born", "present_at_end"),
        11: ("born", "lost"),
        12: ("after_gap", "present_at_end"),
    }
    assert {int(t): (r.start, r.fate) for t, r in zip(table.track_id, table.itertuples())} == expected
    # The corrected positions of the edge cells are not their raw ones (T5 drift [3, 3]).
    last = cells[(cells.timepoint == "T5") & (cells.nucleus_id == 11)].iloc[0]
    assert (last.corrected_row_px, last.corrected_col_px) == (53.0, 17.0)


def test_the_hand_built_table_columns_and_dtypes():
    _, table = tracked(_H1_CELLS, {"001": _H1_FIELD})
    assert list(table.columns) == list(tt.TRACK_COLUMNS)
    assert dict(table.dtypes.astype(str)) == {
        "fov": "string", "track_id": "Int64", "parent_track_id": "Int64", "root_track_id": "Int64",
        "generation": "Int64", "first_timepoint": "string", "last_timepoint": "string", "n_cells": "Int64",
        "span_frames": "Int64", "start": "string", "fate": "string", "cycle_frames": "Int64",
        "path_px": "float64", "net_px": "float64", "mean_step_px": "float64", "straightness": "float64",
    }
    assert list(table.track_id) == list(range(1, 13))
    p, q = row_of(table, 1), row_of(table, 10)
    assert (p.first_timepoint, p.last_timepoint, int(p.n_cells), int(p.span_frames)) == ("T1", "T3", 3, 3)
    assert (q.first_timepoint, q.last_timepoint, int(q.n_cells), int(q.span_frames)) == ("T5", "T6", 2, 2)
    assert pd.isna(p.parent_track_id) and int(q.parent_track_id) == 1 and int(q.generation) == 1
    # R spans T3's successor T5 only: one cell, so a span of one frame and no steps at all.
    r = row_of(table, 11)
    assert (int(r.n_cells), int(r.span_frames), r.path_px, r.net_px) == (1, 1, 0.0, 0.0)
    assert pd.isna(r.mean_step_px) and pd.isna(r.straightness)


def test_a_field_without_a_shape_never_leaves_the_field():
    rows = [
        ("001", "T1", 1, None, None, 50.0, 100.0),
        ("001", "T2", 1, "T1", 1, 0.0, 0.0),  # in the corner, but the field's shape is unknown
    ]
    field = field_entry(["T1", "T2", "T3"], shape=None)
    _, table = tracked(rows, {"001": field})
    assert row_of(table, 1).fate == "lost"


def test_precedence():
    # The record's last timepoint for the field is T2, so the track that ends there is present_at_end by one rule
    # and divided by another (two cells name it as their predecessor): divided wins.
    rows = [
        ("001", "T1", 1, None, None, 50.0, 100.0),
        ("001", "T2", 1, "T1", 1, 50.0, 100.0),
        ("001", "T3", 1, "T2", 1, 50.0, 100.0),
        ("001", "T3", 2, "T2", 1, 50.0, 101.0),
    ]
    _, table = tracked(rows, {"001": field_entry(["T1", "T2"], drift={t: [0, 0] for t in ("T1", "T2", "T3")})})
    assert row_of(table, 1).fate == "divided"

    # A track whose last cell is 3 px from the edge at the field's last timepoint is present_at_end.
    rows = [("001", "T1", 1, None, None, 50.0, 3.0), ("001", "T2", 1, "T1", 1, 50.0, 3.0)]
    _, table = tracked(rows, {"001": field_entry(["T1", "T2"])})
    assert (row_of(table, 1).start, row_of(table, 1).fate) == ("first_frame", "present_at_end")

    # before_gap beats left_field: the S track of the main fixture ends 5 px from the left edge, before T4.
    _, table = tracked(_H1_CELLS, {"001": _H1_FIELD})
    assert row_of(table, 2).fate == "before_gap"


def test_a_cells_field_the_record_lacks_is_refused():
    cells = derived()
    with pytest.raises(tt.TrackFormatError) as err:
        tt.track_table(cells, well_timepoints=WELL_TIMEPOINTS, fields={"10": field_entry(WELL_TIMEPOINTS)})
    assert "'9'" in str(err.value)


def test_an_empty_cells_table_gives_an_empty_per_track_table():
    out = tt.track_table(
        tt.derive_track_columns(make_links([]), WELL_TIMEPOINTS), well_timepoints=WELL_TIMEPOINTS, fields={}
    )
    assert len(out) == 0 and list(out.columns) == list(tt.TRACK_COLUMNS)


def _walk(points, *, fields=None, timepoints=("T1", "T2", "T3", "T4", "T5", "T6"), track=1):
    """One track through *points* = ``[(timepoint, raw_row, raw_col), ...]``, each linked to the one before."""
    rows, prev = [], None
    for tp, r, c in points:
        rows.append(("001", tp, 1, prev[0] if prev else None, 1 if prev else None, r, c))
        prev = (tp,)
    fields = fields or {"001": field_entry(timepoints)}
    return tracked(rows, fields, list(timepoints))


def test_a_three_four_five_path():
    _, table = _walk([("T1", 0.0, 0.0), ("T2", 3.0, 0.0), ("T3", 3.0, 4.0)])
    t = row_of(table, 1)
    assert (t.path_px, t.net_px, t.mean_step_px, t.straightness) == (7.0, 5.0, 3.5, 0.714286)

    # The same raw positions in a field drifting 2 px a frame (cumulative [2, 2] and [4, 4]): the corrected
    # positions are (0,0) (5,2) (7,8), and the numbers are those of the corrected walk, not of the raw one.
    drifting = {"001": field_entry(WELL_TIMEPOINTS, drift={"T1": [0, 0], "T2": [2, 2], "T3": [4, 4],
                                                           "T4": [6, 6], "T5": [8, 8], "T6": [10, 10]})}
    _, table = _walk([("T1", 0.0, 0.0), ("T2", 3.0, 0.0), ("T3", 3.0, 4.0)], fields=drifting)
    t = row_of(table, 1)
    assert (t.path_px, t.net_px, t.mean_step_px, t.straightness) == (11.71, 10.63, 5.855, 0.907805)


def test_a_step_across_a_skipped_timepoint_is_not_path():
    fields = {"001": field_entry(["T1", "T2", "T4"], gaps=["T3", "T5", "T6"])}
    _, table = _walk([("T1", 0.0, 0.0), ("T2", 3.0, 4.0), ("T4", 6.0, 8.0)], fields=fields)
    t = row_of(table, 1)
    # One step counted (T1 -> T2, 5 px); T2 -> T4 is a jump of two frames and is not path. The net distance is
    # still first to last.
    assert (int(t.n_cells), int(t.span_frames)) == (3, 4)
    assert (t.path_px, t.mean_step_px, t.net_px) == (5.0, 5.0, 10.0)
    # Net over path would be 2.0 here. The ratio is not computed for a track with a skipped step; clipping it to 1.0
    # would call this track perfectly straight.
    assert pd.isna(t.straightness)


def test_a_daughter_s_path_excludes_the_jump_from_its_mother():
    rows = [
        ("001", "T1", 1, None, None, 0.0, 0.0),
        ("001", "T2", 1, "T1", 1, 3.0, 4.0),
        ("001", "T3", 1, "T2", 1, 6.0, 8.0),  # first cell of daughter D1, 5 px from its mother
        ("001", "T4", 1, "T3", 1, 6.0, 10.0),
        ("001", "T3", 2, "T2", 1, 30.0, 40.0),  # first cell of daughter D2
    ]
    cells, table = tracked(rows, {"001": field_entry(WELL_TIMEPOINTS)})
    assert cells[(cells.timepoint == "T3") & (cells.nucleus_id == 1)].step_px.iloc[0] == 5.0
    d1 = row_of(table, 2)
    assert (int(d1.parent_track_id), d1.path_px, d1.net_px, d1.mean_step_px, d1.straightness) == (1, 2.0, 2.0, 2.0, 1.0)
    d2 = row_of(table, 3)
    assert (d2.path_px, d2.net_px) == (0.0, 0.0) and pd.isna(d2.mean_step_px)


def _straight_walk(n=6):
    rows = [("001", f"T{i + 1}", 1, f"T{i}" if i else None, 1 if i else None, 0.0, float(i)) for i in range(n)]
    fields = {"001": field_entry([f"T{i + 1}" for i in range(n)])}
    cells, _ = tracked(rows, fields, [f"T{i + 1}" for i in range(n)])
    return cells


def test_msd_of_a_straight_walk_is_lag_squared():
    cells = _straight_walk(6)
    out = tt.mean_squared_displacement(cells, well_timepoints=WELL_TIMEPOINTS, max_lag=6)
    assert list(out.columns) == ["lag", "msd_px2", "n_tracks"]
    assert list(out.lag) == [1, 2, 3, 4, 5, 6]
    assert list(out.msd_px2[:5]) == [1.0, 4.0, 9.0, 16.0, 25.0]
    assert list(out.n_tracks) == [1, 1, 1, 1, 1, 0]  # six frames have no pair six apart
    assert pd.isna(out.msd_px2.iloc[5])


def test_msd_counts_no_pair_across_a_skip():
    # Cells at T1, T2, T4 on a 1 px per frame walk. Lag 1 has the one pair (T1, T2); T2 and T4 are two apart.
    rows = [
        ("001", "T1", 1, None, None, 0.0, 0.0),
        ("001", "T2", 1, "T1", 1, 0.0, 1.0),
        ("001", "T4", 1, "T2", 1, 0.0, 3.0),
    ]
    cells, _ = tracked(rows, {"001": field_entry(["T1", "T2", "T4"], gaps=["T3", "T5", "T6"])})
    out = tt.mean_squared_displacement(cells, well_timepoints=WELL_TIMEPOINTS, max_lag=3)
    # Pairing consecutive rows would call (T2, T4) a lag-1 pair: (1 + 4) / 2 = 2.5.
    assert list(out.msd_px2) == [1.0, 4.0, 9.0]
    assert list(out.n_tracks) == [1, 1, 1]


def test_msd_is_the_mean_of_the_tracks_means_and_honours_min_cells():
    rows = [
        # Track 1: 1 px a frame over four frames, three lag-1 pairs of 1.
        ("001", "T1", 1, None, None, 0.0, 0.0), ("001", "T2", 1, "T1", 1, 0.0, 1.0),
        ("001", "T3", 1, "T2", 1, 0.0, 2.0), ("001", "T4", 1, "T3", 1, 0.0, 3.0),
        # Track 2: 2 px a frame over two frames, one lag-1 pair of 4.
        ("001", "T1", 2, None, None, 50.0, 0.0), ("001", "T2", 2, "T1", 2, 50.0, 2.0),
        # Track 3: one cell, no pair.
        ("001", "T1", 3, None, None, 90.0, 0.0),
    ]
    cells, _ = tracked(rows, {"001": field_entry(WELL_TIMEPOINTS)})
    one = tt.mean_squared_displacement(cells, well_timepoints=WELL_TIMEPOINTS, max_lag=1)
    # (1 + 4) / 2 per-track means, not the pooled (1 + 1 + 1 + 4) / 4 = 1.75.
    assert (one.msd_px2.iloc[0], one.n_tracks.iloc[0]) == (2.5, 2)
    three = tt.mean_squared_displacement(cells, well_timepoints=WELL_TIMEPOINTS, max_lag=1, min_cells=3)
    assert (three.msd_px2.iloc[0], three.n_tracks.iloc[0]) == (1.0, 1)


def _lineage_table():
    """X (first frame) divides into Y and Z; Y runs on; Z, born, runs seven frames and divides into W1 and W2."""
    tps = [f"T{i}" for i in range(1, 13)]
    rows = [("001", "T1", 1, None, None, 50.0, 100.0), ("001", "T2", 1, "T1", 1, 50.0, 100.0)]
    for t in range(3, 13):  # Y: T3 .. T12
        rows.append(("001", f"T{t}", 1, f"T{t - 1}", 1, 50.0, 100.0 + t))
    rows.append(("001", "T3", 2, "T2", 1, 60.0, 100.0))  # Z first cell: T3 .. T9, a span of 7
    for t in range(4, 10):
        rows.append(("001", f"T{t}", 2, f"T{t - 1}", 2, 60.0, 100.0 + t))
    for k, nid in ((1, 3), (2, 4)):  # W1, W2: T10 .. T12
        rows.append(("001", "T10", nid, "T9", 2, 70.0 + k, 100.0))
        for t in (11, 12):
            rows.append(("001", f"T{t}", nid, f"T{t - 1}", nid, 70.0 + k, 100.0 + t))
    return tracked(rows, {"001": field_entry(tps)}, tps)[1]


def test_cycle_frames_only_for_born_and_divided():
    table = _lineage_table()
    by = {int(r.track_id): r for r in table.itertuples()}
    # X: first frame, divided (no cycle seen from the start). Y: born, present at the end. Z: born, divided: the
    # only whole cycle. W1, W2: born, present at the end.
    assert [(by[t].start, by[t].fate) for t in (1, 2, 3, 4, 5)] == [
        ("first_frame", "divided"), ("born", "present_at_end"), ("born", "divided"),
        ("born", "present_at_end"), ("born", "present_at_end"),
    ]
    assert [bool(pd.isna(by[t].cycle_frames)) for t in (1, 2, 4, 5)] == [True] * 4
    assert int(by[3].span_frames) == 7 and int(by[3].cycle_frames) == 7


def test_cycle_counts_come_from_a_hand_written_per_track_table():
    # Written by hand with exactly these rows: a table derived from links that holds a division always yields the
    # daughters as further born tracks.
    table = pd.DataFrame(
        {
            "start": pd.array(["born", "first_frame", "born"], dtype="string"),
            "fate": pd.array(["present_at_end", "divided", "divided"], dtype="string"),
            "cycle_frames": pd.array([pd.NA, pd.NA, 7], dtype="Int64"),
        }
    )
    assert tt.cycle_counts(table) == {"complete": 1, "born": 2}


# --- C1, C10: the files ------------------------------------------------------------------------------------


def full_field(timepoints, **kwargs) -> dict:
    """A tracked field's whole record entry (the keys the record documents), around :func:`field_entry`."""
    entry = field_entry(timepoints, **kwargs)
    entry.update(
        status="tracked", reason=None, drift_not_estimated=[], tiling=None, n_cells=0, n_unlinked=0,
        n_two_parent_conflicts=0, n_cells_shifted_out=0, labels_digest="0123456789abcdef0123",
        z_planes=1, plane_index_by_timepoint=None,
    )
    return entry


#: ``provenance["z"]`` of a run with no Z handling.
NO_Z = {"handling": None, "plane_index": None, "range_index": None, "step_every": 1, "phase_plane": False}


def make_provenance(**overrides) -> dict:
    out = {
        "mode": "ilp", "model": "ctc", "drift_correction": True, "weights_hash": "abc123",
        "trackastra_version": "0.5.3", "frame_interval_min": None, "nuclear_token": "DAPI", "z": dict(NO_Z),
    }
    return {**out, **overrides}


def make_parameters() -> dict:
    return {
        "edge_margin_px": 15, "tile_max_cells": 400, "node_id_base": 1_000_000,
        "drift_sign": "corrected = raw + drift", "drift_axes": ["y", "x"],
        "filename_schema": "well:fov:channel:timepoint",
        "filename_sep": "_",
    }


def make_record(fields, *, well="A01", provenance=None) -> dict:
    return tt.build_record(
        well=well, well_timepoints=WELL_TIMEPOINTS,
        provenance=provenance or make_provenance(), parameters=make_parameters(), fields=fields,
    )


# Two fields: "001" (zero-padded, with a division and a link two timepoints back) and "" (a schema with no field
# slot). A position of 12.3456 is stored as 12.346.
_FILE_CELLS = [
    ("001", "T1", 1, None, None, 10.0, 12.3456),
    ("001", "T2", 1, "T1", 1, 11.0, 13.0),
    ("001", "T4", 1, "T2", 1, 12.0, 14.0),  # two timepoints back
    ("001", "T5", 1, "T4", 1, 13.0, 15.0),  # daughters of T4's cell
    ("001", "T5", 2, "T4", 1, 30.0, 40.0),
    ("", "T1", 1, None, None, 50.0, 60.0),
    ("", "T2", 1, "T1", 1, 51.0, 61.0),
]
_FILE_FIELDS = {
    "001": full_field(["T1", "T2", "T4", "T5"], gaps=["T3", "T6"]),
    "": full_field(["T1", "T2"], gaps=["T3", "T4", "T5", "T6"]),
}


def written(tmp_path, *, well="A01", exchange=None, rows=_FILE_CELLS, fields=_FILE_FIELDS):
    cells, table = tracked(rows, fields)
    record = make_record(fields, well=well)
    tracks_dir = tmp_path / tt.TRACKS_DIR
    tt.write_well_tracks(tracks_dir, well, cells, table, record, exchange=exchange)
    return tracks_dir, cells, table, record


def test_the_paths_are_built_in_one_place(tmp_path):
    assert tt.links_path(tmp_path, "A01") == tmp_path / "A01_links.csv.gz"
    assert tt.tracks_path(tmp_path, "A01") == tmp_path / "A01_tracks.csv.gz"
    assert tt.record_path(tmp_path, "A01") == tmp_path / "A01_record.json"
    assert tt.exchange_path(tmp_path, "A01") == tmp_path / "A01_exchange.zip"
    assert tt.edits_path(tmp_path, "A01") == tmp_path / "A01_edits.json"


def test_a_write_then_a_read_gives_equal_frames(tmp_path):
    tracks_dir, cells, table, record = written(tmp_path)
    assert set(cells.fov) == {"001", ""}  # both the zero-padded and the empty field are in the fixture
    assert pd.isna(cells.step_px).any() and pd.isna(table.parent_track_id).any()
    assert 12.346 in set(cells.corrected_col_px)
    back_links = tt.read_links(tt.links_path(tracks_dir, "A01"))
    back_table = tt.read_table(tt.tracks_path(tracks_dir, "A01"))
    pd.testing.assert_frame_equal(back_links, cells, check_dtype=True)
    pd.testing.assert_frame_equal(back_table, table, check_dtype=True)
    assert tt.read_record(tt.record_path(tracks_dir, "A01")) == json.loads(json.dumps(record))
    assert sorted(p.name for p in tracks_dir.iterdir()) == ["A01_links.csv.gz", "A01_record.json", "A01_tracks.csv.gz"]


def test_two_writes_are_the_same_bytes(tmp_path):
    tracks_dir, *_ = written(tmp_path, well="A01")
    cells, table = tracked(_FILE_CELLS, _FILE_FIELDS)
    tt.write_well_tracks(tracks_dir, "B02", cells, table, make_record(_FILE_FIELDS, well="B02"))
    for kind in ("links", "tracks"):
        a = (tracks_dir / f"A01_{kind}.csv.gz").read_bytes()
        b = (tracks_dir / f"B02_{kind}.csv.gz").read_bytes()
        assert a == b
        assert a[3] == 0, "the header names a file"
        assert a[4:8] == b"\x00\x00\x00\x00", "the header holds a modification time"


def test_the_links_file_has_exactly_the_documented_columns_in_order(tmp_path):
    tracks_dir, *_ = written(tmp_path)
    for path, columns in ((tt.links_path(tracks_dir, "A01"), tt.LINK_COLUMNS),
                          (tt.tracks_path(tracks_dir, "A01"), tt.TRACK_COLUMNS)):
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            header = fh.readline().rstrip("\n")
        assert header == ",".join(columns)
        assert "well" not in header.split(",")


def test_a_failed_record_write_leaves_no_record_even_over_an_old_one(tmp_path, monkeypatch):
    tracks_dir, cells, table, record = written(tmp_path)
    assert tt.record_path(tracks_dir, "A01").exists()

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(tt, "write_json_atomic", boom)
    with pytest.raises(OSError):
        tt.write_well_tracks(tracks_dir, "A01", cells, table, record)
    assert not tt.record_path(tracks_dir, "A01").exists()


def test_the_record_is_written_after_the_exchange(tmp_path):
    seen = {}

    def exchange(path):
        seen["links"] = tt.links_path(path.parent, "A01").exists()
        seen["tracks"] = tt.tracks_path(path.parent, "A01").exists()
        seen["record"] = tt.record_path(path.parent, "A01").exists()
        seen["path"] = path
        path.write_bytes(b"PK")

    tracks_dir, *_ = written(tmp_path, exchange=exchange)
    assert seen == {"links": True, "tracks": True, "record": False, "path": tt.exchange_path(tracks_dir, "A01")}
    assert tt.record_path(tracks_dir, "A01").exists() and tt.exchange_path(tracks_dir, "A01").exists()


def test_a_write_without_an_exchange_removes_an_older_one(tmp_path):
    tracks_dir, cells, table, record = written(tmp_path, exchange=lambda path: path.write_bytes(b"PK"))
    assert tt.exchange_path(tracks_dir, "A01").exists()
    tt.write_well_tracks(tracks_dir, "A01", cells, table, record)
    assert not tt.exchange_path(tracks_dir, "A01").exists()


def test_a_well_with_no_tracked_field_has_a_record_and_no_tables(tmp_path):
    tracks_dir, cells, table, _ = written(tmp_path, exchange=lambda path: path.write_bytes(b"PK"))
    edits = tt.edits_path(tracks_dir, "A01")
    edits.write_text("{}")
    fields = {"001": tt.untracked_field("failed", "no weights")}
    empty_links = tt.derive_track_columns(make_links([]), WELL_TIMEPOINTS)
    empty_table = tt.track_table(empty_links, well_timepoints=WELL_TIMEPOINTS, fields=fields)
    tt.write_well_tracks(tracks_dir, "A01", empty_links, empty_table, make_record(fields))
    assert sorted(p.name for p in tracks_dir.iterdir()) == ["A01_edits.json", "A01_record.json"]
    assert edits.read_text() == "{}", "the edits file is never touched by the step's writer"
    assert tt.read_record(tt.record_path(tracks_dir, "A01"))["fields"]["001"]["status"] == "failed"


def test_a_table_that_does_not_match_the_documented_columns_is_refused_before_anything_is_written(tmp_path):
    cells, table = tracked(_FILE_CELLS, _FILE_FIELDS)
    record = make_record(_FILE_FIELDS)
    tracks_dir = tmp_path / "tracks"
    for links, tbl, needle in (
        (cells.drop(columns=["step_px"]), table, "step_px"),
        (cells.assign(well="A01"), table, "well"),
        (cells, table.drop(columns=["fate"]), "fate"),
        (cells, table.assign(extra=1), "extra"),
    ):
        with pytest.raises(tt.TrackFormatError) as err:
            tt.write_well_tracks(tracks_dir, "A01", links, tbl, record)
        assert needle in str(err.value)
    with pytest.raises(tt.TrackFormatError) as err:
        tt.write_well_tracks(tracks_dir, "A01", cells, table, make_record({"001": _FILE_FIELDS["001"]}))
    assert "''" in str(err.value)  # the field the record does not have
    assert not tracks_dir.exists()


def test_nothing_is_published_under_its_final_name_when_a_write_fails(tmp_path, monkeypatch):
    cells, table = tracked(_FILE_CELLS, _FILE_FIELDS)
    tracks_dir = tmp_path / "tracks"

    def boom(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(pd.DataFrame, "to_csv", boom)
    with pytest.raises(OSError):
        tt.write_well_tracks(tracks_dir, "A01", cells, table, make_record(_FILE_FIELDS))
    assert list(tracks_dir.iterdir()) == []  # neither a final file nor a staging file


def test_a_newer_record_is_refused_by_name(tmp_path):
    path = tmp_path / "A01_record.json"
    path.write_text(json.dumps({"format_version": 3, "well": "A01"}))
    with pytest.raises(tt.TrackFormatTooNew) as err:
        tt.read_record(path)
    assert (err.value.found, err.value.supported) == (3, 2)
    assert not isinstance(err.value, tt.TrackFormatError)


def test_an_unreadable_record_is_a_format_error(tmp_path):
    path = tmp_path / "A01_record.json"
    for text in ('{"format_version": 1, "well"', "[1, 2]", "{}", '{"format_version": "1"}', '{"format_version": true}'):
        path.write_text(text)
        with pytest.raises(tt.TrackFormatError):
            tt.read_record(path)
    with pytest.raises(tt.TrackFormatError):
        tt.read_record(tmp_path / "missing.json")


def test_a_record_keeps_keys_this_version_does_not_know(tmp_path):
    path = tmp_path / "A01_record.json"
    path.write_text(json.dumps({"format_version": 1, "from_the_future": [1]}))
    assert tt.read_record(path)["from_the_future"] == [1]


def test_unreadable_tables_are_format_errors(tmp_path):
    with pytest.raises(tt.TrackFormatError):
        tt.read_links(tmp_path / "missing.csv.gz")
    plain = tmp_path / "plain.csv.gz"
    plain.write_text("fov,timepoint\n")
    with pytest.raises(tt.TrackFormatError):
        tt.read_links(plain)  # not gzip
    short = tmp_path / "short.csv.gz"
    short.write_bytes(gzip.compress(b"fov,timepoint\n001,T1\n"))
    with pytest.raises(tt.TrackFormatError) as err:
        tt.read_links(short)
    assert "nucleus_id" in str(err.value)
    with pytest.raises(tt.TrackFormatError):
        tt.read_table(short)


def test_a_later_version_s_extra_column_is_kept_as_text(tmp_path):
    tracks_dir, cells, *_ = written(tmp_path)
    path = tt.links_path(tracks_dir, "A01")
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    lines = [lines[0] + ",new_column"] + [line + ",x" for line in lines[1:]]
    path.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode()))
    back = tt.read_links(path)
    assert list(back.columns) == [*tt.LINK_COLUMNS, "new_column"]
    assert set(back.new_column) == {"x"}
    pd.testing.assert_frame_equal(back[list(tt.LINK_COLUMNS)], cells)


def test_every_column_is_described_and_nothing_else_is(tmp_path):
    described = tt.describe_columns()
    assert set(described) == {"links", "tracks"}
    assert set(described["links"]) == set(tt.LINK_COLUMNS)
    assert set(described["tracks"]) == set(tt.TRACK_COLUMNS)
    for part in described.values():
        for column, entry in part.items():
            assert set(entry) == {"kind", "unit", "meaning"}, column
            assert entry["kind"] in ("key", "stored", "derived") and entry["unit"] in ("px", "frames", "")
            assert entry["meaning"].endswith("."), column
    assert {c for c, e in described["links"].items() if e["kind"] == "key"} == set(tt.LINK_KEY_COLUMNS)
    assert {c for c, e in described["links"].items() if e["kind"] == "stored"} == set(tt.LINK_STORED_COLUMNS)
    assert described["links"]["step_px"]["unit"] == "px" and described["tracks"]["span_frames"]["unit"] == "frames"
    tracks_dir, *_ = written(tmp_path)
    assert list(tt.read_links(tt.links_path(tracks_dir, "A01")).columns) == list(tt.LINK_COLUMNS)
    assert list(tt.read_table(tt.tracks_path(tracks_dir, "A01")).columns) == list(tt.TRACK_COLUMNS)


def test_build_record_names_a_missing_key():
    provenance = make_provenance()
    del provenance["weights_hash"]
    with pytest.raises(tt.TrackFormatError) as err:
        make_record(_FILE_FIELDS, provenance=provenance)
    assert "weights_hash" in str(err.value) and "provenance" in str(err.value)
    with pytest.raises(tt.TrackFormatError) as err:
        make_record(_FILE_FIELDS, provenance=make_provenance(surprise=1))
    assert "surprise" in str(err.value)
    broken = {"001": {k: v for k, v in _FILE_FIELDS["001"].items() if k != "labels_digest"}}
    with pytest.raises(tt.TrackFormatError) as err:
        make_record(broken)
    assert "labels_digest" in str(err.value) and "'001'" in str(err.value)
    with pytest.raises(tt.TrackFormatError) as err:
        make_record({"001": {**_FILE_FIELDS["001"], "status": "tiled"}})
    assert "tiled" in str(err.value)


def test_the_record_has_exactly_the_documented_keys():
    record = make_record(_FILE_FIELDS)
    assert set(record) == {"format_version", "well", "timepoints", "provenance", "parameters", "columns", "fields"}
    assert record["format_version"] == 2 and record["well"] == "A01" and record["timepoints"] == WELL_TIMEPOINTS
    assert set(record["provenance"]) == {
        "mode", "model", "drift_correction", "weights_hash", "trackastra_version", "frame_interval_min",
        "nuclear_token", "z",
    }
    assert set(record["parameters"]) == {
        "edge_margin_px", "tile_max_cells", "node_id_base", "drift_sign", "drift_axes", "filename_schema", "filename_sep",
    }
    assert set(record["fields"]["001"]) == {
        "status", "reason", "timepoints", "gaps", "shape_px", "drift", "drift_not_estimated", "tiling",
        "n_cells", "n_unlinked", "n_two_parent_conflicts", "n_cells_shifted_out", "labels_digest", "z_planes",
        "plane_index_by_timepoint",
    }
    assert record["columns"] == tt.describe_columns()
    assert (tt.RECORD_FORMAT_VERSION, tt.TILE_MAX_CELLS, tt.TRACKS_DIR) == (2, 400, "tracks")
    assert tt.FIELD_STATUSES == ("tracked", "skipped", "failed")


def test_an_untracked_field_has_every_key_and_the_stated_values():
    keys = {
        "status", "reason", "timepoints", "gaps", "shape_px", "drift", "drift_not_estimated", "tiling", "n_cells",
        "n_unlinked", "n_two_parent_conflicts", "n_cells_shifted_out", "labels_digest", "z_planes",
        "plane_index_by_timepoint",
    }
    for status in ("skipped", "failed"):
        entry = tt.untracked_field(status, "the weights are not on this host")
        assert entry == {
            "status": status, "reason": "the weights are not on this host", "timepoints": [], "gaps": [],
            "shape_px": None, "drift": {}, "drift_not_estimated": [], "tiling": None, "n_cells": 0,
            "n_unlinked": 0, "n_two_parent_conflicts": 0, "n_cells_shifted_out": 0, "labels_digest": None,
            "z_planes": None, "plane_index_by_timepoint": None,
        }
        assert set(entry) == keys
        assert make_record({"001": entry})["fields"]["001"] == entry
    listed = tt.untracked_field("failed", "x", timepoints=["T1", "T2"], labels_digest="ab" * 10)
    assert listed["timepoints"] == ["T1", "T2"] and listed["labels_digest"] == "ab" * 10
    with pytest.raises(ValueError):
        tt.untracked_field("tracked", "x")


# --- C2: the key -------------------------------------------------------------------------------------------

_SCHEMA = "experiment:well:fov:channel:timepoint"


def make_zip(path, members: dict[str, bytes]):
    """An output archive holding *members* (name -> bytes), stored; a name ending in ``/`` is a directory."""
    import zipfile

    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def _label_name(fov, tp, *, well="A01", sep="_"):
    return sep.join(["exp", well, fov, "DAPI", tp]) + "_labels.tif"


_JUNK = {
    ".DS_Store": b"junk",
    "__MACOSX/._exp_A01_001_DAPI_T1_labels.tif": b"fork",
    "sub/": b"",
    "sub/exp_A01_001_DAPI_T9_labels.tif": b"nested",
    "exp_A01_001_DAPI_T1_overlay.tif": b"overlay",
    "exp_A01_001_DAPI_T1_tophat.tif": b"tophat",
    "exp_A01_001_DAPI_T1.tif": b"the raw frame is not a label image",
    "._exp_A01_001_DAPI_T3_labels.tif": b"sidecar",
}


def test_frames_are_listed_per_field_in_timepoint_order(tmp_path):
    members = {
        _label_name("002", "T1"): b"a",
        _label_name("001", "T10"): b"bb",
        _label_name("001", "T2"): b"ccc",
        **_JUNK,
    }
    frames = tt.label_frames(make_zip(tmp_path / "A01_out.zip", members), schema=_SCHEMA, sep="_")
    assert list(frames) == ["001", "002"]
    # Added in the other order: T10 first. Timepoint order, not archive order and not string order.
    assert [(f.timepoint, f.member, f.size) for f in frames["001"]] == [
        ("T2", "exp_A01_001_DAPI_T2_labels.tif", 3),
        ("T10", "exp_A01_001_DAPI_T10_labels.tif", 2),
    ]
    assert [f.member for f in frames["002"]] == ["exp_A01_002_DAPI_T1_labels.tif"]
    assert all(isinstance(f, tt.LabelFrame) for fs in frames.values() for f in fs)


def test_the_suffix_is_removed_before_the_name_is_parsed(tmp_path):
    schema = "experiment:well:fov:channel:timepoint"
    zip_path = make_zip(tmp_path / "A01_out.zip", {"exp-A01-001-DAPI-T01_labels.tif": b"x"})
    frames = tt.label_frames(zip_path, schema=schema, sep="-")
    assert [(f.fov, f.timepoint) for f in frames["001"]] == [("001", "T01")]  # not "T01_labels"


def test_a_token_with_a_dot_survives_the_suffix_removal(tmp_path):
    zip_path = make_zip(tmp_path / "A01_out.zip", {"exp_A01_001_DAPI_0.5_labels.tif": b"x"})
    frames = tt.label_frames(zip_path, schema=_SCHEMA, sep="_")
    assert [(f.fov, f.timepoint) for f in frames["001"]] == [("001", "0.5")]


def test_an_absent_slot_is_the_empty_string(tmp_path):
    zip_path = make_zip(tmp_path / "A01_out.zip", {"A01_DAPI_T1_labels.tif": b"x"})
    frames = tt.label_frames(zip_path, schema="well:channel:timepoint", sep="_")
    assert [(f.fov, f.timepoint) for f in frames[""]] == [("", "T1")]


def test_a_checksum_is_timepoint_crc_size(tmp_path):
    import zlib

    zip_path = make_zip(tmp_path / "A01_out.zip", {_label_name("001", "T1"): b"hello"})
    assert zlib.crc32(b"hello") == 0x3610A686
    assert tt.frame_checksum_text("T1", 0x3610A686, 5) == "T1:3610a686:5"
    assert tt.frame_checksums(zip_path, schema=_SCHEMA, sep="_") == {("001", "T1"): "T1:3610a686:5"}
    assert tt.frame_checksum(zip_path, "001", "T1", schema=_SCHEMA, sep="_") == "T1:3610a686:5"
    assert tt.frame_checksum_text("T1", 0x1, 70_000) == "T1:00000001:70000"
    with pytest.raises(tt.TrackFormatError) as err:
        tt.frame_checksum(zip_path, "001", "T7", schema=_SCHEMA, sep="_")
    assert "'T7'" in str(err.value)


def test_the_digest_is_the_documented_hash(tmp_path):
    import hashlib
    import zlib

    data = {"T1": b"first", "T2": b"second!", "T10": b"third"}
    zip_path = make_zip(tmp_path / "A01_out.zip", {_label_name("001", tp): b for tp, b in data.items()})
    texts = [f"{tp}:{zlib.crc32(data[tp]):08x}:{len(data[tp])}" for tp in ("T1", "T2", "T10")]
    expected = hashlib.sha256("\n".join(texts).encode("utf-8")).hexdigest()[:20]
    assert tt.field_digests(zip_path, schema=_SCHEMA, sep="_") == {"001": expected}
    assert len(expected) == 20


def _digests(path):
    return tt.field_digests(path, schema=_SCHEMA, sep="_")


def test_changing_one_frame_s_bytes_changes_its_field_only(tmp_path):
    base = {
        _label_name("001", "T1"): b"aaaa", _label_name("001", "T2"): b"bbbb",
        _label_name("002", "T1"): b"cccc", _label_name("002", "T2"): b"dddd",
    }
    before = _digests(make_zip(tmp_path / "before.zip", base))
    after = _digests(make_zip(tmp_path / "after.zip", {**base, _label_name("001", "T2"): b"bbbX"}))
    assert after["001"] != before["001"]
    assert after["002"] == before["002"]
    # The same size and a different CRC is a different frame; the same CRC and a different size cannot occur here,
    # so the size alone is checked with a longer payload.
    longer = _digests(make_zip(tmp_path / "longer.zip", {**base, _label_name("001", "T2"): b"bbbbb"}))
    assert longer["001"] != before["001"] and longer["002"] == before["002"]


def test_removing_a_timepoint_changes_the_digest_with_the_rest_untouched(tmp_path):
    full = {_label_name("001", tp): tp.encode() * 3 for tp in ("T1", "T2", "T3")}
    fewer = {name: data for name, data in full.items() if "_T2_" not in name}
    a = make_zip(tmp_path / "a.zip", full)
    b = make_zip(tmp_path / "b.zip", fewer)
    sums_a = tt.frame_checksums(a, schema=_SCHEMA, sep="_")
    sums_b = tt.frame_checksums(b, schema=_SCHEMA, sep="_")
    assert sums_b == {k: v for k, v in sums_a.items() if k[1] != "T2"}  # every remaining frame is untouched
    assert _digests(a)["001"] != _digests(b)["001"]


def test_a_copied_archive_matches(tmp_path):
    from datasets.core.containers import copy_container_members

    members = {_label_name("001", "T1"): b"one", _label_name("001", "T2"): b"two", "keep.txt": b"x"}
    src = make_zip(tmp_path / "A01_out.zip", members)
    dest = tmp_path / "copy" / "A01_out.zip"
    dest.parent.mkdir()
    # A rename that changes a member forces the raw-passthrough tier rather than a whole-file copy.
    written, _ = copy_container_members(dest, [src], lambda _src, name: name.replace("keep", "kept"))
    assert "kept.txt" in written
    assert _digests(dest) == _digests(src)


def test_members_renamed_to_another_well_match(tmp_path):
    original = {_label_name("001", "T1"): b"one", _label_name("001", "T2"): b"two"}
    moved = {_label_name("001", "T1", well="H12"): b"one", _label_name("001", "T2", well="H12"): b"two"}
    a = make_zip(tmp_path / "A01_out.zip", original)
    b = make_zip(tmp_path / "H12_out.zip", moved)
    assert {m.member for fs in tt.label_frames(b, schema=_SCHEMA, sep="_").values() for m in fs} == set(moved)
    assert _digests(a) == _digests(b)


def test_two_label_images_for_one_frame_are_refused(tmp_path):
    zip_path = make_zip(
        tmp_path / "A01_out.zip",
        {"exp_A01_001_DAPI_T1_labels.tif": b"one", "exp_A01_001_DAPI_T1_labels.png": b"two"},
    )
    with pytest.raises(tt.TrackFormatError) as err:
        tt.label_frames(zip_path, schema=_SCHEMA, sep="_")
    message = str(err.value)
    assert "exp_A01_001_DAPI_T1_labels.tif" in message and "exp_A01_001_DAPI_T1_labels.png" in message


def test_an_archive_that_cannot_be_opened_is_a_format_error(tmp_path):
    (tmp_path / "A01_out.zip").write_bytes(b"not a zip")
    with pytest.raises(tt.TrackFormatError):
        tt.label_frames(tmp_path / "A01_out.zip", schema=_SCHEMA, sep="_")
    with pytest.raises(tt.TrackFormatError):
        tt.label_frames(tmp_path / "missing.zip", schema=_SCHEMA, sep="_")


def test_no_member_is_opened(tmp_path, monkeypatch):
    import zipfile

    zip_path = make_zip(tmp_path / "A01_out.zip", {_label_name("001", "T1"): b"one", **_JUNK})

    def refuse(*args, **kwargs):
        raise AssertionError("a member was opened: the key reads the zip directory only")

    monkeypatch.setattr(zipfile.ZipFile, "open", refuse)
    monkeypatch.setattr(zipfile.ZipFile, "read", refuse)
    assert set(_digests(zip_path)) == {"001"}
    assert list(tt.frame_checksums(zip_path, schema=_SCHEMA, sep="_")) == [("001", "T1")]


def _current_record(**overrides):
    record = {
        "fields": {"001": {"status": "tracked", "labels_digest": "d" * 20}},
        "provenance": {"mode": "ilp", "model": "ctc", "weights_hash": "abc", "trackastra_version": "0.5.3",
                       "drift_correction": True, "z": dict(NO_Z)},
        "parameters": {"tile_max_cells": 400},
    }
    return {**record, **overrides}


_CURRENT = dict(labels_digest="d" * 20, mode="ilp", model="ctc", weights_hash="abc", trackastra_version="0.5.3",
                drift_correction=True, tile_max_cells=400, z=NO_Z)


# --- F2: node ids -----------------------------------------------------------------------------------------


def test_ids_round_trip():
    assert tt.NODE_ID_BASE == 1_000_000
    for index, nucleus in ((0, 1), (0, 999_999), (500, 1), (500, 999_999)):
        encoded = tt.node_id(index, nucleus)
        assert tt.decode_node_id(encoded, tt.NODE_ID_BASE) == (index, nucleus)
    assert tt.node_id(500, 999_999) == 500_999_999
    assert tt.node_id(0, 1) == 1


def test_an_id_that_does_not_fit_is_refused_by_field():
    tt.check_ids_fit(999_999, 1_000_000, fov="003")  # the largest that fits
    with pytest.raises(tt.TrackingRefused) as err:
        tt.check_ids_fit(1_000_000, 1_000_000, fov="003")
    assert str(err.value) == "field 003 has a nucleus id of 1000000, above the 999999 an exported id can hold"
    with pytest.raises(tt.TrackingRefused):
        tt.node_id(3, 1_000_000)
    with pytest.raises(tt.TrackingRefused):
        tt.node_id(3, 0)
    with pytest.raises(tt.TrackingRefused):
        tt.node_id(-1, 5)


def test_decode_uses_the_base_it_is_given():
    encoded = tt.node_id(3, 7, base=10_000_000)
    assert encoded == 30_000_007
    assert tt.decode_node_id(encoded, 10_000_000) == (3, 7)
    assert tt.decode_node_id(encoded, tt.NODE_ID_BASE) == (30, 7)  # the constant would read other cells
    with pytest.raises(TypeError):
        tt.decode_node_id(encoded)  # the base is required: a decoder must read it from the file


def test_the_editor_limit():
    assert tt.MAX_EDITOR_NODE_ID == 2_147_483_647
    assert tt.fits_editor(2147, 483_647, tt.NODE_ID_BASE) is True
    assert tt.fits_editor(2147, 483_648, tt.NODE_ID_BASE) is False
    assert tt.fits_editor(2148, 1, tt.NODE_ID_BASE) is False


def test_a_field_with_every_key_matching_is_current():
    assert tt.labels_match(_current_record(), "001", "d" * 20)
    assert tt.field_is_current(_current_record(), "001", **_CURRENT)
    assert not tt.labels_match(_current_record(), "002", "d" * 20)  # a field the record has no entry for


def test_a_failed_or_skipped_field_is_never_current_here_either():
    for status in ("failed", "skipped"):
        record = _current_record(fields={"001": {**_current_record()["fields"]["001"], "status": status}})
        assert not tt.labels_match(record, "001", "d" * 20)
        assert not tt.field_is_current(record, "001", **_CURRENT)


def test_a_record_without_the_z_key_is_refused_naming_it():
    provenance = make_provenance()
    del provenance["z"]
    with pytest.raises(tt.TrackFormatError) as err:
        make_record(_FILE_FIELDS, provenance=provenance)
    assert "'z'" in str(err.value) and "provenance" in str(err.value)


def test_a_format_1_record_still_reads_and_has_no_z(tmp_path):
    """A record an earlier build wrote (no ``provenance["z"]``, no ``z_planes``) is read, not refused."""
    tracks_dir, *_ = written(tmp_path)
    path = tt.record_path(tracks_dir, "A01")
    record = json.loads(path.read_text())
    record["format_version"] = 1
    del record["provenance"]["z"]
    for entry in record["fields"].values():
        del entry["z_planes"], entry["plane_index_by_timepoint"]
    path.write_text(json.dumps(record))
    read = tt.read_record(path)
    assert read["format_version"] == 1
    assert "z" not in read["provenance"]
    assert all("z_planes" not in entry for entry in read["fields"].values())


def test_a_record_with_a_null_provenance_value_matches_nothing():
    for key in ("weights_hash", "trackastra_version"):
        record = _current_record(provenance={**_current_record()["provenance"], key: None})
        assert not tt.field_is_current(record, "001", **_CURRENT)
        # Even a caller that also has nothing to compare must not be told the field is current.
        assert not tt.field_is_current(record, "001", **{**_CURRENT, key: None})
    assert not tt.labels_match(_current_record(fields={"001": {"status": "tracked", "labels_digest": None}}), "001", "x")


# --- review fixes ------------------------------------------------------------------------------------------


def _straightness(points):
    """Straightness of one track through *points* = [(row, col), ...] at consecutive timepoints."""
    rows = [("001", f"T{i + 1}", 1, f"T{i}" if i else None, 1 if i else None, r, c) for i, (r, c) in enumerate(points)]
    return row_of(tracked(rows, {"001": field_entry(WELL_TIMEPOINTS)})[1], 1).straightness


def test_a_single_step_is_exactly_straight_whatever_its_direction():
    assert _straightness([(0.0, 0.0), (0.707, 0.707)]) == 1.0  # a diagonal step of about 1 px
    assert _straightness([(0.0, 0.0), (9.0, 2.0)]) == 1.0  # 9.2195 px, not a multiple of the rounding
    assert _straightness([(0.0, 0.0), (1.0, 1.0), (2.0, 2.0), (3.0, 3.0)]) == 1.0  # collinear, several steps


def test_an_l_shaped_track_has_its_exact_straightness():
    # (0,0) -> (0,3) -> (4,3): path 3 + 4 = 7, net 5.
    assert _straightness([(0.0, 0.0), (0.0, 3.0), (4.0, 3.0)]) == 0.714286
    # Never above 1, whatever the geometry.
    assert _straightness([(0.0, 0.0), (0.001, 0.001), (0.0, 0.002)]) <= 1.0


def _write_links(tmp_path, mutate=None):
    tracks_dir, *_ = written(tmp_path)
    path = tt.links_path(tracks_dir, "A01")
    if mutate is not None:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        lines = mutate(lines)
        path.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode()))
    return path


def test_every_read_failure_is_a_format_error_naming_the_file(tmp_path):
    good = _write_links(tmp_path)
    data = good.read_bytes()
    cases = {
        "truncated": data[: len(data) // 2],
        "corrupt_middle": data[:20] + bytes(b ^ 0xFF for b in data[20:40]) + data[40:],
        "not_gzip": b"fov,timepoint\n001,T1\n",
        "empty": b"",
    }
    for name, payload in cases.items():
        bad = tmp_path / f"{name}_links.csv.gz"
        bad.write_bytes(payload)
        for reader in (tt.read_links, tt.read_table):
            with pytest.raises(tt.TrackFormatError) as err:
                reader(bad)
            assert bad.name in str(err.value), name
    record = tmp_path / "A01_record.json"
    record.write_text("{not json")
    with pytest.raises(tt.TrackFormatError) as err:
        tt.read_record(record)
    assert "A01_record.json" in str(err.value)
    record.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(tt.TrackFormatError):
        tt.read_record(record)


def _blank(column, row):
    def mutate(lines):
        header = lines[0].split(",")
        cells = lines[row].split(",")
        cells[header.index(column)] = ""
        return [lines[0], *lines[1:row], ",".join(cells), *lines[row + 1:]]

    return mutate


@pytest.mark.parametrize("column", ["nucleus_id", "corrected_row_px", "corrected_col_px", "track_id", "generation"])
def test_a_required_value_that_is_empty_is_refused_with_its_place(tmp_path, column):
    path = _write_links(tmp_path, _blank(column, 3))
    with pytest.raises(tt.TrackFormatError) as err:
        tt.read_links(path)
    message = str(err.value)
    assert path.name in message and repr(column) in message and "empty" in message and "row 3" in message


def test_a_half_written_link_is_refused_on_read(tmp_path):
    for column in ("prev_timepoint", "prev_nucleus_id"):
        path = _write_links(tmp_path, _blank(column, 2))  # data row 2 has a link
        with pytest.raises(tt.TrackFormatError) as err:
            tt.read_links(path)
        assert "only one of prev_timepoint and prev_nucleus_id" in str(err.value) and "row" in str(err.value)


def test_a_cell_with_a_missing_identity_or_position_is_named():
    base = [("001", "T1", 1, None, None, 0.0, 0.0), ("001", "T2", 1, "T1", 1, 1.0, 1.0)]
    for column, bad in (("nucleus_id", pd.NA), ("fov", pd.NA), ("timepoint", pd.NA)):
        links = make_links(base)
        links[column] = links[column].astype(object)
        links.loc[1, column] = bad
        with pytest.raises(ValueError) as err:
            tt.derive_track_columns(links, WELL_TIMEPOINTS)
        assert f"no {column}" in str(err.value) and "row 1" in str(err.value)
    links = make_links(base)
    links.loc[1, "corrected_col_px"] = np.nan
    with pytest.raises(ValueError) as err:
        tt.derive_track_columns(links, WELL_TIMEPOINTS)
    assert "('001', 'T2', 1)" in str(err.value) and "corrected_col_px" in str(err.value)


def test_an_unknown_shape_with_no_drift_is_lost_not_a_crash():
    rows = [("001", "T1", 1, None, None, 0.0, 0.0), ("001", "T2", 1, "T1", 1, 0.0, 0.0)]
    field = {"timepoints": ["T1", "T2"], "gaps": [], "shape_px": None, "drift": {}}
    cells = tt.derive_track_columns(make_links(rows), WELL_TIMEPOINTS)
    table = tt.track_table(cells, well_timepoints=WELL_TIMEPOINTS, fields={"001": field})
    assert row_of(table, 1).fate == "present_at_end"
    field["timepoints"] = ["T1", "T2", "T3"]
    table = tt.track_table(cells, well_timepoints=WELL_TIMEPOINTS, fields={"001": field})
    assert row_of(table, 1).fate == "lost"  # in the corner, but an unknown shape never means left_field


def test_two_centroids_for_one_cell_are_refused():
    links, centroids = _one_cell_over_three_timepoints()
    twice = pd.concat([centroids, centroids.iloc[[1]].assign(row=99.0)], ignore_index=True)
    drift = {"001": {"T1": [0, 0], "T2": [0, 0], "T3": [0, 0]}}
    with pytest.raises(ValueError) as err:
        tt.add_positions(links, twice, drift)
    assert "('001', 'T2', 1)" in str(err.value) and "two centroids" in str(err.value)


def test_a_record_format_version_must_be_a_positive_integer(tmp_path):
    path = tmp_path / "A01_record.json"
    for version in (0, -1):
        path.write_text(json.dumps({"format_version": version}))
        with pytest.raises(tt.TrackFormatError) as err:
            tt.read_record(path)
        assert "A01_record.json" in str(err.value) and "positive" in str(err.value)
    path.write_text(json.dumps({"format_version": 1}))
    assert tt.read_record(path)["format_version"] == 1


def _manual_column_rows(heading: str) -> list[tuple[str, str, str, str]]:
    """The ``| `column` | kind | unit | meaning |`` rows of the manual's ``#### <heading>`` section, in order."""
    import re
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "_Docs" / "Markdowns" / "README_WellViewer.md").read_text(encoding="utf-8")
    start = text.index(f"#### {heading}\n")
    end = text.index("\n#### ", start + 1)
    section = text[start:end]
    row = re.compile(r"^\| `([^`]+)` \| (\w+) \| ([^|]+?) \| ([^|]+?) \|$", re.MULTILINE)
    rows = row.findall(section)
    # every table line that is not a header or a separator must have been read as a row, whatever its name holds
    body = [line for line in section.splitlines()
            if line.startswith("| ") and not line.startswith("| Column ") and not line.startswith("|---")]
    assert len(body) == len(rows), [line for line in body if not row.match(line)]
    return rows


def test_the_manual_s_column_tables_are_what_describe_columns_says():
    """The two tables in the manual's tracking-files section are `describe_columns()` pasted: a column added, renamed or
    reworded there without the manual changing fails here, as does a manual row nobody generated."""
    rows = _manual_column_rows("The tracking files")
    described = tt.describe_columns()
    expected = [(c, e["kind"], e["unit"] or "—", e["meaning"]) for part in ("links", "tracks")
                for c, e in described[part].items()]
    assert rows == expected
    assert len(rows) == len(tt.LINK_COLUMNS) + len(tt.TRACK_COLUMNS)


def test_a_record_without_drift_axes_is_read_as_xy_only():
    record = make_record(_FILE_FIELDS)
    assert tt.record_drift_axes(record) == ["y", "x"] == record["parameters"]["drift_axes"]
    del record["parameters"]["drift_axes"]                       # a record of stage 1
    assert tt.record_drift_axes(record) == ["y", "x"]
    record["parameters"]["drift_axes"] = ["z", "y", "x"]
    assert tt.record_drift_axes(record) == ["z", "y", "x"]
