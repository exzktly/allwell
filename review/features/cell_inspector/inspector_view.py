"""The inspector card: the figure (:func:`~review.features.cell_inspector.renderer.draw_inspector`) with the controls round it.

One card per Review window, lent to the inspector's **Detail** tab (``review.core.inspector_service.show_detail``), so it replaces
what the tab held (the Scatter popup, the track viewer) and *Back* puts that back. It follows the app's one focused cell
(``review.core.focus_state``): :meth:`CellInspectorCard.show_cell` is called with it, never with a selection of its own.

**Off the GUI thread.** A cell is read, meshed and its neighbours meshed on a worker (``worker.load``); a result for a cell that
is no longer the one asked for is dropped (``state.request``). Turning the surface only changes the view angle and draws again.

**Phone.** The card declares its form to ``widgets.form_registry``: on a phone the surface turns by the buttons only (no drag).
The figure sits in a scroll area that scrolls vertically; the rows of buttons are ``OverflowRow``\\ s and never scroll sideways.
"""

from __future__ import annotations

import logging

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from review.core.focus_state import FocusedCell
from review.features.cell_inspector import inspector_compute as ic
from review.features.cell_inspector import renderer, worker
from review.features.cell_inspector import collect
from ui import buttons, theme
from widgets import form_registry
from widgets.canvas import make_canvas, pin_min_height
from widgets.overflow_row import OverflowRow

_logger = logging.getLogger(__name__)

#: The figure's size in inches: tall, because the card reads down.
FIG_W_IN, FIG_H_IN = 3.6, 9.0
#: The figure's height in pixels at the card's width.
CANVAS_MIN_H = 820
#: Degrees a rotate button turns the surface, and degrees of turn per pixel dragged.
STEP_DEG = 45.0
DRAG_DEG_PER_PX = 0.8

ROTATE_LEFT = "Rotate left 45°"
ROTATE_RIGHT = "Rotate right 45°"
RESET_VIEW = "Reset view"
SHOW_NEIGHBOURS = "Show neighbours"
SHOW_IN_SCATTER = "Show in Scatter"
READING = "Reading the cell…"
PREVIOUS = "Previous timepoint"
NEXT = "Next timepoint"


