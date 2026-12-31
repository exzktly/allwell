"""The Storage browser in Manage Remotes: what a host's staging directory holds.

Lists every folder under ``datasets/`` and ``runs/`` on one host — the project
it belongs to, its size, when it was first and last used, whether a run is
using it now, and when it expires — and lets the user delete folders, mark
them to keep, give them an expiry, and set the host-wide "remove after N days
untouched" rule. Everything that touches the host is
``services.remote_storage``; this module only lays it out.

Every remote call runs on a worker thread and answers through
:func:`analyze.remote_dialog.poll_queue_on`, whose timer is parented to the
dialog, so closing it mid-listing drops the answer instead of touching a
deleted widget. One call at a time: the action buttons are disabled while one
is in flight.
"""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHeaderView, QMessageBox,
    QTreeWidget, QTreeWidgetItem, QWidget,
)

from analyze import dialog_controls as dc
from analyze.remote_dialog import poll_queue_on
from services import remote_storage as rs
from services.remote_cache_gc import IN_USE_WINDOW_S
from services.remote_config import STORAGE_EXPIRY_DAYS_RANGE, RemoteHost, write_remote
from ui.controls.binding import Binder
from ui.controls.build import build_control, render_actions
from ui import dialog_chrome, text_roles
from widgets.card import Card
from widgets.form_grid import FormGrid

_DAY = 86400
COLUMNS = ("Project", "Kind", "Folder", "Size", "Created", "Last used", "Expires", "Local output")
_COL_SIZE, _COL_CREATED, _COL_USED, _COL_EXPIRES = 3, 4, 5, 6
_SORT_ROLE = Qt.UserRole + 1


def human_bytes(n: int | None) -> str:
    """``1.4 GB`` — decimal units, one decimal place; ``?`` when not measured."""
    if n is None:
        return "?"
    value = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000
    return f"{value:.1f} TB"


def _ago(seconds: int) -> str:
    if seconds < 3600:
        return "just now" if seconds < 120 else f"{seconds // 60} min ago"
    if seconds < 2 * _DAY:
        return f"{seconds // 3600} h ago"
    return f"{seconds // _DAY} d ago"


def _date(epoch: int | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch)) if epoch else "—"


