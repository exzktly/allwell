"""The tables a tracked well is made of (``pipeline/track_tables.py``): derive, per-track table, files, key, ids.

Every table here is built by hand, with rows deliberately out of time, field and id order, so a function that
trusts the row order, or numbers by the wrong rule, produces other ids than the literals asserted.
"""

from __future__ import annotations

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
