"""The Remotes dialogs in phone layout — the "remote manager" of the report.

Reported from a phone: the remote manager, among other pop-out windows, "not sized for mobile … the buttons get
clipped, window is impossible to close". Measured on a 432 × 936 px phone before the fix: Remote Storage, a
1000 × 560 dialog whose rows of buttons and spin boxes need 893 px, was squeezed to the phone's width with
Delete…, Keep forever, Save and Close cut down to fragments; sideways, Manage Remote Servers needed 499 px of
height on a 432 px screen and was squeezed below it.

Built as the app builds them, shown on a ``PhoneShell``'s window with phone layout on, and found by the shell's
own sweep. The phone's screen and those helpers are ``tests/test_phone_windows.py``'s; Remote Storage lists a
local staging tree through ``tests/test_remote_storage_dialog.py``'s cache, so no ssh is spawned.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QWidget  # noqa: E402

from tests.test_phone_windows import (  # noqa: E402,F401
    SIDEWAYS, UPRIGHT, _on_screen, _open, _pump, _shell, phone,
)
from tests.test_remote_storage_dialog import _LocalCache, staged  # noqa: E402,F401


def _reachable(button, screen: QRect) -> bool:
    """Drawn whole, and either on the screen now or inside what scrolls, where a drag reaches it."""
    hint = button.minimumSizeHint()
    if button.width() < hint.width() or button.height() < hint.height():
        return False
    if _on_screen(button, screen):
        return True
    body = button.window().findChild(QWidget, "PhoneWindowBody")
    return body is not None and body.isAncestorOf(button) and body.rect().contains(
        QRect(button.mapTo(body, button.rect().topLeft()), button.size()))


def _buttons(window) -> list:
    return [b for b in window.findChildren(QAbstractButton) if b.isVisibleTo(window) and b.window() is window]


def test_remote_storage_on_a_phone_keeps_every_button_whole_and_a_close_on_screen(
        qapp, qtbot, phone, staged):  # noqa: F811
    from analyze import remote_storage_dialog as rsd
    host, _ = staged
    win, shell = _shell(qapp)
    dialog = rsd.RemoteStorageDialog(win, host, cache=_LocalCache(host))
    dialog.setModal(False)
    _open(qapp, shell, dialog)
    qtbot.waitUntil(lambda: dialog._tree.topLevelItemCount() == 2 and not dialog._busy, timeout=10_000)
    _pump(qapp)

    cut = [b.text() for b in _buttons(dialog) if not _reachable(b, UPRIGHT)]
    assert not cut, f"cut or off the screen: {cut}"
    assert UPRIGHT.contains(dialog.frameGeometry())
    assert any(_on_screen(b, UPRIGHT) for b in _buttons(dialog) if b.text() in ("Close", "Close ✕")), \
        "nothing that closes the dialog is on the screen"
    body = dialog.findChild(QWidget, "PhoneWindowBody")
    assert body.width() <= dialog.findChild(QWidget, "PhoneWindowScroll").viewport().width(), \
        "the content is still wider than the phone"


def test_manage_remotes_on_a_phone_held_sideways_scrolls_instead_of_squeezing(
        qapp, phone, monkeypatch):  # noqa: F811
    from analyze import remote_dialog as ard
    monkeypatch.setattr(ard, "load_remotes", lambda: {})
    phone(SIDEWAYS)
    win, shell = _shell(qapp)
    dialog = ard.ManageRemotesDialog(win)
    dialog.setModal(False)
    _open(qapp, shell, dialog)

    assert dialog.minimumSizeHint().height() <= SIDEWAYS.height(), "the content is squeezed below its minimum"
    cut = [b.text() for b in _buttons(dialog) if not _reachable(b, SIDEWAYS)]
    assert not cut, f"cut or off the screen: {cut}"
    assert dialog.frameGeometry() == SIDEWAYS
    assert any(_on_screen(b, SIDEWAYS) for b in _buttons(dialog) if b.text() in ("Close", "Close ✕"))


def test_on_a_phone_manage_remotes_fits_the_width_and_shows_a_server_s_commands_once_it_is_chosen(
        qapp, phone, monkeypatch):  # noqa: F811
    """Reported: the remote manager did not render on a phone. Measured: the Granted node card's four buttons in one
    fixed row held the window wider than the phone (a sideways scroll bar, Delete cut off), the five server commands
    stacked across the width took half the screen, and an empty card sat under the list. Each server is now a
    two-line row, its commands one wrapping row shown once a server is chosen, the node card shown with it."""
    from analyze import remote_dialog as ard
    from services.remote_config import RemoteHost
    from widgets.two_line_delegate import DETAIL_ROLE

    remotes = {"lab-gpu": RemoteHost(name="lab-gpu", ssh_alias="me@gpu.lab.example.org"),
               "hpc": RemoteHost(name="hpc", ssh_alias="me@login.hpc.example.edu")}
    monkeypatch.setattr(ard, "load_remotes", lambda: remotes)
    phone(UPRIGHT)
    win, shell = _shell(qapp)
    dialog = ard.ManageRemotesDialog(win)
    dialog.setModal(False)
    _open(qapp, shell, dialog)
    item = dialog._list.item(0)
    assert item.text() == "lab-gpu" and item.data(DETAIL_ROLE) == "ssh: me@gpu.lab.example.org"
    assert not dialog._edit_btn.isVisibleTo(dialog) and not dialog._node_card.isVisibleTo(dialog)
    dialog._list.setCurrentRow(0)
    _pump(qapp)
    body = dialog.findChild(QWidget, "PhoneWindowBody")
    assert body.width() <= dialog.findChild(QWidget, "PhoneWindowScroll").viewport().width(), \
        "the content is wider than the phone"
    cut = [b.text() for b in _buttons(dialog) if not _reachable(b, UPRIGHT)]
    assert not cut, f"cut or off the screen: {cut}"
    edit = dialog._edit_btn
    assert edit.isVisibleTo(dialog) and dialog._node_card.isVisibleTo(dialog)
    assert edit.width() < body.width() // 2, "a server command is stretched across the width"
    # One line (the user's decision): what does not fit is in the ⋯ menu, Delete the first to go there.
    for row in (dialog._commands, dialog._node_panel.findChild(type(dialog._commands))):
        row.fit()
        shown = [w for w in row.findChildren(QAbstractButton) if w.isVisibleTo(dialog) and w.parentWidget() is row]
        centres = [w.mapTo(body, w.rect().center()).y() for w in shown]
        assert max(centres) - min(centres) < min(w.height() for w in shown) // 2, \
            f"a command row is on more than one line: {[w.text() for w in shown]} at {centres}"
    assert dialog._delete_btn in dialog._commands.hidden_items()


def test_remote_storage_lists_its_folders_as_two_line_rows_when_too_narrow_for_its_table(
        qapp, qtbot, phone, staged):  # noqa: F811
    """On a phone the folders' table needed a sideways scroll; too narrow for its columns, each folder is a two-line
    row — its project, then its kind, size and expiry — and with room it is the table again."""
    from analyze import remote_storage_dialog as rsd
    from widgets.two_line_delegate import DETAIL_ROLE

    host, _ = staged
    win, shell = _shell(qapp)
    dialog = rsd.RemoteStorageDialog(win, host, cache=_LocalCache(host))
    dialog.setModal(False)
    _open(qapp, shell, dialog)
    qtbot.waitUntil(lambda: dialog._tree.topLevelItemCount() == 2 and not dialog._busy, timeout=10_000)
    _pump(qapp)
    tree = dialog._tree
    assert dialog._compact and tree.isHeaderHidden() and all(tree.isColumnHidden(c) for c in range(1, tree.columnCount()))
    row = tree.topLevelItem(0)
    assert row.data(0, DETAIL_ROLE).startswith("Run · ") and tree.horizontalScrollBar().maximum() == 0
    assert not dialog._keep_btn.isVisibleTo(dialog)
    tree.setCurrentItem(row)
    _pump(qapp)
    assert dialog._keep_btn.isVisibleTo(dialog), "a chosen folder's commands are not shown"
    tree.setFixedWidth(dialog._wanted_width + 80)                              # room for every column
    _pump(qapp)
    assert not dialog._compact and not tree.isHeaderHidden() and not tree.isColumnHidden(1)


def test_remote_storage_s_expire_from_the_more_menu_asks_for_the_days_then_expires(
        qapp, qtbot, phone, staged, monkeypatch):  # noqa: F811
    """On a phone *Expire in [N] days* does not fit beside *Keep forever* and goes into the ⋯ menu; its days box goes
    with it, so the entry asks for the days. Wrong implementations: an entry that expires with whatever the hidden box
    held, or one that sets the days and never expires."""
    from PySide6.QtWidgets import QInputDialog

    from analyze import remote_storage_dialog as rsd

    host, _ = staged
    win, shell = _shell(qapp)
    dialog = rsd.RemoteStorageDialog(win, host, cache=_LocalCache(host))
    dialog.setModal(False)
    _open(qapp, shell, dialog)
    qtbot.waitUntil(lambda: dialog._tree.topLevelItemCount() == 2 and not dialog._busy, timeout=10_000)
    dialog._tree.setCurrentItem(dialog._tree.topLevelItem(0))
    _pump(qapp)
    dialog._actions.fit()
    assert dialog._expire_btn.parentWidget() in dialog._actions.hidden_items(), "Expire in fitted on a phone after all?"
    pressed = []
    dialog._expire_btn.clicked.connect(lambda _=False: pressed.append(dialog._expire_days.value()))
    monkeypatch.setattr(QInputDialog, "getInt", staticmethod(lambda *_a, **_k: (5, True)))
    dialog._actions._fill_menu()
    (entry,) = [a for a in dialog._actions.menu.actions() if a.text().startswith(dialog._expire_btn.text())]
    entry.trigger()
    assert pressed == [5], "the folder was not expired in the days asked for"
