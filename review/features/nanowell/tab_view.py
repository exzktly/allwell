"""The Nanowells page's widgets: the control band, the page figure and the site-detail pane (V1b, V3).

Every control writes the page state through :mod:`.controller`, which redraws; nothing here computes. The
refresh closures registered on ``ctx.widgets`` keep the controls in step with state the controller changes
(a dataset loaded, a metric that needs a channel, the timepoints of the loaded tables).

The view switch lists only the views this build draws (decision U3): a segment that did nothing would offer
a control that does not work (CLAUDE.md §7.6).
"""

from __future__ import annotations

from types import SimpleNamespace

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QToolButton, QVBoxLayout, QWidget,
)

from review.features.export.service import export_cell_data_from
from review.features.nanowell import _anchor_queue as aq
from review.features.nanowell import _phone as nw_phone
from review.features.nanowell import _window_controller as wnc
from review.features.nanowell import controller as nwc
from review.features.nanowell import statistics_compute as stats_compute
from review.features.nanowell.cell_scope_compute import cell_scope
from review.features.nanowell.distribution_compute import (
    BASELINE_METRICS, METRICS, PER_NANOWELL, format_cut,
)
from review.features.nanowell.identity_compute import worst_verdict
from review.features.nanowell.anchor_queue_view import (
    build_queue_controls, refresh_queue_controls,
)
from review.features.nanowell.resolve_view import build_resolve_guide, refresh_resolve_guide
from review.features.nanowell.exclude_view import build_exclude_controls
from review.features.nanowell.distribution_style_view import build_distribution_style_controls
from review.features.nanowell.rim_focus_view import build_rim_focus_controls
from review.features.nanowell.details_view import build_details_panel
from review.features.nanowell.variables_view import build_variable_controls
from review.features.nanowell.window_view import build_popout_chrome, build_popout_window_controls, build_window_strip
from review.features.nanowell.goto_view import build_goto_controls, refresh_goto_controls
from review.features.nanowell.identity_view import build_identity_controls, refresh_identity_controls
from review.features.nanowell.popout_view import build_popout_view_controls
from review.features.nanowell.qc_view import build_qc_controls, refresh_qc_controls
from review.features.nanowell.display_range_view import (
    DISPLAY_RANGE_BUTTONS,
    build_display_range_button,
    refresh_display_range_buttons,
)
from review.features.nanowell.series_compute import baseline_at, baseline_timepoint
from review.features.nanowell.subset_view import build_subset_control
from review.features.nanowell import moving_compute as mvc
from review.features.nanowell.moving_compute import MAX_WINDOW
from review.features.nanowell.state import EXTREMES_MAX_N
from review.features.nanowell.statistics_view import (
    build_statistics_controls, fill_control_combo, refresh_statistics_controls,
)
from review.core.inspector_panels import as_display_row, make_data_page, make_popover_button
from review.features.nanowell.status_view import build_status_line
from review.features.nanowell.sections_panel import SectionedPage
from widgets.control_band import ControlBand
from widgets.delayed_tooltip import DelayedToolTip
from widgets.labeled_combo import unlabelled
from widgets.labelled_field import LabelledField
from widgets.spin_box import SpinBox
from ui import buttons
from ui.text_roles import NOT_SET

#: The views the page draws, in the order the switch lists them.
VIEWS = (("distribution", "Distribution"), ("qc", "QC"), ("array", "Array"), ("trajectories", "Trajectories"),
         ("position", "Position"), ("extremes", "Extremes"), ("identity", "Identity"), ("statistics", "Statistics"))
#: The views that show one well, and so offer the well picker and the timepoint slider.
ONE_WELL_VIEWS = ("array", "identity")
#: The views that show one well at one timepoint chosen from a list: the well picker and the timepoint combo.
RANKED_WELL_VIEWS = ("extremes",)
#: The views that draw no nanowell's value: Identity draws the identity check's distances and the montages, QC the
#: plate's run records. Every control that chooses or narrows the values — Metric, Channel, Baseline, Rim focus,
#: Subset — has no role there and is not shown. (On a view that does draw values, a control the current settings
#: leave unused — the Metric on an Array whose layers draw no value — is greyed instead and says why, so turning a
#: layer on or off never moves the controls beside it.)
NO_VALUE_VIEWS = ("identity", "qc")
#: The views that draw values over time, where a metric with one value per nanowell has nothing to draw.
_OVER_TIME_VIEWS = ("trajectories", "extremes")
#: The Array view's image layer, as its combo lists it.
_IMAGES = (("off", "Off"), ("montage", "Run montage"), ("tiles", "Full resolution"))
_POSITIONS = (("measured", "Measured"), ("lattice", "Lattice"))
#: The Array view's switchable layers, in the order its Layers menu lists them, with what each draws.
#: The band's *Notes* button: the Layers menu's *Notes*, where it can be found.
#: The views whose footer the *Notes* switch shortens (the Distribution's footer is in its Details field instead).
NOTES_VIEWS = ("array",)
_NOTES_TIP = ("How to read the array — the positions, the fill and outlines, the tile colors — under the array, in room kept for it so the array never moves. "
              "Off, the footer keeps the counts and anything that went wrong. The same switch as Layers → Notes.")
_LAYERS = (("nanowells", "Nanowells", "Each nanowell, filled by the metric or outlined by its state."),
           ("addresses", "Addresses", "Each nanowell's q,r, wherever it is drawn large enough to hold it."),
           ("values", "Values", "Each nanowell's value of the Metric, written inside it (under its q,r when "
                                "Addresses is on) wherever it is drawn large enough to hold it."),
           ("cells", "Cells", "A dot at the centre of each cell the run counted, from its cell table. A cell's "
                              "outline is drawn on the selected nanowell's crops, where it is large enough to read."),
           ("tiles", "Tiles", "Each tile's placement, coloured by how the run placed it, with its residual."),
           ("anchor", "Anchor", "The anchor set by hand, and what the grid record says about addressing this "
                                "timepoint; with it on, Set anchor is offered."),
           ("record", "Run record", "The grid record of this timepoint and a line for every other, beside the figure."),
           ("notes", "Notes", "The footer in full: how the positions, fills, outlines and tiles are drawn, and the "
                              "grid status of this timepoint. Off, the footer keeps the counts and anything that "
                              "went wrong."))
#: The Layers menu's presets: every layer at once, as the views this one replaced drew them.
_PRESETS = (("map", "Array map — lattice places, filled by the metric"),
            ("qc", "Array QC — montage, tiles and nanowell states, run record"),
            ("full", "Full montage — raw tiles at full resolution, addresses, anchor"))
_AXES = (("time", "Time"), ("wells", "Wells"))
_BASELINES = (("earliest", "Earliest"), ("first_measurable", "First measurable"))
_FIG_W, _FIG_H = 8.0, 6.4
_DETAIL_W, _DETAIL_H = 4.2, 5.0
#: The crop strip under the site detail, below its **Pop out** button.
_STRIP_H = 1.7
#: The Metric box's ceiling: its longest entry ("Cell fluorescence (mean per cell)") is wider than the band's one row
#: leaves it beside Channel, Subset and Where, so the box elides a long name and the tooltip says it whole. A ceiling,
#: not a width: it yields on a phone.
_METRIC_CB_MAX_W = 210

#: Each view's tab tooltip, keyed as :data:`VIEWS` keys them.
_VIEW_TIPS = {
    "distribution": "One dot per nanowell, per well and timepoint.",
    "qc": ("Every well and timepoint of the plate at once: which the run could not address, which have an anchor\n"
           "waiting for a re-run, and what the identity check said about the rest. Click a cell to resolve it\n"
           "and the next ones like it, or choose a Problem and press Resolve."),
    "array": ("One well's nanowells over its montage or at their lattice places — every element a layer\n"
              "you turn on or off (Image, Positions, Layers)."),
    "trajectories": "Each nanowell's metric over time, with the median of each occupancy class.",
    "position": "The metric by ring from the central nanowell — an edge-effect check.",
    "extremes": ("One well's nanowells with the largest and the smallest fold change of the Metric at the\n"
                 "Timepoint, each a row of its crops over every timepoint. Click a row for its detail."),
    "identity": ("Whether one well's addresses name the same nanowells at the Timepoint as at its reference\n"
                 "timepoint — the identity check's distances, the montages blinked or side by side, and its "
                 "registration."),
    "statistics": ("Test whether wells (their nanowells as values) or groups (their wells' medians, or means for a size class) differ at the\n"
                   "Timepoint — t-tests, Mann-Whitney, Kolmogorov-Smirnov or Dunnett, with an omnibus, adjusted p "
                   "and effect sizes."),
}
_EXTREMES_TIP = ("How many nanowells each block shows: this many with the largest fold change and this many with the "
                 "smallest. A well with fewer shares them between the blocks, never showing one twice.")
_COHORT_TIP = ("Use only the nanowells with a value at every timepoint of their well, so each line over time follows "
               "one set of nanowells. Off, each timepoint's median is over whichever nanowells could be measured "
               "then. The others are counted as outside the fixed cohort. See also Subset, which chooses nanowells "
               "by how many cells they held at the baseline, a metric, their position or their imaging field.")
_MOVING_TIP = ("Moving average: each nanowell's value at a timepoint becomes the mean of its values at that timepoint "
               "and the ones before it, this many in all (timepoints, not hours). A value is averaged only when the "
               "nanowell has a value at every timepoint of its window, so the first timepoints and any window with "
               "a gap have none; they are counted among the exclusions. For a fold change the window starts after "
               "the baseline, so the baseline's own value of 1 is never averaged in. 1 is off: each timepoint is "
               "drawn as measured.")
_MOVING_KIND_TIP = (
    "Moving average: the window trails — a timepoint's value is the mean of it and the ones before it, so no later timepoint — one that may "
    "already show a treatment — reaches it, but every change is drawn about half a window late. Centred average: the mean "
    "of it, as many before it and as many after it, so the line does not lag; only an odd window has a middle, so "
    "the window is 3, 5, 7 or 9, and the last timepoints, without a full window after them, have no value. The "
    "Baseline average always looks back only.")
_BASELINE_MOVING_TIP = (
    "Baseline average: a fold change's baseline becomes the mean of the nanowell's measured values over this many "
    "timepoints, of the Moving average's kind — the baseline timepoint and the ones before it, or, centred, the "
    "baseline timepoint and as many after it as before it (an odd window). "
    "1 is off: the baseline is its one measured value and only the endpoint is averaged. Like the endpoint's window it is "
    "used only when every timepoint of it has a value; the others are counted among the exclusions.")
