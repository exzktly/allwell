"""The Multivariate page's controls as specs (``ui.controls``): the options of whichever of its four modes is shown
(Correlation's view, Dimension reduction's method and colour, Clustering's method, k and linkage, Faceting's value,
rows, columns and statistic), the Timepoint filter all four share, and the Features page: Standardize and the column
picker, a multi-select over the dataset's feature columns with each family (Intensity / Shape / Ratios) as a heading.

The four modes are page tabs (``tab_view._build_mode_tabs``), one state (``MultivariateState.mode``). A control a mode
offers is a ``visible`` predicate of that mode (:meth:`MultivariateStore.in_mode`), so a mode change is a state change
like any other and the binder re-reads which controls the page offers (``controller.refresh_controls``).

What each control is is written here once; :class:`MultivariateStore` is the only place that knows how a path maps
onto the state, and a write goes through the controller's setters (``mv_set_*``), which save, refresh and recompute.

Not specs: the mode tabs themselves (page tabs, not a control kind).
"""

from __future__ import annotations

from typing import Any

from domain.tp_match import tp_close
from review.data.data_loading import get_all_timepoints
from review.features.multivariate import controller as mv_ctrl
from review.features.multivariate import state as mv_state
from review.features.multivariate.collect import available_feature_columns, column_display_label
from ui import theme
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option, heading
from util.timepoint import hours_label

COLOR_BY = (("group", "Group"), ("well", "Well"), ("timepoint", "Timepoint"), ("cluster", "Cluster"))
FACET_FACTORS = (("well", "Well"), ("timepoint", "Timepoint"), ("group", "Group"))
AGGS = ("mean", "median", "count", "std")
DIMRED_METHODS = (("pca", "PCA"), ("umap", "UMAP"), ("tsne", "t-SNE"))
LINKAGES = ("ward", "average", "complete", "single")

STANDARDIZE_TIP = ("Z-score each feature before PCA / clustering "
                   "(essential when features span different units)")
#: Why Standardize is greyed in Correlation mode.
STANDARDIZE_NOT_USED = "Correlation is scale-invariant, so it does not standardize."


class MultivariateStore:
    """The Multivariate page's state as paths.

    Two lists are scans of the plate — the loaded timepoints and the feature columns the Value can be — so they are
    read when the page is shown or the channel changes (:meth:`reload`, from ``controller.mv_refresh_inputs``), never
    on every control refresh."""

    #: The path's field on ``MultivariateState`` and the controller setter a write goes through.
    _SETTERS = {
        "corr_view": mv_ctrl.mv_set_corr_view, "dimred_method": mv_ctrl.mv_set_dimred_method,
        "color_by": mv_ctrl.mv_set_color_by, "cluster_method": mv_ctrl.mv_set_cluster_method,
        "cluster_count": mv_ctrl.mv_set_cluster_count, "linkage_method": mv_ctrl.mv_set_linkage,
        "standardize": mv_ctrl.mv_set_standardize, "facet_value_col": mv_ctrl.mv_set_facet_value,
        "facet_row": mv_ctrl.mv_set_facet_row, "facet_col": mv_ctrl.mv_set_facet_col,
        "facet_agg": mv_ctrl.mv_set_facet_agg,
    }

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.timepoints: list[float] = []
        self.feature_columns: list[tuple[str, str]] = []        # (column, label)
        self.feature_families: list[tuple[str, list[tuple[str, str]]]] = []     # (family, [(column, label)])
        self.methods = mv_ctrl.mv_dimred_methods_available()

    @property
    def st(self):
        return self.ctx.state.feature_slice("multivariate")

    def reload(self) -> None:
        self.timepoints = [float(t) for t in get_all_timepoints(self.ctx)]
        self.feature_families = [(family, [(col, column_display_label(self.ctx, col)) for col in cols])
                                 for family, cols in available_feature_columns(self.ctx).items()]
        self.feature_columns = [pair for _family, pairs in self.feature_families for pair in pairs]

    def in_mode(self, mode: str) -> bool:
        return self.st.mode == mode

    def read(self, path: str) -> Any | None:
        st = self.st
        if path == "multivariate.timepoint":
            if not st.timepoints:
                return None
            for tp in self.timepoints:
                if tp_close(tp, st.timepoints[0]):
                    return tp
            return st.timepoints[0]
        if path == "multivariate.feature_cols":
            return frozenset(st.feature_cols)
        field = path.split(".", 1)[1]
        if path.startswith("multivariate.") and field in self._SETTERS:
            return getattr(st, field)
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        if path == "multivariate.timepoint":
            mv_ctrl.mv_set_timepoints(self.ctx, [] if value is None else [value])
            return
        if path == "multivariate.feature_cols":
            # The columns in the list's own order, as the picker has always reported them.
            ticked = set(value or ())
            mv_ctrl.mv_set_features(self.ctx, [col for col, _label in self.feature_columns if col in ticked])
            return
        field = path.split(".", 1)[1]
        setter = self._SETTERS.get(field) if path.startswith("multivariate.") else None
        if setter is None:
            raise KeyError(path)
        setter(self.ctx, value if value is not None else "")


def _dimred_options(s: MultivariateStore) -> list[Option]:
    return [Option(key, label, enabled=bool(s.methods.get(key, False)),
                   tip="" if s.methods.get(key, False) else f"Install scikit-learn / umap-learn to enable {label}")
            for key, label in DIMRED_METHODS]


