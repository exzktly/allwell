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
    QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from review.features.export.service import export_cell_data_from
from review.features.nanowell import _phone as nw_phone
from review.features.nanowell import _window_controller as wnc
from review.features.nanowell import controller as nwc
from review.features.nanowell import statistics_compute as stats_compute
from review.features.nanowell.cell_scope_compute import cell_scope
from review.features.nanowell.anchor_queue_view import (
    build_queue_controls, refresh_queue_controls,
)
from review.features.nanowell.resolve_view import build_resolve_guide, refresh_resolve_guide
from review.features.nanowell.exclude_view import build_exclude_controls
from review.features.nanowell.gate_view import GATE_TITLE, build_gate_page, build_gate_row
from review.domain import nanowell_rim_focus as rfc
from review.features.nanowell import _section_controls
from review.features.nanowell._section_controls import (  # noqa: E402,F401 — the texts, where the specs are
    CLEAR_ANCHOR_TIP as _CLEAR_ANCHOR_TIP, GO_TO_TIP as _GO_TO_TIP, CROP_CELLS_TIP as _CROP_CELLS_TIP, IMAGES as _IMAGES,
    IMAGE_TIP as _IMAGE_TIP, NOTES_TIP as _NOTES_TIP, NOTES_VIEWS, ONE_TIP as _ONE_TIP, OVERLAYS_TIP as _OVERLAYS_TIP,
    POSITIONS as _POSITIONS, POSITIONS_TIP as _POSITIONS_TIP, RERUN_TIP as _RERUN_TIP,
 CROP_METRICS_TIP as _CROP_METRICS_TIP, EXTREMES_TIP as _EXTREMES_TIP,
    IMAGE_CHANNEL_TIP as _IMAGE_CHANNEL_TIP, LATTICE_REASON as _LATTICE_REASON, POPOUT_LABELS_TIP as _POPOUT_LABELS_TIP,
    POPOUT_METRICS_TIP as _POPOUT_METRICS_TIP, render_setting,
)
from review.features.nanowell.details_view import build_details
from review.features.nanowell.variables_view import build_variable_controls
from review.features.nanowell.window_view import build_popout_chrome, build_window_strip
from review.features.nanowell.z_bar_view import build_z_bar
from review.features.nanowell.popout_panel_view import build_popout_panel
from review.features.nanowell import _goto_controller as gtc
from review.features.nanowell.identity_view import build_blink_timer
from review.features.nanowell.qc_view import build_qc_controls, refresh_qc_controls
from review.features.nanowell.subset_view import build_subset_control
from review.core.inspector_panels import as_display_row, make_data_page, make_popover_button
from review.features.nanowell import controls
from review.features.nanowell.controls import (  # noqa: F401 — re-exported: callers and tests import them from here
    NO_VALUE_VIEWS, ONE_WELL_VIEWS, RANKED_WELL_VIEWS, VIEWS, baseline_moving_greyed, timepoint_text,
)
from ui.controls.binding import Binder
from ui.controls.build import render_band, render_rows
from review.features.nanowell.status_view import build_status_line
from review.features.nanowell.sections_panel import SectionedPage
from widgets.control_band import ControlBand
from widgets.delayed_tooltip import DelayedToolTip
from widgets import touch_glyph
from ui import buttons

#: The Array view's image layer, as its combo lists it.
#: The Array view's switchable layers, in the order its Layers menu lists them, with what each draws.
#: The band's *Notes* button: the Layers menu's *Notes*, where it can be found.
#: The views whose footer the *Notes* switch shortens (the Distribution's footer is on its Details page instead).
_LAYERS = (("nanowells", "Nanowells", "Each nanowell, filled by the metric or outlined by its state."),
           ("addresses", "Addresses", "Each nanowell's q,r, wherever it is drawn large enough to hold it."),
           ("values", "Values", "Each nanowell's value of the Metric, written inside it (under its q,r when "
                                "Addresses is on) wherever it is drawn large enough to hold it."),
           ("cells", "Cells", "A dot at the centre of each cell the run counted, from its cell table. A cell's "
                              "outline is drawn on the selected nanowell's crops, where it is large enough to read."),
           ("tiles", "Tiles", "Each tile's placement, colored by how the run placed it, with its residual."),
           ("anchor", "Anchor", "The anchor set by hand, and what the grid record says about addressing this "
                                "timepoint; with it on, Set anchor is offered."),
           ("record", "Run record", "The grid record of this timepoint and a line for every other, beside the figure."),
           ("notes", "Notes", "The footer in full: how the positions, fills, outlines and tiles are drawn, and the "
                              "grid status of this timepoint. Off, the footer keeps the counts and anything that "
                              "went wrong."))


