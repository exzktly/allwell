"""The Manage Remote Servers dialogs and the windows under them, in the design language (#1375).

Built through their real constructors, each is asked what a person sees: the title in the page-title role, the cards
that hold the content, the one button of the primary kind, the foot row ending in the action that finishes the
dialog, and nothing left of the Qt button box. Then the primary is pressed — Save writes the host to the config
file, Add… opens the form, Use this key hands the verified key back — because a primary drawn right and wired to
nothing would pass every structural check here.

Name the wrong implementation that still passes: a dialog whose action is a *default* button fails ``primaries``;
one whose foot lists the action first fails ``foot_texts``; a form whose rows are loose ``QLabel``/field pairs fails
the form-grid check, which reads each row's label role and asks that the field sit beside it in the same grid row.
"""

from __future__ import annotations

import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QPushButton  # noqa: E402

from analyze import remote_dialog as ard  # noqa: E402
from services.remote_config import RemoteHost, load_remotes, write_remote  # noqa: E402
from tests.test_remote_dialog import isolated_config  # noqa: E402,F401
from tests.test_remote_storage_dialog import _LocalCache, staged  # noqa: E402,F401
from widgets.card import Card  # noqa: E402
from widgets.form_grid import FormGrid  # noqa: E402


def title_role(dialog) -> str:
    label = dialog.page_header.titleLabel()
    return f"{label.property('textRole')}:{label.text()}"


def primaries(dialog) -> list[str]:
    return [b.text() for b in dialog.findChildren(QPushButton) if b.property("variant") == "primary"]


def card_titles(dialog) -> list[str]:
    return [c.title() for c in dialog.findChildren(Card)]


def foot_row(page):
    lay = page.layout()
    row = lay.itemAt(lay.count() - 1).widget()
    assert row is not None and row.objectName() == "ActionRow", "the page does not end in a foot row"
    return row


def foot_texts(page) -> list[str]:
    row = foot_row(page)
    if hasattr(row, "items"):           # an ActionRow (an OverflowRow): its buttons in order
        return [w.text() for w in row.items() if isinstance(w, QPushButton)]
    lay = row.layout()
    return [lay.itemAt(i).widget().text() for i in range(lay.count())
            if isinstance(lay.itemAt(i).widget(), QPushButton)]


def beside_its_field(grid: FormGrid, label_text: str, field) -> bool:
    """Whether the grid holds *label_text* in the label role, and *field* on the same grid row, one column over."""
    lay = grid.layout()
    for i in range(lay.count()):
        w = lay.itemAt(i).widget()
        if w is not None and getattr(w, "text", lambda: None)() == label_text:
            if w.property("textRole") != "label":
                return False
            row, col, *_ = lay.getItemPosition(i)
            target = lay.itemAtPosition(row, col + 1)
            host = target.widget() if target is not None else None
            return host is not None and (host is field or host.isAncestorOf(field))
    return False


def grid_of(dialog, widget) -> FormGrid:
    for grid in dialog.findChildren(FormGrid):
        if grid.isAncestorOf(widget):
            return grid
    raise AssertionError(f"{widget} is in no form grid")


# ── The add / edit form ─────────────────────────────────────────────────────

def test_the_add_form_is_cards_of_form_rows_and_save_is_its_one_primary(qtbot, isolated_config):  # noqa: F811
    dlg = ard.RemoteFormDialog()
    qtbot.addWidget(dlg)
    assert title_role(dlg) == "pageTitle:Add remote server"
    assert card_titles(dlg) == ["Connection", "Where it runs", "Run settings", "Advanced"]
    assert not dlg.findChildren(QDialogButtonBox)
    assert primaries(dlg) == ["Add"]
    page = dlg.current_page()
    assert foot_texts(page) == ["Cancel", "Add"]
    assert beside_its_field(grid_of(dlg, dlg._name_edit), "Alias *", dlg._name_edit)
    assert beside_its_field(grid_of(dlg, dlg._cache_budget_spin), "Cache budget (GB)", dlg._cache_budget_spin)
    assert beside_its_field(grid_of(dlg, dlg._python_edit), "Remote python", dlg._python_edit)
    # The disclosure is a quiet button, not a button with a sheet of its own.
    assert dlg._advanced_btn.property("variant") == "quiet" and not dlg._advanced_btn.styleSheet()