#: Why the baseline's window is greyed, when it is.
_BASELINE_MOVING_OFF = {
    "moving": "Turn on the Moving average first: the baseline's window refines it.",
    "metric": "Only a fold change has a baseline to average.",
    "earliest": "The Earliest and First measurable baselines have no measured timepoint before them to average: "
                "every timepoint before the first measurable one has no value. Choose a timepoint as the baseline.",
}
_WELL_TIP = "The well the Array view shows (one of the wells the page draws)."
_GO_TO_TIP = ("Show this nanowell on Identity ▸ Blink: its well's two montages alternating, zoomed onto it, with its "
              "address ringed — to see whether its address names the same nanowell over time.")
_METRIC_TIP = ("What each dot is.\n"
               "Cell fluorescence (mean per cell): how bright the cells are — the average of the counted cells' mean intensities, the same "
               "for one cell or ten equally bright ones; blank for a nanowell with no counted cell.\n"
               "Nanowell fluorescence: how much light the whole nanowell gives off — every interior pixel summed, no "
               "segmentation needed; near zero when empty, and it grows with both the number of cells and their "
               "brightness.\n"
               "Both are measured above the same background, which the axis names: the nanowell floor of the well's "
               "own tile, or the empty well's floor at the same timepoint (Analyze ▸ Nanowells ▸ Fluorescence "
               "background). A run from before that choice existed left the background in its cell fluorescence, "
               "which pulls a cell fluorescence fold change toward 1; its axis says \"background included\".\n"
               "Both, and their fold changes, are of the channel chosen beside this (Channel); they are greyed when "
               "the run measured no fluorescence.")
_CHANNEL_TIP = ("The fluorescence channel Cell fluorescence and Nanowell fluorescence (and their fold changes) are drawn for, on every "
                "view and in the site detail. A channel the run read but did not measure in the nanowells is listed "
                "greyed, with why.")
_IMAGE_CHANNEL_TIP = ("The channel the crops are cut from — the site detail's strip, Pop out, the Extremes montage — "
                      "and the Array view's Full resolution montage: the phase image, or a fluorescence channel the run "
                      "read. One setting wherever it is offered. The run montage is phase only.")
_AXIS_TIP = ("Time: one panel per well (or replicate set), timepoints along x, the well medians joined.\n"
             "Wells: one timepoint, wells and replicate sets along x, with each group's centre and 95% "
             "interval over wells — wells are the replicate unit, nanowells are not.")
_BASELINE_TIP = ("The timepoint a fold change and the occupancy class are measured from.\n"
                 "Earliest: the well's first timepoint; a nanowell unmeasurable there has no fold change.\n"
                 "First measurable: each nanowell's first timepoint at which the measurement exists.\n"
                 "A timepoint: that timepoint for every nanowell — a well without it has no fold change.")
_EXTREMES_TPS_TIP = ("The timepoints the montage shows as columns. Fewer columns give larger crops; the ranking "
                     "timepoint is always shown.")
#: How long the page's canvas must hold one size before the Array view is re-fitted to it, in milliseconds.
_REFIT_MS = 60
#: How long, in ms, the selection must be still before the page reads the wells it adds: long enough to take a few
#: quick clicks on the plate as one change, short enough that a single click reads at once to the eye.
LOAD_DEBOUNCE_MS = 250
_CROP_METRICS_TIP = ("Write each crop's numbers on it: its fold change in the corner and a line of its metrics along "
                     "its foot. Off leaves the crops bare; the row labels still give each nanowell's rank and value.")
_POPOUT_METRICS_TIP = ("Write each crop's measurements under it — the same setting as the Extremes view's Metrics. "
                       "Here they end with the rim's focus as a percentage of its well's sharpest rims at that "
                       "timepoint, on the same scale as the Rim focus threshold.")
_POPOUT_LABELS_TIP = ("Write each crop's timepoint over it and the line under the figure saying where the crops were "
                      "cut from and on what brightness scale. Off leaves the crops bare; the title still names the "
                      "nanowell and channel.")
_CROP_CELLS_TIP = ("Draw the outline of each cell the run counted in the crop's own nanowell on every crop — the "
                   "strip, the pop-out and the Extremes montage. A cell the run kept no outline of (a plate analysed "
                   "before outlines were kept) is a dot at its centre. Cells of the neighbouring nanowells that the "
                   "crop's margin takes in are not drawn.")
_TP_TIP = ("The timepoint drawn on Along x: Wells and Position (the latest by default), the one Extremes ranks the "
           "nanowells at (the well's latest by default), and the one the Array view shows (the well's first by "
           "default).")
_RESPONDING_TIP = ("A nanowell counts as responding when its value is above this number. Set one for each metric — "
                   "a fold change, a count, a confluence, an intensity — and the figure states each group's fraction "
                   "responding at it; empty, no fraction is computed. Kept per metric and channel.")
_RESPONDING_W = 90
_IMAGE_TIP = ("What the Array view draws under the nanowells (measured positions only).\n"
              "Run montage: the downsampled montage the run kept.\n"
              "Full resolution: the raw tiles where the run placed them, read as you zoom in — drag to pan, the "
              "wheel zooms.")
_POSITIONS_TIP = ("Measured: where the run found each nanowell, over the image, tiles and anchor.\n"
                  "Lattice: each nanowell at its address on an ideal lattice, so it keeps its place from one "
                  "timepoint to the next even when the plate was put back rotated.")
_LAYERS_TIP = "Turn the Array view's elements on and off, color the nanowells, or set them all from a preset."
_OVERLAYS_TIP = ("Show or hide every colored overlay at once — the nanowells, the tiles, the anchor and the cells — to see the "
                 "image beneath. The Layers menu's choices are kept: showing them again restores exactly those.")
_ZOOM_TIP = ("How far the view is zoomed against Fit. The wheel zooms about the pointer (over VNC from a phone, a "
             "two-finger swipe); − and + zoom about the centre.")
_ANCHOR_TIP = ("On: click the central square to anchor this well at this timepoint. Drag still pans. Offered where "
               "an anchor can change the result: a timepoint addressed or left unaddressed. To walk every timepoint "
               "waiting for an anchor, use Resolve on the QC view.")
_CLEAR_ANCHOR_TIP = "Remove this well's anchor at this timepoint."
_RERUN_TIP = ("Re-run anchored wells: open Analyze on this dataset, limited to the wells whose anchors no run has used "
              "yet (set, moved or cleared since the well's last run), each run again in full so its timepoints are "
              "located with the anchor.")
_ZOOM_OUT_TIP = "Zoom out, about the centre of the view."
_ZOOM_IN_TIP = "Zoom in, about the centre of the view."
_ONE_TIP = "One image pixel per screen pixel, about the centre of the view."
_LATTICE_REASON = "Lattice positions have no image under them: choose Positions ▸ Measured."
_CONTROL_TIP = ("The group every other group is tested against on the Statistics view, with wells as the replicate "
                "unit.")


def baseline_moving_greyed(st, column: str | None) -> str | None:
    """Why the Baseline average control is greyed (a key of ``_BASELINE_MOVING_OFF``), or ``None`` when it reaches
    the figure: the moving average on, a fold change drawn, and a baseline with timepoints before it — exactly
    where ``moving_compute.baseline_window_for`` lets the window act, so a greyed control never changes a figure."""
    if not mvc.is_on(st.moving):
        return "moving"
    if not column or mvc.base_value(column) is None:
        return "metric"
    if mvc.baseline_window_for(st.moving, MAX_WINDOW, st.baseline) == 0:
        return "earliest"
    return None


def _refresh_moving(spin, kind, st) -> None:
    """The moving average's window box and its Moving / Centred menu, from the state. Centred, the box steps through
    the odd windows (1 is off, then 3, 5, 7, 9)."""
    spin.setSingleStep(2 if st.moving_centred else 1)
    spin.setValue(max(st.moving, 1))
    kind.setCurrentIndex(kind.findData(bool(st.moving_centred)))


def _refresh_baseline_moving(spin, st, column: str | None) -> None:
    """The Baseline average spin box: the state's window, enabled only where it reaches the figure, and its tooltip
    naming the reason when it does not."""
    spin.setSingleStep(2 if st.moving_centred else 1)       # centred with the moving average: odd windows
    spin.setValue(max(st.baseline_moving, 1))
    greyed = baseline_moving_greyed(st, column)
    spin.setEnabled(greyed is None)
    spin.setToolTip(_BASELINE_MOVING_TIP + (f"\n\n({_BASELINE_MOVING_OFF[greyed]})" if greyed else ""))


def _combo(items, tip: str) -> QComboBox:
    cb = QComboBox()
    for data, label in items:
        cb.addItem(label, data)
    cb.setToolTip(tip)
    return cb


def _select(combo, value) -> None:
    for i in range(combo.count()):
        if combo.itemData(i) == value:
            combo.setCurrentIndex(i)
            return


def view_index(view: str) -> int:
    """The tab index of *view* on the view bar; the first view for a key this build does not draw."""
    keys = [k for k, _label in VIEWS]
    return keys.index(view) if view in keys else 0


def build_view_bar(ctx, view: str):
    """The page's view switch: a tab strip in the shell's mode band, like every other page's sub-tabs.

    The views are a page selector, so they sit where Plotting's, Home's, Image Browser's and Batch Export's
    sub-tabs sit — beside the Review / Analyze / Datasets selector — and carry the ``PlottingSubTabs`` object
    name that theme.qss styles every nested page bar with, so the strips cannot drift apart. The views stay one
    page with one state (``NanowellState.view``) rather than becoming sub-leaves: they share one figure, one band
    and one controller, and a tab click only writes the view through :func:`controller.set_view`.
    """
    from PySide6.QtWidgets import QTabBar

    from review.core.app_shell_view import register_page_tabs

    bar = QTabBar()
    bar.setObjectName("PlottingSubTabs")
    bar.setExpanding(False)
    bar.setElideMode(Qt.ElideNone)
    bar.setUsesScrollButtons(True)
    bar.setDrawBase(False)
    for i, (key, label) in enumerate(VIEWS):
        bar.addTab(label)
        bar.setTabData(i, key)
        bar.setTabToolTip(i, _VIEW_TIPS.get(key, ""))
    bar.setCurrentIndex(view_index(view))
    bar.currentChanged.connect(lambda idx: nwc.set_view(ctx, VIEWS[idx][0]) if 0 <= idx < len(VIEWS) else None)
    ctx.widgets.register("_nw_view_bar", bar)
    register_page_tabs(ctx.window, "Nanowells", bar)
    return bar