def array_layers() -> tuple:
    """``(key, label, what it is)`` of each layer the Array view's Layers page lists."""
    return _LAYERS


#: The Layers menu's presets: every layer at once, as the views this one replaced drew them.
_PRESETS = (("map", "Array map — lattice places, filled by the metric"),
            ("qc", "Array QC — montage, tiles and nanowell states, run record"),
            ("full", "Full montage — raw tiles at full resolution, addresses, anchor"))
_FIG_W, _FIG_H = 8.0, 6.4
_DETAIL_W, _DETAIL_H = 4.2, 5.0
#: The crop strip under the site detail, below its **Pop out** button.
_STRIP_H = 1.7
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
_EXTREMES_TPS_TIP = ("The timepoints the montage shows as columns. Fewer columns give larger crops; the ranking "
                     "timepoint is always shown.")
#: How long the page's canvas must hold one size before the Array view is re-fitted to it, in milliseconds.
_REFIT_MS = 60
#: How long, in ms, the selection must be still before the page reads the wells it adds: long enough to take a few
#: quick clicks on the plate as one change, short enough that a single click reads at once to the eye.
LOAD_DEBOUNCE_MS = 250
_LAYERS_TIP = "Turn the Array view's elements on and off, color the nanowells, or set them all from a preset."
_ZOOM_TIP = ("How far the view is zoomed against Fit. The wheel zooms about the pointer (over VNC from a phone, a "
             "two-finger swipe); − and + zoom about the centre.")
_ANCHOR_TIP = ("On: click the central square to anchor this well at this timepoint. Drag still pans. Offered where "
               "an anchor can change the result: a timepoint addressed or left unaddressed. To walk every timepoint "
               "waiting for an anchor, use Resolve on the QC view.")