def expiry_text(item: rs.StorageItem, now: int, host_days: int) -> tuple[str, float]:
    """``(text, sort key)`` for the Expires column."""
    if not item.ours:
        return "Not All-Well's (left alone)", float("inf")
    if not item.mine:
        return "Another user's (left alone)", float("inf")
    if item.active:
        return "In use", -1.0
    if item.expiry == rs.KEEP:
        return "Never (kept)", float("inf")
    due = rs.effective_expiry(item, host_days)
    if due is None:
        return "Never", float("inf")
    if due <= now:
        if item.kind == "run" and not item.fetched:
            return "Expired, kept: results not downloaded", float(due)
        if not item.labelled:
            return "Expired, kept: no label (delete by hand)", float(due)
        held = item.kind == "dataset" and now - item.last_used < IN_USE_WINDOW_S
        return ("Expired, kept: used recently" if held else "Expired"), float(due)
    days = max(1, (due - now + _DAY - 1) // _DAY)
    return f"in {days} d{'' if item.expiry else ' (host rule)'}", float(due)


def row_texts(item: rs.StorageItem, now: int, host_days: int) -> list[str]:
    """The cells of one folder's row, in :data:`COLUMNS` order."""
    return [
        item.project or "—",
        "Run" if item.kind == "run" else "Dataset",
        item.name,
        human_bytes(item.size),
        _date(item.created),
        _ago(max(0, now - item.last_used)) if item.last_used else "—",
        expiry_text(item, now, host_days)[0],
        item.output_dir or "—",
    ]


def _tooltip(item: rs.StorageItem, staging_dir: str) -> str:
    lines = [f"On the server: {item.path(staging_dir)}"]
    if item.active:
        lines.append(f"In use: {item.in_use_why or 'the server did not say why'}")
    if not item.label:
        lines.append("No label: made before All-Well labelled its remote folders.")
    for key, title in (("input_dir", "Input"), ("output_dir", "Output"), ("client", "Run from")):
        if item.label.get(key):
            lines.append(f"{title}: {item.label[key]}")
    return "\n".join(lines)


IN_USE_IS_KEPT = "Folders found in use at the moment of deletion are left alone."


def delete_warnings(items: list[rs.StorageItem], now: int) -> list[str]:
    """What deleting *items* costs, a sentence each."""
    warn = []
    if any(i.kind == "dataset" and now - i.last_used < IN_USE_WINDOW_S for i in items):
        warn.append("A dataset here was used in the last "
                    f"{IN_USE_WINDOW_S // _DAY} days; the next run of that plate uploads it again.")
    unfetched = [i for i in items if i.kind == "run" and not i.fetched]
    if unfetched:
        warn.append(f"{len(unfetched)} run folder(s) hold results All-Well never confirmed as downloaded. "
                    "Check the plate's local output before deleting them.")
    if any(i.kind == "run" for i in items):
        warn.append("Results already downloaded are not affected, but anything a run left unfetched "
                    "is lost, and a later resume of that plate starts over.")
    return warn


def outcome_text(outcomes: dict[tuple[str, str], str], why: str, verb: str, skipped: int = 0) -> str:
    """What became of each folder of a deletion or an expiry, from the server's answers."""
    status = {key: rs.status_of(o) for key, o in outcomes.items()}
    done = sum(1 for s in status.values() if s in ("gone", "ok"))
    busy = sum(1 for s in status.values() if s == "busy")
    refused = [f"{n} ({o.partition(':')[2] or 'refused'})" for (_k, n), o in outcomes.items()
               if rs.status_of(o) == "refused"]
    failed = [f"{k} {n}" for (k, n), s in status.items() if s not in ("gone", "ok", "busy", "refused")]
    parts = [f"{done} folder(s) {verb}."]
    if busy:
        parts.append(f"{busy} in use and left alone.")
    if skipped:
        parts.append(f"{skipped} in use, not All-Well's or another user's, and not sent.")
    if refused:
        parts.append(f"The server refused {len(refused)}: {', '.join(refused[:4])}{' …' if len(refused) > 4 else ''}.")
    if failed:
        parts.append(f"Failed: {', '.join(failed[:6])}{' …' if len(failed) > 6 else ''}.")
    if why:
        parts.append(f"({why})")
    return " ".join(parts)


class _Row(QTreeWidgetItem):
    """A row that sorts by each column's own key rather than by its text."""

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        mine, theirs = self.data(col, _SORT_ROLE), other.data(col, _SORT_ROLE)
        if mine is not None and theirs is not None:
            return mine < theirs
        return self.text(col).lower() < other.text(col).lower()


class _FolderTree(QTreeWidget):
    """The folders' tree, calling ``on_resized`` after each resize of its own.

    A resize override rather than an event filter: a filter on the tree would run Python for every event it receives
    (hover, paint, timers) to see the one kind it wants, and it would see that one before the tree had resized its
    viewport, so a decision read from the viewport's width would use the previous width. Here the base class has laid
    out the viewport and scroll bars by the time ``on_resized`` runs.
    """

    def __init__(self, parent: QWidget | None, on_resized) -> None:
        super().__init__(parent)
        self._on_resized = on_resized

    def resizeEvent(self, event) -> None:  # noqa: N802 — Qt naming
        super().resizeEvent(event)
        self._on_resized()


class RemoteStorageDialog(QDialog):
    """Browse and clean up one host's ``datasets/`` and ``runs/`` folders.

    Emits :attr:`host_changed` with the saved host when the host-wide expiry
    is changed, so Manage Remotes can re-read ``remotes.toml``.
    """

    host_changed = Signal(object)

    def __init__(self, parent: QWidget | None, host: RemoteHost, *, cache=None) -> None:
        super().__init__(parent)
        if cache is None:
            from services.remote_upload import DatasetCache
            cache = DatasetCache(host)
        self._host = host
        self._cache = cache
        self._listing: rs.Listing | None = None
        self._state = dc.StorageState(host_days=host.storage_expiry_days, saved_days=host.storage_expiry_days)
        self._binder = Binder(dc.DialogStore(self._state, "storage", {
            "keep": lambda: self._apply_expiry(rs.expiry_value(keep=True), "kept"),
            "expire": self._on_expire,
            "clear": lambda: self._apply_expiry(rs.expiry_value(), "reset to the host rule"),
            "delete": self._on_delete, "refresh": lambda: self.refresh(), "save": self._on_save_rule,
            "sweep": self._on_sweep, "close": self.accept}))
        self.setWindowTitle(f"Remote storage — {host.name}")
        self.setModal(True)
        self.resize(1000, 560)

        (self._refresh_btn,) = render_actions([dc.STORAGE_REFRESH], self._binder)
        layout = dialog_chrome.frame(self, "Remote storage", detail=host.name, commands=(self._refresh_btn,))
        self._summary = text_roles.help_text(f"{host.ssh_alias}:{host.remote_staging_dir}", self)
        layout.addWidget(self._summary)

        folders = Card("Folders on the server", self)
        self._compact = False
        self._wanted_width = 0
        self._tree = _FolderTree(folders, self._fit_columns)
        self._tree.setColumnCount(len(COLUMNS))
        self._tree.setHeaderLabels(list(COLUMNS))
        self._tree.setRootIsDecorated(False)
        self._tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._tree.setSortingEnabled(True)
        self._tree.setAlternatingRowColors(True)
        self._tree.header().setSectionResizeMode(QHeaderView.Interactive)
        self._tree.header().setStretchLastSection(True)
        self._tree.itemSelectionChanged.connect(self._refresh_buttons)
        # Too narrow for its columns (a phone), each folder is a two-line row instead: its project, then its kind,
        # size and expiry (:meth:`_fit_columns`). The widths the columns want are measured when the rows are filled.
        from widgets.two_line_delegate import TwoLineDelegate
        self._two_line = TwoLineDelegate(self._tree)
        self._plain = self._tree.itemDelegateForColumn(0)
        folders.body().addWidget(self._tree, 1)

        # The selected folders' commands, shown once a folder is selected, on one line at any width: those that do not
        # fit are a ⋯ menu at its end, Delete (the destructive one) the first to go there. "Expire in [14] days" is one
        # piece; in the menu it reads with the number the box holds.
        from widgets.flow_layout import flow_group
        from widgets.overflow_row import OverflowRow
        self._keep_btn, self._expire_btn, self._clear_btn, self._delete_btn = render_actions(
            [dc.STORAGE_KEEP, dc.STORAGE_EXPIRE, dc.STORAGE_CLEAR, dc.STORAGE_DELETE], self._binder)
        self._expire_days = self._number(dc.STORAGE_EXPIRE_DAYS)
        expire = flow_group(folders, self._expire_btn, self._expire_days, text_roles.field_label("days", folders))
        self._actions = OverflowRow(folders)
        self._actions.add(self._keep_btn)
        self._actions.add(expire, menu_text=lambda: f"{self._expire_btn.text()}…", on_menu=self._expire_from_menu)
        self._actions.add(self._clear_btn)
        self._actions.add(self._delete_btn, overflow_first=True)
        folders.body().addWidget(self._actions)
        layout.addWidget(folders, 1)

        rule_card = Card("Automatic clean-up", self)
        rule = FormGrid(rule_card)
        self._host_days = self._number(dc.STORAGE_HOST_DAYS)
        (self._save_rule_btn,) = render_actions([dc.STORAGE_SAVE], self._binder)
        rule.add_row("Remove folders left untouched for", self._host_days,
                     text_roles.field_label("days (0 = never)", rule_card), self._save_rule_btn)
        (self._sweep_btn,) = render_actions([dc.STORAGE_SWEEP], self._binder)
        rule.add_row("Right now", self._sweep_btn)
        rule_card.body().addWidget(rule)
        layout.addWidget(rule_card)

        self._status = text_roles.help_text("", self)
        layout.addWidget(self._status)

        (self._close_btn,) = render_actions([dc.STORAGE_CLOSE], self._binder)
        layout.addWidget(dialog_chrome.footer(self, None, self._close_btn))

        self._refresh_buttons()
        self.refresh()

    def _expire_from_menu(self) -> None:
        """*Expire in…* chosen from the ⋯ menu, where the days box is not on screen: ask for the days, then expire."""
        from PySide6.QtWidgets import QInputDialog

        box = self._expire_days
        days, ok = QInputDialog.getInt(self, self._expire_btn.text(), "Days:", box.value(), box.minimum(), box.maximum())
        if ok:
            box.setValue(days)
            self._expire_btn.click()

    # ── the folders' two forms ──────────────────────────────────────────

    def _fit_columns(self) -> None:
        """A table while the tree has room for its columns, two-line rows (the first column alone, its header hidden)
        while it has not. Called by :class:`_FolderTree` after each resize of the tree, and once the rows are filled."""
        compact = bool(self._wanted_width) and self._tree.viewport().width() < self._wanted_width
        if compact == self._compact:
            return
        self._compact = compact
        self._show_columns(not compact)

    def _show_columns(self, table: bool) -> None:
        for col in range(1, len(COLUMNS)):
            self._tree.setColumnHidden(col, not table)
        self._tree.setHeaderHidden(not table)
        self._tree.setItemDelegateForColumn(0, self._plain if table else self._two_line)
        self._tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded if table else Qt.ScrollBarAlwaysOff)
        self._tree.doItemsLayout()

    # ── async plumbing ──────────────────────────────────────────────────

    def _number(self, spec):
        """The spin box for the number spec *spec*, bound to this window's binder (the host rule's range is the
        config's own)."""
        widget, adapter = build_control(spec, None, store=self._binder.store)
        widget.setRange(spec.minimum, STORAGE_EXPIRY_DAYS_RANGE[1])
        self._binder.attach(spec, widget, adapter, home=spec.place.home)
        return widget

    @property
    def _busy(self) -> bool:
        return self._state.busy

    @_busy.setter
    def _busy(self, value: bool) -> None:
        self._state.busy = bool(value)

    def _run_async(self, work, on_done, busy_text: str) -> bool:
        """Run *work()* on a worker thread; call ``on_done(result, error)`` on the GUI thread."""
        if self._busy:
            return False
        self._busy = True
        self._status.setText(busy_text)
        self._refresh_buttons()
        result_q: queue.Queue = queue.Queue()

        def _worker() -> None:
            try:
                result_q.put((work(), ""))
            except Exception as exc:
                result_q.put((None, f"{type(exc).__name__}: {exc}"))

        def _finish(result, error: str) -> None:
            self._busy = False
            on_done(result, error)
            self._refresh_buttons()

        threading.Thread(target=_worker, daemon=True).start()
        poll_queue_on(self, result_q, _finish)
        return True

    # ── listing ─────────────────────────────────────────────────────────

    def refresh(self, message: str = "") -> None:
        """Re-list the host; *message* (the outcome of the step that asked) is shown once it answers."""
        self._run_async(lambda: rs.list_storage(self._cache, detail=True),
                        lambda result, error: self._on_listed(result, error, message),
                        f"{message + ' ' if message else ''}Reading the server's datasets and runs folders "
                        "(sizes take a while on a big cache)…")

    def _on_listed(self, result, error: str, message: str = "") -> None:
        listing, why = result if result else (None, error)
        if listing is None:
            # What is on screen is no longer known to be true: nothing may be
            # deleted or swept on the strength of it.
            self._listing = None
            self._tree.clear()
            self._status.setText(f"{message + ' ' if message else ''}Could not list "
                                 f"{self._host.remote_staging_dir}: {why or error}. Nothing shown is current.")
            return
        self._listing = listing
        self._populate()
        # A server that refused the staging folder lists nothing; say why, never "empty".
        self._status.setText(" ".join(p for p in (message, f"The server refused: {why}." if why else "") if p))

    def _populate(self) -> None:
        listing = self._listing
        if listing is None:
            return
        days = self._state.host_days
        self._tree.setSortingEnabled(False)
        self._tree.clear()
        for item in listing.items:
            row = _Row(self._tree, row_texts(item, listing.now, days))
            row.setData(0, Qt.UserRole, item)
            row.setData(_COL_SIZE, _SORT_ROLE, item.size if item.size is not None else -1)
            row.setData(_COL_CREATED, _SORT_ROLE, item.created or 0)
            row.setData(_COL_USED, _SORT_ROLE, item.last_used)
            row.setData(_COL_EXPIRES, _SORT_ROLE, expiry_text(item, listing.now, days)[1])
            from widgets.two_line_delegate import DETAIL_ROLE
            row.setData(0, DETAIL_ROLE, " · ".join(part for part in (
                "Run" if item.kind == "run" else "Dataset", human_bytes(item.size),
                expiry_text(item, listing.now, days)[0]) if part))
            tip = _tooltip(item, self._host.remote_staging_dir)
            for col in range(len(COLUMNS)):
                row.setToolTip(col, tip)
        self._tree.setSortingEnabled(True)
        self._tree.sortByColumn(_COL_USED, Qt.AscendingOrder)
        # Measured as a table, then shown in whichever form the width calls for.
        self._show_columns(True)
        self._compact = False
        for col in range(len(COLUMNS) - 1):
            self._tree.resizeColumnToContents(col)
        self._wanted_width = sum(self._tree.columnWidth(col) for col in range(len(COLUMNS) - 1))
        self._fit_columns()
        self._summary.setText(self.summary_text())

    def summary_text(self) -> str:
        listing = self._listing
        if listing is None:
            return ""
        runs = sum(1 for i in listing.items if i.kind == "run")
        used = sum(i.size or 0 for i in listing.items)
        free = f" · {human_bytes(listing.free_bytes)} free" if listing.free_bytes is not None else ""
        return (f"{self._host.ssh_alias}:{self._host.remote_staging_dir} — {runs} run folder(s), "
                f"{len(listing.items) - runs} dataset(s), {human_bytes(used)} in use{free}")

    # ── selection ───────────────────────────────────────────────────────

    def selected_items(self) -> list[rs.StorageItem]:
        return [row.data(0, Qt.UserRole) for row in self._tree.selectedItems()]

    def _refresh_buttons(self) -> None:
        self._state.selected = bool(self._tree.selectedItems())
        self._state.listed = self._listing is not None
        self._state.saved_days = self._host.storage_expiry_days
        self._binder.refresh()          # which buttons can be pressed, and why not, are the specs' predicates
        self._actions.setVisible(self._state.selected)

    # ── delete ──────────────────────────────────────────────────────────

    def _confirm(self, title: str, text: str) -> bool:
        """Ask before an irreversible step. A seam: tests replace it."""
        return QMessageBox.question(self, title, text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def delete_prompt(self, items: list[rs.StorageItem]) -> str:
        """The confirmation text for deleting *items*: what goes, and what that costs."""
        total = sum(i.size or 0 for i in items)
        names = "\n".join(f"  • {rs.describe(i)}" for i in items[:12])
        more = f"\n  … and {len(items) - 12} more" if len(items) > 12 else ""
        warn = delete_warnings(items, self._listing.now if self._listing else int(time.time()))
        return (f"Permanently delete {len(items)} folder(s), {human_bytes(total)}, from "
                f"{self._host.ssh_alias}?\n\n{names}{more}\n\n" + "\n".join(warn)
                + f"\n\n{IN_USE_IS_KEPT} This cannot be undone.")

    def _on_delete(self) -> None:
        chosen = self.selected_items()
        items = [i for i in chosen if i.actionable and not i.active]
        skipped = len(chosen) - len(items)
        if not items:
            self._status.setText("Every selected folder is in use by a run, was not made by All-Well, or "
                                 "belongs to another user; nothing to delete.")
            return
        if not self._confirm("Delete remote folders", self.delete_prompt(items)):
            return
        self._run_async(lambda: rs.delete_items(self._cache, items),
                        lambda result, error: self._on_outcomes(result, error, "deleted", skipped),
                        f"Deleting {len(items)} folder(s)…")

    def _on_outcomes(self, result, error: str, verb: str, skipped: int = 0) -> None:
        outcomes, why = result if result else ({}, error)
        self.refresh(outcome_text(outcomes, why, verb, skipped))

    # ── expiry ──────────────────────────────────────────────────────────

    def _on_expire(self) -> None:
        now = self._listing.now if self._listing else None
        days = self._state.expire_days
        self._apply_expiry(rs.expiry_value(days=days, now=now), f"set to expire in {days} days")

    def _apply_expiry(self, value: str, verb: str) -> None:
        items = [i for i in self.selected_items() if i.actionable]
        if items:
            self._run_async(lambda: rs.set_expiry(self._cache, items, value),
                            lambda result, error: self._on_outcomes(result, error, verb),
                            f"Updating {len(items)} folder(s)…")

    def _on_save_rule(self) -> None:
        new_host = replace(self._host, storage_expiry_days=self._state.host_days)
        try:
            write_remote(new_host)
        except (OSError, ValueError) as exc:    # ValueError: the file no longer parses
            self._status.setText(f"Could not write remotes.toml: {exc}")
            return
        self._host = new_host
        self._cache.host = new_host
        self.host_changed.emit(new_host)
        self._populate()
        rule = (f"folders untouched for {new_host.storage_expiry_days} days are removed at the start of each run"
                if new_host.storage_expiry_days else "nothing is removed automatically")
        self._status.setText(f"Saved: {rule}.")
        self._refresh_buttons()

    def _on_sweep(self) -> None:
        listing = self._listing
        if listing is None:
            return
        days = self._state.host_days
        due = rs.plan_expired(listing.items, listing.now, days)
        if not due:
            self._status.setText("Nothing has expired.")
            return
        rule = (f"Using the rule on screen: remove folders untouched for {days} days"
                + ("" if days == self._host.storage_expiry_days else " (not saved yet)")
                if days else "Using only each folder's own expiry date (the host rule is off)")
        if not self._confirm("Remove expired folders", f"{rule}.\n\n" + self.delete_prompt(due)):
            return
        lines: list[str] = []

        def work():
            return rs.remove_expired(self._cache, listing, log=lines.append, host_days=days)

        def done(_result, error: str) -> None:
            self.refresh(" ".join(line.strip().removeprefix("[remote] storage: ") for line in lines)
                         or error or "Nothing removed.")

        self._run_async(work, done, f"Removing {len(due)} expired folder(s)…")
