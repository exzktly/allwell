"""The tracking frame interval (tracker C5): which source wins, and when spacing is called uneven."""

from __future__ import annotations

import pytest

from review.domain.acquisition_time import read_acquisition_record, record_candidates
from review.domain.track_time import Interval, frame_interval

TPS = ["T0", "T1", "T2", "T3"]


def _hours(*values):
    return dict(zip(TPS, values))


def test_the_acquisition_clock_beats_the_labels_and_the_form():
    # three sources that disagree: 0.5 h, 1 h, 2 h
    got = frame_interval(TPS, recorded=_hours(0, 0.5, 1.0, 1.5), labels=_hours(0, 1, 2, 3), typed_min=120)
    assert got == Interval(0.5, "acquisition", False)


def test_a_record_missing_one_token_falls_to_the_labels():
    recorded = {"T0": 0.0, "T1": 0.5, "T2": 1.0}                     # no T3
    got = frame_interval(TPS, recorded=recorded, labels=_hours(0, 1, 2, 3), typed_min=120)
    assert got == Interval(1.0, "timepoints", False)


def test_the_typed_value_is_the_last_resort():
    assert frame_interval(TPS, recorded=None, labels={}, typed_min=15) == Interval(0.25, "form", False)
    assert frame_interval(TPS, typed_min=15) == Interval(0.25, "form", False)


def test_nothing_gives_none():
    assert frame_interval(TPS) is None
    assert frame_interval(TPS, recorded={}, labels={}, typed_min=None) is None


def test_the_interval_is_the_median_step_and_a_far_step_makes_it_uneven():
    got = frame_interval(TPS, recorded=_hours(0, 0.5, 1.0, 4.0))
    assert got.hours == 0.5                                           # the mean step would be 1.33
    assert got.uneven is True


def test_a_small_wobble_is_not_uneven():
    got = frame_interval(TPS, recorded=_hours(0, 0.5, 1.0, 1.52))
    assert got.hours == 0.5
    assert got.uneven is False


def test_a_non_increasing_dict_is_not_used():
    flat = _hours(0, 0.5, 0.5, 1.0)
    back = _hours(0, 1.0, 0.5, 1.5)
    assert frame_interval(TPS, recorded=flat, labels=_hours(0, 2, 4, 6)) == Interval(2.0, "timepoints", False)
    assert frame_interval(TPS, recorded=back, labels=back) is None


def test_one_timepoint_gives_none_from_the_dict_sources():
    assert frame_interval(["T0"], recorded={"T0": 0.0}, labels={"T0": 0.0}) is None
    assert frame_interval(["T0"], recorded={"T0": 0.0}, typed_min=30) == Interval(0.5, "form", False)


def test_the_steps_follow_the_token_order_not_the_dict_order():
    shuffled = {"T3": 1.5, "T0": 0.0, "T2": 1.0, "T1": 0.5}
    assert frame_interval(TPS, recorded=shuffled) == Interval(0.5, "acquisition", False)
    assert frame_interval(list(reversed(TPS)), recorded=shuffled) is None


@pytest.mark.parametrize("bad", [0, -5, float("nan"), float("inf"), True])
def test_a_typed_value_that_is_not_a_positive_number_is_ignored(bad):
    assert frame_interval(TPS, typed_min=bad) is None


def test_read_acquisition_record_looks_beside_the_output_folder_too(tmp_path):
    from util.acquisition_record import RECORD_FILENAME

    out = tmp_path / "plate" / "out"
    out.mkdir(parents=True)
    assert read_acquisition_record(out) == (None, "there is no acquisition record")
    assert [p.parent.parent for p in record_candidates(out)] == [out, out.parent]
    (out.parent / "in").mkdir()
    (out.parent / "in" / RECORD_FILENAME).write_text("{not json")
    record, why = read_acquisition_record(out)
    assert record is None
    assert why.startswith("the acquisition record cannot be read (")
