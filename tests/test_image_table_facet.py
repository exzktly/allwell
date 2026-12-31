"""Faceted render layout — plan_facets groups + labels the grid from the nesting.

Fast + Qt-light: drives the pure placement planner on the plain-data render model
(``{"well","chan","tp","fov"}`` string dicts), asserting the group spacing, axis
labels, and the vertical outer strip that the rendered Image Table uses instead of
a title under every cell.
"""
from __future__ import annotations


import pytest

pytest.importorskip("PySide6")

from review.features.image_browser.image_table import facet_view as F
from review.core.dataset_state import DatasetState  # noqa: E402
from review.features.image_browser.image_table.state import ImageTableState  # noqa: E402
from tests._real_state import real  # noqa: E402
from tests._real_state import app_state, viewer_ctx


def _cell(well, chan, tp, fov="1"):
    return {"well": well, "chan": chan, "tp": tp, "fov": fov}


def _ctx(row_dims, col_dims, well_labels=None):
    st = real(ImageTableState, row_dims=row_dims, col_dims=col_dims)
    ds = real(DatasetState, well_labels=dict(well_labels or {}))
    return viewer_ctx(state=app_state(image_table=st, dataset=ds))


def test_facet_well_axis_shows_label_when_defined():
    # rows = well › channel; A01 is labelled "Control", A02 has no label.
    cells = []
    for well in ("A01", "A02"):
        for chan in ("GFP", "DAPI"):
            cells.append([_cell(well, chan, tp) for tp in ("0h",)])
    plan = F.plan_facets(_ctx(["well", "channel"], ["timepoint"],
                              well_labels={"A01": "Control"}), cells)
    groups = [t for (t, *_rest, grp) in plan.left if grp]
    assert "Control" in groups          # labelled well → its label
    assert "A02" in groups              # unlabelled well → its position


def test_facet_plan_nested_rows_group_space_and_axes():
    # rows = well › channel, cols = timepoint  → (2 wells × 2 channels) × 3 tps
    cells = []
    for well in ("A01", "A02"):
        for chan in ("GFP", "DAPI"):
            cells.append([_cell(well, chan, tp) for tp in ("0h", "24h", "48h")])
    plan = F.plan_facets(_ctx(["well", "channel"], ["timepoint"]), cells)

    assert plan.first_row == 1 and plan.first_col == 2   # 1 top label row, 2 left cols
    assert plan.spacer_rows == [3]                       # one gap between the well groups
    assert plan.spacer_cols == []
    assert plan.grid_row_of == [1, 2, 4, 5]              # rows skip the spacer slot
    assert plan.grid_col_of == [2, 3, 4]

    groups = [(t, rs) for (t, _gr, _gc, rs, _cs, grp) in plan.left if grp]
    assert ("A01", 2) in groups and ("A02", 2) in groups  # vertical strip spans its group
    inners = [t for (t, *_rest, grp) in plan.left if not grp]
    assert inners == ["GFP", "DAPI", "GFP", "DAPI"]
    tops = [t for (t, *_rest, grp) in plan.top if not grp]
    assert tops == ["0 h", "24 h", "48 h"]
    assert plan.corner == "FOV:1"                         # the one fixed dim, shown once


def test_facet_plan_flat_axes_no_group_spacing():
    cells = [[_cell("A01", chan, tp) for tp in ("0h", "24h")]
             for chan in ("GFP", "DAPI")]
    plan = F.plan_facets(_ctx(["channel"], ["timepoint"]), cells)
    assert plan.spacer_rows == [] and plan.spacer_cols == []   # nothing nested → uniform
    assert plan.first_row == 1 and plan.first_col == 1
    assert [t for (t, *_rest, grp) in plan.left if not grp] == ["GFP", "DAPI"]
    assert not any(grp for (*_x, grp) in plan.left)            # no group strips


def test_facet_plan_reads_independent_gaps():
    # The row-group and column-group gaps are separate knobs — one number can't
    # cover the different spaces in the grouped view.
    cells = [[_cell("A01", chan, tp) for tp in ("0h", "24h")]
             for chan in ("GFP", "DAPI")]
    ctx = _ctx(["channel"], ["timepoint"])
    ctx.state.image_table.row_group_gap = 40
    ctx.state.image_table.col_group_gap = 6
    plan = F.plan_facets(ctx, cells)
    assert plan.row_gap == 40 and plan.col_gap == 6


def test_facet_plan_reads_font_sizes():
    cells = [[_cell("A01", "GFP", tp) for tp in ("0h", "24h")]]
    ctx = _ctx([], ["timepoint"])
    ctx.state.image_table.label_font_pt = 20
    ctx.state.image_table.group_font_pt = 24
    plan = F.plan_facets(ctx, cells)
    assert plan.label_pt == 20 and plan.group_pt == 24


def test_facet_plan_nested_columns_group_space():
    # cols = well › timepoint  → column groups get the horizontal spacer
    cells = [[_cell(well, "GFP", tp) for well in ("A01", "A02") for tp in ("0h", "24h")]]
    plan = F.plan_facets(_ctx([], ["well", "timepoint"]), cells)
    assert plan.spacer_cols == [2]                            # gap between the well column groups
    assert plan.first_row == 2                               # two top label rows (well over tp)
    assert any(grp for (*_x, grp) in plan.top)               # a spanning well group label
    # Both extents are published so a renderer can size the grid without
    # re-deriving it from the label / spacer counts.
    assert plan.bottom_row == max(plan.grid_row_of) + 1
    assert plan.bottom_col == max(plan.grid_col_of) + 1