def test_the_edit_form_names_its_primary_save(qtbot, isolated_config):  # noqa: F811
    dlg = ard.RemoteFormDialog(host=RemoteHost(name="bigbox", ssh_alias="me@big"))
    qtbot.addWidget(dlg)
    assert title_role(dlg) == "pageTitle:Edit remote server"
    assert primaries(dlg) == ["Save"] and foot_texts(dlg.current_page()) == ["Cancel", "Save"]


def test_pressing_the_forms_primary_writes_the_host_and_accepts(qtbot, isolated_config):  # noqa: F811
    dlg = ard.RemoteFormDialog()
    qtbot.addWidget(dlg)
    assert not dlg._ok_btn.isEnabled()
    assert foot_row(dlg.current_page()).reason() == "Give the server an alias."
    dlg._name_edit.setText("hpc")
    assert foot_row(dlg.current_page()).reason() == "Give the SSH alias to connect with."
    dlg._ssh_alias_edit.setText("me@hpc.example")
    assert dlg._ok_btn.isEnabled() and foot_row(dlg.current_page()).reason() == ""
    dlg._ok_btn.click()
    assert dlg.result() == QDialog.Accepted
    assert load_remotes()["hpc"].ssh_alias == "me@hpc.example"


def test_enter_in_the_form_adds_the_server_and_tests_nothing(qtbot, isolated_config, monkeypatch):  # noqa: F811
    """Enter in a field does what the primary does. It ran *Test SSH*, the first auto-default button in the form,
    because the footer's primary was not the dialog's default (#1385 review row E2)."""
    from PySide6.QtCore import Qt

    probes = []
    monkeypatch.setattr(ard.RemoteFormDialog, "_test_ssh", lambda self, *a: probes.append(1))
    dlg = ard.RemoteFormDialog()
    qtbot.addWidget(dlg)
    dlg.show()
    dlg._name_edit.setText("hpc")
    dlg._ssh_alias_edit.setText("me@hpc.example")
    dlg._ssh_alias_edit.setFocus()
    qtbot.keyClick(dlg._ssh_alias_edit, Qt.Key_Return)
    assert probes == [], "Enter ran Test SSH"
    assert dlg.result() == QDialog.Accepted and load_remotes()["hpc"].ssh_alias == "me@hpc.example"


@pytest.mark.parametrize("visit_a_step_first", [False, True])
def test_enter_on_the_key_wizard_page_uses_the_key(qtbot, isolated_config, monkeypatch, tmp_path,  # noqa: F811
                                                   visit_a_step_first):
    """Shown as a page of the form, the wizard's buttons answer to the form's window, whose default was the form's
    hidden Add: Enter did nothing, or clicked Generate key once a step button had had focus (#1385 review row G5)."""
    from PySide6.QtCore import Qt

    monkeypatch.setenv("HOME", str(tmp_path))
    generated = []
    monkeypatch.setattr(ard.SSHKeyWizardDialog, "_on_generate", lambda self, *a: generated.append(1))
    dlg = ard.RemoteFormDialog()
    qtbot.addWidget(dlg)
    dlg.show()
    dlg._ssh_alias_edit.setText("me@hpc.example")
    dlg._open_ssh_key_wizard()
    wizard = dlg.current_page()
    assert isinstance(wizard, ard.SSHKeyWizardDialog)
    wizard._use_btn.setEnabled(True)                    # what a passed verify does
    if visit_a_step_first:
        wizard._verify_btn.setFocus()
        QApplication.processEvents()
    wizard._command_edit.setFocus()
    qtbot.keyClick(wizard._command_edit, Qt.Key_Return)
    assert generated == [], "Enter clicked Generate key"
    assert wizard.result() == QDialog.Accepted, "Enter did not use the key"
    assert dlg._ok_btn.isDefault(), "the form's primary was not given its Enter back"


