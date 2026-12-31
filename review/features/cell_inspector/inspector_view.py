"""The inspector card: the figure (:func:`~review.features.cell_inspector.renderer.draw_inspector`) with the controls round it.

One card per Review window, lent to the inspector's **Detail** tab (``review.core.inspector_service.show_detail``), so it replaces
what the tab held (the Scatter popup, the track viewer) and *Back* puts that back, lent the way it was. It follows the app's one
focused cell (``review.core.focus_state``, Q203): while it is the Detail tab's, focusing another cell on Segmentation, in the Cell
Browser or along the card's track shows that cell, read at the page's Stage and brightness as they are then, with the channel list
of the open dataset. A pick on the Scatter Plot is the exception: it shows the Scatter popup on the Detail tab in the card's place,
as it always has, and the popup's *Inspect cell* brings the card back on that cell.

**Read only while shown (Q208).** A focus that arrives while the card is not on screen (another tab of the inspector, the
inspector closed) is remembered and read when the card is shown again; a focus is read one event-loop turn after it arrives, so
the pick that also takes the Detail tab (the Scatter popup) has done so first and nothing is read for a card that is no longer
shown.

**Following the page (Q203).** While the card is the Detail tab's, it also follows the page's Stage, the channel's shared
brightness window and the dataset's channel list: a change to the Stage or the channel list reads the cell again, and a
change to the window draws the crop again in it (the crop is the cell's own, so no field is read for that; while a read
is on its way the change only moves the window it lands in, so dragging the page's brightness never restarts a read). The window has a
dozen writers across the Image Browser, the Scatter popup and the Cell Browser and none of them announces it, so the card
compares what it asked for with the page every ``review.core.page_follow.FOLLOW_MS`` while it is visible (three small values; no read unless one
moved) rather than depending on each writer remembering to tell it. A picture records the Stage and window it was *read at*
(``worker.Loaded.stage``, ``CellData.window``), never the page's at the moment of saving.

**Off the GUI thread.** A cell is read, meshed and its neighbours meshed on a worker (``worker.load``); a result for a cell that
is no longer the one asked for is dropped (``state.request``). Turning the surface only changes the view angle and draws again;
while a drag turns it the neighbours' wireframes are hidden, and drawn again when the drag ends. The neighbours are meshed only
while *Show neighbours* is on, and a track read for one cell is kept for the steps along it.

**Phone.** The card declares its form to ``widgets.form_registry``; ``_card_phone`` gives it: the surface turns by the buttons
only (no drag), the sheet scrolls the card (no scroll inside it) and the one-glyph buttons are at least the touch floor wide.
The rows of buttons are ``OverflowRow``\\ s and never scroll sideways.
"""

from __future__ import annotations

import logging
import math
import weakref

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QScrollArea, QVBoxLayout, QWidget

from review.core.focus_state import FocusedCell
from review.core.page_follow import follow_timer
from review.features.cell_inspector import _card_phone, collect, controls, renderer, worker
from review.features.cell_inspector import inspector_compute as ic
from ui import buttons, theme
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, render_rows
from widgets import form_registry
from widgets.canvas import make_canvas, pin_min_height
from widgets.overflow_row import OverflowRow

_logger = logging.getLogger(__name__)

#: The Saved Plots record's tab: the one name a saved inspector is filed under and restored and drawn by.
TAB = "Cell Inspector"
#: The figure's first height in inches, before a cell is drawn (each drawing sets its own, ``renderer.figure_height_in``).
FIG_H_IN = 9.0
#: Degrees a rotate button turns the surface, and degrees of turn per pixel dragged.
STEP_DEG = 45.0
DRAG_DEG_PER_PX = 0.8