def build_nanowell_tab(ctx, parent: QWidget) -> None:
    from review.core.ui_helpers import (
        apply_plot_card_decorators, build_plot_save_menu, install_canvas_wheel_scroll, make_plot_area,
        make_style_button, wrap_with_empty_state,
    )
    from widgets.plot_card import PlotCard
    from widgets.segmented_control import SegmentedControl

    st = ctx.state.feature_slice("nanowell")
    reg = ctx.widgets
    plot_area, plot_layout = make_plot_area(parent)
    # The page is one column: the band, the guide, the figure and its footer. The site detail is not part of it:
    # it is the Detail tab of the window's inspector, beside the page at a desk and in the Controls sheet on a phone.
    main = QWidget(plot_area)
    plot_layout.addWidget(main, 1)
    layout = QVBoxLayout(main)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    band = ControlBand(plot_area)

    view_bar = build_view_bar(ctx, st.view)

    # The Data page: what changes the numbers (``sections_panel``). The inspector's Data tab at the desk, with no row
    # on the band; on a phone, where the Controls sheet's Data tab is the band itself, the band's first row,
    # *Settings ›*, opens it.
    data_btn, data_panel, data_lay = make_data_page("Settings", band, ctx=ctx)
    data_btn.setToolTip("The settings that change the numbers: the Subset, the cohort, the baseline, smoothing, the "
                        "statistical test and the wells left out.")
    reg.register("_nw_data_btn", data_btn)
    reg.register("_nw_data_panel", data_panel)
    data_page = SectionedPage(data_panel, data_lay)
    reg.register("_nw_data_page", data_page)

    metric_cb = _combo([(k, label) for k, (label, _ch) in METRICS.items()], _METRIC_TIP)
    metric_cb.setMaximumWidth(_METRIC_CB_MAX_W)
    metric_cb.currentIndexChanged.connect(lambda _i: nwc.set_metric(ctx, metric_cb.currentData() or "n"))
    reg.register("_nw_metric_cb", metric_cb)
    grp_metric = band.add_scope("Metric", metric_cb)

    channel_cb = QComboBox()
    channel_cb.setToolTip(_CHANNEL_TIP)
    channel_cb.currentIndexChanged.connect(lambda _i: nwc.set_channel(ctx, channel_cb.currentData() or ""))
    reg.register("_nw_channel_cb", channel_cb)
    grp_channel = band.add_scope("Channel", channel_cb)

    # The band is ONE row on every view (ARCHITECTURE.md §8, *The pages*): Metric, Channel, the Where controls — the well and the
    # timepoint — the open view draws, and Along x where the view has one, ending in the tab group Data · Appearance · Detail · Share (QC adds
    # Resolve, its one action). Everything else is a section of one of the two inspector pages (``sections_panel``),
    # in the order a person reads it:
    #   the Data page — the Subset, Cohort, Baseline, Smoothing, Statistics and Wells: which nanowells count, how
    #   their values are normalised and tested, and the wells left out;
    #   the Display page — Plot and the view's own section (Array, QC, Identity, Extremes): how the open view draws
    #   what was computed; the go-to box; the pictures' display range.
    # A control keeps its registry name and the rule that shows it on a view; only where it sits changed. The anchor
    # walk's controls stand in the place of Where, which the walk drives and its label names ("3 of 17 · B04 at 24h"):
    # the walk adds nothing to the band's width.
    display_btn, display_panel, display_lay = make_popover_button("Display", band, ctx=ctx, root=True)
    display_btn.setToolTip("How the open view draws its values, the go-to box and the display range of its "
                           "pictures. The settings that change the numbers are on the Data tab.")
    reg.register("_nw_display_btn", display_btn)
    reg.register("_nw_display_panel", display_panel)
    page = SectionedPage(display_panel, display_lay)
    reg.register("_nw_display_page", page)
    sec_subset = data_page.section("Subset")
    sec_cohort = data_page.section("Cohort")
    sec_baseline = data_page.section("Baseline")
    sec_smoothing = data_page.section("Smoothing")
    sec_stats = data_page.section("Statistics")
    sec_wells = data_page.section("Wells")
    sec_plot = page.section("Plot")
    sec_array = page.section("Array")
    sec_qc = page.section("QC")
    sec_identity = page.section("Identity")
    sec_extremes = page.section("Extremes")
    sec_goto = page.section("Go to a nanowell")
    sec_pictures = page.section("Pictures")

    # The Subset narrows the nanowells rather than choosing what is measured of them: its list of presets and the row
    # that opens its conditions are the Data page's first section.
    start = build_subset_control(ctx, timepoint_text, sec_subset)
    queue = build_queue_controls(ctx, band)
    well_cb = QComboBox()
    well_cb.setToolTip(_WELL_TIP)
    well_cb.currentIndexChanged.connect(lambda _i: nwc.set_well(ctx, well_cb.currentData() or ""))
    reg.register("_nw_well_cb", well_cb)
    exclusion = build_exclude_controls(ctx, well_cb)
    # The Plotting tabs' timepoint control (Distribution, Heat Map): the timepoints in time order and named by their
    # hours, labelled above the box rather than inside it. One control for every view that draws one timepoint —
    # the Array view's included, which had a slider of its own.
    tp_cb = unlabelled("Timepoint")
    tp_cb.setToolTip(_TP_TIP)
    tp_cb.currentIndexChanged.connect(lambda _i: nwc.set_timepoint(ctx, tp_cb.currentData() or ""))
    reg.register("_nw_tp_cb", tp_cb)
    # *Where*: the well and the timepoint, one flow item, so "A01 at 5 h" never wraps apart.
    well_part = LabelledField("Well", well_cb, band)
    tp_part = LabelledField("Timepoint", tp_cb, band)
    grp_where = band.add_scope("", well_part, tp_part)
    reg.register("_nw_where_group", grp_where)
    positions_seg, grp_positions = _build_positions_control(ctx, sec_array)

    rim_focus = build_rim_focus_controls(ctx)

    cohort_box = QCheckBox("Fixed cohort")
    cohort_box.setToolTip(_COHORT_TIP)
    cohort_box.toggled.connect(lambda on: nwc.set_cohort(ctx, on))
    reg.register("_nw_cohort_box", cohort_box)

    # Exclude takes the chosen well out of the page: a narrowing like the Subset.
    grp_exclude = sec_wells.add_scope("", exclusion.exclude)
    reg.register("_nw_exclude_group", grp_exclude)
    # Shown only while a well is excluded.
    exclusion.excluded_group = sec_wells.add_scope("", exclusion.excluded)

    baseline_cb = _combo(_BASELINES, _BASELINE_TIP)
    baseline_cb.currentIndexChanged.connect(
        lambda _i: nwc.set_page_baseline(ctx, baseline_cb.currentData() or "earliest"))
    reg.register("_nw_baseline_cb", baseline_cb)

    baseline_moving_spin = SpinBox()
    baseline_moving_spin.setRange(1, MAX_WINDOW)     # 1 is off, as on the endpoint's window
    baseline_moving_spin.setToolTip(_BASELINE_MOVING_TIP)
    baseline_moving_spin.valueChanged.connect(lambda value: nwc.set_baseline_moving(ctx, value))
    reg.register("_nw_baseline_moving_spin", baseline_moving_spin)

    moving_spin = SpinBox()
    # 1 is off: a window of one timepoint averages nothing. The box holds the bare number and its label says what
    # it counts — no "Off" or unit inside the box, which Qt's spin box refuses to type over.
    moving_spin.setRange(1, MAX_WINDOW)
    moving_spin.setToolTip(_MOVING_TIP)
    moving_spin.valueChanged.connect(lambda value: nwc.set_moving(ctx, value))
    reg.register("_nw_moving_spin", moving_spin)
    # Trailing or centred, chosen where the line's caption would be, so the window and its kind read as one setting.
    moving_kind_cb = QComboBox()
    moving_kind_cb.addItem("Moving average", False)
    moving_kind_cb.addItem("Centred average", True)
    moving_kind_cb.setToolTip(_MOVING_KIND_TIP)
    moving_kind_cb.currentIndexChanged.connect(
        lambda _i: nwc.set_moving_centred(ctx, bool(moving_kind_cb.currentData())))
    reg.register("_nw_moving_kind_cb", moving_kind_cb)

    responding_edit = QLineEdit()
    responding_edit.setPlaceholderText(NOT_SET)
    responding_edit.setToolTip(_RESPONDING_TIP)
    responding_edit.setFixedWidth(_RESPONDING_W)
    responding_edit.editingFinished.connect(lambda: nwc.set_responding_above(ctx, responding_edit.text()))
    reg.register("_nw_responding_edit", responding_edit)
    grp_baseline = sec_baseline.add_row("Baseline", baseline_cb)
    grp_baseline_moving = sec_baseline.add_row("Average over", baseline_moving_spin)
    grp_rim = sec_cohort.add_row("", rim_focus.box, rim_focus.spin)
    grp_cohort = sec_cohort.add_row("", cohort_box)
    grp_moving = sec_smoothing.add_row("", moving_kind_cb, moving_spin)
    grp_responding = sec_smoothing.add_row("Responding above", responding_edit)

    # The Nanowell box is one control in one place on every view, so going to one nanowell is found in one place.
    goto = build_goto_controls(ctx, sec_goto)
    array_controls = _build_array_controls(ctx, sec_array, positions_seg, grp_positions)
    identity = build_identity_controls(ctx, sec_identity)
    statistics = build_statistics_controls(ctx, sec_stats)
    qc_controls = build_qc_controls(ctx, band, sec_qc)


    extremes_spin = SpinBox()
    extremes_spin.setRange(1, EXTREMES_MAX_N)
    extremes_spin.setValue(st.extremes_n)
    extremes_spin.setToolTip(_EXTREMES_TIP)
    extremes_spin.valueChanged.connect(lambda value: nwc.set_extremes_n(ctx, value))
    reg.register("_nw_extremes_spin", extremes_spin)
    extremes_cells = _cells_box(ctx, "_nw_extremes_cells_box")
    extremes_image = _image_channel_combo(ctx, "_nw_extremes_image_channel_cb")
    extremes_tps = _extremes_timepoints_button(ctx, sec_extremes)
    extremes_numbers = QCheckBox("Metrics")
    extremes_numbers.setToolTip(_CROP_METRICS_TIP)
    extremes_numbers.setChecked(st.crop_metrics)
    extremes_numbers.toggled.connect(lambda on: nwc.set_crop_metrics(ctx, on))
    reg.register("_nw_extremes_metrics_box", extremes_numbers)
    grp_extremes = sec_extremes.add_scope("Largest & smallest", extremes_spin, extremes_tps.button, extremes_cells,
                                  extremes_numbers, extremes_image)

    axis_seg = SegmentedControl()
    for key, label in _AXES:
        axis_seg.addSegment(text=label, data=key)
    axis_seg.setToolTip(_AXIS_TIP)
    axis_seg.currentChanged.connect(lambda idx: nwc.set_axis(ctx, _AXES[idx][0]))
    reg.register("_nw_axis_seg", axis_seg)
    # Along x is on the band, after the Where controls: what the view plots against is chosen beside what it plots.
    grp_axis = band.add_scope("Along x", axis_seg)

    control_cb = QComboBox()
    control_cb.setToolTip(_CONTROL_TIP)
    control_cb.currentIndexChanged.connect(lambda _i: nwc.set_control(ctx, control_cb.currentData() or ""))
    reg.register("_nw_control_cb", control_cb)
    grp_control = sec_stats.add_scope("vs", control_cb)
    dist_style = build_distribution_style_controls(ctx, sec_plot)

    variables = build_variable_controls(ctx, sec_plot)

    export_btn, _menu, _act = build_plot_save_menu(
        ctx, band, card_key="_nw_card", data_label="Save nanowell data…",
        data_cb=lambda: nwc.export_page_csv(ctx),
        data_tooltip="Every nanowell, timepoint and metric of the wells the page draws, one row each",
        cells_cb=lambda: export_cell_data_from(
            ctx, cell_scope, unavailable="Select wells with nanowell tables first."))
    band.add_action(export_btn)
    # Pictures: how the page's pictures are drawn. One row, the Display range, for every picture of the image channel
    # the page draws — the crops, the pop-out, the Extremes montage and the Array view's full-resolution image.
    sec_pictures.add_scope("", as_display_row(build_display_range_button(ctx, DISPLAY_RANGE_BUTTONS[0])))
    display_lay.addStretch(1)
    data_lay.addStretch(1)
    band.add_action(display_btn)
    band.add_action(make_style_button(ctx, band, "nanowell"))
    # The row ends in the tab group Data · Appearance · Detail · Share on every page; a slot this page
    # does not use is a disabled button, never a gap.
    from review.core.band_fixed_actions import finish_band
    finish_band(band)
    layout.addWidget(band)
    # The Resolve walk's guide card and the Distribution window's strip are pages of the inspector, opened from the
    # status line under the figure (``status_view``): built hidden, in no layout, in a holder that is never shown, so a
    # refresh that shows one shows it only where the inspector has put it.
    pages_holder = QWidget(main)
    pages_holder.hide()
    guide = build_resolve_guide(ctx, pages_holder)
    window_strip = build_window_strip(ctx, pages_holder)

    # ── the figures ─────────────────────────────────────────────────────────
    card = PlotCard(main, figsize=(_FIG_W, _FIG_H), constrained=False, header=False)
    card.setFigureTitle("")
    reg.register("_nw_card", card)
    reg.register("_nw_fig", card.figure)
    reg.register("_nw_canvas", card.canvas)
    # A click on the figure takes the keyboard focus, so a number still being typed in a band box (Rim focus, whose
    # boxes commit on Enter or focus-out) is committed by the click rather than left uncommitted under a figure
    # that never changes.
    card.canvas.setFocusPolicy(Qt.ClickFocus)
    apply_plot_card_decorators(ctx, card, "Nanowells")
    card.plotThemeChanged.connect(lambda _m: nwc.redraw(ctx))
    mount_array_canvas_tools(ctx, card, array_controls)
    card.canvas.mpl_connect("button_press_event", lambda event: nwc.on_click(ctx, event))
    card.canvas.mpl_connect("button_release_event", lambda event: nwc.on_release(ctx, event))
    card.canvas.mpl_connect("motion_notify_event", lambda event: nwc.on_motion(ctx, event))
    card.canvas.mpl_connect("scroll_event", lambda event: nwc.on_scroll(ctx, event))
    reg.register("_nw_hover_tip", DelayedToolTip(card.canvas))     # a nanowell's card, after a second's rest
    # The Array view fits the region it shows to its axes' shape when it draws, so square pixels and round nanowells
    # hold only at that size; a resize (the window, the site detail opening beside it, the band re-flowing) re-fits
    # it, once the resizing has settled.
    refit = QTimer(card)
    refit.setSingleShot(True)
    refit.setInterval(_REFIT_MS)
    refit.timeout.connect(lambda: nwc.on_canvas_resized(ctx))
    card.canvas.mpl_connect("resize_event", lambda _event: refit.start())
    reg.register("_nw_refit_timer", refit)
    computing = QLabel("Computing…", card)
    computing.setObjectName("NanowellComputing")
    computing.setAlignment(Qt.AlignCenter)
    computing.hide()
    # It covers the whole card as a scrim, so it follows the card's size while it shows, not only when shown.
    card.canvas.mpl_connect("resize_event", lambda _event: computing.resize(card.size()))
    reg.register("_nw_computing_label", computing)
    # A selection change reads the wells it adds once the selection has been still this long, so a run of clicks on
    # the plate starts one load rather than one per click (``controller.queue_load``).
    load_timer = QTimer(card)
    load_timer.setSingleShot(True)
    load_timer.setInterval(LOAD_DEBOUNCE_MS)
    load_timer.timeout.connect(lambda: nwc.run_queued_load(ctx))
    reg.register("_nw_load_timer", load_timer)

    # Built hidden, in no layout: the inspector borrows it as its Detail tab and gives it back here.
    detail = QWidget(main)
    detail_layout = QVBoxLayout(detail)
    detail_layout.setContentsMargins(0, 0, 0, 0)
    detail_card = PlotCard(detail, figsize=(_DETAIL_W, _DETAIL_H), constrained=False, header=False)
    detail_card.setFigureTitle("")
    detail_card.setToolTip("The selected nanowell over time. Click a dot to select it, and click empty space on "
                           "the plot or ✕ above to clear the selection.")
    reg.register("_nw_detail_card", detail_card)
    reg.register("_nw_detail_fig", detail_card.figure)
    reg.register("_nw_detail_canvas", detail_card.canvas)
    apply_plot_card_decorators(ctx, detail_card, "Nanowells", part="nanowell over time")
    detail_layout.addLayout(_detail_header(ctx, detail))
    detail_layout.addWidget(detail_card, 3)
    detail_layout.addWidget(_crops_header(ctx, detail))
    strip_card = PlotCard(detail, figsize=(_DETAIL_W, _STRIP_H), constrained=False, header=False)
    strip_card.setFigureTitle("")
    reg.register("_nw_strip_card", strip_card)
    reg.register("_nw_strip_fig", strip_card.figure)
    reg.register("_nw_strip_canvas", strip_card.canvas)
    apply_plot_card_decorators(ctx, strip_card, "Nanowells", part="crops")
    detail_layout.addWidget(strip_card, 1)
    detail.hide()
    reg.register("_nw_detail_pane", detail)
    # The card goes into the empty-state stack inside a host of its own, as it went in inside the splitter before the
    # detail moved out to the page's right column: a stack resizes its page directly while showing its placeholder, and
    # the card as that page was laid out a few pixels across, so the first draw packed the swarms for no room at all.
    figure_host = QWidget(main)
    figure_layout = QVBoxLayout(figure_host)
    figure_layout.setContentsMargins(0, 0, 0, 0)
    # The card scrolls vertically: every view but one fills the window as it always did (the canvas has no minimum),
    # and the Statistics view's Rare responders page — one row per test, every comparison drawn — sets the canvas'
    # minimum to the height it needs (``_rare_controller.fit_canvas_height``) and is read by scrolling. The wheel over
    # the canvas scrolls only while there is somewhere to scroll; otherwise it reaches the canvas (the Array zoom).
    figure_scroll = QScrollArea(figure_host)
    figure_scroll.setWidgetResizable(True)
    figure_scroll.setFrameShape(QFrame.NoFrame)
    figure_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    figure_scroll.setWidget(card)
    install_canvas_wheel_scroll(card.canvas, figure_scroll)
    reg.register("_nw_figure_scroll", figure_scroll)
    figure_layout.addWidget(figure_scroll)
    figures = wrap_with_empty_state(ctx.window, figure_host, icon="hexagon", reason=nwc.nanowell_empty_reason)
    layout.addWidget(figures, 1)
    # One chip per condition that shapes the figure — Subset, excluded wells, a window, Cell Gating, a Resolve walk —
    # each opening the page that owns it.
    status = build_status_line(ctx, plot_area, window_page=window_strip, resolve_page=guide.frame,
                               excluded_menu_of=lambda: exclusion.excluded.menu())
    layout.addWidget(status.host)
    layout.addWidget(build_details_panel(ctx, plot_area))  # the Distribution's footer, out of its figure

    show_detail = _detail_tab(ctx, detail, card)
    # The crop strip wraps its crops to its own shape in phone layout (``_phone.strip_columns_for``): laid out again
    # once a resize of it settles — the sheet opening, the phone turned, arrive as a burst.
    strip_refit = QTimer(strip_card)
    strip_refit.setSingleShot(True)
    strip_refit.setInterval(_REFIT_MS)
    strip_refit.timeout.connect(lambda: nwc.refit_crop_strip(ctx))
    strip_card.canvas.mpl_connect("resize_event", lambda _event: strip_refit.start())

    def show_computing() -> None:
        computing.setVisible(nwc.computing_shown(ctx))
        computing.resize(card.size())
        computing.raise_()

    def page_visible() -> bool:
        # The page's own area, never its band: phone layout lends the band to its Controls sheet, which hides it while
        # the page is on screen, and judged by the band the page skipped every read a selection asked for.
        return plot_area.isVisible()

    controls = (view_bar, metric_cb, channel_cb, axis_seg, baseline_cb, tp_cb, control_cb, well_cb, cohort_box, moving_spin,
                moving_kind_cb, baseline_moving_spin,
                responding_edit, extremes_spin, extremes_cells, extremes_numbers, *identity.signalling, *goto.signalling, *start.signalling,
                *array_controls.signalling, *statistics.signalling, *rim_focus.signalling,
                *qc_controls.signalling, *dist_style.signalling)

    def refresh_controls() -> None:
        nwc._call(ctx, "_nw_details_refresh")            # shown on the Distribution view only
        channel = nwc.page_channel(ctx)
        blocked = [w.blockSignals(True) for w in controls]
        try:
            name_size_metrics(metric_cb, nwc.size_rule(ctx))
            _select(metric_cb, st.metric)
            view = st.view if st.view in dict(VIEWS) else VIEWS[0][0]
            view_bar.setCurrentIndex(view_index(view))
            _grey_metrics(metric_cb, view, channel, nwc.page_channel_name(ctx))
            _fill_channels(channel_cb, st.data, channel)
            channel_cb.setEnabled(channel_cb.count() > 0 and METRICS.get(st.metric, ("", False))[1]
                                  and _metric_reaches_figure(st, view))
            _refresh_image_channels(ctx, st)
            refresh_display_range_buttons(ctx)
            per_nanowell = st.metric in PER_NANOWELL
            axis_seg.setCurrentByData("wells" if per_nanowell else st.axis)
            axis_seg.setSegmentEnabled(0, not per_nanowell)
            axis_seg.setToolTip(_AXIS_TIP + ("\n\n(Time is greyed: this metric has one value per nanowell.)"
                                             if per_nanowell else ""))
            _fill_baselines(baseline_cb, st.data, st.baseline)
            # Extremes ranks every metric by its fold change, so the baseline always matters there.
            baseline_cb.setEnabled((st.metric in BASELINE_METRICS or view in RANKED_WELL_VIEWS)
                                   and _metric_reaches_figure(st, view))
            tps, shown = nwc.shown_timepoint(ctx)
            _fill_timepoints(tp_cb, tps, st.data.times_h if st.data else {})
            _select(tp_cb, shown)
            well_cb.clear()
            for well in nwc.page_wells(ctx) if st.data else []:
                # On the Identity view each well says its worst verdict, so a contradicted one is found at a glance.
                worst = worst_verdict(st.data, well) if view == "identity" else None
                name = nwc.well_caption(ctx, well)        # its label as the plot tabs name it, and the well
                well_cb.addItem(f"{name} · {worst.replace('_', ' ')}" if worst else name, well)
            _select(well_cb, nwc.page_well(ctx))
            stats_view = view == "statistics"
            fill_control_combo(ctx, st, control_cb, on_statistics=stats_view, tip=_CONTROL_TIP)
            refresh_statistics_controls(st, statistics, stats_view, getattr(ctx.state.selection, "variables", None))
            distribution = view == "distribution"
            wells_axis = distribution and (st.axis == "wells" or per_nanowell)
            at_one_timepoint = wells_axis or stats_view     # the views that draw wells at one timepoint
            # Only the Statistics view compares groups with a control: Distribution draws nothing beside a swarm,
            # so a *vs* there would change no figure.
            compares = stats_view
            array = view == "array"
            # Shown on every view that has a metric at all, and only greyed on the Array view when no layer draws
            # it: hidden, they came and went with the Layers menu and every control after them jumped sideways.
            by_metric = _metric_reaches_figure(st, view)
            metric_cb.setEnabled(by_metric)
            # Shown on every view that draws values (greyed where these settings leave them unused, saying why);
            # not shown where no value is drawn at all (``NO_VALUE_VIEWS``).
            values = view not in NO_VALUE_VIEWS
            grp_metric.setVisible(values)
            grp_channel.setVisible(values)
            grp_baseline.setVisible(values)
            grp_rim.setVisible(values)
            start.shown_on(values)
            grp_axis.setVisible(distribution)
            dist_style.refresh(st, distribution)
            cohort_box.setChecked(st.cohort)
            rim_focus.refresh(ctx)
            start.refresh(st)
            _refresh_array_controls(ctx, st, array, array_controls)
            refresh_identity_controls(st, identity, view == "identity")
            refresh_goto_controls(st, goto, view)
            refresh_qc_controls(ctx, st, view == "qc", qc_controls)
            walk_view = aq.current_view(ctx)
            refresh_queue_controls(ctx, view == walk_view, queue)
            refresh_resolve_guide(ctx, view, guide)
            # Only where values over time are drawn: a per-nanowell metric has one, and a one-well view is one time.
            # Trajectories draws Cell count in place of a per-nanowell metric (``resolve_metric``), and the cohort
            # applies to what it draws, so its box stays where it can be turned off.
            # The moving average is offered where values over time are drawn, and both it and the cohort also on
            # Statistics, which tests one timepoint's values as Distribution draws them: the cohort's choice of
            # nanowells, each value averaged over the window.
            over_time = (distribution and not per_nanowell) or view == "trajectories"
            over_time_or_tested = over_time or (stats_view and not per_nanowell)
            grp_cohort.setVisible(over_time_or_tested)
            _refresh_moving(moving_spin, moving_kind_cb, st)
            grp_moving.setVisible(over_time_or_tested)
            _refresh_baseline_moving(baseline_moving_spin, st, nwc.drawn_metric_column(ctx))
            grp_baseline_moving.setVisible(over_time_or_tested)
            grp_control.setVisible(compares)
            _label_control(grp_control, st, stats_view)
            column = nwc.drawn_metric_column(ctx)
            cut = st.thresholds.get(column) if column else None
            responding_edit.setText("" if cut is None else format_cut(cut))
            grp_responding.setVisible(distribution)
            shows_tp = ((at_one_timepoint and not per_nanowell) or view == "position"
                        or view in RANKED_WELL_VIEWS or view in ONE_WELL_VIEWS)
            shows_well = view in ONE_WELL_VIEWS or view in RANKED_WELL_VIEWS
            _show_where(grp_where, well_part, tp_part, shows_well, shows_tp,
                        walking=view == walk_view, exclude=grp_exclude)
            exclusion.refresh(st, well_cb)
            extremes_spin.setValue(st.extremes_n)
            extremes_cells.setChecked(st.crop_cells)
            extremes_numbers.setChecked(st.crop_metrics)
            extremes_tps.refresh()
            _sync_crop_boxes(ctx, st)
            popout_refresh = ctx.widgets.get_or_none("_nw_popout_refresh")
            if callable(popout_refresh):
                popout_refresh()
            for name in ("_nw_window_refresh", "_nw_popout_window_refresh"):
                window_refresh = ctx.widgets.get_or_none(name)
                if callable(window_refresh):
                    window_refresh()
            grp_extremes.setVisible(view in RANKED_WELL_VIEWS)
            page.refresh()
            data_page.refresh()
            status.refresh()
            variables.refresh(view)
        finally:
            for w, b in zip(controls, blocked):
                w.blockSignals(b)

    reg.register("_nw_show_detail", show_detail)
    reg.register("_nw_show_computing", show_computing)
    reg.register("_nw_page_visible", page_visible)
    reg.register("_nw_refresh_controls", refresh_controls)
    refresh_controls()


