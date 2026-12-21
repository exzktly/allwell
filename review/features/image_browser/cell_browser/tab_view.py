"""Cell Browser centre tab: display controls + a scrollable grid of cell images.

The filter (criteria + timepoint/FOV pickers) lives in the left sidebar
(``criteria_view``); this builds the centre — a controls row (channel toggles,
boundary toggle, page size, Load-next, count) above a ``QScrollArea`` grid that
fills incrementally as the worker composes thumbnails.
"""

from __future__ import annotations

from widgets.range_page import RangePage
from core.weak_slot import weak_ctx_slot


from PySide6.QtGui import QColor
from widgets.color_mark import ColorButton
from ui import theme
import weakref

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget,
)

from widgets.control_band import ControlBand
from widgets.flow_layout import FlowLayout, sync_flow_height

from review.features.image_browser.cell_browser import controller as ctl
from review.features.image_browser.cell_browser.criteria_view import (  # re-export
    build_cell_browser_sidebar,
    cell_browser_sidebar_refresh,
)
from review.features.image_browser.cell_browser.collect import cell_browser_channels
from review.features.image_browser.cell_browser.state import CellBrowserState
from review.features.image_browser.cell_browser.worker import CellImageLoader
from ui import buttons
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, render_actions, render_band, render_rows
from review.features.image_browser.cell_browser import controls
from review.features.image_browser.cell_browser import controls as cb_controls
from review.features.image_browser.cell_browser.controls import (  # noqa: F401  (tests read them here)
    _apply_cell_browser_lut, _cb_effective_tint, _cb_fmt, _cb_num,
)

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_SWATCH_H = 18
_RESET_C_W = 22

class _RefitTiles(QObject):
    """Fits the strip tiles to the gallery's width each time that width changes (they wrap their squares to it). Only the width:
    the gallery grows taller with every row of tiles that lands, and refitting every tile then would cost each new row a walk of
    the whole gallery (a new tile is fitted where it is placed, ``controller.place_tile``)."""

    def __init__(self, host, ctx) -> None:
        super().__init__(host)
        self._ctx = weakref.ref(ctx)

    def eventFilter(self, _obj, event) -> bool:  # Qt naming
        if event.type() == QEvent.Resize and event.size().width() != event.oldSize().width():
            ctx = self._ctx()
            if ctx is not None:
                ctl.fit_tiles(ctx)
        return False


__all__ = [
    "build_cell_browser_tab",
    "cell_browser_refresh",
    "build_cell_browser_sidebar",
    "cell_browser_sidebar_refresh",
]


