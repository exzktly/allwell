"""The Spatial page's controls as specs (``ui.controls``): Level, Plot type, Metric and Timepoint on the band, the colony
detection method and Min. samples and the two Summary choices beside them (each offered only where the current
level and visualisation consume it), and Recompute on its Display page.

What each control is is written here once; ``tab_view.build_spatial_tab`` renders the specs into their homes and one
:class:`ui.controls.binding.Binder` keeps them on ``SpatialState``. :class:`SpatialStore` is the only place that knows
how a path maps onto the state; a write goes through the controller's setters (``sp_set_*``), which recompute and
redraw.

The two decimal fields, ε × median NND and Boundary %, are decimal NUMBER specs offered by the same predicates
(:meth:`SpatialStore.show_colonies`, :meth:`SpatialStore.show_boundary`).
"""

from __future__ import annotations

from typing import Any

from core.safe import swallowed
from domain.tp_match import tp_close
from review.domain.spatial_compute import SUMMARY_METRICS
from review.features.spatial import controller as sp_ctrl
from review.features.spatial import distances_compute as sp_dist
from review.features.spatial import state as sp_state
from review.features.spatial.collect import available_metric_columns, available_timepoints
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from ui.text_roles import NOT_SET
from util.timepoint import hours_label

LEVEL_ORDER = (
    (sp_state.LEVEL_CELL, "Cell"),
    (sp_state.LEVEL_COLONY, "Colony"),
    (sp_state.LEVEL_INTRA, "Intra-colony"),
    (sp_state.LEVEL_SUMMARY, "Summary"),
)

LEVEL_TOOLTIP = (
    "Choose the scale of analysis.\n"
    "• Cell — per-cell metrics in the well plane "
    "(nearest-neighbour distance, k-NN density, Ripley clustering).\n"
    "• Colony — one aggregate per auto-detected colony "
    "(size, hull area, packing density, per-colony metric spread).\n"
    "• Intra-colony — each cell's position relative to its colony "
    "(distance to centroid, distance to hull edge, boundary/interior flag).\n"
    "• Summary — one scalar per (well, timepoint) frame across the "
    "current well selection. Gross cross-condition comparison, not a "
    "single-frame view. Save summary data… writes one row per (well, timepoint)."
)

VIZ_LABELS = {
    sp_state.VIZ_SPATIAL_MAP: "Spatial map",
    sp_state.VIZ_NND_HISTOGRAM: "NND histogram",
    sp_state.VIZ_RIPLEY: "Ripley L(r) − r",
    sp_state.VIZ_COLONY_SIZE: "Colony size histogram",
    sp_state.VIZ_COLONY_METRIC_DIST: "Per-colony distribution",
    sp_state.VIZ_RADIAL_PROFILE: "Radial profile",
    sp_state.VIZ_BOUNDARY_INTERIOR: "Boundary vs interior",
    sp_state.VIZ_SUMMARY_PANEL: "Summary panel",
}

VIZ_TOOLTIPS = {
    sp_state.VIZ_SPATIAL_MAP:
        "Scatter of every cell centroid in the well plane, colored by the "
        "selected metric / colony id / normalised radial position (r/R). "
        "Convex-hull overlays show colony footprints when detected.",
    sp_state.VIZ_NND_HISTOGRAM:
        "Distribution of nearest-neighbour distance (distance to each cell's "
        "single closest neighbour). The dashed vertical shows the median NND — "
        "the reference scale for the colony-detection ε multiplier.",
    sp_state.VIZ_RIPLEY:
        "Ripley's L(r) − r vs the CSR envelope (grey band = 2.5–97.5 % from "
        "Monte-Carlo random point patterns). Curve above the band means "
        "clustered at that radius; below means dispersed; inside means "
        "consistent with complete spatial randomness.",
    sp_state.VIZ_COLONY_SIZE:
        "Histogram of cells-per-colony for every colony DBSCAN / single-linkage "
        "found in the current well and timepoint. The vertical line marks the "
        "median colony size.",
    sp_state.VIZ_COLONY_METRIC_DIST:
        "One violin per colony (sorted by median), showing the within-colony "
        "spread of the selected metric. The top-left callout gives the "
        "intraclass correlation ICC(1), the one-way ANOVA estimate "
        "(MSB − MSW) / (MSB + (n₀ − 1)·MSW), beside σ²_between and σ²_within. "
        "ICC near 1 means variability is almost entirely between colonies "
        "(colony identity carries the signal); ICC near 0 means colony "
        "identity tells you nothing about it, and it can dip slightly below "
        "zero by chance. It is not σ²_between / σ²_total, which on pure "
        "noise is fixed by the colony sizes.",
    sp_state.VIZ_RADIAL_PROFILE:
        "The selected metric binned by normalised radial position (r/R = 0 at "
        "the colony centroid, 1 at the outermost cell). Points ± SEM answer "
        "'do edge cells behave differently from centre cells?'.",
    sp_state.VIZ_BOUNDARY_INTERIOR:
        "Split violin of the selected metric partitioned by distance to the "
        "colony hull edge — the bottom-N % of d_edge are 'boundary' cells, "
        "the rest are 'interior' cells. N is set by the Boundary % spinbox.",
    sp_state.VIZ_SUMMARY_PANEL:
        "Per-(well, timepoint) matrix of one summary scalar (median NND, "
        "colony count, mean colony size, packing density, ICC, …) walked "
        "across the current well selection and every loaded timepoint. Pick "
        "Heatmap for a wells × timepoints matrix or Line plot for one series "
        "per well. Save summary data… writes one long-format row per (well, timepoint) "
        "with every summary column at once.",
}

