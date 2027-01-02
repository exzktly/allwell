"""``Infinity``, which JSON written by Python may hold, where a saved heat map layout wants an index."""

from __future__ import annotations

import json

import pytest

from review.domain.heatmap_layout import layouts_from_dict


@pytest.mark.parametrize("axis", ["row", "col"])
def test_a_cell_with_an_infinite_index_is_left_out_and_the_rest_of_its_layout_kept(axis):
    saved = json.loads('[{"name": "mine", "rows": 1, "cols": 2, "cells": [{"row": 0, "col": 0, "wells": ["A01"]}, '
                       '{"row": 0, "col": 1, "wells": ["A02"]}]}]')
    saved[0]["cells"][0][axis] = float("inf")
    lost: list = []

    (layout,) = layouts_from_dict(saved, lost)

    assert layout.cells == {(0, 1): ["A02"]} and lost == [("cell", 0, 0)]


@pytest.mark.parametrize("axis", ["row", "col"])
def test_an_infinite_typed_label_index_is_left_out_and_the_others_kept(axis):
    saved = [{"name": "mine", "rows": 2, "cols": 2, "cells": [], f"{axis}_labels_typed": [float("inf"), 1]}]
    lost: list = []

    (layout,) = layouts_from_dict(saved, lost)

    assert getattr(layout, f"{axis}_labels_typed") == [1] and lost == []
