"""The editor's frame bar: step, scrub, read the frame number, jump to the cells that need an eye, and auto-advance.

One row under the lineage band, as wide as the strip's column: the two step buttons (chevron icons), the readout
``02h00m · 5 / 12`` (the frame's time and its place, in the number role, the words of the toolbar's frame chip) and the slider (the shared styled slider), which runs to the column's right edge. The lineage band above
takes its x for each frame from this slider (``StyledSlider.value_x``), so the band's time axis is the slider's, and what lies
left of the slider (the step buttons and the readout) is the band's gutter, where it writes its track ids. The readout is
held at the width of the widest number the field can show, so stepping from frame 9 to 10 does not move the slider and with
it the band's axis. The slider stops short of the column's right edge by the room the band needs past the last frame's
centre (:meth:`FrameBar.set_end_room`): half a frame, for the last cell's half of its branch, and the band's end glyph and
scroll bar beyond it, so the field's last frame is drawn whole and never under the band's scroll bar.

The step buttons' tooltips name their keys, ← and →, which step the frame wherever the keyboard focus is in the window
(``editor_keys_view``).

What is not the axis is :attr:`FrameBar.jump_row`: the **Auto-advance after link** switch and the three **jump** buttons, on
one line, a shared ``widgets.overflow_row.OverflowRow`` (rows U68, U70). Each jump is a button naming its kind and how many
cells of that kind the field holds (``Orphans · 3``); its tooltip says what it does ("Jump to the next cell with no parent,
...") and ends with its key (``1``, ``2``, ``3``), never in its label, where ``(1)`` read as a count (row U56), so the line
needs no *Jump to* words before the jumps; the editor draws no key box beside a button (row U44). The jumps are what the line
is for, so when the row has no room for everything the switch is the first to leave it for the ⋯ (``overflow_first``), its
entry a checkable one that flips the same switch; a jump leaves only if even the jumps alone do not fit, last first, its
entry pressing the same button. The row sits in the cell inspector's footer while the inspector is open, as the Properties sidebar keeps its
commands in its footer (the editor's body moves it there, ``editor_layout_view.EditorBody``), and at the right end of this
row (:meth:`FrameBar.set_jumps_inline`) while the inspector is folded or absent, so the jumps are never out of sight. It is
one widget moved whole, with one button per jump.
The editor owns what the controls do; the jump buttons and the switch are given by
:class:`~review.features.tracking.editor_nav_view.Navigator`, which owns what they mean.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, Signal
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QSpacerItem, QVBoxLayout, QWidget

from review.features.tracking import editor_header_compute as hc
from review.features.tracking.editor_toolbar_view import fit_control, fit_square
from ui import buttons, theme
from ui.metrics import MEASURES_ITSELF
from widgets import touch_glyph
from widgets.overflow_row import OverflowRow
from widgets.step_scrubber import StepScrubber
from ui.controls import spec as control_spec
from ui.controls.binding import Binder, MappingStore
from ui.controls.build import build_control

FRAME_BAR_NAME = "TrackEditorFrameBar"
#: The auto-advance switch, a control spec like every other on/off setting the app hand-builds no widget for; its value
#: lives in the bar's own store and is read by the ``Navigator`` through the switch itself.
AUTO_ADVANCE = control_spec.ControlSpec(id="track_editor_auto_advance", kind=control_spec.SWITCH,
                                        label="Auto-advance after link", place=control_spec.Placement(control_spec.DETAIL),
                                        bind="auto_advance",
                                        tooltip="After a Link is saved, step to the next frame and pick the cell it continues "
                                                "as there, if there is exactly one. Off when the window opens.")
#: The one line of the auto-advance switch and the jumps (an ``OverflowRow``), placed by the editor's body.
JUMP_ROW_NAME = "TrackEditorJumpRow"


def readout_words(index: int, count: int, timepoint: str | None = None) -> str:
    """What the readout says for frame *index* (zero-based) of *count* at *timepoint*: the toolbar chip's words
    (``editor_header_compute.frame_words``), nothing before a field is open."""
    return "" if index < 0 or count == 0 else hc.frame_words(timepoint, index, count)


class FrameBar(QWidget):
    """See the module docstring."""

    def _fit_steps(self) -> None:
        """The step buttons one control wide at the desk's scale, and on a phone at least the touch floor
        (``theme.desk_ceiling``): the Cells view keeps the frame bar on a phone, where a thumb steps the frame."""
        side = theme.desk_ceiling(theme.Metrics.control_h)
        for step in (self.back_button, self.forward_button):
            # On a phone the application sheet's touch rule (editorSquare with touchGlyph, ui/theme.py) puts the floor
            # under the button at every polish, replacing a minimum set here; this sets the width and the ceiling.
            step.setFixedWidth(side)

    def _aw_rescale(self) -> None:
        """The shell's pass after a change of scale or of phone layout (``ui.phone_shell.rescale_widgets``)."""
        self._fit_steps()

    stepRequested = Signal(int)
    positionChosen = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(FRAME_BAR_NAME)
        # Two rows: the Z bar of a whole-volume run above (hidden for a run of one image per field), and the frame row, the one
        # every method here places into (``_row``).
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(0)
        lay = QHBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.sm)
        self._column.addLayout(lay)
        # The step buttons, the readout and the slider are the shared scrubber's (``widgets.step_scrubber``), the same parts
        # the Z bar is built from; what stays here is the lineage band's axis and the jump row.
        self.scrubber = StepScrubber(self, back_tip="Previous frame. Key: \u2190.", forward_tip="Next frame. Key: \u2192.",
                                    wheel_steps=False)
        self.scrubber.stepRequested.connect(self.stepRequested)
        self.scrubber.positionChosen.connect(self.positionChosen)
        self.back_button, self.forward_button = self.scrubber.back_button, self.scrubber.forward_button
        self.slider = self.scrubber.slider
        self._readout = self.scrubber.readout
        for step in (self.back_button, self.forward_button):
            touch_glyph.mark(fit_square(step))           # a thumb wide on a phone (ui/theme.py's touch rule)
            step.setProperty(MEASURES_ITSELF, True)     # its width is _fit_steps', not the shell's scaled desk width
        self._fit_steps()
        lay.addWidget(self.scrubber, 1)
        self._end = QSpacerItem(0, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)
        lay.addItem(self._end)
        self._end_room = 0
        self._row = lay
        self._trailing: QWidget | None = None
        self.slider.installEventFilter(self)
        # The tightest gutter: the three short jumps and the ⋯ fit the 280 px inspector footer only with it (U70).
        self.jump_row = OverflowRow(self, spacing=theme.Spacing.xs)
        self.jump_row.setObjectName(JUMP_ROW_NAME)
        # Its ⋯ is held at the control height like the jumps: inline on the frame bar's one row (inspector folded) a taller
        # ⋯ would make the row taller and take its height from the pictures.
        # It is held at the control height only, never at a square's width: in DejaVu Sans the three jumps and a 26 px ⋯ are
        # 269 px, 5 px more than the 264 px the 280 px inspector footer's line has, and the layout then squeezed *Orphans* below
        # its own text. The ⋯'s own 21 px is what the row measures and what it is given.
        self.jump_row.more.setProperty("editorSquare", True)
        fit_control(self.jump_row.more)
        self._store = MappingStore({"auto_advance": False})
        self._binder = Binder(self._store)
        self.auto_switch, adapter = build_control(AUTO_ADVANCE, self.jump_row, store=self._store)
        self._binder.attach(AUTO_ADVANCE, self.auto_switch, adapter)
        self._binder.refresh()
        # The jumps, added after it, keep the line; the switch is the first to leave it for the ⋯ when it is too narrow (U70).
        self.jump_row.add(self.auto_switch, overflow_first=True)
        self._inline: bool | None = None
        self.set_jumps_inline(True)

    # ── where the jumps are ─────────────────────────────────────────────────────────────────────────────────

    def set_jumps_inline(self, inline: bool) -> None:
        """``True``: the jump row at the right end of this row. ``False``: out of this row, for the editor's body to place in the
        cell inspector's footer."""
        inline = bool(inline)
        if inline == self._inline:
            return
        self._inline = inline
        if inline:
            self.jump_row.setParent(self)
            self._row.addWidget(self.jump_row)
            self.jump_row.show()
        else:
            self._row.removeWidget(self.jump_row)

    def frame_row(self) -> QHBoxLayout:
        """The row the step buttons, the slider, the key and the jumps are laid out in (the Z bar, when shown, is above it)."""
        return self._row

    def set_z_bar(self, bar: QWidget) -> None:
        """Put the editor's Z bar (``review.core.z_bar_view.build_bar``) in a row of its own above the frame row, so the slider
        (and the lineage band's time axis, which is the slider's) keep the width they have."""
        bar.setParent(self)
        self._column.insertWidget(0, bar)

    def set_trailing(self, widget: QWidget | None) -> None:
        """Put *widget* in this row right of the slider (before the jumps when they are inline); ``None`` takes the one there
        out. The editor's key to the outline colors comes here while the lineage band, whose head line holds it otherwise,
        is folded. Whether it shows stays the caller's."""
        if self._trailing is not None and self._trailing is not widget:
            self._row.removeWidget(self._trailing)
            if self._trailing.parent() is self:
                self._trailing.setParent(None)
        self._trailing = widget
        if widget is not None:
            widget.setParent(self)
            self._row.insertWidget(self._row.indexOf(self.scrubber) + 2, widget)       # after the slider and its end gap

    def set_end_room(self, room: int) -> None:
        """The room the band needs past the centre of the last frame's half-cell: its end glyph and its scroll bar."""
        self._end_room = int(room)
        self._fit_end()

    def end_gap(self) -> int:
        """The width kept free right of the slider now."""
        return self._end.sizeHint().width()

    def _fit_end(self) -> None:
        """Keep right of the slider half a frame less the slider's own margin, and the band's end room. The slider and the gap
        share a fixed width *total*, so the gap is solved for in one step: ``gap = step / 2 - margin + room`` with
        ``step = (total - gap - 2 margin) / (frames - 1)``."""
        frames = self.slider.maximum() - self.slider.minimum() + 1
        margin = self.slider.value_x(self.slider.minimum())
        total = self.slider.width() + self.end_gap()
        if frames > 1:
            k = 2.0 * (frames - 1)
            gap = ((total - 2.0 * margin) / k - margin + self._end_room) / (1.0 + 1.0 / k)
        else:
            gap = float(self._end_room)
        gap = max(int(math.ceil(gap)), 0)
        if gap != self.end_gap():
            self._end.changeSize(gap, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)
            self._row.invalidate()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 — Qt naming
        if watched is self.slider and event.type() == QEvent.Resize:
            self._fit_end()
        return False

    def jumps_inline(self) -> bool:
        return bool(self._inline)

    def add_jump(self, text: str, name: str, tip: str):
        """A jump button named *name*, added at the jump row's end (the first to leave for the ⋯ when the row is narrow). The
        caller connects it and keeps its text."""
        button = buttons.default(text, self.jump_row)
        button.setObjectName(name)
        button.setToolTip(tip)
        fit_control(button)
        self.jump_row.add(button)
        return button

    def jumps_relabelled(self) -> None:
        """The jumps' texts changed (their counts were written): decide again which fit on the line, since a wider label
        that is not re-measured is squeezed below its own width rather than sent to the ⋯. The line is laid out at once, so
        no turn of the event loop shows a jump narrower than its text."""
        self.jump_row.fit()
        self.jump_row.layout().activate()

    def jump_buttons_shown(self) -> list:
        """The jump buttons on the line now, in order (the others are in the row's ⋯)."""
        hidden = self.jump_row.hidden_items()
        return [w for w in self.jump_row.items() if w is not self.auto_switch and w not in hidden]

    # ── the frame ───────────────────────────────────────────────────────────────────────────────────────────

    def set_position(self, index: int, count: int, timepoint: str | None = None) -> None:
        """Show frame *index* (zero-based) of *count*, at *timepoint*, without emitting."""
        words = readout_words(index, count, timepoint)
        # The readout is held at the widest text the field can show, so stepping from frame 9 to 10 does not move the slider.
        self.scrubber.set_position(index, count, words, widest=readout_words(count - 1, count, timepoint))
        self._fit_end()

    def readout_text(self) -> str:
        return self._readout.text()
