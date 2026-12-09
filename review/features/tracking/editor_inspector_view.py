"""The editor's cell inspector: a 280 px column that says what the cell under the pointer, or the picked cell, is (rows U30 to U32).

:class:`CellInspector` is a plain widget. Hand it a state from :mod:`.inspector_compute` (:meth:`~CellInspector.show_cell`,
:meth:`~CellInspector.show_summary`, :meth:`~CellInspector.show_pair`, or :meth:`~CellInspector.show_state` for any of them) and it
draws it; it reads no data and knows no editor. What it asks of the world it says in signals: :attr:`~CellInspector.jump_requested`
(a lineage chip or a count was pressed: go to this frame and focus this cell), :attr:`~CellInspector.problem_requested` (a
problem count: the editor's jump of that kind) and :attr:`~CellInspector.undo_requested` (an *Undo* link: withdraw that edit).

:func:`attach_inspector` is the other half. It builds an inspector for a :class:`~.editor_view.TrackEditor`, and feeds it: when
the editor says the cell it is reading changed (``inspectionChanged``) or a frame was drawn (``frameShown``) the feed works out
which of the three states is true now and shows it, and it carries the three signals back to the editor's own navigator and
tools (``Navigator.go_to`` / ``Navigator.jump`` / ``EditorTools.undo_entry``). It does not place the widget: the caller adds
:attr:`attach_inspector`'s result to the editor's layout, and the editor's layout is not this module's.

**Which state.** Two cells picked for Swap or Merge: the pair. Otherwise the cell the tools picked (a *Link*'s child, the first
cell another tool picked, or the focus a jump chose): that cell. Otherwise the cell under the pointer, headed *Hovering*. With
none of these the frame's summary.

**Off the GUI thread.** A cell's measurements are read for the whole frame at once on a worker
(:func:`._inspector_reads.read_frame_rows`) when a frame lands, and kept until something that could change them is saved
(the links table was read again, or the window's saved edits changed). While the read is out the inspector says so and shows
what it already knows (identity, lineage, status); a hover costs a dictionary lookup, never a read.

**The summary's legend.** The legend of the outline colors (:func:`.viewer_view.make_legend`) lives in the summary, where a
person with nothing picked looks for it; :meth:`CellInspector.legend` is that widget, so a layout that puts the legend
somewhere else can take it with ``layout.addWidget(inspector.legend())``, call ``show()`` on it and call
:meth:`CellInspector.set_legend_in_summary` with ``False`` (the inspector then leaves it where it was put).

**The look is the app's right-hand inspector's (row U35).** Nothing here is styled of its own: the column takes a docked
panel's look (``widgets.docked_panel.take_docked_look``: the rail's ground, a hairline on the edge facing the strip); the header
is the app inspector's (``widgets.inspector.Inspector``: the title in its ``role="heading"`` label, and a flat ``IconButton``
where the inspector has its ✕); every group of rows is a ``CollapsibleSection`` at ``level=GROUP`` holding the Properties
panel's own label / value grid (``widgets.collapsible_section.dock_grid``: a ``Metrics.dock_label_w`` label column, each row as
tall as a Properties row's field, ``control_row_height``); a link to a relative is the status bar's chip that goes to a cell
(``widgets.focus_chip.FocusChip``, without its dot and ✕); and *Copy values* sits in a foot under the scrolling sections, at the
right, in the ``OverflowRow`` the Properties panel's own commands sit in. A section a person folds stays folded while the
page is rebuilt for the next cell.

**Collapsing.** The header's panel button folds the column to the button and back; the choice is the app setting
``tracking/editor_inspector_open`` (``core.app_settings``), the way the other GUI preferences are kept.
"""

from __future__ import annotations

import logging

