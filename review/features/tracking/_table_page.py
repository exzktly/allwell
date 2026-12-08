"""What the Table view lists, worked out from the page's state and its last collection, before any widget.

:func:`plan_table` is the one place the page asks which tracks the table holds, for the view that shows them and for
*Save track table…* that writes them, so the file is the table as it is on screen. It reads, and writes nothing.
"""

from __future__ import annotations

from review.features.tracking import _units_page, collect, table_compute


def plan_table(ctx, st) -> table_compute.TrackTable | None:
    """The table of the page's usable wells under the Table's three filters, or ``None`` when no page well that has been
    read is usable (the page's empty state, or its tracks still being read, then says why)."""
    if st.data is None:
        return None
    wells = {w: st.data[w] for w in collect.page_wells(ctx) if w in st.data and st.data[w].status.kind == "usable"}
    if not wells:
        return None
    return table_compute.table_rows(wells, _units_page.page_units(wells), start=st.table_start, fate=st.table_fate,
                                    search=st.table_search)
