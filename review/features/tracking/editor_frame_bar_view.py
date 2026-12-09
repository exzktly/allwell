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

What is not the axis is :attr:`FrameBar.jump_row`: a **Jump to** group and the **auto-advance** switch. Each jump is a button
naming its kind and how many cells of that kind the field holds (``No parent · 3``), with its key (``1``, ``2``, ``3``) in a
key hint beside it and in its tooltip, never in its label, where ``(1)`` read as a count (row U56). The editor's body
(``editor_layout_view.EditorBody``) places the group: stacked while the inspector is open, one jump to a line under *Jump to*
and the switch under them, in the inspector's width beside the band and the bar (so every jump is shown whole in the 280 px
column, none behind a ⋯, row U66), likewise while the inspector is folded and the band open, and at the right end of this row
(:meth:`FrameBar.set_jumps_inline`) only when neither the inspector nor the band leaves room for it. Inline the jumps are
one shared ``OverflowRow``, so a narrow window moves what does not fit into its ⋯ menu; stacked they are a column of their own.
The two arrangements hold a button each per jump (:meth:`FrameBar.add_jump`), one shown at a time, so neither is ever moved
between layouts.
The editor owns what the controls do; the jump buttons and the switch are given by
:class:`~review.features.tracking.editor_nav_view.Navigator`, which owns what they mean.
"""

from __future__ import annotations

import re

import math

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QSizePolicy, QSpacerItem, QVBoxLayout, QWidget

from review.features.tracking import editor_header_compute as hc
from review.features.tracking.editor_toolbar_view import fit_control
from ui import buttons, text_roles, theme
from widgets.kbd_hint import KbdHint
from widgets.overflow_row import OverflowRow
from widgets.styled_slider import StyledSlider
from widgets.toggle_switch import ToggleSwitch

FRAME_BAR_NAME = "TrackEditorFrameBar"
JUMP_GROUP_NAME = "TrackEditorJumpGroup"
#: The jumps and the auto-advance switch, placed by the editor's body.
JUMP_ROW_NAME = "TrackEditorJumpRow"
#: The stacked jumps' column.
JUMP_STACK_NAME = "TrackEditorJumpStack"
#: The object names of the jump buttons start with this; the inline arrangement's end with :data:`INLINE_SUFFIX`.
JUMP_NAME_STEM = "TrackEditorJump_"
INLINE_SUFFIX = "_inline"


def readout_words(index: int, count: int, timepoint: str | None = None) -> str:
    """What the readout says for frame *index* (zero-based) of *count* at *timepoint*: the toolbar chip's words
    (``editor_header_compute.frame_words``), nothing before a field is open."""
    return "" if index < 0 or count == 0 else hc.frame_words(timepoint, index, count)


class FrameBar(QWidget):
    """See the module docstring."""

    stepRequested = Signal(int)
    positionChosen = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(FRAME_BAR_NAME)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.sm)
        self.back_button = buttons.icon_button("chevron-left", "Previous frame. Key: \u2190.", self,
                                               on_click=lambda: self.stepRequested.emit(-1))
        self.forward_button = buttons.icon_button("chevron-right", "Next frame. Key: \u2192.", self,
                                                  on_click=lambda: self.stepRequested.emit(1))
        self.slider = StyledSlider(Qt.Horizontal, self)
        self.slider.setRange(0, 0)
        self.slider.valueChanged.connect(self.positionChosen)
        self._readout = text_roles.number("", self)
        for step in (self.back_button, self.forward_button):
            fit_control(step).setFixedWidth(theme.Metrics.control_h)
            lay.addWidget(step)
        lay.addWidget(self._readout)
        lay.addWidget(self.slider, 1)
        self._end = QSpacerItem(0, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)
        lay.addItem(self._end)
        self._end_room = 0
        self._row = lay
        self._trailing: QWidget | None = None
        self.slider.installEventFilter(self)
        self.jump_row = QWidget(self)
        self.jump_row.setObjectName(JUMP_ROW_NAME)
        self._jump_grid = QGridLayout(self.jump_row)
        self._jump_grid.setContentsMargins(0, 0, 0, 0)
        self._jump_grid.setHorizontalSpacing(theme.Spacing.sm)
        self._jump_grid.setVerticalSpacing(theme.Spacing.xs)
        self._jump_label = text_roles.field_label("Jump to", self.jump_row)
        self._jumps = OverflowRow(self.jump_row)
        self._jumps.setObjectName(JUMP_GROUP_NAME)
        self._stack = QWidget(self.jump_row)                 # the jumps one to a line, while stacked
        self._stack.setObjectName(JUMP_STACK_NAME)
        self._stack_lay = QVBoxLayout(self._stack)
        self._stack_lay.setContentsMargins(0, 0, 0, 0)
        self._stack_lay.setSpacing(theme.Spacing.xs)
        self.auto_switch = ToggleSwitch("Auto-advance after link", self.jump_row)
        self._inline: bool | None = None
        self.set_jumps_inline(True)

    # ── where the jumps are ─────────────────────────────────────────────────────────────────────────────────

    def set_jumps_inline(self, inline: bool) -> None:
        """``True``: the jumps and the switch on one line at the right end of this row. ``False``: stacked (the label, the
        buttons, the switch, one under another) and out of this row, for the editor's body to place."""
        inline = bool(inline)
        if inline == self._inline:
            return
        self._inline = inline
        grid = self._jump_grid
        for widget in (self._jump_label, self._jumps, self._stack, self.auto_switch):
            grid.removeWidget(widget)
        for column in range(3):
            grid.setColumnStretch(column, 0)
        for row in range(4):
            grid.setRowStretch(row, 0)
        self._jumps.setVisible(inline)
        self._stack.setVisible(not inline)
        if inline:
            grid.addWidget(self._jump_label, 0, 0)
            grid.addWidget(self._jumps, 0, 1)
            grid.addWidget(self.auto_switch, 0, 2)
            self.jump_row.setParent(self)
            self._row.addWidget(self.jump_row)
            self.jump_row.show()
        else:
            grid.addWidget(self._jump_label, 0, 0, Qt.AlignLeft)
            grid.addWidget(self._stack, 1, 0)
            grid.addWidget(self.auto_switch, 2, 0, Qt.AlignLeft)
            grid.setColumnStretch(0, 1)
            grid.setRowStretch(3, 1)                         # given more height than it needs, the group keeps to the top
            self._row.removeWidget(self.jump_row)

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
            self._row.insertWidget(self._row.indexOf(self.slider) + 2, widget)       # after the slider and its end gap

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

    def add_jump(self, text: str, name: str, tip: str, key: str):
        """A jump, named *name*, with its key *key* in a hint beside it: ``(stacked, inline)``, its button in each
        arrangement (only the one of the arrangement on show is visible). The caller connects both and keeps their texts."""
        made = []
        for suffix in ("", INLINE_SUFFIX):
            button = buttons.default(text, self.jump_row)
            button.setObjectName(name + suffix)
            button.setToolTip(tip)
            wrap = KbdHint.attach(button, key)
            if suffix:
                self._jumps.add(wrap, menu_text=button.text, on_menu=button.click)
            else:
                button.setSizePolicy(QSizePolicy.Expanding, button.sizePolicy().verticalPolicy())
                self._stack_lay.addWidget(wrap)
            made.append(button)
        return made[0], made[1]

    def jump_buttons_shown(self) -> list:
        """The jump buttons of the arrangement on show, in order."""
        host = self._jumps if self.jumps_inline() else self._stack
        return [w for w in host.findChildren(QWidget) if w.objectName().startswith(JUMP_NAME_STEM)
                and w.objectName().endswith(INLINE_SUFFIX) == self.jumps_inline()]

    # ── the frame ───────────────────────────────────────────────────────────────────────────────────────────

    def set_position(self, index: int, count: int, timepoint: str | None = None) -> None:
        """Show frame *index* (zero-based) of *count*, at *timepoint*, without emitting."""
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(count - 1, 0))
        self.slider.setValue(max(index, 0))
        self.slider.blockSignals(False)
        self.back_button.setEnabled(index > 0)
        self.forward_button.setEnabled(0 <= index < count - 1)
        self._readout.ensurePolished()
        widest = re.sub(r"\d", "8", readout_words(count - 1, count, timepoint))
        self._readout.setMinimumWidth(self._readout.fontMetrics().horizontalAdvance(widest))
        self._readout.setText(readout_words(index, count, timepoint))
        self._fit_end()

    def readout_text(self) -> str:
        return self._readout.text()
