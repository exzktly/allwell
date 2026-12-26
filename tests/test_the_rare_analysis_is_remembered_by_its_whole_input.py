"""``tests/_rare_once.py`` hands back a result only for exactly the input it was computed from."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from review.features.nanowell.rare_data_compute import RareParams
from tests import _rare_once


@pytest.fixture
def counted(monkeypatch):
    monkeypatch.setattr(_rare_once, "_RESULTS", {})
    calls = []

    def analyse(table, params, *, value_label):
        calls.append(value_label)
        return {"rows": [len(calls)]}
    return _rare_once.remembered(analyse), calls


def _table(value=2.0, dtype="float64"):
    return pd.DataFrame({"well": ["A01", "B01"], "value": pd.Series([1.0, value], dtype=dtype)})


def test_the_same_input_is_computed_once_and_each_caller_gets_its_own_copy(counted):
    analyse, calls = counted
    first = analyse(_table(), RareParams(), value_label="FC")
    first["rows"].append("changed by a test")
    assert analyse(_table(), RareParams(), value_label="FC") == {"rows": [1]} and len(calls) == 1


@pytest.mark.parametrize("table, params, label", [
    (_table(value=2.0000001), RareParams(), "FC"),
    (_table().rename(columns={"value": "other"}), RareParams(), "FC"),
    (_table().set_axis([5, 6]), RareParams(), "FC"),
    (_table(), replace(RareParams(), seed=RareParams().seed + 1), "FC"),
    (_table(), RareParams(), "Count"),
], ids=["a value", "a column", "the index", "a parameter", "the label"])
def test_any_change_to_the_input_is_computed_again(counted, table, params, label):
    analyse, calls = counted
    analyse(_table(), RareParams(), value_label="FC")
    analyse(table, params, value_label=label)
    assert len(calls) == 2


def test_attributes_kept_beside_the_table_are_part_of_the_input(counted):
    analyse, calls = counted
    noted = _table()
    noted.attrs["note"] = "x"
    analyse(_table(), RareParams(), value_label="FC")
    analyse(noted, RareParams(), value_label="FC")
    assert len(calls) == 2


def test_an_analysis_that_failed_is_tried_again(counted, monkeypatch):
    calls = []

    def fails(table, params, *, value_label):
        calls.append(1)
        raise ValueError("no")
    for _ in range(2):
        with pytest.raises(ValueError):
            _rare_once.remembered(fails)(_table(), RareParams(), value_label="FC")
    assert len(calls) == 2


def test_a_column_of_another_dtype_with_the_same_values_is_computed_again(counted):
    """A categorical column and an object column of the same values give ``to_dict`` the same lists. Wrong implementation:
    a key without the dtypes, which handed the categorical table the object table's result (WEEKLY_REVIEW_DEC26_TRACKER.md
    H3)."""
    analyse, calls = counted
    plain = pd.DataFrame({"well": ["A01", "B01"], "value": [1.0, 2.0]})
    categorical = plain.astype({"well": "category"})
    analyse(plain, RareParams(), value_label="FC")
    analyse(categorical, RareParams(), value_label="FC")
    assert len(calls) == 2


def test_an_input_that_cannot_be_pickled_is_computed_not_refused(counted):
    """Wrong implementation: letting the key's ``PicklingError`` escape into the test that asked for an analysis."""
    analyse, calls = counted
    held = _table()
    held.attrs["callback"] = lambda: None
    assert analyse(held, RareParams(), value_label="FC") == {"rows": [1]}
    assert analyse(held, RareParams(), value_label="FC") == {"rows": [2]} and len(calls) == 2
