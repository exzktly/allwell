"""Image Table tab — centre-pane scaffold (Qt port).

The drag-and-drop builder shelf (``builder_view.build_shelf``) is the authoring
surface: drag a root (Well/Timepoint/FOV) onto Rows/Columns, nest channels under
it with per-channel ⚙ render options, and the table renders. This module just
frames the shelf, the action strip, and the rendered grid:

- Builder shelf (root + nested channels)
- Action strip: Generate · Table▾ · Crop▾ · ON-threshold · Share▾ · zoom
  · Cell › · Appearance (the inspector's Appearance tab)
- Rendered image-table area (built by the controller's Generate)

Per-cell tweaks are the **Cell** page of the inspector (``grid_ops``; a
right-click on a rendered cell opens it on that cell); table sizing/nesting is owned by
the shelf. The render model (``ctx.runtime.image_table.cells``) is headless plain
data — no per-cell selector grid, per-row LUT table, or held-value combos here.
"""

from __future__ import annotations


import shiboken6
from PySide6.QtWidgets import (
    QAbstractSpinBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMenu, QProgressBar, QScrollArea, QToolButton, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt, QTimer

from review.data.crop_tool import CropTool
from review.core.ui_helpers import btn_primary
from widgets import form_registry
from widgets.separator import build_hline_separator
from widgets.page_body import build_bandless_body
from widgets.stepper import Stepper
from review.features.image_browser.image_table.controller import (
    image_table_copy_png,
    image_table_copy_svg,
    image_table_export,
    image_table_export_pptx,
    image_table_generate,
    image_table_refresh_empty_state,
    image_table_repopulate_dropdowns,
    image_table_rebuild_grid,
    image_table_save_to_gallery,
    image_table_set_thresh_frac,
    image_table_set_zoom,
)
from review.features.image_browser.image_table._movie import image_table_export_movie
from review.features.image_browser.image_table._output_controls import (
    GENERATE_LABEL,
    build_output_row,
    is_movie,
)
from review.features.image_browser.image_table._phone_fit import install_refit
from review.features.image_browser.image_table.build_layout import (
    image_table_clear_render,
    image_table_reset_layout,
    image_table_reset_on_dataset_load,
)
from review.features.image_browser.image_table.builder_view import (
    build_shelf, builder_mark_inclusion_stale, builder_notify_rendered,
    builder_flush_pending, builder_refresh, builder_set_stacked, builder_transpose,
)
from review.features.image_browser.image_table import controls
from ui.controls.binding import Binder
from ui.controls.build import render_rows
from review.features.image_browser.image_table._cell_controls import build_cell_row
from ui import metrics, theme
from widgets.owned_action import owned_action
from ui import buttons

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_EMPTY_STATE_MIN_H = 180
#: The channel pop-up's width, in characters: enough for a channel's name, shrinking on a phone.
_THRESH_CHAN_CB_MIN_CHARS = 6
_STYLE_CAPTION_W = 104
#: The Crop view menu's first command, as it reads with the crop tool off and on.
CROP_START_TEXT = "Start cropping (drag on an image)"
CROP_STOP_TEXT = "Stop cropping"
_ZOOM_IN_W = 32
#: The widest the zoom readout reads (``image_table_set_zoom`` clamps the zoom to 400 %).
_ZOOM_LBL_WIDEST = "400%"
_ZOOM_OUT_W = 32


#: The page body, registered: the inspector anchors the shelf's filter pages on it.
PAGE_KEY = "_image_table_page"


def _menu_button(parent, text, *, tooltip="") -> QToolButton:
    """A QToolButton that opens a QMenu on any click — styled to read like
    btn_secondary. The caller populates ``btn.menu()``."""
    btn = buttons.tool_button(parent)
    btn.setText(text)
    btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
    menu = QMenu(btn)
    btn.setMenu(menu)
    btn.setPopupMode(QToolButton.InstantPopup)
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setProperty("variant", "default")
    btn.setProperty("hasMenu", True)  # reserve caret space (see theme.qss)
    return btn


class _TableControls(QWidget):
    """The builder shelf and the action strip, as one lendable block.

    The block declares itself as ``controls`` (``widgets.form_registry``), so
    phone layout (``ui.phone_shell``) finds it and lends it to its Controls sheet, calling
    :meth:`setStacked` on the way in and out. Stacked, the action strip —
    Generate, zoom, the ON threshold — comes first, since it is what a phone
    reaches for, and the builder lays out in one column
    (``builder_view.builder_set_stacked``).
    """

    def __init__(self, ctx, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ImageTableControls")
        form_registry.declare(self, "controls")
        self._ctx = ctx
        self._actions: QWidget | None = None
        self._stacked = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        # The page's own spacing, so the three rows sit as they did in it.
        lay.setSpacing(theme.Spacing.xs)

    def set_actions(self, actions: QWidget) -> None:
        self._actions = actions
        self.layout().addWidget(actions)

    def isStacked(self) -> bool:
        return self._stacked

    def setStacked(self, stacked: bool) -> None:
        self._stacked = bool(stacked)
        lay = self.layout()
        if self._actions is not None:
            lay.removeWidget(self._actions)
            lay.insertWidget(0 if self._stacked else lay.count(), self._actions)
        builder_set_stacked(self._ctx, self._stacked)


def show_the_table(scroll: QScrollArea, heading: QWidget) -> None:
    """Scroll *scroll* so the table's *heading* is at the top of its view, or as near as the page allows."""
    if not (shiboken6.isValid(scroll) and shiboken6.isValid(heading)):
        return
    # The table just generated has asked for its layout but not had it: until it has, the page is still the old
    # height and the scroll bar's range stops short of the heading.
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    QApplication.sendPostedEvents(None, QEvent.LayoutRequest)
    top = heading.mapTo(scroll.widget(), heading.rect().topLeft()).y()
    scroll.verticalScrollBar().setValue(max(0, top - theme.Spacing.xs))


def toggle_style_panel(ctx) -> None:
    """What the page's **Style** button does: open the inspector on the table's
    Appearance tab (spacing, label fonts, scale bar, cell labels), or close it."""
    from review.core import inspector_panels
    button = ctx.widgets.get_or_none("_image_table_style_btn")
    if button is not None:
        inspector_panels.press(button)


class _GridRows:
    """The style page's rows: a caption in the first column (the control's own tip on it), the control in the second;
    a control that labels itself (a switch) spans both. Captions of the page's sections are ``cap`` rows. A host with
    ``add_row(caption, *widgets)``, as ``ui.controls.build.render_rows`` takes."""

    def __init__(self, panel: QWidget) -> None:
        self.panel = panel
        self.grid = QGridLayout()
        self.grid.setColumnMinimumWidth(0, _STYLE_CAPTION_W)
        self.grid.setColumnStretch(0, 0)
        self.grid.setColumnStretch(1, 1)
        self.grid.setHorizontalSpacing(theme.Spacing.sm)
        self.grid.setVerticalSpacing(theme.Spacing.xs)
        self._row = 0

    def cap(self, text: str) -> None:
        cap = QLabel(text, self.panel)
        cap.setProperty("textRole", "help")
        self.grid.addWidget(cap, self._row, 0, 1, 2)
        self._row += 1

    def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
        w = widgets[0]
        if not caption:
            self.grid.addWidget(w, self._row, 0, 1, 2)
        else:
            lab = QLabel(caption, self.panel)
            lab.setToolTip(w.toolTip())
            self.grid.addWidget(lab, self._row, 0)
            # A number sizes to its value and sits by its label; a pick fills the column.
            if isinstance(w, QAbstractSpinBox):
                self.grid.addWidget(w, self._row, 1, Qt.AlignLeft)
            else:
                self.grid.addWidget(w, self._row, 1)
        self._row += 1
        return w


def _build_style_panel(ctx, panel: QWidget, pl) -> None:
    """Fill the page's Appearance tab: the grouped-view spacing gaps, label font
    sizes, scale bar, cell labels and export options, as ``Label  control`` rows
    that re-render live. They are specs (``controls.SPECS``) kept on the state by
    one binder. The inspector's header carries the title and Close."""
    binder = ctx.widgets.register("_image_table_binder", Binder(controls.ImageTableStore(ctx)))
    host = _GridRows(panel)
    for section in controls.SECTIONS:
        host.cap(section)
        render_rows(host, [spec for spec in controls.SPECS if spec.place.section == section], binder,
                    registry=ctx.widgets)
    pl.addLayout(host.grid)
    pl.addStretch(1)
    binder.refresh()


def build_image_table_tab(ctx, parent: QWidget) -> None:
    # A8 burn-down: Qt widget handles go through the WidgetRegistry
    # (``ctx.widgets``), which stamps ``app._image_table_*`` so legacy
    # readers resolve. State lists/dicts + the crop tool stay on app.
    reg = ctx.widgets
    """Construct the Image Table tab inside *parent*."""
    # No control band: this tab authors its grid through the builder shelf and acts on it through the action
    # strip below, neither of which is a scope control, and an empty band reads as a row of missing controls
    # (``widgets.page_body.build_bandless_body``). The sides stay flush as before; only the top takes the inset
    # the band used to stand in for.
    body = build_bandless_body(parent, inset=0)
    body.layout().setContentsMargins(0, theme.Spacing.md, 0, 0)
    body.layout().setSpacing(0)
    reg.register(PAGE_KEY, body)

    # State defaults — controller methods read these.
    # Image Table data/options/caches live on the typed ImageTableState
    # (``ctx.state.image_table``), constructed with AppState — no
    # loose-attr defaults needed here. Only widget-handle containers and the
    # CropTool helper are seeded on the app below.
    # Live grid handles are the ``_image_table_`` runtime namespace; seed the
    # container defaults idempotently (ctx.runtime stamps app._image_table_*
    # so the controller's legacy readers resolve unchanged).
    _it = ctx.runtime.image_table
    if _it.cells is None:
        _it.cells = []
    # The view reset returns the grid to fresh-tab state through this stamp, so
    # persistence/reset_scopes.py never names the Image Table (and no-ops when
    # this lazy tab was never built).
    _it.reset_cb = lambda: image_table_reset_on_dataset_load(ctx)
    # The grid draws only the cells the analysis counts, and it draws them once.
    # This stamp is how an inclusion edit made elsewhere (a Segmentation delete,
    # a crop, a QC or gating change) reaches the header cue without core naming
    # this feature — same idiom as ``reset_cb`` above and ``qc.changed_cb``.
    _it.inclusion_changed_cb = lambda: builder_mark_inclusion_stale(ctx)
    # Shared square-region crop helper. on_change re-runs Generate so the
    # rendered grid follows mode toggles and crop changes automatically.
    if _it.crop_tool is None:
        _it.crop_tool = CropTool(
            on_change=lambda: image_table_generate(ctx),
        )

    from review.core.ui_helpers import make_plot_area
    body_area, body_layout = make_plot_area(body)

    scroll = QScrollArea(body_area)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    inner = QWidget()
    il = QVBoxLayout(inner)
    il.setContentsMargins(theme.Spacing.md, theme.Spacing.md, theme.Spacing.md, theme.Spacing.md)
    il.setSpacing(theme.Spacing.xs)
    scroll.setWidget(inner)
    body_layout.addWidget(scroll, 1)

    # ── Builder shelf: root + nested channels (the sole authoring surface) ────
    # Drag a root (Well/Timepoint/FOV) onto Rows/Columns, nest channels under it,
    # set each channel's ⚙ options, then Generate. Per-cell tweaks are the
    # action strip's Cell page.
    # The builder and the action strip share one host: the page's controls,
    # which phone layout lends to its Controls sheet so the page opens on the
    # images (``_TableControls``). At the desk it lays out exactly as the
    # three widgets did on their own.
    controls = _TableControls(ctx, inner)
    il.addWidget(controls)
    shelf_host = QWidget(controls)
    build_shelf(ctx, shelf_host)
    controls.layout().addWidget(shelf_host)

    controls.layout().addWidget(build_hline_separator(controls, thickness=2))


    # ── Action strip — Generate · Crop▾ · crop status … Export▾ · Zoom ──
    # The strip is one line at any width (``widgets.overflow_row``): Generate and the zoom always show, and the menus
    # and pages that do not fit (Split View, a phone) are a ⋯ menu at its end. It wrapped onto three lines on a phone.
    # The ON threshold, a setting rather than a command, is a line of its own beneath it: kept on the strip with
    # Generate and the zoom, the three were wider than a phone's Controls sheet.
    from widgets.flow_layout import flow_group
    from widgets.overflow_row import OverflowRow
    action_row = QWidget(inner)
    _action_lines = QVBoxLayout(action_row)
    _action_lines.setContentsMargins(0, 0, 0, 0)
    _action_lines.setSpacing(theme.Spacing.xs)
    strip = OverflowRow(action_row)
    _action_lines.addWidget(strip)

    def _generate(_=None) -> None:
        # The one render trigger: flush any debounced shelf edit so the grid
        # reflects the latest builder state on the FIRST click (not the second),
        # then make what the Output row asks for — draw the grid (and clear the
        # "edited — press Generate" cue), or play the same layout into a movie.
        builder_flush_pending(ctx)
        if is_movie(ctx):
            image_table_export_movie(ctx)
            return
        image_table_generate(ctx, retry_missing=True)
        builder_notify_rendered(ctx)
        # The builder fills the first screen, so the table began below it, out of view (UX review U22/U23): a press of
        # Generate brings the table's heading to the top, the builder one scroll up. Only on the press, never on a
        # redraw an edit started, so a user editing the builder is not moved away from it.
        QTimer.singleShot(0, scroll, lambda: show_the_table(scroll, render_lbl))

    generate_btn = btn_primary(action_row, GENERATE_LABEL["table"], _generate)
    reg.register("_image_table_generate_btn", generate_btn)
    strip.add(generate_btn, keep=True)

    def _output_changed() -> None:
        # Generate says what it will make, and the shelf's Fixed Timepoint says
        # whether it is pinned (Table) or played (Movie).
        generate_btn.setText(GENERATE_LABEL["movie" if is_movie(ctx) else "table"])
        builder_refresh(ctx)

    # Above the strip, inside the same block, so the switch moves with Generate
    # when a phone stacks the actions at the top (``_TableControls.setStacked``).
    output_row = build_output_row(ctx, action_row, on_output=_output_changed)
    _action_lines.insertWidget(0, output_row)
    generate_btn.setText(GENERATE_LABEL["movie" if is_movie(ctx) else "table"])

    # Two independent clears, under one menu. They are near-neighbours in name
    # and opposite in effect, so as two buttons side by side the row spent its
    # width teaching the difference; the menu states it once, in the entries.
    # "Reset table" returns the builder to defaults (no roots/channels, 2×3) but
    # leaves the rendered images. "Clear images" wipes only the rendered grid,
    # keeping the layout so a re-Generate is one click away.
    # Named "Layout", not "Table": the Output switch directly above already
    # offers "Table" as a choice, and one word on a page means one thing.
    table_btn = _menu_button(action_row, "Layout",
                             tooltip="Reset the layout, clear the images, or transpose the table")
    tmenu = table_btn.menu()
    owned_action(tmenu, "Reset table layout").triggered.connect(
        lambda _=False: image_table_reset_layout(ctx))
    owned_action(tmenu, "Clear rendered images").triggered.connect(
        lambda _=False: image_table_clear_render(ctx))
    # Swap rows and columns — the shelf's two axes, and the table on screen with
    # them; in Plate mode the plate turns on its side. Never disabled: a greyed
    # menu entry gives no reason (a QMenu shows no tooltips), and it read as an
    # entry that did nothing when clicked.
    tmenu.addSeparator()
    transpose_act = owned_action(tmenu, "Transpose rows and columns")
    transpose_act.triggered.connect(lambda _=False: builder_transpose(ctx))
    reg.register("_image_table_transpose_act", transpose_act)
    strip.add(table_btn)

    # Dataset-wide *display* crop (per-channel display options live on the
    # shelf's ⚙). Named "Crop view" because Segmentation has a "Crop cells"
    # that sounds the same and is not: that one excludes cells from every
    # downstream number, this one only zooms the pixels every image shows.
    crop_btn = _menu_button(action_row, "Crop view",
                            tooltip="Crop the region every image shows")
    cmenu = crop_btn.menu()
    _crop = ctx.runtime.image_table.crop_tool
    # A command that says what it will do, not a tick: "Start cropping" while
    # the crop tool is off, "Stop cropping" while it is on.
    crop_act = owned_action(cmenu, CROP_START_TEXT)
    crop_act.triggered.connect(lambda _c=False: _crop.toggle_mode())
    reg.register("_image_table_crop_act", crop_act)
    reset_crop_act = owned_action(cmenu, "Show the full field again")
    reset_crop_act.triggered.connect(lambda _=False: _crop.clear())

    def _sync_crop_menu() -> None:
        crop_act.setText(CROP_STOP_TEXT if _crop.mode else CROP_START_TEXT)
    cmenu.aboutToShow.connect(_sync_crop_menu)
    # The crop state rides on the Crop button rather than in a loose caption
    # beside it — the row read "Crop ▾  (full FOV)", two controls' worth of
    # width for one control's worth of meaning.
    _crop.set_status_widget(crop_btn, template="Crop view · {status}")
    strip.add(crop_btn)

    # ON/OFF intensity threshold quick-edit — drives the "> Thr" binary overlay.
    # Inline, not behind a menu: it is adjusted constantly while reviewing, and
    # it belongs beside the images it thresholds. A channel dropdown chooses
    # which channel it applies to (its own ThreshFracOn, shared with the Cell
    # Gating tab / plot tabs); the stepper edits that channel.
    _on_thr_lbl = reg.register(
        "_image_table_thresh_frac_lbl", QLabel("ON threshold", action_row))
    _on_thr_lbl.setProperty("textRole", "help")
    thresh_chan_cb = reg.register("_image_table_thresh_chan_cb", QComboBox(action_row))
    thresh_chan_cb.setToolTip("Which channel the ON threshold applies to.")
    # A pop-up that shrinks to its contents, not a fixed minimum (CLAUDE.md §7.10 #3): phone layout scales a minimum
    # width set in code up for touch, and it cannot give way, which held this row 220 px past the folded Duo's Controls
    # sheet. (The stepper beside it is pinned by ``refresh_thresh_frac_quick_edit``, which in touch mode keeps the width
    # its − and + need.)
    thresh_chan_cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    thresh_chan_cb.setMinimumContentsLength(_THRESH_CHAN_CB_MIN_CHARS)
    thresh_stepper = reg.register("_image_table_thresh_frac_stepper", Stepper(
        action_row, value=50.0, minimum=0.0, maximum=1e9, single_step=1.0, decimals=1))
    thresh_stepper.setFixedWidth(theme.Metrics.stepper_w)
    thresh_stepper.setFocusPolicy(Qt.ClickFocus)
    _it_edit = getattr(thresh_stepper, "_edit", None)
    if _it_edit is not None:
        _it_edit.setFocusPolicy(Qt.ClickFocus)
    thresh_stepper.setToolTip(
        "ON/OFF intensity threshold for the chosen channel — drives its > Thr "
        "binary overlay. Same value as the Cell Gating tab's ThreshFracOn and "
        "the plot tabs' Threshold quick-edit."
    )
    # The combo shows uppercase display names; the gating tokens are the
    # canonical lowercase fluor tokens, so normalise before set/get.
    def _thresh_chan() -> str | None:
        return thresh_chan_cb.currentText().strip().lower() or None

    thresh_stepper.valueChanged.connect(
        lambda v: image_table_set_thresh_frac(ctx, v, _thresh_chan())
    )

    def _sync_thresh_for_channel(_chan: str) -> None:
        # Routed through the shared refresh rather than a local setValue: the
        # picked channel decides caption, range, decimals and suffix as well as
        # the value, and a bare setValue would clamp a -1 count cutoff to the
        # intensity range's 0 — a different population, shown as if deliberate.
        from review.core.channel_state_controller import (
            refresh_thresh_frac_quick_edit,
        )
        refresh_thresh_frac_quick_edit(ctx)
    thresh_chan_cb.currentTextChanged.connect(_sync_thresh_for_channel)
    _thr_line = QHBoxLayout()
    _thr_line.setContentsMargins(0, 0, 0, 0)
    _thr_line.setSpacing(theme.Spacing.sm)
    for _w in (_on_thr_lbl, thresh_chan_cb, thresh_stepper):
        _thr_line.addWidget(_w)
    _thr_line.addStretch(1)
    _action_lines.addLayout(_thr_line)

    # The Share menu button: clicking anywhere on it opens the menu (no
    # split default-action — that surprised users by firing "Export to
    # File" on a plain click instead of showing the options).
    #
    # "Share", because that is the word every plot tab's equivalent button
    # carries (``core.ui_helpers.build_plot_save_menu``). This tab cannot go
    # through that builder — its menu is not a plot card's, it offers no CSV
    # and no per-cell rows — so what the two share is the word on the button
    # and the ``share`` role, which is how phone layout's foot strip finds it.
    export_btn = _menu_button(
        action_row, "Share", tooltip="Save, copy, or export this table.",
    )
    export_btn.setProperty("bandRole", "share")
    emenu = export_btn.menu()
    owned_action(emenu, "Save figure…").triggered.connect(
        lambda _=False: image_table_export(ctx))
    owned_action(emenu, "Export to PowerPoint…").triggered.connect(
        lambda _=False: image_table_export_pptx(ctx))
    emenu.addSeparator()
    owned_action(emenu, "Copy figure as PNG").triggered.connect(
        lambda _=False: image_table_copy_png(ctx))
    owned_action(emenu, "Copy figure as SVG").triggered.connect(
        lambda _=False: image_table_copy_svg(ctx))
    emenu.addSeparator()
    owned_action(emenu, "Save to Saved Plots").triggered.connect(
        lambda _=False: image_table_save_to_gallery(ctx))

    strip.add(export_btn)

    # Zoom: − [level] +  (clicking the % resets to 100%). No "Zoom:" caption —
    # the readout in the middle already reads "100%", which says what the two
    # buttons either side of it do.
    zoom_out = buttons.icon_button("minus", "Zoom out", action_row, kind=buttons.DEFAULT)
    zoom_out.setFixedWidth(_ZOOM_OUT_W)
    zoom_out.setToolTip("Zoom out")
    zoom_out.clicked.connect(lambda _=False: image_table_set_zoom(ctx, 1 / 1.25, relative=True))

    zoom_lbl = buttons.default(f"{ctx.state.image_table.zoom * 100:.0f}%", action_row)
    zoom_lbl.setFlat(True)
    # Measured for its widest reading in its own font, so the trailing % is never cut at any type size.
    metrics.hold_text_width(zoom_lbl, _ZOOM_LBL_WIDEST)
    zoom_lbl.setToolTip("Click to reset zoom to 100%")
    zoom_lbl.clicked.connect(lambda _=False: image_table_set_zoom(ctx, 1.0))
    reg.register("_image_table_zoom_lbl", zoom_lbl)

    zoom_in = buttons.icon_button("plus", "Zoom in", action_row, kind=buttons.DEFAULT)
    zoom_in.setFixedWidth(_ZOOM_IN_W)
    zoom_in.setToolTip("Zoom in")
    zoom_in.clicked.connect(lambda _=False: image_table_set_zoom(ctx, 1.25, relative=True))
    # On a line of its own under the strip when it cannot share one with Generate and the ⋯ (a phone's sheet at touch
    # size), rather than squeezing Generate to a letter.
    strip.add(flow_group(action_row, zoom_out, zoom_lbl, zoom_in), keep=True, own_line=True)

    # One cell's own Well / Channel / Timepoint / FOV: a page of the Data tab.
    strip.add(build_cell_row(ctx, action_row))

    # The table's style (spacing, label fonts, scale bar, cell labels) is the first page of the inspector's
    # Appearance tab; the button sits at the action strip's end.
    from review.core.inspector_panels import make_popover_button
    style_btn, style_panel, style_l = make_popover_button(
        "Appearance", action_row, ctx=ctx, tab="appearance", root=True)
    style_btn.setToolTip("Show / hide the table's style: spacing, label fonts, "
                         "scale bar and cell labels")
    _build_style_panel(ctx, style_panel, style_l)
    reg.register("_image_table_style_btn", style_btn)
    reg.register("_image_table_style_panel", style_panel)
    strip.add(style_btn)
    controls.set_actions(action_row)

    # ── Rendered image table (drawn BELOW the action strip) ────────────────
    render_lbl = QLabel("Image table", inner)
    render_lbl.setProperty("textRole", "sectionHeading")
    il.addWidget(render_lbl)

    # EmptyState placeholder shown until the controller populates the grid.
    # ``image_table_generate`` hides this and reveals the render host once the
    # first table is produced.
    from widgets.empty_state import EmptyState as _EmptyState
    empty_state = reg.register("_image_table_empty_state", _EmptyState(
        "No image table generated",
        icon="image",
        parent=inner,
        hint="Choose wells/channels above, then press Generate.",
    ))
    # Give the placeholder enough vertical room so the wrapped hint never
    # gets clipped by tight sibling rows.
    empty_state.setMinimumHeight(_EMPTY_STATE_MIN_H)
    il.addWidget(empty_state)
    # The strings above are the with-a-dataset case; resolve them for the state
    # the app is actually in, so the first open of an un-loaded app does not ask
    # the user to choose wells from a picker that has none.
    image_table_refresh_empty_state(ctx)

    # Progress of a Generate that takes a while: the images being read, then
    # drawn. Hidden until a Generate has run for a moment (``_load_progress``).
    load_label = reg.register("_image_table_load_label", QLabel("", inner))
    load_label.setProperty("textRole", "help")
    load_label.setVisible(False)
    il.addWidget(load_label)
    load_bar = reg.register("_image_table_load_bar", QProgressBar(inner))
    load_bar.setTextVisible(False)
    load_bar.setVisible(False)
    il.addWidget(load_bar)

    render_host = QWidget(inner)
    render_grid = QGridLayout(render_host)
    render_grid.setContentsMargins(0, 0, 0, 0)
    render_grid.setSpacing(theme.Spacing.xs)
    reg.register("_image_table_render_grid", render_grid)
    # Align the render host to the top-left of its slot (the trailing stretch
    # below already keeps it at its sizeHint; each cell is sized to its actual
    # pixmap in image_table_generate, so rows stay tight). NOTE: a QLayout's own
    # setAlignment is ignored when it's installed directly on a widget — the
    # alignment must be applied to the host *item* here to take effect.
    il.addWidget(render_host, 0, Qt.AlignTop | Qt.AlignLeft)
    # In phone layout the grid is fitted to the screen, and drawn again when the
    # layout or the screen changes (``_phone_fit``).
    install_refit(ctx, scroll, render_host, image_table_generate,
                  relabel=image_table_refresh_empty_state)

    il.addStretch(1)

    # Build the initial grid + LUT row using current pipeline_info.
    image_table_repopulate_dropdowns(ctx)
    image_table_rebuild_grid(ctx)