_ZOOM_OUT_TIP = "Zoom out, about the centre of the view."
_ZOOM_IN_TIP = "Zoom in, about the centre of the view."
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
    from review.core import inspector_service

    inspector_service.set_detail_hint("Nanowells",
                                      "No nanowell selected. Click one on Distribution, Array or Extremes to see its cells.",
                                      when=nwc.offers_pick)
    st = ctx.state.feature_slice("nanowell")
    reg = ctx.widgets
    plot_area, plot_layout = make_plot_area(parent)
    # The page is one column: the band, the guide, the figure and its footer. The site detail is not part of it:
    # it is the Detail tab of the window's inspector, beside the page at a desk and in the Controls sheet on a phone.
    main = _Page(plot_area, st)
    plot_layout.addWidget(main, 1)
    layout = QVBoxLayout(main)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    band = ControlBand(plot_area)

    view_bar = build_view_bar(ctx, st.view)

    # The Data page: what changes the numbers (``sections_panel``). The inspector's Data tab at the desk, with no row
    # on the band; on a phone, where the Controls sheet's Data tab is the band itself, the band's first row,
    # *Subset & baseline ›*, opens it.
    data_btn, data_panel, data_lay = make_data_page("Subset & baseline", band, ctx=ctx)
    data_btn.setToolTip("The settings that change the numbers: the Subset, the cohort, the baseline, smoothing, the "
                        "statistical test and the wells left out.")
    reg.register("_nw_data_btn", data_btn)
    reg.register("_nw_data_panel", data_panel)
    data_page = SectionedPage(data_panel, data_lay)
    reg.register("_nw_data_page", data_page)

    # The controls written as specs (``controls.SPECS``): rendered into the band and the Data page's sections here,
    # and kept on the page's state by one binder, which ``refresh_controls`` asks to re-read them.
    specs = controls.SPECS
    binder = Binder(controls.NanowellStore(ctx))
    reg.register("_nw_binder", binder)

    def on_band(*ids):
        return render_band(band, [s for s in specs if s.id in ids], binder, registry=reg,
                           group_visible={"where": controls.where_visible})

    def on_rows(section, *ids):
        return render_rows(section, [s for s in specs if s.id in ids], binder, registry=reg)

    on_band("metric", "channel")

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
    start = build_subset_control(ctx, timepoint_text, sec_subset, render_setting(ctx, "subset_choice", "_nw_subset_cb"))
    queue = build_queue_controls(ctx, band)
    # The Plotting tabs' timepoint control (Distribution, Heat Map): the timepoints in time order and named by their
    # hours, labelled above the box rather than inside it. One control for every view that draws one timepoint —
    # the Array view's included, which had a slider of its own.
    where = on_band("well", "timepoint")
    grp_where = where["well"].item.parentWidget()
    reg.register("_nw_where_group", grp_where)
    exclusion = build_exclude_controls(ctx)
    positions_seg, grp_positions = _build_positions_control(ctx, sec_array)

    # Exclude takes the chosen well out of the page: a narrowing like the Subset. A spec (``_section_controls``).
    exclude = on_rows(sec_wells, "exclude")["exclude"]
    reg.register("_nw_exclude_group", exclude.widget.parentWidget())
    # Shown only while a well is excluded.
    exclusion.excluded_group = sec_wells.add_scope("", exclusion.excluded)

    on_rows(sec_baseline, "baseline")
    on_rows(sec_baseline, "baseline_moving")
    rim = on_rows(sec_cohort, "rim_focus", "rim_pct")
    rim["rim_pct"].widget.refused.connect(lambda typed: ctx.notify.set_status(
        rfc.refused_percentage(rim["rim_pct"].widget.range_text(), typed, rim["rim_pct"].widget.value())))
    on_rows(sec_cohort, "cohort")
    on_rows(sec_smoothing, "moving_kind", "moving")
    on_rows(sec_smoothing, "responding")

    # The Nanowell box is one control in one place on every view, so going to one nanowell is found in one place.
    # Nine characters wide and not stretching: its row then sits at the right of its caption, the box and Origin at
    # their own widths, rather than Origin taking whatever the box leaves. Set on the built box, never on a copy of
    # its spec: every control is bound to the page's own spec object (test_nanowell_controls_are_specs).
    goto = on_rows(sec_goto, "goto", "goto_origin")["goto"].widget
    goto.setFixedWidth(goto.fontMetrics().horizontalAdvance("M" * 9))
    goto.setSizePolicy(QSizePolicy.Fixed, goto.sizePolicy().verticalPolicy())
    goto.setClearButtonEnabled(True)
    goto.setMaxLength(32)
    # Clearing the box takes the Identity view back to its whole view, as it always did (typing is never a command).
    goto.textChanged.connect(lambda text: gtc.go_to_nanowell(ctx, "") if not text.strip() else None)
    array_controls = _build_array_controls(ctx, sec_array, positions_seg, grp_positions)
    on_rows(sec_identity, "identity_mode", "identity_colour", "identity_reset", "identity_check")
    build_blink_timer(ctx, band)
    on_rows(sec_stats, "stats_unit", "stats_test", "rare_direction", "rare_flagged")
    on_rows(sec_stats, "rare_strata")
    on_rows(sec_stats, "control")
    on_rows(sec_qc, "qc_wells")
    qc_controls = build_qc_controls(ctx, sec_qc)
    # The Problem popover, *One per well* and *Re-run anchored wells…* are three rows of the QC section: the Problem a
    # list row (its value, ›), One per well a switch, Re-run a button. As one row of three they wrapped on a phone,
    # a page button, a left-hand check box and a command on two ragged lines.
    sec_qc.add_scope("", qc_controls.walk_btn)
    walk = {}
    for spec_id in ("qc_per_well", "qc_rerun", "qc_identity_check"):
        walk.update(render_rows(sec_qc, [s for s in specs if s.id == spec_id], binder, registry=reg))
    # The Problem row has no spec of its own: it is shown with the walk's settings, on the QC view only.
    binder.attach_group(qc_controls.walk_btn, [walk["qc_per_well"]])
    on_band("queue")


    extremes_spin = render_setting(ctx, "extremes_n", "_nw_extremes_spin")
    extremes_cells = render_setting(ctx, "crop_cells", "_nw_extremes_cells_box")
    extremes_image = render_setting(ctx, "image_channel", "_nw_extremes_image_channel_cb")
    extremes_tps = _extremes_timepoints_button(ctx, sec_extremes)
    extremes_numbers = render_setting(ctx, "crop_metrics", "_nw_extremes_metrics_box")
    grp_extremes = sec_extremes.add_scope("Largest & smallest", extremes_spin, extremes_tps.button, extremes_cells,
                                          extremes_numbers, extremes_image)

    on_band("axis")

    on_rows(sec_plot, "dist_show")
    _section_controls.build_smoothing_row(ctx, sec_plot, binder)
    on_rows(sec_plot, "dist_bins")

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
    display_range = render_setting(ctx, "display_range", "_nw_display_range_btn")
    display_range.setObjectName("_nw_display_range_btn")     # the page's "same button again leaves it" check reads it
    sec_pictures.add_scope("", as_display_row(display_range))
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
    detail_layout.addWidget(build_gate_row(ctx, detail))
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
    # The Z bar under the figure: the page's own look through the stack the wells were located on.
    build_z_bar(ctx, band=band, layout=figure_layout, page=main, canvas=card.canvas,
                on_view=lambda view: nwc.set_z_view(ctx, view), channel_of=nwc.page_image_channel)
    figures = wrap_with_empty_state(ctx.window, figure_host, icon="hexagon", reason=nwc.nanowell_empty_reason)
    layout.addWidget(figures, 1)
    # One chip per condition that shapes the figure — Subset, excluded wells, a window, Cell Gating, a Resolve walk —
    # each opening the page that owns it.
    # The Distribution's footer, out of its figure: Details ends the line and opens it as an inspector page.
    details = build_details(ctx, plot_area, pages_holder)
    status = build_status_line(ctx, plot_area, window_page=window_strip, resolve_page=guide.frame,
                               excluded_menu_of=lambda: exclusion.excluded.menu(), details=details)
    layout.addWidget(status.host)
    nw_phone.inset_status_line(status.host)

    gate_page = build_gate_page(ctx, pages_holder)
    show_detail = _detail_tab(ctx, detail, card, gate_page)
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

    # The hand-built controls' signals are blocked while they are filled; the spec-built ones are the binder's, which
    # owns their suppression (``ui.controls.binding``).
    signalling = (view_bar, *start.signalling, *array_controls.signalling,
                  *qc_controls.signalling)
    store = binder.store

    def refresh_controls() -> None:
        nwc._call(ctx, "_nw_details_refresh")            # shown on the Distribution view only
        binder.refresh()
        blocked = [w.blockSignals(True) for w in signalling]
        try:
            view = store.view
            view_bar.setCurrentIndex(view_index(view))
            # Shown on every view that draws values (greyed where these settings leave them unused, saying why);
            # not shown where no value is drawn at all (``controls.NO_VALUE_VIEWS``).
            values = store.draws_values
            start.shown_on(values)
            start.refresh(st)
            _refresh_array_controls(ctx, st, view == "array", array_controls)
            refresh_qc_controls(ctx, st, view == "qc", qc_controls)
            walking = store.walking()
            refresh_queue_controls(ctx, walking, queue)
            refresh_resolve_guide(ctx, view, guide)
            exclusion.refresh(st)
            extremes_tps.refresh()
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
            nwc._call(ctx, "_nw_z_refresh")                  # the bar and its chip: offered with the raw tiles only
        finally:
            for w, b in zip(signalling, blocked):
                w.blockSignals(b)

    reg.register("_nw_show_detail", show_detail)
    reg.register("_nw_show_computing", show_computing)
    reg.register("_nw_page_visible", page_visible)
    reg.register("_nw_refresh_controls", refresh_controls)
    refresh_controls()


