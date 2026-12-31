"""Scatter tab domain state.

Per-feature scalar display state for the Scatter tab — the active sub-tab
(per-cell vs per-well aggregate), the per-cell "colour by timepoint" toggle,
and the "hide gates" toggle. These used to live on the god-object as
``app._scatter_mode`` / ``_scatter_color_by_tp`` / ``_scatter_gates_hidden``
(A8 state migration).

Only the flat display scalars move here. The gate *geometry* list, per-timepoint
selection dicts, matplotlib figures/canvases, and the interaction caches stay on
the app for now — they are runtime objects, not typed-state candidates.

Qt-free: imports only stdlib.
"""

from __future__ import annotations

from dataclasses import dataclass

from review.domain.thread_scoped import ThreadScoped


@dataclass
class ScatterState(ThreadScoped):
    """Scatter feature-local display state.

    ``mode`` — ``"cells"`` (per-cell points) or ``"aggregate"`` (per-well
    aggregate) sub-tab. ``color_by_tp`` — colour per-cell points by timepoint.
    ``gates_hidden`` — hide the gate overlays (inverse of the sidebar
    "Show gates" toggle). ``apply_gates_to_points`` — plot only the cells inside
    the scatter gates, instead of the full cloud with the gates drawn over it
    (the per-cell scatter is the one view that does not filter by its own gates
    unless asked; default off keeps that). ``cut_status_posted`` — this tab put
    the "every cell was cut" notice on the status bar and still owns it, so a
    later successful redraw knows to take its own message down without
    clobbering one another part of the app has since posted there.
    ``layout`` — the per-cell scatter's Layout, as its list names it
    (``controls.LAYOUTS``): every group on one axis, or one axis per group.
    """

    #: Batch Export's scatter figure sets these two for the length of one draw, on its worker thread; there they show
    #: the figure's, and the Scatter page keeps seeing its own (``review.domain.thread_scoped``).
    THREAD_SCOPED = frozenset({"gates_hidden", "color_by_tp"})

    mode: str = "cells"
    # What the axis pickers choose (``controls.py``), as the Channel and Property lists label them; ``""`` is "the page's
    # default". The value in force is read through ``_axes.axis_channel`` / ``axis_metric_label``: a stored choice that is
    # no longer on offer reads as the default, so a dataset swap never leaves a stale entry on screen.
    ch_x: str = ""
    metric_x: str = ""
    ch_y: str = ""
    metric_y: str = ""
    agg_ch_x: str = ""
    agg_metric_x: str = ""
    agg_ch_y: str = ""
    agg_metric_y: str = ""
    # Under Observations: Nanowells the pair of nanowell metrics (their keys) each page plots; ``""`` is "the table's
    # default pair" (``observation_compute.default_axes``), and a key the table does not offer reads as the default too.
    nw_x: str = ""
    nw_y: str = ""
    agg_nw_x: str = ""
    agg_nw_y: str = ""
    color_by_tp: bool = False
    gates_hidden: bool = False
    apply_gates_to_points: bool = False
    cut_status_posted: bool = False
    layout: str = "Overlay"
