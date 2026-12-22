"""The *Local tracking* dialog: its real widgets, over a stand-in ``check_local_tracking`` that answers when told to.

One test runs the real check against a stand-in Python that sleeps, to see that closing the dialog ends its process.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests.test_tracking_local_card import _Check, _pump, _ready, check  # noqa: F401

pytest.importorskip("PySide6")

import shiboken6  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget  # noqa: E402

from analyze import tracking_env_dialog, tracking_local  # noqa: E402
from analyze.tracking_env_dialog import HINTS, LocalTrackingDialog  # noqa: E402
from services import tracking_env  # noqa: E402
from services.tracking_env import LocalTracking, Problem  # noqa: E402

_NEEDS_POSIX = pytest.mark.skipif(os.name == "nt", reason="symbolic links and shell stand-ins")


def _python(tmp_path, name="my env") -> str:
    path = tmp_path / name / "python"
    path.parent.mkdir()
    path.write_text("")
    return str(path)


@pytest.fixture
def make(qtbot):
    """A shown dialog over a parent of its own; every one is closed at the end."""
    built = []

    def build(parent=None):
        if parent is None:
            parent = QWidget()
            qtbot.addWidget(parent)
        dialog = LocalTrackingDialog(parent)
        built.append((dialog, parent))
        dialog.show()
        dialog.activateWindow()
        _pump(qtbot)
        return dialog

    yield build
    for dialog, _parent in built:
        if shiboken6.isValid(dialog):
            dialog.close()


def _enter(qtbot, dialog, text: str) -> None:
    """Type *text* over the path field and press Enter."""
    edit = dialog._path_edit
    edit.setFocus()
    edit.selectAll()
    if text:
        qtbot.keyClicks(edit, text)
    else:
        qtbot.keyClick(edit, Qt.Key_Delete)
    qtbot.keyClick(edit, Qt.Key_Return)
    _pump(qtbot)


def _status(dialog) -> str:
    return dialog._status_lbl.text()


def _answer(qtbot, check, index, result) -> None:
    check.answer(index, result)
    _pump(qtbot)


def test_copy_puts_the_exact_commands_on_the_clipboard(qtbot, make):
    dialog = make()
    QApplication.clipboard().setText("")
    qtbot.mouseClick(dialog._copy_btn, Qt.LeftButton)
    assert QApplication.clipboard().text() == "\n".join(tracking_env.install_commands())
    assert len(QApplication.clipboard().text().splitlines()) == 3
    assert dialog._commands.toPlainText() == "\n".join(tracking_env.install_commands())
    assert dialog._commands.isReadOnly()
    assert dialog._copy_btn.text() == "Copied"
    qtbot.wait(1000)
    qtbot.mouseClick(dialog._copy_btn, Qt.LeftButton)      # a second press starts the two seconds again
    qtbot.wait(1300)
    assert dialog._copy_btn.text() == "Copied"
    qtbot.waitUntil(lambda: dialog._copy_btn.text() == "Copy commands", timeout=1500)


@pytest.mark.parametrize("windows, terminal, placeholder, name_filter", [
    (False, "Terminal", "~/miniforge3/envs/allwell-tracking/bin/python", "All files (*)"),
    (True, "Miniforge Prompt from the Start menu", r"C:\Users\you\miniforge3\envs\allwell-tracking\python.exe",
     "Python (python.exe)"),
])
def test_the_texts_of_each_platform(make, monkeypatch, windows, terminal, placeholder, name_filter):
    monkeypatch.setattr(tracking_env_dialog, "_IS_WINDOWS", windows)
    seen = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: seen.append(a[3]) or ("", ""))
    dialog = make()
    from PySide6.QtWidgets import QLabel

    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert ("Install Miniforge (conda-forge.org/download) if you do not have it. Open " + terminal
            + ", paste these commands and press Enter. The download is large.") in texts
    for text in ("Local tracking",
                 "Linking cells needs software that cannot share All-Well's own Python, so it is installed separately, "
                 "once per computer.",
                 "1. Install the tracking software", "2. Choose its Python",
                 "The last command prints a path. Paste it here, or choose the file or the allwell-tracking folder.",
                 "Python", "3. Download the models and test",
                 "Downloads two linking models (about 140 MB) and links a small made-up example."):
        assert text in texts, text
    assert dialog.windowTitle() == "Local tracking"
    assert dialog._path_edit.placeholderText() == placeholder
    assert (dialog._browse_btn.text(), dialog._close_btn.text(), dialog._test_btn.text()) == (
        "Browse…", "Close", "Download and test")
    assert dialog._test_btn.isDefault()
    dialog._browse_btn.click()
    assert seen == [name_filter]


def test_no_path_reads_choose_the_python_and_starts_nothing(make, check):
    dialog = make()
    assert _status(dialog) == "Choose the Python in step 2."
    assert check.calls == []


def test_a_saved_python_is_checked_when_the_dialog_opens(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    dialog = make()
    assert (dialog._path_edit.text(), _status(dialog)) == (path, "Checking this Python…")
    assert [c["path"] for c in check.calls] == [path]
    _answer(qtbot, check, 0, _ready(path))
    assert _status(dialog) == "Local tracking is ready."


_WEIGHTS = LocalTracking("", Problem("weights_missing"))


@pytest.mark.parametrize("result, text, tone", [
    (_ready(""), "Local tracking is ready.", "success"),
    (_ready("", self_test="outdated"),
     "Local tracking is ready, but has not been tested. Press Download and test.", "attention"),
    (_WEIGHTS, "This Python has the tracking software. Press Download and test.", None),
    (LocalTracking("", Problem("package_version", {"package": "torch", "found": "2.5", "wanted": "2.4.1"})),
     "torch 2.5 is installed, and tracking was tested with 2.4.1. Press Download and test to find out whether it "
     "works.", "attention"),
    (LocalTracking("", Problem("package_missing", {"package": "torch"})),
     "torch is not installed in the Python chosen for local tracking. Run the commands in step 1 again, then choose "
     "the Python they print.", "failure"),
    (LocalTracking("", Problem("wrong_arch")),
     "This Python was built for Intel Macs, so tracking cannot run in it. Install the Apple Silicon version of "
     "Miniforge, then repeat step 1.", "failure"),
])
def test_the_status_line_of_each_answer(qtbot, tmp_path, make, check, result, text, tone):
    path = _python(tmp_path)
    dialog = make()
    _enter(qtbot, dialog, path)
    _answer(qtbot, check, 0, LocalTracking(**{**vars(result), "path": path}))
    assert _status(dialog) == text
    assert (dialog._status_lbl.property("textTone") or None) == tone


@_NEEDS_POSIX
def test_a_pasted_folder_is_checked_and_saved_unresolved(qtbot, tmp_path, make, check):
    env = tmp_path / "my envs" / "allwell-tracking"
    (env / "bin").mkdir(parents=True)
    (tmp_path / "real-python").write_text("")
    link = env / "bin" / "python"
    link.symlink_to(tmp_path / "real-python")
    dialog = make()
    _enter(qtbot, dialog, f'"{env}"')
    assert [c["path"] for c in check.calls] == [str(link)]
    assert dialog._path_edit.text() == str(link)
    assert tracking_local.saved_python() == ""                  # not before the check has answered
    _answer(qtbot, check, 0, _ready(str(link)))
    assert tracking_local.saved_python() == str(link)


def test_a_bad_path_does_not_replace_a_working_one(qtbot, tmp_path, make, check):
    good, other = _python(tmp_path), _python(tmp_path, "other")
    tracking_local.save_python(good)
    dialog = make()
    _answer(qtbot, check, 0, _ready(good))

    missing = str(tmp_path / "gone" / "python")
    _enter(qtbot, dialog, missing)
    assert len(check.calls) == 1                                # a stat settles it
    assert _status(dialog) == f"There is no file at {missing}. Choose another Python in step 2."
    assert tracking_local.saved_python() == good

    _enter(qtbot, dialog, other)
    _answer(qtbot, check, 1, LocalTracking(other, Problem("not_python", {"path": other})))
    assert _status(dialog) == f"{other} is not a Python program. Choose another Python in step 2."
    assert tracking_local.saved_python() == good

    empty = tmp_path / "empty folder"
    empty.mkdir()
    _enter(qtbot, dialog, str(empty))
    assert _status(dialog) == f"There is no Python in the folder {empty}. Choose another Python in step 2."
    assert tracking_local.saved_python() == good


@pytest.mark.parametrize("code", ["could_not_start", "timeout", "check_failed", "wrong_arch", "wrong_version",
                                  "cancelled", "not_python"])
def test_each_result_that_is_no_usable_python_is_not_saved(qtbot, tmp_path, make, check, code):
    path = _python(tmp_path)
    dialog = make()
    _enter(qtbot, dialog, path)
    _answer(qtbot, check, 0, LocalTracking(path, Problem(code, {"path": path, "reason": "x", "seconds": "1",
                                                                "found": "3.8"})))
    assert tracking_local.saved_python() == ""


def test_a_python_without_the_packages_is_saved(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    dialog = make()
    _enter(qtbot, dialog, path)
    _answer(qtbot, check, 0, LocalTracking(path, Problem("package_missing", {"package": "torch"})))
    assert tracking_local.saved_python() == path


def test_clearing_the_path_forgets_it(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    dialog = make()                              # its check is still running
    _enter(qtbot, dialog, "")
    assert tracking_local.saved_python() == ""
    assert _status(dialog) == "Choose the Python in step 2."
    assert check.calls[0]["cancel"].is_set()
    _answer(qtbot, check, 0, _ready(path))       # its late answer is dropped
    assert (tracking_local.saved_python(), _status(dialog)) == ("", "Choose the Python in step 2.")


def test_the_same_path_is_checked_again_only_when_it_could_not_be_used(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    dialog = make()
    _enter(qtbot, dialog, path)
    _answer(qtbot, check, 0, LocalTracking(path, Problem("package_missing", {"package": "torch"})))
    _enter(qtbot, dialog, path)                  # installed since: Enter asks again
    assert len(check.calls) == 2
    _answer(qtbot, check, 1, LocalTracking(path, Problem("weights_missing")))
    _enter(qtbot, dialog, f"'{path}'")           # the same file, quoted
    assert (len(check.calls), dialog._path_edit.text()) == (2, path)


def test_enter_in_the_path_does_not_start_the_download(qtbot, tmp_path, monkeypatch, make, check):
    pressed = []
    monkeypatch.setattr(LocalTrackingDialog, "_on_test", lambda self: pressed.append(True))
    path = _python(tmp_path)
    dialog = make()
    _enter(qtbot, dialog, path)
    _answer(qtbot, check, 0, LocalTracking(path, Problem("weights_missing")))
    assert dialog._test_btn.isEnabled() and dialog._test_btn.isDefault()
    dialog._path_edit.setFocus()
    qtbot.keyClick(dialog._path_edit, Qt.Key_Return)
    qtbot.keyClick(dialog._path_edit, Qt.Key_Enter)
    _pump(qtbot)
    assert pressed == []
    dialog.setFocus()
    qtbot.keyClick(dialog, Qt.Key_Return)        # elsewhere in the window, Enter is the primary's
    assert pressed == [True]


@_NEEDS_POSIX
def test_browse_keeps_symlinks(qtbot, tmp_path, monkeypatch, make, check):
    saved = _python(tmp_path)
    tracking_local.save_python(saved)
    chosen = _python(tmp_path, "chosen")
    asked = []

    def stand_in(parent, title, start, name_filter, *, options=None):
        asked.append((title, start, name_filter, options))
        return (chosen if len(asked) == 1 else ""), ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", stand_in)
    dialog = make()
    qtbot.mouseClick(dialog._browse_btn, Qt.LeftButton)
    assert asked == [("Choose the Python for local tracking", str(Path(saved).parent), "All files (*)",
                      QFileDialog.Option.DontResolveSymlinks)]
    assert [c["path"] for c in check.calls] == [saved, chosen]
    qtbot.mouseClick(dialog._browse_btn, Qt.LeftButton)          # cancelled: nothing changes
    assert (asked[1][1], dialog._path_edit.text(), len(check.calls)) == (str(Path(chosen).parent), chosen, 2)


def test_browse_starts_at_home_when_there_is_no_folder(qtbot, monkeypatch, make):
    asked = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: asked.append(a[2]) or ("", ""))
    dialog = make()
    qtbot.mouseClick(dialog._browse_btn, Qt.LeftButton)
    assert asked == [os.path.expanduser("~")]


def test_every_code_has_its_hint():
    again = "Run the commands in step 1 again, then choose the Python they print."
    find_out = "Press Download and test to find out whether it works."
    download = "Press Download and test."
    other = "Choose another Python in step 2."
    retry = "Press Download and test to try again."
    expected = {
        "package_missing": again, "import_failed": again, "ilp_missing": again, "ilp_failed": again,
        "wrong_version": again, "package_version": find_out, "ilp_version": find_out, "weights_missing": download,
        "model_missing": download, "volume_model_missing": download,
        "wrong_arch": "Install the Apple Silicon version of Miniforge, then repeat step 1.",
        "missing_file": other, "no_python_in_folder": other, "not_python": other, "could_not_start": other,
        "timeout": other, "check_failed": other,
        "download_failed": "Check the internet connection, then try again.",
        "selftest_failed": retry, "test_timeout": retry, "cancelled": retry,
    }
    assert HINTS == expected
    assert set(HINTS) == set(tracking_env._FACTS) - {"unset", "unsupported"}


def test_changed_says_when_the_form_should_look_again(qtbot, tmp_path, make, check, tab):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    tab._form_state.track_local_result = _ready(path)
    dialog = make(tab)
    assert dialog.changed is False
    _answer(qtbot, check, 0, _ready(path))
    assert dialog.changed is False                                  # what the form already says

    dialog = make(tab)
    _answer(qtbot, check, 1, LocalTracking(path, Problem("weights_missing")))
    assert dialog.changed is True                                   # installed or removed since

    dialog = make(tab)
    _answer(qtbot, check, 2, _ready(path))
    _enter(qtbot, dialog, "")
    assert dialog.changed is True


@pytest.mark.parametrize("close", ["done", "esc", "button", "window", "delete"])
def test_every_way_of_closing_ends_the_check(qtbot, tmp_path, make, check, close):
    tracking_local.save_python(_python(tmp_path))
    dialog = make()
    if close == "done":
        dialog.done(0)
    elif close == "esc":
        qtbot.keyClick(dialog, Qt.Key_Escape)
    elif close == "button":
        qtbot.mouseClick(dialog._close_btn, Qt.LeftButton)
    elif close == "window":
        dialog.close()
    else:
        dialog.hide()
        dialog.deleteLater()
        QApplication.sendPostedEvents(None, 52)        # DeferredDelete
    assert check.calls[0]["cancel"].is_set()


@_NEEDS_POSIX
def test_closing_the_dialog_ends_the_check_s_process(qtbot, tmp_path, make):
    from tests._track_env_stub import make_python

    folder = tmp_path / "slow env"
    tracking_local.save_python(make_python(folder, check={"sleep": 60}))
    dialog = make()
    pids = folder / "pids"
    qtbot.waitUntil(lambda: pids.exists() and len(pids.read_text().split()) == 2, timeout=10000)
    sleeping = int(pids.read_text().split()[1])
    dialog.done(0)
    end = time.monotonic() + 10
    while time.monotonic() < end:
        try:
            os.kill(sleeping, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    os.kill(sleeping, 9)
    pytest.fail("the check's process outlived the dialog")