from review.features.nanowell._section_controls import CONTROL_CAPTION, VS_CAPTION  # noqa: E402,F401
from review.features.nanowell._layers_controls import colour_spec, layer_spec, preset_spec


def sc_test_is_rare(st) -> bool:
    return stats_compute.test_spec(st.stats_test)["kind"] == "rare"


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


#: The Detail tab's title for the site detail, and its button that clears the nanowell selection.
DETAIL_TITLE = "Selected nanowell"
CLEAR_SELECTION_TEXT = "Clear selection"


class _Page(QWidget):
    """The page's own column. Hidden by the application, the page was left: a nanowell still being read for Scatter's
    link is forgotten. Hidden by the window system (*spontaneous*: the window was minimised), it was not."""

    def __init__(self, parent, st) -> None:
        super().__init__(parent)
        self._st = st

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if not event.spontaneous():
            self._st.site_asked = None
        super().hideEvent(event)


def _detail_tab(ctx, detail: QWidget, card, gate_page: QWidget):
    """``show_detail(on)``: the site detail as the inspector's Detail tab while a nanowell is selected.

    It never opens the inspector: the detail is redrawn on every redraw of the page, and one the user closed must stay
    closed. With no nanowell selected the tab shows the window the Subset holds, when it holds one (*gate_page*,
    ``gate_view``); else it is emptied. Registers ``_nw_open_detail``, which opens the inspector on the detail
    (``controller.settle_ask`` says when), and ``_nw_reveal_gate``, which opens it on the window's page: *Use as subset*
    calls it."""
    from review.core import inspector_service

    def show_gate(reveal: bool) -> bool:
        refresh = ctx.widgets.get_or_none("_nw_gate_refresh")
        if not (callable(refresh) and refresh()):
            return False
        inspector_service.show_detail(ctx, gate_page, GATE_TITLE, anchor=card, reveal=reveal)
        return True

    def show_detail(on: bool) -> None:
        if not on:
            # Forgotten by widget, so another page's Detail tab is not cleared (#1385 review row A3), and so this page,
            # off screen, does not get a dropped pick back.
            if not show_gate(reveal=False):
                inspector_service.forget_detail(ctx, gate_page)
            inspector_service.forget_detail(ctx, detail)
            return
        row_refresh = ctx.widgets.get_or_none("_nw_gate_row_refresh")
        if callable(row_refresh):
            row_refresh()
        inspector_service.show_detail(ctx, detail, DETAIL_TITLE, anchor=card, fill=True, reveal=False)

    def open_detail() -> None:
        if card.isVisible():                             # the pop-out can be clicked with another page on screen
            inspector_service.show_detail(ctx, detail, DETAIL_TITLE, anchor=card, fill=True)

    ctx.widgets.register("_nw_open_detail", open_detail)
    ctx.widgets.register("_nw_reveal_gate", lambda: show_gate(reveal=True))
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
    row.addWidget(render_setting(ctx, "crop_cells", "_nw_strip_cells_box"))
    row.addWidget(render_setting(ctx, "image_channel", "_nw_strip_image_channel_cb"))
    row.addWidget(render_setting(ctx, "go_to_strip", "_nw_strip_go_to_btn"))
    row.addWidget(button)
    return host


