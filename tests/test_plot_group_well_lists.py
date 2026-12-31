"""Which wells a plot is about is decided in exactly one place.

It is not "the selected wells". With replicate sets defined the plotted set is
every non-hidden group's wells *plus* the solo wells toggled on, and
``selected_wells`` is ignored entirely. A second implementation of that rule —
the per-cell export writing its own — would produce a plausible file of the
wrong wells: right schema, right-looking counts, no error, nothing to notice it
with. So ``iter_plot_groups`` (pooled, for the renderers) and
``iter_plot_group_wells`` (unpooled, for the export) both go through
``plot_group_well_lists``, and these hold them to it.
"""

from __future__ import annotations


import pandas as pd
import pytest

from review.data.data_loading import (
    iter_plot_group_wells,
    iter_plot_groups,
    plot_group_well_lists,
)
from review.core.dataset_state import DatasetState
from review.core.selection_state import SelectionState
from tests._real_state import app_state, real, viewer_ctx


class _Rset:
    def __init__(self, name, wells, hidden=False):
        self.name = name
        self.wells = list(wells)
        self.hidden = hidden
        self.color = "#123456"


def _ctx(*, wells, selected=(), rsets=(), solo=()):
    frames = {w: pd.DataFrame({"well": [w] * 3, "v": [1.0, 2.0, 3.0]}) for w in wells}
    selections = [{"name": r.name, "wells": list(r.wells), "hidden": r.hidden}
                  for r in rsets]
    return viewer_ctx(
        state=app_state(
            dataset=real(DatasetState,
                well_paths={w: f"/tmp/{w}.csv" for w in wells},
                cache=frames,
            ),
            selection=real(SelectionState,
                selections=selections,
                selected_wells=set(selected),
                active_solo_wells=set(solo),
            ),
        ),
    )


@pytest.fixture(autouse=True)
def _rows_from_cache(monkeypatch):
    monkeypatch.setattr("review.data.data_loading.get_rows",
                        lambda ctx, label: ctx.state.dataset.cache[label])


def _wells_of(ctx, fallback_to_all=True):
    return sorted(w for _g, w, _df in iter_plot_group_wells(ctx, fallback_to_all))


def _lists_wells(ctx, fallback_to_all=True):
    return sorted(w for _n, wells, _r in plot_group_well_lists(ctx, fallback_to_all)
                  for w in wells)


def test_selection_branch_agrees():
    ctx = _ctx(wells=["A01", "A02", "B01"], selected=["A01", "B01"])
    assert _wells_of(ctx) == ["A01", "B01"] == _lists_wells(ctx)


def test_fallback_to_all_agrees():
    ctx = _ctx(wells=["A01", "A02"])
    assert _wells_of(ctx) == ["A01", "A02"] == _lists_wells(ctx)
    assert _wells_of(ctx, fallback_to_all=False) == []


def test_a_solo_well_beside_a_hidden_group_is_not_lost():
    """The branch a private reimplementation gets wrong.

    With groups defined, ``selected_wells`` is ignored and the plotted set is
    the visible groups plus ``active_solo_wells``. A hidden group contributes
    nothing; the solo well outside it still does.
    """
    ctx = _ctx(
        wells=["A01", "A02", "B01", "B02"],
        selected=["B02"],                      # ignored in rep-set mode
        rsets=[_Rset("visible", ["A01", "A02"]),
               _Rset("hidden", ["B01"], hidden=True)],
        solo=["B02"],
    )
    assert _wells_of(ctx) == ["A01", "A02", "B02"]
    assert _lists_wells(ctx) == ["A01", "A02", "B02"]


def test_a_solo_well_already_inside_a_group_is_not_yielded_twice():
    ctx = _ctx(
        wells=["A01", "A02"],
        rsets=[_Rset("g", ["A01", "A02"])],
        solo=["A01"],
    )
    assert _wells_of(ctx) == ["A01", "A02"]


@pytest.mark.parametrize("case", ["selection", "fallback", "repsets"])
def test_the_pooled_and_unpooled_generators_draw_the_same_wells(case):
    """The equivalence itself, across all three branches.

    ``iter_plot_groups`` cannot be asked for well tokens — its pooled frame
    carries only the filename-parsed ``well`` column — so the comparison is
    against the shared list both of them are built on, and against the row
    counts, which is what would move if the two ever disagreed.
    """
    if case == "selection":
        ctx = _ctx(wells=["A01", "A02", "B01"], selected=["A01", "B01"])
    elif case == "fallback":
        ctx = _ctx(wells=["A01", "A02"])
    else:
        ctx = _ctx(wells=["A01", "A02", "B01", "B02"],
                   rsets=[_Rset("g", ["A01", "A02"]),
                          _Rset("hidden", ["B01"], hidden=True)],
                   solo=["B02"])

    pooled_names = [name for name, _c, _df in iter_plot_groups(ctx)]
    pooled_rows = sum(len(df) for _n, _c, df in iter_plot_groups(ctx))
    list_names = [name for name, _w, _r in plot_group_well_lists(ctx)]
    unpooled_rows = sum(len(df) for _g, _w, df in iter_plot_group_wells(ctx))

    assert pooled_names == list_names
    assert pooled_rows == unpooled_rows


def test_a_well_the_dataset_no_longer_has_is_dropped_from_both():
    ctx = _ctx(wells=["A01"], rsets=[_Rset("g", ["A01", "GONE"])])
    assert _wells_of(ctx) == ["A01"]
    assert [n for n, _w, _r in plot_group_well_lists(ctx)] == ["g"]


# ── pool=False: the Distribution tab's "Pool replicates" off ────────────────


def test_unpooled_splits_each_visible_set_into_its_wells():
    """Each set's loaded wells become members of their own, in set order, with
    no set attached (each stands for itself and colours as a well); the hidden
    set stays out and the solo well stays in — the same wells as pooled."""
    ctx = _ctx(
        wells=["A01", "A02", "A03", "B01", "B02"],
        rsets=[_Rset("g", ["A02", "A01", "A03"]),
               _Rset("hidden", ["B01"], hidden=True)],
        solo=["B02"],
    )
    got = plot_group_well_lists(ctx, pool=False)
    assert got == [("A02", ["A02"], None), ("A01", ["A01"], None),
                   ("A03", ["A03"], None), ("B02", ["B02"], None)]
    pooled = sorted(w for _n, ws, _r in plot_group_well_lists(ctx) for w in ws)
    assert sorted(w for _n, ws, _r in got for w in ws) == pooled


def test_unpooled_draws_a_well_in_two_sets_once():
    ctx = _ctx(wells=["A01", "A02", "A03"],
               rsets=[_Rset("g1", ["A01", "A02"]), _Rset("g2", ["A02", "A03"])])
    assert [n for n, _w, _r in plot_group_well_lists(ctx, pool=False)] == ["A01", "A02", "A03"]


def test_unpooled_frames_hold_one_well_each():
    """Pooled, the set is one frame of every well's rows; unpooled, one frame per well."""
    ctx = _ctx(wells=["A01", "A02"], rsets=[_Rset("g", ["A01", "A02"])])
    assert [(n, len(df)) for n, _c, df in iter_plot_groups(ctx)] == [("g", 6)]
    assert [(n, len(df)) for n, _c, df in iter_plot_groups(ctx, pool=False)] == [("A01", 3), ("A02", 3)]


def test_unpooled_changes_nothing_without_sets():
    ctx = _ctx(wells=["A01", "A02", "B01"], selected=["A01", "B01"])
    assert plot_group_well_lists(ctx, pool=False) == plot_group_well_lists(ctx)
