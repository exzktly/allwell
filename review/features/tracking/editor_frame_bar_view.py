"""The editor's frame bar: step, scrub, read the frame number, jump to the cells that need an eye, and auto-advance.

Two rows under the lineage band. The first is the time axis, nearly the width of the window: the two step buttons (chevron
icons), the slider (the shared styled slider) and the readout ``frame N of M``. The lineage band above takes its x for each
frame from this slider (``StyledSlider.value_x``), so the wider the slider, the wider the band's time axis. The second row
holds what is not the axis: a **Jump** group of buttons (one shared ``OverflowRow``, so a narrow window moves what does not
fit into a menu), the **auto-advance** switch, and at the right end whatever the editor adds there (:meth:`add_trailing`:
the lineage band's key). It sits below the slider rather than above so the band and the slider stay next to each other, and
the frame a column of the band stands for is read straight down from it.
The editor owns what the controls do; the jump buttons and the switch are given by
:class:`~review.features.tracking.editor_nav_view.Navigator`, which owns what they mean.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ui import buttons, text_roles, theme
from widgets.overflow_row import OverflowRow
from widgets.styled_slider import StyledSlider
from widgets.toggle_switch import ToggleSwitch

FRAME_BAR_NAME = "TrackEditorFrameBar"
JUMP_GROUP_NAME = "TrackEditorJumpGroup"
#: The second row: the jumps and the auto-advance switch.
JUMP_ROW_NAME = "TrackEditorJumpRow"


class FrameBar(QWidget):
    """See the module docstring."""

    stepRequested = Signal(int)
    positionChosen = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(FRAME_BAR_NAME)
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(theme.Spacing.xs)
        lay = QHBoxLayout()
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
        rows.addLayout(lay)
        self.jump_row = QWidget(self)
        self.jump_row.setObjectName(JUMP_ROW_NAME)
        second = QHBoxLayout(self.jump_row)
        second.setContentsMargins(0, 0, 0, 0)
        second.setSpacing(theme.Spacing.sm)
        second.addWidget(text_roles.field_label("Jump to", self.jump_row))
        self._jumps = OverflowRow(self.jump_row)
        self._jumps.setObjectName(JUMP_GROUP_NAME)
        second.addWidget(self._jumps)
        second.addSpacing(theme.Spacing.lg)
        self.auto_switch = ToggleSwitch("Auto-advance after link", self.jump_row)
        second.addWidget(self.auto_switch)
        second.addStretch(1)
        self._second = second
        rows.addWidget(self.jump_row)

    def add_trailing(self, widget: QWidget) -> None:
        """Put *widget* at the right end of the second row."""
        self._second.addWidget(widget)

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