#: The control combo's caption: "vs" beside a comparison of samples, **Control** for the Rare responders test, whose
#: every message asks for "the control group" — a two-letter "vs" was easy to miss and named it differently.
CONTROL_CAPTION = "Control"
VS_CAPTION = "vs"


def sc_test_is_rare(st) -> bool:
    return stats_compute.test_spec(st.stats_test)["kind"] == "rare"


def _label_control(group, st, stats_view: bool) -> None:
    """Caption the control combo's group for the test on screen: :data:`CONTROL_CAPTION` on the Statistics view with
    the Rare responders test, :data:`VS_CAPTION` otherwise. Its own function so the page's refresh keeps one branch."""
    from PySide6.QtWidgets import QLabel

    caption = group.findChild(QLabel)
    if caption is not None:
        caption.setText(CONTROL_CAPTION if stats_view and sc_test_is_rare(st) else VS_CAPTION)


def timepoint_text(tp: str, times_h: dict) -> str:
    """How the timepoint control names *tp*: by its hours, as the Plotting tabs' control does (``24 h``), or by its
    own name when the acquisition record gives it no time."""
    hours = times_h.get(tp)
    return f"{hours:g} h" if isinstance(hours, (int, float)) and hours == hours else str(tp)


def _fill_timepoints(combo, tps, times_h: dict) -> None:
    """Fill the timepoint control with *tps* in time order, each named by its hours and carrying its own name as
    data (what the page's state holds) and as its tooltip."""
    combo.clear()
    for tp in tps:
        combo.addItem(timepoint_text(tp, times_h), tp)
        combo.setItemData(combo.count() - 1, f"Timepoint {tp}", Qt.ToolTipRole)
    combo.setEnabled(len(tps) > 1)


