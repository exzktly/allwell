"""Cell Browser orchestration: run the filter, page in thumbnails, navigate.

Reaches the ctx via the ``ctx`` argument (never imports ``ReviewApp``).
Image loading is delegated to ``worker.CellImageLoader`` so the UI never blocks;
this module owns the page bookkeeping and turns worker results into grid tiles.
"""

from __future__ import annotations


import logging

from ui import theme

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from core.safe import swallowed
from review.core import inspector_service
from review.core.cell_focus import focused_cell
from review.features.image_browser.cell_browser.collect import (
    Criterion,
    SortKey,
    absent_criteria,
    collect_cells,
    gallery_source_wells,
    no_match_sentence,
)
from review.features.image_browser.cell_browser.state import MAX_TOTAL, THUMB_PX, CellBrowserState
from review.features.image_browser.cell_browser.tiles_compute import CENTRE, PLANES, TILE_MODES, StripTile, shared_stretch
from review.features.image_browser.cell_browser._tiles_load import gap_sentences
from review.features.image_browser.cell_browser.tiles_view import SideTileWidget, StripTileWidget, rgb_to_pixmap
from review.features.image_browser.review_image._navigate import show_in_segmentation
from review.features.image_browser.review_image.collect import flatfield_for_strips
from review.features.image_browser.review_image._detail_phone import follow, on_phone
from util.timepoint import hours_label

_logger = logging.getLogger("review")

#: The property a tile carries: its place in the gallery (the flow keeps tiles in this order whatever order they land in).
INDEX_PROP = "cbIndex"


