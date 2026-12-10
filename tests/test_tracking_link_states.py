"""Row C1: which cells have no parent and which have no daughter (``link_state_compute``), on the real tables.

The fixture's script (``tests/fixtures/tracked_dataset.py``) is read here by hand, never through the module under test:
nucleus 9 exists only at timepoint index 3 (nothing before it, nothing after it, and the field runs 0 to 11), nuclei 7
and 8 stop at indices 5 and 6, nucleus 2 divides at index 3 into 3 and 4, and nucleus 3 into 5 and 6 at index 8. The
field's first timepoint is index 0 and its last 11, which is where the two exemptions are.
"""

from __future__ import annotations

import pandas as pd
import pytest

from review.features.tracking import link_state_compute as ls
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset, timepoint_token

TP = timepoint_token


@pytest.fixture(scope="module")
def tracks(tmp_path_factory):
    from review.data import track_store

    ds = build_tracked_dataset(tmp_path_factory.mktemp("link_states"), wells=("A01",), fovs=("001",), gap_fov=None,
                               copies={})
    track_store.clear_memo()
    got = track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)
    yield got
    track_store.clear_memo()


def _states(tracks):
    bounds = ls.field_bounds(tracks.record, tracks.links)
    return ls.states_by_cell(tracks.links, bounds), bounds


def test_the_bounds_are_the_field_s_first_and_last_timepoint_in_the_record(tracks):
    _states_, bounds = _states(tracks)
    assert bounds == {"001": (TP(0), TP(11))}


def test_a_cell_alone_in_a_middle_frame_has_no_parent_and_no_daughter(tracks):
    states, _ = _states(tracks)
    assert states[("001", TP(3), 9)] == ls.BOTH


def test_the_first_timepoint_is_never_no_parent_and_the_last_never_no_daughter(tracks):
    states, _ = _states(tracks)
    # Nucleus 1 and 7 start at index 0 with no parent; 1 ends at index 11 with no daughter. All three are exempt.
    assert states[("001", TP(0), 1)] == ls.NEITHER
    assert states[("001", TP(0), 7)] == ls.NEITHER
    assert states[("001", TP(11), 1)] == ls.NEITHER
    assert states[("001", TP(11), 4)] == ls.NEITHER


def test_a_track_that_stops_before_the_last_timepoint_ends_in_a_cell_with_no_daughter(tracks):
    states, _ = _states(tracks)
    assert states[("001", TP(5), 7)] == ls.NO_DAUGHTER
    assert states[("001", TP(6), 8)] == ls.NO_DAUGHTER
    assert states[("001", TP(4), 7)] == ls.NEITHER          # a cell in the middle of a track is linked both ways


def test_a_division_is_its_own_state_for_the_mother_where_she_divides_and_both_daughters_where_they_appear(tracks):
    """Row U78: never a missing link for either side, and drawn in its own ink; every other cell keeps the state it had."""
    states, _ = _states(tracks)
    assert states[("001", TP(3), 2)] == ls.DIVISION         # the mother, with two daughters
    assert states[("001", TP(4), 3)] == ls.DIVISION         # both daughters, where they appear
    assert states[("001", TP(4), 4)] == ls.DIVISION
    assert states[("001", TP(2), 2)] == ls.NEITHER          # the mother before the frame she divides in
    assert states[("001", TP(5), 4)] == ls.NEITHER          # a daughter after the frame she appears in
    divisions = {k for k, v in states.items() if v == ls.DIVISION}
    assert {(t, n) for _f, t, n in divisions} == {(TP(3), 2), (TP(4), 3), (TP(4), 4), (TP(7), 3), (TP(8), 5), (TP(8), 6)}


def test_a_problem_state_wins_over_the_division():
    """A mother with no parent is drawn *no parent*, and a daughter with no daughter of her own *no daughter*: what needs fixing
    is what a reader looks for first."""
    links = pd.DataFrame({
        "fov": ["001"] * 4, "timepoint": ["t1", "t2", "t2", "t3"], "nucleus_id": [1, 2, 3, 2],
        "prev_timepoint": [pd.NA, "t1", "t1", "t2"], "prev_nucleus_id": pd.array([pd.NA, 1, 1, 2], dtype="Int64")})
    bounds = {"001": ("t0", "t3")}
    got = dict(zip(links["nucleus_id"].astype(str) + "@" + links["timepoint"], ls.link_states(links, bounds)))
    assert got == {"1@t1": ls.NO_PARENT, "2@t2": ls.DIVISION, "3@t2": ls.NO_DAUGHTER, "2@t3": ls.NEITHER}


def test_every_cell_of_the_table_has_exactly_one_state(tracks):
    states, _ = _states(tracks)
    assert len(states) == len(tracks.links)
    assert set(states.values()) == {ls.NEITHER, ls.NO_DAUGHTER, ls.BOTH, ls.DIVISION}


def test_the_ends_are_the_fields_and_never_the_frames_on_screen():
    """A cell with no parent in the middle of the field's own timepoints is a defect even when it is the first cell the
    caller holds. The record says the field runs t0 to t5; the rows given are only t2 and t3, as a viewer that has loaded
    only those frames would hold them. Taking the first held timepoint as the field's first (the wrong rule) would call the
    t2 cell linked."""
    links = pd.DataFrame({
        "fov": ["001", "001"], "timepoint": ["t2", "t3"], "nucleus_id": [1, 2],
        "prev_timepoint": [pd.NA, "t2"], "prev_nucleus_id": pd.array([pd.NA, 1], dtype="Int64")})
    record = {"timepoints": ["t0", "t1", "t2", "t3", "t4", "t5"],
              "fields": {"001": {"timepoints": ["t0", "t1", "t2", "t3", "t4", "t5"]}}}
    bounds = ls.field_bounds(record, links)
    assert bounds == {"001": ("t0", "t5")}
    got = ls.states_by_cell(links, bounds)
    assert got == {("001", "t2", 1): ls.NO_PARENT, ("001", "t3", 2): ls.NO_DAUGHTER}


def test_a_field_the_record_lists_no_timepoints_for_takes_its_bounds_from_its_rows():
    links = pd.DataFrame({
        "fov": ["001"] * 3, "timepoint": ["t0", "t1", "t2"], "nucleus_id": [1, 1, 1],
        "prev_timepoint": [pd.NA, "t0", "t1"], "prev_nucleus_id": pd.array([pd.NA, 1, 1], dtype="Int64")})
    record = {"timepoints": ["t0", "t1", "t2"], "fields": {"001": {"status": "tracked"}}}
    bounds = ls.field_bounds(record, links)
    assert bounds == {"001": ("t0", "t2")}
    assert set(ls.states_by_cell(links, bounds).values()) == {ls.NEITHER}


def test_a_field_with_no_known_bounds_is_judged_without_exemption():
    """Not knowing where a field ends must not hide a missing parent: the cell is reported."""
    links = pd.DataFrame({
        "fov": ["009"], "timepoint": ["t0"], "nucleus_id": [1],
        "prev_timepoint": [pd.NA], "prev_nucleus_id": pd.array([pd.NA], dtype="Int64")})
    assert ls.states_by_cell(links, {}) == {("009", "t0", 1): ls.BOTH}


def test_an_empty_table_has_no_states():
    empty = pd.DataFrame({c: [] for c in ("fov", "timepoint", "nucleus_id", "prev_timepoint", "prev_nucleus_id")})
    assert ls.states_by_cell(empty, {}) == {}
    assert len(ls.link_states(empty, {})) == 0
