"""The Analyze pane's remote dialogs: their foot rows and fields are specs on a typed state (``analyze/dialog_controls.py``).

Driven through the real dialogs (``test_remote_dialogs_follow_the_design_language.py`` builds the same ones), and read at what
a person sees and what the dialog does when they press.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from tests.test_remote_dialog import isolated_config  # noqa: E402,F401
from tests.test_remote_storage_dialog import _LocalCache, staged  # noqa: E402,F401
from PySide6.QtWidgets import QDialog  # noqa: E402
from ui.controls.binding import bound_of  # noqa: E402


class _Probe:
    """A scheduler test that never answers: the window stays open until the test ends it."""

    def __init__(self) -> None:
        import threading

        self.cancelled = threading.Event()
        self.returned = threading.Event()

    def run(self, on_line):
        self.cancelled.wait(5)
        self.returned.set()
        from services.scheduler_probe import ProbeResult

        return ProbeResult(returncode=None, output=[])

    def cancel(self) -> None:
        self.cancelled.set()


def test_the_scheduler_test_s_one_button_is_a_spec_that_reads_cancel_then_close(qtbot):
    from analyze.scheduler_test_dialog import SchedulerTestDialog
    from services.scheduler_probe import ProbeResult

    probe = _Probe()
    dlg = SchedulerTestDialog(None, probe, "hpc")
    qtbot.addWidget(dlg)
    assert bound_of(dlg._close_btn).spec.id == "scheduler_close" and dlg._close_btn.text() == "Cancel"
    dlg._on_done(ProbeResult(returncode=0, output=[]))
    assert dlg._close_btn.text() == "Close"
    dlg._close_btn.click()
    assert dlg.result() == QDialog.Rejected
    # The run already reported done, so Close cancels nothing and the fake's thread runs out its own 5 s bound: wait
    # past it. Waiting exactly 5 s raced that bound and lost under a loaded lane.
    qtbot.waitUntil(probe.returned.is_set, timeout=10000)


def test_the_granted_node_log_buttons_are_specs_that_press_their_commands(qtbot):
    from analyze.granted_node_log_dialog import GrantedNodeLogDialog

    node = SimpleNamespace(transcript=SimpleNamespace(lines=lambda: ["sent"], subscribe=lambda _cb: (lambda: None)),
                           read_remote_log=lambda: "held")
    dlg = GrantedNodeLogDialog(None, node, "hpc")
    qtbot.addWidget(dlg)
    assert [bound_of(b).spec.id for b in (dlg._refresh_btn, dlg._copy_btn, dlg._close_btn)] == [
        "granted_refresh", "granted_copy", "granted_close"]
    from PySide6.QtWidgets import QApplication

    dlg._copy_btn.click()
    assert "sent" in QApplication.clipboard().text()
    dlg._close_btn.click()
    assert not dlg.isVisible()


# ── Remote storage ────────────────────────────────────────────────────────────

def test_remote_storage_buttons_are_specs_that_say_why_they_are_greyed(qtbot, staged):  # noqa: F811
    from analyze import dialog_controls as dc
    from analyze import remote_storage_dialog as rsd

    host, _ = staged
    dlg = rsd.RemoteStorageDialog(None, host, cache=_LocalCache(host))
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg._tree.topLevelItemCount() == 2 and not dlg._busy, timeout=10_000)
    ids = {b.property("specId") for b in (dlg._keep_btn, dlg._expire_btn, dlg._clear_btn, dlg._delete_btn,
                                          dlg._refresh_btn, dlg._save_rule_btn, dlg._sweep_btn, dlg._close_btn)}
    assert ids == {"storage_keep", "storage_expire", "storage_clear", "storage_delete", "storage_refresh",
                   "storage_save", "storage_sweep", "storage_close"}
    # Nothing selected: the four folder actions are greyed and say so; the listing is read, so sweep is offered.
    for btn in (dlg._keep_btn, dlg._expire_btn, dlg._clear_btn, dlg._delete_btn):
        assert not btn.isEnabled() and dc.SELECT_FOLDERS in btn.toolTip()
    assert dlg._sweep_btn.isEnabled() and not dlg._save_rule_btn.isEnabled()
    assert dc.UNCHANGED in dlg._save_rule_btn.toolTip()
    dlg._tree.topLevelItem(0).setSelected(True)
    assert dlg._keep_btn.isEnabled() and dlg._delete_btn.isEnabled()
    # Changing the host rule's days is what offers Save, from the state the spin box writes.
    dlg._host_days.setValue(dlg._host_days.value() + 3)
    assert dlg._state.host_days == dlg._host_days.value() and dlg._save_rule_btn.isEnabled()
    dlg._busy = True
    dlg._refresh_buttons()
    assert not dlg._refresh_btn.isEnabled() and dc.WAIT in dlg._refresh_btn.toolTip()


def test_remote_storage_expire_in_uses_the_days_the_box_shows(qtbot, staged, monkeypatch):  # noqa: F811
    from analyze import remote_storage_dialog as rsd

    host, _ = staged
    dlg = rsd.RemoteStorageDialog(None, host, cache=_LocalCache(host))
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg._tree.topLevelItemCount() == 2 and not dlg._busy, timeout=10_000)
    dlg._tree.topLevelItem(0).setSelected(True)
    seen = []
    monkeypatch.setattr(dlg, "_apply_expiry", lambda value, verb: seen.append(verb))
    dlg._expire_days.setValue(30)
    assert dlg._state.expire_days == 30
    dlg._expire_btn.click()
    assert seen == ["set to expire in 30 days"]


# ── Bootstrap log ─────────────────────────────────────────────────────────────

def test_the_bootstrap_buttons_are_specs_and_take_turns_with_their_reasons(qtbot, monkeypatch):
    import analyze.remote_dialog as ard
    from analyze import dialog_controls as dc

    monkeypatch.setattr(ard.BootstrapLogDialog, "_spawn", lambda self: None)       # no subprocess in this test
    dlg = ard.BootstrapLogDialog(None, alias="hpc")
    qtbot.addWidget(dlg)
    assert (bound_of(dlg._cancel_btn).spec.id, bound_of(dlg._close_btn).spec.id) == ("bootstrap_cancel", "bootstrap_close")
    assert dlg._cancel_btn.isEnabled() and not dlg._close_btn.isEnabled()
    assert "Cancel stops it" in dlg._close_btn.toolTip()
    dlg._mark_finished(0)
    assert not dlg._cancel_btn.isEnabled() and dc.BootstrapState().running is True
    assert "already ended" in dlg._cancel_btn.toolTip() and dlg._close_btn.isEnabled()
    assert dlg._close_btn.isDefault()


# ── Add / edit remote server ──────────────────────────────────────────────────

def test_the_form_s_foot_is_specs_and_the_primary_says_why_it_is_greyed(qtbot, isolated_config):  # noqa: F811
    import analyze.remote_dialog as ard

    dlg = ard.RemoteFormDialog()
    qtbot.addWidget(dlg)
    assert (bound_of(dlg._ok_btn).spec.id, bound_of(dlg._cancel_btn).spec.id) == ("remote_form_ok", "remote_form_cancel")
    assert dlg._ok_btn.text() == "Add" and dlg._ok_btn.property("variant") == "primary" and dlg._ok_btn.isDefault()
    assert not dlg._ok_btn.isEnabled() and dlg._footer.reason() == "Give the server an alias."
    dlg._name_edit.setText("bad name!")
    assert dlg._footer.reason() == "The alias may hold only letters, digits, dashes and underscores."
    dlg._name_edit.setText("bigbox")
    assert dlg._footer.reason() == "Give the SSH alias to connect with."
    dlg._ssh_alias_edit.setText("me@big")
    assert dlg._ok_btn.isEnabled() and dlg._footer.reason() == ""
    assert not dlg._cancel_btn.isDefault()


def test_the_saved_remote_is_written_from_the_state_with_its_keys_unchanged(qtbot, isolated_config):  # noqa: F811
    import analyze.remote_dialog as ard
    from services.remote_config import RemoteHost

    host = RemoteHost(name="hpc", ssh_alias="me@hpc", compute_launcher="srun --cpus-per-task=4", cache_budget_gb=20,
                      exclusive_node=False, extra_args=("--workers", "4"))
    dlg = ard.RemoteFormDialog(host=host)
    qtbot.addWidget(dlg)
    assert dlg._ok_btn.text() == "Save"
    assert dlg.result_host() == host                               # the form, untouched, round-trips every key
    dlg._exclusive_cb.setChecked(True)
    dlg._cache_budget_spin.setValue(33)
    dlg._extra_args_edit.setText("--workers 8 --tf_threads 2")
    dlg._cpu_only_cb.setChecked(True)
    dlg._queue_wait_spin.setValue(90)
    got = dlg.result_host()
    assert (got.exclusive_node, got.cache_budget_gb, got.extra_args, got.cpu_only, got.queue_wait_timeout_min) == (
        True, 33, ("--workers", "8", "--tf_threads", "2"), True, 90)
    assert (got.name, got.ssh_alias, got.compute_launcher) == ("hpc", "me@hpc", "srun --cpus-per-task=4")
    dlg._compute_loc_combo.setCurrentIndex(0)                       # back to the SSH host itself: no launcher saved
    assert dlg.result_host().compute_launcher == ""


# ── Manage remote servers ─────────────────────────────────────────────────────

def test_manage_remotes_buttons_are_specs_that_wait_for_a_selection(qtbot, isolated_config):  # noqa: F811
    import analyze.remote_dialog as ard
    from analyze import dialog_controls as dc
    from services.remote_config import RemoteHost, write_remote

    write_remote(RemoteHost(name="hpc", ssh_alias="me@hpc"))
    dlg = ard.ManageRemotesDialog()
    qtbot.addWidget(dlg)
    ids = [bound_of(b).spec.id for b in (dlg._edit_btn, dlg._test_btn, dlg._bootstrap_btn, dlg._storage_btn,
                                         dlg._delete_btn, dlg._add_btn, dlg._close_btn)]
    assert ids == ["manage_edit", "manage_test", "manage_bootstrap", "manage_storage", "manage_delete", "manage_add",
                   "manage_close"]
    assert dlg._add_btn.property("variant") == "primary" and dlg._add_btn.isDefault()
    dlg._list.clearSelection()
    for btn in (dlg._edit_btn, dlg._test_btn, dlg._bootstrap_btn, dlg._storage_btn, dlg._delete_btn):
        assert not btn.isEnabled() and dc.PICK_SERVER in btn.toolTip()
    dlg._list.setCurrentRow(0)
    for btn in (dlg._edit_btn, dlg._test_btn, dlg._bootstrap_btn, dlg._storage_btn, dlg._delete_btn):
        assert btn.isEnabled()
    dlg._state.testing = True
    dlg._binder.refresh()
    assert dlg._test_btn.text() == "Testing…" and not dlg._test_btn.isEnabled()
    dlg._state.testing = False
    dlg._binder.refresh()
    assert dlg._test_btn.text() == "Test" and dlg._test_btn.isEnabled()


# ── SSH key wizard ────────────────────────────────────────────────────────────

def test_the_key_wizard_s_steps_are_specs_that_open_in_order_with_their_reasons(qtbot, tmp_path, monkeypatch):
    import analyze.remote_dialog as ard
    from analyze import dialog_controls as dc

    monkeypatch.setattr(ard.ssh_key_setup, "default_key_path", lambda alias: tmp_path / "no-such-key")
    dlg = ard.SSHKeyWizardDialog(None, ssh_alias="hpc")
    qtbot.addWidget(dlg)
    ids = [bound_of(b).spec.id for b in (dlg._generate_btn, dlg._copy_btn, dlg._verify_btn, dlg._use_btn, dlg._close_btn)]
    assert ids == ["keywizard_generate", "keywizard_copy", "keywizard_verify", "keywizard_use", "keywizard_close"]
    assert not dlg._copy_btn.isEnabled() and not dlg._verify_btn.isEnabled() and not dlg._use_btn.isEnabled()
    assert "Generate the key first" in dlg._copy_btn.toolTip() and dlg._footer.reason() == "Verify the key first."
    dlg._set(step2=True)
    assert dlg._copy_btn.isEnabled() and dlg._verify_btn.isEnabled() and not dlg._use_btn.isEnabled()
    dlg._set(copied=True)
    assert dlg._copy_btn.text() == "Copied"
    dlg._set(copied=False)
    assert dlg._copy_btn.text() == "Copy"
    dlg._set(verifying=True)
    assert not dlg._verify_btn.isEnabled() and dc.KeyWizardState().verifying is False
    dlg._set(verifying=False, verified=True)
    assert dlg._use_btn.isEnabled() and dlg._footer.reason() == "" and dlg._use_btn.property("variant") == "primary"


def test_the_form_s_probe_and_fetch_buttons_are_specs_that_wait_for_their_answer(qtbot, isolated_config):  # noqa: F811
    import analyze.remote_dialog as ard

    dlg = ard.RemoteFormDialog()
    qtbot.addWidget(dlg)
    ids = [bound_of(b).spec.id for b in (dlg._test_btn, dlg._setup_key_btn, dlg._fetch_prof_btn, dlg._test_sched_btn)]
    assert ids == ["remote_form_test_ssh", "remote_form_setup_key", "remote_form_fetch", "remote_form_test_scheduler"]
    assert all(b.isEnabled() for b in (dlg._test_btn, dlg._setup_key_btn, dlg._fetch_prof_btn, dlg._test_sched_btn))
    dlg._set_busy(testing_ssh=True)
    assert not dlg._test_btn.isEnabled() and "already running" in dlg._test_btn.toolTip()
    dlg._set_busy(testing_ssh=False, fetching=True)
    assert dlg._test_btn.isEnabled() and not dlg._fetch_prof_btn.isEnabled()
    dlg._set_busy(fetching=False)
    assert dlg._fetch_prof_btn.isEnabled()
    # Test SSH with no alias answers on the form, and takes nothing.
    dlg._test_btn.click()
    assert dlg._test_btn.isEnabled() and "Set an SSH alias" in dlg._test_result_lbl.text()


def test_the_remote_paths_disclosure_keeps_its_state(qtbot, isolated_config):  # noqa: F811
    import analyze.remote_dialog as ard

    dlg = ard.RemoteFormDialog()
    qtbot.addWidget(dlg)
    assert dlg._state.advanced_open is False and "▾" not in dlg._advanced_btn.text()
    dlg._advanced_btn.setChecked(True)
    assert dlg._state.advanced_open is True and not dlg._advanced_frame.isHidden()
    dlg._advanced_btn.setChecked(False)
    assert dlg._state.advanced_open is False