ROTATE_LEFT = "Rotate left 45°"
ROTATE_RIGHT = "Rotate right 45°"
RESET_VIEW = "Reset view"
SHOW_NEIGHBOURS = controls.SHOW_NEIGHBOURS
SHOW_IN_SCATTER = "Show in Scatter Plot"
READING = "Reading the cell…"
#: Why *Save to Saved Plots* / *Show in Scatter Plot* are not offered at a moment (their tooltip while disabled).
NOTHING_TO_SAVE = "Nothing to save yet: the cell is not drawn."
NO_CELL_SHOWN = "No cell is shown."
PREVIOUS = "Previous timepoint"
NEXT = "Next timepoint"


class CellInspectorCard(QWidget):
    """The card on the Detail tab."""

    def __init__(self, parent, ctx) -> None:
        super().__init__(parent)
        self.ctx = ctx
        # Stepping along the track focuses another cell, which moves the figure's ring: no "does not change the figure".
        from review.core import inspector_service

        self.setProperty(inspector_service.NO_DETAIL_NOTE, True)
        self.cell: FocusedCell | None = None
        self._loaded: worker.Loaded | None = None
        self._drawn: dict | None = None
        self._bridge = None
        self._buttons_only = False
        self._drag_from: tuple[float, float] | None = None
        #: What the Detail tab held before the card replaced it, where *Back* returns, and whether it was lent with ``fill``.
        self.replaced: QWidget | None = None
        self._replaced_fill = False
        #: A track step onto a timepoint with no cell: its sentence, shown until the next step.
        self._gap: str = ""
        #: ``(frames, ends_early)`` of the track on show (``worker.track_of``), kept across the steps along it.
        self._track: tuple | None = None
        #: ``(stage, channels, window)`` of the page when the cell on show was last asked for (:meth:`_page_view`); a window
        #: change while the read is on its way moves only the window here, and the read lands in it (:meth:`_landed`).
        self._asked: tuple | None = None
        #: ``((well, fov, tp, channel), ImgRef | None)``: the raw stack the flat-field Stage's field is built from, found on a
        #: worker once per cell and channel (``collect.raw_ref``), so the card asks the page's one field of that stack (Q209).
        self._raw: tuple | None = None
        #: A focused cell not read yet because the card was not on show when it arrived (:meth:`_on_focus`).
        self._pending: FocusedCell | None = None
        self._build_ui()
        self._follow = follow_timer(self, self._follow_the_page)
        form_registry.register(self, self._apply_phone, adapt_on_register=True)
        self._follow_the_app()

    # ── layout ──────────────────────────────────────────────────────────────

    @property
    def st(self):
        return self.ctx.state.cell_inspector

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(theme.Spacing.sm, theme.Spacing.xs, theme.Spacing.sm, theme.Spacing.sm)
        top = OverflowRow(self)
        self.back_btn = buttons.default(ic.BACK)
        self.back_btn.clicked.connect(self._back)
        top.add(self.back_btn)
        top.set_offered(self.back_btn, False)
        self._top = top
        root.addWidget(top)

        # Channel and Show neighbours are specs (``controls.SPECS``) kept by one binder over the card's own store.
        self.store = controls.InspectorStore(self)
        self.binder = Binder(self.store)
        rows = ColumnRows(self, root)
        bound = render_rows(rows, [s for s in controls.SPECS if s.id == "channel"], self.binder)
        self.channel_box = bound["channel"].widget

        turn = OverflowRow(self)
        self.left_btn = buttons.default("⟲")
        self.left_btn.setToolTip(ROTATE_LEFT)
        self.left_btn.setAccessibleName(ROTATE_LEFT)
        self.left_btn.clicked.connect(lambda: self.rotate(-STEP_DEG))
        self.right_btn = buttons.default("⟳")
        self.right_btn.setToolTip(ROTATE_RIGHT)
        self.right_btn.setAccessibleName(ROTATE_RIGHT)
        self.right_btn.clicked.connect(lambda: self.rotate(STEP_DEG))
        self.reset_btn = buttons.default(RESET_VIEW)
        self.reset_btn.clicked.connect(self.reset_view)
        for w in (self.left_btn, self.right_btn, self.reset_btn):
            turn.add(w, keep=True)
        root.addWidget(turn)
        # a row of its own: in the turn row it was the first thing a narrow card folded into "⋯"
        bound = render_rows(rows, [s for s in controls.SPECS if s.id == "show_neighbours"], self.binder)
        self.neighbours_box = bound["show_neighbours"].widget
        self.binder.refresh()

        self.figure = _figure()
        self.canvas = make_canvas(self.figure)
        ratio = float(getattr(self.canvas, "device_pixel_ratio", 1.0) or 1.0)
        pin_min_height(self.canvas, math.ceil(FIG_H_IN * float(self.figure.dpi) / ratio))   # until a cell sets its own
        self.canvas.mpl_connect("button_press_event", self._on_press)
        self.canvas.mpl_connect("motion_notify_event", self._on_motion)
        self.canvas.mpl_connect("button_release_event", self._on_release)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)       # a phone form never scrolls sideways (§7.10 #4)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(self.canvas)
        self.scroll = scroll
        root.addWidget(scroll, 1)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setProperty("textRole", "help")
        root.addWidget(self.message)

        track = OverflowRow(self)
        self.prev_btn = buttons.default("‹")
        self.prev_btn.setToolTip(PREVIOUS)
        self.prev_btn.setAccessibleName(PREVIOUS)
        self.prev_btn.clicked.connect(lambda: self.step_track(-1))
        self.track_label = QLabel("")
        self.next_btn = buttons.default("›")
        self.next_btn.setToolTip(NEXT)
        self.next_btn.setAccessibleName(NEXT)
        self.next_btn.clicked.connect(lambda: self.step_track(1))
        for w in (self.prev_btn, self.track_label, self.next_btn):
            track.add(w, keep=True)
        track.setVisible(False)
        self._track_row = track
        root.addWidget(track)

        foot = OverflowRow(self)
        self.save_btn = buttons.default("Save to Saved Plots")
        self.save_btn.clicked.connect(self.save_to_gallery)
        foot.add(self.save_btn)
        if self.ctx.features.service("saved_plots.save_figure") is None:
            foot.set_offered(self.save_btn, False)
        self.scatter_btn = buttons.default(SHOW_IN_SCATTER)
        self.scatter_btn.clicked.connect(self.show_in_scatter)
        foot.add(self.scatter_btn)
        if self.ctx.features.service("scatter.show_cell") is None:
            foot.set_offered(self.scatter_btn, False)          # a build without the Scatter offers no link to it
        self._foot = foot
        root.addWidget(foot)
        self._refresh_commands()

    def _refresh_commands(self) -> None:
        """*Save to Saved Plots* only with a picture drawn, *Show in Scatter Plot* only with a cell; each says why when it is not."""
        drawn = self._loaded is not None
        self.save_btn.setEnabled(drawn)
        self.save_btn.setToolTip("" if drawn else NOTHING_TO_SAVE)
        has_cell = self.cell is not None
        self.scatter_btn.setEnabled(has_cell)
        self.scatter_btn.setToolTip("" if has_cell else NO_CELL_SHOWN)

    def glyph_buttons(self) -> tuple:
        """The buttons drawn as one glyph, which the phone form widens to the touch floor."""
        return self.left_btn, self.right_btn, self.prev_btn, self.next_btn

    def _apply_phone(self, on: bool) -> None:
        """Phone form (``_card_phone``): the surface turns by the buttons only (a swipe on it scrolls the sheet), the sheet
        scrolls the card, and the glyph buttons are touch-sized."""
        self._buttons_only = bool(on)
        _card_phone.apply(self, self._buttons_only)
        if self._loaded is not None:
            self._redraw()

    # ── following the app ───────────────────────────────────────────────────

    def _follow_the_app(self) -> None:
        """Show the focused cell while the card is the Detail tab's (Q203), and start afresh on a new dataset."""
        from core.weak_slot import connect_for_window_life

        bus = getattr(self.ctx, "bus", None)
        if bus is None:
            return
        ref = weakref.ref(self)

        def _focus(focus, *_a):
            card = ref()
            if card is not None and shiboken6.isValid(card):
                card._on_focus(getattr(focus, "cell", None))

        def _dataset(*_a):
            card = ref()
            if card is not None and shiboken6.isValid(card):
                card._on_dataset()

        connect_for_window_life(self.ctx, bus.focused_cell_changed, _focus)
        connect_for_window_life(self.ctx, bus.dataset_loaded, _dataset)

    def showEvent(self, event) -> None:  # Qt override
        super().showEvent(event)
        self._follow.start()
        if self._pending is not None and self._pending != self.cell:
            self.show_cell(self._pending)       # a focus that arrived while the card was hidden
        else:
            self._follow_the_page()             # what changed while it was hidden

    def hideEvent(self, event) -> None:  # Qt override
        self._follow.stop()
        super().hideEvent(event)

    def _page_view(self) -> tuple:
        """``(stage, channels, window)``: the page's Stage, the dataset's channels and the chosen channel's shared window now."""
        from review.data.cell_crop import popup_channels

        ctx = self.ctx
        stage = str(getattr(ctx.state.review_image, "image_source", "raw") or "raw")
        return stage, tuple(popup_channels(ctx)), ctx.state.image_view.get_lut(self.st.channel)

    def _follow_the_page(self) -> None:
        """Read the cell again when the page's Stage or channel list moved since it was asked for, or draw it again when only
        the channel's shared window did (Q203). Nothing while the card is not the Detail tab's or shows no cell."""
        if self.cell is None or self._asked is None or not self.on_show():
            return
        stage, channels, window = self._page_view()
        asked_stage, asked_channels, asked_window = self._asked
        if channels != asked_channels:
            self._fill_channels()
        if stage != asked_stage or channels != asked_channels:
            self.reload()
        elif window != asked_window:
            self._rewindow(window)

    def _rewindow(self, window) -> None:
        """Draw the crop on show in the channel's shared *window* (``None``: its own), without reading the field again."""
        self._asked = (*self._asked[:2], window)
        loaded = self._loaded
        if loaded is None:
            return                              # still reading (or nothing to show): the read lands in this window (_landed)
        self._loaded = _in_window(loaded, window)
        self._redraw()

    def on_show(self) -> bool:
        """Whether the card is the inspector's Detail tab's widget now."""
        from review.core import inspector_service

        return self.ctx.widgets.has(inspector_service.KEY) and inspector_service.inspector(self.ctx).tabWidget("detail") is self

    def pick_is_current(self) -> bool:
        """Whether a page gets the card back (``inspector_service``): while a cell is focused, which is the cell it shows."""
        from review.core.cell_focus import focused_cell

        return focused_cell(self.ctx) is not None

    def _on_focus(self, cell: FocusedCell | None) -> None:
        """Remember the focused cell and read it a turn later, when the pick that focused it has finished with the Detail tab.
        A card off the tab remembers it too, and reads it when it is shown there again (:meth:`showEvent`)."""
        from review.data.volume_mask import is_volume

        self._pending = None                # the newest focus decides: an older one still waiting is not read
        if cell is None or cell == self.cell or not is_volume(self.ctx):
            return
        self._pending = cell
        QTimer.singleShot(0, self, self._read_pending)

    def _read_pending(self) -> None:
        """Read the remembered focus now if the card is on screen as the Detail tab's; else :meth:`showEvent` reads it."""
        if not shiboken6.isValid(self):
            return
        cell = self._pending
        if cell is None or cell == self.cell or not self.isVisible():
            return                          # hidden (a pick took the Detail tab, or another tab is up): showEvent reads it
        self.show_cell(cell)

    def _on_dataset(self) -> None:
        """A dataset was opened: nothing of the last one is shown, and the channel list is the new one's."""
        self.st.request += 1                                    # a read still on its way is for the last dataset: dropped
        self.cell, self._loaded, self._drawn, self._track, self._gap, self._asked = None, None, None, None, "", None
        self._raw, self._pending = None, None
        self.st.track_index = None
        self.figure.clear()
        self.canvas.draw_idle()
        self._fill_channels()
        self._track_row.setVisible(False)
        self._refresh_commands()
        self.message.setText("")
        self.message.setVisible(False)

    def apply_view(self, view: dict) -> None:
        """Take a saved record's channel, angle and *Show neighbours* (Saved Plots' *Restore*)."""
        if view.get("channel"):
            self.st.channel = str(view["channel"])
        for key in ("azim", "elev"):
            try:
                setattr(self.st, key, float(view[key]))
            except (KeyError, TypeError, ValueError):
                continue
        self.st.show_neighbours = bool(view.get("show_neighbours", self.st.show_neighbours))
        self.binder.refresh()

    def set_replaced(self, replaced: QWidget | None) -> None:
        """What *Back* returns to (``None``: no *Back*), with the way the Detail tab held it."""
        from review.core import inspector_service

        if replaced is not None:
            self.replaced = replaced
            self._replaced_fill = inspector_service.inspector(self.ctx).tabFilled("detail")
        elif replaced is None and not self.on_show():
            self.replaced = None
        self._top.set_offered(self.back_btn, self.replaced is not None)

    # ── showing a cell ──────────────────────────────────────────────────────

    def _fill_channels(self) -> None:
        """The open dataset's channels (``cell_crop.popup_channels``), keeping the one chosen while it is offered."""
        from review.data.cell_crop import popup_channels

        chans = popup_channels(self.ctx)
        offered = {c.lower(): c for c in chans}
        want = next((w for w in (self.st.channel, str(self.ctx.state.channel.active_image_channel or ""))
                     if w and w.lower() in offered), "")
        pick = offered[want.lower()] if want else (chans[0] if chans else "")
        self.store.channels = list(chans)
        self.st.channel = pick
        self.binder.refresh()

    def show_cell(self, cell: FocusedCell) -> None:
        """Show *cell* (the focused one): read it on a worker at the page's Stage and brightness as they are now, then draw."""
        self._top.set_offered(self.back_btn, self.replaced is not None)
        self.cell = cell
        self._pending = None
        self._gap = ""
        self._fill_channels()
        self.reload()

    def _track_for(self, cell: FocusedCell) -> tuple | None:
        """The track on show when *cell* is a step of it (a step along it needs no second read of the well's tracks)."""
        if self._track is None or not self._track[0]:
            return None
        return self._track if worker._index_in(self._track[0], cell) is not None else None

    def reload(self) -> None:
        from core.worker_bridge import run_off_thread

        if self.cell is None:
            return
        self.st.request += 1
        request = self.st.request
        cell, channel, ctx = self.cell, self.st.channel, self.ctx
        self._asked = self._page_view()
        stage, _channels, lut = self._asked
        neighbours = bool(self.st.show_neighbours)
        track = self._track_for(cell)
        if track is None:
            self._track = None              # another cell than the track's: its own is read with it
        self._loaded = None
        self._gap = ""                      # the cell on show is read again: the stepper is back on its own frame
        self._refresh_commands()
        self.message.setText(READING)
        self.message.setVisible(True)
        flat = None
        if stage == "flatfield":
            key = (cell.well, cell.fov, cell.tp, str(channel).lower())
            if self._raw is None or self._raw[0] != key:
                self._find_raw(request, key)
                return                      # the raw stack is being found on a worker; _raw_found asks again
            flat, pending = collect.flat_for(ctx, cell, channel, self._raw[1], lambda: self._flat_ready(request))
            if pending:
                return                      # the page's field is being built; _flat_ready asks again when it lands

        def _done(result, _request=request):
            if _request != self.st.request or not shiboken6.isValid(self):
                return                      # another cell was asked for while this one was read
            self._landed(result)

        def _failed(text, _request=request):
            if _request != self.st.request or not shiboken6.isValid(self):
                return
            _logger.debug("cell inspector: read failed: %s", text)
            self._landed(f"The cell could not be read: {text}")

        self._bridge = run_off_thread(
            lambda: worker.load(ctx, cell, channel, stage=stage, flat=flat, neighbours=neighbours, track=track, lut=lut),
            on_done=_done, on_failed=_failed)

    def _find_raw(self, request: int, key: tuple) -> None:
        """Find the cell's raw stack (``collect.raw_ref``, a scan of the well's files) on a worker, then read the cell again."""
        from core.worker_bridge import run_off_thread

        cell, channel, ctx = self.cell, self.st.channel, self.ctx

        def _found(ref, _request=request):
            if _request == self.st.request and shiboken6.isValid(self):
                self._raw = (key, ref)
                self.reload()

        def _failed(text, _request=request):
            if _request == self.st.request and shiboken6.isValid(self):
                self._landed(f"The cell could not be read: {text}")

        self._bridge = run_off_thread(lambda: collect.raw_ref(ctx, cell, channel), on_done=_found, on_failed=_failed)

    def _flat_ready(self, request: int) -> None:
        if request == self.st.request and shiboken6.isValid(self):
            self.reload()

    def _landed(self, result) -> None:
        if isinstance(result, str):
            # nothing to draw; the track row stays (when this was a step along it) so the user can step back
            self._loaded = None
            self._drawn = None
            self.figure.clear()
            self.canvas.draw_idle()
            self.message.setText(result[:1].upper() + result[1:] if result else result)
            self._refresh_track()
            self._refresh_commands()
            return
        if self._asked is not None and self._asked[2] != result.lut:
            result = _in_window(result, self._asked[2])     # the page's window moved while the cell was read
        self._loaded = result
        self._track = (result.track, result.ends_early) if result.track else None
        self.st.track_index = result.track_index
        if result.data.note == collect.FLATFIELD_FAILED:
            self.ctx.notify.set_status(collect.FLATFIELD_FAILED)   # drawn, but not as the Stage asked: the status line says so too
        self._show_standing()
        self._redraw()
        self._refresh_track()
        self._refresh_commands()

    def _standing(self) -> str:
        """What the card's line says for as long as the picture on show stands: its shortfalls (a flat field that could not be
        built, a cell the run's table has no row for), ``""`` when it has none."""
        loaded = self._loaded
        if loaded is None:
            return ""
        said = [collect.FLATFIELD_FAILED] if loaded.data.note == collect.FLATFIELD_FAILED else []
        if not loaded.data.row:
            said.append(ic.NO_RUN_ROW)
        return "\n".join(said)

    def _show_standing(self) -> None:
        said = self._standing()
        self.message.setText(said)
        self.message.setVisible(bool(said))

    # ── drawing ─────────────────────────────────────────────────────────────

    def inputs(self) -> renderer.InspectorInputs | None:
        loaded = self._loaded
        if loaded is None:
            return None
        lines = []
        frames, ends_early = self._track or (None, False)
        if self._gap:
            lines.append(self._gap)
        elif frames and ends_early and self.st.track_index == len(frames) - 1:
            lines.append(ic.TRACK_ENDS.format(tp=frames[-1][1]))
        return renderer.InspectorInputs(
            data=loaded.data, mesh=loaded.mesh, neighbours=loaded.neighbours, left_out=loaded.left_out,
            show_neighbours=self.st.show_neighbours, azim=self.st.azim, elev=self.st.elev,
            buttons_only=self._buttons_only, phone=self._buttons_only, track_lines=tuple(lines), show_hint=True)

    def _redraw(self) -> None:
        inp = self.inputs()
        if inp is None:
            return
        self._drawn = renderer.draw_inspector(self.figure, inp)
        self._fit_height(self._drawn["height_in"])
        self.canvas.draw_idle()

    def _fit_height(self, height_in: float) -> None:
        """Pin the canvas to the drawing's height at the figure's resolution, so the numbers row's last line is on it."""
        ratio = float(getattr(self.canvas, "device_pixel_ratio", 1.0) or 1.0)
        pin_min_height(self.canvas, math.ceil(height_in * float(self.figure.dpi) / ratio))
        _card_phone.fit_scroll(self, self._buttons_only)

    def rotate(self, degrees: float) -> None:
        """Turn the surface by *degrees* about the vertical axis and draw again."""
        self.st.azim = (self.st.azim + degrees + 180.0) % 360.0 - 180.0
        self._turn()

    def reset_view(self) -> None:
        self.st.reset_view()
        self._turn()

    def _turn(self) -> None:
        ax = (self._drawn or {}).get("surface")
        if ax is None:
            return
        ax.view_init(elev=self.st.elev, azim=self.st.azim)
        self.canvas.draw_idle()

    def neighbours_chosen(self, on: bool) -> None:
        """*Show neighbours* turned on or off (the store's write)."""
        self.st.show_neighbours = bool(on)
        if on and self._loaded is not None and not self._loaded.with_neighbours:
            self.reload()                   # read without them: mesh them now
        else:
            self._redraw()

    def channel_chosen(self, channel: str) -> None:
        """A channel chosen in the pop-up (the store's write): read the cell again in it."""
        self.st.channel = channel
        self.reload()

    # ── dragging (desk only) ────────────────────────────────────────────────

    def _neighbour_wires(self, visible: bool) -> None:
        ax = (self._drawn or {}).get("surface")
        for c in (ax.collections if ax is not None else ()):
            if getattr(c, "_aw_neighbour", False):
                c.set_visible(visible)

    def _on_press(self, event) -> None:
        ax = (self._drawn or {}).get("surface")
        if not self._buttons_only and ax is not None and event.inaxes is ax and event.button == 1:
            self._drag_from = (float(event.x), float(event.y))
            self._neighbour_wires(False)            # a drag draws the cell alone, so it turns at the cell's own speed

    def _on_motion(self, event) -> None:
        if self._drag_from is None or event.x is None:
            return
        dx, dy = event.x - self._drag_from[0], event.y - self._drag_from[1]
        self._drag_from = (float(event.x), float(event.y))
        self.st.azim = (self.st.azim - dx * DRAG_DEG_PER_PX + 180.0) % 360.0 - 180.0
        self.st.elev = max(-89.0, min(89.0, self.st.elev - dy * DRAG_DEG_PER_PX))
        self._turn()

    def _on_release(self, _event) -> None:
        if self._drag_from is None:
            return
        self._drag_from = None
        self._neighbour_wires(True)
        self.canvas.draw_idle()

    # ── the track ───────────────────────────────────────────────────────────

    def _refresh_track(self) -> None:
        frames = (self._track or (None, False))[0]
        self._track_row.setVisible(bool(frames))
        if not frames:
            return
        i = self.st.track_index
        self.track_label.setText(ic.track_position(i, len(frames)) if i is not None else "")
        self.prev_btn.setEnabled(i is not None and i > 0)
        self.next_btn.setEnabled(i is not None and i < len(frames) - 1)

    def step_track(self, direction: int) -> None:
        """Move to the previous (-1) or next (+1) timepoint of the track. A timepoint with no cell is named and the picture stays
        where it was; the step after it goes on from there. A step focuses the cell it lands on (the app's focus), which is
        what shows it."""
        frames = (self._track or (None, False))[0]
        if not frames or self.st.track_index is None or self.cell is None:
            return
        j = self.st.track_index + direction
        if not 0 <= j < len(frames):
            return
        fov, tp, nid = frames[j]
        self.st.track_index = j
        if nid is None:
            self._gap = ic.TRACK_NO_CELL.format(tp=tp)
            self._redraw()
            self._refresh_track()
            return
        from review.core.cell_focus import set_focused_cell

        cell = FocusedCell(well=self.cell.well, fov=fov, tp=tp, nucleus_id=int(nid))
        set_focused_cell(self.ctx, cell)
        if self.cell != cell:
            self.show_cell(cell)            # not the Detail tab's (a test's card), so the focus did not show it

    # ── the buttons that leave the card ─────────────────────────────────────

    def _back(self) -> None:
        from review.core import inspector_service

        previous, self.replaced = self.replaced, None
        if previous is not None and shiboken6.isValid(previous):
            inspector_service.show_detail(self.ctx, previous, "Cell", anchor=self, fill=self._replaced_fill)
        self._top.set_offered(self.back_btn, False)

    def params(self) -> dict:
        """The saved record's parameters: the cell, channel, Stage and brightness window **the picture was read at**
        (``self._loaded``), never the page's now, which may have moved since; the angle and *Show neighbours* as drawn."""
        loaded = self._loaded
        if loaded is None:
            return {}
        d = loaded.data
        return {
            "well": d.well, "fov": d.fov, "tp": d.tp, "nucleus_id": d.nucleus_id, "channel": d.channel,
            "stage": loaded.stage, "window": [float(d.window[0]), float(d.window[1])], "window_rule": d.window_rule,
            "azim": self.st.azim, "elev": self.st.elev, "show_neighbours": self.st.show_neighbours}

    def show_in_scatter(self) -> None:
        """Select the cell on the Scatter plot; a cell the plot did not draw is said so on the status line and on the card.

        Going to the Scatter is a page change, and a page change gives the Detail tab to the new page's (it was the last
        page's pick). The card is put back on it, with no *Back*: what it replaced belonged to the page left behind."""
        from review.core import inspector_service

        c = self.cell
        if c is None:
            return
        said = self.ctx.features.query("scatter.show_cell", self.ctx, c.well, c.fov, c.tp, c.nucleus_id, default="")
        if not self.on_show():
            self.replaced = None
            self._top.set_offered(self.back_btn, False)
            inspector_service.show_detail(self.ctx, self, ic.title(c.nucleus_id), fill=True)
        if said:
            self.ctx.notify.set_status(str(said))
            self._gap = ""
            standing = self._standing()
            self.message.setText(f"{said}\n{standing}" if standing else str(said))
            self.message.setVisible(True)
        else:
            self._show_standing()           # the picture's own shortfalls stay said

    def save_to_gallery(self) -> None:
        """File the picture in Saved Plots with the parameters that name the cell, so a report can draw it again. The picture
        is ``renderer.export``'s, the drawing the headless report makes from the same parameters."""
        inp = self.inputs()
        if inp is None or self.cell is None:
            return
        png, svg = renderer.export(inp)
        status = self.ctx.features.query(
            "saved_plots.save_figure", self.ctx, tab=TAB, title=ic.title(self.cell.nucleus_id), png=png,
            svg=svg, params=self.params(), default=None)
        if status:
            self.ctx.notify.set_status(str(status))


def _in_window(loaded, window):
    """*loaded* with its crop drawn in *window* (the channel's shared ``(lo, hi)``, or ``None`` for the crop's own): no read."""
    from dataclasses import replace

    from review.data.cell_crop import display_window

    lo_hi, rule = display_window(loaded.data.intensity, window)
    return replace(loaded, data=replace(loaded.data, window=lo_hi, window_rule=rule), lut=window)


def _figure():
    from matplotlib.figure import Figure

    fig = Figure(figsize=(renderer.FIG_W_IN, FIG_H_IN))
    fig.patch.set_facecolor(theme.Colors.plot_bg)
    return fig
