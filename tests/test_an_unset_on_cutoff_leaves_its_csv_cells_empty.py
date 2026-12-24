"""With no ON cutoff set, every cell is above it: a table that writes that as a share of 1.0 and a threshold of ``-inf`` states
a measurement nobody made. The figure beside it says the cutoff is not set; the cells it decides are empty."""

from __future__ import annotations

import pytest

from review.features.batch_export.controls import _plateau_problem
from review.features.export._text_checks import limit_problem
from review.features.export.service import bar_metric_row, line_metric_row

DECIDED = ("events_total", "events_per_replicate_mean", "events_per_replicate_sd", "fraction_above_threshold", "fraction_sd",
           "threshold")
POINT = (0.0, 100.0, 3.0, 0.5, 5.0, 10, 0.1, 0.0, 0.0, 1.4, 10)


def _line(**kw):
    return line_metric_row(POINT, ch="gfp", metric="mean_intensity", band_lbl="SD", **{"threshold": 1.0, **kw})


def _bar(**kw):
    return bar_metric_row(mean=100.0, spread=3.0, frac=0.5, frac_spread=0.1, has=True, n_above=5.0, n_above_spread=1.4,
                          ch="gfp", metric="mean_intensity", tp_str="0", band_lbl="SD", n_above_total=10,
                          replicate_unit="well", **{"threshold": 1.0, **kw})


@pytest.mark.parametrize("row", [_line, _bar])
def test_only_what_the_cutoff_decides_is_left_empty(row):
    with_one, without = row(), row(cut_set=False)
    assert all(with_one[c] != "" for c in DECIDED)
    assert {c for c in with_one if without[c] != with_one[c]} == set(DECIDED)
    assert {without[c] for c in DECIDED} == {""} and without["mean_gfp_mean_intensity"] == "100.000000"


@pytest.mark.parametrize("row", [_line, _bar])
def test_no_threshold_is_never_minus_infinity(row):
    assert row(threshold=float("-inf"))["threshold"] == "" and row(threshold=0.0)["threshold"] == "0.0000"


def test_a_limit_that_is_no_number_is_said():
    assert not limit_problem("4") and not limit_problem("") and limit_problem("abc")
    assert not _plateau_problem("4") and not _plateau_problem("") and _plateau_problem("abc")