def build_cell_browser_tab(ctx, parent: QWidget) -> None:
    # A8 burn-down: Qt widget handles go through the WidgetRegistry
    # (``ctx.widgets``), which stamps ``ctx._cell_browser_*`` so legacy
    # readers resolve. State dicts + the loader/refreshers stay on ctx.
    reg = ctx.widgets
    layout = parent.layout()
    if layout is None:
        layout = QVBoxLayout(parent)
        parent.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)

    ctx.runtime.cell_browser.state = CellBrowserState()

    # ── controls row ────────────────────────────────────────────────────────
    ctrl = ControlBand(parent)

    chan_host = QWidget()
    QHBoxLayout(chan_host).setContentsMargins(0, 0, 0, 0)
    ctrl.add_scope("Channels", chan_host)
    reg.register("_cell_browser_channel_host", chan_host)
    ctx.runtime.cell_browser.channel_chips = {}

    # Per-channel LUT editor (min/max) in a popover. Edits the SHARED
    # per-channel display LUT (AppState.image_view, S4), so brightness tuned
    # here also applies in Review Image / Image Table; the rows are rebuilt to
    # track the dataset's channels in ``cell_browser_refresh``.
    from review.core.inspector_panels import as_display_row, make_popover_button, make_spec_panel
    lut_btn = make_spec_panel("Brightness", ctrl, lambda panel, lay: _build_lut_page(ctx, panel, lay), ctx=ctx,
                            tab="appearance")
    lut_btn.setToolTip(
        "Per-channel display brightness (min/max). Blank / Auto = auto-scale each "
        "cell. Shared with the other image viewers.")
    reg.register("_cell_browser_lut_btn", lut_btn)
    ctx.runtime.cell_browser.lut_rows = {}

    # How the crops are drawn (Brightness / Boundaries / Spot counts) is the Appearance tab, so the row stays
    # readable at narrow (Split View) widths. Which image is cropped — Image, below — is a choice of what is
    # shown, like Channels, and stays in the band.
    disp_btn, disp_panel, disp_lay = make_popover_button("Display", ctrl, ctx=ctx, root=True)
    disp_btn.setToolTip("Cell display options: brightness, boundaries, spot counts")
    ctrl.add_action(disp_btn)
    # Brightness is a row of the Appearance tab, opening its own page.
    disp_lay.addWidget(as_display_row(lut_btn))

    # The display controls are specs (``controls.SPECS``) bound to staged fields of the state and kept by one binder:
    # nothing here reaches the gallery until Generate applies it.
    store = controls.CellBrowserStore(ctx)
    binder = reg.register("_cell_browser_binder", Binder(store))
    render_rows(ColumnRows(disp_panel, disp_lay), [s for s in controls.SPECS if s.place.home == "appearance"],
                binder, registry=reg)

    # Image: which stage of the fluorescence image to crop from. Raw (default) or Corrected (top-hat). It chooses
    # which image is shown, not how it is drawn, so it is a band control beside Channels — the Data side of the
    # inspector's split. Per page sits beside it.
    render_band(ctrl, [s for s in controls.SPECS if s.id in ("image", "tile_mode", "page_size")], binder, registry=reg)

    count_lbl = QLabel("Showing 0 / 0 cells")
    count_lbl.setWordWrap(True)         # the edited-cells sentence follows the count
    count_lbl.setProperty("textRole", "help")
    ctrl.add_scope("", count_lbl)
    reg.register("_cell_browser_count_label", count_lbl)

    (load_more,) = render_actions([s for s in controls.SPECS if s.id == "load_next"], binder, registry=reg)
    ctrl.add_action(load_more)

    # Generate: the display controls (channels / LUT / color / source /
    # boundaries) only *stage* their state; pressing Generate re-composites the
    # gallery with everything staged (same gate as the sidebar "Apply filters").
    # The page's one primary action, as Generate is on the Image Table.
    generate_btn = buttons.primary("Generate", ctrl)
    generate_btn.setToolTip(
        "Re-render the gallery with the current channels / LUT / colors / "
        "source. Display settings are staged until you press this.")
    generate_btn.clicked.connect(lambda _=False: ctl.apply_filters(ctx))
    ctrl.add_action(generate_btn)
    reg.register("_cell_browser_generate_btn", generate_btn)
    layout.addWidget(ctrl)

    # ── scrollable grid ──────────────────────────────────────────────────────
    scroll = QScrollArea(parent)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    grid_host = QWidget()
    # The tiles are a flow, not a fixed number of columns: a strip tile is as wide as its squares, so how many fit in a row follows
    # the viewport and the tiles (a phone gets one strip per row, its squares wrapped onto a second line).
    grid = FlowLayout(grid_host, margin=theme.Spacing.sm, h_spacing=theme.Spacing.xs, v_spacing=theme.Spacing.xs)
    sync_flow_height(grid_host)
    refit = _RefitTiles(grid_host, ctx)
    grid_host.installEventFilter(refit)
    grid_host._refit_tiles = refit          # the filter's Python half must outlive this function
    scroll.setWidget(grid_host)
    from review.core.ui_helpers import EmptyReason, wrap_with_empty_state

    def _nothing_generated(c) -> EmptyReason | None:
        # Not selection-gated — this gallery follows the plotting layer's active
        # wells and its own cell filters, not the plate. What it *is* gated on is
        # having been generated: before that the grid is empty, and the body was
        # a blank panel whose only explanation was a status-bar line.
        st = c.runtime.cell_browser.state
        if getattr(st, "cells", None):
            return None
        return EmptyReason(
            "No cells shown yet.",
            "Press Generate to build the gallery from the current filters.",
        )

    layout.addWidget(wrap_with_empty_state(
        ctx.window, scroll, icon="boxes", reason=_nothing_generated,
    ), 1)
    reg.register("_cell_browser_grid", grid)
    reg.register("_cell_browser_grid_host", grid_host)

    # ── worker (connect once) ────────────────────────────────────────────────
    loader = CellImageLoader(ctx)
    # The context is named weakly: the loader is reachable from it (``runtime.cell_browser.loader``) and Qt holds a connection's
    # callable where the collector cannot see, so a connection naming the context would keep a closed window alive.
    loader.cell_ready.connect(weak_ctx_slot(ctx, ctl.on_cell_ready))
    loader.page_finished.connect(weak_ctx_slot(ctx, ctl.on_page_finished))
    ctx.runtime.cell_browser.loader = loader

    # Expose the on-show refreshers so ``tab_controller.on_tab_change`` can
    # repopulate channels/criteria/timepoints on every visit without a
    # function-local feature import (keeps the deferred-import budget flat).
    ctx.runtime.cell_browser.refreshers = (
        cell_browser_refresh,
        cell_browser_sidebar_refresh,
    )

    # The row ends in the tab group Data · Appearance · Detail · Share on every page; this page has no
    # figure to style or to save, so those two are disabled buttons, not gaps.
    from review.core.band_fixed_actions import finish_band
    finish_band(ctrl)

    cell_browser_refresh(ctx)
    binder.refresh()


