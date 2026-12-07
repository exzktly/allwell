"""What the Lineage view draws, worked out from the page's state and its last collection, before any matplotlib.

:func:`plan_lineage` chooses the lineage (:func:`lineage_compute.choose_entry`), lays it out, reads its branches' values,
fixes the colour range and words the title, axes, caption and status line. It returns everything
:func:`renderer.draw_lineage` needs and everything the controller says about the drawing; it reads, and writes nothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from review.features.tracking import caption_compute, lineage_compute, renderer
from review.features.tracking._lineage_reads import lineage_entries


@dataclass(frozen=True)
class LineagePlan:
    """One Lineage drawing: the subject, its layout and values, and the words around them."""

    entry: lineage_compute.LineageEntry
    layout: lineage_compute.LineageLayout
    values: dict
    timepoints: dict
    fov: str
    colour: tuple | None
    focus: int | None
    labels: renderer.LineageLabels
    status: str
    height_in: float


def _typed_limits(ctx) -> tuple[float | None, float | None]:
    """The color limits Properties holds for this figure (``c_lim_min`` and ``c_lim_max``); half-typed text is none."""
    from review.core.plot_style import figure_prefs

    fig = ctx.widgets.get_or_none("_tr_fig")
    if fig is None:
        return None, None
    prefs = figure_prefs(ctx, fig)
    out = []
    for key in ("c_lim_min", "c_lim_max"):
        try:
            text = str(prefs.get(key, "")).strip()
            value = float(text) if text else None
        except ValueError:
            value = None
        out.append(value if value is not None and math.isfinite(value) else None)
    return out[0], out[1]


def plan_lineage(ctx, st) -> LineagePlan | None:
    """The plan for the open Lineage view, or ``None`` when no lineage is listed (nothing is collected, or no well has
    a track with an included cell)."""
    from review.data.metric_labels import value_column_label

    entries = lineage_entries(ctx)
    entry, of_focus = lineage_compute.choose_entry(entries, st.lineage, st.focus, st.data)
    if entry is None:
        return None
    wd = st.data[entry.well]
    hours = wd.hours
    layout = lineage_compute.layout_lineage(wd.table, entry.root, (lambda i: float(hours[i])) if hours is not None
                                            else float)
    values = lineage_compute.branch_values(wd.cells, layout)
    colour = (lineage_compute.colour_range([v for _x, v in values.values()])
              if st.colour_by == "measurement" else None)
    colour_text = lineage_compute.colour_sentence(colour, *_typed_limits(ctx))
    root_row = wd.table[wd.table["track_id"] == entry.root]
    fov = str(root_row["fov"].iloc[0]) if len(root_row) else ""
    focus = st.focus[1] if st.focus and st.focus[0] == entry.well and st.focus[1] in layout.branches else None
    labels = renderer.LineageLabels(
        title=f"Lineage {entry.root} · {entry.well} · field {fov}",
        x=caption_compute.traces_x_label("time", hours is not None),
        colour=value_column_label(wd.column),
        caption=tuple(lineage_compute.lineage_caption(layout, root=entry.root, well=entry.well, fov=fov,
                                                      colour_text=colour_text)))
    return LineagePlan(entry, layout, values, lineage_compute.branch_timepoints(wd.cells, layout), fov, colour, focus,
                       labels, lineage_compute.lineage_status(entry, of_focus=of_focus),
                       renderer.figure_height(len(layout.leaf_order)))
