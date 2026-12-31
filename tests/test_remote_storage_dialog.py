"""The Storage browser in Manage Remotes, driven through its own buttons.

The remote is a staging tree in a temp directory and every script the dialog
sends runs in local bash, so a test that presses Delete checks the folder is
gone from disk — not that a function was called.
"""

from __future__ import annotations

import json
import os
import subprocess
import time

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from analyze import remote_storage_dialog as rsd  # noqa: E402
from analyze.remote_dialog import ManageRemotesDialog, RemoteFormDialog  # noqa: E402
from services import remote_storage as rs  # noqa: E402
from services.remote_config import RemoteHost, load_remotes, write_remote  # noqa: E402

DAY = 86400
_CLOCK = int(time.time())
RUN_A = "run-00000000000000aa-0000000000000011"
RUN_B = "run-00000000000000bb-0000000000000022"


class _LocalCache:
    def __init__(self, host: RemoteHost):
        self.host = host

    def _ssh_script(self, script, *, check, timeout_s=None):
        return subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, timeout=60)


def _age(path, days):
    # One clock for the whole file: files aged a moment apart would otherwise differ
    # by microseconds, and ``find -newer`` reads that as a write after the marker.
    t = _CLOCK - days * DAY
    os.utime(path, (t, t))


def _run_folder(staging, name, project, days=40):
    d = staging / "runs" / name
    (d / "out").mkdir(parents=True)
    (d / "out" / "A1_out.zip").write_bytes(b"x" * 2000)
    (d / rs.RUN_LABEL).write_text(json.dumps({"run_id": name, "project": project, "created": 1_700_000_000,
                                               "output_dir": f"/u/{project}/out"}))
    (d / rs.RUN_FETCHED).write_text("1")         # its results were downloaded and verified
    for p in (d / "out" / "A1_out.zip", d / "out", d / rs.RUN_LABEL, d):
        _age(p, days)
    return d


@pytest.fixture
def staged(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    staging = tmp_path / "staging"
    _run_folder(staging, RUN_A, "ProjA")
    _run_folder(staging, RUN_B, "ProjB")
    host = RemoteHost(name="h", ssh_alias="me@h", remote_staging_dir=str(staging))
    write_remote(host)
    return host, staging


def _open(qtbot, host):
    dlg = rsd.RemoteStorageDialog(None, host, cache=_LocalCache(host))
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg._tree.topLevelItemCount() == 2 and not dlg._busy, timeout=10_000)
    return dlg


def _row(dlg, folder):
    for i in range(dlg._tree.topLevelItemCount()):
        row = dlg._tree.topLevelItem(i)
        if row.text(2) == folder:
            return row
    raise AssertionError(f"no row for {folder}")


def test_the_browser_shows_each_folder_s_project_and_size(qtbot, staged):
    host, _ = staged
    dlg = _open(qtbot, host)
    row = _row(dlg, RUN_B)
    assert row.text(0) == "ProjB"
    assert row.text(1) == "Run"
    # The 2,000-byte output plus the label and directory entries ``du -sb`` counts.
    assert row.text(3) == rsd.human_bytes(row.data(0, Qt.UserRole).size)
    assert 2000 <= row.data(0, Qt.UserRole).size < 3000
    assert row.text(5) == "40 d ago"
    assert row.text(6) == "Never"
    assert "2 run folder(s), 0 dataset(s)" in dlg._summary.text()


def test_delete_removes_only_the_selected_folder_from_the_server(qtbot, staged, monkeypatch):
    host, staging = staged
    dlg = _open(qtbot, host)
    prompts: list[str] = []
    monkeypatch.setattr(dlg, "_confirm", lambda _title, text: prompts.append(text) or True)
    _row(dlg, RUN_A).setSelected(True)
    assert dlg._delete_btn.isEnabled()

    qtbot.mouseClick(dlg._delete_btn, Qt.LeftButton)
    qtbot.waitUntil(lambda: dlg._tree.topLevelItemCount() == 1 and not dlg._busy, timeout=10_000)

    assert sorted(p.name for p in (staging / "runs").iterdir()) == [RUN_B]
    assert f"run {RUN_A} (project ProjA)" in prompts[0]
    assert dlg._status.text().startswith("1 folder(s) deleted.")


def test_a_refused_confirmation_deletes_nothing(qtbot, staged, monkeypatch):
    host, staging = staged
    dlg = _open(qtbot, host)
    monkeypatch.setattr(dlg, "_confirm", lambda *_a: False)
    _row(dlg, RUN_A).setSelected(True)
    qtbot.mouseClick(dlg._delete_btn, Qt.LeftButton)
    assert not dlg._busy
    assert sorted(p.name for p in (staging / "runs").iterdir()) == [RUN_A, RUN_B]


