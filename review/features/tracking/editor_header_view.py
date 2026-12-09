"""The editor's header: which field and frame, whether edits are saved, how the outlines are colored, undo and redo, and the
toggle for the inspector's column.

One row above the tools. The heading is the section-heading text role; the frame chip names the frame on show and the save
chip says how many edits this window has saved (``editor_header_compute``); the first segmented control is the strip's layout
(key ``V``: the middle frame large, or all three one size), the second the colour mode (key ``T``); Undo and Redo are icon buttons (keys Ctrl+Z, Ctrl+Y) whose tooltips carry the key; the last button shows or hides the
right-hand column the cell inspector is added to, the one before it folds or opens the lineage band along the bottom. The editor owns the behaviour; the header is the surface and emits.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from review.features.tracking import editor_header_compute as hc
from ui import buttons, text_roles, theme
from widgets.kbd_hint import KbdHint
from widgets.segmented_control import SegmentedControl
from widgets.status_chip import StatusChip

HEADER_NAME = "TrackEditorHeader"
COLOR_MODE_NAME = "TrackEditorColorMode"
LAYOUT_MODE_NAME = "TrackEditorLayoutMode"
UNDO_NAME, REDO_NAME = "TrackEditorUndo", "TrackEditorRedo"
INSPECTOR_TOGGLE_NAME = "TrackEditorHeaderInspectorToggle"
INSPECTOR_TIP = "Show or hide the column on the right, where the cell inspector goes."
BAND_TOGGLE_NAME = "TrackEditorHeaderLineageToggle"
BAND_TIP = "Show or hide the lineages along the bottom of the window."


class EditorHeader(QWidget):
    """See the module docstring."""

    colorByTrackChanged = Signal(bool)
    equalFramesChanged = Signal(bool)
    inspectorToggled = Signal(bool)
    bandToggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(HEADER_NAME)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.sm)
        self._heading = text_roles.section_heading("", self)
        self._frame = StatusChip("", self, dot=False)
        self._save = StatusChip("", self)
        lay.addWidget(self._heading)
        lay.addWidget(self._frame)
        lay.addWidget(self._save)
        lay.addStretch(1)
        self._layout_mode = SegmentedControl(self)
        self._layout_mode.setObjectName(LAYOUT_MODE_NAME)
        for words in hc.LAYOUT_MODES:
            self._layout_mode.addSegment(words)
        self._layout_mode.setToolTip(hc.LAYOUT_TIP)
        self._layout_mode.currentChanged.connect(lambda index: self.equalFramesChanged.emit(index == 1))
        lay.addWidget(KbdHint.attach(self._layout_mode, "V"))
        self._mode = SegmentedControl(self)
        self._mode.setObjectName(COLOR_MODE_NAME)
        for words in hc.COLOR_MODES:
            self._mode.addSegment(words)
        self._mode.setToolTip(hc.COLOR_TIP)
        self._mode.currentChanged.connect(lambda index: self.colorByTrackChanged.emit(index == 1))
        lay.addWidget(KbdHint.attach(self._mode, "T"))
        self.undo_button = buttons.icon_button("rotate-ccw", "Withdraw the last edit saved in this window. Key: Ctrl+Z.", self)
        self.undo_button.setObjectName(UNDO_NAME)
        self.redo_button = buttons.icon_button("rotate-cw", "Write back the edit that was just undone. Key: Ctrl+Shift+Z or Ctrl+Y.",
                                               self)
        self.redo_button.setObjectName(REDO_NAME)
        self._toggle = buttons.icon_button("panel-right-close", INSPECTOR_TIP, self)
        self._toggle.setObjectName(INSPECTOR_TOGGLE_NAME)
        self._toggle.setCheckable(True)
        self._toggle.setChecked(True)
        self._toggle.toggled.connect(self._on_toggle)
        self._band_toggle = buttons.icon_button("panel-bottom-close", BAND_TIP, self)
        self._band_toggle.setObjectName(BAND_TOGGLE_NAME)
        self._band_toggle.setCheckable(True)
        self._band_toggle.setChecked(True)
        self._band_toggle.toggled.connect(self._on_band_toggle)
        for widget in (self.undo_button, self.redo_button, self._band_toggle, self._toggle):
            lay.addWidget(widget)
        self.set_frame(None)
        self.set_save_state(0, False)

    # ── what the editor sets ────────────────────────────────────────────────────────────────────────────────

    def set_heading(self, text: str) -> None:
        self._heading.setText(text)

    def set_frame(self, timepoint: str | None) -> None:
        self._frame.setText(hc.frame_chip(timepoint))

    def set_save_state(self, edits: int, refused: bool) -> None:
        text, tone = hc.save_state(edits, refused)
        self._save.setText(text)
        self._save.setTone(tone)

    def set_colour_by_track(self, on: bool) -> None:
        self._mode.blockSignals(True)
        self._mode.setCurrentIndex(1 if on else 0)
        self._mode.blockSignals(False)

    def set_equal_frames(self, on: bool) -> None:
        """Show the layout control in the state the strip is in (without emitting)."""
        self._layout_mode.blockSignals(True)
        self._layout_mode.setCurrentIndex(1 if on else 0)
        self._layout_mode.blockSignals(False)

    def set_inspector_shown(self, shown: bool) -> None:
        """Show the toggle in the state the column is in (without emitting)."""
        self._toggle.blockSignals(True)
        self._toggle.setChecked(bool(shown))
        self._toggle.blockSignals(False)
        self._sync_icon()

    def set_band_shown(self, shown: bool) -> None:
        """Show the lineage band's toggle in the state the band is in (without emitting)."""
        self._band_toggle.blockSignals(True)
        self._band_toggle.setChecked(bool(shown))
        self._band_toggle.blockSignals(False)
        self._sync_icon()

    # ── what tests read ─────────────────────────────────────────────────────────────────────────────────────

    def heading_text(self) -> str:
        return self._heading.text()

    def frame_text(self) -> str:
        return self._frame.text()

    def save_text(self) -> str:
        return self._save.text()

    def save_tone(self) -> str:
        return self._save.tone()

    def layout_mode(self) -> SegmentedControl:
        return self._layout_mode

    def color_mode(self) -> SegmentedControl:
        return self._mode

    def inspector_toggle(self):
        return self._toggle

    def band_toggle(self):
        return self._band_toggle

    # ── the toggle ──────────────────────────────────────────────────────────────────────────────────────────

    def _on_toggle(self, on: bool) -> None:
        self._sync_icon()
        self.inspectorToggled.emit(bool(on))

    def _on_band_toggle(self, on: bool) -> None:
        self._sync_icon()
        self.bandToggled.emit(bool(on))

    def _sync_icon(self) -> None:
        buttons.set_icon(self._toggle, "panel-right-close" if self._toggle.isChecked() else "panel-right-open")
        buttons.set_icon(self._band_toggle, "panel-bottom-close" if self._band_toggle.isChecked() else "panel-bottom-open")