def _fill_baselines(combo, data, baseline: str) -> None:
    """The *Baseline* control: the two rules, then every timepoint of the dataset in time order, named as the
    timepoint control names them; *baseline* is selected. A named timepoint the dataset does not have (a restore
    onto another dataset) is listed too, marked, so the control shows what the figure is measured from."""
    combo.clear()
    for key, label in _BASELINES:
        combo.addItem(label, key)
    tps = list(data.timepoints()) if data is not None else []
    times_h = data.times_h if data is not None else {}
    for tp in tps:
        combo.addItem(timepoint_text(tp, times_h), baseline_at(tp))
        combo.setItemData(combo.count() - 1, f"Every fold change measured from timepoint {tp}", Qt.ToolTipRole)
    chosen = baseline_timepoint(baseline)
    if chosen is not None and chosen not in {str(tp) for tp in tps}:
        combo.addItem(f"{chosen} (not in this dataset)", baseline)
    _select(combo, baseline)


def _fill_channels(combo, data, channel) -> None:
    """The *Channel* control: every fluorescence channel with site intensities, then — greyed, with why as the
    tooltip — each channel the run read and did not measure in the nanowells. *channel* is the one drawn."""
    combo.clear()
    if data is None:
        return
    for name in data.channels:
        combo.addItem(name, name)
    for name, why in (getattr(data, "unmeasured_channels", None) or {}).items():
        combo.addItem(f"{name} (not measured)", name)
        item = combo.model().item(combo.count() - 1)
        item.setEnabled(False)
        item.setToolTip(why)
    if channel is not None:
        _select(combo, channel)
    combo.setToolTip(_CHANNEL_TIP if data.channels or getattr(data, "unmeasured_channels", None) else
                     _CHANNEL_TIP + "\n\nThis run measured no fluorescence channel in the nanowells.")


#: The image-channel controls, one setting (``NanowellState.image_channel``) offered beside the crop strip, on the
#: Extremes view and beside the Array view's Image.
_IMAGE_CHANNEL_COMBOS = ("_nw_strip_image_channel_cb", "_nw_extremes_image_channel_cb", "_nw_array_image_channel_cb",
                         "_nw_popout_image_channel_cb")
#: The crop checkboxes built outside the band (beside the strip, in the pop-out), each with the setting it shows:
#: ``refresh_controls`` puts every one that exists back on the state.
_CROP_BOXES = (("_nw_strip_cells_box", "crop_cells"), ("_nw_popout_cells_box", "crop_cells"),
               ("_nw_popout_metrics_box", "crop_metrics"), ("_nw_popout_labels_box", "popout_labels"))


def _sync_crop_boxes(ctx, st) -> None:
    for name, attr in _CROP_BOXES:
        box = ctx.widgets.get_or_none(name)
        if box is not None:
            blocked = box.blockSignals(True)
            box.setChecked(bool(getattr(st, attr)))
            box.blockSignals(blocked)


def _image_channel_combo(ctx, name: str) -> QComboBox:
    """One of the controls that choose the channel the page's pictures are of (:data:`_IMAGE_CHANNEL_COMBOS`)."""
    combo = QComboBox()
    combo.setToolTip(_IMAGE_CHANNEL_TIP)
    combo.currentIndexChanged.connect(lambda _i: nwc.set_image_channel(ctx, combo.currentData() or ""))
    ctx.widgets.register(name, combo)
    return combo


