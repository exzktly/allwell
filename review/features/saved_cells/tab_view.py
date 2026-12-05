"""The Saved Cells page: every saved cell set and every gate, and how to look at each.

Two lists, because they are two kinds of thing (``collect.py`` says why). Each
row says what the population is and what it does to the analysis now; the
buttons under a list act on its selected row:

* **Saved cell sets** — a line naming every set in force and where (excluded
  from analysis, highlighted on Scatter, shown in Cell Browser), then
  *View in Cell Browser*, *Highlight on scatter*,
  *Exclude from analysis* (each a toggle; one set at a time can be highlighted
  and one excluded), rename and delete.
* **Gates** — *View in Cell Browser* (the cells inside that gate alone) and
  *Manage on Cell Gating*, where a gate is applied to the Included or ON cells.
  Below them, the per-channel intensity floors in force, the other way a cell
  leaves the Included population.
* **Nanowell subsets** (nanowell plates only) — every subset saved on the
  Nanowells page, listed as soon as it is saved there, with how many nanowells
  it keeps and whether it is the page's Subset now; *Use on Nanowells page*
  makes it so.

The page is rebuilt from the stores whenever it is shown and whenever a set
changes (``core/cell_sets.REFRESH_KEYS``), so it never holds a copy that can
disagree with them.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHeaderView, QLabel, QScrollArea,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from review.core.ui_helpers import build_section_header
from review.features.saved_cells import collect, controls
from review.features.saved_cells import controller as ctl
from ui import theme
from widgets.page_body import build_bandless_body
from widgets.flow_layout import FlowLayout
from ui.controls.binding import Binder
from ui.controls.build import render_rows

_SET_COLUMNS = ("Name", "Cells", "From", "In use")
#: A frame or a padding is drawn on both sides of what it surrounds.
_BOTH_SIDES = 2
#: "Inside" rather than "Cells inside": the columns share a phone's width with no sideways scroll (``_table``), and
#: at 76 px the longer heading was cut from both sides. The section hint below says what it counts.
_GATE_COLUMNS = ("Name", "Axes", "Wells", "Inside", "In use")
_SUBSET_COLUMNS = ("Name", "Conditions", "Nanowells", "In use")


class _FittedTable(QTableWidget):
    """A table as tall as its rows, fitted again whenever their heights can change.

    Its cells wrap, so a row's height follows its columns' widths; and the app's
    stylesheet sets the font and padding the rows are measured in. Fitted only
    when the page was built — before the table was shown or styled — a desk row
    kept the height it had at the builder's narrow width (76 px for a 19 px
    row), and a theme switch or phone layout's rescale left every row at the old
    style's height. So the table is fitted again on every change of width and
    whenever it is shown, polished or restyled.
    """

    #: Events after which the rows' heights may have changed with no change of width.
    _REFIT_ON = (QEvent.Type.Show, QEvent.Type.Polish, QEvent.Type.StyleChange,
                 QEvent.Type.FontChange)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            _fit_height(self)

    def event(self, event) -> bool:
        handled = super().event(event)
        if event.type() in self._REFIT_ON:
            _fit_height(self)
        return handled


def _table(parent: QWidget, columns: tuple) -> QTableWidget:
    table = _FittedTable(0, len(columns), parent)
    table.setHorizontalHeaderLabels(list(columns))
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.setWordWrap(True)
    # Columns share the width and their text wraps, so on a phone every column
    # (the "In use" one above all) is on screen rather than scrolled off to the side.
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return table


def _fit_height(table: QTableWidget) -> None:
    """Make *table* exactly as tall as its rows: the page scrolls, the list does not."""
    table.resizeRowsToContents()
    rows = sum(table.rowHeight(r) for r in range(table.rowCount()))
    table.setFixedHeight(table.horizontalHeader().height() + rows + _BOTH_SIDES * table.frameWidth())


def _fill(table: QTableWidget, rows: list[tuple], keys: list[str], keep: str | None) -> None:
    """Replace *table*'s rows, each carrying its key, and reselect *keep* if it is still there."""
    table.blockSignals(True)
    try:
        table.setRowCount(len(rows))
        for r, cells in enumerate(rows):
            for c, text in enumerate(cells):
                item = QTableWidgetItem(str(text))
                item.setData(256, keys[r])
                item.setToolTip(str(text))
                table.setItem(r, c, item)
        table.clearSelection()
        if keep in keys:
            table.selectRow(keys.index(keep))
    finally:
        table.blockSignals(False)
    _fit_height(table)


def _count_text(count) -> str:
    """``"412 of 3,020 (13.6%)"``, or a dash for a gate that was not counted."""
    if count is None:
        return "—"
    inside, of = count
    share = f" ({100.0 * inside / of:.1f}%)" if of else ""
    return f"{inside:,} of {of:,}{share}"


