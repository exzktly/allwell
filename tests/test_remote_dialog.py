"""Smoke tests for analyze.remote_dialog (v5.1.0).

Requires PySide6 + pytest-qt. Skipped when those aren't installed (e.g.
the lean CI runner used for the pure-logic test suite).

Coverage:
* RemoteFormDialog populates correctly in Add and Edit modes.
* OK is disabled until alias + ssh_alias are filled and the alias
  matches the validator.
* result_host round-trips through the dataclass.
* ManageRemotesDialog reflects the on-disk file and refreshes after a
  write_remote / delete_remote.
* BootstrapLogDialog spawns the bootstrap subprocess and surfaces its
  stdout — we substitute a tiny shim script so the test runs in
  milliseconds, not minutes.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest


pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt

from services.remote_config import RemoteHost, load_remotes, write_remote

# Imported after the importorskip so the module fails fast on a bare
# Python runner without Qt instead of importing analyze.remote_dialog.
from analyze.remote_dialog import (
    BootstrapLogDialog, ManageRemotesDialog, RemoteFormDialog,
)


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    """Point ALLWELL_REMOTES at an isolated tmp file so dialog
    interactions don't touch the developer's real config."""
    cfg = tmp_path / "remotes.toml"
    monkeypatch.setenv("ALLWELL_REMOTES", str(cfg))
    return cfg


# ── RemoteFormDialog ────────────────────────────────────────────────────────


def test_form_add_mode_defaults_match_dataclass(qtbot, isolated_config):
    dlg = RemoteFormDialog()
    qtbot.addWidget(dlg)
    assert dlg._name_edit.text() == ""
    assert dlg._ssh_alias_edit.text() == ""
    # Defaults from the RemoteHost dataclass now surface as *placeholders*
    # (the field stays empty; the default is applied at save time via
    # ``text().strip() or "<default>"``).
    assert dlg._project_dir_edit.text() == ""
    assert dlg._project_dir_edit.placeholderText() == "~/allwell"
    assert dlg._staging_dir_edit.text() == ""
    assert dlg._staging_dir_edit.placeholderText() == "~/.allwell-staging"
    assert dlg._python_edit.text() == ""
    assert dlg._python_edit.placeholderText() == "~/miniforge3/envs/allwell/bin/python"
    assert dlg._cpu_only_cb.isChecked() is False
    assert dlg._cache_budget_spin.value() == 200
    # OK disabled until both required fields are non-empty.
    ok_btn = dlg._ok_btn
    assert not ok_btn.isEnabled()


def test_form_edit_mode_populates_from_host_and_locks_name(qtbot, isolated_config):
    host = RemoteHost(
        name="bigbox", ssh_alias="user@big.example",
        remote_project_dir="~/code/allwell",
        cpu_only=True, cache_budget_gb=42,
        extra_args=("--workers", "16"),
    )
    dlg = RemoteFormDialog(host=host)
    qtbot.addWidget(dlg)
    assert dlg._name_edit.text() == "bigbox"
    assert dlg._name_edit.isReadOnly()
    assert dlg._ssh_alias_edit.text() == "user@big.example"
    assert dlg._cpu_only_cb.isChecked() is True
    assert dlg._cache_budget_spin.value() == 42
    assert dlg._extra_args_edit.text() == "--workers 16"


def test_form_ok_enabled_only_with_valid_alias(qtbot, isolated_config):
    dlg = RemoteFormDialog(existing_names={"taken"})
    qtbot.addWidget(dlg)
    ok_btn = dlg._ok_btn

    dlg._name_edit.setText("good")
    dlg._ssh_alias_edit.setText("alias")
    assert ok_btn.isEnabled()

    # Alias with disallowed character.
    dlg._name_edit.setText("not good!")
    assert not ok_btn.isEnabled()

    # Conflict with existing name.
    dlg._name_edit.setText("taken")
    assert not ok_btn.isEnabled()


def test_form_result_host_round_trip(qtbot, isolated_config):
    dlg = RemoteFormDialog()
    qtbot.addWidget(dlg)
    dlg._name_edit.setText("dev")
    dlg._ssh_alias_edit.setText("dev-box")
    dlg._cpu_only_cb.setChecked(True)
    dlg._cache_budget_spin.setValue(123)
    dlg._extra_args_edit.setText("--workers 8 --tf_threads 4")
    host = dlg.result_host()
    assert host.name == "dev"
    assert host.ssh_alias == "dev-box"
    assert host.cpu_only is True
    assert host.cache_budget_gb == 123
    assert host.extra_args == ("--workers", "8", "--tf_threads", "4")


def test_form_granted_node_settings_reach_the_saved_host(qtbot, isolated_config):
    """The two Granted node spin boxes show the host's values and what the user sets is what result_host() returns
    (48 h and 7 min, neither a default, so a field that is built but not read back cannot pass)."""
    dlg = RemoteFormDialog()
    qtbot.addWidget(dlg)
    assert dlg._granted_limit_spin.value() == 24
    assert dlg._granted_idle_spin.value() == 30
    dlg._name_edit.setText("dev")
    dlg._ssh_alias_edit.setText("dev-box")
    dlg._granted_limit_spin.setValue(48)
    dlg._granted_idle_spin.setValue(7)
    host = dlg.result_host()
    assert (host.granted_time_limit_h, host.granted_idle_release_min) == (48, 7)

    edit = RemoteFormDialog(host=RemoteHost(name="b", ssh_alias="b", granted_time_limit_h=72,
                                            granted_idle_release_min=0))
    qtbot.addWidget(edit)
    assert edit._granted_limit_spin.value() == 72
    assert edit._granted_idle_spin.value() == 0
    assert edit._granted_idle_spin.specialValueText() == "" and edit._granted_idle_spin.suffix() == ""
    assert edit.result_host().granted_idle_release_min == 0


# ── ManageRemotesDialog ─────────────────────────────────────────────────────


def test_manage_dialog_lists_existing_remotes(qtbot, isolated_config):
    write_remote(
        RemoteHost(name="alpha", ssh_alias="alpha-host"),
        path=isolated_config,
    )
    write_remote(
        RemoteHost(name="beta", ssh_alias="beta-host"),
        path=isolated_config,
    )
    dlg = ManageRemotesDialog()
    qtbot.addWidget(dlg)
    names = {
        dlg._list.item(i).data(Qt.UserRole)
        for i in range(dlg._list.count())
    }
    assert names == {"alpha", "beta"}


def test_manage_dialog_empty_state_disables_buttons(qtbot, isolated_config):
    dlg = ManageRemotesDialog()
    qtbot.addWidget(dlg)
    assert dlg._list.count() == 0
    # ``isVisible()`` is False under the offscreen QPA (the top-level is never
    # shown); ``not isHidden()`` is the robust check that the empty-state hint
    # wasn't explicitly hidden (it's ``setVisible(count == 0)``).
    assert not dlg._empty_hint.isHidden()
    # Selection-dependent buttons start disabled.
    assert not dlg._edit_btn.isEnabled()
    assert not dlg._delete_btn.isEnabled()
    assert not dlg._test_btn.isEnabled()
    assert not dlg._bootstrap_btn.isEnabled()


def test_manage_dialog_reload_after_external_write(qtbot, isolated_config):
    dlg = ManageRemotesDialog()
    qtbot.addWidget(dlg)
    assert dlg._list.count() == 0

    # Simulate the user adding a remote elsewhere.
    write_remote(
        RemoteHost(name="late", ssh_alias="late-host"),
        path=isolated_config,
    )
    dlg._reload()
    assert dlg._list.count() == 1
    assert dlg._list.item(0).data(Qt.UserRole) == "late"


def test_manage_dialog_emits_remotes_changed_after_delete(qtbot, isolated_config, monkeypatch):
    write_remote(
        RemoteHost(name="doomed", ssh_alias="x"),
        path=isolated_config,
    )
    dlg = ManageRemotesDialog()
    qtbot.addWidget(dlg)
    dlg._list.setCurrentRow(0)

    # Auto-confirm the QMessageBox.
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)

    received: list = []
    dlg.remotes_changed.connect(lambda: received.append(True))
    dlg._on_delete()
    assert received == [True]
    assert load_remotes(isolated_config) == {}


# ── BootstrapLogDialog ──────────────────────────────────────────────────────


def test_bootstrap_dialog_streams_subprocess_stdout(qtbot, tmp_path, monkeypatch):
    """Substitute the real bootstrap with a tiny shim that prints three
    lines and exits cleanly. The dialog should see the lines flow into
    its log pane and end with a Complete title."""
    # The dialog asks ``services.remote_runner.repo_root`` where the bootstrap
    # script lives, so the shim goes into a scratch tree that stands in for the
    # repository root. It must never be written over the real
    # ``services/remote_bootstrap.py``: under xdist another worker may load that
    # file in the same moment, and ran this test's shim (whose first
    # ``sys.stdout.flush()`` raised in ``test_say_survives_a_nulled_stdout``).
    fake_root = tmp_path / "repo"
    (fake_root / "services").mkdir(parents=True)
    (fake_root / "services" / "remote_bootstrap.py").write_text(
        "import sys, time\n"
        "for i in range(3):\n"
        "    print(f'fake bootstrap line {i}')\n"
        "    sys.stdout.flush()\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("services.remote_runner.repo_root", lambda: fake_root)
    real = Path(__file__).resolve().parent.parent / "services" / "remote_bootstrap.py"
    real_before = real.read_bytes()
    try:
        dlg = BootstrapLogDialog(parent=None, alias="testhost")
        qtbot.addWidget(dlg)
        deadline = time.monotonic() + 10
        while dlg._exit_code is None and time.monotonic() < deadline:
            qtbot.wait(50)
        assert dlg._exit_code == 0
        text = dlg._log.toPlainText()
        assert "fake bootstrap line 0" in text
        assert "fake bootstrap line 2" in text
        assert "complete" in dlg._title_lbl.text().lower()
    finally:
        assert real.read_bytes() == real_before, "the test touched the real bootstrap script"


def test_form_refuses_an_alias_ssh_would_read_as_an_option(qtbot, isolated_config):
    sentence = "'ssh_alias' must not start with '-' (ssh would read it as an option)."
    dlg = RemoteFormDialog()
    qtbot.addWidget(dlg)
    dlg._name_edit.setText("box")
    dlg._ssh_alias_edit.setText("box")
    assert dlg._ok_btn.isEnabled() and dlg.form_error() is None
    dlg._ssh_alias_edit.setText(" -oX")
    assert not dlg._ok_btn.isEnabled()
    assert dlg._state.ok_reason == sentence
    assert dlg.form_error() == sentence


def test_fetching_profiles_starts_nothing_for_an_alias_that_is_an_option(qtbot, isolated_config, monkeypatch):
    started = []
    monkeypatch.setattr("services.remote_config.run_bounded", lambda cmd, **_k: started.append(cmd))
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.name))
    dlg = RemoteFormDialog()
    qtbot.addWidget(dlg)
    dlg._ssh_alias_edit.setText("-oProxyCommand=touch pwned")
    dlg._fetch_prof_btn.click()
    assert started == []
    assert dlg._test_result_lbl.text() == "'ssh_alias' must not start with '-' (ssh would read it as an option)."
    assert not dlg._state.fetching, "the button is left waiting for an answer that never comes"


def test_the_key_wizard_does_not_open_for_an_alias_that_is_an_option(qtbot, isolated_config, monkeypatch):
    opened = []
    monkeypatch.setattr("analyze.remote_dialog.SSHKeyWizardDialog", lambda *a, **k: opened.append(k))
    dlg = RemoteFormDialog()
    qtbot.addWidget(dlg)
    dlg._ssh_alias_edit.setText("lab@-oX")
    dlg._open_ssh_key_wizard()
    assert opened == []
    assert dlg._test_result_lbl.text() == (
        "The host in 'ssh_alias' must not start with '-' (ssh would read it as an option).")


BAD_BLOCK = '[remote.bad]\nssh_alias = "-oX"\nremote_staging_dir = "/lab/x"\n'
GOOD_BLOCK = '[remote.good]\nssh_alias = "box"\n'


@pytest.mark.parametrize("text, listed", [(BAD_BLOCK + GOOD_BLOCK, 1), (GOOD_BLOCK + BAD_BLOCK, 1), (BAD_BLOCK, 0)])
def test_manage_remotes_names_an_entry_it_leaves_out(qtbot, isolated_config, text, listed):
    isolated_config.write_text(text, encoding="utf-8")
    dlg = ManageRemotesDialog()
    qtbot.addWidget(dlg)
    assert dlg._list.count() == listed
    assert not dlg._left_out_lbl.isHidden()
    assert dlg._left_out_lbl.text() == (
        "“bad” is left out: 'ssh_alias' must not start with '-' (ssh would read it as an option).\n"
        f"Correct or delete it in {isolated_config}, then reopen this window.")
    assert dlg._empty_hint.isHidden(), "“No remotes configured yet” is untrue of a file that holds one"


def test_manage_remotes_shows_no_left_out_line_without_one(qtbot, isolated_config):
    dlg = ManageRemotesDialog()
    qtbot.addWidget(dlg)
    assert dlg._left_out_lbl.isHidden() and not dlg._empty_hint.isHidden()


def test_adding_a_server_under_a_left_out_name_is_refused_on_screen(qtbot, isolated_config, monkeypatch):
    isolated_config.write_text(BAD_BLOCK, encoding="utf-8")
    said = []
    monkeypatch.setattr("analyze.remote_dialog.QMessageBox.critical", lambda _p, _t, text: said.append(text))
    dlg = RemoteFormDialog()
    qtbot.addWidget(dlg)
    dlg._name_edit.setText("bad")
    dlg._ssh_alias_edit.setText("box")
    dlg._ok_btn.click()
    assert said and f"'remote.bad' is in {isolated_config} but is left out" in said[0]
    assert dlg.result() != dlg.DialogCode.Accepted
    assert isolated_config.read_text(encoding="utf-8") == BAD_BLOCK


def test_manage_remotes_opens_on_a_file_it_cannot_parse_and_reports_it_once(qtbot, isolated_config, monkeypatch):
    isolated_config.write_text("[remote.x\n", encoding="utf-8")
    said = []
    for kind in ("critical", "warning"):
        monkeypatch.setattr(f"analyze.remote_dialog.QMessageBox.{kind}", lambda _p, _t, text, *_a: said.append(text))
    dlg = ManageRemotesDialog()
    qtbot.addWidget(dlg)
    assert len(said) == 1 and "Cannot parse" in said[0]
    assert dlg._left_out_lbl.isHidden()


@pytest.mark.parametrize("text", [
    'remote = { doomed = { ssh_alias = "x" } }\n', 'remote.doomed.ssh_alias = "x"\n',
], ids=["inline table", "dotted keys"])
def test_delete_of_an_entry_with_no_section_says_so_and_leaves_the_file(qtbot, isolated_config, monkeypatch, text):
    from PySide6.QtWidgets import QMessageBox

    isolated_config.write_text(text, encoding="utf-8")
    dlg = ManageRemotesDialog()
    qtbot.addWidget(dlg)
    dlg._list.setCurrentRow(0)
    said, changed = [], []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, title, body, *a: said.append((title, body)))
    dlg.remotes_changed.connect(lambda: changed.append(True))
    assert dlg._delete_btn.isEnabled()
    dlg._delete_btn.click()
    (title, body), = said
    assert title == "Delete failed"
    assert body.startswith("Could not write to remotes.toml:\n'remote.doomed' cannot be deleted: ")
    assert changed == [] and dlg._list.count() == 1
    assert isolated_config.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("field, key", [("_project_dir_edit", "remote_project_dir"),
                                        ("_staging_dir_edit", "remote_staging_dir")])
def test_save_refuses_a_tilde_user_folder(qtbot, isolated_config, monkeypatch, field, key):
    from PySide6.QtWidgets import QMessageBox

    said = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, title, body, *a: said.append((title, body)))
    dlg = RemoteFormDialog()
    qtbot.addWidget(dlg)
    dlg._name_edit.setText("box")
    dlg._ssh_alias_edit.setText("box")
    getattr(dlg, field).setText("  ~bo/runs ")
    dlg._ok_btn.click()
    assert said == [("Invalid form", f"'{key}' cannot be '~bo/runs': '~' followed by a user name is not expanded. "
                                     "Write it as '~/…' (in your own home folder) or as an absolute path.")]
    assert not isolated_config.exists()
    getattr(dlg, field).setText("~/runs")
    assert dlg.form_error() is None