DISTANCES_TOOLTIP = (
    "How a whole-volume dataset's cells are placed.\n"
    "• 3-D — in space, in µm: X and Y from the pixel size, Z from the Z step. Nearest-neighbour and k-NN distances, "
    "local density (cells per µm³) and colony detection use all three.\n"
    "• 2-D — in the field's plane, in pixels, as for any other dataset.\n"
    + sp_dist.PLANAR_SENTENCE + " A hull of 3-D points is a volume, and these are named and reported as areas."
)

VIZ_TOOLTIP = ("Visualisation of the current level. Hover any option in the "
               "dropdown for the specific interpretation.")

METRIC_TOOLTIP = (
    "Per-cell CSV column used as the signal in color maps, radial "
    "profiles, per-colony violins, and the boundary/interior split.\n"
    "Any <channel>_<property> intensity / count column, any shape_* "
    "morphology column, and any user-defined ratio channel is eligible."
)
#: Why the Metric picker is greyed: the current visualisation does not use it.
METRIC_UNUSED = ("The current visualisation does not use the Metric picker — NND histogram / Ripley L / Colony size "
                 "are structural / statistical, not signal.")

TP_TOOLTIP = ("Spatial analysis is per frame — pick which timepoint to analyse. "
              "'First available' uses each well's smallest finite timepoint.")
#: Why the Timepoint picker is greyed at Summary level.
TP_SUMMARY = ("Summary level walks every timepoint — they are the columns of the well × timepoint matrix it draws, "
              "not a choice. Pick another Level to analyse one frame.")

METHOD_ORDER = (
    (sp_state.METHOD_DBSCAN, "DBSCAN"),
    (sp_state.METHOD_SINGLE_LINKAGE, "Single-linkage"),
)
METHOD_TOOLTIPS = {
    sp_state.METHOD_DBSCAN:
        "DBSCAN — density-based. Groups cells whose ε-neighbourhood contains "
        "≥ min-samples other cells; the rest are noise (grey in the map). "
        "Handles varied colony densities and rejects outliers.",
    sp_state.METHOD_SINGLE_LINKAGE:
        "Single-linkage hierarchical — chains any two cells closer than ε "
        "into the same colony. Simpler mental model (ε is a hard cut-off "
        "distance) but doesn't separate noise from real clusters.",
}
METHOD_TOOLTIP = (
    "Clustering algorithm. Hover DBSCAN / Single-linkage for details."
    "\n\nColonies are auto-detected — no manual annotation. Sweep these "
    "controls to change detection sensitivity live."
)
EPS_TOOLTIP = (
    "Colony-membership radius ε as a multiple of the median "
    "nearest-neighbour distance in this frame. Self-scales to the "
    "well's density — the same multiplier gives roughly the same "
    "'grain' of clustering whether cells are packed or sparse.\n"
    "Larger ε → fewer, bigger colonies. Smaller ε → more, tighter "
    "colonies (and more noise cells under DBSCAN)."
)
BOUNDARY_TOOLTIP = (
    "Fraction of each colony's cells (per colony, by percentile of "
    "distance-to-hull-edge) tagged 'boundary'. Drives the "
    "Boundary-vs-Interior violin split; 20 % is a sensible default."
)
MIN_SAMPLES_TOOLTIP = (
    "DBSCAN 'min-samples' — the minimum count of cells within ε "
    "required for a cell to seed a colony. Cells with fewer neighbours "
    "are marked noise (drawn grey on the spatial map).\n"
    "Ignored by Single-linkage (which never rejects a point)."
)
SUMMARY_METRIC_TOOLTIP = (
    "Which per-frame scalar to summarise across the (well × timepoint) "
    "grid. ICC needs a per-cell Metric selected."
)
SUMMARY_DISPLAY_TOOLTIP = (
    "Heatmap: wells × timepoints matrix, colored by the summary metric.\n"
    "Line plot: one line per well, X = timepoint, Y = summary metric."
)
RECOMPUTE_TOOLTIP = (
    "Force a fresh compute.\n"
    "Per-frame levels (Cell / Colony / Intra-colony) auto-recompute "
    "on every control change, so the button is only strictly needed "
    "at Summary level — where colony parameter / metric / well-"
    "selection changes are queued until you click it (one DBSCAN "
    "per (well × timepoint) frame is expensive to run on every "
    "keystroke)."
)


