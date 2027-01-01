"""What the Lineage view draws, worked out from the page's state and its last collection, before any matplotlib.

:func:`plan_lineage` chooses the lineage (:func:`lineage_compute.choose_entry`), or the lineages of its field for *All in
field*, lays them out, reads their branches' values, fixes one colour range and words the title, axes, caption and status
line. It returns everything
:func:`renderer.draw_lineage` needs and everything the controller says about the drawing; it reads, and writes nothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from review.data.metric_labels import value_column_label
from review.features.tracking import caption_compute, lineage_compute, renderer
from review.features.tracking._lineage_reads import current_entry, lineage_entries


@dataclass(frozen=True)
class LineagePlan:
    """One Lineage drawing: the subject, its layout and values, and the words around them. For *All in field*, ``field``
    holds the lineages drawn, ``layout`` all of them stacked, and ``entry`` the lineage the page is on."""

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
    #: The lineages of an *All in field* drawing, top to bottom; ``None`` for one lineage.
    field: tuple | None = None
    #: How many lineages that field has.
    in_field: int = 0


def _typed_limits(ctx) -> tuple[float | None, float | None]:
    """The color limits Properties holds for this figure (``c_lim_min`` and ``c_lim_max``); half-typed text is none."""
    # heavy: would load PySide6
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
    entries = lineage_entries(ctx)
    entry, of_focus = current_entry(ctx)
    if entry is None:
        return None
    wd = st.data[entry.well]
    hours = wd.hours
    of_index = (lambda i: float(hours[i])) if hours is not None else float
    many = st.lineage_show == "field"
    of_field = [e for e in entries if (e.well, e.fov) == (entry.well, entry.fov)]
    wanted = lineage_compute.drawn_of_field(of_field, only_dividing=st.lineage_dividing)
    if many:
        drawn, layout = _field_layout(wd.table, wanted, of_index)
    else:
        drawn, layout = [entry], lineage_compute.layout_lineage(wd.table, entry.root, of_index)
    values = lineage_compute.branch_values(wd.cells, layout)
    colour = (lineage_compute.colour_range([v for _x, v in values.values()])
              if st.colour_by == "measurement" else None)
    focus = st.focus[1] if st.focus and st.focus[0] == entry.well and st.focus[1] in layout.branches else None
    colour_text = lineage_compute.colour_sentence(colour, *_typed_limits(ctx),
                                                  of="these lineages'" if many else "this lineage's")
    if many:
        title = f"{entry.well} · field {entry.fov} · {len(drawn)} of {len(of_field)} lineages"
        caption = lineage_compute.field_caption(
            layout, well=entry.well, fov=entry.fov, entries=of_field, wanted=wanted, drawn=len(drawn),
            only_dividing=st.lineage_dividing, colour_text=colour_text)
        status = lineage_compute.field_status((entry.well, entry.fov), drawn=len(drawn), total=len(of_field),
                                              focus_missing=of_focus and focus is None)
        rows = len(layout.leaf_order) + lineage_compute.FIELD_GAP_ROWS * (len(drawn) - 1)
        height = renderer.field_height(rows)
    else:
        title = f"Lineage {entry.root} · {entry.well} · field {entry.fov}"
        caption = lineage_compute.lineage_caption(layout, root=entry.root, well=entry.well, fov=entry.fov,
                                                  colour_text=colour_text)
        status = lineage_compute.lineage_status(entry, of_focus=of_focus, place=entries.index(entry) + 1,
                                                total=len(entries))
        height = renderer.figure_height(len(layout.leaf_order))
    labels = renderer.LineageLabels(title=title, x=caption_compute.traces_x_label("time", hours is not None),
                                    colour=value_column_label(wd.column), caption=tuple(caption))
    return LineagePlan(entry, layout, values, lineage_compute.branch_timepoints(wd.cells, layout), entry.fov, colour, focus,
                       labels, status, height, tuple(drawn) if many else None, len(of_field))


def _field_layout(table, wanted, of_index) -> tuple[list, lineage_compute.LineageLayout]:
    """The lineages of *wanted* that fit in :data:`lineage_compute.MAX_FIELD_ROWS` rows, the first always, and their
    stacked layout."""
    drawn, layouts, rows = [], [], 0
    for entry in wanted:
        one = lineage_compute.layout_lineage(table, entry.root, of_index)
        rows += len(one.leaf_order)
        if drawn and rows > lineage_compute.MAX_FIELD_ROWS:
            break
        drawn.append(entry)
        layouts.append(one)
    return drawn, lineage_compute.stack_layouts(layouts)
