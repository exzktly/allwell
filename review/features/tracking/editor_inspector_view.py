"""The editor's cell inspector: a 280 px column that says what the cell under the pointer, or the picked cell, is (rows U30 to U32).

:class:`CellInspector` is a plain widget. Hand it a state from :mod:`.inspector_compute` (:meth:`~CellInspector.show_cell`,
:meth:`~CellInspector.show_summary`, :meth:`~CellInspector.show_pair`, or :meth:`~CellInspector.show_state` for any of them) and it
draws it; it reads no data and knows no editor. What it asks of the world it says in signals: :attr:`~CellInspector.jump_requested`
(a relative, a lost cell or a link state's entry was pressed: go to this frame and focus this cell),
:attr:`~CellInspector.summary_requested` (let the focus go) and :attr:`~CellInspector.undo_requested` (an *Undo* link: withdraw
that edit).

:func:`attach_inspector` is the other half. It builds an inspector for a :class:`~.editor_view.TrackEditor`, and feeds it: when
the editor says the cell it is reading changed (``inspectionChanged``) or a frame was drawn (``frameShown``) the feed works out
which of the three states is true now and shows it, and it carries the signals back to the editor's own navigator and tools
(``Navigator.go_to`` / ``Navigator.clear_focus`` / ``EditorTools.undo_entry``). It also redraws when the editor's key to the
colors changes (``legendChanged``: the color mode, the peek). It does not place the widget: the caller adds
:attr:`attach_inspector`'s result to the editor's layout, and the editor's layout is not this module's.

**Which state.** Two cells picked for Swap or Merge: the pair. Otherwise the cell the tools picked (a *Link*'s child, the first
cell another tool picked, or the focus a jump chose): that cell. Otherwise the cell under the pointer, headed *Hovering*. With
none of these the frame's summary.

**Off the GUI thread.** A cell's measurements are read for the whole frame at once on a worker
(:func:`._inspector_reads.read_frame_rows`) when a frame lands, and kept until something that could change them is saved
(the links table was read again, the window's saved edits changed, or the well's held rows were re-projected: ``rows_version``).
When a mask operation has been withdrawn (an Undo, or a discard) and the re-measurement that follows has not landed
(:func:`.controller.mask_landing_pending`, ``rows_version`` not yet moved), the held frame still carries the values the withdrawn
edit projected, and no plan is left to correct them. The rows are then read only while a saved mask edit remains (its plan can
cover a cell), and only the cells the plan covers (``FrameRows.reshaped | created``) show a measurement; every other cell, a
pair's missing areas and the summary read as *reading* until the landing, which bumps ``rows_version`` (dropping every read taken
before it) and emits the editor's ``inspectionChanged``. After a plain Redraw, Split or Merge nothing is held back: the held rows
plus the plan's neighbour overlay are right for every cell. While the read is out, or a withdrawal's landing is awaited, the
inspector says so and shows what it already knows (identity, lineage, status); a hover costs a dictionary lookup, never a read.

**The summary is the key to the colors (row U47).** Each *Cells by link state* row is that state's entry: its swatch (the
square outlined in the state's ink, :func:`.editor_legend_view.swatch`, the inks read through ``link_ink``) and its word, a
quiet button that goes to the first such cell, with the count at the right. Under them the key's other entries
(:attr:`.inspector_compute.SummaryState.extras`): the track line when the outlines are by track (the link-state rows then
carry no swatch, since they key no outline) and the previous frame while ``P`` is held. The ghost's entry is on the lost
cells themselves: each is a quiet button with the dashed swatch that steps to that cell in the previous frame. With the
inspector folded, the editor shows the same entries as one caption line beside the lineage band's key
(:class:`.editor_legend_view.EditorLegend`).

**Counts and values (row U48).** Every count is a plain number in the ``number`` role at the right edge of its card, so the
counts of every section stand in one column; the problems ahead are counts, not buttons (the frame bar's *Jump to* is that
action). A measurement's value is in the ``number`` role too, right-aligned, so decimals line up. A folded section shows a
summary of what it holds on its header, as the Properties panel's sections do (:func:`.inspector_compute.section_summaries`).

**The look is the app's right-hand inspector's (row U35).** Nothing here is styled of its own: the column takes a docked
panel's look (``widgets.docked_panel.take_docked_look``: the rail's ground, a hairline on the edge facing the strip); the header
is the app inspector's (``widgets.inspector.Inspector``: the title in its ``role="heading"`` label; the column folds from the
handle on its left edge, ``editor_layout_view.InspectorColumn``, not from a button in this header); every group of rows is a ``CollapsibleSection`` at ``level=GROUP`` holding the Properties
panel's own label / value grid (``widgets.collapsible_section.dock_grid``: a ``Metrics.dock_label_w`` label column, each row as
tall as a Properties row's field, ``control_row_height``); a link to a relative is a quiet button, each row's label above its
links, which flow on one line across the card; and *Copy values* sits in a foot under the scrolling sections, at the right, in the ``OverflowRow`` the
Properties panel's own commands sit in. Under it, the column's last line is its footer, which the editor lends its jump
row (the three jumps and the auto-advance switch, one ``OverflowRow`` line, rows U68, U70: :meth:`CellInspector.set_footer_row`),
so the column runs the window's height and ends with its commands, as the Properties sidebar does. A section a person folds stays folded while the
page is rebuilt for the next cell.

**Collapsing.** The fold handle on the column's left edge (row U65) folds the inspector away and opens it again
(:meth:`CellInspector.set_open`); folded it takes no width, and the handle stays at the window's right edge. The choice is the
app setting ``tracking/editor_inspector_open`` (``core.app_settings``), the way the other GUI preferences are kept.

**The title's line (row U74).** The title starts at the column's top, under the header's own ``Spacing.sm`` margin, in every
state: it is not lowered to the strip's caption line, which left an empty band of about 90 px over it whenever the editor's
notice sat over the middle frame.
"""

