"""Which Properties controls the Tracking figure can honour (``review/domain/style_facets.py``).

Read by the Properties sidebar through this feature's ``FeatureDescriptor.style_facets``. Every facet is answered:
``has`` for those the renderer reads or the style pass acts on here, ``lacks`` with the reason for the rest.
``tests/test_every_properties_figure_declares_its_facets.py`` holds the declaration to the vocabulary and, for the
facets a PlotState field carries, to which feature packages read that field.

The page's five views share one figure (the Table view draws none). Only the Lineage view draws a color bar (its
color-by), so ``colour_limits`` is a facet the figure has and every other view withholds; the Lineage and Table views
have no log-scale axes, and the Table view has no figure at all.
"""

from __future__ import annotations

from review.domain.style_facets import UNIVERSAL, FigureFacets
from review.features.tracking.state import VIEWS

_COLOUR_BAR = "Only the Lineage view draws a color bar."
_NO_LOG = "This view's axes are time and branch position."
_NO_FIGURE = "The Table view draws no figure."
_NO_CELLS_FIGURE = "The Cells view shows the field's images, not a figure."

#: Facets withheld from the views that do not draw them, each with its reason.
_VIEW_WITHHELD = {
    "traces": {"colour_limits": _COLOUR_BAR},
    "lineage": {"log_axes": _NO_LOG},
    "divisions": {"colour_limits": _COLOUR_BAR},
    "motility": {"colour_limits": _COLOUR_BAR},
    "table": {"colour_limits": _NO_FIGURE, "log_axes": _NO_FIGURE, "legend": _NO_FIGURE, "line_marks": _NO_FIGURE,
              "point_marks": _NO_FIGURE, "axis_limits": _NO_FIGURE},
    "cells": {"colour_limits": _NO_CELLS_FIGURE, "log_axes": _NO_CELLS_FIGURE, "legend": _NO_CELLS_FIGURE,
              "line_marks": _NO_CELLS_FIGURE, "point_marks": _NO_CELLS_FIGURE, "axis_limits": _NO_CELLS_FIGURE},
}


def style_facets() -> dict[str, FigureFacets]:
    """``{figure attribute: what it has}`` for every figure this feature draws that Properties opens on."""
    return {
        "_tr_fig": FigureFacets(
            has=UNIVERSAL | {"axis_limits", "legend", "line_marks", "point_marks", "log_axes", "colour_limits"},
            lacks={
                "scatter_density": "Density coloring and gates belong to the per-cell scatter alone.",
                "cell_values": "The cell number format is the heat map's; this figure prints no cell values.",
                "colour_mode": "The Colors modes are the Line, Bar and Response renderers'; a track takes its "
                               "group's color.",
                "bar_geometry": "Bar width and group spacing are read by the bar renderer alone.",
                "beeswarm": "The points of a column are placed by the page's own jitter; nothing here reads the "
                            "point spacing.",
                "group_labels": "The group label size is the bar plot's; nothing here reads it.",
                "error_bars": "The spread is always the SD across wells, which is the page's rule and not a choice.",
                "error_kinds": "The spread is always the SD across wells, which is the page's rule and not a choice.",
                "bar_show_mode": "Read by the bar renderer alone.",
                "threshold_line": "This figure draws no threshold line.",
                "value_labels": "This figure draws no value labels.",
                "time_axis": "Times come from the acquisition record or the timepoint labels; the time rescale is "
                             "not applied here.",
                "draw_order": "Groups are drawn in the order Sample Definitions gives; there is no per-well order to "
                              "change.",
            },
            views={view: _VIEW_WITHHELD[view] for view in VIEWS},
            default_view="traces",
        ),
    }
