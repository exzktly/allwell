"""Review-image (Segmentation tab) view builder (Qt port).

The Movie Montage tab this module used to also build was folded into the
Image Table tab; its orphaned ``build_right_panel`` builder (and the montage
top-hat-subtraction controls it hosted) has been removed.
"""

from __future__ import annotations

from widgets.range_page import RangePage

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QScrollArea,
    QToolTip, QVBoxLayout, QWidget,
)

from review.core.inspector_panels import as_display_row, make_popover_button, make_spec_panel
from review.core.inspector_panels import refresh as _refresh_panel_button
import weakref

import shiboken6
from review.core.z_bar_view import SHOW_OPTIONS, ZBar
from review.core.ui_helpers import (
    add_menu_action, btn_secondary,
    make_action_menu_button,
)
from widgets.control_band import ControlBand
from review.features.preview.crop_scope_view import (
    build_crop_scope_control,
)
from review.features.preview.delete_scope_view import (
    build_delete_scope_control,
)
from review.features.crop.controller import (
    clear_crop_region, reset_crop_and_overrides, toggle_crop_edit_mode,
)
from review.features.preview import controls
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, adopt, render_rows
from widgets.color_mark import ColorButton
from widgets.stepper import Stepper
from widgets.labeled_combo import unlabelled
from widgets import form_registry, touch_glyph
from widgets.status_chip import StatusChip
from functools import partial
from core.safe import swallowed
from review.core.lazy import lazy as _lazy
from ui import theme
from ui import buttons

# Height of the colour swatch chip beside a control (its width is the
# shared theme.Metrics.swatch_w).
_SWATCH_H = 18
# This panel builds the Image Browser review-image canvas, so it is only ever
# imported by image_browser/controller; bind its review_image delegates lazily
# so importing this module never imports image_browser (keeps it deletable).
_RI_CTRL = "review.features.image_browser.review_image.controller"
_RI_RENDER = "review.features.image_browser.review_image.renderer"
on_review_image_channel_selected = _lazy(_RI_CTRL, "on_review_image_channel_selected")
on_review_image_move = _lazy(_RI_CTRL, "on_review_image_move")
on_review_image_press = _lazy(_RI_CTRL, "on_review_image_press")
on_review_image_release = _lazy(_RI_CTRL, "on_review_image_release")
pick_review_image_color = _lazy(_RI_CTRL, "pick_review_image_color")
refresh_review_image_ctx = _lazy(_RI_RENDER, "refresh_review_image_ctx")
render_review_image_display = _lazy(_RI_RENDER, "render_review_image_display")
apply_look_only = _lazy(_RI_RENDER, "apply_look_only")
on_z_view_changed = _lazy(_RI_RENDER, "on_z_view_changed")
sync_phone_show = _lazy(_RI_RENDER, "sync_phone_show")
place_z_chip = _lazy(_RI_RENDER, "place_z_chip")
# ctx-native review-image callbacks the builder wires to Qt signals (A8 teardown:
# the whole callback web is ctx now, so the builder names no god-object).
apply_review_image_cursor = _lazy(_RI_RENDER, "apply_review_image_cursor")
review_image_auto_lut = _lazy(_RI_RENDER, "review_image_auto_lut")
#: Read by the renderer too (``renderer.NONE_TO_PICK``), which this module does not import.
_NONE_TO_PICK = "none"
review_image_zoom_fit = _lazy(_RI_RENDER, "review_image_zoom_fit")
review_image_zoom_step = _lazy(_RI_RENDER, "review_image_zoom_step")
toggle_selected_review_cell = _lazy(_RI_RENDER, "toggle_selected_review_cell")
set_on_cutoff = _lazy("review.core.channel_state_controller", "set_on_cutoff")


