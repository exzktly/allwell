"""The 3-D view's window: its controls, the lines under the canvas, and the *Checking* and fallback pages. No vispy here.

One window per app, non-modal, owned by the app's window and shown, never ``exec()``-ed (the track viewer's pop-out is the
pattern). It holds three pages: *Checking* while the graphics check runs; the fallback (why there is no 3-D view, what shows the
field in depth instead, *Check again*, *Copy details*); and the view itself. The canvas (``canvas_view``, the one module that
imports vispy) is imported inside :meth:`View3dWindow._ensure_canvas`, which runs only once a passing verdict is known: at
construction when the session's verdict already passed (so the canvas is built in ``__init__``, which avoids vispy #2489's flash
on context creation), else when the verdict lands.
"""

from __future__ import annotations

import logging
import sys

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from core.safe import swallow
from review.core.page_follow import follow_timer
from review.features.view_3d import controls
from review.features.view_3d import volume_compute as vc
from ui import buttons, theme
from ui.controls.binding import Binder
from ui.controls.build import render_rows
from widgets.overflow_row import OverflowRow

_logger = logging.getLogger("review")

CHECKING, FALLBACK, VIEW = 0, 1, 2

def _help(text: str, parent) -> QLabel:
    label = QLabel(text, parent)
    label.setWordWrap(True)
    label.setProperty("textRole", "help")
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


class _Row:
    """The window's controls row as a ``render_rows`` host: each control, its caption before it, in one horizontal line."""

    def __init__(self, layout: QHBoxLayout, parent: QWidget) -> None:
        self._layout, self._parent = layout, parent

    def add_row(self, caption: str, *widgets) -> QWidget:
        item = QWidget(self._parent)
        row = QHBoxLayout(item)
        row.setContentsMargins(0, 0, theme.Spacing.md, 0)
        if caption:
            row.addWidget(QLabel(caption, item))
        for widget in widgets:
            row.addWidget(widget)
        self._layout.addWidget(item)
        return item


class _Store:
    """What the controls read and write: ``view_3d.show`` and ``view_3d.stretch`` on ``View3dState``, and the channel the window
    was asked to draw (``view_3d.channel``, with ``view_3d.channels`` the list it offers) on the window."""

    def __init__(self, win: "View3dWindow") -> None:
        self._win = win

    def read(self, path: str):
        win = self._win
        st = win.ctx.state.view_3d
        return {"view_3d.show": st.show, "view_3d.stretch": st.stretch, "view_3d.channel": win._channel,
                "view_3d.channels": list(win._channel_names)}.get(path)

    def write(self, path: str, value) -> None:
        win = self._win
        if path == "view_3d.show":
            win._show_changed(str(value))
        elif path == "view_3d.stretch":
            win._stretch_changed(int(value))
        elif path == "view_3d.channel":
            win._channel_changed(str(value or ""))