def cell_browser_refresh(ctx) -> None:
    """Repopulate the channel toggles from the current dataset (called on tab
    show / dataset load). Preserves existing checked state where channels match."""
    host = getattr(ctx.runtime.cell_browser, "channel_host", None)
    if host is None:
        return
    channels = cell_browser_channels(ctx)
    if not channels:
        # A transient empty resolve (channel state not populated yet, rows not
        # cached on this pass) must NOT wipe a channel row that already built —
        # clearing then adding nothing is exactly how the bar "vanished after it
        # showed once". Leave any existing chips intact and try again next refresh.
        return
    prev = {tok: cb.isChecked() for tok, cb in
            (getattr(ctx.runtime.cell_browser, "channel_chips", {}) or {}).items()}
    lay = host.layout()
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()
    chips = {}
    for tok in channels:
        cb = QCheckBox(tok.upper(), host)
        cb.setChecked(prev.get(tok, True))
        # Staged: the chip state is read on Generate (read_channels), so toggling
        # a channel doesn't re-composite the gallery on its own.
        lay.addWidget(cb)
        chips[tok] = cb
    ctx.runtime.cell_browser.channel_chips = chips
    cell_browser_refresh_lut_rows(ctx)


def _paint_cb_swatch(btn, rgb) -> None:
    """Show *rgb* on the channel's swatch, a ``widgets.color_mark.ColorButton`` that paints its fill."""
    btn.setColor(QColor(*rgb))


def _cb_pick_color(ctx, channel: str, index: int, swatch_btn) -> None:
    """Show the colour page for *channel*; picking stages the per-channel tint
    (applied on the next Generate)."""
    from PySide6.QtGui import QColor

    from review.core.inspector_pages import open_colour

    iv = getattr(ctx.state, "image_view", None)
    if iv is None:
        return
    r, g, b = _cb_effective_tint(iv, channel, index)

    def _apply(c, _btn=swatch_btn) -> None:
        if not c.isValid():
            return
        _btn.pick(c)                                    # shown, and written by the binder (``cell_browser.tint.<channel>``)

    open_colour(ctx, swatch_btn, key=f"cell_browser/colour/{channel}", title=f"{channel} color",
                color=QColor(r, g, b), on_pick=_apply)