from __future__ import annotations

import dataclasses
import logging

import numpy as np
import shiboken6
from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter
from PySide6.QtWidgets import QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from core import app_settings as settings
from core.worker_bridge import run_off_thread
from review.data import dataset_dims, frame_load, track_join, track_store
from review.data.focus_gate import focus_label
from review.domain import z_view
from review.features.tracking import _inspector_reads as reads
from review.features.tracking import controller as trc
from review.features.tracking import editor_header_compute as hc
from review.features.tracking import editor_legend_compute as lc
from review.features.tracking import editor_tools_compute as tc
from review.features.tracking import inspector_compute as ic
from review.features.tracking import link_state_compute as states
from review.features.tracking import overlay_compute
from review.features.tracking import problem_search_compute as psc
from review.features.tracking import roundtrip_compute as rtc
from review.features.tracking.editor_legend_view import entry_swatches, swatch
from review.features.tracking.viewer_view import link_ink
from ui import buttons, text_roles, theme
from widgets.collapsible_section import GROUP, CollapsibleSection, dock_grid
from widgets.elided_label import ElidedLabel
from widgets.docked_panel import take_docked_look
from widgets.flow_layout import FlowLayout
from widgets.overflow_row import OverflowRow
from widgets.settling_scroll_area import SettlingScrollArea
from widgets.status_chip import StatusChip
from widgets.stepper import control_row_height

log = logging.getLogger(__name__)

#: The app setting that remembers whether the column is open, and the object names a test or a layout finds the parts by.
OPEN_KEY = "tracking/editor_inspector_open"
FOOTER_NAME = "TrackEditorInspectorFooter"
INSPECTOR_NAME, CHIP_NAME = "TrackEditorInspector", "TrackEditorInspectorLink"
NEXT_NAME, SUMMARY_NAME = "InspectorNext", "InspectorSummary"
COPY_NAME, MORE_NAME = "TrackEditorInspectorCopy", "TrackEditorInspectorMore"
COUNT_PREFIX, UNDO_PREFIX, CHIP_PREFIX, LOST_PREFIX = "InspectorCount_", "InspectorUndo_", "InspectorChip_", "InspectorLost_"
#: The name over each picked cell's block of rows in the two-cell view: ``InspectorPairHead_<label>`` (row U82).
PAIR_HEAD_PREFIX = "InspectorPairHead_"
#: The object name of a folded section's summary on its header, and of an entry of the key under the link-state rows.
SUMMARY_VALUE_NAME, KEY_PREFIX = "InspectorSectionSummary", "InspectorKey_"

