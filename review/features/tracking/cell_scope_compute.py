"""What the Tracking page is about, as a :class:`CellScope` for Share ▸ Save cell data….

The file holds every included cell that is in a track, at every timepoint, of the selected wells that have usable
tracks, with every column of the loaded rows, the joined track columns among them. It does not follow the view's
filters (the shortest track and the rest): the scope's note says so.
"""

from __future__ import annotations

from review.data import track_join
from review.features.export.cell_scope_compute import CellScope, scope_from_ctx
from review.features.tracking import collect

NOTE = ("Every cell that is in a track, at every timepoint. The page's track filters do not apply to this file.")


def cell_scope(ctx) -> CellScope | None:
    """The scope of the selected wells that have usable tracks, ``None`` when there is none.

    Wells are the ``(group name, well)`` pairs of ``plot_group_well_lists`` (the list's raw group name, as
    ``review.features.export.cell_scope_compute.plotted_wells`` writes it), each kept only when its tracks are usable.
    """
    from review.data.data_loading import plot_group_well_lists

    st = ctx.state.feature_slice("tracking")
    held = (st.data or {}) if st is not None else {}

    def usable(well: str) -> bool:
        # the page's own collection has judged the wells it shows; one it has not (a hidden page, a selection that
        # has not landed) is read here, which is the memoised read the page itself would make
        data = held.get(well)
        status = data.status if data is not None else collect.well_status(track_join.load_for(ctx, well))
        return status.kind == "usable"

    wells = tuple(
        (name, well)
        for name, members, _rset in plot_group_well_lists(ctx, fallback_to_all=False)
        for well in members
        if usable(well)
    )
    if not wells:
        return None
    return scope_from_ctx(
        ctx, plot="tracking", timepoints=(), include_gate=True, tp_fallback=False, wells=wells,
        required_columns=("track_id",), notes=(("cells", NOTE),),
    )
