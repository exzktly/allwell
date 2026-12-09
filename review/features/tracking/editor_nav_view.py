"""Getting to the cells that need a person's eye, and walking a field forward: the editor's second toolbar row (rows U19, U20).

:class:`Navigator` is attached to an :class:`~review.features.tracking.editor_tools_view.EditorTools`. It puts a row under the
tool row with three **jump** buttons and the **auto-advance** toggle, and answers the jump keys the tools hand it. The search
itself is :mod:`.problem_search_compute`; this module is the Qt around it.

**Jump** (keys ``1``, ``2``, ``3``, and the buttons, which are the only way a pointer reaches them): from the frame on show
forward to the next cell with no parent, the next cell with no daughter, the next division. The cell found is made the
*focus*: the strip reads it exactly as it reads a picked cell, outlining its parent in the previous pane and its daughters in
the next. It is no tool's pick, so a jump changes nothing a tool is doing; it goes when another frame is shown or any cell is
clicked. The search stops at the end of the field and says so rather than wrapping (``problem_search_compute``). Digit keys
are used because the letters are taken by the tools and by the view's own keys.

**Lost cells.** Stepping forward by exactly one frame past a frame that still holds cells with no daughter says in the message
line how many and which. It is a sentence, never a dialog, and it replaces nothing the person must answer. A step of several
frames (a jump, a drag of the slider) names nothing: the person went there on purpose.

**Auto-advance** is a per-window toggle, off when the window opens and not remembered: no other choice the editor offers
(tool, channel) is kept between windows, so this one is not either. Its effect lives in the Link flow
(``EditorTools._advance``); the toggle is held here beside the other navigation controls.

A message belongs to the frame it was made for: a jump or an auto-advance that has to load another frame leaves its sentence in
``arrival`` and it is shown when that frame lands, so the frame's own arrival does not overwrite it.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QWidget

from review.features.tracking import problem_search_compute as psc
from ui import buttons

ROW_NAME = "TrackEditorNavRow"
JUMP_PREFIX = "TrackEditorJump_"
AUTO_ADVANCE_NAME = "TrackEditorAutoAdvance"

#: The key of each jump (a digit: every letter is a tool's or the view's), and the button's label.
JUMP_KEYS = {psc.NO_PARENT: Qt.Key_1, psc.NO_DAUGHTER: Qt.Key_2, psc.DIVISION: Qt.Key_3}
JUMP_DIGITS = {psc.NO_PARENT: "1", psc.NO_DAUGHTER: "2", psc.DIVISION: "3"}
JUMP_LABELS = {psc.NO_PARENT: "No parent", psc.NO_DAUGHTER: "No daughter", psc.DIVISION: "Division"}
JUMP_TIPS = {
    psc.NO_PARENT: "Jump to the next cell with no parent, from this frame forward (the field's first frame is exempt).",
    psc.NO_DAUGHTER: "Jump to the next cell with no daughter, from this frame forward (the field's last frame is exempt).",
    psc.DIVISION: "Jump to the next cell that divides, from this frame forward.",
}
AUTO_ADVANCE_TIP = ("After a Link is saved, step to the next frame and pick the linked cell's daughter there as the next child, "
                    "if it has exactly one. Off when the window opens.")


class Navigator:
    """The jump buttons and keys, the focus they set, and the auto-advance toggle of one editor window."""

    def __init__(self, tools) -> None:
        self._tools = tools
        self._editor = tools._editor
        self.focus: tuple[str, int] | None = None                 # (timepoint, label) of the cell a jump landed on
        self.arrival: tuple[str, int | None, str] | None = None   # (timepoint, focus label, sentence) shown when it lands
        self._last: str | None = None                             # the timepoint shown before the one now
        self._jumps: dict[str, object] = {}
        self._build()

    def _build(self) -> None:
        editor = self._editor
        self._row = QWidget(editor)
        self._row.setObjectName(ROW_NAME)
        lay = QHBoxLayout(self._row)
        lay.setContentsMargins(0, 0, 0, 0)
        for kind in psc.KINDS:
            button = buttons.default(f"{JUMP_LABELS[kind]} ({JUMP_DIGITS[kind]})", self._row)
            button.setObjectName(JUMP_PREFIX + kind)
            button.setToolTip(f"{JUMP_TIPS[kind]} Key: {JUMP_DIGITS[kind]}.")
            button.clicked.connect(lambda _c=False, k=kind: self.jump(k))
            lay.addWidget(button)
            self._jumps[kind] = button
        self._auto = buttons.mode_tool("Auto-advance after Link", self._row)
        self._auto.setObjectName(AUTO_ADVANCE_NAME)
        self._auto.setToolTip(AUTO_ADVANCE_TIP)
        lay.addWidget(self._auto)
        lay.addStretch(1)
        box = editor.layout()
        box.insertWidget(box.indexOf(editor.tool_row) + 1, self._row)

    # ── what tests and the tools read ───────────────────────────────────────────────────────────────────────

    def jump_button(self, kind: str):
        return self._jumps[kind]

    def auto_advance_button(self):
        return self._auto

    @property
    def auto_advance(self) -> bool:
        return self._auto.isChecked()

    def focus_label(self) -> int:
        """The label of the cell a jump landed on, when it is on the frame shown (``0``: none)."""
        if self.focus is not None and self.focus[0] == self._editor.shown_timepoint():
            return self.focus[1]
        return 0

    def clear_focus(self) -> None:
        if self.focus is not None:
            self.focus = None
            self._editor.selection_changed()

    # ── the keys ────────────────────────────────────────────────────────────────────────────────────────────

    def key(self, event) -> bool:
        """``True`` when *event* is a jump key (a bare digit; the keypad's are the same keys)."""
        if event.modifiers() & ~Qt.KeypadModifier:
            return False
        for kind, key in JUMP_KEYS.items():
            if event.key() == key:
                self.jump(kind)
                return True
        return False

    # ── jumping ─────────────────────────────────────────────────────────────────────────────────────────────

    def jump(self, kind: str) -> bool:
        """Go to the next cell of *kind* after the focus (else after the start of the frame shown). ``True`` when one was found."""
        editor, tools = self._editor, self._tools
        timepoints, shown = editor.timepoints(), editor.shown_timepoint()
        if shown not in timepoints:
            tools._say("There is no frame on show to search from.")
            return False
        here = timepoints.index(shown)
        cells = psc.problem_cells(kind, editor._links, editor._bounds, timepoints, editor.fov)
        after = (here, self.focus_label())
        target = psc.next_after(cells, after)
        if target is None:
            tools._say(psc.none_ahead_words(kind, shown, sum(1 for c in cells if c <= after)))
            return False
        ahead = sum(1 for c in cells if c > target)
        behind = sum(1 for c in cells if c < target)
        index, label = target
        return self.go_to(timepoints[index], label, psc.jump_words(kind, target, timepoints[index], ahead, behind))

    def go_to(self, timepoint: str, label: int, note: str = "") -> bool:
        """Step to *timepoint* and make cell *label* the focus, saying *note* once the frame is there: what a jump does with the
        cell it found, and what the inspector's lineage chips and counts do with the cell they name. ``False`` when the field has
        no such frame."""
        editor = self._editor
        timepoints = editor.timepoints()
        if timepoint not in timepoints:
            self._tools._say(f"The field has no frame {timepoint}.")
            return False
        if timepoint == editor.shown_timepoint():
            self.focus = (timepoint, label)
            editor.selection_changed()
            if note:
                self._tools._say(note)
        else:
            self.arrival = (timepoint, label, note)
            editor.set_position(timepoints.index(timepoint))
        return True

    # ── a frame was drawn ───────────────────────────────────────────────────────────────────────────────────

    def on_frame(self, timepoint: str, note: str | None = None) -> None:
        """A frame landed: show the sentence a jump or an advance was waiting to say, set the focus a jump chose, and say which
        cells of the frame just left have no daughter when the step was one frame forward. *note* is what the tools already
        said about this frame (it is kept when nothing of ours replaces it)."""
        editor = self._editor
        previous, self._last = self._last, timepoint
        arrival, self.arrival = self.arrival, None
        parts: list[str] = []
        if arrival is not None and arrival[0] == timepoint:
            if arrival[1] is not None:
                self.focus = (timepoint, arrival[1])
            parts.append(arrival[2])
        elif note:
            parts.append(note)
        if self.focus is not None and self.focus[0] != timepoint:
            self.focus = None
        timepoints = editor.timepoints()
        stepped = arrival is None and previous in timepoints and timepoint in timepoints
        if stepped and timepoints.index(previous) + 1 == timepoints.index(timepoint):
            before = editor.frame_known(previous)
            labels = None if before is None or before.mask is None else [int(v) for v in np.unique(before.mask) if v]
            lost = psc.lost_cells(editor._links, editor._bounds, editor.fov, previous, labels)
            if lost:
                parts.append(psc.lost_words(previous, lost))
        editor.selection_changed()
        if parts:
            editor.set_message(" ".join(parts))

    def reset(self) -> None:
        """A field was opened or the dataset replaced: nothing seen before belongs to it."""
        self.focus = self.arrival = self._last = None