class SpatialStore:
    """The Spatial page's state as paths.

    Two lists are scans of the plate — the loaded timepoints and the columns a metric can be — so they are read when
    the page is shown or the channel changes (:meth:`reload`, from ``controller.refresh_pickers``), never on every
    control refresh."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.timepoints: list[float] = []
        self.metric_columns: list[str] = []
        self._distances: sp_dist.DatasetDistances | None = None

    @property
    def st(self):
        return self.ctx.state.feature_slice("spatial")

    @property
    def distances(self) -> sp_dist.DatasetDistances:
        """What the open dataset allows of the Distances choice, read once per :meth:`reload` (it reads the
        acquisition record, which a control refresh must not do each time)."""
        if self._distances is None:
            self._distances = sp_dist.dataset_distances(self.ctx)
        return self._distances

    def reload(self, *, timepoints: bool = True) -> None:
        self._distances = None
        if timepoints:
            try:
                self.timepoints = [float(t) for t in available_timepoints(self.ctx)]
            except Exception:
                swallowed()
                self.timepoints = []
        self.metric_columns = list(available_metric_columns(self.ctx))

    # ── what the current level and visualisation consume ────────────────────
    def show_colonies(self) -> bool:
        """Colony detection drives Colony, Intra-colony and Summary compute."""
        return self.st.level in (sp_state.LEVEL_COLONY, sp_state.LEVEL_INTRA, sp_state.LEVEL_SUMMARY)

    def show_boundary(self) -> bool:
        """Boundary % matters only for the boundary-vs-interior split at Intra-colony level."""
        return self.st.level == sp_state.LEVEL_INTRA and self.st.viz == sp_state.VIZ_BOUNDARY_INTERIOR

    def at_summary(self) -> bool:
        return self.st.level == sp_state.LEVEL_SUMMARY

    def read(self, path: str) -> Any | None:
        st = self.st
        if path == "spatial.timepoint":
            if st.timepoint is None:
                return None
            for tp in self.timepoints:
                if tp_close(tp, st.timepoint):
                    return tp
            return st.timepoint
        if path == "spatial.distances":
            # The mode the page computes in, so a control that cannot offer 3-D does not read 3-D.
            return sp_dist.effective_mode(self.distances, st.distances) or st.distances
        if path.startswith("spatial."):
            name = path.split(".", 1)[1]
            if name in ("level", "viz", "metric_col", "colony_method", "colony_min_samples",
                        "colony_eps_mult", "boundary_pct", "summary_metric_key", "summary_display"):
                return getattr(st, name)
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        setter = {
            "spatial.level": sp_ctrl.sp_set_level,
            "spatial.distances": sp_ctrl.sp_set_distances,
            "spatial.viz": lambda c, v: sp_ctrl.sp_set_viz(c, v or ""),
            "spatial.metric_col": lambda c, v: sp_ctrl.sp_set_metric(c, v or ""),
            "spatial.timepoint": sp_ctrl.sp_set_timepoint,
            "spatial.colony_method": sp_ctrl.sp_set_colony_method,
            "spatial.colony_min_samples": sp_ctrl.sp_set_colony_min_samples,
            "spatial.colony_eps_mult": sp_ctrl.sp_set_colony_eps_mult,
            "spatial.boundary_pct": sp_ctrl.sp_set_boundary_pct,
            "spatial.summary_metric_key": lambda c, v: sp_ctrl.sp_set_summary_metric(c, v or "nnd_median"),
            "spatial.summary_display": lambda c, v: sp_ctrl.sp_set_summary_display(
                c, v or sp_state.SUMMARY_DISPLAY_HEATMAP),
        }.get(path)
        if setter is None:
            raise KeyError(path)
        setter(self.ctx, value)

    def recompute(self) -> None:
        sp_ctrl.sp_recompute(self.ctx)


def _viz_options(s: SpatialStore) -> list[Option]:
    return [Option(key, VIZ_LABELS.get(key, key), tip=VIZ_TOOLTIPS.get(key, ""))
            for key in sp_state.VIZ_BY_LEVEL.get(s.st.level, ())]


def _metric_options(s: SpatialStore) -> list[Option]:
    # No metric chosen reads "not set", as every unset value does (design tracker P17).
    return [Option("", NOT_SET)] + [Option(col, col) for col in s.metric_columns]


def _metric_disabled(s: SpatialStore) -> str | None:
    return METRIC_UNUSED if s.st.viz in sp_state.METRIC_IGNORED_VIZS else None


def _timepoint_options(s: SpatialStore) -> list[Option]:
    return [Option(None, "First available")] + [Option(t, hours_label(t)) for t in s.timepoints]


def _timepoint_disabled(s: SpatialStore) -> str | None:
    return TP_SUMMARY if s.at_summary() else None


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="level", kind=k.SEGMENTED, label="Level", place=k.band(), bind="spatial.level",
                options=tuple(Option(key, label) for key, label in LEVEL_ORDER), tooltip=LEVEL_TOOLTIP,
                registry="_sp_level_seg"),
    # Only a whole-volume dataset has a Z to measure in; where 3-D cannot be used the control says why and the page
    # computes in 2-D (``distances_compute.effective_mode``).
    ControlSpec(id="distances", kind=k.SEGMENTED, label="Distances", place=k.band(), bind="spatial.distances",
                options=(Option(sp_dist.DISTANCES_2D, "2-D"), Option(sp_dist.DISTANCES_3D, "3-D")),
                visible=lambda s: s.distances.offered, disabled=lambda s: s.distances.reason,
                tooltip=DISTANCES_TOOLTIP, registry="_sp_distances_seg"),
    ControlSpec(id="viz", kind=k.CHOICE, label="Plot type", place=k.band(), bind="spatial.viz", options=_viz_options,
                tooltip=VIZ_TOOLTIP, registry="_sp_viz_cb"),
    ControlSpec(id="metric", kind=k.CHOICE, label="Metric", place=k.band(), bind="spatial.metric_col",
                options=_metric_options, disabled=_metric_disabled, tooltip=METRIC_TOOLTIP,
                registry="_sp_metric_cb"),
    ControlSpec(id="timepoint", kind=k.CHOICE, label="Timepoint", place=k.band(), bind="spatial.timepoint",
                options=_timepoint_options, disabled=_timepoint_disabled, compact=True, tooltip=TP_TOOLTIP,
                registry="_sp_tp_cb"),
    ControlSpec(id="method", kind=k.CHOICE, label="Colonies", place=k.band(), bind="spatial.colony_method",
                options=tuple(Option(key, label, tip=METHOD_TOOLTIPS[key]) for key, label in METHOD_ORDER),
                visible=lambda s: s.show_colonies(), tooltip=METHOD_TOOLTIP, registry="_sp_method_cb"),
    ControlSpec(id="eps", kind=k.NUMBER, label="ε ×median NND", place=k.band(), bind="spatial.colony_eps_mult",
                minimum=0.5, maximum=20.0, step=0.5, decimals=2, visible=lambda s: s.show_colonies(),
                tooltip=EPS_TOOLTIP, registry="_sp_eps_spin"),
    ControlSpec(id="min_samples", kind=k.NUMBER, label="Min. samples", place=k.band(),
                bind="spatial.colony_min_samples", minimum=1, maximum=50, visible=lambda s: s.show_colonies(),
                tooltip=MIN_SAMPLES_TOOLTIP, registry="_sp_min_samples_spin"),
    ControlSpec(id="boundary", kind=k.NUMBER, label="Boundary %", place=k.band(), bind="spatial.boundary_pct",
                minimum=1.0, maximum=50.0, step=1.0, decimals=1, visible=lambda s: s.show_boundary(),
                tooltip=BOUNDARY_TOOLTIP, registry="_sp_boundary_spin"),
    ControlSpec(id="summary_metric", kind=k.CHOICE, label="Summary", place=k.band(),
                bind="spatial.summary_metric_key",
                options=tuple(Option(key, label) for key, label, _units in SUMMARY_METRICS),
                visible=lambda s: s.at_summary(), tooltip=SUMMARY_METRIC_TOOLTIP, registry="_sp_summary_metric_cb"),
    # "Summary as", not "Display": the band's fixed Display button opens the inspector's Appearance tab, and a band
    # scope carrying the same word read as a second way to reach it.
    ControlSpec(id="summary_display", kind=k.CHOICE, label="Summary as", place=k.band(),
                bind="spatial.summary_display",
                options=(Option(sp_state.SUMMARY_DISPLAY_HEATMAP, "Heatmap"),
                         Option(sp_state.SUMMARY_DISPLAY_LINE, "Line plot")),
                visible=lambda s: s.at_summary(), tooltip=SUMMARY_DISPLAY_TOOLTIP,
                registry="_sp_summary_display_cb"),
    # On the page's Display page, not the band (the user's decision, #1375): the per-frame levels recompute on every
    # change, so the button matters only at Summary level.
    ControlSpec(id="recompute", kind=k.ACTION, label="Recompute", place=k.appearance("Display"),
                button=k.DEFAULT, on_press=lambda s: s.recompute(), tooltip=RECOMPUTE_TOOLTIP,
                registry="_sp_recompute_btn"),
)