import numpy as np
import shiboken6
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from core import app_settings as settings
from core.worker_bridge import run_off_thread
from review.features.tracking import _inspector_reads as reads
from review.features.tracking import editor_tools_compute as tc
from review.features.tracking import inspector_compute as ic
from review.features.tracking import link_state_compute as states
from review.features.tracking import overlay_compute
from review.features.tracking import problem_search_compute as psc
from review.features.tracking.viewer_view import link_ink, make_legend
from ui import buttons, theme
from widgets.collapsible_section import GROUP, CollapsibleSection, dock_grid
from widgets.docked_panel import take_docked_look
from widgets.flow_layout import FlowLayout
from widgets.focus_chip import FocusChip
from widgets.icon_button import IconButton
from widgets.overflow_row import OverflowRow
from widgets.settling_scroll_area import SettlingScrollArea
from widgets.status_chip import DOT, StatusChip
from widgets.stepper import control_row_height

log = logging.getLogger(__name__)

#: The app setting that remembers whether the column is open, and the object names a test or a layout finds the parts by.
OPEN_KEY = "tracking/editor_inspector_open"
INSPECTOR_NAME, CHIP_NAME = "TrackEditorInspector", "TrackEditorInspectorLink"
NEXT_NAME, SUMMARY_NAME = "InspectorNext", "InspectorSummary"
COPY_NAME, MORE_NAME, LEGEND_HOST_NAME = "TrackEditorInspectorCopy", "TrackEditorInspectorMore", "TrackEditorInspectorLegend"
COUNT_PREFIX, PROBLEM_PREFIX, UNDO_PREFIX, CHIP_PREFIX = "InspectorCount_", "InspectorProblem_", "InspectorUndo_", "InspectorChip_"

HOVERING = "Hovering"
NOTHING_PICKED = "Nothing is picked. Hover a cell to read it, or click one with a tool armed."
OPEN_TIP, CLOSE_TIP = "Show the cell inspector", "Hide the cell inspector"
COPY_TEXT, COPY_TIP = "Copy values", "Copy this cell's identity and measurements to the clipboard."
MORE_TITLE = "Per-channel statistics"
#: The text role a value is drawn in: the size a Properties row's field shows its value at.
VALUE_ROLE = "body"


def inspector_open() -> bool:
    """Whether the column was left open (the default is open)."""
    return str(settings.app_settings().value(OPEN_KEY, True)).lower() not in ("false", "0")


def set_inspector_open(on: bool) -> None:
    settings.app_settings().setValue(OPEN_KEY, bool(on))


class LinkStateChip(StatusChip):
    """A chip that names a link state in words and in that state's outline ink (its dot is the ink; the word is never left out)."""

    def __init__(self, state: str, parent: QWidget | None = None) -> None:
        super().__init__("", parent)
        self._ink = ""
        self.set_state(state)

    def set_state(self, state: str) -> None:
        self._ink = link_ink(state)
        self.setText(states.WORDS[state])
        self._dot.setStyleSheet(f"background-color: {self._ink}; border-radius: {DOT // 2}px;")

    def ink(self) -> str:
        return self._ink


def _quiet(label: QLabel) -> QLabel:
    """Draw *label* in the quiet ink an unset value takes (``textRole`` sheets key it on ``unset``)."""
    label.setProperty("unset", True)
    return label