def _refresh_image_channels(ctx, st) -> None:
    """Every image-channel control filled with the phase image and the run's fluorescence channels, on the one
    chosen. Greyed, saying so, when the run read no fluorescence channel."""
    channels = list(getattr(st.data, "image_channels", None) or []) if st.data is not None else []
    phase = (getattr(st.data, "phase_token", "") or "") if st.data is not None else ""
    chosen = nwc.page_image_channel(st)
    for name in _IMAGE_CHANNEL_COMBOS:
        combo = ctx.widgets.get_or_none(name)
        if combo is None:
            continue
        blocked = combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem(f"Phase ({phase})" if phase else "Phase", "")
            for channel in channels:
                combo.addItem(channel, channel)
            _select(combo, chosen)
            combo.setEnabled(bool(channels))
            combo.setToolTip(_IMAGE_CHANNEL_TIP if channels else
                             _IMAGE_CHANNEL_TIP + "\n\nThe run read no fluorescence channel: phase is all there is.")
        finally:
            combo.blockSignals(blocked)


def name_size_metrics(metric_cb, rule) -> None:
    """Name the size-class entries of the Metric menu by the labels typed on Cell Gating (*rule*, a
    ``SizeClassRule``): "T cells count" rather than "Size class 1 count". An incomplete rule leaves the placeholder
    names, and the figure then says the classes are not set."""
    for i in range(metric_cb.count()):
        key = metric_cb.itemData(i)
        if key in METRICS:
            text = rule.name(METRICS[key][0])
            if metric_cb.itemText(i) != text:
                metric_cb.setItemText(i, text)


def _grey_metrics(metric_cb, view: str, channel, active_channel) -> None:
    """Grey each Metric entry *view* cannot draw, with the reason as its tooltip: a channel metric with no site
    intensities for the page's channel, and a metric with one value per nanowell on a view of values over time."""
    for i in range(metric_cb.count()):
        key = metric_cb.itemData(i)
        has_channel = not METRICS[key][1] or channel is not None
        over_time = not (view in _OVER_TIME_VIEWS and key in PER_NANOWELL)
        item = metric_cb.model().item(i)
        item.setEnabled(has_channel and over_time)
        item.setToolTip("" if has_channel and over_time else
                        "One value per nanowell: no fold change to follow over time." if has_channel else
                        f"No site intensities for the channel ({active_channel or 'none'}): this run measured no "
                        f"fluorescence in the nanowells.")


def _extremes_timepoints_button(ctx, parent) -> SimpleNamespace:
    """The Extremes view's **Timepoints**: which of the well's timepoints the montage shows as columns, each named by
    its hours as the Timepoint control names it, ticked on the application's one multi-select page in the inspector.
    Fewer columns give larger crops. The ranking timepoint is always shown, so its row is ticked and greyed; **All**
    clears the choice."""
    from review.core import inspector_pages

    button = buttons.tool_button(parent)
    button.setToolButtonStyle(Qt.ToolButtonTextOnly)
    button.setToolTip(_EXTREMES_TPS_TIP)

    ctx.widgets.register("_nw_extremes_tps_btn", button)

    def state():
        st = ctx.state.feature_slice("nanowell")
        tps, ranked = nwc.shown_timepoint(ctx) if st is not None and st.data is not None else ([], "")
        return st, list(tps), ranked

    def chosen(keys) -> None:
        _st, tps, ranked = state()
        shown = set(keys) | ({ranked} if ranked else set())
        nwc.set_extremes_timepoints(ctx, [] if shown >= set(tps) else [t for t in tps if t in shown])
        refresh()

    def open_page() -> None:
        st, tps, ranked = state()
        shown = set(nwc.extremes_columns(tps, ranked, st.extremes_tps if st is not None else []))
        times = st.data.times_h if st is not None and st.data is not None else {}
        picker = inspector_pages.open_multi_select(
            ctx, button, key="nanowell/extremes_timepoints", title="Timepoints",
            items=[(tp, timepoint_text(tp, times) + (" (ranked, always shown)" if tp == ranked else "")) for tp in tps],
            checked=[tp for tp in tps if tp in shown], on_change=chosen)
        if picker is not None:
            for key, box in zip(picker.keys(), picker.boxes()):
                box.setEnabled(key != ranked)

    def refresh() -> None:
        st, tps, ranked = state()
        shown = nwc.extremes_columns(tps, ranked, st.extremes_tps if st is not None else [])
        text = "Timepoints: all" if len(shown) >= len(tps) else f"Timepoints: {len(shown)} of {len(tps)}"
        button.setText(f"{text} ›")

    button.clicked.connect(lambda _=False: open_page())
    ctx.widgets.register("_nw_extremes_tps_open", open_page)
    return SimpleNamespace(button=button, refresh=refresh)


def _cells_box(ctx, name: str) -> QCheckBox:
    """**Cells**: the counted cells drawn as dots on every crop the page shows — the strip, the pop-out and the
    Extremes montage — as the Array view's Cells layer draws them. One setting (``NanowellState.crop_cells``), offered
    beside the strip and on the Extremes view; ``refresh_controls`` keeps both boxes on it."""
    box = QCheckBox("Cells")
    box.setToolTip(_CROP_CELLS_TIP)
    box.setChecked(bool(ctx.state.feature_slice("nanowell").crop_cells))
    box.toggled.connect(lambda on: nwc.set_crop_cells(ctx, on))
    ctx.widgets.register(name, box)
    return box


#: The Detail tab's title for the site detail, and its button that clears the nanowell selection.
DETAIL_TITLE = "Selected nanowell"
CLEAR_SELECTION_TEXT = "Clear selection"


def _detail_tab(ctx, detail: QWidget, card):
    """``show_detail(on)``: the site detail as the inspector's Detail tab while a nanowell is selected.

    A nanowell **just picked** opens the inspector on the tab. A redraw of the one already picked — a setting
    changed, its crops arriving — updates the detail in place and never re-opens an inspector the user closed: the
    detail is redrawn on every redraw of the page, and one that re-opened itself each time could not be closed at
    all. With no nanowell selected the tab is emptied."""
    from review.core import inspector_service

    opened_for: list = [None]

    def show_detail(on: bool) -> None:
        st = ctx.state.feature_slice("nanowell")
        picked = tuple(tuple(site) for site in (st.selected_sites or [])) if on else None
        if picked is None:
            # Only this page's detail is emptied: another page's Detail tab is not this page's to clear (row A3).
            if inspector_service.inspector(ctx).tabWidget("detail") is detail:
                inspector_service.clear_detail(ctx)
            opened_for[0] = None
            return
        fresh = picked != opened_for[0]
        opened_for[0] = picked
        inspector_service.show_detail(ctx, detail, DETAIL_TITLE, anchor=card, fill=True, reveal=fresh)

    return show_detail


def _detail_header(ctx, parent) -> QHBoxLayout:
    """The site detail's title row, with **Clear selection** — which empties the Detail tab
    (``controller.redraw_detail`` fills it only while a selected nanowell has a series). Without it the only way to
    deselect was a click on empty space in the plot, which nothing on screen says. It is not a close button: the
    inspector's header has the one Close, which leaves the selection as it is."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    title = QLabel(DETAIL_TITLE, parent)
    title.setProperty("textRole", "label")
    clear = buttons.default(CLEAR_SELECTION_TEXT, parent)
    clear.setToolTip("Deselect the nanowell: its rings and this detail go")
    clear.clicked.connect(lambda _=False: nwc.clear_selection(ctx))
    ctx.widgets.register("_nw_detail_clear_btn", clear)
    row.addWidget(title)
    row.addStretch(1)
    row.addWidget(clear)
    return row


def _crops_header(ctx, parent) -> QWidget:
    """The row above the site detail's crop strip: what the strip is, and **Pop out**, which opens the crops large in
    a window of their own (:func:`_popout_window`, ``controller.pop_out_crops``).

    A flow of controls rather than a fixed row: at phone width a fixed row cut every control to a few letters
    ("Crops ove", "Cel", "op ou"), so the row wraps onto as many lines as it needs instead."""
    from widgets.flow_layout import FlowLayout, sync_flow_height

    host = QWidget(parent)
    row = FlowLayout(host, h_spacing=8)
    sync_flow_height(host)
    title = QLabel("Crops over time", host)
    title.setProperty("textRole", "label")
    button = buttons.default("Pop out", host)
    button.setToolTip("Open the first selected nanowell's crops at every timepoint, large, in a window of their own "
                      "— on one brightness scale, so changes between timepoints read as changes. The window "
                      "follows the selection.")
    button.clicked.connect(lambda _=False: nwc.pop_out_crops(ctx))
    ctx.widgets.register("_nw_popout_btn", button)
    ctx.widgets.register("_nw_open_popout", lambda: _open_popout(ctx))
    row.addWidget(title)
    row.addWidget(_cells_box(ctx, "_nw_strip_cells_box"))
    row.addWidget(_image_channel_combo(ctx, "_nw_strip_image_channel_cb"))
    row.addWidget(_go_to_button(ctx, "_nw_strip_go_to_btn", host))
    row.addWidget(button)
    return host


def _go_to_button(ctx, name: str, parent) -> QPushButton:
    """**Go to nanowell**: the crops' nanowell on Identity ▸ Blink (``controller.go_to_site_in_blink``)."""
    button = buttons.default("Go to nanowell", parent)
    button.setToolTip(_GO_TO_TIP)
    button.clicked.connect(lambda _=False: nwc.go_to_site_in_blink(ctx))
    ctx.widgets.register(name, button)
    return button


def _open_popout(ctx) -> None:
    """Show the pop-out. A window first opened at a desk and opened again after phone layout came on folds its controls
    away once, as one built on a phone does; the person's own Show / Hide controls choice stands after that."""
    window = _popout_window(ctx)
    if nw_phone.on_phone() and not getattr(window, "_folded_for_phone", False):
        toggle = ctx.widgets.get_or_none("_nw_popout_controls_btn")
        if toggle is not None:
            toggle.setChecked(True)
    window._folded_for_phone = nw_phone.on_phone() or getattr(window, "_folded_for_phone", False)
    window.show_raised()