def test_the_forms_scheduled_rows_are_form_rows_and_appear_with_the_choice(qtbot, isolated_config):  # noqa: F811
    dlg = ard.RemoteFormDialog()
    qtbot.addWidget(dlg)
    dlg.show()
    assert not dlg._scheduled_box.isVisible()
    dlg._compute_loc_combo.setCurrentIndex(1)
    assert dlg._scheduled_box.isVisible()
    grid = grid_of(dlg, dlg._compute_launcher_edit)
    assert beside_its_field(grid, "Scheduler command", dlg._compute_launcher_edit)
    assert beside_its_field(grid, "Time limit (hours)", dlg._granted_limit_spin)


# ── Manage remote servers ───────────────────────────────────────────────────

def test_manage_remote_servers_has_add_as_its_one_primary_last_in_the_foot(qtbot, isolated_config):  # noqa: F811
    dlg = ard.ManageRemotesDialog()
    qtbot.addWidget(dlg)
    assert title_role(dlg) == "pageTitle:Manage remote servers"
    assert dlg.windowTitle() == "Manage remote servers"
    assert card_titles(dlg) == ["Remote servers", ""]
    assert not dlg.findChildren(QDialogButtonBox)
    # The node panel's Request a node is an ordinary command: the dialog's one primary is Add….
    assert primaries(dlg) == ["Add…"]
    assert foot_texts(dlg) == ["Close", "Add…"]
    assert dlg._delete_btn.property("variant") == "destructive"
    assert dlg.findChildren(Card)[0].isAncestorOf(dlg._list) and dlg.findChildren(Card)[0].isAncestorOf(dlg._edit_btn)


def test_pressing_add_opens_the_add_form(qtbot, isolated_config, monkeypatch):  # noqa: F811
    dlg = ard.ManageRemotesDialog()
    qtbot.addWidget(dlg)
    opened: list[object] = []
    monkeypatch.setattr(ard.ManageRemotesDialog, "_open_form", lambda _self, form: opened.append(form))
    dlg._add_btn.click()
    assert len(opened) == 1 and isinstance(opened[0], ard.RemoteFormDialog) and opened[0].windowTitle() == "Add remote server"


def test_the_commands_that_need_a_server_wait_for_one(qtbot, isolated_config):  # noqa: F811
    write_remote(RemoteHost(name="hpc", ssh_alias="me@hpc"))
    dlg = ard.ManageRemotesDialog()
    qtbot.addWidget(dlg)
    assert not dlg._edit_btn.isEnabled() and dlg._add_btn.isEnabled()
    dlg._list.setCurrentRow(0)
    assert dlg._edit_btn.isEnabled() and dlg._storage_btn.isEnabled()


# ── The SSH key wizard ──────────────────────────────────────────────────────

def test_the_key_wizard_is_three_cards_and_its_primary_waits_for_a_verified_key(qtbot, monkeypatch, tmp_path):
    from services import ssh_key_setup

    monkeypatch.setattr(ssh_key_setup, "default_key_path", lambda _a: tmp_path / "allwell_hpc")
    dlg = ard.SSHKeyWizardDialog(None, ssh_alias="hpc")
    qtbot.addWidget(dlg)
    assert title_role(dlg) == "pageTitle:Set up an SSH key"
    assert card_titles(dlg) == ["Step 1 — generate the key locally", "Step 2 — copy the public key to the remote",
                                "Step 3 — verify"]
    assert not dlg.findChildren(QDialogButtonBox)
    assert primaries(dlg) == ["Use this key"] and foot_texts(dlg) == ["Close", "Use this key"]
    assert not dlg._use_btn.isEnabled() and foot_row(dlg).reason() == "Verify the key first."
    # A key the remote refused does not enable it; one it accepted does, and pressing it hands the key back.
    dlg._on_verified(False, "Permission denied")
    assert not dlg._use_btn.isEnabled() and dlg.installed_key_path is None
    dlg._on_verified(True, "")
    assert dlg._use_btn.isEnabled()
    dlg._use_btn.click()
    assert dlg.result() == QDialog.Accepted and dlg.installed_key_path == tmp_path / "allwell_hpc"


# ── The bootstrap log ───────────────────────────────────────────────────────