def _feature_options(s: MultivariateStore) -> list[Option]:
    """The dataset's feature columns, each family under its heading (Intensity / Shape / Ratios)."""
    return [option for family, pairs in s.feature_families
            for option in (heading(family), *[Option(col, label) for col, label in pairs])]


def _facet_value_options(s: MultivariateStore) -> list[Option]:
    return [Option(col, label) for col, label in s.feature_columns]


def _timepoint_options(s: MultivariateStore) -> list[Option]:
    return [Option(None, "All timepoints")] + [Option(t, hours_label(t)) for t in s.timepoints]


def _in(mode: str):
    return lambda s: s.in_mode(mode)


def _standardize_disabled(s: MultivariateStore) -> str | None:
    return STANDARDIZE_NOT_USED if s.in_mode(mv_state.MODE_CORRELATION) else None


SPECS: tuple[ControlSpec, ...] = (
    # Correlation: heatmap / pair matrix. Its segments name it, so it carries no label of its own.
    ControlSpec(id="corr_view", kind=k.SEGMENTED, label="View", place=k.band(), bind="multivariate.corr_view",
                options=(Option("heatmap", "Heatmap"), Option("splom", "Pair matrix")),
                visible=_in(mv_state.MODE_CORRELATION), label_hidden="its segments name it",
                registry="_mv_corr_view_seg"),
    # Dimension reduction: method + colour-by.
    ControlSpec(id="dimred_method", kind=k.CHOICE, label="Method", place=k.band("dimred"),
                bind="multivariate.dimred_method", options=_dimred_options, visible=_in(mv_state.MODE_DIMRED),
                registry="_mv_method_cb"),
    ControlSpec(id="color_by", kind=k.CHOICE, label="Color by", place=k.band("dimred"),
                bind="multivariate.color_by", options=tuple(Option(key, label) for key, label in COLOR_BY),
                visible=_in(mv_state.MODE_DIMRED), registry="_mv_color_cb"),
    # Clustering: method + count + linkage (hierarchical only).
    ControlSpec(id="cluster_method", kind=k.CHOICE, label="Cluster", place=k.band("cluster"),
                bind="multivariate.cluster_method",
                options=(Option("kmeans", "k-means"), Option("hierarchical", "Hierarchical")),
                visible=_in(mv_state.MODE_CLUSTERING), registry="_mv_cmethod_cb"),
    ControlSpec(id="cluster_count", kind=k.NUMBER, label="k", place=k.band("cluster"),
                bind="multivariate.cluster_count", minimum=2, maximum=20, visible=_in(mv_state.MODE_CLUSTERING),
                registry="_mv_kspin"),
    ControlSpec(id="linkage", kind=k.CHOICE, label="Linkage", place=k.band("cluster"),
                bind="multivariate.linkage_method", options=tuple(Option(m, m) for m in LINKAGES),
                visible=lambda s: s.in_mode(mv_state.MODE_CLUSTERING) and s.st.cluster_method == "hierarchical",
                registry="_mv_linkage_cb"),
    # Faceting: value + row + col + statistic.
    ControlSpec(id="facet_value", kind=k.CHOICE, label="Value", place=k.band("facet"),
                bind="multivariate.facet_value_col", options=_facet_value_options,
                visible=_in(mv_state.MODE_FACET), registry="_mv_facet_value_cb",
                # Its entries are measurement columns ("Mcherry total intensity"): a ceiling, so a long one elides
                # rather than wrapping the band onto a second row beside Rows, Cols and Statistic.
                max_width=theme.Metrics.form_label_w),
    ControlSpec(id="facet_row", kind=k.CHOICE, label="Rows", place=k.band("facet"), bind="multivariate.facet_row",
                options=tuple(Option(key, label) for key, label in FACET_FACTORS),
                visible=_in(mv_state.MODE_FACET), registry="_mv_facet_row_cb"),
    ControlSpec(id="facet_col", kind=k.CHOICE, label="Cols", place=k.band("facet"), bind="multivariate.facet_col",
                options=tuple(Option(key, label) for key, label in FACET_FACTORS),
                visible=_in(mv_state.MODE_FACET), registry="_mv_facet_col_cb"),
    ControlSpec(id="facet_agg", kind=k.CHOICE, label="Statistic", place=k.band("facet"),
                bind="multivariate.facet_agg", options=tuple(Option(a, a) for a in AGGS),
                visible=_in(mv_state.MODE_FACET), registry="_mv_facet_agg_cb"),
    # Shared across the modes. Self-describing (``LabeledComboBox`` paints its own "Timepoint: …" prefix).
    ControlSpec(id="timepoint", kind=k.CHOICE, label="Timepoint", place=k.band(), bind="multivariate.timepoint",
                options=_timepoint_options, compact=True, registry="_mv_tp_cb"),
    # Standardize changes the numbers the matrix is built from, so it is a Data choice: on the Features page with the
    # columns it standardizes, not on Display and not on the band (which keeps the mode on one row; #1375).
    ControlSpec(id="standardize", kind=k.SWITCH, label="Standardize", place=k.data("Features"),
                bind="multivariate.standardize", disabled=_standardize_disabled, tooltip=STANDARDIZE_TIP,
                registry="_mv_standardize_cb"),
    # The columns that form the matrix: one tick each, under a heading per family; All and None are the list's own pair.
    # Its page is titled Features, which names it.
    ControlSpec(id="features", kind=k.MULTI, label="Features", place=k.data("Features"),
                bind="multivariate.feature_cols", options=_feature_options, registry="_mv_feature_list",
                label_hidden="its page is titled Features", extra={"empty_text": "No feature columns in this dataset."}),
)