def _popout_window(ctx):
    """The pop-out crops window, built on first use and kept: a non-modal dialog owned by the app's window, so it
    stays above it and closes with it, holding one :class:`PlotCard` the controller draws the crops on."""
    window = ctx.widgets.get_or_none("_nw_popout")
    if window is not None:
        return window
    from widgets.plot_card import PlotCard

    window = _PopoutWindow(ctx.window)
    window.setWindowTitle("Nanowell crops")
    layout = QVBoxLayout(window)
    layout.setContentsMargins(0, 0, 0, 0)
    # One wrapping toolbar rather than three stacked rows: the controls pack onto as few lines as the width allows,
    # in the order image → panels → window → actions, and folded away together by the chrome bar.
    rows = _flow_controls(window, _popout_controls(ctx, window),
                          build_popout_view_controls(ctx, window, timepoint_text),
                          build_popout_window_controls(ctx, window),
                          last=(ctx.widgets.get("_nw_popout_go_to_btn"), ctx.widgets.get("_nw_popout_save_btn")))
    for combo in rows.findChildren(QComboBox):
        # A combo sizes to its longest entry (a metric's whole name), which made the row wider than a phone; it takes
        # room for twelve characters and elides the rest, its list still showing every entry in full.
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(12)
    # On a phone the figure is what the window is for and a screen is short, so the controls start folded away behind
    # "Show controls": opened first they filled the window and left the figure off the screen.
    layout.addLayout(build_popout_chrome(ctx, window, rows, hidden=nw_phone.on_phone()))
    layout.addWidget(rows)
    card = PlotCard(window, figsize=(_FIG_W, _FIG_H * 0.8), constrained=False, header=False)
    card.setFigureTitle("")
    layout.addWidget(card)
    window.resize(900, 640)
    ctx.widgets.register("_nw_popout", window)
    ctx.widgets.register("_nw_popout_card", card)
    ctx.widgets.register("_nw_popout_fig", card.figure)
    ctx.widgets.register("_nw_popout_canvas", card.canvas)
    # Without this the Save menu's *Save to Saved Plots* reached a card with no save handler and did nothing.
    from review.core.ui_helpers import apply_plot_card_decorators
    apply_plot_card_decorators(ctx, card, "Nanowells", part="crops pop-out")
    card.plotThemeChanged.connect(lambda _m: nwc.draw_popout(ctx))
    card.canvas.mpl_connect("button_press_event", lambda event: wnc.on_popout_press(ctx, event))
    card.canvas.mpl_connect("button_release_event", lambda event: wnc.on_popout_release(ctx, event))
    card.canvas.mpl_connect("motion_notify_event", lambda event: wnc.on_popout_motion(ctx, event))
    card.canvas.mpl_connect("scroll_event", lambda event: wnc.on_popout_scroll(ctx, event))
    ctx.widgets.register("_nw_popout_hover_tip", DelayedToolTip(card.canvas))
    # Timepoints and Channels open their lists as small windows of the pop-out's own, which hand activation back
    # to it when they close; the two menus are what the main window took it from.
    window.keep_above_after_choices([ctx.widgets.get_or_none(n) for n in (
        "_nw_popout_grid_menu", "_nw_popout_save_menu")])
    refresh = ctx.widgets.get_or_none("_nw_refresh_controls")
    if callable(refresh):
        refresh()                                        # the new controls start on the page's settings
    return window


def _flow_controls(window, *rows, last=()) -> QWidget:
    """The widgets of each box layout in *rows*, moved in order into one wrapping toolbar. A layout's stretch is
    dropped (a flow has no right edge to push against) and a row's widgets stay in the order it added them, so the
    builders keep describing their own controls and this decides how they are arranged."""
    from widgets.flow_layout import FlowLayout, sync_flow_height

    host = QWidget(window)
    host.setObjectName("NanowellPopoutControls")
    flow = FlowLayout(host, margin=8, h_spacing=8, v_spacing=6)
    sync_flow_height(host)
    widgets = []
    for row in rows:
        while row.count():
            widget = row.takeAt(0).widget()
            if widget is not None:
                widgets.append(widget)
    # Actions (Go to nanowell, Save) close the toolbar whichever row built them; the rest keep the order built.
    closing = [w for w in widgets if w in last]
    for widget in [w for w in widgets if w not in last] + closing:
        widget.setParent(host)
        flow.addWidget(widget)
    return host


def _popout_controls(ctx, window) -> QHBoxLayout:
    """The pop-out's own row of controls, so its crops are set where they are looked at: the image channel, the
    display range, the counted cells, the numbers and the labels on the crops, and **Go to nanowell**. Each is the
    page's one setting (the strip and the Extremes view show the same), kept in step by ``refresh_controls``."""
    row = QHBoxLayout()
    row.addWidget(_image_channel_combo(ctx, "_nw_popout_image_channel_cb"))
    row.addWidget(_cells_box(ctx, "_nw_popout_cells_box"))
    metrics = QCheckBox("Metrics", window)
    metrics.setToolTip(_POPOUT_METRICS_TIP)
    metrics.toggled.connect(lambda on: nwc.set_crop_metrics(ctx, on))
    ctx.widgets.register("_nw_popout_metrics_box", metrics)
    labels = QCheckBox("Labels", window)
    labels.setToolTip(_POPOUT_LABELS_TIP)
    labels.toggled.connect(lambda on: nwc.set_popout_labels(ctx, on))
    ctx.widgets.register("_nw_popout_labels_box", labels)
    row.addWidget(metrics)
    row.addWidget(labels)
    row.addStretch(1)
    row.addWidget(_go_to_button(ctx, "_nw_popout_go_to_btn", window))
    return row


class _PopoutWindow(QDialog):
    """The pop-out's window: a non-modal ``QDialog`` owned by the app's window, as every other free-standing window in
    Review is (the per-sample control editor, the focus curve, the gating optimizer). A dialog is a transient window
    of its parent, so it stays above it. A plain ``QWidget`` with the ``Qt.Window`` flag carries no such owner on
    Windows, and there the window dropped behind the app the first time its **Cells** box was toggled."""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setModal(False)
        # The title bar's minimise and maximise buttons. ``Qt.Dialog`` already holds the ``Qt.Window`` bit, so setting
        # that flag changed nothing and a dialog's title bar has neither: the hints themselves are what add them.
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint)

    def keep_above_after_choices(self, menus) -> None:
        """Bring the window back to the front when a choice made in it closes a popup. A menu or a combo's list is a
        window of its own, and when it closes the system hands activation to the app's main window — which, until
        this, left the pop-out behind it after Timepoints, Channels, Grid, Save and every combo. Only a choice made
        here raises it: clicking the main window directly (to pick another nanowell) must still bring that forward."""
        # One zero-delay timer. A menu is reached through ``triggered`` (an entry chosen) and not ``aboutToHide``: a menu
        # is hidden as the window is deleted, and a connection to that signal crashes the interpreter then. A menu
        # left by a click outside it, or Escape, has no choice to follow.
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(0)                            # after the popup has closed and activation has moved
        timer.timeout.connect(self.raise_if_open)
        for menu in menus:
            if menu is not None:
                menu.triggered.connect(lambda _action: timer.start())
        for combo in self.findChildren(QComboBox):
            combo.activated.connect(lambda _i: timer.start())
        for box in self.findChildren(QCheckBox):
            box.toggled.connect(lambda _on: timer.start())

    def raise_if_open(self) -> None:
        if shiboken6.isValid(self) and self.isVisible():
            self.raise_()
            self.activateWindow()

    def show_raised(self) -> None:
        self.show()
        # The controls flow onto as many lines as the width allows, which Qt works out on the next event-loop turn;
        # doing it now means the window opens with its controls placed and the figure sized to the room they leave.
        self.layout().activate()
        self.raise_()
        self.activateWindow()


def _button(text: str, tip: str, on_click) -> QPushButton:
    button = buttons.default(text)
    button.setToolTip(tip)
    if on_click is not None:
        button.clicked.connect(lambda _=False: on_click())
    return button


def _layers_button(ctx, parent) -> tuple[QToolButton, dict, dict]:
    """The Array view's *Layers* row: a page of the inspector with a box per switchable layer, the nanowells'
    colouring as a choice of two, and the presets as buttons — not a menu of ticks and a submenu."""
    from PySide6.QtWidgets import QButtonGroup, QCheckBox, QRadioButton

    from review.core.inspector_panels import make_popover_button

    button, page, lay = make_popover_button("Layers", parent, ctx=ctx, tab="data")
    button.setToolTip(_LAYERS_TIP)
    reg = ctx.widgets
    layer_actions = {}
    for key, label, tip in _LAYERS:
        box = QCheckBox(label, page)
        box.setToolTip(tip)
        box.toggled.connect(lambda on, key=key: nwc.set_layer(ctx, key, on))
        reg.register(f"_nw_layer_{key}", box)
        lay.addWidget(box)
        layer_actions[key] = box
    caption = QLabel("Nanowells", page)
    caption.setProperty("textRole", "help")
    lay.addWidget(caption)
    group = QButtonGroup(page)
    colour_actions = {}
    for key, label in (("metric", "Fill nanowells by the metric"), ("state", "Outline nanowells by state")):
        radio = QRadioButton(label, page)
        group.addButton(radio)
        radio.toggled.connect(lambda on, key=key: nwc.set_layer(ctx, "colour", key) if on else None)
        reg.register(f"_nw_colour_{key}", radio)
        lay.addWidget(radio)
        colour_actions[key] = radio
    caption = QLabel("Show as", page)
    caption.setProperty("textRole", "help")
    lay.addWidget(caption)
    for key, label in _PRESETS:
        # The preset's name on the button and what it shows on a wrapped line under it: as one button text the
        # longest was 664 px, wider than a phone's Controls sheet, which then scrolled sideways.
        name, _sep, said = label.partition(" — ")
        preset = buttons.default(name, page)
        preset.setToolTip(label)
        preset.clicked.connect(lambda _=False, key=key: nwc.apply_array_preset(ctx, key))
        reg.register(f"_nw_preset_{key}", preset)
        lay.addWidget(preset)
        if said:
            note = QLabel(said[:1].upper() + said[1:], page)
            note.setProperty("textRole", "help")
            note.setWordWrap(True)
            lay.addWidget(note)
    reg.register("_nw_layers_btn", button)
    return button, layer_actions, colour_actions


def _show_where(group, well_part, tp_cb, shows_well: bool, shows_tp: bool, *, walking: bool,
                exclude: QWidget | None = None) -> None:
    """The Where item: the well and the timepoint where the view draws them, the item gone when it draws neither or
    while the anchor walk stands in its place. The flow layout sees only the item, so it is asked to measure it
    again when what it holds changes. *exclude* (the Exclude item, among the band's narrowings) acts on the Well's well,
    so it is shown exactly when the Well is."""
    if exclude is not None:
        exclude.setVisible(shows_well and not walking)
    changed = well_part.isVisibleTo(group) != shows_well or tp_cb.isVisibleTo(group) != shows_tp
    well_part.setVisible(shows_well)
    tp_cb.setVisible(shows_tp)
    group.setVisible((shows_well or shows_tp) and not walking)
    if changed:
        group.adjustSize()
        group.updateGeometry()


def mount_array_canvas_tools(ctx, card, c: SimpleNamespace) -> None:
    """Put the Array view's zoom, *Overlays* and *Notes* under the figure, after its navigation buttons, each group behind a
    separator; shown with the view's other controls. On the Array view *Reset view* is *Fit*: the view keeps its
    own region (``state.region``), which matplotlib's home does not know."""
    toolbar = card.toolbar
    c.groups += [toolbar.add_group(*c.canvas_tools), toolbar.add_group(c.overlays_btn)]
    c.notes_group = toolbar.add_group(c.notes_btn)

    def home() -> None:
        st = ctx.state.feature_slice("nanowell")
        if st is not None and st.view == "array":
            nwc.array_fit(ctx)
        else:
            toolbar.nav.home()

    toolbar.setHomeHandler(home)


