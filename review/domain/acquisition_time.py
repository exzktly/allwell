"""Turn an acquisition record and timepoint labels into hours (shared by Nanowells and Tracking).

Review reads the time axis of a dataset from the acquisition record's own clock (``in/acquisition.json``,
one recorded start per timepoint) and, when the record cannot give every timepoint a comparable start, from
the timepoint labels. Two features need exactly that, and neither may import the other (each is removable),
so the Qt-free helpers live here, in ``review/domain``, which imports nothing from a feature.

Qt-free.
"""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path


def record_candidates(data_dir: Path) -> list[Path]:
    from util.acquisition_record import RECORD_FILENAME

    return [data_dir / "in" / RECORD_FILENAME, data_dir.parent / "in" / RECORD_FILENAME]


def parse_start(text) -> datetime | None:
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def recorded_hours(record: dict | None, timepoints) -> tuple[dict, str]:
    """``timepoint -> hours since the earliest start`` from the record, or ``({}, why not)``.

    Every timepoint must have a start, and the starts must be comparable (all with a timezone, or all
    without): a mixture cannot be ordered without inventing an offset, so none of them is used.
    """
    if record is None:
        return {}, "there is no acquisition record"
    entries = record.get("timepoints") or {}
    starts = {}
    for tp in timepoints:
        start = parse_start((entries.get(tp) or {}).get("started_at"))
        if start is None:
            return {}, f"the acquisition record has no start time for timepoint {tp!r}"
        starts[tp] = start
    if not starts:
        return {}, "there are no timepoints"
    if len({s.tzinfo is None for s in starts.values()}) > 1:
        return {}, "the record's start times mix clocks with and without a timezone"
    first = min(starts.values())
    return {tp: (s - first).total_seconds() / 3600.0 for tp, s in starts.items()}, ""


def label_hours(timepoints) -> dict:
    """``timepoint -> hours`` parsed from each label; a label that is not a time is absent."""
    from util.timepoint import parse_hours

    out = {}
    for tp in timepoints:
        hours = parse_hours(tp)
        if hours is not None and math.isfinite(hours):
            out[tp] = float(hours)
    return out


def read_acquisition_record(data_dir) -> tuple[dict | None, str]:
    """The acquisition record beside *data_dir* as ``(record, why)``: the first of :func:`record_candidates`
    that exists, or ``(None, why not)`` when there is none or it cannot be read."""
    from util.acquisition_record import AcquisitionRecordError, read_record_file

    for path in record_candidates(Path(data_dir)):
        try:
            record = read_record_file(path)
        except AcquisitionRecordError as exc:
            return None, f"the acquisition record cannot be read ({exc})"
        if record is not None:
            return record, ""
    return None, "there is no acquisition record"