def _open_popout(ctx) -> None:
    """Show the pop-out, its Controls panel beside the figure at a desk and a sheet over it on a phone."""
    window = _popout_window(ctx)
    _place_popout_panel(ctx, window, nw_phone.on_phone())
    window.show_raised()


def _place_popout_panel(ctx, window, phone: bool) -> None:
    """The panel beside the figure at a desk, a sheet over it on a phone. Run when the pop-out opens and whenever
    phone layout turns on or off while it exists (open or not), so a window open when the layout changes is placed
    again rather than keeping the other layout's panel. A window first placed at a desk that is then placed on a
    phone closes its panel once, as one built on a phone does; the person's own Controls choice stands after that."""
    window.place_panel(sheet=phone)
    if phone and not getattr(window, "_folded_for_phone", False):
        toggle = ctx.widgets.get_or_none("_nw_popout_controls_btn")
        if toggle is not None:
            toggle.setChecked(False)
    window._folded_for_phone = phone or getattr(window, "_folded_for_phone", False)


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
    # The controls are a panel of the design's inspector rows (``popout_panel_view``): beside the figure at a desk, a
    # sheet over it on a phone, where the figure is what the window is for and the panel starts closed.
    panel = build_popout_panel(ctx, window, timepoint_text)
    layout.addLayout(build_popout_chrome(ctx, window, panel, hidden=nw_phone.on_phone()))
    body = QHBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    card = PlotCard(window, figsize=(_FIG_W, _FIG_H * 0.8), constrained=False, header=False)
    card.setFigureTitle("")
    body.addWidget(card, 1)
    layout.addLayout(body, 1)
    window.set_panel(panel, body)
    window.place_panel(sheet=nw_phone.on_phone())
    # Phone layout turned on or off while the window exists: the panel is placed again (``_place_popout_panel``).
    # The window is reached through a weak reference: the listener is held until the window is gone, and must not be
    # what keeps it.
    import weakref
    ref = weakref.ref(window)

    def follow_phone(on: bool) -> None:
        live = ref()
        if live is not None:
            _place_popout_panel(ctx, live, on)

    nw_phone.follow(window, follow_phone)
    window.resize(1180, 680)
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
        self._panel, self._body = None, None

    def set_panel(self, panel, body) -> None:
        """The Controls panel, and the row (*body*) it stands in beside the figure at a desk."""
        self._panel, self._body = panel, body

    def place_panel(self, *, sheet: bool) -> None:
        """The panel beside the figure (a desk) or over its lower part (*sheet*, a phone)."""
        if self._panel is not None:
            self._panel.place(self._body, sheet=sheet)

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        if self._panel is not None:
            self._panel.fit()                           # a sheet keeps to the window's width and lower part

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