def test_keep_forever_writes_the_expiry_on_the_server(qtbot, staged):
    host, staging = staged
    dlg = _open(qtbot, host)
    _row(dlg, RUN_A).setSelected(True)
    qtbot.mouseClick(dlg._keep_btn, Qt.LeftButton)
    qtbot.waitUntil(lambda: _row(dlg, RUN_A).text(6) == "Never (kept)" and not dlg._busy, timeout=10_000)
    assert (staging / "runs" / RUN_A / rs.RUN_EXPIRY).read_text().strip() == rs.KEEP


def test_the_host_rule_is_saved_and_remove_expired_honours_keep(qtbot, staged, monkeypatch):
    host, staging = staged
    (staging / "runs" / RUN_A / rs.RUN_EXPIRY).write_text("keep\n")
    dlg = _open(qtbot, host)
    saved: list[RemoteHost] = []
    dlg.host_changed.connect(saved.append)
    dlg._host_days.setValue(30)
    assert _row(dlg, RUN_B).text(6) == "Never"      # unsaved: nothing re-drawn yet
    qtbot.mouseClick(dlg._save_rule_btn, Qt.LeftButton)

    assert load_remotes()["h"].storage_expiry_days == 30
    assert saved and saved[0].storage_expiry_days == 30
    assert _row(dlg, RUN_B).text(6) == "Expired"
    assert _row(dlg, RUN_A).text(6) == "Never (kept)"

    monkeypatch.setattr(dlg, "_confirm", lambda *_a: True)
    qtbot.mouseClick(dlg._sweep_btn, Qt.LeftButton)
    qtbot.waitUntil(lambda: dlg._tree.topLevelItemCount() == 1 and not dlg._busy, timeout=10_000)
    assert sorted(p.name for p in (staging / "runs").iterdir()) == [RUN_A]
    assert f"removed expired run {RUN_B}" in dlg._status.text()


def test_manage_remotes_opens_the_browser_on_the_selected_host(qtbot, staged, monkeypatch):
    host, _ = staged
    opened: list[RemoteHost] = []

    class _Fake:
        def __init__(self, _parent, h):
            opened.append(h)
            self.host_changed = type("S", (), {"connect": lambda *_a: None})()

        def exec(self):
            return 0

        def deleteLater(self):
            pass

    monkeypatch.setattr(rsd, "RemoteStorageDialog", _Fake)
    dlg = ManageRemotesDialog(None)
    qtbot.addWidget(dlg)
    assert not dlg._storage_btn.isEnabled()
    dlg._list.setCurrentRow(0)
    assert dlg._storage_btn.isEnabled()
    qtbot.mouseClick(dlg._storage_btn, Qt.LeftButton)
    assert [h.name for h in opened] == ["h"]


def test_editing_a_host_keeps_the_settings_the_form_does_not_show(qtbot):
    host = RemoteHost(name="h", ssh_alias="me@h", storage_expiry_days=12, auto_gc=True,
                      measured_bandwidth_mbps=42.0)
    form = RemoteFormDialog(None, host=host)
    qtbot.addWidget(form)
    result = form.result_host()
    assert (result.storage_expiry_days, result.auto_gc, result.measured_bandwidth_mbps) == (12, True, 42.0)


def test_a_folder_all_well_did_not_make_is_shown_but_never_deleted(qtbot, staged, monkeypatch):
    host, staging = staged
    foreign = staging / "runs" / "my-results"
    foreign.mkdir()
    (foreign / "keep.csv").write_text("mine")
    _age(foreign, 40)
    dlg = rsd.RemoteStorageDialog(None, host, cache=_LocalCache(host))
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg._tree.topLevelItemCount() == 3 and not dlg._busy, timeout=10_000)
    assert _row(dlg, "my-results").text(6) == "Not All-Well's (left alone)"
    monkeypatch.setattr(dlg, "_confirm", lambda *_a: pytest.fail("asked to confirm deleting a foreign folder"))
    _row(dlg, "my-results").setSelected(True)
    qtbot.mouseClick(dlg._delete_btn, Qt.LeftButton)
    assert not dlg._busy and (foreign / "keep.csv").read_text() == "mine"
    assert "not made by All-Well" in dlg._status.text()


@pytest.mark.parametrize("field, value", [("_ssh_alias_edit", "me@another-server"),
                                          ("_staging_dir_edit", "/scratch/me/allwell-staging")])
