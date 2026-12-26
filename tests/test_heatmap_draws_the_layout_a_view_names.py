"""Which layout Heat Map draws, by the name in its state: the one of that name, or the whole plate when that is the name.

A saved figure of the plate names the plate default. On a dataset whose own layouts are others it was drawn as the first of
those: other squares, under the saved figure's title.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from review.features.heatmap.controller import active_layout
from review.features.heatmap.models import PLATE_DEFAULT_NAME, HeatmapLayout


def _ctx(name, layouts):
    return SimpleNamespace(runtime=SimpleNamespace(heatmap=SimpleNamespace(layouts=layouts)),
                           state=SimpleNamespace(heatmap=SimpleNamespace(active_layout_name=name, restored_layout=None),
                                                 dataset=SimpleNamespace(well_paths={"B02": 1, "A01": 1})))


@pytest.mark.parametrize("name, drawn", [
    ("second", "second"), (PLATE_DEFAULT_NAME, PLATE_DEFAULT_NAME), ("gone", "first"), (None, "first")])
def test_the_named_layout_is_drawn(name, drawn):
    mine = [HeatmapLayout(name=n, rows=1, cols=1, cells={(0, 0): ["A01"]}) for n in ("first", "second")]
    layout = active_layout(_ctx(name, mine))
    assert layout.name == drawn
    if drawn == PLATE_DEFAULT_NAME:
        assert sorted(w for wells in layout.cells.values() for w in wells) == ["A01", "B02"]


def test_an_agents_figure_names_that_layout():
    from review.features.agent import _draw_params

    assert _draw_params.PLATE_LAYOUT == PLATE_DEFAULT_NAME


def test_with_no_layouts_the_plate_is_drawn():
    assert active_layout(_ctx("gone", [])).name == PLATE_DEFAULT_NAME
