"""``util.timepoint.hours_label`` / ``label``: the one way the interface writes a timepoint (UX review U10)."""

from __future__ import annotations

from util import timepoint


def test_hours_are_written_with_a_space_and_h():
    assert [timepoint.hours_label(h) for h in (0, 0.0, 24, 1.5, 52.5)] == ["0 h", "0 h", "24 h", "1.5 h", "52.5 h"]


def test_every_spelling_of_one_timepoint_is_written_the_same():
    assert {timepoint.label(v) for v in ("24", "24.0", "24h", "24 h", 24, 24.0, "1d")} == {"24 h"}


def test_a_token_that_names_no_hours_is_kept_as_it_is():
    assert timepoint.label("pre-drug") == "pre-drug" and timepoint.label(" washout ") == "washout"


def test_an_ordinal_is_not_written_as_a_time_it_never_claimed():
    """``parse_hours`` gives ``T1`` / ``tp3`` / ``d2`` a number to sort and key by, and ``label`` wrote that number
    as hours: a plate imaged as T1…T5 read "1 h"…"5 h" on every list. A token with a unit or a bare number states
    its hours; an ordinal, ``nan`` and ``inf`` do not, and are written as they are."""
    assert [timepoint.label(v) for v in ("T1", "tp3", "d2", "nan", "inf")] == ["T1", "tp3", "d2", "nan", "inf"]
    assert [timepoint.label(v) for v in ("2d", "1d4h", "90m", "0.5")] == ["48 h", "28 h", "1.5 h", "0.5 h"]
