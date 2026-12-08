"""The shared acquisition-time helpers (``review/domain/acquisition_time.py``): exact values, no feature involved."""

from __future__ import annotations

from datetime import datetime, timezone

from review.domain.acquisition_time import (
    label_hours, parse_start, read_acquisition_record, record_candidates, recorded_hours,
)
from util.acquisition_record import RECORD_FILENAME, new_record, new_timepoint, write_record_file


def _record(starts: dict) -> dict:
    record = new_record()
    record["timepoints"] = {tp: new_timepoint(started_at=at) for tp, at in starts.items()}
    record["tiles"] = [{"well": "A01", "field": "1", "timepoint": tp, "mosaic_xy_px": None, "stage_xy_um": None}
                       for tp in starts]
    return record


def test_the_record_is_looked_for_in_the_dataset_then_beside_it(tmp_path):
    out = tmp_path / "plate" / "out"
    assert record_candidates(out) == [out / "in" / RECORD_FILENAME, out.parent / "in" / RECORD_FILENAME]


def test_a_record_inside_the_dataset_is_found(tmp_path):
    out = tmp_path / "out"
    (out / "in").mkdir(parents=True)
    record = _record({"T0": "2024-05-01T10:00:00Z"})
    write_record_file(out / "in" / RECORD_FILENAME, record)
    assert read_acquisition_record(out) == (record, "")


def test_a_record_beside_the_dataset_is_found(tmp_path):
    out = tmp_path / "plate" / "out"
    out.mkdir(parents=True)
    (out.parent / "in").mkdir()
    record = _record({"T0": "2024-05-01T10:00:00Z", "T1": "2024-05-01T10:30:00Z"})
    write_record_file(out.parent / "in" / RECORD_FILENAME, record)
    assert read_acquisition_record(out) == (record, "")


def test_no_record_is_reported_as_absent(tmp_path):
    assert read_acquisition_record(tmp_path / "out") == (None, "there is no acquisition record")


def test_an_unreadable_record_says_so_with_the_reason(tmp_path):
    out = tmp_path / "out"
    (out / "in").mkdir(parents=True)
    path = out / "in" / RECORD_FILENAME
    path.write_text("{not json")
    record, why = read_acquisition_record(out)
    assert record is None
    assert why.startswith("the acquisition record cannot be read (Cannot read ")
    assert str(path) in why


def test_parse_start_reads_iso_text_and_nothing_else():
    assert parse_start("2024-05-01T10:00:00Z") == datetime(2024, 5, 1, 10, tzinfo=timezone.utc)
    assert parse_start("  2024-05-01T10:00:00  ") == datetime(2024, 5, 1, 10)
    for bad in (None, "", "   ", "yesterday", 5):
        assert parse_start(bad) is None


def test_recorded_hours_are_since_the_earliest_start():
    record = _record({"T1": "2024-05-01T10:30:00Z", "T0": "2024-05-01T10:00:00Z", "T2": "2024-05-01T12:00:00Z"})
    assert recorded_hours(record, ["T0", "T1", "T2"]) == ({"T0": 0.0, "T1": 0.5, "T2": 2.0}, "")


def test_recorded_hours_refuse_in_words():
    assert recorded_hours(None, ["T0"]) == ({}, "there is no acquisition record")
    missing = _record({"T0": "2024-05-01T10:00:00Z", "T1": None})
    assert recorded_hours(missing, ["T0", "T1"]) == ({}, "the acquisition record has no start time for timepoint 'T1'")
    assert recorded_hours(_record({}), []) == ({}, "there are no timepoints")
    mixed = _record({"T0": "2024-05-01T10:00:00Z", "T1": "2024-05-01T11:00:00"})
    assert recorded_hours(mixed, ["T0", "T1"]) == ({}, "the record's start times mix clocks with and without a timezone")


def test_label_hours_keeps_only_labels_that_are_times():
    assert label_hours(["0h", "1h", "90m", "treated"]) == {"0h": 0.0, "1h": 1.0, "90m": 1.5}
    assert label_hours(["nan", "inf"]) == {}