def build_review_image_panel(ctx, parent: QWidget) -> None:
    # A8 teardown: fully ctx-native builder. Widgets that the render pipeline
    # reads back go through ``ctx.widgets`` (which stamps ``app._<name>`` so
    # app-native readers are unaffected); the live scratch handles the callbacks
    # need (buttons, canvas, label, swatch dict) go through
    # ``ctx.runtime.review_image`` (1:1 with the legacy ``app._review_image_*``
    # stamps). No god-object is named here.
    reg = ctx.widgets
    rt = ctx.runtime.review_image
    layout = parent.layout()
    if layout is None:
        layout = QVBoxLayout(parent)
        parent.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)

    inner = QWidget(parent)
    il = QVBoxLayout(inner)
    il.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(inner, 1)

    ctrl = ControlBand(inner)
    ctrl.add_scope("", reg.register("_review_image_well_lbl",
                                    QLabel("No well selected")))

    chan_cb = reg.register("_review_image_chan_cb", QComboBox())
    chan_cb.addItems(["GFP"])
    chan_cb.currentIndexChanged.connect(
        lambda _i: on_review_image_channel_selected(ctx, None)
    )
    ctrl.add_scope("Channel", chan_cb)
    # ``_review_image_chan_var`` is a legacy alias of the same combo; register it
    # under both names so ctx.widgets resolves either.
    reg.register("_review_image_chan_var", chan_cb)

    fov_menu = reg.register("_review_image_fov_menu", unlabelled("FOV"))
    fov_menu.setPlaceholderText(_NONE_TO_PICK)              # empty until the renderer offers values (#1385 review row F11c)
    fov_menu.setEnabled(False)
    fov_menu.currentIndexChanged.connect(
        lambda _i: refresh_review_image_ctx(ctx)
    )
    ctrl.add_scope("FOV", fov_menu)

    tp_menu = reg.register("_review_image_tp_menu", unlabelled("Timepoint"))
    tp_menu.setPlaceholderText(_NONE_TO_PICK)              # empty until the renderer offers values (#1385 review row F11c)
    tp_menu.setEnabled(False)
    tp_menu.currentIndexChanged.connect(
        lambda _i: refresh_review_image_ctx(ctx)
    )
    ctrl.add_scope("Timepoint", tp_menu)
    rt.tp_var = tp_menu
    rt.tp_cb = tp_menu  # alias for review_image_controller

    # ── Zoom — inline on the control row ────────────────────────────────
    # Zoom is a constant-use control while reviewing segmentation, so it sits on
    # the strip itself rather than inside a popover. The readout shows the
    # current factor relative to fit-to-window (100% = Fit) and tracks every
    # zoom path — buttons, scroll wheel, and the jump-to-nucleus zoom the
    # Review-CSV double-click performs — because the renderer refreshes it on
    # each display pass. The four go in as ONE scope group, so a wrap can never
    # split the readout from the buttons that drive it. No "Zoom:" caption —
    # the readout reads "100%", which says what the buttons either side do.
    zoom_out_btn = buttons.icon_button("minus", "Zoom out", ctrl, kind=buttons.DEFAULT,
                                      on_click=lambda: review_image_zoom_step(ctx, -1))
    zoom_out_btn.setToolTip("Zoom out (scroll wheel works on the image too)")
    zoom_lbl = reg.register("_review_image_zoom_lbl", QLabel("100%"))
    zoom_lbl.setProperty("textRole", "help")
    zoom_lbl.setToolTip("Current zoom, relative to fit-to-window (100% = Fit)")
    zoom_in_btn = buttons.icon_button("plus", "Zoom in", ctrl, kind=buttons.DEFAULT,
                                     on_click=lambda: review_image_zoom_step(ctx, +1))
    zoom_in_btn.setToolTip("Zoom in (scroll wheel works on the image too)")
    zoom_fit_btn = touch_glyph.mark(btn_secondary(ctrl, "Fit", lambda: review_image_zoom_fit(ctx)))
    zoom_fit_btn.setToolTip("Fit the whole image in the view (100%) and recentre")
    # The zoom and the editing tools below are a tool row under the image, not band items: the band keeps what is
    # shown on one row (the user's decision, #1375). Still on screen and grouped, never in a popover.
    # One line at any width (``widgets.overflow_row``): the zoom stays, and the tools that do not fit on a phone are a
    # ⋯ menu at the row's end (Edit ▾ a submenu of it). Not a control row: what the page shows stays in the band.
    from widgets.flow_layout import flow_group
    from widgets.overflow_row import OverflowRow

    tools_row = OverflowRow()
    tools_row.setContentsMargins(theme.Metrics.page_inset, theme.Spacing.xs, theme.Metrics.page_inset, 0)
    tools_row.add(flow_group(tools_row, zoom_out_btn, zoom_lbl, zoom_in_btn, zoom_fit_btn), keep=True)
    reg.register("_review_image_tools_row", tools_row)

    # A tool: pressed in while the next click or drag deletes (``ui.buttons.mode_tool``). Not the destructive kind:
    # pressing it destroys nothing — it enters a mode, every cell it drops comes back with Reset, and the destructive
    # red is for a command that destroys when pressed (design tracker P16, declined).
    delete_btn = buttons.mode_tool("Delete cell", ctrl)
    rt.delete_btn = delete_btn
    reg.register("_review_image_delete_btn", delete_btn)
    delete_btn.setToolTip(
        "Enter drag-delete mode.\n"
        "• Click a cell to mark it Included=0.\n"
        "• Drag a rectangle to bulk-delete all cells inside.\n"
        "By default the delete lands on the displayed frame only; the "
        "Delete scope control widens it to more wells / FOVs / timepoints."
    )
    delete_btn.clicked.connect(
        lambda _=False: toggle_selected_review_cell(ctx)
    )
    tools_row.add(delete_btn)

    # Which frames the next drag-delete reaches. Sits next to the button it
    # modifies, and carries the armed scope in its own label.
    # The two leave the row for ⋯ together (``with_item``): a tool on the row with its scope in the menu acts on
    # frames nobody can see.
    tools_row.add(build_delete_scope_control(ctx, tools_row), with_item=delete_btn)

    # Crop cells: drag a rectangle to keep only cells whose centroid is inside.
    # Every FOV/timepoint/channel/well by default; the Crop scope control beside
    # it narrows that to chosen wells / FOVs / timepoints. Clear crop removes
    # just the box; Reset restores every cell (incl. manual deletes) and removes
    # the crop.
    #
    # Named for what it does to the *data*. The Image Table has a "Crop view"
    # that sounds the same and is not: that one crops the pixels shown, this one
    # excludes cells from every downstream number.
    crop_btn = buttons.mode_tool("Crop cells", ctrl)
    rt.crop_btn = crop_btn
    reg.register("_review_image_crop_btn", crop_btn)
    crop_btn.setToolTip(
        "Enter crop mode, then drag a rectangle.\n"
        "• Cells whose centroid is inside are kept; cells outside are excluded "
        "from every plot, statistic and export.\n"
        "• Applies to all FOVs / timepoints / channels / wells, unless the Crop "
        "scope control narrows it.\n"
        "Note: the box is drawn in the current FOV's pixel space and applied to "
        "every frame in scope."
    )
    crop_btn.clicked.connect(
        lambda _=False: toggle_crop_edit_mode(ctx)
    )
    tools_row.add(crop_btn)

    # Which frames the crop filters. Same control as the Delete scope above, and
    # for the same reason it sits next to the button it modifies and carries the
    # armed scope in its own label — an off-screen scope silently deciding which
    # cells count is exactly what this readout exists to prevent.
    tools_row.add(build_crop_scope_control(ctx, tools_row), with_item=crop_btn)

    # ── Edit ▾ menu — the one-shot crop / reset actions ─────────────────
    edit_btn, edit_menu = make_action_menu_button(
        "Edit ▾", ctrl, tooltip="Crop and reset actions")
    add_menu_action(edit_menu, "Clear crop", lambda: clear_crop_region(ctx))
    # Same scope, same words as the Curation entry in the title bar's Reset
    # analysis checklist — one action a user can find from either place.
    add_menu_action(edit_menu, "Reset crop + curation",
                    lambda: reset_crop_and_overrides(ctx))
    reg.register("_review_image_edit_btn", edit_btn)
    tools_row.add(edit_btn)

    # ── Display — how the image is drawn: overlays, brightness, colours ──
    # The Stage and the three overlay switches are specs (``controls.SPECS``) kept on ``ReviewImageState`` by one
    # binder; the rest of the page is hand-built (see ``controls``).
    store = controls.ReviewImageStore(ctx)
    binder = reg.register("_review_image_binder", Binder(store))

    def placed(home):
        return [spec for spec in controls.SPECS if spec.place.home == home]

    view_btn, view_panel, view_lay = make_popover_button("Display", ctrl, ctx=ctx, root=True)
    view_btn.setToolTip("Overlay toggles, brightness and overlay colors")

    # Image-stage selector: Raw / Flat-field (recomputed) / Corrected (final). It chooses *which* image is shown
    # — like the Channel, FOV and Timepoint beside it — not how it is drawn, so it is a row of the Data tab
    # (``Stage: Corrected ›``) rather than a row of Display. Lets the user validate each correction stage in
    # isolation. Defaults to Corrected (the saved final image).
    # The page holds only the stage spec, so it is built for the inspector each time it opens and deleted when it
    # leaves (``inspector_panels.make_spec_panel``); the binder keeps it on ``review_image.image_source``.
    def build_stage(panel, lay):
        render_rows(ColumnRows(panel, lay), placed("data"), binder)
        binder.refresh()

    stage_btn = make_spec_panel("Stage", ctrl, build_stage, ctx=ctx, tab="data", summary=store.stage_summary)
    stage_btn.setToolTip("Which stage of the image is shown: raw, flat-field only, or the corrected final image")
    reg.register("_review_image_stage_btn", stage_btn)
    binder.after_refresh(lambda: _refresh_panel_button(stage_btn))

    # Zoom lives in the tool row under the image, not here — it is used far too
    # often to sit two clicks deep inside a popover.
    render_rows(ColumnRows(view_panel, view_lay), placed("appearance"), binder)
    # The renderer's own refreshers (and tests that drive them) reach these through the runtime record.
    rt.outline_btn = binder.widget("outline")
    rt.binary_btn = binder.widget("binary")
    rt.layers_btn = binder.widget("layers")
    ctrl.add_action(stage_btn)
    ctrl.add_action(view_btn)
    il.addWidget(ctrl)

    # The QC debris-gate controls now live on the Home → Cell
    # Gating tab (a fundamental inclusion layer alongside FluorGating / scatter
    # gates). This overlay still *renders* the QC verdict — excluded cells show
    # here. The per-channel ON cutoff IS editable here again, via the inline
    # quick-edit on the control row above — ThreshFracOn for an intensity
    # Property, ThreshCountOn for a spot count.
    status = reg.register("_review_image_status", QLabel("", inner))
    status.setProperty("textRole", "help")
    # Wrapped: one line of it ("Showing channel GFP with included cell boundaries.") is 543 px in phone layout's type,
    # and unwrapped it held the page wider than the 540 px the Duo upright leaves beside its Controls.
    status.setWordWrap(True)
    # The band above pads its row by the page inset; the status line under it starts where the band's text does.
    status.setContentsMargins(theme.Metrics.page_inset, 0, theme.Metrics.page_inset, 0)
    il.addWidget(status)

    # ── LUT ▾ popover — display brightness (min/max) ────────────────────
    def build_lut(panel, lay) -> None:
        # The one range component (``widgets.range_page``), adopted on the page's binder over the channel's saved range
        # (``controls.LUT``): Auto fits the range to the image on screen, as Auto LUT did, and a bound left open falls
        # back to the data's own, as it always did. Its fields keep the registered names; its caption names the channel.
        range_page = RangePage(panel, auto_tip="Fit the range to the image on screen.", partial=True)
        range_page.setObjectName("ReviewImageRange")
        range_page.setCaption(f"{ctx.state.channel.active_image_channel.upper()} channel")
        reg.register("_review_lut_chan_lbl", range_page.caption)
        reg.register("_review_lmin_entry", range_page.low_edit)
        reg.register("_review_lmax_entry", range_page.high_edit)
        # What Reset returns to: the range on screen as the page opens, and again once a channel switch has settled.
        range_page.setRange(*store.read("review_image.lut"))
        reg.register("_review_lut_page", range_page)
        range_page.setExtent(*_image_extent(ctx))          # the slider spans the image on screen (design tracker P3)
        seen["chan"], seen["settling"] = ctx.state.channel.active_image_channel, False
        lay.addWidget(range_page)
        adopt(controls.LUT, range_page, binder)
        binder.refresh()

    seen: dict = {"chan": None, "settling": False}

    def say_channel() -> None:
        """The page's caption follows the channel on screen while the page is open, and so does what Reset returns to.

        A channel switch re-seeds Reset's target with the new channel's range, which a channel never drawn has only once
        the draw has resolved it (the data's own); until then the page waits and keeps the old target rather than
        take Auto for the range on screen."""
        caption = reg.get_or_none("_review_lut_chan_lbl")
        if caption is not None and shiboken6.isValid(caption):
            caption.setText(f"{ctx.state.channel.active_image_channel.upper()} channel")
        page = reg.get_or_none("_review_lut_page")
        if page is None or not shiboken6.isValid(page):
            return
        page.setExtent(*_image_extent(ctx))
        if seen["chan"] != ctx.state.channel.active_image_channel:
            seen["chan"], seen["settling"] = ctx.state.channel.active_image_channel, True
        if seen["settling"]:
            now = store.read("review_image.lut")
            if now != (None, None):
                page.setRange(*now)
                seen["settling"] = False

    binder.after_refresh(say_channel)
    lut_btn = make_spec_panel("Brightness", ctrl, build_lut, ctx=ctx, tab="appearance")
    lut_btn.setToolTip("Display brightness (min/max) for the active channel")
    reg.register("_review_lut_btn", lut_btn)

    view_lay.addWidget(as_display_row(lut_btn))      # a row of the Appearance tab

    # ON-cutoff quick-edit — inline on the control row (its original home), not
    # tucked inside the LUT ▾ popover. Edits the active channel's cutoff for the
    # selected Property — the same value the Cell Gating tab and the Plotting
    # quick-edit own — and re-renders, so the Binary (> ON threshold) overlay
    # updates live without leaving the tab. The caption follows the target, so a
    # spot-count Property reads "ON spots".
    thr_row = QWidget()
    thr_lay = QHBoxLayout(thr_row)
    thr_lay.setContentsMargins(0, 0, 0, 0)
    thr_lay.setSpacing(theme.Spacing.xs)
    # Registered because the caption follows the cutoff the selected Property
    # uses — ``refresh_thresh_frac_quick_edit`` rewrites it alongside the value.
    _thr_lbl = reg.register("_review_thresh_frac_lbl", QLabel("ON threshold", thr_row))
    _thr_lbl.setProperty("textRole", "help")   # the band's own captions read this way
    thr_lay.addWidget(_thr_lbl)
    thresh_stepper = reg.register(
        "_review_thresh_frac_stepper",
        Stepper(thr_row, value=50.0, minimum=0.0, maximum=1e9, single_step=1.0, decimals=1))
    thresh_stepper.setFixedWidth(theme.Metrics.stepper_w)
    thresh_stepper.setFocusPolicy(Qt.ClickFocus)
    _rt_edit = getattr(thresh_stepper, "_edit", None)
    if _rt_edit is not None:
        _rt_edit.setFocusPolicy(Qt.ClickFocus)
    thresh_stepper.setToolTip(
        "ON/OFF intensity threshold for the active channel — drives the Binary "
        "(> ON threshold) overlay. Same value as the Cell Gating tab's "
        "ThreshFracOn and the plot tabs' Threshold quick-edit."
    )
    thresh_stepper.valueChanged.connect(
        lambda v: (set_on_cutoff(ctx, v), refresh_review_image_ctx(ctx))
    )
    thr_lay.addWidget(thresh_stepper)
    ctrl.add_scope("", thr_row)

    # ── Colors ▾ popover — per-element display colours + reset ──────────
    def build_colors(panel, lay) -> None:
        # A swatch for each overlay colour, adopted over the state the drawing reads (``controls.COLORS``): a press opens
        # the colour page and what is picked is written through the binder; Reset colors is a spec.
        swatches: dict = {}
        rt.color_swatches = swatches                  # the anchors the colour page opens from (``pick_review_image_color``)
        for spec in controls.COLORS:
            row = QWidget(panel)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(theme.Spacing.xs)
            rl.addWidget(QLabel(spec.label, row))
            sw = ColorButton("", row)                  # painted in the colour it sets (``widgets.color_mark``)
            sw.setFixedSize(theme.Metrics.swatch_w, _SWATCH_H)
            sw.setToolTip(spec.tooltip)
            key = spec.bind.split(".", 1)[1].removesuffix("_color")
            sw.clicked.connect(lambda _=False, k=key: pick_review_image_color(ctx, k))
            rl.addWidget(sw)
            lay.addWidget(row)
            swatches[key] = sw
            adopt(spec, sw, binder)
        render_rows(ColumnRows(panel, lay), [controls.RESET_COLORS], binder)
        binder.refresh()

    colors_btn = make_spec_panel("Colors", ctrl, build_colors, ctx=ctx, tab="appearance")
    colors_btn.setToolTip("Boundary / Selected / Tint colors and reset")
    reg.register("_review_colors_btn", colors_btn)
    view_lay.addWidget(as_display_row(colors_btn))   # a row of the Appearance tab
    # The row ends in the tab group Data · Appearance · Detail · Share on every page; this page has no
    # figure to style or to save, so those two are disabled buttons, not gaps.
    from review.core.band_fixed_actions import finish_band
    finish_band(ctrl)

    canvas = QScrollArea(inner)
    rt.canvas = canvas
    canvas.setWidgetResizable(False)
    canvas.setAlignment(Qt.AlignCenter)
    canvas.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    canvas.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    label = QLabel(canvas)
    rt.label = label
    label.setAlignment(Qt.AlignCenter)
    label.setMouseTracking(True)
    label.setFocusPolicy(Qt.ClickFocus)                  # a click on the image puts the Z bar's keys (, and .) in this page
    canvas.setWidget(label)
    il.addWidget(canvas, 1)

    # The Z bar: its own row directly under the image, above the tool row (the tool row is an OverflowRow, which would move a
    # stretching slider into its ⋯ menu). Hidden until a refresh finds the dataset holds stacks, so a dataset of 2-D images
    # looks as it always did. What the image shows against what the run measured is the chip over its top-left corner.
    z_bar = reg.register("_review_image_z_bar", ZBar(ctx, inner))
    z_bar.setContentsMargins(theme.Metrics.page_inset, theme.Spacing.xs, theme.Metrics.page_inset, 0)
    z_bar.hide()
    z_bar.install_keys(inner)
    il.addWidget(z_bar)
    il.addWidget(tools_row)
    z_chip = reg.register("_review_image_z_chip", StatusChip("", canvas.viewport()))
    z_chip.setAttribute(Qt.WA_TransparentForMouseEvents)
    z_chip.hide()
    _add_phone_show(ctx, ctrl, z_bar)

    # What follows the shared Z view: Stage (forced to Raw while it is a plane or a projection), the chip, the tools and the
    # ON-threshold stepper, and the image itself, through the renderer. The listener holds the page's label weakly.
    apply_look_only(ctx)
    _label_ref = weakref.ref(label)

    def _z_view_changed(view) -> None:
        page_label = _label_ref()
        if page_label is not None and shiboken6.isValid(page_label):
            on_z_view_changed(ctx, view)

    ctx.state.image_view.add_z_view_listener(_z_view_changed)

    # Re-fit the image whenever the scroll area is (re)sized. The lazy first
    # build draws before Qt has laid out the canvas, so the initial
    # render_review_image_display sees a 0×0 viewport and scales the image
    # tiny; the first real layout fires resizeEvent with the correct size and
    # re-fits it (and keeps it fitted on window/splitter resizes). Mirrors the
    # Image Table / Playground canvases. No recursion: the render resizes the
    # inner label, not this scroll area.
    _orig_canvas_resize = canvas.resizeEvent

    def _on_review_image_canvas_resize(ev) -> None:
        _orig_canvas_resize(ev)
        render_review_image_display(ctx)
        place_z_chip(z_chip)

    canvas.resizeEvent = _on_review_image_canvas_resize

    # Install wheel + mouse hooks for zoom / drag
    def _wheel(event):
        if z_bar.scrub_from_wheel(event):                    # Shift + wheel steps a plane; the plain wheel zooms
            return
        delta = event.angleDelta().y()
        if delta > 0:
            review_image_zoom_step(ctx, +1)
        elif delta < 0:
            review_image_zoom_step(ctx, -1)
    label.wheelEvent = _wheel
    label.mousePressEvent = partial(on_review_image_press, ctx)
    label.mouseMoveEvent = partial(on_review_image_move, ctx)
    label.mouseReleaseEvent = partial(on_review_image_release, ctx)

    def _leave(_ev):
        try:
            QToolTip.hideText()
        except Exception:
            swallowed()  # was: pass (silent except)
    label.leaveEvent = _leave

    # Default cursor reflects the initial Include-edit-mode state
    # (ForbiddenCursor when remove-cell mode is active).
    apply_review_image_cursor(ctx)
    binder.refresh()