def test_pointing_a_host_elsewhere_drops_its_storage_expiry(qtbot, field, value):
    """An expiry rule carried to another server or folder would start removing things there."""
    host = RemoteHost(name="h", ssh_alias="me@h", storage_expiry_days=12, auto_gc=True)
    form = RemoteFormDialog(None, host=host)
    qtbot.addWidget(form)
    getattr(form, field).setText(value)
    result = form.result_host()
    assert result.storage_expiry_days == 0
    assert result.auto_gc is True


def test_a_failed_refresh_leaves_nothing_to_act_on(qtbot, staged):
    host, _ = staged
    dlg = _open(qtbot, host)
    assert dlg._listing is not None

    def down(script, *, check, timeout_s=None):
        return subprocess.CompletedProcess([], 255, "", "ssh: connect to host h: Connection timed out")

    dlg._cache._ssh_script = down
    dlg.refresh()
    qtbot.waitUntil(lambda: not dlg._busy, timeout=10_000)
    assert dlg._listing is None and dlg._tree.topLevelItemCount() == 0
    assert not dlg._sweep_btn.isEnabled()
    assert "Nothing shown is current" in dlg._status.text()


def test_a_folder_in_use_says_why_in_its_tooltip(qtbot, staged):
    """The Expires column only says *In use*; which rule kept the folder is what
    tells a finished run held by a stale signal from one that is really running."""
    host, staging = staged
    (staging / "runs" / RUN_A / ".aw_beat").mkdir()
    (staging / "runs" / RUN_A / ".aw_beat" / "alive").touch()
    dlg = _open(qtbot, host)
    busy, idle = _row(dlg, RUN_A), _row(dlg, RUN_B)
    assert busy.text(6) == "In use"
    assert "\nIn use: its heartbeat was touched " in busy.toolTip(6)
    assert "In use" not in idle.toolTip(6)


def test_the_folders_tree_carries_no_python_event_filter(qtbot, staged, monkeypatch):
    """The two-line form follows the tree's width from the tree's own resize, not from a Python event filter: a filter
    runs Python for every event the tree receives (hover, paint, timers), the kind removed as a suspected crash site."""
    from PySide6.QtCore import QObject

    host, _ = staged
    installed = []
    original = QObject.installEventFilter

    def spy(watched, filter_obj):
        installed.append((type(watched).__name__, type(filter_obj).__name__))
        return original(watched, filter_obj)

    monkeypatch.setattr(QObject, "installEventFilter", spy)
    dlg = _open(qtbot, host)
    monkeypatch.setattr(QObject, "installEventFilter", original)
    on_the_dialog = [pair for pair in installed if pair[1] == "RemoteStorageDialog"]
    assert on_the_dialog == [], f"the dialog filters the events of {on_the_dialog}"
    assert type(dlg).eventFilter is rsd.QDialog.eventFilter, "RemoteStorageDialog overrides eventFilter"


def test_the_folders_turn_two_line_as_the_dialog_narrows_and_back_as_it_widens(qtbot, staged):
    """Resizing the dialog itself (not pinning the tree's width) is what a user does; the form follows it both ways."""
    host, _ = staged
    dlg = _open(qtbot, host)
    dlg.setModal(False)
    dlg.show()
    qtbot.waitExposed(dlg)
    tree = dlg._tree
    assert dlg._wanted_width > 0
    dlg.resize(dlg._wanted_width + 400, 560)
    qtbot.waitUntil(lambda: tree.viewport().width() >= dlg._wanted_width, timeout=2_000)
    assert not dlg._compact and not tree.isHeaderHidden() and not tree.isColumnHidden(1)
    dlg.setMinimumWidth(0)
    dlg.resize(max(dlg.minimumSizeHint().width(), 200), 560)
    qtbot.waitUntil(lambda: tree.viewport().width() < dlg._wanted_width, timeout=2_000)
    assert dlg._compact and tree.isHeaderHidden() and tree.isColumnHidden(1)
    dlg.resize(dlg._wanted_width + 400, 560)
    qtbot.waitUntil(lambda: tree.viewport().width() >= dlg._wanted_width, timeout=2_000)
    assert not dlg._compact and not tree.isHeaderHidden() and not tree.isColumnHidden(1)


def test_a_clean_up_rule_that_cannot_be_saved_to_a_broken_file_says_so(qtbot, staged, tmp_path):
    host, _staging = staged
    dlg = _open(qtbot, host)
    (tmp_path / "remotes.toml").write_text("[remote.x\n", encoding="utf-8")
    dlg._on_save_rule()
    assert dlg._status.text().startswith("Could not write remotes.toml: Cannot parse ")
