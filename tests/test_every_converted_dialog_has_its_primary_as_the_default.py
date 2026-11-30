"""Every dialog the control-spec conversion touched is opened and asked ``dialog_primary_is_default`` (tracker row M4).

The measured check (``tests/_layout_checks.dialog_primary_is_default``) says that a dialog's one visible primary button is its
default, so Enter does it. The page tour visits no dialog, so it bites only where a test opens one; Copy analysis and Reset
analysis are opened by the spec walk (``tests/_spec_pages.py``), and this file opens the rest of §4.6's dialogs the way
the app does and runs the check on each.

Name the wrong implementation that still passes: the check returns ``[]`` for anything that is not a ``QDialog`` and for a
dialog with no visible primary, so a case that built the wrong object, or one whose primary was never shown, would pass it
for nothing. Each case therefore also asserts that the object is a dialog and which primaries it shows (an empty list is a
statement too: the dialog has none), so a foot that lost its primary, or gained a second, fails here as well.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QDialog, QPushButton  # noqa: E402

from tests._layout_checks import dialog_primary_is_default, visible_widgets  # noqa: E402
from tests.test_analyze_background_map import qapp, tab  # noqa: E402,F401
from tests.test_local_storage import home, populated  # noqa: E402,F401
from tests.test_nanowell_full_montage import montage_page  # noqa: E402,F401
from tests.test_nanowell_page_array_layers import qc_page  # noqa: E402,F401
from tests.test_remote_dialog import isolated_config  # noqa: E402,F401
from tests.test_remote_storage_dialog import _LocalCache, staged  # noqa: E402,F401

#: A dialog whose primaries this file does not pin (it still runs the check).
ANY = object()


def _remote_form(qtbot, **_):
    from analyze import remote_dialog as ard

    return ard.RemoteFormDialog()


def _key_wizard(qtbot, monkeypatch, tmp_path, **_):
    from analyze import remote_dialog as ard
    from services import ssh_key_setup

    monkeypatch.setattr(ssh_key_setup, "default_key_path", lambda _a: tmp_path / "allwell_hpc")
    return ard.SSHKeyWizardDialog(None, ssh_alias="hpc")


def _bootstrap_log(qtbot, monkeypatch, **_):
    from analyze import remote_dialog as ard

    monkeypatch.setattr(ard.BootstrapLogDialog, "_spawn", lambda _self: None)
    return ard.BootstrapLogDialog(None, alias="hpc")


def _manage_remotes(qtbot, **_):
    from analyze import remote_dialog as ard

    return ard.ManageRemotesDialog()


def _remote_storage(qtbot, staged, **_):  # noqa: F811
    from analyze import remote_storage_dialog as rsd

    host, _ = staged
    dlg = rsd.RemoteStorageDialog(None, host, cache=_LocalCache(host))
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg._tree.topLevelItemCount() == 2 and not dlg._busy, timeout=10_000)
    return dlg


def _granted_log(qtbot, **_):
    from types import SimpleNamespace

    from analyze.granted_node_log_dialog import GrantedNodeLogDialog

    node = SimpleNamespace(transcript=SimpleNamespace(lines=lambda: ["sent"], subscribe=lambda _cb: (lambda: None)),
                           read_remote_log=lambda: "held")
    return GrantedNodeLogDialog(None, node, "hpc")


def _scheduler_test(qtbot, **_):
    import threading

    from analyze.scheduler_test_dialog import SchedulerTestDialog
    from services.scheduler_probe import ProbeResult

    class _Waiting:
        def __init__(self):
            self.cancelled = threading.Event()

        def run(self, _emit):
            self.cancelled.wait(5)
            return ProbeResult(returncode=None, output=[])

        def cancel(self):
            self.cancelled.set()

    probe = _Waiting()
    dlg = SchedulerTestDialog(None, probe, "hpc")
    dlg.destroyed.connect(lambda *_a: probe.cancel())
    return dlg


def _background_map(qtbot, tab, **_):  # noqa: F811
    tab._bg_map_btn.click()                           # the editor is built on first use, as the button builds it
    return tab._bg_map_window


def _dataset_tools(qtbot, **_):
    from ui.dataset_tools import DatasetToolsList, Tool

    return DatasetToolsList(None, [Tool("Reveal folder", "Show it.", lambda: None),
                                   Tool("Reset analysis…", "Discard.", lambda: None, destructive=True)])


def _local_storage(qtbot, populated, home, **_):  # noqa: F811
    from ui.local_storage_view import StorageDialog

    dlg = StorageDialog(None, dataset_dir=home / "plate")
    qtbot.addWidget(dlg)
    qtbot.waitUntil(lambda: dlg._clear_btn.isEnabled(), timeout=10_000)
    return dlg


def _nanowell_popout(qtbot, qc_page, **_):  # noqa: F811
    from review.features.nanowell import tab_view

    return tab_view._popout_window(qc_page)


def _new_replicate_set(qtbot, **_):
    from tests.test_group_names_from_variables import _dialog, _dialog_ctx, _full

    return _dialog(_dialog_ctx(["A01", "A02", "A03", "A04"], _full()))[0]


def _playground_nanowell(qtbot, **_):
    from types import SimpleNamespace

    from review.features.image_browser.playground import nanowell_view as nv

    return nv._build_popup(SimpleNamespace(window=None, runtime=SimpleNamespace(
        playground=SimpleNamespace(nanowell_popup=None))))


#: ``(tracker row, how the app builds it, the fixtures it needs, the primaries it shows)``.
CASES = [
    ("G1 add remote", _remote_form, ("isolated_config",), ["Add"]),
    ("G2 key wizard", _key_wizard, (), ["Use this key"]),
    ("G3 bootstrap log", _bootstrap_log, (), []),
    ("G4 manage remotes", _manage_remotes, ("isolated_config",), ["Add…"]),
    ("G5 remote storage", _remote_storage, ("staged",), []),
    ("G6 granted node log", _granted_log, (), []),
    ("G7 scheduler test", _scheduler_test, (), []),
    ("G8 background map", _background_map, ("tab",), ["Close"]),
    ("G11 dataset tools", _dataset_tools, (), []),
    ("G12 local storage", _local_storage, ("populated", "home"), []),
    ("G13 nanowells pop-out", _nanowell_popout, ("qc_page",), ANY),
    ("G15 new replicate set", _new_replicate_set, (), ["Create"]),
    ("G16 playground nanowell window", _playground_nanowell, (), ["Copy settings"]),
]


@pytest.mark.parametrize("row, build, fixtures, primaries", CASES, ids=[c[0] for c in CASES])
def test_the_dialogs_one_primary_is_its_default(row, build, fixtures, primaries, request, qtbot, monkeypatch, tmp_path):
    dialog = build(qtbot=qtbot, monkeypatch=monkeypatch, tmp_path=tmp_path,
                   **{name: request.getfixturevalue(name) for name in fixtures})
    qtbot.addWidget(dialog)
    dialog.show()                                    # non-modal, never exec(): a modal blocks for ever offscreen
    assert isinstance(dialog, QDialog), f"{row}: the check reads nothing of a {type(dialog).__name__}"
    shown = [b.text() for b in visible_widgets(dialog)
             if isinstance(b, QPushButton) and b.property("variant") == "primary"]
    if primaries is not ANY:
        assert shown == primaries, f"{row}: the primaries shown are {shown}"
    assert dialog_primary_is_default(dialog) == [], row
    if len(shown) == 1:                              # the one primary is the default, read straight off the button
        button = next(b for b in visible_widgets(dialog)
                      if isinstance(b, QPushButton) and b.property("variant") == "primary")
        assert button.isDefault(), f"{row}: {shown[0]!r} is not the default"
