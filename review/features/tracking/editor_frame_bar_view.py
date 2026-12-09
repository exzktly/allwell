"""The editor's frame bar: step, scrub, read the frame number, jump to the cells that need an eye, and auto-advance.

One row under the pictures. Left to right: the two step buttons (chevron icons), the slider (the shared styled slider), the
readout ``frame N of M`` beside them, a **Jump** group of buttons (one shared ``OverflowRow``, so a narrow window moves what
does not fit into a menu), and the **auto-advance** switch. The editor owns what the controls do; the jump buttons and the
switch are given by :class:`~review.features.tracking.editor_nav_view.Navigator`, which owns what they mean.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ui import buttons, text_roles, theme
from widgets.overflow_row import OverflowRow
from widgets.styled_slider import StyledSlider
from widgets.toggle_switch import ToggleSwitch

FRAME_BAR_NAME = "TrackEditorFrameBar"
JUMP_GROUP_NAME = "TrackEditorJumpGroup"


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
        self.back_button = buttons.icon_button("chevron-left", "Previous frame", self, on_click=lambda: self.stepRequested.emit(-1))
        self.forward_button = buttons.icon_button("chevron-right", "Next frame", self, on_click=lambda: self.stepRequested.emit(1))
        self.slider = StyledSlider(Qt.Horizontal, self)
        self.slider.setRange(0, 0)
        self.slider.valueChanged.connect(self.positionChosen)
        self._readout = text_roles.help_text("", self)
        lay.addWidget(self.back_button)
        lay.addWidget(self.forward_button)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self._readout)
        lay.addSpacing(theme.Spacing.lg)
        lay.addWidget(text_roles.field_label("Jump to", self))
        self._jumps = OverflowRow(self)
        self._jumps.setObjectName(JUMP_GROUP_NAME)
        lay.addWidget(self._jumps)
        lay.addSpacing(theme.Spacing.lg)
        self.auto_switch = ToggleSwitch("Auto-advance after link", self)
        lay.addWidget(self.auto_switch)

    def add_jump(self, text: str, name: str, tip: str):
        """A jump button, named *name*, in the group; returns it."""
        button = buttons.default(text, self)
        button.setObjectName(name)
        button.setToolTip(tip)
        self._jumps.add(button)
        return button

    def set_position(self, index: int, count: int) -> None:
        """Show frame *index* (zero-based) of *count*, without emitting."""
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(count - 1, 0))
        self.slider.setValue(max(index, 0))
        self.slider.blockSignals(False)
        self.back_button.setEnabled(index > 0)
        self.forward_button.setEnabled(0 <= index < count - 1)
        self._readout.setText("" if index < 0 or count == 0 else f"frame {index + 1} of {count}")

    def readout_text(self) -> str:
        return self._readout.text()
