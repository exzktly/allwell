"""``tests/_real_state.py``: a stand-in built from a real class takes only the fields that class declares."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from tests._real_state import real, runtime_with


@dataclass
class _Slice:
    threshold: float = 1.0


def test_a_declared_field_is_set_on_an_instance_of_the_class():
    made = real(_Slice, threshold=4.0)
    assert type(made) is _Slice and made.threshold == 4.0


def test_an_undeclared_field_is_refused_by_name():
    with pytest.raises(AttributeError, match="_Slice declares no 'treshold'"):
        real(_Slice, treshold=4.0)


def test_a_runtime_namespace_reads_none_for_what_the_test_did_not_set():
    made = runtime_with(heatmap={"layouts": []})
    assert made.heatmap.layouts == [] and made.heatmap.colorbar is None