HOVERING = "Hovering"
NOTHING_PICKED = "Nothing is picked. Hover a cell to read it, or click it to pin it."
COPY_TEXT, COPY_TIP = "Copy values", "Copy this cell's identity and measurements to the clipboard."
MORE_TITLE = ic.MORE_TITLE
#: The text role a value or a count is drawn in, right-aligned so the digits of a column line up.
VALUE_ROLE = text_roles.NUMBER
#: Where a value sits in its cell: at the card's inner right edge.
VALUE_ALIGN = Qt.AlignRight | Qt.AlignVCenter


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
        # The chip's own dot keeps its place in the row but not its tone's fill: the state's ink is no tone of the
        # theme's, so the chip paints the dot itself (no style sheet is set on a widget outside the theme).
        self._dot.setProperty("statusDot", False)
        self.set_state(state)

    def set_state(self, state: str) -> None:
        self._ink = link_ink(state)
        self.setText(states.WORDS[state])
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self._ink))
        painter.drawEllipse(QRectF(self._dot.geometry()))
        painter.end()

    def ink(self) -> str:
        return self._ink


def _quiet(label: QLabel) -> QLabel:
    """Draw *label* in the quiet ink an unset value takes (``textRole`` sheets key it on ``unset``)."""
    label.setProperty("unset", True)
    return label


