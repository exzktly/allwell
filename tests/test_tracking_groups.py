"""Row J1: the group names the Nanowells page made moved to ``review/domain/group_names.py``, and every caller still gets
the same functions."""

from __future__ import annotations


def test_the_nanowells_controller_hands_out_the_functions_that_moved():
    import review.domain.group_names as moved
    from review.features.nanowell import controller

    for name in ("named_groups", "well_names", "_with_well", "_untaken"):
        assert getattr(controller, name) is getattr(moved, name), name


def test_a_label_the_well_does_not_name_gets_the_well_beside_it():
    from review.domain.group_names import _untaken, _with_well

    assert _with_well("HeLa", "A01") == "HeLa (A01)"
    assert _with_well("A01", "A01") == "A01"
    assert _with_well("HeLa A01 10 µM", "A01") == "HeLa A01 10 µM"
    assert _untaken("HeLa", ["A01"], {}) == "HeLa"
    assert _untaken("HeLa", ["A01", "A02"], {"HeLa": ["B01"]}) == "HeLa [A01, A02]"
    assert _untaken("HeLa", ["A01"], {"HeLa": [1], "HeLa [A01]": [2]}) == "HeLa [2]"