class CellInspector(QWidget):
    """The inspector column (see the module docstring)."""

    jump_requested = Signal(str, int)         # timepoint, label: go to that frame and focus that cell
    problem_requested = Signal(str)           # a problem_search_compute kind: jump to the next such cell
    undo_requested = Signal(str)              # an edit's key (EditLine.key): withdraw it
    summary_requested = Signal()              # the "Frame summary" button: drop the focus a jump or a count set
    openChanged = Signal(bool)

    def __init__(self, parent: QWidget | None = None, *, open_: bool | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(INSPECTOR_NAME)
        # A right-hand dock's look: the rail's ground and the hairline on the edge that faces the strip, as Review's
        # docked panels have (``widgets.docked_panel``).
        take_docked_look(self, side="right")
        self._open = inspector_open() if open_ is None else bool(open_)
        self._state: ic.InspectorState | None = None
        self._more_open = False
        #: The titles of the sections a person folded: the page is rebuilt on every hover, and a section keeps its fold.
        self._folded: set[str] = set()
        self._legend_in_summary = True
        self._buttons: dict[str, QWidget] = {}
        self._values: dict[str, QLabel] = {}
        self._sections: dict[str, CollapsibleSection] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # The header is the app inspector's (``widgets.inspector.Inspector``): its title in the heading role at the left,
        # and at the right one flat glyph button (an ``IconButton``), which folds the column where the inspector's closes it.
        s = theme.Spacing
        self._head = QWidget(self)
        head = QHBoxLayout(self._head)
        head.setContentsMargins(s.sm, s.sm, s.sm, s.sm)
        head.setSpacing(s.sm)
        self._heading = QLabel("", self._head)
        self._heading.setProperty("role", "heading")
        self._heading.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._heading.setTextFormat(Qt.PlainText)
        self._toggle = IconButton("panel-right-close", self._head, tooltip=CLOSE_TIP)
        self._toggle.clicked.connect(lambda _c=False: self.set_open(not self._open))
        head.addWidget(self._heading, 1)
        head.addWidget(self._toggle)
        root.addWidget(self._head)
        self._scroll = SettlingScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(self._scroll, 1)
        # The foot, under the scrolling sections, where the Properties panel keeps its commands: at the right, on one line.
        self._foot = OverflowRow(self, right=True)
        self._foot.setContentsMargins(s.sm, s.sm, s.sm, s.sm)
        self._copy = buttons.button(COPY_TEXT, buttons.DEFAULT, self._foot, on_click=lambda: self.copy_values())
        self._copy.setObjectName(COPY_NAME)
        self._copy.setToolTip(COPY_TIP)
        self._foot.add(self._copy, keep=True)
        root.addWidget(self._foot)
        self._legend = make_legend(self)
        self._legend.setObjectName(LEGEND_HOST_NAME)
        self._legend.hide()
        self._page: QWidget | None = None
        self._apply_open()

    # ── the column ──────────────────────────────────────────────────────────────────────────────────────────

    def is_open(self) -> bool:
        return self._open

    def set_open(self, on: bool) -> None:
        """Open or fold the column, and keep the choice."""
        on = bool(on)
        if on == self._open:
            return
        self._open = on
        set_inspector_open(on)
        self._apply_open()
        self.openChanged.emit(on)

    def _apply_open(self) -> None:
        self._toggle.setIconName("panel-right-close" if self._open else "panel-right-open")
        tip = CLOSE_TIP if self._open else OPEN_TIP
        self._toggle.setToolTip(tip)
        self._toggle.setAccessibleName(tip)
        self._heading.setVisible(self._open)
        self._scroll.setVisible(self._open)
        self._sync_foot()
        if self._open:
            self.setMinimumWidth(theme.Metrics.cell_inspector_w)
            self.setMaximumWidth(theme.Metrics.cell_inspector_w)
        else:
            width = theme.Metrics.icon_btn_w + 2 * theme.Spacing.sm
            self.setMinimumWidth(width)
            self.setMaximumWidth(width)

    def _sync_foot(self) -> None:
        """The foot holds *Copy values*, which copies a cell: it is shown while the column is open on one."""
        self._foot.setVisible(self._open and isinstance(self._state, ic.CellState))

    def toggle_button(self) -> QWidget:
        return self._toggle

    def legend(self) -> QWidget:
        """The legend of the outline colors, the summary's: a layout that places it elsewhere adds this widget there."""
        return self._legend

    def set_legend_in_summary(self, on: bool) -> None:
        if self._legend_in_summary and not on:
            self._legend.setParent(self)         # out of the summary page, which is about to be rebuilt without it
            self._legend.hide()
        self._legend_in_summary = bool(on)
        if isinstance(self._state, ic.SummaryState):
            self._render()

    # ── what a test or a layout reads ───────────────────────────────────────────────────────────────────────

    def state(self) -> ic.InspectorState | None:
        return self._state

    def heading_text(self) -> str:
        return self._heading.text()

    def heading(self) -> QLabel:
        return self._heading

    def value_text(self, name: str) -> str:
        """The text of the value shown for the measurement or row *name*."""
        return self._values[name].text()

    def value_tip(self, name: str) -> str:
        return self._values[name].toolTip()

    def value_label(self, name: str) -> QLabel:
        return self._values[name]

    def values(self) -> dict[str, str]:
        return {name: label.text() for name, label in self._values.items()}

    def button(self, name: str) -> QWidget:
        """A pressable part by object name: a count (``InspectorCount_<state>``), a problem (``InspectorProblem_<kind>``), an
        edit's *Undo* (``InspectorUndo_<key>``), a lineage chip's link (``InspectorChip_<text>``), or the copy button."""
        if name == COPY_NAME and isinstance(self._state, ic.CellState):
            return self._copy
        return self._buttons[name]

    def button_names(self) -> list[str]:
        return list(self._buttons) + ([COPY_NAME] if isinstance(self._state, ic.CellState) else [])

    def foot(self) -> QWidget:
        """The row under the sections that holds *Copy values*."""
        return self._foot

    def sections(self) -> list[CollapsibleSection]:
        """The sections of the page on show, top to bottom."""
        return list(self._sections.values())

    def more_section(self) -> CollapsibleSection | None:
        found = self.findChildren(CollapsibleSection, MORE_NAME)
        return found[0] if found else None

    def link_chip(self) -> LinkStateChip | None:
        found = self.findChildren(LinkStateChip, CHIP_NAME)
        return found[0] if found else None

    def texts(self) -> list[str]:
        """Every label's and button's text on the page, top to bottom: what a person could read."""
        page = self._page
        if page is None:
            return []
        found = [w for w in page.findChildren(QWidget) if isinstance(w, (QLabel, QAbstractButton)) and w.text()]
        return [w.text() for w in sorted(found, key=lambda w: (w.mapTo(page, w.rect().topLeft()).y(), w.mapTo(page, w.rect().topLeft()).x()))]

    # ── showing a state ─────────────────────────────────────────────────────────────────────────────────────

    def show_cell(self, state: ic.CellState) -> None:
        self.show_state(state)

    def show_summary(self, state: ic.SummaryState) -> None:
        self.show_state(state)

    def show_pair(self, state: ic.PairState) -> None:
        self.show_state(state)

    def show_state(self, state: ic.InspectorState) -> None:
        """Draw *state*, whichever of the three it is (a state equal to the one shown is not drawn again, so a hover that
        changes nothing costs nothing)."""
        if state == self._state and self._page is not None:
            return
        self._state = state
        self._render()

    def _render(self) -> None:
        state = self._state
        if state is None:
            return
        if self._legend_in_summary:
            self._legend.setParent(self)         # out of the old page before it is deleted
            self._legend.hide()
        self._buttons, self._values, self._sections = {}, {}, {}
        page = QWidget()
        lay = QVBoxLayout(page)
        # The app inspector's page padding (its header above already pads the top), and the Properties panel's gap
        # between sections.
        s = theme.Spacing
        lay.setContentsMargins(s.sm, 0, s.sm, s.sm)
        lay.setSpacing(s.sm)
        if isinstance(state, ic.CellState):
            self._build_cell(lay, state)
        elif isinstance(state, ic.PairState):
            self._build_pair(lay, state)
        else:
            self._build_summary(lay, state)
        lay.addStretch(1)
        self._page = page
        self._scroll.setWidget(page)             # the scroll area owns it, and deletes the page it had
        self._sync_foot()

    # ── building blocks ─────────────────────────────────────────────────────────────────────────────────────

    def _label(self, text: str, role: str, parent: QWidget | None = None, *, wrap: bool = False) -> QLabel:
        label = QLabel(text, parent)
        label.setProperty("textRole", role)
        label.setWordWrap(wrap)
        return label

    def _section(self, lay: QVBoxLayout, title: str, *, name: str = "") -> QGridLayout:
        """A section of the Properties panel's kind (a fold on a card, ranked below the header), and its label / value grid,
        the Properties panel's own (``dock_grid``). It keeps the fold a person gave it across a redraw; the per-channel
        statistics start folded."""
        expanded = self._more_open if title == MORE_TITLE else title not in self._folded
        section = CollapsibleSection(title, expanded=expanded, animated=False, level=GROUP)
        if name:
            section.setObjectName(name)
        section.toggled.connect(lambda on, t=title: self._remember_fold(t, on))
        self._sections[title] = section
        lay.addWidget(section)
        return dock_grid(section)

    def _remember_fold(self, title: str, on: bool) -> None:
        if title == MORE_TITLE:
            self._more_open = on
        elif on:
            self._folded.discard(title)
        else:
            self._folded.add(title)

    @staticmethod
    def _caption(grid: QGridLayout, r: int, text: str) -> None:
        """Row *r*'s label, drawn as the Properties panel draws its labels, and the row as tall as one of its rows, which
        holds a field (``control_row_height``)."""
        caption = QLabel(text)
        caption.setWordWrap(True)
        grid.addWidget(caption, r, 0, Qt.AlignVCenter)
        grid.setRowMinimumHeight(r, control_row_height())

    def _row(self, grid: QGridLayout, label: str, value: QWidget) -> None:
        """A label / value row at the foot of *grid*: the value in the field column."""
        r = grid.rowCount() if grid.count() else 0
        self._caption(grid, r, label)
        grid.addWidget(value, r, 1, Qt.AlignVCenter)

    @staticmethod
    def _full(grid: QGridLayout, widget: QWidget) -> None:
        """A row across both columns at the foot of *grid*: a sentence, or a value that names itself."""
        grid.addWidget(widget, grid.rowCount() if grid.count() else 0, 0, 1, 2)

    def _button(self, text: str, name: str, slot, *, kind: str = buttons.DEFAULT) -> QWidget:
        button = buttons.button(text, kind)
        button.setObjectName(name)
        button.clicked.connect(lambda _c=False: slot())
        self._buttons[name] = button
        return button

    def _left(self, widget: QWidget) -> QWidget:
        """*widget* at its own size at the left of its cell (a button in a form's field column would fill it)."""
        host = QWidget()
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(widget)
        row.addStretch(1)
        return host

    def _chips(self, chips: tuple[ic.Chip, ...]) -> QWidget:
        """Links to relatives as the app's chip that goes to a cell (``widgets.focus_chip.FocusChip``, the status bar's): a
        pill whose text is the link, without the status bar's dot and ✕."""
        host = QWidget()
        flow = FlowLayout(host, 0, theme.Spacing.xs, theme.Spacing.xs)
        for chip in chips:
            pill = FocusChip(host, tooltip=f"Go to cell {chip.label} at {chip.timepoint}", dot=False, clearable=False)
            pill.setItem(chip.text)
            pill.activated.connect(lambda c=chip: self.jump_requested.emit(c.timepoint, c.label))
            # Found by its key, not renamed: the chip's look is keyed on its text button's own name (``#FocusChipText``).
            self._buttons[CHIP_PREFIX + chip.text] = pill.button()
            flow.addWidget(pill)
        return host

    def _value(self, name: str, text: str, tip: str = "") -> QLabel:
        label = self._label(text, VALUE_ROLE, wrap=True)
        if text == ic.NOT_MEASURED:
            _quiet(label)
        if tip:
            label.setToolTip(tip)
        self._values[name] = label
        return label

    # ── one cell ────────────────────────────────────────────────────────────────────────────────────────────

    def _build_cell(self, lay: QVBoxLayout, cell: ic.CellState) -> None:
        self._heading.setText(f"{HOVERING} · {cell.title}" if cell.hovering else cell.title)
        title = self._label(cell.subtitle, "label" if cell.hovering else "body", wrap=True)
        lay.addWidget(title)
        self._values["track"] = title
        chip = LinkStateChip(cell.link_state, self)
        chip.setObjectName(CHIP_NAME)
        chip.setToolTip(states.MEANINGS[cell.link_state])
        lay.addWidget(self._left(chip))
        if cell.focused:
            lay.addWidget(self._cell_actions(cell))

        grid = self._section(lay, "Lineage")
        self._row(grid, "Parent", self._chips((cell.parent,)) if cell.parent else self._none())
        self._row(grid, "Daughters", self._chips(cell.daughters) if cell.daughters else self._none())
        ends = tuple(c for c in (cell.track_start, cell.track_end) if c is not None)
        self._row(grid, "Track", self._chips(ends) if ends else self._none())

        grid = self._section(lay, "Measurements")
        for m in cell.measures:
            self._row(grid, m.name, self._value(m.name, m.value, m.reason))
        for note in cell.notes:
            self._full(grid, self._label(note, "help", wrap=True))
        if cell.more:
            grid = self._section(lay, MORE_TITLE, name=MORE_NAME)
            for m in cell.more:
                self._row(grid, m.name, self._value(m.name, m.value, m.reason))

        grid = self._section(lay, "Status")
        self._full(grid, self._label(", ".join(cell.status) if cell.status else "Original", VALUE_ROLE, wrap=True))
        if cell.excluded_by:
            self._full(grid, self._label(f"Excluded by: {', '.join(cell.excluded_by)}", "help", wrap=True))

        grid = self._section(lay, "Edits to this cell")
        if not cell.edits:
            self._full(grid, self._label("None in this window.", "help"))
        for edit in cell.edits:
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(self._label(edit.words, "help", wrap=True), 1)
            row.addWidget(self._button("Undo", UNDO_PREFIX + edit.key, lambda k=edit.key: self.undo_requested.emit(k),
                                       kind=buttons.QUIET))
            self._full(grid, line)

    def _cell_actions(self, cell: ic.CellState) -> QWidget:
        """Under the identity of a cell that is the focus (a chip, a count or a jump went to it): the next cell in the same link state (what a count in the
        summary goes through, one cell at a time), and the way back to the summary."""
        host = QWidget()
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.Spacing.xs)
        following = cell.next_like_this
        if following is not None:
            button = self._button(f"Next: {cell.state_word.lower()}", NEXT_NAME,
                                  lambda: self.jump_requested.emit(cell.timepoint, following), kind=buttons.QUIET)
            button.setToolTip(f"Go to the next cell in this frame that is {cell.state_word.lower()}: cell {following}.")
            row.addWidget(button)
        back = self._button("Frame summary", SUMMARY_NAME, self.summary_requested.emit, kind=buttons.QUIET)
        back.setToolTip("Let go of this cell and show the frame's summary.")
        row.addWidget(back)
        row.addStretch(1)
        return host

    def _none(self) -> QLabel:
        return _quiet(self._label("none", VALUE_ROLE))

    def copy_values(self) -> None:
        """Put the cell shown on the clipboard as text (:meth:`.inspector_compute.CellState.copy_text`)."""
        if isinstance(self._state, ic.CellState):
            QGuiApplication.clipboard().setText(self._state.copy_text())

    # ── the frame ───────────────────────────────────────────────────────────────────────────────────────────

    def _build_summary(self, lay: QVBoxLayout, s: ic.SummaryState) -> None:
        self._heading.setText("Frame" if s.timepoint is None else f"Frame {s.frame} of {s.frames}")
        if s.timepoint is None:
            lay.addWidget(self._label("No frame is on show.", "help", wrap=True))
            return
        lay.addWidget(self._label(f"{s.timepoint} · {s.cells} cell{'s' if s.cells != 1 else ''}", "body"))
        lay.addWidget(self._label(NOTHING_PICKED, "help", wrap=True))
        grid = self._section(lay, "Cells by link state")
        for line in s.counts:
            button = self._button(str(line.count), COUNT_PREFIX + line.state,
                                  lambda ln=line: self.jump_requested.emit(s.timepoint, ln.labels[0]))
            button.setEnabled(line.count > 0)
            button.setToolTip(states.MEANINGS[line.state] + (" Press to go to the first one." if line.count else ""))
            self._row(grid, line.word, self._left(button))
        grid = self._section(lay, "Lost from the previous frame")
        lost = ", ".join(str(v) for v in s.lost)
        self._full(grid, self._label(lost, VALUE_ROLE, wrap=True) if s.lost else self._label("none", "help"))
        # A section's title is one line in a 280 px column, so the reach of the count is said under it.
        grid = self._section(lay, "Problems ahead")
        self._full(grid, self._label("From this frame to the end of the field.", "help", wrap=True))
        for problem in s.problems:
            button = self._button(str(problem.count), PROBLEM_PREFIX + problem.kind,
                                  lambda k=problem.kind: self.problem_requested.emit(k))
            button.setEnabled(problem.count > 0)
            self._row(grid, problem.word, self._left(button))
        grid = self._section(lay, "Edits")
        self._full(grid, self._label(s.saved, "help", wrap=True))
        if self._legend_in_summary:
            self._full(self._section(lay, "Outline colors"), self._legend)
            self._legend.show()

    # ── two cells ───────────────────────────────────────────────────────────────────────────────────────────

    def _build_pair(self, lay: QVBoxLayout, pair: ic.PairState) -> None:
        self._heading.setText(f"{pair.mode} · {len(pair.columns)} cells")
        lay.addWidget(self._label(pair.sentence, "help", wrap=True))
        # The Properties panel's grid, with one value column per cell beside the dock's label column.
        grid = self._section(lay, "The two cells")
        swap = pair.mode == tc.SWAP
        rows = [("State", lambda c: states.WORDS[c.link_state]),
                ("Track", lambda c: "none" if c.track_id is None else str(c.track_id)),
                ("Area (px)", lambda c: c.area),
                ("Parent now", lambda c: c.parent_now)]
        if swap:
            rows.append(("Parent after", lambda c: c.parent_after))
        for k, column in enumerate(pair.columns, start=1):
            grid.setColumnStretch(k, 1)
            grid.addWidget(self._label(f"Cell {column.label}", "label"), 0, k)
        for r, (name, getter) in enumerate(rows, start=1):
            self._caption(grid, r, name)
            for k, column in enumerate(pair.columns, start=1):
                text = getter(column)
                value = self._label(text, VALUE_ROLE, wrap=True)
                if text == ic.NOT_MEASURED:
                    _quiet(value)
                self._values[f"{name}:{column.label}"] = value
                grid.addWidget(value, r, k, Qt.AlignVCenter)
        if not swap:
            grid = self._section(lay, "Merged cell")
            self._row(grid, "Area (px)", self._value("Merged area (px)", pair.merged_area))


