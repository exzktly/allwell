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
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from core.safe import swallowed
from review.features.image_browser.cell_browser.collect import (
    Criterion,
    SortKey,
    absent_criteria,
    collect_cells,
    gallery_source_wells,
    no_match_sentence,
)
from review.features.image_browser.cell_browser.state import MAX_TOTAL, THUMB_PX, CellBrowserState
from review.features.image_browser.review_image._navigate import show_in_segmentation
from util.timepoint import hours_label

_logger = logging.getLogger("review")

GRID_COLS = 6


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
        on_cell_clicked(self._ctx, self._desc)
        super().mousePressEvent(ev)


def make_cell_thumb(ctx, rgb, desc, z_token: str = "", z_note: str = "") -> QWidget:
    """Build one grid tile for a composed cell (placeholder when rgb is None). *z_token* is the tile's Z identity token on a
    whole-volume dataset (``Z:center 6/11``), added to the tooltip; ``""`` elsewhere. *z_note* is the sentence for a cell with no
    pixels on its centre plane (``cell_crop.NO_CENTRE_PIXELS_NOTE``), added under it."""
    thumb = _CellThumb(ctx, desc)
    tp = hours_label(desc.timepoint_h) if desc.timepoint_h == desc.timepoint_h else "time unknown"
    thumb.setToolTip(
        f"{desc.well}  FOV {desc.fov}  {tp}\nnucleus {desc.nucleus_id}" + (f"\n{z_token}" if z_token else "")
        + (f"\n{z_note}" if z_note else ""))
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
        cap = QLabel(f"{spot} spot" + ("" if spot == 1 else "s"), container)
        cap.setProperty("textRole", "help")
        cap.setAlignment(Qt.AlignCenter)
        col.addWidget(cap, 0, Qt.AlignHCenter)
        return container
    return thumb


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
    loader.load_page(page, start, list(st.channels_on),
                     st.show_boundaries, ctx.runtime.cell_browser.gen,
                     use_tophat=st.use_tophat)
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
    tile = make_cell_thumb(ctx, rgb, desc, payload.get("z_token", ""), payload.get("z_note", ""))
    grid = getattr(ctx.runtime.cell_browser, "grid", None)
    if grid is None or not shiboken6.isValid(grid):
        # The page that asked for this tile was torn down while the worker composed it (a rebuild, or the window
        # closing): there is no grid to show it in, and the next page asks again.
        tile.deleteLater()
        return
    grid.addWidget(tile, idx // GRID_COLS, idx % GRID_COLS)


def on_page_finished(ctx, payload: dict) -> None:
    if payload.get("gen") != (ctx.runtime.cell_browser.gen or 0):
        return
    unshown = ctx.runtime.cell_browser.state.unshown
    for sentence, n in (payload.get("unshown") or {}).items():
        unshown[sentence] = unshown.get(sentence, 0) + int(n)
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
    if btn is not None:
        btn.setEnabled(not busy)
        btn.setText("Loading…" if busy else "Apply filters")
    gen_btn = getattr(ctx.runtime.cell_browser, "generate_btn", None)
    if gen_btn is not None:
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
    for thumb in (host.findChildren(_CellThumb) if host is not None else []):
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

def rgb_to_pixmap(rgb) -> QPixmap:
    """Convert an HxWx3 uint8 array to a QPixmap (copies the buffer)."""
    import numpy as np
    a = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w = a.shape[:2]
    img = QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(img)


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
    st.n_matched = len(cells)
    st.generated_wells |= {c.well for c in cells}
    st.cells = cells[:MAX_TOTAL]
    st.loaded = _loaded_after_recollect(old, st.cells, st.loaded, st.page_size)
    shown = st.cells[:st.loaded]
    cb.gen = (cb.gen or 0) + 1
    st.unshown = {}             # the batch below re-reports every blank tile; counts from the last pass would double
    _clear_grid(ctx)
    _update_count(ctx)
    if not shown:
        # Nothing to compose, so no page is coming to re-enable the buttons or to say why the grid is empty.
        st.loading_page = False
        _set_apply_busy(ctx, False)
        _set_status(ctx, rows_note(ctx, st, None) or _empty_gallery_hint(st))
        _sync_empty_state(ctx)
        return
    cb.loader.load_page(shown, 0, list(st.channels_on), st.show_boundaries, cb.gen, use_tophat=st.use_tophat)
    st.loading_page = True
    refresh_controls(ctx)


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


def _update_count(ctx) -> None:
    refresh_controls(ctx)       # what is left to load is what "Load next" offers
    lbl = getattr(ctx.runtime.cell_browser, "count_label", None)
    if lbl is None or not shiboken6.isValid(lbl):      # the page was torn down while its last tiles were composed
        return
    st = ctx.runtime.cell_browser.state
    lbl.setText(count_text(st) + _edit_notice_suffix(ctx, st) + _tiles_note_line(ctx)
                + _unshown_lines(st))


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