class _CellThumb(QLabel):
    """A clickable cell thumbnail — click highlights the cell in Segmentation."""

    def __init__(self, ctx, desc, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._desc = desc
        self.setFixedSize(THUMB_PX, THUMB_PX)
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("CellThumb")
        self.setProperty("focused", is_focused(ctx, desc))

    @property
    def desc(self):
        return self._desc

    def mousePressEvent(self, ev) -> None:  # Qt override
        if ev.button() == Qt.LeftButton:            # a right-click is the tile's menu (contextMenuEvent), not a visit
            on_cell_clicked(self._ctx, self._desc)
        super().mousePressEvent(ev)

    def contextMenuEvent(self, ev) -> None:  # Qt override
        """Right-click a tile of a whole-volume dataset: *Inspect cell* (the Cell Inspector's service; no menu where there is none)."""
        from PySide6.QtWidgets import QMenu

        from review.core.focus_state import FocusedCell
        from widgets.menu_exec import exec_transient_menu

        ctx, d = self._ctx, self._desc
        if not ctx.features.query("cell_inspector.can_inspect", ctx, default=False):
            return
        menu = QMenu(self)
        act = menu.addAction("Inspect cell")
        if exec_transient_menu(menu, ev.globalPos()) is act:
            ctx.features.query("cell_inspector.open", ctx, FocusedCell(
                well=d.well, fov=str(d.fov), tp=str(d.tp_token), nucleus_id=int(float(d.nucleus_id))), default=False)


def make_cell_thumb(ctx, rgb, desc, z_token: str = "", z_note: str = "", tile=None) -> QWidget:
    """Build one grid tile for a composed cell (placeholder when rgb is None). *z_token* is the tile's Z identity token on a
    whole-volume dataset (``Z:center 6/11``), added to the tooltip; ``""`` elsewhere. *z_note* is the sentence for a cell with no
    pixels on its centre plane (``cell_crop.NO_CENTRE_PIXELS_NOTE``), added under it. *tile* is the composed strip
    (``tiles_compute.StripTile``) or side view (``SideTile``) of the *Planes strip* and *Side view* choices, drawn in place of the
    Centre plane thumbnail (*rgb* is then ``None``)."""
    identity = cell_tooltip(desc, z_token, z_note)
    if tile is not None:
        thumb = (StripTileWidget(ctx, desc, tile, identity) if isinstance(tile, StripTile)
                 else SideTileWidget(ctx, desc, tile, THUMB_PX, identity))
        thumb.on_click = lambda: on_cell_clicked(ctx, desc)
        thumb.setProperty("focused", is_focused(ctx, desc))     # ringed as it lands, as a Centre plane tile is
        spot = getattr(desc, "spot_count", None)
        if spot is not None:
            thumb.set_caption(spot_caption(spot))
        return thumb
    thumb = _CellThumb(ctx, desc)
    thumb.setToolTip(identity)
    if rgb is None:
        thumb.setText("No image")
    else:
        pm = rgb_to_pixmap(rgb).scaled(
            THUMB_PX - 2, THUMB_PX - 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        thumb.setPixmap(pm)
    # N9: caption the crop with the active-channel spot count when present.
    spot = getattr(desc, "spot_count", None)
    if spot is not None:
        container = QWidget()
        col = QVBoxLayout(container)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(theme.Spacing.xs)
        col.addWidget(thumb, 0, Qt.AlignHCenter)
        cap = QLabel(spot_caption(spot), container)
        cap.setProperty("textRole", "help")
        cap.setAlignment(Qt.AlignCenter)
        col.addWidget(cap, 0, Qt.AlignHCenter)
        return container
    return thumb


def spot_caption(spot: int) -> str:
    """The caption under a tile of a cell with a spot count: ``1 spot``, ``3 spots`` (one per tile, whatever it shows)."""
    return f"{spot} spot" + ("" if spot == 1 else "s")


def cell_tooltip(desc, z_token: str = "", z_note: str = "") -> str:
    """Which cell a tile is: well, field, timepoint and nucleus, then its Z token and note on a whole-volume dataset. Every tile
    carries it, whatever *Tiles show* draws (a strip's header names no timepoint, so two timepoints of one cell are told apart
    here)."""
    tp = hours_label(desc.timepoint_h) if desc.timepoint_h == desc.timepoint_h else "time unknown"
    return (f"{desc.well}  FOV {desc.fov}  {tp}\nnucleus {desc.nucleus_id}" + (f"\n{z_token}" if z_token else "")
            + (f"\n{z_note}" if z_note else ""))


# ── reading the filter/display widgets ───────────────────────────────────────

def read_criteria(ctx) -> list[Criterion]:
    out: list[Criterion] = []
    for combo, lo_edit, hi_edit in (ctx.runtime.cell_browser.criteria_rows or []):
        col = combo.currentData()
        if not col:
            continue
        out.append(Criterion(col, _num(lo_edit.text()), _num(hi_edit.text())))
    return out


def read_sort_keys(ctx) -> list[SortKey]:
    """Ordered sort keys from the sidebar's sort rows (first row = primary)."""
    out: list[SortKey] = []
    for combo, dir_btn in (ctx.runtime.cell_browser.sort_rows or []):
        field = combo.currentData()
        if not field:
            continue
        out.append(SortKey(field, ascending=dir_btn.currentData() != "desc"))
    return out


def read_timepoints(ctx) -> list[float] | None:
    """Checked timepoints (strict include-list). Returns ``None`` when the
    dataset has no timepoint dimension (nothing to filter), else the list of
    checked timepoints — possibly ``[]`` (none checked → no cells)."""
    sel = getattr(ctx.runtime.cell_browser, "tp_selections", {}) or {}
    if not sel:
        return None  # no timepoint dimension → don't filter on it
    out: list[float] = []
    for tp_str, on in sel.items():
        if on:
            try:
                out.append(float(tp_str))
            except (TypeError, ValueError):
                swallowed()
    return out


def read_fovs(ctx) -> list | None:
    """Checked FOVs (strict include-list); ``None`` when there's no FOV
    dimension, else the checked list (possibly ``[]`` → no cells)."""
    sel = getattr(ctx.runtime.cell_browser, "fov_selections", {}) or {}
    if not sel:
        return None
    return [f for f, on in sel.items() if on]


def read_channels(ctx) -> list[str]:
    chips = getattr(ctx.runtime.cell_browser, "channel_chips", {}) or {}
    return [tok for tok, cb in chips.items() if cb.isChecked()]


def _num(text: str) -> float | None:
    s = str(text).strip()
    if not s:
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


# ── run / page ───────────────────────────────────────────────────────────────

def apply_filters(ctx, *, live_sync: bool = False, removed: dict | None = None) -> None:
    """Collect the filtered cell set and load the first page of thumbnails.

    ``live_sync`` marks the automatic Split-View / gate re-collect paths (vs the
    explicit Generate button): on those, an empty timepoint/FOV include-list
    relaxes to "all" so a selection change isn't met with a silently-blank
    gallery (see ``collect_cells``).

    *removed* is the sentences of the rows ``criteria_view.refresh_rows`` has just removed (``{"criteria_rows": [...],
    "sort_rows": [...]}``), said with this collect's result (``rows_note``): on an empty gallery in place of the
    generic hint, else after the count once the page has drawn (``say_note``)."""
    st = ctx.runtime.cell_browser.state
    if not live_sync:
        # Generate and the sidebar's Apply filters are hand-built buttons, not ACTION specs, so the binder does not
        # flush for them: a typed *Per page* or channel colour not yet committed (a clicked macOS button takes no focus
        # from the field) goes into the staged state here, before it is applied.
        binder = getattr(ctx.runtime.cell_browser, "binder", None)
        if binder is not None:
            binder.flush_text()
    # A note held for a page this collect supersedes belongs to that page: this collect says its own (``say_note``).
    st.pending_note = ""
    st.criteria = read_criteria(ctx)
    st.timepoints = read_timepoints(ctx)
    st.fovs = read_fovs(ctx)
    st.sort_keys = read_sort_keys(ctx)
    st.channels_on = read_channels(ctx)
    # The display controls were staged until now (``controls.py``): this is the press that applies them.
    st.show_boundaries = bool(st.want_boundaries)
    st.use_tophat = bool(st.want_tophat)
    st.label_spot_count = bool(st.want_spot_counts)
    st.page_size = max(1, int(st.want_page_size))
    from review.data.volume_mask import is_volume
    st.tile_mode = st.want_tile_mode if st.want_tile_mode in TILE_MODES and is_volume(ctx) else CENTRE
    # Strips and side views follow the Segmentation page's Stage, as its side views do; frozen here so a page loaded later (Load
    # next, a redraw) is divided as the gallery's first page was, whatever the Stage is by then.
    st.divide_flat = ctx.state.review_image.image_source == "flatfield"
    source = getattr(ctx.runtime.cell_browser, "source_cb", None)
    data = str(source.currentData() or "criteria") if source is not None else "criteria"
    st.scatter_gate_mode = data == "gates"
    st.saved_cells = data[len("set:"):] if data.startswith("set:") else None
    # Tell the saved-cell store, so Saved Cells can say the set is shown here.
    from review.core.cell_sets import set_browsing
    set_browsing(ctx, st.saved_cells)

    # Sort happens inside collect_cells (before the MAX_TOTAL cap, so the cap
    # keeps the top-ordered cells).
    cells = collect_cells(ctx, st.criteria, st.timepoints, st.fovs, st.sort_keys,
                          live_sync=live_sync)
    st.n_matched = len(cells)
    if len(cells) > MAX_TOTAL:
        cells = cells[:MAX_TOTAL]
    st.cells = cells
    st.generated = True
    st.generated_wells = {getattr(c, "well", None) for c in cells} - {None}
    st.loaded = 0
    st.unshown = {}
    st.side_lines = {}
    st.gaps = {}
    st.flat_failed, st.flat_applied, st.flat_waiting, st.flat_estimating = False, False, None, False
    ctx.runtime.cell_browser.gen = (ctx.runtime.cell_browser.gen or 0) + 1
    _clear_grid(ctx)
    _sync_empty_state(ctx)
    _update_count(ctx)
    if not st.channels_on:
        _set_status(ctx, "Select at least one channel to display.")
        return
    if not cells:
        # The timepoint/FOV pickers start fully deselected (a deliberate
        # include-list default), so the commonest reason for an empty gallery is
        # "nothing picked yet". Name the exact next click rather than leaving a
        # blank grid with no explanation.
        _set_status(ctx, rows_note(ctx, st, removed) or _empty_gallery_hint(st))
        _set_apply_busy(ctx, False)
        return
    _set_apply_busy(ctx, True)
    load_next_page(ctx)
    say_note(ctx, rows_note(ctx, st, removed))


def reset_for_dataset(ctx) -> None:
    """A dataset was loaded: the gallery is the previous dataset's, so make the page a fresh one.

    The gallery half; ``criteria_view.reset_for_dataset`` (the registered ``on_dataset_loaded`` hook) runs this and
    then resets the sidebar's rows.

    ``CellBrowserState`` is built once, with the tab, so without this a load left the old cells, their count, the
    criteria, pickers, sort and source of the last Generate, and ``generated`` standing, and an edit landing in the new
    dataset (``redraw_outlines``, which collects again with those stored filters when ``generated`` is set) filled the
    gallery with cells nobody asked for. After this the gallery is empty, the count and the empty-state hint are those
    of a page never generated, the buttons are enabled, and nothing collects until Generate. A page in flight is
    superseded (the loader is cancelled and the generation moves on) so its tiles are dropped, not added to the new
    gallery. What the user staged on the display controls (``want_*``: boundaries, Raw/Corrected, spot counts, per page)
    is a preference, not a fact about the dataset, and is kept; the Source goes back to Criteria and the criteria and
    sort rows are removed without a word (they named the old dataset's properties, and a row re-targeted to the new dataset's first property would
    keep its bounds on a different measurement); the next Generate applies it as before. A page not built
    yet has nothing to reset.
    """
    cb = ctx.runtime.cell_browser
    old = cb.state
    if old is None:
        return
    fresh = CellBrowserState()
    for name in ("want_boundaries", "want_tophat", "want_spot_counts", "want_page_size"):
        setattr(fresh, name, getattr(old, name))
    cb.state = fresh
    loader = getattr(cb, "loader", None)
    if loader is not None:
        loader.cancel()
    cb.gen = (cb.gen or 0) + 1              # a tile still on its way carries the old generation and is dropped
    cb.extent_by_channel = {}
    from review.core.cell_sets import set_browsing
    set_browsing(ctx, None)
    _clear_grid(ctx)
    _set_apply_busy(ctx, False)
    _update_count(ctx)
    _sync_empty_state(ctx)


def load_next_page(ctx) -> None:
    st = ctx.runtime.cell_browser.state
    if st.remaining <= 0:
        _update_count(ctx)
        return
    page = st.cells[st.loaded:st.loaded + st.page_size]
    start = st.loaded
    loader = ctx.runtime.cell_browser.loader
    flat = flat_plans(ctx, page, lambda: load_next_page(ctx), LOAD_NEXT)
    if flat is None:
        # Held until the flat-field has been built (`_flat_ready` loads the page then; the count line says it is waiting).
        # Generate is given back meanwhile, so a build that never lands for this page (a dataset load drops it) cannot leave
        # the page with no way to start again.
        _set_apply_busy(ctx, False)
        _update_count(ctx)
        return
    st.flat_estimating = _estimates_a_field(flat)
    loader.load_page(page, start, list(st.channels_on),
                     st.show_boundaries, ctx.runtime.cell_browser.gen,
                     use_tophat=st.use_tophat, tile_mode=st.tile_mode, fit_px=THUMB_PX, flat=flat)
    # Optimistically advance; on_page_finished reconciles the count.
    st.loaded += len(page)
    _update_count(ctx)
    st.loading_page = True      # Load next is greyed (saying why) until the page finishes
    refresh_controls(ctx)


def on_cell_ready(ctx, payload: dict) -> None:
    """Queued-signal sink: add one composed thumbnail to the grid."""
    if payload.get("gen") != (ctx.runtime.cell_browser.gen or 0):
        return  # superseded by a newer filter run
    idx = int(payload["index"])
    ctx.runtime.cell_browser.extent_by_channel = dict(payload.get("extents") or {})   # the page so far (P3)
    rgb = payload.get("rgb")
    desc = payload["desc"]
    composed = payload.get("tile")
    tile = make_cell_thumb(ctx, rgb, desc, payload.get("z_token", ""), payload.get("z_note", ""), composed)
    grid = getattr(ctx.runtime.cell_browser, "grid", None)
    if grid is None or not shiboken6.isValid(grid):
        # The page that asked for this tile was torn down while the worker composed it (a rebuild, or the window
        # closing): there is no grid to show it in, and the next page asks again.
        tile.deleteLater()
        return
    place_tile(ctx, grid, tile, idx)
    lines = getattr(composed, "lines", None)
    if lines is not None:
        ctx.runtime.cell_browser.state.side_lines[idx] = tuple(lines)
        _update_count(ctx)


def place_tile(ctx, grid, tile: QWidget, index: int) -> None:
    """Put *tile* in the flow at its gallery *index* (tiles land in field order in the strip and side-view modes, not index
    order) and fit it to the room the page has.

    The flow is kept in index order, so the place is found by bisection, and a tile that comes after every tile already shown
    (every Centre plane tile, and most others) is appended at once: a gallery of a few thousand tiles must not cost each new
    tile a walk of all of them. Only the new tile is fitted; the rest were fitted when they landed and are refitted on a
    resize (:func:`fit_tiles`)."""
    tile.setProperty(INDEX_PROP, int(index))
    lo = hi = grid.count()
    if hi and _tile_index(grid, hi - 1) > index:
        lo = 0
        while lo < hi:
            mid = (lo + hi) // 2
            if _tile_index(grid, mid) > index:
                hi = mid
            else:
                lo = mid + 1
    grid.insertWidget(lo, tile)
    if grid.count() == 1:
        inspector_service.sync_hint(ctx)        # there is a tile to right-click now
    room = _gallery_room(ctx)
    fit = getattr(tile, "fit_width", None)
    if fit is not None and room > 0:
        fit(room)


def _tile_index(grid, position: int) -> int:
    return int(grid.itemAt(position).widget().property(INDEX_PROP) or 0)


def _gallery_room(ctx) -> int:
    """The width a tile may take in the gallery now (``0`` before the gallery has been laid out)."""
    host = getattr(ctx.runtime.cell_browser, "grid_host", None)
    grid = getattr(ctx.runtime.cell_browser, "grid", None)
    if host is None or grid is None or not shiboken6.isValid(host) or not shiboken6.isValid(grid):
        return 0
    margins = grid.contentsMargins()
    return host.width() - margins.left() - margins.right()


def fit_tiles(ctx) -> None:
    """Fit every strip tile to the width the gallery has now: as wide as its squares, no wider than the viewport, so a phone
    wraps a strip onto a second row (§7.10 #4: never a sideways scroll). Run on a resize of the gallery."""
    room = _gallery_room(ctx)
    if room <= 0:
        return
    grid = ctx.runtime.cell_browser.grid
    for i in range(grid.count()):
        fit = getattr(grid.itemAt(i).widget(), "fit_width", None)
        if fit is not None:
            fit(room)
    grid.invalidate()


def on_page_finished(ctx, payload: dict) -> None:
    if payload.get("gen") != (ctx.runtime.cell_browser.gen or 0):
        return
    unshown = ctx.runtime.cell_browser.state.unshown
    for sentence, n in (payload.get("unshown") or {}).items():
        unshown[sentence] = unshown.get(sentence, 0) + int(n)
    for channel, numbers in (payload.get("gaps") or {}).items():
        ctx.runtime.cell_browser.state.gaps.setdefault(channel, set()).update(numbers)
    if payload.get("flat_refused"):
        ctx.runtime.cell_browser.state.flat_failed = True
    if payload.get("flat_divided"):
        ctx.runtime.cell_browser.state.flat_applied = True
    ctx.runtime.cell_browser.state.flat_estimating = False
    _update_count(ctx)
    # Clear the "Loading cells…" status the busy-flag set — a finished page must
    # not leave the status bar stuck mid-load. (``_set_apply_busy(False)`` only
    # re-enables the buttons; it deliberately doesn't touch the status so it can't
    # clobber the empty-gallery hint on the no-cells path, which never gets here.)
    st = ctx.runtime.cell_browser.state
    # The same sentence as the count label, so the two cannot disagree about the total.
    # A note that arrived while the page was drawing (a removed row, ``say_note``) is said after the count, once.
    note, st.pending_note = st.pending_note, ""
    _set_status(ctx, count_text(st) + "." + (" " + note if note else ""))
    st.loading_page = False
    refresh_controls(ctx)
    _set_apply_busy(ctx, False)


def _empty_gallery_hint(st) -> str:
    """Name the most likely reason the filtered set is empty (and the fix)."""
    if getattr(st, "scatter_gate_mode", False):
        return ("No cells in the scatter gate — draw or adjust a gate on the "
                "Scatter Plot, or set Source back to Criteria.")
    if getattr(st, "saved_cells", None):
        return (f"None of the cells saved as “{st.saved_cells}” are in the loaded wells at "
                "the chosen timepoints and fields — or all of them are in wells segmented "
                "again since the set was saved.")
    if st.timepoints == []:
        return "No timepoints selected — click Timepoints to choose which to show."
    if st.fovs == []:
        return "No FOVs selected — click FOVs to choose which to show."
    return "No cells match the current filters — relax the criteria above."


def cell_browser_sync_scatter_gates(ctx) -> None:
    """Re-collect the gallery from the active scatter gate(s) when gate-source
    mode is on and the Cell Browser is visible — the live half of the
    Scatter ⇄ Cell Browser brushing (N1). Wired from the scatter gating module's
    ``_notify_gates_changed`` via ``ctx.runtime.cell_browser.gates_changed_cb``; a no-op
    when the mode is off or the tab isn't on screen (so it costs nothing in the
    common case)."""
    st = getattr(ctx.runtime.cell_browser, "state", None)
    if st is None or not getattr(st, "scatter_gate_mode", False):
        return
    from review.core.tab_controller import is_tab_visible
    if not is_tab_visible(ctx, "Cell Browser"):
        return
    apply_filters(ctx, live_sync=True)


def _set_apply_busy(ctx, busy: bool) -> None:
    """Disable the Apply button + signal progress while the worker composes a
    page, so a click gives immediate feedback instead of a frozen-looking grid."""
    btn = getattr(ctx.runtime.cell_browser, "apply_btn", None)
    if btn is not None and shiboken6.isValid(btn):          # a page torn down while its last page composed has no buttons
        btn.setEnabled(not busy)
        btn.setText("Loading…" if busy else "Apply filters")
    gen_btn = getattr(ctx.runtime.cell_browser, "generate_btn", None)
    if gen_btn is not None and shiboken6.isValid(gen_btn):
        gen_btn.setEnabled(not busy)
        gen_btn.setText("Loading…" if busy else "Generate")
    if busy:
        _set_status(ctx, "Loading cells…")


def is_focused(ctx, desc) -> bool:
    """Whether *desc* is the app's focused cell (``review/core/cell_focus.py``), however it was focused: a tile here, a plot,
    the Segmentation page or the 3-D view."""
    from review.core.cell_focus import focused_cell, same_frame

    cell = focused_cell(ctx)
    if cell is None:
        return False
    try:
        nid = int(float(desc.nucleus_id))
    except (TypeError, ValueError):
        return False
    return nid == cell.nucleus_id and same_frame(cell, desc.well, desc.fov, desc.tp_token)


def ring_focused(ctx) -> int:
    """Ring the focused cell's tile (and un-ring the one that was): the ``focused`` property the theme's ``#CellThumb`` rule
    draws an accent border for. Called on ``focused_cell_changed``, so a cell selected anywhere is marked here, which makes the
    Cell Browser two-way with the plots and the 3-D view. Returns how many tiles are ringed."""
    grid = getattr(ctx.runtime.cell_browser, "grid", None)
    if grid is None or not shiboken6.isValid(grid):
        return 0
    host = grid.parentWidget()
    ringed = 0
    # Every kind of tile *Tiles show* can draw: the Centre plane thumbnail and the Planes strip / Side view tiles.
    kinds = (_CellThumb, StripTileWidget, SideTileWidget)
    thumbs = [thumb for kind in kinds for thumb in host.findChildren(kind)] if host is not None else []
    for thumb in thumbs:
        on = is_focused(ctx, thumb.desc)
        ringed += int(on)
        if bool(thumb.property("focused")) != on:
            thumb.setProperty("focused", on)
            thumb.style().unpolish(thumb)
            thumb.style().polish(thumb)
    return ringed


def on_cell_clicked(ctx, desc) -> None:
    """Highlight the clicked cell in the Segmentation view (mirrors the
    Review-CSV jump-to-image navigation)."""
    try:
        show_in_segmentation(ctx, desc.well, desc.fov, desc.tp_token,
                             desc.nucleus_id)
    except Exception as exc:
        _logger.exception("cell_browser: navigate-to-segmentation failed")
        _set_status(ctx, f"Could not open cell in Segmentation: {exc}")


# ── helpers ──────────────────────────────────────────────────────────────────

LEAF = "Cell Browser"
NO_CELL_RIGHT_CLICK = "No cell selected. Right-click a tile and choose Inspect cell to see it here."
NO_CELL_PRESS = "No cell selected. Press Inspect cell to see the focused cell here."


def _can_right_click_a_tile(ctx) -> bool:
    """Only the *Centre plane* tile has the right-click menu, and the gallery on screen is drawn in the applied mode. A phone
    has no ordinary right-click."""
    if on_phone():
        return False
    grid = getattr(ctx.runtime.cell_browser, "grid", None)
    return grid is not None and grid.count() > 0 and ctx.runtime.cell_browser.state.tile_mode == CENTRE


def _detail_can_be_filled(ctx) -> bool:
    """Whether a tile's menu or the band's *Inspect cell* would open the Cell Inspector as the page stands."""
    return bool(ctx.features.query("cell_inspector.can_inspect", ctx, default=False)) and (
        _can_right_click_a_tile(ctx) or focused_cell(ctx) is not None)


def declare_detail_hint(ctx=None, owner=None) -> None:
    """Declare the empty tab's words; with the page's widget, ask again when phone layout turns on or off."""
    if owner is not None:
        follow(owner, lambda _on: inspector_service.sync_hint(ctx))
    inspector_service.set_detail_hint(
        LEAF, lambda ctx: NO_CELL_RIGHT_CLICK if _can_right_click_a_tile(ctx) else NO_CELL_PRESS,
        when=_detail_can_be_filled)


def refresh_controls(ctx) -> None:
    """Re-read the page's spec controls from the state (``ui.controls.binding.Binder``)."""
    binder = getattr(ctx.runtime.cell_browser, "binder", None)
    if binder is not None:
        binder.refresh()


def _sync_empty_state(ctx) -> None:
    """Re-evaluate this tab's reason after its own gallery state changed.

    The reason reads ``state.cells``, which only this feature writes, so none of
    the app-wide refresh triggers fire when Generate fills or empties it.
    """
    from review.core.ui_helpers import refresh_empty_state_pages
    try:
        refresh_empty_state_pages(ctx.window)
    except Exception:
        swallowed()


def redraw_outlines(ctx, well: str) -> None:
    """A saved or withdrawn mask edit of *well*: collect the gallery's cells again and compose the loaded thumbnails
    again, so the cells are the edited well's and their outlines are the edited cells'.

    The gallery cuts each thumbnail from the label image as it stood when the worker composed it, and lists the cells
    the well's rows held then, so an edit made afterwards (a cell erased, or its erasure withdrawn) shows only on a new
    Generate. This collects with the criteria, pickers, sort and source of the last Generate (the cell collection reads
    the held frame, which the landing has already replaced), keeps as many tiles loaded as the list's change in length
    allows, and asks the worker for them in one batch under a new generation so a page still being composed is dropped.
    Nothing is done for a gallery not built, one never generated, or one whose source wells do not include *well*.
    The gallery may be empty (its last cell was just erased): that is what brings a withdrawn erase back.
    """
    cb = ctx.runtime.cell_browser
    st = cb.state
    if getattr(cb, "grid", None) is None or getattr(cb, "loader", None) is None:
        return
    if not (st.generated or st.loaded > 0) or well not in gallery_source_wells(ctx, st):
        return
    old = st.cells
    cells = collect_cells(ctx, st.criteria, st.timepoints, st.fovs, st.sort_keys, live_sync=True)
    kept = cells[:MAX_TOTAL]
    loaded = _loaded_after_recollect(old, kept, st.loaded, st.page_size)
    shown = kept[:loaded]
    flat: dict = {}
    if shown:
        # The flat field is asked for before anything is changed or cleared: while it is being built the tiles and cells on
        # the page stay, with what the count line says of them, and the line adds that the page is waiting (``_flat_ready``
        # redraws then, collecting again).
        failed_before, st.flat_failed = st.flat_failed, False
        held = flat_plans(ctx, shown, lambda: redraw_outlines(ctx, well), REDRAW)
        if held is None:
            st.flat_failed = failed_before
            _update_count(ctx)
            return
        flat = held
    st.n_matched = len(cells)
    st.generated_wells |= {c.well for c in cells}
    st.cells = kept
    st.loaded = loaded
    cb.gen = (cb.gen or 0) + 1
    st.unshown = {}             # the batch below re-reports every blank tile; counts from the last pass would double
    _clear_grid(ctx)
    st.side_lines = {}
    st.gaps = {}
    st.flat_applied = False     # the whole gallery is composed again, and says again what it was (flat_plans set flat_failed)
    st.flat_estimating = _estimates_a_field(flat)
    _update_count(ctx)
    if not shown:
        # Nothing to compose, so no page is coming to re-enable the buttons or to say why the grid is empty.
        st.loading_page = False
        _set_apply_busy(ctx, False)
        _set_status(ctx, rows_note(ctx, st, None) or _empty_gallery_hint(st))
        _sync_empty_state(ctx)
        return
    cb.loader.load_page(shown, 0, list(st.channels_on), st.show_boundaries, cb.gen, use_tophat=st.use_tophat,
                        tile_mode=st.tile_mode, fit_px=THUMB_PX, flat=flat)
    st.loading_page = True
    _update_count(ctx)          # the line says again what the tiles being composed are (a wait it said is over)


#: What a page held for a flat-field build does when the build ends (``st.flat_waiting``'s keys), in the order they run.
LOAD_NEXT, REDRAW = "load_next", "redraw"


def flat_plans(ctx, cells, resume, kind: str = LOAD_NEXT) -> dict | None:
    """The flat-field a page of strips or side views divides out of each raw plane, ``{(well, timepoint, channel): (field,
    estimate)}`` (``{}`` when nothing is divided), found on the UI thread because building the field is the XY image's own
    (``review_image.collect.flatfield_for_strips``, which the side views use too). Only the flat-field Stage, only raw planes, only
    the strip and side-view tiles: a Centre plane tile is the image the page asks for as before.

    ``None`` while a field is still being built: the page is held and *resume* runs when the build ends, so no tile is drawn
    undivided and unsaid. ``st.flat_waiting`` keeps the dataset generation the page was held for and one *resume* per *kind*
    (:data:`LOAD_NEXT`, :data:`REDRAW`), so a Load next held while a mask edit asks for a redraw is not dropped (``_flat_ready``). A field that cannot be built sets ``st.flat_failed`` (as does a field the loader
    could not divide out, ``flat_refused``), and a page the loader divided sets ``st.flat_applied`` (``flat_divided``); the count
    line says both, and both stay set for the gallery (only Generate and a redraw of every tile clear them), since the tiles they
    describe stay on the page. The Stage is the one frozen at Generate (``st.divide_flat``)."""
    st = ctx.runtime.cell_browser.state
    if st.tile_mode == CENTRE or st.use_tophat or not st.divide_flat:
        return {}
    plans: dict = {}
    pending = False
    for well, tp in sorted({(c.well, str(c.tp_token)) for c in cells}):
        for channel in st.channels_on:
            token, field, estimate, wait = flatfield_for_strips(ctx, channel, tp, well, lambda: _flat_ready(ctx), owner="cell_browser")
            pending = pending or wait
            if field is not None or estimate:
                plans[(well, tp, channel)] = (field, estimate)
            elif token and token[0] == "field" and not wait:
                st.flat_failed = True
    if pending:
        # Kept with the dataset it was held for: a build a dataset load drops still calls back, and this page is the old one's.
        generation = ctx.state.review_image.flatfield_generation
        held = st.flat_waiting
        resumes = held[1] if held is not None and held[0] == generation else {}
        st.flat_waiting = (generation, {**resumes, kind: resume})
        return None
    return plans


def _estimates_a_field(plans: dict) -> bool:
    """Whether a page's flat-field plan estimates a field on the loader thread (the ``gaussian`` method: each field's one field
    from the mean of its planes, Q209), which the count line says while the page loads, with what it costs
    (:data:`FLAT_ESTIMATING`)."""
    return any(estimate for _field, estimate in plans.values())


def _flat_ready(ctx) -> None:
    """A flat-field build a page waited for ended: run what was held, unless a dataset load came in between (the build ends then
    too, ``review_image.collect.flatfield_field_async``), when the held page is the old dataset's and is dropped.

    Each kind runs once, Load next before a redraw: Load next advances the gallery and starts its page, and the redraw then
    composes every tile shown under a new generation (which drops the page Load next started and composes its cells too, with
    the mask as it stands then), so both asks are met with one composition of each tile. One resume per kind is all that
    matters: Load next held twice asks for the same next page (nothing advanced while it was held), and a redraw composes the
    whole gallery with every edit saved by the time it runs. A resume that finds a field still building holds itself again."""
    st = ctx.runtime.cell_browser.state
    held, st.flat_waiting = st.flat_waiting, None
    if held is None:
        return
    generation, resumes = held
    if generation != ctx.state.review_image.flatfield_generation:
        _update_count(ctx)
        return
    for kind in (LOAD_NEXT, REDRAW):
        if kind in resumes:
            resumes[kind]()


def _cell_identity(c) -> tuple:
    return (c.well, c.fov, c.tp_token, str(c.nucleus_id))


def _loaded_after_recollect(old_cells, cells, loaded: int, page_size: int) -> int:
    """How many of the re-collected *cells* are loaded: the old count, changed only by the cells that left or joined
    the gallery. A cell on screen that is no longer listed takes a tile away; a cell newly listed at a position inside
    the old count adds one. A cell that merely moved (a reshape under a measurement sort) changes nothing, so a
    re-sorted list never composes more tiles than were on screen. A gallery with no tile (emptied by an erase), or one
    left with none, shows a first page of what is listed."""
    old_ids = [_cell_identity(c) for c in old_cells]
    new_ids = [_cell_identity(c) for c in cells]
    now = set(new_ids)
    before = set(old_ids)
    gone = sum(1 for i in old_ids[:loaded] if i not in now)
    joined = sum(1 for pos, i in enumerate(new_ids) if pos < loaded and i not in before)
    count = min(len(cells), loaded - gone + joined) if loaded else 0
    return count if count > 0 else min(len(cells), page_size)


def _clear_grid(ctx) -> None:
    grid = getattr(ctx.runtime.cell_browser, "grid", None)
    if grid is None:
        return
    while grid.count():
        item = grid.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()
    inspector_service.sync_hint(ctx)            # no tile is left to right-click


def _update_count(ctx) -> None:
    refresh_controls(ctx)       # what is left to load is what "Load next" offers
    lbl = getattr(ctx.runtime.cell_browser, "count_label", None)
    if lbl is None or not shiboken6.isValid(lbl):      # the page was torn down while its last tiles were composed
        return
    st = ctx.runtime.cell_browser.state
    # The tiles note says the tiles are each cell's centre plane (or the measured image): true of a Centre plane tile only, so a
    # strip or side-view gallery says what its tiles are instead (``_tile_mode_suffix``) and not that.
    note = _tiles_note_line(ctx) if st.tile_mode == CENTRE else ""
    lbl.setText(count_text(st) + _edit_notice_suffix(ctx, st) + _tile_mode_suffix(st) + note + _unshown_lines(st))


def _edit_notice_suffix(ctx, st) -> str:
    """The saved mask edits of the wells whose cells the gallery shows, in the plots' words
    (``mask_source.edit_notice``), after the count; ``""`` when none is edited. The gallery cuts each thumbnail from
    the edited label image, so a count that did not say so would read as the run's own cells."""
    from review.data.mask_source import edit_notice_line

    wells = {getattr(c, "well", None) for c in st.cells[:st.loaded]}
    if not wells and st.generated:                  # an emptied gallery still says which edit emptied it
        wells = set(st.generated_wells)
    notice = edit_notice_line(ctx, sorted(w for w in wells if w))
    return f"  ·  {notice}" if notice else ""


def _unshown_lines(st) -> str:
    """One line per reason a tile was left blank: ``3 tiles not shown: No best-focus plane is recorded for this field.``"""
    return "".join(f"\n{n} {'tile' if n == 1 else 'tiles'} not shown: {sentence}"
                   for sentence, n in (getattr(st, "unshown", None) or {}).items())


def _tiles_note_line(ctx) -> str:
    """Under the count, on a stack dataset: that the tiles are the measured image, and which (``""`` for 2-D)."""
    from review.domain.z_view import tiles_note
    from review.data.dataset_dims import source_planes

    info = getattr(getattr(getattr(ctx, "state", None), "dataset", None), "pipeline_info", None) or {}
    dataset = getattr(getattr(ctx, "state", None), "dataset", None)
    note = tiles_note(info.get("z"), *source_planes(ctx), wells=dict(getattr(dataset, "well_paths", None) or {}))
    return f"\n{note}" if note else ""


#: Said under the count while the gallery shows strips.
STRIP_NOTE = "each tile shows the planes the cell occupies, plus one either side."


#: Said after the count while a page is held until the flat field it divides out has been built.
FLAT_WAITING = "Waiting for the flat field…"

#: What estimating a field's one flat field from the mean of its planes (the ``gaussian`` method, the run's own rule for a
#: whole-volume run: ``pipeline.zstack_volume._gaussian_fields``, Q209) costs the loader for one channel of one field: measured at
#: 1.0 s (0.97 to 1.00 s over two runs, 64 MiB above the decoded stack at peak) on 11 planes of 2,048 x 2,048 uint16 on a
#: four-CPU container (``review.domain.side_views.gaussian_field``).
GAUSSIAN_SECONDS_PER_FIELD = 1

#: Said after the count while a page whose fields each estimate their flat field loads.
FLAT_ESTIMATING = (f"Estimating each field's flat field from the mean of its planes: about {GAUSSIAN_SECONDS_PER_FIELD} s "
                   "a field and channel.")

#: Said after the count when the flat-field the tiles should divide out could not be built.
FLAT_FAILED = "The flat-field could not be built: the tiles show the raw planes."

#: Said after the count when the strips or side views are divided by the flat field (the Segmentation page's Stage, frozen at
#: Generate): a Centre plane tile is not, so the reader must be told the two pictures differ.
FLAT_APPLIED = "Each plane is divided by the flat field, as on the Segmentation page's Flat-field Stage."


def _tile_mode_suffix(st) -> str:
    """What a Planes strip or Side view tile is, after the count on its line (as the edit notice is, so the count label does not
    grow a line: it sits in a control band one row high): for strips, which planes; for side views, the Z stretch when every
    tile of the page shares one (``tiles_compute.shared_stretch``; else each tile prints its own ``×N``)."""
    if st.tile_mode == CENTRE:
        return ""
    parts = [STRIP_NOTE] if st.tile_mode == PLANES else [" · ".join(shared_stretch(list(st.side_lines.values())))]
    if st.flat_waiting is not None:
        parts.append(FLAT_WAITING)
    if st.flat_estimating:
        parts.append(FLAT_ESTIMATING)
    if st.flat_applied:
        parts.append(FLAT_APPLIED)
    if st.flat_failed:
        parts.append(FLAT_FAILED)
    parts = [part for part in parts if part]
    parts.extend(gap_sentences(st.gaps))        # a channel with no image on some planes: those squares are black, and said
    return "".join(f"  ·  {part}" for part in parts)


def count_text(st) -> str:
    """The count label: what is shown, of what was kept, of what matched.

    The gallery keeps the first ``MAX_TOTAL`` matching cells in sort order — a
    ranking, not a sample — and the label used to name that kept length as the
    total, so 5,000 of 80,000 matches read as 5,000 matches.
    """
    kept = len(st.cells)
    matched = max(int(getattr(st, "n_matched", 0) or 0), kept)
    if matched > kept:
        return f"Showing {st.loaded} / {kept} cells (the first {kept:,} of {matched:,} matching, in sort order)"
    return f"Showing {st.loaded} / {kept} cells"


def rows_note(ctx, st, removed: dict | None) -> str:
    """The one status line about the rows: the criteria removals, then user ruling Q195's sentence per criterion on a
    column no gallery well has, then the sort removals.

    Q195 explains an empty gallery, so it is judged on what was collected: the criteria the last collect applied
    (``st.criteria``, empty until a Generate, so a page opened before any Generate says nothing), only while that
    collect left no cells (a gallery still showing cells is not empty, whatever the selection is now), and only with
    the Source on Criteria (a gate or a saved set ignores the criteria)."""
    removed = removed or {}
    absent: list[str] = []
    if not st.cells and not st.scatter_gate_mode and not st.saved_cells:
        absent = [no_match_sentence(label) for label in absent_criteria(ctx, st.criteria)]
    return " ".join([*removed.get("criteria_rows", ()), *absent, *removed.get("sort_rows", ())])


def say_note(ctx, note: str) -> None:
    """Put *note* on the status line now and, while a page is drawing, again after the count the finished page writes
    (``on_page_finished``), which would otherwise replace it. Held on the state, so a dataset load (a fresh state)
    drops it."""
    if not note:
        return
    _set_status(ctx, note)
    st = getattr(ctx.runtime.cell_browser, "state", None)
    if st is not None and st.loading_page:
        st.pending_note = note


def _set_status(ctx, msg: str) -> None:
    try:
        ctx.notify.set_status(msg)
    except Exception:
        swallowed()