def _grey(widget, base_tip: str, reason: str | None) -> None:
    """Enable *widget*, or grey it with *reason* after its own tooltip: a greyed control says why."""
    widget.setEnabled(reason is None)
    widget.setToolTip(base_tip if reason is None else f"{base_tip}\n\n{reason}")


def _metric_reaches_figure(st, view: str) -> bool:
    """Whether the Metric and Baseline controls change what *view* draws: on the Array view only through the
    nanowells' fill or their written values, so not when neither is drawn; never on the Identity view, which draws
    the identity check's distances and the montages, no metric."""
    if view in NO_VALUE_VIEWS:
        return False
    layers = nwc.drawn_layers(st)
    return view != "array" or (layers.nanowells and layers.colour == "metric") or layers.values


def _refresh_array_controls(ctx, st, on_view: bool, c: SimpleNamespace) -> None:
    """The Array view's controls in step with its layers; shown only on that view. What the lattice frame cannot
    draw (the image, the tiles, the anchor) is greyed there and says why."""
    layers = st.layers
    lattice = layers.lattice()
    _select(c.image_cb, layers.image)
    c.image_cb.setEnabled(not lattice)
    c.positions_seg.setCurrentByData(layers.positions)
    names = {k: label for k, label, _t in _LAYERS}
    for key, action in c.layer_actions.items():
        action.setChecked(getattr(layers, key))
        well_frame_only = key in ("tiles", "anchor")
        action.setEnabled(not (lattice and well_frame_only))
        action.setText(names[key] + (" (measured positions only)" if lattice and well_frame_only else ""))
    for key, action in c.colour_actions.items():
        action.setChecked(layers.colour == key)
        action.setEnabled(layers.nanowells)
    for group in c.groups:
        group.setVisible(on_view)
    if getattr(c, "notes_group", None) is not None:
        c.notes_group.setVisible(st.view in NOTES_VIEWS)
    c.overlays_btn.setChecked(not st.overlays_hidden)
    c.notes_btn.setChecked(layers.notes)
    if not on_view:
        c.grp_anchor.setVisible(False)
        return
    _refresh_array_greying(ctx, st, c, lattice)
    # Hidden, not greyed, during a walk: a plate-wide re-run in the middle of one means nothing, and the walk ends on
    # the QC view, which has it. It is the last control of the last item, so nothing moves.
    c.rerun_btn.setVisible(aq.active_queue(ctx) is None)
    can_set = nwc.anchor_controls(ctx)[0]
    canvas = ctx.widgets.get_or_none("_nw_canvas")
    if canvas is not None:
        canvas.setCursor(Qt.CrossCursor if on_view and st.anchor_mode and can_set else Qt.ArrowCursor)


def _refresh_array_greying(ctx, st, c: SimpleNamespace, lattice: bool) -> None:
    """Every Array control greyed where it cannot act, saying why, and on the view whatever the layers say, so turning
    a layer on or off never moves the controls beside it."""
    image = st.layers.image
    no_image = (_LATTICE_REASON if lattice else "Image is Off." if image == "off" else None)
    _grey(c.image_cb, _IMAGE_TIP, _LATTICE_REASON if lattice else None)
    channels = bool(getattr(st.data, "image_channels", None)) if st.data is not None else False
    _grey(c.image_channel_cb, _IMAGE_CHANNEL_TIP,
          no_image or ("The run montage is the phase image only: choose Image ▸ Full resolution to draw a channel."
                       if image == "montage" else None)
          or (None if channels else "The run read no fluorescence channel: phase is all there is."))
    _grey(c.one_btn, _ONE_TIP, None if nwc.array_um_per_px(ctx) is not None else
          "No image is drawn (Image Off, or Lattice positions): there is no image pixel to match.")
    can_set, can_clear, can_rerun = nwc.anchor_controls(ctx)
    why = nwc.anchor_unavailable_reason(ctx) if not can_set else None
    c.grp_anchor.setVisible(True)
    _grey(c.anchor_btn, _ANCHOR_TIP, why)
    c.anchor_btn.setChecked(st.anchor_mode and can_set)
    _grey(c.clear_anchor_btn, _CLEAR_ANCHOR_TIP, None if can_clear else
          why or "No anchor is set for this well at this timepoint.")
    _grey(c.rerun_btn, _RERUN_TIP, None if can_rerun else "No well has an anchor that no run has used yet.")


def _build_positions_control(ctx, band):
    """The Array view's *Positions* (Measured | Lattice): which nanowell positions the view draws — a central
    selection, so it sits on the band's first row beside the well and timepoint. Returns the control and its item."""
    from widgets.segmented_control import SegmentedControl

    positions_seg = SegmentedControl()
    for key, label in _POSITIONS:
        positions_seg.addSegment(text=label, data=key)
    positions_seg.setToolTip(_POSITIONS_TIP)
    positions_seg.currentChanged.connect(lambda idx: nwc.set_layer(ctx, "positions", _POSITIONS[idx][0]))
    ctx.widgets.register("_nw_positions_seg", positions_seg)
    return positions_seg, band.add_scope("Positions", positions_seg)


def _build_array_controls(ctx, band, positions_seg, grp_positions) -> SimpleNamespace:
    """The Array view's controls. Among the band's viewing controls: Image and Layers — how the picture is drawn — then
    Set anchor / Clear anchor / *Re-run wells…*. *Positions* (``positions_seg`` in ``grp_positions``, built by
    :func:`_build_positions_control`) is on the first row with the well and timepoint, and is shown and hidden with
    the rest of the view's controls. Under the figure, beside its navigation buttons
    (:func:`mount_array_canvas_tools`), the zoom and *Overlays* — viewing actions on the picture rather than settings
    of it."""
    reg = ctx.widgets

    image_cb = _combo(_IMAGES, _IMAGE_TIP)
    image_cb.currentIndexChanged.connect(lambda _i: nwc.set_layer(ctx, "image", image_cb.currentData() or "off"))
    reg.register("_nw_image_cb", image_cb)
    image_channel_cb = _image_channel_combo(ctx, "_nw_array_image_channel_cb")
    grp_image = band.add_scope("Image", image_cb, image_channel_cb)

    layers_btn, layer_actions, colour_actions = _layers_button(ctx, band)
    # Two settings of the figure, each acting at once: switches named for what is true when on (ARCHITECTURE.md §8, *Choosing a control*).
    from widgets.toggle_switch import ToggleSwitch
    overlays_btn = ToggleSwitch("Show overlays", checked=True)
    overlays_btn.setToolTip(_OVERLAYS_TIP)
    overlays_btn.toggled.connect(lambda on: nwc.set_overlays(ctx, on))
    reg.register("_nw_overlays_btn", overlays_btn)
    # The footer's Notes, also a button: the Layers menu's entry alone was hard to find (UX review N6). Like
    # Overlays it shows or hides what is on the figure, so it sits beside Overlays under the figure.
    notes_btn = ToggleSwitch("Show notes")
    notes_btn.setToolTip(_NOTES_TIP)
    notes_btn.toggled.connect(lambda on: nwc.set_layer(ctx, "notes", on))
    reg.register("_nw_notes_btn", notes_btn)
    grp_layers = band.add_scope("", layers_btn)

    out_btn = _button("−", _ZOOM_OUT_TIP, lambda: nwc.array_zoom(ctx, 1 / nwc.BUTTON_STEP))
    zoom_lbl = QLabel("")
    zoom_lbl.setObjectName("NanowellZoomLabel")
    zoom_lbl.setToolTip(_ZOOM_TIP)
    in_btn = _button("+", _ZOOM_IN_TIP, lambda: nwc.array_zoom(ctx, nwc.BUTTON_STEP))
    fit_btn = _button("Fit", "Show the whole well (everything drawn).", lambda: nwc.array_fit(ctx))
    one_btn = _button("1:1", _ONE_TIP, lambda: nwc.array_one_to_one(ctx))
    reg.register("_nw_zoom_out_btn", out_btn)
    reg.register("_nw_zoom_in_btn", in_btn)
    reg.register("_nw_zoom_lbl", zoom_lbl)
    reg.register("_nw_fit_btn", fit_btn)
    reg.register("_nw_one_btn", one_btn)

    def refresh_zoom() -> None:
        st = ctx.state.feature_slice("nanowell")
        factor = nwc.array_zoom_factor(st.drawn) if st is not None and st.view == "array" else None
        zoom_lbl.setText("" if factor is None else f"{factor:.2g}×" if factor < 10 else f"{factor:.0f}×")
        _grey(out_btn, _ZOOM_OUT_TIP, None if factor is not None and factor > nwc.ZOOM_OUT_LIMIT * 1.0001 else
              "Zoomed out as far as the view goes.")
        _grey(in_btn, _ZOOM_IN_TIP, None if factor is not None and factor < nwc.ZOOM_IN_LIMIT / 1.0001 else
              "Zoomed in as far as the view goes.")

    reg.register("_nw_refresh_zoom", refresh_zoom)

    # The anchor's buttons last: actions on the picture, after the settings that say how it is drawn.
    # A tool: pressed in while the next click on the picture sets the anchor (``ui.buttons.mode_tool``).
    anchor_btn = buttons.mode_tool("Set anchor")
    anchor_btn.setToolTip(_ANCHOR_TIP)
    anchor_btn.toggled.connect(lambda on: nwc.set_anchor_mode(ctx, on))
    clear_anchor_btn = _button("Clear anchor", _CLEAR_ANCHOR_TIP, lambda: nwc.clear_anchor(ctx))
    # Shorter here than on the QC view, where it has room: every button beside it already says "anchor".
    rerun_btn = _button("Re-run wells…", _RERUN_TIP, lambda: nwc.rerun_anchored(ctx))
    reg.register("_nw_anchor_btn", anchor_btn)
    reg.register("_nw_clear_anchor_btn", clear_anchor_btn)
    reg.register("_nw_rerun_btn", rerun_btn)
    grp_anchor = band.add_scope("", anchor_btn, clear_anchor_btn, rerun_btn)

    return SimpleNamespace(
        image_cb=image_cb, positions_seg=positions_seg, layer_actions=layer_actions, colour_actions=colour_actions,
        groups=[grp_positions, grp_image, grp_layers], grp_anchor=grp_anchor, one_btn=one_btn,
        image_channel_cb=image_channel_cb, canvas_tools=(out_btn, zoom_lbl, in_btn, fit_btn,
                                                                              one_btn),
        anchor_btn=anchor_btn, clear_anchor_btn=clear_anchor_btn, rerun_btn=rerun_btn, overlays_btn=overlays_btn,
        notes_btn=notes_btn,
        signalling=(image_cb, positions_seg, anchor_btn, overlays_btn, notes_btn, *layer_actions.values(),
                    *colour_actions.values()))