class View3dWindow(QDialog):
    """The window. ``src`` is the field it shows (``image_browser.stack_source``'s ``StackSource``), ``prepared`` what the canvas
    holds (``collect.Prepared``), ``canvas`` the vispy canvas (``None`` until a passing verdict)."""

    def __init__(self, parent, ctx, *, on_check, on_pick, on_channel, on_stage, passing: bool = False) -> None:
        super().__init__(parent)
        self.ctx = ctx
        # The controller's ``check``, ``picked``, ``set_channel`` and ``restage``, handed in rather than imported: the controller builds this
        # window, so an import back would be a cycle (``tests/test_deferred_imports.py``).
        self._on_check = on_check
        self._on_pick = on_pick
        self._on_channel = on_channel
        self._on_stage = on_stage
        #: The page's Stage (``review_image.image_source``) the field was last targeted at.
        self._stage = None
        #: Whether the camera holds an angle of this field's picture: ``False`` until one is drawn, and again when a field is
        #: opened.
        self._has_view = False
        self.flat_failure = ""
        self.channel_note = ""
        self.src = None
        #: The field the window shows, ``(well, fov, tp)``: kept while no channel of it is drawn (a channel with no stack here),
        #: so a later channel change still reads this field; ``None`` once a dataset load lets the field go.
        self.frame = None
        self.prepared = None
        self.canvas = None
        self.verdict = None
        self.frame_ms = None
        self._message = ""
        self._channel = ""
        self._channel_names: list[str] = []
        self.setModal(False)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint)
        if sys.platform == "darwin":
            # vispy #2724: the green full-screen button crashed a SceneCanvas (SIGSEGV) on Apple Silicon. Off, so the button
            # zooms instead, until the Mac checklist's M5 shows it does not crash with PySide6.
            self.setWindowFlag(Qt.WindowFullscreenButtonHint, False)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setWindowTitle(vc.BUTTON)
        screen = (parent.screen() if parent is not None else None) or QApplication.primaryScreen()
        if screen is not None:                          # a share of the screen it opens on, not a fixed size
            avail = screen.availableGeometry()
            self.resize(int(avail.width() * 0.6), int(avail.height() * 0.75))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(theme.Spacing.md, theme.Spacing.md, theme.Spacing.md, theme.Spacing.md)
        lay.setSpacing(theme.Spacing.sm)
        self.pages = QStackedWidget(self)
        lay.addWidget(self.pages, 1)

        checking = QWidget(self.pages)
        cl = QVBoxLayout(checking)
        self.checking_label = _help(vc.CHECKING, checking)
        cl.addWidget(self.checking_label)
        cl.addStretch(1)
        self.pages.addWidget(checking)

        fallback = QWidget(self.pages)
        fl = QVBoxLayout(fallback)
        self.fallback_label = QLabel("", fallback)
        self.fallback_label.setWordWrap(True)
        self.fallback_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fl.addWidget(self.fallback_label)
        row = OverflowRow(fallback)
        self.check_btn = buttons.default("Check again", row)
        self.check_btn.clicked.connect(self._check_again)
        self.copy_btn = buttons.default("Copy details", row)
        self.copy_btn.clicked.connect(self._copy_details)
        row.add(self.check_btn)
        row.add(self.copy_btn)
        fl.addWidget(row)
        fl.addStretch(1)
        self.pages.addWidget(fallback)

        view = QWidget(self.pages)
        vl = QVBoxLayout(view)
        vl.setContentsMargins(0, 0, 0, 0)
        controls_row = QHBoxLayout()
        # Channel, Show and Z stretch are specs (``controls.SPECS``), kept on the window's store by its binder.
        self.binder = Binder(_Store(self))
        render_rows(_Row(controls_row, view), controls.SPECS, self.binder)
        self.channel_combo = self.binder.widget(controls.CHANNEL.id)
        self.show_combo = self.binder.widget(controls.SHOW.id)
        self.stretch_combo = self.binder.widget(controls.STRETCH.id)
        self.binder.refresh()
        self.reset_btn = buttons.default("Reset view", view)
        self.reset_btn.clicked.connect(self._reset_view)
        controls_row.addWidget(self.reset_btn)
        controls_row.addStretch(1)
        vl.addLayout(controls_row)
        self.canvas_host = QWidget(view)
        self.canvas_layout = QVBoxLayout(self.canvas_host)
        self.canvas_layout.setContentsMargins(0, 0, 0, 0)
        vl.addWidget(self.canvas_host, 1)
        self.info = _help("", view)
        vl.addWidget(self.info)
        self.pages.addWidget(view)


        from core.weak_slot import connect_for_window_life
        from widgets import form_registry

        connect_for_window_life(ctx, ctx.bus.focused_cell_changed, self._focus_changed)
        # The page's Stage is compared while the window is shown, as the cell inspector card follows the page.
        self._follow = follow_timer(self, self._follow_stage)
        # Desk only: a switch to phone layout closes the window (the page's Controls sheet then says why there is none).
        form_registry.register(self, self._phone_form, adapt_on_register=False)
        if passing:
            self._ensure_canvas()

    # ── pages ────────────────────────────────────────────────────────────────────────────────────────────────────

    def target(self, src) -> None:
        """Show *src*'s field (a new open, or a re-target of the open window, or of its channel). The *Channel* combo is not
        touched here: an open sets it (:meth:`set_channels`), and a channel change came from it."""
        self.src = src
        self.frame = (src.well, src.fov, src.tp)
        self._stage = self.ctx.state.review_image.image_source
        self.prepared = None
        self.flat_failure = ""
        self._message = ""
        if self.canvas is not None:
            self.canvas.clear()
        self.channel_note = ""
        self.setWindowTitle(vc.title(src.well, src.fov, src.tp, src.channel.upper()))

    def drop_target(self, channel: str) -> None:
        """Nothing is drawn (*channel* has no stack in this field): the picture and the target it was read from are let go, so a
        read, a flat-field build or a graphics verdict still under way for the old channel finds no target and draws nothing.
        The window keeps its field (:attr:`frame`) for the next channel change, and its title names *channel*."""
        self.src = None
        self.prepared = None
        self.flat_failure = ""
        self.channel_note = ""
        if self.canvas is not None:
            self.canvas.clear()
        if self.frame is not None:
            self.setWindowTitle(vc.title(*self.frame, str(channel).upper()))
        self._update_info()

    def drop_dataset(self, names: list[str]) -> None:
        """Let go of the field of a dataset that is no longer open: no target, nothing drawn, and the new dataset's channels
        offered (none chosen until a field is opened)."""
        self.src = None
        self.frame = None
        self.prepared = None
        self.flat_failure = ""
        self.channel_note = ""
        if self.canvas is not None:
            self.canvas.clear()
        self.setWindowTitle(vc.BUTTON)
        self.set_channels(names, "")

    def set_channels(self, names: list[str], current: str) -> None:
        """Offer *names* in the *Channel* combo with *current* chosen, without re-reading (the controller is opening the field)."""
        self._channel_names = list(names)
        wanted = str(current or "").strip().lower()
        self._channel = next((name for name in self._channel_names if name.strip().lower() == wanted), str(current or ""))
        self.binder.refresh()

    def show_checking(self) -> None:
        self.pages.setCurrentIndex(CHECKING)

    def show_fallback(self, verdict, sentence: str) -> None:
        self.verdict = verdict
        self.fallback_label.setText(sentence)
        self.pages.setCurrentIndex(FALLBACK)

    def show_canvas(self, verdict) -> None:
        self.verdict = verdict
        self._ensure_canvas()
        self.pages.setCurrentIndex(VIEW)
        self._update_info()

    def show_message(self, text: str) -> None:
        """A line in place of the picture's lines: reading, a refusal, a failure."""
        self._message = text
        self._update_info()

    def show_prepared(self, prepared) -> None:
        """Upload *prepared* (``collect.Prepared``) and state its limits."""
        self.prepared = prepared
        self._message = ""
        if self.canvas is None:
            return
        st = self.ctx.state.view_3d
        self.canvas.set_data(prepared, tint=self.src.tint, scale=self._scale(), focused=self.focused_here(),
                             show=st.show, keep_angle=self._has_view)
        self._has_view = True               # read again (a channel or Stage change), the field keeps this angle
        self._update_info()

    @property
    def channel(self) -> str:
        """The channel the *Channel* combo has chosen: the one the window's field is read in, kept through a Stage change."""
        return self._channel

    def forget_view(self) -> None:
        """A field is being opened: its picture starts at the default angle."""
        self._has_view = False

    def _follow_stage(self) -> None:
        if self.frame is not None and self.ctx.state.review_image.image_source != self._stage:
            self._stage = self.ctx.state.review_image.image_source
            self._on_stage(self.ctx)

    def _ensure_canvas(self) -> None:
        if self.canvas is not None:
            return
        from review.features.view_3d.canvas_view import VolumeCanvas

        self.canvas = VolumeCanvas(self.canvas_host, on_pick=self._picked, on_frame=self._frame,
                                   cell_colour=theme.Colors.cell_outline, focus_colour=theme.Colors.accent)
        self.canvas_layout.addWidget(self.canvas.native)

    # ── the lines under the canvas ───────────────────────────────────────────────────────────────────────────────

    def _scale(self) -> tuple[float, float, float]:
        from review.data.dataset_dims import dataset_scale

        um_px, um_plane = dataset_scale(self.ctx)
        stride = self.prepared.stride if self.prepared is not None else 1
        return vc.voxel_scale(um_px, um_plane, stride, self.ctx.state.view_3d.stretch)

    def lines(self) -> list[str]:
        """Every line under the canvas, each present only when it applies (R18's S-W lines)."""
        from review.data.dataset_dims import dataset_scale

        out: list[str] = []
        verdict = self.verdict
        if verdict is not None and getattr(verdict, "software", False):
            out.append(vc.software_line(verdict.renderer))
        if self._message:
            out.append(self._message)
            return out
        p = self.prepared
        if p is None:
            return out
        st = self.ctx.state.view_3d
        out.append(vc.stride_line(p.stride, p.limit))
        if self.channel_note:
            out.append(self.channel_note)
        if self.flat_failure:
            out.append(vc.flat_failed_line(self.flat_failure))
        if self.src is not None and getattr(self.src, "raw_note", False):
            partial = getattr(getattr(self.src, "fields", None), "partial", False)
            out.append(vc.RAW_PLANES_MEASURED if partial else vc.RAW_PLANES)
        if p.meshes is None:
            out.append(vc.masks_missing_line(p.masks))
        elif st.show != vc.IMAGE:
            out.append(vc.masks_line(p.meshes))
            out.append(vc.small_line(p.meshes))
        um_px, um_plane = dataset_scale(self.ctx)
        out.append(vc.scale_line(um_px, um_plane, st.stretch))
        out.append(self._elsewhere())
        out.append(vc.HONEST)
        if p.meshes is not None:
            out.append(vc.HOW_TO)
        if self.frame_ms is not None:
            out.append(vc.frame_line(self.frame_ms))
        return [line for line in out if line]

    def _update_info(self) -> None:
        self.info.setText("\n".join(self.lines()))

    def _elsewhere(self) -> str:
        from review.core.cell_focus import focused_cell, same_frame

        cell = focused_cell(self.ctx)
        if cell is None or self.src is None or same_frame(cell, self.src.well, self.src.fov, self.src.tp):
            return ""
        return vc.elsewhere_line(cell.well, cell.fov, cell.tp)

    def focused_here(self) -> int | None:
        from review.core.cell_focus import focused_nucleus_in

        if self.src is None:
            return None
        return focused_nucleus_in(self.ctx, self.src.well, self.src.fov, self.src.tp)

    # ── events ───────────────────────────────────────────────────────────────────────────────────────────────────

    def _show_changed(self, show: str) -> None:
        self.ctx.state.view_3d.show = show
        if self.canvas is not None:
            self.canvas.set_show(self.ctx.state.view_3d.show)
        self._update_info()

    def _stretch_changed(self, stretch: int) -> None:
        self.ctx.state.view_3d.stretch = stretch
        if self.canvas is not None and self.prepared is not None:
            self.canvas.set_scale(self._scale())
            self.canvas.fit_view()                      # refit to the new depth, keeping the angle the user turned to
        self._update_info()

    def _channel_changed(self, name: str) -> None:
        self._channel = name
        if name:
            self._on_channel(self.ctx, name)

    def _reset_view(self) -> None:
        if self.canvas is not None:
            self.canvas.reset_view()

    def _check_again(self) -> None:
        self._on_check(self.ctx)

    def _copy_details(self) -> None:
        if self.verdict is not None:
            QApplication.clipboard().setText(self.verdict.details)

    def _picked(self, nid) -> None:
        self._on_pick(self.ctx, nid)

    def _frame(self, ms: float) -> None:
        self.frame_ms = ms
        if shiboken6.isValid(self.info):
            self._update_info()

    def _focus_changed(self, *_args) -> None:
        if not shiboken6.isValid(self):
            return
        if self.canvas is not None:
            self.canvas.recolour(self.focused_here())
        self._update_info()

    def _phone_form(self, phone: bool) -> None:
        if phone:
            self.close()

    def showEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().showEvent(event)
        self._follow.start()

    def hideEvent(self, event) -> None:  # noqa: N802 — Qt naming
        self._follow.stop()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        with swallow("3-D view: closing the canvas failed", level=logging.WARNING):
            if self.canvas is not None:
                self.canvas.close()
                self.canvas = None
        self.prepared = None
        self.src = None
        st = self.ctx.state.view_3d
        if st.window is self:
            st.window = None
        super().closeEvent(event)