def test_the_bootstrap_log_is_one_card_with_cancel_before_a_disabled_close(qtbot, monkeypatch):
    monkeypatch.setattr(ard.BootstrapLogDialog, "_spawn", lambda _self: None)
    dlg = ard.BootstrapLogDialog(None, alias="hpc")
    qtbot.addWidget(dlg)
    assert title_role(dlg) == "pageTitle:Bootstrapping hpc…"
    assert card_titles(dlg) == ["Output"] and primaries(dlg) == []
    assert foot_texts(dlg) == ["Cancel", "Close"] and not dlg._close_btn.isEnabled()
    dlg._mark_finished(0)
    assert dlg.page_header.title().startswith("Bootstrap of hpc complete")
    assert dlg._close_btn.isEnabled() and not dlg._cancel_btn.isEnabled()


# ── The scheduler test and the granted-node log ─────────────────────────────

class _WaitingProbe:
    """A scheduler test that never answers until it is cancelled."""

    def __init__(self) -> None:
        self.cancelled = threading.Event()
        self.returned = threading.Event()

    def run(self, _emit):
        from services.scheduler_probe import ProbeResult
        self.cancelled.wait(5)
        self.returned.set()
        return ProbeResult(returncode=None, output=[])

    def cancel(self) -> None:
        self.cancelled.set()


def test_the_scheduler_test_is_a_card_and_its_cancel_ends_the_test(qtbot):
    from analyze.scheduler_test_dialog import SchedulerTestDialog

    probe = _WaitingProbe()
    dlg = SchedulerTestDialog(None, probe, "hpc")
    qtbot.addWidget(dlg)
    assert title_role(dlg) == "pageTitle:Test scheduler"
    assert dlg.page_header._detail.text() == "hpc"
    assert len(card_titles(dlg)) == 1 and primaries(dlg) == [] and foot_texts(dlg) == ["Cancel"]
    assert dlg.findChild(Card).isAncestorOf(dlg._log) and dlg.findChild(Card).isAncestorOf(dlg._status_lbl)
    dlg._close_btn.click()
    assert dlg.result() == QDialog.Rejected and probe.cancelled.is_set()
    # The worker's answer arrives after the dialog has gone; let it land before the dialog is torn down.
    qtbot.waitUntil(probe.returned.is_set, timeout=5000)
    qtbot.wait(200)


def test_the_granted_node_log_is_two_cards_with_close_last(qtbot):
    from types import SimpleNamespace

    from analyze.granted_node_log_dialog import GrantedNodeLogDialog

    node = SimpleNamespace(
        transcript=SimpleNamespace(lines=lambda: ["sent"], subscribe=lambda _cb: (lambda: None)),
        read_remote_log=lambda: "held")
    dlg = GrantedNodeLogDialog(None, node, "hpc")
    qtbot.addWidget(dlg)
    assert title_role(dlg) == "pageTitle:Granted node log"
    assert card_titles(dlg) == ["This app's record", "On the cluster"] and primaries(dlg) == []
    assert foot_texts(dlg) == ["Refresh", "Copy all", "Close"]
    assert dlg._app_view.toPlainText() == "sent"


# ── Remote storage ──────────────────────────────────────────────────────────

def test_remote_storage_is_two_cards_with_refresh_beside_the_title_and_close_last(qtbot, staged):  # noqa: F811
    from analyze import remote_storage_dialog as rsd

    host, _ = staged
    dlg = rsd.RemoteStorageDialog(None, host, cache=_LocalCache(host))
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg._tree.topLevelItemCount() == 2 and not dlg._busy, timeout=10_000)
    assert title_role(dlg) == "pageTitle:Remote storage" and dlg.windowTitle() == "Remote storage — h"
    assert card_titles(dlg) == ["Folders on the server", "Automatic clean-up"] and primaries(dlg) == []
    assert dlg._refresh_btn.property("variant") == "quiet" and dlg.page_header.isAncestorOf(dlg._refresh_btn)
    assert foot_texts(dlg) == ["Close"] and dlg._delete_btn.property("variant") == "destructive"
    assert beside_its_field(grid_of(dlg, dlg._host_days), "Remove folders left untouched for", dlg._host_days)
    # Refresh still lists again: press it and the tree is read a second time.
    dlg._refresh_btn.click()
    qtbot.waitUntil(lambda: dlg._tree.topLevelItemCount() == 2 and not dlg._busy, timeout=10_000)
