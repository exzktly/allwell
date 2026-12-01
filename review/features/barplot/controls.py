"""The Bar Plots page's controls as specs (``ui.controls``): Group by, Show, Bins, Show significance, Bracket label and
Smooth (a slider the page builds and ``adopt`` binds) and Reset order on its Display page, and Pool replicates on its Statistics page.

What each control is is written here once; ``tab_view.build_bar_plots_tab`` renders the specs into their homes and one
:class:`ui.controls.binding.Binder` (``_bar_binder``) keeps them on the state. :class:`BarStore` is the only place that
knows how a path maps onto ``PlotState`` (the options the line plot and batch export read too), ``BarPlotState`` and
the controller's setters, which redraw. The renderer, the exports and the saved view read the same state, never a
widget.

Still built by hand: the **Timepoints** picker (an ``inspector_pages.open_multi_select`` page with All / None, its
button reading what it holds), the **Then relative to** row on the Fold change page (``ratio_baseline_view``), and
the shared Fold change and Statistics panels.
"""

from __future__ import annotations

from typing import Any

from review.core import fold_change_specs, statistics_specs
from review.domain.column_histogram import BINS_MAX, BINS_MIN
from review.domain.plot_members import plot_replicate_sets
from review.domain.significance import SIGNIFICANCE_LABEL_MODE_NAMES, SIGNIFICANCE_LABEL_MODES
from review.features.barplot import _per_cell_mode as pcm
from review.features.barplot import ratio_baseline_view
from review.features.barplot._drag_reorder import bar_reset_order
from review.core.multi_pickers import ticked, timepoint_options
from review.features.barplot.controller import apply_bar_timepoints, set_bar_group_mode, set_bar_pool_replicates
from review.features.barplot.renderer import redraw_bars
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.spec import ControlSpec, Option

GROUP_TIP = "Cluster the bars by well/group vs by timepoint."
POOL_TIP = "Collapse each replicate set's wells into one pooled column (off = one column per well)."
NO_REPLICATE_SET = "Define replicate groups (Home → Sample Map → Replicates) to pool them."
SHOW_TIP = (
    "How each column is drawn.\n\n"
    "Bars: the column's mean (or median) with its spread.\n"
    "Beeswarm: every cell as a dot.\n"
    "Violin: a smoothed density of the column's cells; Smooth sets how smooth.\n"
    "Histogram: the column's cells binned, mirrored about the column. Every column's bars sum to 1 and all "
    "columns share one set of bins and one width scale, so widths compare across columns; Bins sets the count.")
BINS_TIP = ("How many bins the histogram splits the figure's range into. A count metric bins on whole numbers, one bin "
            "per value when the range fits. Active only when Show is Histogram.")
SMOOTH_TIP = "Violin kernel bandwidth — higher is smoother. Active only when Show is Violin."
SIGNIFICANCE_TIP = ("Draw significance brackets between group bars from the Statistics tab's pairwise tests. Run a "
                    "test in Statistics first; brackets appear for the compared groups that match the current bars "
                    "(grouped / pooled mode).")
LABEL_TIP = ("What the text over each significance bracket says — the asterisk ladder, the p-value itself, or both. A "
             "p-value that the Statistics tab adjusted for multiple comparisons is printed as 'p_BH', the same name "
             "that tab's report gives it.")
LABEL_REASON = "Turn on Show significance to choose what the brackets say."
NO_ORDER_REASON = "The bars are in their default order."


