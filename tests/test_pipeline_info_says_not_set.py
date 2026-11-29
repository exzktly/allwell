"""Pipeline Info says "not set" for a value the run did not record, never a dash or "None, None" (design language,
wording; found by the design-language reconciliation)."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


@pytest.mark.parametrize("value", [None, "", "None", [], [None, None], {}])
def test_an_unrecorded_value_reads_not_set(value):
    from review.features.home.pipeline_info.tab_view import _fmt

    assert _fmt(value) == "not set"


def test_a_half_set_pair_names_the_missing_half():
    from review.features.home.pipeline_info.tab_view import _fmt

    assert _fmt([20, None]) == "20, not set"
    assert _fmt([20, 400]) == "20, 400"
    assert _fmt(False) == "no"