def _selected(table: QTableWidget) -> str | None:
    items = table.selectedItems()
    return items[0].data(256) if items else None


def _button_row(parent: QWidget, lay: QVBoxLayout) -> FlowLayout:
    """A row of buttons that wraps onto more lines where the page is narrow (a phone)."""
    host = QWidget(parent)
    row = FlowLayout(host)
    lay.addWidget(host)
    return row


class _FlowRows:
    """A wrapping row of the page's buttons as a host for ``render_rows``: each control is added to the flow in turn
    (a row's caption is the control's own label or placeholder, so none is drawn)."""

    def __init__(self, flow: FlowLayout) -> None:
        self._flow = flow

    def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
        for w in widgets:
            self._flow.addWidget(w)
        return widgets[0]


class SavedCellsPage(QWidget):
    """The page body; ``refresh`` re-reads both stores."""

    def __init__(self, ctx, parent: QWidget) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._set_rows: list = []
        # The row commands are specs (``controls.SPECS``) kept on the tables' selections by one binder.
        self._binder = Binder(controls.SavedCellsStore(self))
        self._binder.after_refresh(self._sync_details)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.md)
        self._build_sets(lay)
        self._build_gates(lay)
        self._build_subsets(lay)
        lay.addStretch(1)
        self.refresh()

    # ── saved sets ──────────────────────────────────────────────────────────
    def _build_sets(self, lay: QVBoxLayout) -> None:
        lay.addWidget(build_section_header(
            self, "Saved cell sets",
            hint="Cells saved by name with Lasso cells on Spatial or Multivariate. A set is a "
                 "fixed list of cells: saving one changes no number."))
        self.in_force = QLabel("", self)
        self.in_force.setWordWrap(True)
        lay.addWidget(self.in_force)
        self.sets_empty = QLabel(
            "No saved cells yet. Draw round cells with “Lasso cells” on a Spatial map or a "
            "Multivariate projection to save them here.", self)
        self.sets_empty.setProperty("textRole", "help")
        self.sets_empty.setWordWrap(True)
        lay.addWidget(self.sets_empty)
        self.sets = _table(self, _SET_COLUMNS)
        self.sets.itemSelectionChanged.connect(self._binder.refresh)
        lay.addWidget(self.sets)
        self.set_detail = QLabel("", self)
        self.set_detail.setProperty("textRole", "help")
        self.set_detail.setWordWrap(True)
        lay.addWidget(self.set_detail)
        render_rows(_FlowRows(_button_row(self, lay)), self._specs("view_set", "highlight", "exclude"), self._binder)
        edit = _button_row(self, lay)
        render_rows(_FlowRows(edit), self._specs("rename", "delete"), self._binder)
        self.view_set, self.highlight, self.exclude, self.name, self.delete = (
            self._binder.widget(i) for i in ("view_set", "highlight", "exclude", "rename", "delete"))
        # Wide enough for its placeholder, so a name is read from its start.
        self.name.setMinimumWidth(self.name.fontMetrics().horizontalAdvance(
            self.name.placeholderText()) + _BOTH_SIDES * theme.Spacing.md)

    @staticmethod
    def _specs(*ids: str) -> list:
        return [spec for i in ids for spec in controls.SPECS if spec.id == i]

    def _sync_details(self) -> None:
        """What the selected set is: when it was saved, its note, its wells, why it is stale."""
        name = _selected(self.sets)
        row = next((r for r in self._set_rows if r.name == name), None)
        detail = []
        if row is not None:
            if row.created:
                detail.append(f"Saved {row.created.replace('T', ' ')}")
            if row.note:
                detail.append(row.note)
            detail.append("Wells: " + ", ".join(row.wells))
            if row.stale:
                detail.append(row.stale)
        self.set_detail.setText(" · ".join(detail))
        self.set_detail.setVisible(bool(detail))
        self.name.setCursorPosition(0)

    # ── gates ───────────────────────────────────────────────────────────────
    def _build_gates(self, lay: QVBoxLayout) -> None:
        lay.addWidget(build_section_header(
            self, "Gates",
            hint="Rectangles drawn on the per-cell Scatter. A gate is a rule over two "
                 "measurements, so it takes whatever cells are loaded; it changes the analysis "
                 "only where Cell Gating applies it. Inside: the cells inside the gate, at every timepoint in the "
                 "wells it was drawn on, of the cells every other layer keeps."))
        self.gates_empty = QLabel(
            "No gates yet. Draw one on the Scatter Plot's per-cell view with “Draw gate”.", self)
        self.gates_empty.setProperty("textRole", "help")
        self.gates_empty.setWordWrap(True)
        lay.addWidget(self.gates_empty)
        self.gates = _table(self, _GATE_COLUMNS)
        self.gates.itemSelectionChanged.connect(self._binder.refresh)
        lay.addWidget(self.gates)
        render_rows(_FlowRows(_button_row(self, lay)), self._specs("view_gate", "manage"), self._binder)
        self.view_gate, self.manage = self._binder.widget("view_gate"), self._binder.widget("manage")
        self.intensity = QLabel("", self)
        self.intensity.setProperty("textRole", "help")
        self.intensity.setWordWrap(True)
        lay.addWidget(self.intensity)

    # ── nanowell subsets ────────────────────────────────────────────────────
    def _build_subsets(self, lay: QVBoxLayout) -> None:
        self.subsets_header = build_section_header(
            self, "Nanowell subsets",
            hint="Subsets saved on the Nanowells page. A subset is a rule over nanowells — their starting "
                 "cells, a metric, their place in the array — so it takes whatever nanowells are read. The "
                 "page's Subset decides which nanowells its views and the Scatter Plot's nanowell scatter draw.")
        lay.addWidget(self.subsets_header)
        self.subsets_empty = QLabel(
            "No saved subsets yet. Build one with “Subset” on the Nanowells page and save it there.", self)
        self.subsets_empty.setProperty("textRole", "help")
        self.subsets_empty.setWordWrap(True)
        lay.addWidget(self.subsets_empty)
        self.subsets = _table(self, _SUBSET_COLUMNS)
        self.subsets.itemSelectionChanged.connect(self._binder.refresh)
        lay.addWidget(self.subsets)
        self.subset_row = _button_row(self, lay)
        render_rows(_FlowRows(self.subset_row), self._specs("use_subset"), self._binder)
        self.use_subset = self._binder.widget("use_subset")

    def _refresh_subsets(self) -> None:
        rows = collect.subset_rows(self.ctx)
        shown = rows is not None
        for widget in (self.subsets_header, self.use_subset):
            widget.setVisible(shown)
        keep = _selected(self.subsets)
        rows = rows or []
        _fill(self.subsets, [(r.name, r.text, r.size_text, r.status_text) for r in rows],
              [r.name for r in rows], keep)
        self.subsets_empty.setVisible(shown and not rows)
        self.subsets.setVisible(shown and bool(rows))
        if rows and _selected(self.subsets) is None:
            self.subsets.selectRow(0)

    # ── all three ───────────────────────────────────────────────────────────
    def refresh(self) -> None:
        keep = getattr(self, "_keep_set", None) or _selected(self.sets)
        self._keep_set = None
        self._set_rows = collect.set_rows(self.ctx)
        _fill(self.sets, [(r.name, r.size_text, r.source or "—", r.status_text)
                          for r in self._set_rows],
              [r.name for r in self._set_rows], keep)
        has_sets = bool(self._set_rows)
        self.in_force.setText(collect.in_force_text(self.ctx))
        self.in_force.setVisible(has_sets or bool(self.ctx.state.cell_sets.missing_highlight))
        self.sets_empty.setVisible(not has_sets)
        self.sets.setVisible(has_sets)
        if has_sets and _selected(self.sets) is None:
            self.sets.selectRow(0)

        keep_gate = _selected(self.gates)
        gate_rows = collect.gate_rows(self.ctx)
        counts = collect.gate_counts(self.ctx)
        _fill(self.gates, [(g.name, g.axes_text, ", ".join(g.wells) or "all",
                            _count_text(counts.get(g.name)), g.status_text)
                           for g in gate_rows],
              [g.name for g in gate_rows], keep_gate)
        has_gates = bool(gate_rows)
        self.gates_empty.setVisible(not has_gates)
        self.gates.setVisible(has_gates)
        if has_gates and _selected(self.gates) is None:
            self.gates.selectRow(0)
        floors = collect.intensity_gates(self.ctx)
        self.intensity.setText(collect.intensity_gates_text(floors))
        self._refresh_subsets()
        self._binder.refresh()


def build_saved_cells_tab(ctx, parent: QWidget) -> None:
    """Build the page into *parent* and register it for refreshes."""
    # No control band: nothing on the page scopes what it shows (``build_bandless_body``).
    body = build_bandless_body(parent, inset=theme.Spacing.lg)
    # Scrolled, so on a short screen the lists keep their height and the page
    # scrolls, instead of every label being squeezed to fit.
    scroll = QScrollArea(body)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    page = SavedCellsPage(ctx, scroll)
    scroll.setWidget(page)
    body.layout().addWidget(scroll)
    ctx.widgets.register(ctl.PAGE_KEY, page)