class BarStore:
    """The Bar Plots page's state as paths."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def plot(self):
        return self.ctx.state.plot

    @property
    def bar(self):
        return self.ctx.state.bar

    def has_replicate_sets(self) -> bool:
        return bool(plot_replicate_sets(self.ctx))

    def read(self, path: str) -> Any | None:
        plot = self.plot
        if path.startswith("fc."):
            return fold_change_specs.read(self.ctx, path)
        if path in statistics_specs.PATHS:
            return statistics_specs.read(self.ctx, path)
        if path in ratio_baseline_view.PATHS:
            return ratio_baseline_view.read(self.ctx, path)
        if path == "bar.timepoints":
            return ticked(self.bar.tp_selections)
        if path == "bar.group_mode":
            return str(plot.bar_group_mode or "well")
        if path == "bar.pool_replicates":
            return bool(plot.bar_pool_replicates)
        if path == "bar.show":
            return pcm.per_cell_mode(self.bar) or pcm.BARS
        if path == "bar.hist_bins":
            return int(self.bar.hist_bins)
        if path == "bar.violin_smooth":
            return int(self.bar.violin_smooth)
        if path == "bar.show_significance":
            return bool(plot.show_significance)
        if path == "bar.significance_label":
            mode = str(plot.significance_label_mode or "stars")
            return mode if mode in SIGNIFICANCE_LABEL_MODES else "stars"
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        ctx = self.ctx
        if path.startswith("fc."):
            fold_change_specs.write(ctx, path, value)
        elif path in statistics_specs.PATHS:
            statistics_specs.write(ctx, path, value)
        elif path in ratio_baseline_view.PATHS:
            ratio_baseline_view.write(ctx, path, value)
        elif path == "bar.timepoints":
            apply_bar_timepoints(ctx, value or [])
        elif path == "bar.group_mode":
            set_bar_group_mode(ctx, value)
        elif path == "bar.pool_replicates":
            set_bar_pool_replicates(ctx, bool(value))
        elif path == "bar.show":
            pcm.set_per_cell_mode(ctx, value, redraw_bars)
        elif path == "bar.hist_bins":
            pcm.set_hist_bins(ctx, value, redraw_bars)
        elif path == "bar.violin_smooth":
            pcm.set_violin_smooth(ctx, value, redraw_bars)
        elif path == "bar.show_significance":
            self.plot.show_significance = bool(value)
            redraw_bars(ctx)
        elif path == "bar.significance_label":
            self.plot.significance_label_mode = str(value or "stars")
            # Nothing to redraw while no bracket is on the figure: the mode only decides what a bracket says.
            if self.plot.show_significance:
                redraw_bars(ctx)
        else:
            raise KeyError(path)


def _pool_disabled(s: BarStore) -> str | None:
    return None if s.has_replicate_sets() else NO_REPLICATE_SET


# Smooth tunes only the violin and Bins only the histogram: under any other Show each is a setting the plot does
# not offer, so its row is hidden rather than greyed (the user's decision for the phone sheet: a setting the plot does not use is hidden).
def _bins_offered(s: BarStore) -> bool:
    return s.read("bar.show") == pcm.HISTOGRAM


def _smooth_offered(s: BarStore) -> bool:
    return s.read("bar.show") == pcm.VIOLIN


def _label_disabled(s: BarStore) -> str | None:
    return None if s.plot.show_significance else LABEL_REASON


def _reset_disabled(s: BarStore) -> str | None:
    return None if s.plot.bar_order is not None else NO_ORDER_REASON


SPECS: tuple[ControlSpec, ...] = (
    # A button the tab builds and adopts (``review.core.multi_pickers``): the binder lists its timepoints and keeps its
    # ticks on ``BarPlotState.tp_selections``; its section is its own, so no band or form renders it as an inline list.
    ControlSpec(id="timepoints", kind=k.MULTI, label="Timepoints", place=k.data("Timepoints"),
                bind="bar.timepoints", options=lambda s: timepoint_options(s.bar.tp_selections),
                registry="_bar_tp_button"),
    # Two choices of one setting: a segmented control labelled with the two nouns, not a button naming its state.
    ControlSpec(id="group_mode", kind=k.SEGMENTED, label="Group by", place=k.appearance("Display"),
                bind="bar.group_mode", options=(Option("well", "Well"), Option("timepoint", "Timepoint")),
                tooltip=GROUP_TIP, registry="_bar_group_mode_btn"),
    # It changes what each column's number is — one pooled value per set instead of one per well — so it is a Data
    # choice, on the Statistics page, not a Display one.
    ControlSpec(id="pool", kind=k.SWITCH, label="Pool replicates", place=k.data("Statistics"),
                bind="bar.pool_replicates", disabled=_pool_disabled, tooltip=POOL_TIP, registry="_bar_pool_reps_btn"),
    # How each column's cells are drawn: one selector rather than a toggle per mode, so the modes cannot both be on.
    ControlSpec(id="show", kind=k.SEGMENTED, label="Show", place=k.appearance("Display"), bind="bar.show",
                options=tuple(Option(key, label) for key, label in pcm.MODES), tooltip=SHOW_TIP,
                registry="_bar_show_seg"),
    # A slider: the specs have no slider kind, so the page builds the widget and ``ui.controls.build.adopt`` binds it.
    ControlSpec(id="smooth", kind=k.NUMBER, label="Smooth", place=k.appearance("Display"), bind="bar.violin_smooth",
                minimum=pcm.SMOOTH_MIN, maximum=pcm.SMOOTH_MAX, visible=_smooth_offered, tooltip=SMOOTH_TIP,
                registry="_violin_slider"),
    ControlSpec(id="bins", kind=k.NUMBER, label="Bins", place=k.appearance("Display"), bind="bar.hist_bins",
                minimum=BINS_MIN, maximum=BINS_MAX, visible=_bins_offered, tooltip=BINS_TIP,
                registry="_hist_bins_spin"),
    # It stays on Display, unlike pooling and the error band: the tests are run on the Statistics tab, and this only
    # annotates the figure with their results, changing no number the bars stand for.
    ControlSpec(id="significance", kind=k.SWITCH, label="Show significance", place=k.appearance("Display"),
                bind="bar.show_significance", tooltip=SIGNIFICANCE_TIP, registry="_bar_significance_btn"),
    ControlSpec(id="significance_label", kind=k.CHOICE, label="Bracket label", place=k.appearance("Display"),
                bind="bar.significance_label",
                options=tuple(Option(mode, SIGNIFICANCE_LABEL_MODE_NAMES[mode]) for mode in SIGNIFICANCE_LABEL_MODES),
                disabled=_label_disabled, tooltip=LABEL_TIP, registry="_bar_significance_label_cb"),
    # A command, usable while there is a dragged order to reset (``_drag_reorder``); an order also arrives by a
    # restored view or saved plot and leaves by a reset of the plot state, which the binder's refresh follows.
    ControlSpec(id="reset_order", kind=k.ACTION, label="Reset order", place=k.appearance("Display"),
                button=k.QUIET, on_press=lambda s: bar_reset_order(s.ctx), disabled=_reset_disabled,
                registry="_bar_reset_order_btn", extra={"row_caption": "Order", "row_button": "Reset"}),
)


def binder_for(ctx) -> Binder:
    """The page's one binder (``_bar_binder``), made on first ask."""
    binder = ctx.widgets.get_or_none("_bar_binder")
    if binder is None:
        binder = ctx.widgets.register("_bar_binder", Binder(BarStore(ctx)))
    return binder


def adopt_smooth(slider, binder, registry=None, item=None):
    """Bind the page's Smooth slider to its spec; *item* is its row, shown and hidden with it."""
    from ui.controls.build import adopt

    spec = next(s for s in SPECS if s.id == "smooth")
    return adopt(spec, slider, binder, registry=registry, item=item)


def placed(home: str, section: str = "", ids: tuple[str, ...] = ()) -> list[ControlSpec]:
    return [s for s in SPECS if s.place.home == home and (not section or s.place.section == section)
            and (not ids or s.id in ids)]