class CellInspectorCard(QWidget):
    """The card on the Detail tab."""

    def __init__(self, parent, ctx) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.cell: FocusedCell | None = None
        self._loaded: worker.Loaded | None = None
        self._drawn: dict | None = None
        self._bridge = None
        self._buttons_only = False
        self._drag_from: tuple[float, float] | None = None
        #: What the Detail tab held before the card replaced it, and where *Back* returns.
        self.replaced: QWidget | None = None
        #: A track step onto a timepoint with no cell: its sentence, shown until the next step.
        self._gap: str = ""
        self._build_ui()
        form_registry.register(self, self._apply_phone, adapt_on_register=True)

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

        chan = QHBoxLayout()
        chan.addWidget(QLabel("Channel"))
        self.channel_box = QComboBox()
        self.channel_box.currentIndexChanged.connect(self._on_channel)
        chan.addWidget(self.channel_box, 1)
        root.addLayout(chan)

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
        self.neighbours_box = QCheckBox(SHOW_NEIGHBOURS)
        self.neighbours_box.toggled.connect(self._on_neighbours)
        for w in (self.left_btn, self.right_btn, self.reset_btn, self.neighbours_box):
            turn.add(w)
        root.addWidget(turn)

        self.figure = _figure()
        self.canvas = make_canvas(self.figure)
        pin_min_height(self.canvas, CANVAS_MIN_H)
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

    def _apply_phone(self, on: bool) -> None:
        """Phone form: the surface turns by the buttons only (a swipe on it scrolls the sheet)."""
        self._buttons_only = bool(on)
        if self._loaded is not None:
            self._redraw()

    # ── showing a cell ──────────────────────────────────────────────────────

    def _fill_channels(self) -> None:
        chans = collect.channels_of(self.ctx)
        want = self.st.channel or str(self.ctx.state.channel.active_image_channel or "")
        blocked = self.channel_box.blockSignals(True)
        try:
            self.channel_box.clear()
            self.channel_box.addItems(chans)
            pick = next((c for c in chans if c.lower() == want.lower()), chans[0] if chans else "")
            if pick:
                self.channel_box.setCurrentText(pick)
            self.st.channel = pick
        finally:
            self.channel_box.blockSignals(blocked)

    def show_cell(self, cell: FocusedCell, *, replaced: QWidget | None = None) -> None:
        """Show *cell* (the focused one): read it on a worker, then draw."""
        if replaced is not None:
            self.replaced = replaced
        self._top.set_offered(self.back_btn, self.replaced is not None)
        self.cell = cell
        self._gap = ""
        if self.channel_box.count() == 0:
            self._fill_channels()
        self.reload()

    def reload(self) -> None:
        from core.worker_bridge import run_off_thread

        if self.cell is None:
            return
        self.st.request += 1
        request = self.st.request
        cell, channel, ctx = self.cell, self.st.channel, self.ctx
        stage = str(getattr(ctx.state.review_image, "image_source", "raw") or "raw")
        self._loaded = None
        self.message.setText(READING)
        self.message.setVisible(True)
        flat = None
        if stage == "flatfield":
            flat, pending = collect.flat_for(ctx, cell, channel, lambda: self._flat_ready(request))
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

        self._bridge = run_off_thread(lambda: worker.load(ctx, cell, channel, stage=stage, flat=flat), on_done=_done, on_failed=_failed)

    def _flat_ready(self, request: int) -> None:
        if request == self.st.request and shiboken6.isValid(self):
            self.reload()

    def _landed(self, result) -> None:
        if isinstance(result, str):
            self._loaded = None
            self.figure.clear()
            self.canvas.draw_idle()
            self.message.setText(result[:1].upper() + result[1:] if result else result)
            self._refresh_track()
            return
        self._loaded = result
        self.st.track_index = result.track_index
        if result.data.note == collect.FLATFIELD_FAILED:
            self.message.setText(collect.FLATFIELD_FAILED)          # drawn, but not as the Stage asked: the card and the status line say so
            self.message.setVisible(True)
            self.ctx.notify.set_status(collect.FLATFIELD_FAILED)
        else:
            self.message.setText("")
            self.message.setVisible(False)
        self._redraw()
        self._refresh_track()

    # ── drawing ─────────────────────────────────────────────────────────────

    def inputs(self) -> renderer.InspectorInputs | None:
        loaded = self._loaded
        if loaded is None:
            return None
        lines = []
        track = loaded.track
        if self._gap:
            lines.append(self._gap)
        elif track and self.st.track_index is not None and self.st.track_index == len(track) - 1:
            lines.append(ic.TRACK_ENDS.format(tp=track[-1][1]))
        return renderer.InspectorInputs(
            data=loaded.data, mesh=loaded.mesh, neighbours=loaded.neighbours, left_out=loaded.left_out,
            show_neighbours=self.st.show_neighbours, azim=self.st.azim, elev=self.st.elev,
            buttons_only=self._buttons_only, phone=self._buttons_only, track_lines=tuple(lines))

    def _redraw(self) -> None:
        inp = self.inputs()
        if inp is None:
            return
        self._drawn = renderer.draw_inspector(self.figure, inp)
        self.canvas.draw_idle()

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

    def _on_neighbours(self, on: bool) -> None:
        self.st.show_neighbours = bool(on)
        self._redraw()

    def _on_channel(self, *_args) -> None:
        self.st.channel = self.channel_box.currentText()
        self.reload()

    # ── dragging (desk only) ────────────────────────────────────────────────

    def _on_press(self, event) -> None:
        ax = (self._drawn or {}).get("surface")
        if not self._buttons_only and ax is not None and event.inaxes is ax and event.button == 1:
            self._drag_from = (float(event.x), float(event.y))

    def _on_motion(self, event) -> None:
        if self._drag_from is None or event.x is None:
            return
        dx, dy = event.x - self._drag_from[0], event.y - self._drag_from[1]
        self._drag_from = (float(event.x), float(event.y))
        self.st.azim = (self.st.azim - dx * DRAG_DEG_PER_PX + 180.0) % 360.0 - 180.0
        self.st.elev = max(-89.0, min(89.0, self.st.elev - dy * DRAG_DEG_PER_PX))
        self._turn()

    def _on_release(self, _event) -> None:
        self._drag_from = None

    # ── the track ───────────────────────────────────────────────────────────

    def _refresh_track(self) -> None:
        loaded = self._loaded
        track = None if loaded is None else loaded.track
        self._track_row.setVisible(bool(track))
        if not track:
            return
        i = self._track_pos
        self.track_label.setText(ic.track_position(track[i][1], len(track)) if i is not None else "")
        self.prev_btn.setEnabled(i is not None and i > 0)
        self.next_btn.setEnabled(i is not None and i < len(track) - 1)

    @property
    def _track_pos(self) -> int | None:
        return self.st.track_index

    def step_track(self, direction: int) -> None:
        """Move to the previous (-1) or next (+1) timepoint of the track. A timepoint with no cell is named and the picture stays
        where it was; the step after it goes on from there."""
        loaded = self._loaded
        if loaded is None or not loaded.track or self.st.track_index is None or self.cell is None:
            return
        j = self.st.track_index + direction
        if not 0 <= j < len(loaded.track):
            return
        fov, tp, nid = loaded.track[j]
        self.st.track_index = j
        if nid is None:
            self._gap = ic.TRACK_NO_CELL.format(tp=tp)
            self._redraw()
            self._refresh_track()
            return
        from review.core.cell_focus import set_focused_cell

        self._gap = ""
        cell = FocusedCell(well=self.cell.well, fov=fov, tp=tp, nucleus_id=int(nid))
        set_focused_cell(self.ctx, cell)
        self.cell = cell
        self.reload()

    # ── the buttons that leave the card ─────────────────────────────────────

    def _back(self) -> None:
        from review.core import inspector_service

        previous, self.replaced = self.replaced, None
        if previous is not None and shiboken6.isValid(previous):
            inspector_service.show_detail(self.ctx, previous, "Cell")
        self._top.set_offered(self.back_btn, False)

    def params(self) -> dict:
        c = self.cell
        return {} if c is None else {
            "well": c.well, "fov": c.fov, "tp": c.tp, "nucleus_id": c.nucleus_id, "channel": self.st.channel,
            "stage": str(getattr(self.ctx.state.review_image, "image_source", "raw") or "raw"),
            "azim": self.st.azim, "elev": self.st.elev, "show_neighbours": self.st.show_neighbours}

    def show_in_scatter(self) -> None:
        """Select the cell on the Scatter plot; a cell the plot did not draw is said so on the status line and on the card."""
        c = self.cell
        if c is None:
            return
        said = self.ctx.features.query("scatter.show_cell", self.ctx, c.well, c.fov, c.tp, c.nucleus_id, default="")
        if said:
            self.ctx.notify.set_status(str(said))
            self._gap = ""
            self.message.setText(str(said))
            self.message.setVisible(True)
        else:
            self.message.setText("")
            self.message.setVisible(False)

    def save_to_gallery(self) -> None:
        """File the picture in Saved Plots with the parameters that name the cell, so a report can draw it again."""
        import io

        if self._loaded is None or self.cell is None:
            return
        png, svg = io.BytesIO(), io.BytesIO()
        self.figure.savefig(png, format="png", dpi=200, facecolor=self.figure.get_facecolor())
        self.figure.savefig(svg, format="svg", facecolor=self.figure.get_facecolor())
        status = self.ctx.features.query(
            "saved_plots.save_figure", self.ctx, tab=TAB, title=ic.title(self.cell.nucleus_id), png=png.getvalue(),
            svg=svg.getvalue(), params=self.params(), default=None)
        if status:
            self.ctx.notify.set_status(str(status))


#: The Saved Plots record's tab.
TAB = "Cell Inspector"


def _figure():
    from matplotlib.figure import Figure

    fig = Figure(figsize=(FIG_W_IN, FIG_H_IN))
    fig.patch.set_facecolor(theme.Colors.plot_bg)
    return fig