class CellInspector(QWidget):
    """The inspector column (see the module docstring)."""

    jump_requested = Signal(str, int)         # timepoint, label: go to that frame and focus that cell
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
        self._buttons: dict[str, QWidget] = {}
        self._values: dict[str, QLabel] = {}
        self._sections: dict[str, CollapsibleSection] = {}
        self._summaries: dict[str, str] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # The header is the app inspector's (``widgets.inspector.Inspector``): its title in the section-heading text role. The column folds
        # from the handle on its left edge (editor_layout_view.InspectorColumn), so the header holds no fold button.
        s = theme.Spacing
        self._head = QWidget(self)
        head = QHBoxLayout(self._head)
        head.setContentsMargins(s.sm, s.sm, s.sm, s.sm)
        head.setSpacing(s.sm)
        self._heading = QLabel("", self._head)
        self._heading.setProperty("textRole", "sectionHeading")
        self._heading.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._heading.setTextFormat(Qt.PlainText)
        head.addWidget(self._heading, 1)
        self._head_lay = head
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
        # The footer line the editor lends its jump row to while the column is open (row U68): last, at the panel's foot,
        # as the Properties sidebar's commands are.
        self._footer = QWidget(self)
        self._footer.setObjectName(FOOTER_NAME)
        footer = QVBoxLayout(self._footer)
        footer.setContentsMargins(s.sm, 0, s.sm, s.sm)
        footer.setSpacing(0)
        self._footer.hide()
        root.addWidget(self._footer)
        self._footer_row: QWidget | None = None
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
        self._head.setVisible(self._open)
        self._scroll.setVisible(self._open)
        self._sync_foot()
        width = theme.Metrics.cell_inspector_w if self._open else 0     # folded: only the column's handle is left
        self.setMinimumWidth(width)
        self.setMaximumWidth(width)

    def _sync_foot(self) -> None:
        """The foot holds *Copy values*, which copies a cell: it is shown while the column is open on one. The footer line shows
        while the column is open and holds a row."""
        self._foot.setVisible(self._open and isinstance(self._state, ic.CellState))
        self._footer.setVisible(self._open and self._footer_row is not None)

    def set_footer_row(self, row: QWidget) -> None:
        """Put *row* (the editor's jump row) at the column's foot, under *Copy values* (row U68)."""
        if self._footer_row is row:
            return
        self._footer_row = row
        row.setParent(self._footer)
        self._footer.layout().addWidget(row)
        row.show()
        self._sync_foot()

    def take_footer_row(self) -> QWidget | None:
        """Take the footer's row out (the caller places it elsewhere) and return it; ``None`` when there is none."""
        row, self._footer_row = self._footer_row, None
        if row is not None:
            self._footer.layout().removeWidget(row)
        self._sync_foot()
        return row

    def footer(self) -> QWidget:
        """The line at the column's foot the editor's jump row is lent to."""
        return self._footer

    def title_baseline(self) -> int:
        """Where the title's baseline is, from the inspector's top."""
        return self._head.y() + self._heading.y() + self._heading.contentsRect().top() + self._label_text_top() + \
            self._heading.fontMetrics().ascent()

    def _label_text_top(self) -> int:
        """The text's top inside the title label: it is vertically centred in the label's contents."""
        return max((self._heading.contentsRect().height() - self._heading.fontMetrics().height()) // 2, 0)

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
        """A pressable part by object name: a link state's entry (``InspectorCount_<state>``), a lost cell
        (``InspectorLost_<label>``), an edit's *Undo* (``InspectorUndo_<key>``), a relative (``InspectorChip_<text>``), or the
        copy button."""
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
        self._buttons, self._values, self._sections = {}, {}, {}
        self._summaries = ic.section_summaries(state)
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
        statistics start folded. Folded, its header shows what it holds in the help role, at the right, as a Properties
        section's preview does (:func:`.inspector_compute.section_summaries`)."""
        expanded = self._more_open if title == MORE_TITLE else title not in self._folded
        section = CollapsibleSection(title, expanded=expanded, animated=False, level=GROUP)
        if name:
            section.setObjectName(name)
        words = self._summaries.get(title, "")
        if words:
            preview = ElidedLabel(words)                        # a long line is cut, never widening the column
            preview.setProperty("textRole", text_roles.HELP)
            preview.setObjectName(SUMMARY_VALUE_NAME)
            section.setValueWidget(preview)
            preview.setVisible(not expanded)
            section.toggled.connect(lambda on, p=preview: p.setVisible(not on))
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
        """A label / value row at the foot of *grid*: the value fills the field column (a value label draws itself at the
        right of it)."""
        r = grid.rowCount() if grid.count() else 0
        self._caption(grid, r, label)
        grid.addWidget(value, r, 1)

    def _stacked(self, grid: QGridLayout, label: str, value: QWidget) -> None:
        """*label* on a line of its own across the card, and *value* across the card under it."""
        caption = QLabel(label)
        self._full(grid, caption)
        self._full(grid, value)

    def _count_row(self, grid: QGridLayout, lead: QWidget, name: str, count: int) -> QLabel:
        """A row across the card: *lead* at the left (a word, or a link state's entry) and the count *count* at the right
        edge, where every count of every section stands, in the number role. The count is kept as value *name*."""
        host = QWidget()
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.Spacing.sm)
        row.addWidget(lead)
        row.addStretch(1)
        number = self._label(str(count), VALUE_ROLE)
        number.setAlignment(VALUE_ALIGN)
        row.addWidget(number)
        self._values[name] = number
        r = grid.rowCount() if grid.count() else 0
        grid.addWidget(host, r, 0, 1, 2)
        grid.setRowMinimumHeight(r, control_row_height())
        return number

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
        """Links to relatives as quiet buttons, the app's button for a command that sits beside others, flowing on one line
        and onto the next only when the column is too narrow for them."""
        host = QWidget()
        flow = FlowLayout(host, 0, theme.Spacing.xs, theme.Spacing.xs)
        for chip in chips:
            button = self._button(chip.text, CHIP_PREFIX + chip.text,
                                  lambda c=chip: self.jump_requested.emit(c.timepoint, c.label), kind=buttons.QUIET)
            button.setToolTip(f"Go to cell {chip.label} at {chip.timepoint}")
            button.setMinimumHeight(control_row_height())        # a hit target as tall as a field (row U63)
            flow.addWidget(button)
        return host

    def _value(self, name: str, text: str, tip: str = "") -> QLabel:
        label = self._label(text, VALUE_ROLE, wrap=True)
        label.setAlignment(VALUE_ALIGN)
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

        # A relative's link names its frame (``5 @ 04h00m``): two of them are wider than the field column of a 280 px column,
        # so each row's label stands above its links, which flow on one line across the card (a field's label may stand
        # above it or beside it, ``ui.text_roles``).
        grid = self._section(lay, "Links")
        self._stacked(grid, cell.parent_name, self._chips((cell.parent,)) if cell.parent else self._none())
        self._stacked(grid, cell.daughters_name, self._chips(cell.daughters) if cell.daughters else self._none())
        ends = tuple(c for c in (cell.track_start, cell.track_end) if c is not None)
        self._stacked(grid, "Track", self._chips(ends) if ends else self._none())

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
        label = _quiet(self._label("none", VALUE_ROLE))
        label.setAlignment(VALUE_ALIGN)
        return label

    def copy_values(self) -> None:
        """Put the cell shown on the clipboard as text (:meth:`.inspector_compute.CellState.copy_text`)."""
        if isinstance(self._state, ic.CellState):
            QGuiApplication.clipboard().setText(self._state.copy_text())

    # ── the frame ───────────────────────────────────────────────────────────────────────────────────────────

    def _build_summary(self, lay: QVBoxLayout, s: ic.SummaryState) -> None:
        self._heading.setText(ic.SUMMARY_HEADING)
        if s.timepoint is None:
            lay.addWidget(self._label("No frame is on show.", "help", wrap=True))
            return
        lay.addWidget(self._label(f"{s.timepoint} · {s.cells} cell{'s' if s.cells != 1 else ''}", "body"))
        if s.z_note:
            lay.addWidget(self._label(s.z_note, "help", wrap=True))
        lay.addWidget(self._label(NOTHING_PICKED, "help", wrap=True))
        side = self.fontMetrics().height() * 3 // 4
        dpr = self.devicePixelRatioF()
        grid = self._section(lay, "Cells by link state")
        for line in s.counts:
            entry = self._button(line.word, COUNT_PREFIX + line.state,
                                 lambda ln=line: self.jump_requested.emit(s.timepoint, ln.labels[0]), kind=buttons.QUIET)
            # The row is the state's entry in the key: its swatch, unless the outlines are by track and key no state.
            mark = swatch(None if s.by_track else link_ink(line.state), side, dpr=dpr)
            icon = QIcon()
            for mode in (QIcon.Normal, QIcon.Disabled):         # a state with no cell here still shows its ink
                icon.addPixmap(mark, mode)
            entry.setIcon(icon)
            entry.setIconSize(mark.deviceIndependentSize().toSize())
            entry.setEnabled(line.count > 0)
            entry.setToolTip(states.MEANINGS[line.state] + (" Press to go to the first one." if line.count else ""))
            self._count_row(grid, entry, f"count:{line.state}", line.count)
        for extra in s.extras:
            if extra.kind != lc.GHOST:                           # the ghost's entry is on the lost cells below
                self._full(grid, self._key_entry(extra, side, dpr))
        grid = self._section(lay, ic.lost_title(s))
        if s.lost:
            self._full(grid, self._lost(s, side, dpr))
        else:
            self._full(grid, self._label("none", "help"))
        # A section's title is one line in a 280 px column, so the reach of the count is said under it. The counts are
        # numbers, not buttons: the frame bar's Jump to is the action that goes to them.
        grid = self._section(lay, "Problems ahead")
        self._full(grid, self._label("From this frame to the end of the field.", "help", wrap=True))
        for problem in s.problems:
            self._count_row(grid, self._label(problem.word, "label"), f"problem:{problem.kind}", problem.count)
        grid = self._section(lay, "Edits")
        self._full(grid, self._label(s.saved, "help", wrap=True))

    def _key_entry(self, entry: lc.Entry, side: int, dpr: float) -> QWidget:
        """One of the key's entries besides the link states: its swatches and its words, the meaning in the tooltip."""
        host = QWidget()
        host.setObjectName(KEY_PREFIX + entry.kind)
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.Spacing.xs)
        for pm in entry_swatches(entry, side, dpr):
            mark = QLabel(host)
            mark.setPixmap(pm)
            row.addWidget(mark)
        row.addWidget(self._label(entry.word, "help"), 1)
        host.setToolTip(entry.meaning)
        return host

    def _lost(self, s: ic.SummaryState, side: int, dpr: float) -> QWidget:
        """The lost cells as quiet buttons, each with the dashed swatch a ghost is drawn with, stepping to that cell in the
        previous frame."""
        host = QWidget()
        flow = FlowLayout(host, 0, theme.Spacing.xs, theme.Spacing.xs)
        mark = entry_swatches(lc.Entry(lc.GHOST, "ghost", lc.GHOST_WORD, lc.GHOST_MEANING), side, dpr)[0]
        before = s.lost_timepoint
        for label in s.lost:
            button = self._button(f"cell {label}", LOST_PREFIX + str(label),
                                  lambda n=label: self.jump_requested.emit(before, n), kind=buttons.QUIET)
            button.setIcon(QIcon(mark))
            button.setIconSize(mark.deviceIndependentSize().toSize())
            button.setEnabled(before is not None)
            button.setToolTip(f"Cell {label} of {before}: {lc.GHOST_MEANING} Press to go to it.")
            button.setMinimumHeight(control_row_height())        # a hit target as tall as a field (row U63)
            flow.addWidget(button)
        return host

    # ── two cells ───────────────────────────────────────────────────────────────────────────────────────────

    def _build_pair(self, lay: QVBoxLayout, pair: ic.PairState) -> None:
        self._heading.setText(f"{pair.mode} · {len(pair.columns)} cells")
        lay.addWidget(self._label(pair.sentence, "help", wrap=True))
        # The Properties panel's grid as it is (the dock's label column and one value column), one block of rows per cell
        # under the cell's name (row U82). A column per cell beside the label column did not fit the 280 px column: two
        # parents (``30 @ 01h30m``, which never wraps, row U63) and the label column were 312 px wide, so the page was cut
        # off on the right.
        grid = self._section(lay, "The two cells")
        swap = pair.mode == tc.SWAP
        rows = [("State", lambda c: states.WORDS[c.link_state]),
                ("Track", lambda c: "none" if c.track_id is None else str(c.track_id)),
                ("Area (px)", lambda c: c.area),
                ("Parent now", lambda c: c.parent_now)]
        if swap:
            rows.append(("Parent after", lambda c: c.parent_after))
        for k, column in enumerate(pair.columns):
            head = self._label(f"Cell {column.label}", "label")
            head.setObjectName(PAIR_HEAD_PREFIX + str(column.label))
            head.setAlignment(Qt.AlignLeft | Qt.AlignBottom)
            self._full(grid, head)
            if k:                                                    # a gap between one cell's block and the next's
                grid.setRowMinimumHeight(grid.getItemPosition(grid.indexOf(head))[0], control_row_height() + theme.Spacing.sm)
            for name, getter in rows:
                text = getter(column)
                # A state is words, not a number: it keeps the body role, at the same right edge. A parent is one phrase,
                # ``2 @ 01h30m``, never broken between its cell and its time (row U63): it does not wrap.
                value = self._label(text, text_roles.BODY if name == "State" else VALUE_ROLE,
                                    wrap=name not in ("Parent now", "Parent after"))
                value.setAlignment(VALUE_ALIGN)
                if text == ic.NOT_MEASURED:
                    _quiet(value)
                self._values[f"{name}:{column.label}"] = value
                self._row(grid, name, value)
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
        self._held = False                      # a landing is awaited and the state shown holds a value back for it
        self._mask_ids: frozenset | None = None  # the ids of the saved mask operations at the last sync
        self._withdrawn = False                 # a mask operation was withdrawn and the landing that corrects it has not come
        self._withdrawn_at = None               # ``rows_version`` when it was withdrawn: the landing moves it
        self._wanted: str | None = None
        self._bridge = None
        self._links_ref = None
        self._signature: tuple = ()
        self._problems: dict[str, list[psc.Address]] | None = None
        self._tracks: dict[tuple[str, int], int] | None = None
        editor.inspectionChanged.connect(self.refresh)
        editor.frameShown.connect(lambda _tp: self.refresh())
        editor.legendChanged.connect(self.refresh)
        inspector.jump_requested.connect(self._jump)
        inspector.undo_requested.connect(self._undo)
        inspector.summary_requested.connect(self._summary)

    # ── the inspector's questions, carried to the editor ────────────────────────────────────────────────────

    def _jump(self, timepoint: str, label: int) -> None:
        if shiboken6.isValid(self._editor):
            self._editor.tools().nav.go_to(timepoint, label, f"Cell {label} at {timepoint}.")

    def _summary(self) -> None:
        if shiboken6.isValid(self._editor):
            self._editor.tools().nav.clear_focus()

    def _undo(self, key: str) -> None:
        if not shiboken6.isValid(self._editor):
            return
        tools = self._editor.tools()
        entry = tools.history.entry(key)
        if entry is None:
            self._editor.report("That edit is no longer among this window's saved edits.", hc.REFUSED)
            return
        tools.undo_entry(entry)

    # ── the read ────────────────────────────────────────────────────────────────────────────────────────────

    def _sync_epoch(self) -> None:
        """What was read stays good until the links table is read again, the window's saved edits change or the held rows are
        re-projected (``rows_version``, which a mask edit's landing bumps): then it is dropped."""
        editor = self._editor
        history = editor.tools().history
        rows_version = getattr(getattr(getattr(editor.ctx, "state", None), "dataset", None), "rows_version", None)
        signature = (tuple(e.ops[0]["id"] for e in history.done if e.ops), len(history.undone), rows_version)
        mask_ids = frozenset(op["id"] for entry in history.done for op in entry.ops if rtc.is_mask_op(op))
        if self._mask_ids is not None and self._mask_ids - mask_ids:
            self._withdrawn, self._withdrawn_at = True, rows_version      # an Undo, or a discard that took an operation out
        elif self._withdrawn and rows_version != self._withdrawn_at:
            self._withdrawn = False                                       # the landing re-projected the held rows
        self._mask_ids = mask_ids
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
        if wanted is not None and wanted not in self._cache and self._may_read():
            self._read(wanted)

    # ── the state ───────────────────────────────────────────────────────────────────────────────────────────

    def _waiting(self) -> bool:
        """A saved or withdrawn mask edit of the well is still being re-measured: the held rows are not yet its rows."""
        editor = self._editor
        return trc.mask_landing_pending(editor.ctx, editor.well)

    @staticmethod
    def _z_position(editor, timepoint: str, label: int) -> str:
        """The *Z position* line of the cell on show: a whole-volume run's links carry ``z_index``, a 2-D dataset's do not and get
        no line. The Z scale is the run's own record's (``track_store.record_z_scale``), the depth the one the Z bar says: the planes
        acquired (``z_view.acquired_total``, the held pages' count on a dataset no cut touched), left out when a cut's is unknown."""
        links = editor._links
        if "z_index" not in links.columns:
            return ""
        record = track_join.load_for(editor.ctx, editor.well).record
        return ic.z_position_of(links, editor.fov, timepoint, label, track_store.record_z_scale(record),
                                z_view.acquired_total(frame_load.dataset_depth(editor.ctx) or None,
                                                      *dataset_dims.source_planes(editor.ctx)))

    def _holding_back(self) -> bool:
        """Whether the held rows may carry a *withdrawn* edit's values: a landing is awaited and an operation was taken out of
        the saved edits since the last one. After a plain Redraw, Split or Merge the held rows plus the plan's neighbour overlay
        are right for every cell, so nothing is held back."""
        return self._withdrawn and self._waiting()

    def _may_read(self) -> bool:
        """Whether a read may start: not while a withdrawn edit's landing is awaited and no saved mask edit is left to cover a cell."""
        return not self._holding_back() or self._plan_can_cover()

    def _plan_can_cover(self) -> bool:
        """Whether the window has a saved mask edit left, so the well's plan can hold a re-measured cell: with none (every one
        was withdrawn) no plan is left and every value the held frame carries is the withdrawn edit's, so nothing is read."""
        return any(rtc.is_mask_op(op) for entry in self._editor.tools().history.done for op in entry.ops)

    def reading(self) -> bool:
        """A read is out, or a landing is awaited and the state shown holds a measurement back for it."""
        return self._busy or self._held

    def _held_back(self, waiting: bool, rows: ic.FrameRows | None, labels: list[int]) -> bool:
        """Whether the state for *labels* (``[]`` for the summary) lacks a value until the landing: a cell whose measurement
        the plan does not cover (:attr:`FrameRows.reshaped` / ``created``) cannot be trusted before it."""
        if not waiting:
            return False
        covered = frozenset() if rows is None else rows.reshaped | rows.created
        return not labels or not all(n in covered for n in labels)

    def refresh(self) -> None:
        """Work out the state the editor is in now and show it."""
        editor = self._editor
        if not shiboken6.isValid(editor) or not shiboken6.isValid(self._inspector):
            return
        self._sync_epoch()
        tp, mask = editor.shown_timepoint(), editor.mask()
        timepoints = editor.timepoints()
        cell_states = editor.cell_states()
        waiting = self._holding_back()            # until the landing, only the plan's own cells have a trustworthy value
        if tp is not None and mask is not None and tp not in self._cache and self._may_read():
            self._read(tp)
        rows = None if tp is None else self._cache.get(tp)
        if waiting and rows is not None:
            # The plan covers a saved edit's cells (its overlay is already laid over their rows); every other cell's value
            # comes from the held frame, which a withdrawn edit may still have written. Those wait for the landing.
            covered = rows.reshaped | rows.created
            rows = dataclasses.replace(rows, rows={n: r for n, r in rows.rows.items() if n in covered})
        tools = editor.tools()
        links, fov = editor._links, editor.fov
        if self._tracks is None:
            self._tracks = overlay_compute.track_ids(links, fov) if fov else {}
        tracks = self._tracks
        if tp is not None and mask is not None and fov is not None:
            picks = [v for v in tools.picks if v in cell_states]
            if tools.tool in (tc.MERGE, tc.SWAP) and len(picks) >= 2:
                merged = int(np.isin(mask, picks).sum())
                self._held = self._held_back(waiting, rows, picks)
                self._inspector.show_state(ic.build_pair(tools.tool, tp, fov, picks, links, cell_states, tracks, rows, merged,
                                                          reading=self._held))
                return
            label, hovering = tools.selected_label(), False
            focused = bool(label) and not picks and not (tools.link_child and tools.link_child[1] == tp)
            if not label:
                label, hovering = editor.hover_label(), True
            if label and label in cell_states:
                self._held = reading = self._held_back(waiting, rows, [label])
                reading = reading or self._busy
                self._inspector.show_state(ic.build_cell(
                    label, tp, timepoints, fov, links, cell_states[label], tracks, rows, tools.history.done,
                    hovering=hovering, reading=reading, focused=focused, cell_states=cell_states,
                    focus_label=focus_label(editor.ctx, "Edge focus"), z_position=self._z_position(editor, tp, label)))
                return
        self._held = reading = waiting
        reading = reading or self._busy
        if self._problems is None:
            self._problems = {kind: psc.problem_cells(kind, links, editor._bounds, timepoints, fov) for kind in psc.KINDS} if fov else {}
        self._inspector.show_state(ic.build_summary(
            tp, timepoints, cell_states, editor.ghost_labels(), self._problems, len(tools.history.done), reading=reading,
            by_track=editor.colour_by_track(), peeking=editor.peeking(), z_note=editor._z_note()))


def attach_inspector(editor, parent: QWidget | None = None) -> CellInspector:
    """Build a :class:`CellInspector` for *editor*, connect it to the editor's signals and tools, and return it, unplaced: the
    caller adds it to a layout. The editor keeps it as ``editor.cell_inspector``. It shows the editor's state at once."""
    inspector = CellInspector(parent)
    feed = InspectorFeed(editor, inspector)
    editor.cell_inspector = inspector
    feed.refresh()
    return inspector
