"""The MCP window: its cards, its three lists and what connecting said. The behaviour is in :mod:`~ui.mcp_window.controller`."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QFrame, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit, QVBoxLayout, QWidget

from ui.mcp_window import controls as c
from ui.mcp_window.state import McpState
from ui import dialog_chrome, text_roles, theme
from ui.controls.binding import Binder
from ui.controls.build import _ActionAdapter, render_action_row, render_actions, render_form
from widgets.card import Card
from widgets.form_grid import FormGrid
from widgets.icon_button import IconButton
from widgets.overflow_row import OverflowRow
from widgets.page_scroll_area import PageScrollArea

HELP = "Let an AI assistant work with All-Well on this computer, and decide what it may use and do."
MORE = ("MCP, the Model Context Protocol, is how an assistant such as Claude uses other programs. Once connected, you ask Claude Desktop in "
        "plain words, and it opens datasets, draws plots, runs tests and starts analyses with All-Well's own code. What it reads, numbers "
        "and images included, is sent to Claude. Claude cannot change anything in this window. A connection made with Claude Desktop's "
        "extension, or for Claude Code, is not listed under Connection: the other cards hold for those too.")
#: A list is as tall as it needs up to this many rows, and scrolls after that.
ROWS = 6
#: Beyond its rows, so that a list whose rows all fit has no scroll bar.
_LIST_SLACK = 4
LOG_LINES = 9


class McpWindow(QDialog):
    """The MCP window. ``shown`` and ``hidden`` say when its files are worth reading."""

    shown = Signal()
    hidden = Signal()
    picked = Signal(str, int)       # which list ("folder", "job", "note"), and the row or -1

    def __init__(self, state: McpState, intents: dict, on_write, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.setWindowTitle("MCP")
        self.binder = Binder(c.McpStore(state, {**intents, "close": self.close}, on_write))
        self._filling = False
        column = dialog_chrome.frame(self, "MCP")
        area = PageScrollArea(self)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        column.addWidget(area, 1)
        body = QWidget(area)
        area.setWidget(body)
        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 0, theme.Spacing.md, 0)     # clear of the scroll bar
        outer.setSpacing(theme.Spacing.md)
        outer.addWidget(text_roles.help_text(HELP, body))

        self.status = self._words(outer, c.CONNECTION)
        connect, check, disconnect = render_actions([c.CONNECT, c.CHECK, c.DISCONNECT], self.binder)
        about = IconButton("info", tooltip=c.CERTIFICATE.tooltip)
        about.setProperty("specId", c.CERTIFICATE.id)
        self.binder.attach(c.CERTIFICATE, about, _ActionAdapter(about))
        row = OverflowRow(self._card)
        row.add(connect)
        row.add(about, with_item=connect)
        row.add(check)
        row.add(disconnect, overflow_first=True)
        self._card.body().addWidget(row)
        self.log = QPlainTextEdit(self._card)
        self.log.setObjectName("McpLog")
        self.log.setAccessibleName("What connecting and checking said")
        self.log.setReadOnly(True)
        self.log.setFixedHeight(self.log.fontMetrics().lineSpacing() * LOG_LINES)
        self.log.setVisible(False)
        self._card.body().addWidget(self.log)

        self.folders = self._list(outer, c.FOLDERS, "folder", "Claude can read everything in these folders, and in the folders inside them. "
                                  "A change counts once Claude Desktop has been quit and opened again.")
        self._actions(c.ADD_FOLDER, c.REMOVE_FOLDER)

        self._form(outer, c.ALLOWED, c.MAY)
        self.may_problem = self._line()
        self._form(outer, c.RUNS, c.RUN_ON, c.KEEP_NODE)

        self.jobs = self._list(outer, c.JOBS, "job", "The analyses, conversions and other long work that Claude started, newest first. They go on "
                               "when Claude is closed.")
        self.job_details = self._line()
        self._actions(c.SHOW_JOB, c.STOP_JOB)

        self.notes = self._list(outer, c.NOTES, "note", "What Claude remembers of how you work, from what you told it. It asks whether a note "
                                "applies before using it.")
        self._grid(c.NOTE_TOPIC, c.NOTE_TEXT)
        self.note_status = self._line()
        self._actions(c.SAVE_NOTE, c.NEW_NOTE, c.DELETE_NOTE, first="mcp_delete_note")

        outer.addWidget(text_roles.help_text(MORE, body))
        outer.addStretch(1)
        column.addWidget(dialog_chrome.footer(self, None, *render_actions([c.CLOSE], self.binder)))
        self.binder.refresh()
        dialog_chrome.size_within_screen(self, 720, 860)

    # ── what the controller shows ───────────────────────────────────────────
    def say(self, label: QLabel, text: str, *, failed: bool = False) -> None:
        label.setText(text)
        label.setVisible(bool(text))
        text_roles.set_role(label, text_roles.HELP, tone=text_roles.FAILURE if failed else None)

    def append_log(self, text: str) -> None:
        self.log.setVisible(True)
        self.log.appendPlainText(text)

    def clear_log(self) -> None:
        self.log.clear()
        self.log.setVisible(False)

    def fill(self, listing: QListWidget, rows: list[str], chosen: int, empty: str) -> None:
        """Show *rows* with the one at *chosen* picked, or *empty* when there is none. Tells nobody: it is no person's choice."""
        self._filling = True
        try:
            if [listing.item(i).text() for i in range(listing.count())] != (rows or [empty]):
                listing.clear()
                for text in rows:
                    item = QListWidgetItem(text)
                    item.setToolTip(text)
                    listing.addItem(item)
                if not rows:
                    item = QListWidgetItem(empty)
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                    listing.addItem(item)
                height = max(listing.sizeHintForRow(0), listing.fontMetrics().height())
                shown = min(len(rows) or 1, ROWS)
                edges = listing.height() - listing.viewport().height()
                listing.setFixedHeight(height * shown + edges + _LIST_SLACK)
            listing.setCurrentRow(chosen if rows else -1)
        finally:
            self._filling = False

    def showEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().showEvent(event)
        self.shown.emit()

    def hideEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().hideEvent(event)
        self.hidden.emit()

    # ── building ────────────────────────────────────────────────────────────
    def _words(self, outer, title: str) -> QLabel:
        self._card = Card(title, self)
        outer.addWidget(self._card)
        return self._line()

    def _line(self) -> QLabel:
        label = text_roles.help_text("", self._card)
        label.setTextFormat(Qt.PlainText)       # it holds paths and what a person wrote
        label.setVisible(False)
        self._card.body().addWidget(label)
        return label

    def _list(self, outer, title: str, name: str, help_line: str) -> QListWidget:
        self._words(outer, title)
        self._card.body().addWidget(text_roles.help_text(help_line, self._card))
        listing = QListWidget(self._card)
        listing.setObjectName(f"Mcp{name.capitalize()}List")
        listing.setAccessibleName(title)
        listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        listing.setTextElideMode(Qt.ElideMiddle)
        listing.currentRowChanged.connect(lambda row: None if self._filling else self.picked.emit(name, row))
        self._card.body().addWidget(listing)
        return listing

    def _grid(self, *specs) -> None:
        grid = FormGrid(self._card)
        self._card.body().addWidget(grid)
        render_form(grid, specs, self.binder)

    def _form(self, outer, title: str, *specs) -> None:
        self._card = Card(title, self)
        outer.addWidget(self._card)
        self._grid(*specs)

    def _actions(self, *specs, first: str = "") -> None:
        row, _buttons = render_action_row(specs, self.binder, parent=self._card, overflow_first=(first,) if first else ())
        self._card.body().addWidget(row)