def _build_lut_page(ctx, panel, lay) -> None:
    """The Brightness page, built for the inspector when its row is pressed from the dataset's channels, each with its
    range and its colour, on the page's binder; deleted when it leaves.

    Each row edits the SHARED per-channel LUT; fields are seeded from it (blank when unset = auto). Staged only: the
    gallery re-composites on the next Generate."""
    from ui.controls.build import adopt

    binder = ctx.widgets.get("_cell_browser_binder")
    iv = getattr(ctx.state, "image_view", None)
    rows = {}
    channels = tuple(cell_browser_channels(ctx))
    ctx.widgets.register("_cell_browser_lut_built_for", channels)       # what the open page shows (see the refresh below)
    ctx.widgets.register("_cell_browser_lut_page", (panel, lay))         # what the refresh below builds again in place
    for i, tok in enumerate(channels):
        lut_spec, tint_spec = cb_controls.channel_specs(tok)
        # The channel's range is the one range component (``widgets.range_page``):
        # minimum, maximum, Auto, and Reset back to what the page opened with.
        lut = iv.get_lut(tok) if iv is not None else None
        range_page = RangePage(panel, auto_tip="Auto-scale each cell of this channel.")
        range_page.setObjectName(f"CellBrowserRange_{tok}")
        range_page.setCaption(tok.upper())
        range_page.setRange(None if lut is None else lut[0], None if lut is None else lut[1])
        # The slider spans this channel's pixels over the cells on the page (design tracker P3).
        extent = (ctx.runtime.cell_browser.extent_by_channel or {}).get(str(tok).strip().lower())
        range_page.setExtent(*(extent or (None, None)))
        lay.addWidget(range_page)
        adopt(lut_spec, range_page, binder)
        row = QWidget(panel)
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(theme.Spacing.xs)

        # Per-channel display colour: a swatch (opens a colour popover) + a reset
        # back to the default palette colour. Staged → applied on Generate.
        rl.addWidget(QLabel("color", row))
        swatch = ColorButton("", row)
        swatch.setFixedSize(theme.Metrics.swatch_w, _SWATCH_H)
        rl.addWidget(swatch)
        adopt(tint_spec, swatch, binder)
        reset_c = buttons.icon_button("x", "Reset this channel's color to the default.", row)
        reset_c.setFixedWidth(_RESET_C_W)
        reset_c.setToolTip("Reset this channel's color to the default.")
        rl.addWidget(reset_c)

        def _pick(_=None, _t=tok, _i=i, _sw=swatch):
            _cb_pick_color(ctx, _t, _i, _sw)

        def _reset_color(_=None, _t=tok):
            if iv is not None:
                iv.set_tint(_t, None)
            binder.refresh()

        swatch.clicked.connect(_pick)
        reset_c.clicked.connect(_reset_color)
        lay.addWidget(row)
        rows[tok] = (range_page.low_edit, range_page.high_edit)
    ctx.runtime.cell_browser.lut_rows = rows
    binder.refresh()


def cell_browser_refresh_lut_rows(ctx) -> None:
    """The dataset's channels changed: a Brightness page that is open shows the old ones, so it is built again for the
    new (a closed page is built from the channels each time it is pressed, so has nothing to refresh)."""
    import shiboken6

    binder = ctx.widgets.get_or_none("_cell_browser_binder")
    built = ctx.widgets.get_or_none("_cell_browser_lut_page")           # (page, layout) while the page is in the inspector
    if (built is not None and shiboken6.isValid(built[0]) and shiboken6.isValid(built[1])
            and ctx.widgets.get_or_none("_cell_browser_lut_built_for") != tuple(cell_browser_channels(ctx))):
        # Rebuilt where it stands: another page (the colour page) may be on top of it, and leaving that would close it.
        page, layout = built
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                shiboken6.delete(widget)
        _build_lut_page(ctx, page, layout)
        return
    if binder is not None:
        binder.refresh()