def _icon_button(icon: str, name: str, tip: str, on_click) -> QPushButton:
    """A command drawn as an icon from ``widgets/icons.py`` (the design language's rule for a lone sign), named by *name*
    for a screen reader."""
    from widgets import icons

    button = _button("", tip, on_click)
    button.setIcon(icons.make_icon(icon, 14))
    button.setAccessibleName(name)
    return button


def _layers_button(ctx, parent) -> QToolButton:
    """The Array view's *Layers* row: a page of the inspector, built when the row is pressed and deleted when it leaves,
    with the switchable layers as a list of check rows under *All* / *None* (``ui.controls.build.render_check_list``),
    the nanowells' colouring as a choice of two, and the presets as two-line rows — the name, then what it shows in
    small text beneath, the whole row pressed (``widgets.list_row.make_two_line_row``). Every control on it is a spec
    on the page's binder: the layers, the colouring (one segmented control of two) and the presets."""
    from review.core.inspector_panels import make_spec_panel
    from ui.controls.build import ColumnRows, build_control, render_check_list
    from widgets.list_row import make_two_line_row

    reg = ctx.widgets
    binder = reg.get("_nw_binder")

    def build(page, lay) -> None:
        def put(spec):
            """*spec* as a widget of the page, kept on the page's binder under the name the page has always had."""
            widget, adapter = build_control(spec, page, store=binder.store)
            binder.attach(spec, widget, adapter, home=spec.place.home)
            reg.register(spec.registry, widget)
            return widget

        layers, _bound = render_check_list(page, [layer_spec(key, label, tip) for key, label, tip in _LAYERS], binder,
                                           registry=reg)
        lay.addWidget(layers)
        caption = QLabel("Nanowells", page)
        caption.setProperty("textRole", "help")
        lay.addWidget(caption)
        lay.addWidget(put(colour_spec()))
        caption = QLabel("Show as", page)
        caption.setProperty("textRole", "help")
        lay.addWidget(caption)
        # The presets are rows of a list with no gap between them: each draws the hairline under it.
        presets = ColumnRows(page, lay)
        for key, label in _PRESETS:
            # The preset's name on the first line and what it shows on the second: as one button text the longest was
            # 664 px, wider than a phone's Controls sheet, which then scrolled sideways.
            _name, _sep, said = label.partition(" — ")
            row = put(preset_spec(key, label))
            make_two_line_row(row, said[:1].upper() + said[1:], hairline=False)
            presets.add_row("", row)
        binder.refresh()

    button = make_spec_panel("Layers", parent, build, ctx=ctx, tab="data")
    button.setToolTip(_LAYERS_TIP)
    reg.register("_nw_layers_btn", button)
    return button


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


def _refresh_array_controls(ctx, st, on_view: bool, c: SimpleNamespace) -> None:
    """The Array view's controls in step with its layers; shown only on that view. What the lattice frame cannot
    draw (the image, the tiles, the anchor) is greyed there and says why."""
    layers = st.layers
    lattice = layers.lattice()
    for group in c.groups:
        group.setVisible(on_view)
    if getattr(c, "notes_group", None) is not None:
        c.notes_group.setVisible(st.view in NOTES_VIEWS)
    if not on_view:
        c.grp_anchor.setVisible(False)
        return
    _refresh_array_greying(ctx, st, c, lattice)
    # Hidden, not greyed, during a walk: a plate-wide re-run in the middle of one means nothing, and the walk ends on
    # the QC view, which has it. It is the last control of the last item, so nothing moves.
    can_set = nwc.anchor_controls(ctx)[0]
    canvas = ctx.widgets.get_or_none("_nw_canvas")
    if canvas is not None:
        canvas.setCursor(Qt.CrossCursor if on_view and st.anchor_mode and can_set else Qt.ArrowCursor)