# ── feeding it from an editor ───────────────────────────────────────────────────────────────────────────────


class InspectorFeed(QObject):
    """Works out which state the editor is in, reads what it lacks off the GUI thread, and shows it (see the module docstring)."""

    def __init__(self, editor, inspector: CellInspector) -> None:
        super().__init__(inspector)
        self._editor = editor
        self._inspector = inspector
        self._cache: dict[str, ic.FrameRows] = {}
        self._epoch = 0
        self._busy = False
        self._wanted: str | None = None
        self._bridge = None
        self._links_ref = None
        self._signature: tuple = ()
        self._problems: dict[str, list[psc.Address]] | None = None
        self._tracks: dict[tuple[str, int], int] | None = None
        editor.inspectionChanged.connect(self.refresh)
        editor.frameShown.connect(lambda _tp: self.refresh())
        inspector.jump_requested.connect(self._jump)
        inspector.problem_requested.connect(self._problem)
        inspector.undo_requested.connect(self._undo)
        inspector.summary_requested.connect(self._summary)

    # ── the inspector's questions, carried to the editor ────────────────────────────────────────────────────

    def _jump(self, timepoint: str, label: int) -> None:
        if shiboken6.isValid(self._editor):
            self._editor.tools().nav.go_to(timepoint, label, f"Cell {label} at {timepoint}.")

    def _problem(self, kind: str) -> None:
        if shiboken6.isValid(self._editor):
            self._editor.tools().nav.jump(kind)

    def _summary(self) -> None:
        if shiboken6.isValid(self._editor):
            self._editor.tools().nav.clear_focus()

    def _undo(self, key: str) -> None:
        if not shiboken6.isValid(self._editor):
            return
        tools = self._editor.tools()
        entry = tools.history.entry(key)
        if entry is None:
            self._editor.set_message("That edit is no longer among this window's saved edits.")
            return
        tools.undo_entry(entry)

    # ── the read ────────────────────────────────────────────────────────────────────────────────────────────

    def _sync_epoch(self) -> None:
        """What was read stays good until the links table is read again or the window's saved edits change: then it is dropped."""
        editor = self._editor
        history = editor.tools().history
        signature = (tuple(e.ops[0]["id"] for e in history.done if e.ops), len(history.undone))
        if editor._links is not self._links_ref or signature != self._signature:
            self._links_ref, self._signature = editor._links, signature
            self._cache.clear()
            self._epoch += 1
            self._problems = self._tracks = None

    def _read(self, timepoint: str) -> None:
        if self._busy:
            self._wanted = timepoint
            return
        editor = self._editor
        ctx, well, fov, epoch = editor.ctx, editor.well, editor.fov, self._epoch
        if well is None or fov is None:
            return
        self._busy = True

        def job() -> ic.FrameRows:
            return reads.read_frame_rows(ctx, well, fov, timepoint)

        def failed(message: str) -> None:
            log.warning("Tracking inspector: the rows of %s %s could not be read: %s", well, timepoint, message)
            self._landed(epoch, ic.FrameRows(fov, timepoint, error=message))

        self._bridge = run_off_thread(job, on_done=lambda rows: self._landed(epoch, rows), on_failed=failed)

    def _landed(self, epoch: int, rows: ic.FrameRows) -> None:
        if not shiboken6.isValid(self):
            return
        self._busy = False
        if epoch == self._epoch:
            self._cache[rows.timepoint] = rows
        wanted, self._wanted = self._wanted, None
        self.refresh()
        if wanted is not None and wanted not in self._cache:
            self._read(wanted)

    # ── the state ───────────────────────────────────────────────────────────────────────────────────────────

    def reading(self) -> bool:
        return self._busy

    def refresh(self) -> None:
        """Work out the state the editor is in now and show it."""
        editor = self._editor
        if not shiboken6.isValid(editor) or not shiboken6.isValid(self._inspector):
            return
        self._sync_epoch()
        tp, mask = editor.shown_timepoint(), editor.mask()
        timepoints = editor.timepoints()
        cell_states = editor.cell_states()
        if tp is not None and mask is not None and tp not in self._cache:
            self._read(tp)
        rows = None if tp is None else self._cache.get(tp)
        tools = editor.tools()
        links, fov = editor._links, editor.fov
        if self._tracks is None:
            self._tracks = overlay_compute.track_ids(links, fov) if fov else {}
        tracks = self._tracks
        if tp is not None and mask is not None and fov is not None:
            picks = [v for v in tools.picks if v in cell_states]
            if tools.tool in (tc.MERGE, tc.SWAP) and len(picks) >= 2:
                merged = int(np.isin(mask, picks).sum())
                self._inspector.show_state(ic.build_pair(tools.tool, tp, fov, picks, links, cell_states, tracks, rows, merged))
                return
            label, hovering = tools.selected_label(), False
            focused = bool(label) and not picks and not (tools.link_child and tools.link_child[1] == tp)
            if not label:
                label, hovering = editor.hover_label(), True
            if label and label in cell_states:
                self._inspector.show_state(ic.build_cell(
                    label, tp, timepoints, fov, links, cell_states[label], tracks, rows, tools.history.done,
                    hovering=hovering, reading=self._busy, focused=focused, cell_states=cell_states))
                return
        if self._problems is None:
            self._problems = {kind: psc.problem_cells(kind, links, editor._bounds, timepoints, fov) for kind in psc.KINDS} if fov else {}
        self._inspector.show_state(ic.build_summary(
            tp, timepoints, cell_states, editor.ghost_labels(), self._problems, len(tools.history.done), reading=self._busy))


def attach_inspector(editor, parent: QWidget | None = None) -> CellInspector:
    """Build a :class:`CellInspector` for *editor*, connect it to the editor's signals and tools, and return it, unplaced: the
    caller adds it to a layout. The editor keeps it as ``editor.cell_inspector``. It shows the editor's state at once."""
    inspector = CellInspector(parent)
    feed = InspectorFeed(editor, inspector)
    editor.cell_inspector = inspector
    feed.refresh()
    return inspector