def _add_phone_show(ctx, band, z_bar) -> None:
    """The Show choice in this page's Controls sheet, for a phone, where the Z bar has no room for it (§6.7).

    The band has no item that is shown on a phone only, so the choice is a scope control whose form is declared here: hidden
    at the desk, where the bar holds Show, and shown when the shell asks for the phone's form. It drives the bar's own Show
    (so every rule of the bar applies once, to one control) and follows the shared view, whoever changed it."""
    from widgets.labeled_combo import unlabelled

    box = unlabelled("Show")
    for text, _kind in SHOW_OPTIONS:
        box.addItem(text)
    item = band.add_scope("Show", box)
    item.hide()
    kinds = [kind for _text, kind in SHOW_OPTIONS]
    bar_ref, item_ref, box_ref = weakref.ref(z_bar), weakref.ref(item), weakref.ref(box)

    def chosen(index: int) -> None:
        bar = bar_ref()
        if bar is not None and shiboken6.isValid(bar):
            bar.show_combo.setCurrentIndex(index)

    box.currentIndexChanged.connect(chosen)

    def follow(view) -> None:
        shown = box_ref()
        index = kinds.index(view.kind)
        if shown is not None and shiboken6.isValid(shown) and shown.currentIndex() != index:
            blocked = shown.blockSignals(True)
            shown.setCurrentIndex(index)
            shown.blockSignals(blocked)

    def apply(phone: bool) -> None:
        shown = item_ref()
        if shown is not None and shiboken6.isValid(shown):
            shown.setProperty("phoneForm", bool(phone))
            sync_phone_show(ctx)                  # shown only on a phone and only for a dataset that holds stacks

    ctx.widgets.register("_review_image_phone_show", item)
    form_registry.register(item, apply)
    follow(ctx.state.image_view.z_view)
    ctx.state.image_view.add_z_view_listener(follow)


# ``refresh_fov_btn_state`` moved to ``review.core.plot_toggles`` (A8
# enabler E3) alongside the SEM/FOV toggles it pairs with, so any feature can
# refresh the shared per-FOV button bank through ctx with a core import.


def _image_extent(ctx) -> tuple[float | None, float | None]:
    """The least and greatest finite value of the image on screen, or ``(None, None)`` before one is drawn: what the
    Brightness page's slider spans."""
    import numpy as np

    arr = getattr(ctx.state.review_image, "last_fluor_arr", None)
    if arr is None:
        return None, None
    values = np.asarray(arr, dtype="float64")
    values = values[np.isfinite(values)]
    return (float(values.min()), float(values.max())) if values.size else (None, None)