def _refresh_array_greying(ctx, st, c: SimpleNamespace, lattice: bool) -> None:
    """Every Array control greyed where it cannot act, saying why, and on the view whatever the layers say, so turning
    a layer on or off never moves the controls beside it."""
    can_set, can_clear, can_rerun = nwc.anchor_controls(ctx)
    why = nwc.anchor_unavailable_reason(ctx) if not can_set else None
    c.grp_anchor.setVisible(True)
    _grey(c.anchor_btn, _ANCHOR_TIP, why)
    c.anchor_btn.setChecked(st.anchor_mode and can_set)


def _build_positions_control(ctx, band):
    """The Array view's *Positions* (Measured | Lattice): which nanowell positions the view draws — a central
    selection, so it sits on the band's first row beside the well and timepoint. Returns the control and its item."""
    positions_seg = render_setting(ctx, "array_positions", "_nw_positions_seg")
    return positions_seg, band.add_scope("Positions", positions_seg)


def _build_array_controls(ctx, band, positions_seg, grp_positions) -> SimpleNamespace:
    """The Array view's controls. Among the band's viewing controls: Image and Layers — how the picture is drawn — then
    Set anchor / Clear anchor / *Re-run wells…*. *Positions* (``positions_seg`` in ``grp_positions``, built by
    :func:`_build_positions_control`) is on the first row with the well and timepoint, and is shown and hidden with
    the rest of the view's controls. Under the figure, beside its navigation buttons
    (:func:`mount_array_canvas_tools`), the zoom and *Overlays* — viewing actions on the picture rather than settings
    of it."""
    reg = ctx.widgets

    image_cb = render_setting(ctx, "array_image", "_nw_image_cb")
    image_channel_cb = render_setting(ctx, "array_image_channel", "_nw_array_image_channel_cb")
    grp_image = band.add_scope("Image", image_cb, image_channel_cb)

    layers_btn = _layers_button(ctx, band)
    # Two settings of the figure, each acting at once: switches named for what is true when on (ARCHITECTURE.md §8, *Choosing a control*).
    overlays_btn = render_setting(ctx, "array_overlays", "_nw_overlays_btn")
    # The footer's Notes, also a button: the Layers menu's entry alone was hard to find (UX review N6). Like
    # Overlays it shows or hides what is on the figure, so it sits beside Overlays under the figure.
    notes_btn = render_setting(ctx, "array_notes", "_nw_notes_btn")
    grp_layers = band.add_scope("", layers_btn)

    out_btn = _icon_button("minus", "Zoom out", _ZOOM_OUT_TIP, lambda: nwc.array_zoom(ctx, 1 / nwc.BUTTON_STEP))
    zoom_lbl = QLabel("")
    zoom_lbl.setToolTip(_ZOOM_TIP)
    in_btn = _icon_button("plus", "Zoom in", _ZOOM_IN_TIP, lambda: nwc.array_zoom(ctx, nwc.BUTTON_STEP))
    fit_btn = touch_glyph.mark(_button("Fit", "Show the whole well (everything drawn).", lambda: nwc.array_fit(ctx)))
    one_btn = render_setting(ctx, "array_one", "_nw_one_btn")
    reg.register("_nw_zoom_out_btn", out_btn)
    reg.register("_nw_zoom_in_btn", in_btn)
    reg.register("_nw_zoom_lbl", zoom_lbl)
    reg.register("_nw_fit_btn", fit_btn)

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
    clear_anchor_btn = render_setting(ctx, "array_clear_anchor", "_nw_clear_anchor_btn")
    rerun_btn = render_setting(ctx, "array_rerun", "_nw_rerun_btn")
    reg.register("_nw_anchor_btn", anchor_btn)
    grp_anchor = band.add_scope("", anchor_btn, clear_anchor_btn, rerun_btn)

    return SimpleNamespace(
        image_cb=image_cb, positions_seg=positions_seg,
        groups=[grp_positions, grp_image, grp_layers], grp_anchor=grp_anchor, one_btn=one_btn,
        image_channel_cb=image_channel_cb, canvas_tools=(out_btn, zoom_lbl, in_btn, fit_btn,
                                                                              one_btn),
        anchor_btn=anchor_btn, clear_anchor_btn=clear_anchor_btn, rerun_btn=rerun_btn, overlays_btn=overlays_btn,
        notes_btn=notes_btn,
        signalling=(anchor_btn,))
