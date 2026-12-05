"""``util.timepoint.hours_label`` / ``label``: the one way the interface writes a timepoint (UX review U10)."""

from __future__ import annotations

from util import timepoint


def test_hours_are_written_with_a_space_and_h():
    assert [timepoint.hours_label(h) for h in (0, 0.0, 24, 1.5, 52.5)] == ["0 h", "0 h", "24 h", "1.5 h", "52.5 h"]


def test_every_spelling_of_one_timepoint_is_written_the_same():
    assert {timepoint.label(v) for v in ("24", "24.0", "24h", "24 h", 24, 24.0, "1d")} == {"24 h"}


def test_a_token_that_names_no_hours_is_kept_as_it_is():
    assert timepoint.label("pre-drug") == "pre-drug" and timepoint.label(" washout ") == "washout"
