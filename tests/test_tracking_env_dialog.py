"""The *Local tracking* dialog: its real widgets, over a stand-in ``check_local_tracking`` that answers when told to.

One test runs the real check against a stand-in Python that sleeps, to see that closing the dialog ends its process.
"""

from __future__ import annotations

import os
import queue
import threading
import time
from pathlib import Path

import pytest

from tests._analyze_tab import tab  # noqa: F401
from tests.test_tracking_local_card import _Check, _pump, _ready, check  # noqa: F401

pytest.importorskip("PySide6")

import shiboken6  # noqa: E402
from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QScreen  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget  # noqa: E402

from analyze import tracking_env_dialog, tracking_local  # noqa: E402
from analyze.tracking_env_dialog import HINTS, LocalTrackingDialog  # noqa: E402
from services import tracking_env  # noqa: E402
from services.tracking_env import LocalTracking, Problem, SetupResult  # noqa: E402
from ui import theme  # noqa: E402

_NEEDS_POSIX = pytest.mark.skipif(os.name == "nt", reason="symbolic links and shell stand-ins")


def _python(tmp_path, name="my env") -> str:
    path = tmp_path / name / "python"
    path.parent.mkdir(parents=True)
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


def test_leaving_the_field_does_not_check_again(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    dialog = make()
    _answer(qtbot, check, 0, LocalTracking(path, Problem("package_missing", {"package": "torch"})))
    assert dialog.focusWidget() is dialog._path_edit
    qtbot.mouseClick(dialog._copy_btn, Qt.LeftButton)        # the focus leaves a path that could not be used
    _pump(qtbot)
    assert len(check.calls) == 1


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
        "selftest_unsaved": "Choose a Python in an environment you can write to, in step 2.",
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


# ── closing during a check keeps the path ────────────────────────────────────

def _type(qtbot, dialog, text: str) -> None:
    """Type *text* over the path field and leave it uncommitted."""
    edit = dialog._path_edit
    edit.setFocus()
    edit.selectAll()
    qtbot.keyClicks(edit, text)


def _paste(qtbot, dialog, text: str) -> None:
    edit = dialog._path_edit
    QApplication.clipboard().setText(text)
    edit.setFocus()
    edit.selectAll()
    qtbot.keyClick(edit, Qt.Key_V, Qt.ControlModifier)


@pytest.mark.parametrize("close", ["button", "esc", "window"])
def test_closing_during_the_check_keeps_the_path(qtbot, tmp_path, make, check, close):
    path = _python(tmp_path)
    dialog = make()
    _enter(qtbot, dialog, path)
    assert tracking_local.saved_python() == ""                      # not before the check answers
    if close == "button":
        qtbot.mouseClick(dialog._close_btn, Qt.LeftButton)
    elif close == "esc":
        qtbot.keyClick(dialog, Qt.Key_Escape)
    else:
        dialog.close()
    assert tracking_local.saved_python() == path
    assert dialog.changed is True


def test_a_close_that_commits_the_typed_text_keeps_it(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    dialog = make()
    _type(qtbot, dialog, path)
    assert check.calls == []
    qtbot.mouseClick(dialog._close_btn, Qt.LeftButton)
    _pump(qtbot)
    assert not dialog.isVisible()
    assert tracking_local.saved_python() == path and dialog.changed is True


def test_closing_keeps_nothing_that_is_no_file_or_was_already_answered(qtbot, tmp_path, make, check):
    good, other = _python(tmp_path), _python(tmp_path, "other")
    tracking_local.save_python(good)
    dialog = make()
    _answer(qtbot, check, 0, _ready(good))
    _enter(qtbot, dialog, str(tmp_path / "gone" / "python"))       # no check: a stat says it is missing
    dialog.close()
    assert tracking_local.saved_python() == good

    dialog = make()
    _answer(qtbot, check, 1, _ready(good))
    _enter(qtbot, dialog, other)
    _answer(qtbot, check, 2, LocalTracking(other, Problem("not_python", {"path": other})))
    dialog.close()                                                 # answered: a bad path is not saved
    assert tracking_local.saved_python() == good


def test_cancel_during_a_download_leaves_the_saved_path(qtbot, tmp_path, make, check, setup):
    dialog, _path = _weights_missing(qtbot, tmp_path, make, check)
    saved = tracking_local.saved_python()
    _press_test(qtbot, dialog, setup)
    tracking_local.save_python("")                                 # anything written now would be seen
    qtbot.mouseClick(dialog._close_btn, Qt.LeftButton)
    assert saved and tracking_local.saved_python() == ""


# ── a pasted path ────────────────────────────────────────────────────────────

def test_a_pasted_path_is_checked_after_a_moment(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    dialog = make()
    _paste(qtbot, dialog, f'"{path}"')
    qtbot.wait(300)
    assert check.calls == []
    qtbot.waitUntil(lambda: len(check.calls) == 1, timeout=1500)
    assert check.calls[0]["path"] == path and _status(dialog) == "Checking this Python…"
    edit = dialog._path_edit
    assert edit.text() == f'"{path}"' and edit.cursorPosition() == len(path) + 2
    _answer(qtbot, check, 0, _ready(path))
    assert _status(dialog) == "Local tracking is ready." and tracking_local.saved_python() == path
    assert edit.text() == f'"{path}"'


def test_the_commit_of_a_pause_leaves_the_text_and_the_cursor(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    folder = tmp_path / "env"
    (folder / "bin").mkdir(parents=True)
    (folder / "bin" / "python").write_text("")
    dialog = make()
    _paste(qtbot, dialog, str(folder))
    dialog._path_edit.setCursorPosition(3)
    qtbot.waitUntil(lambda: len(check.calls) == 1, timeout=1500)
    assert check.calls[0]["path"] == str(folder / "bin" / "python") != path
    assert (dialog._path_edit.text(), dialog._path_edit.cursorPosition()) == (str(folder), 3)


@pytest.mark.parametrize("text", ["/no/such/python", "half typed"])
def test_text_that_names_no_file_waits_for_enter(qtbot, tmp_path, make, check, text):
    dialog = make()
    _type(qtbot, dialog, text)
    qtbot.wait(900)
    assert _status(dialog) == "Press Enter to check this Python."
    assert check.calls == [] and dialog._state.path == ""
    qtbot.keyClick(dialog._path_edit, Qt.Key_Return)
    _pump(qtbot)
    assert _status(dialog).startswith("There is no file at ")


def test_emptying_the_field_takes_the_press_enter_line_away(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    dialog = make()
    _answer(qtbot, check, 0, _ready(path))
    _type(qtbot, dialog, "half typed")
    qtbot.wait(900)
    dialog._path_edit.selectAll()
    qtbot.keyClick(dialog._path_edit, Qt.Key_Delete)
    qtbot.wait(900)
    assert _status(dialog) == "Local tracking is ready."          # Enter would forget it, leaving keeps it


def test_typing_on_keeps_the_check_until_a_new_path_replaces_it(qtbot, tmp_path, make, check):
    first, second = _python(tmp_path, "a"), _python(tmp_path, "a2")
    dialog = make()
    _paste(qtbot, dialog, first)
    qtbot.waitUntil(lambda: len(check.calls) == 1, timeout=1500)
    qtbot.keyClicks(dialog._path_edit, "xx")
    qtbot.wait(900)
    assert not check.calls[0]["cancel"].is_set() and len(check.calls) == 1
    assert _status(dialog) == "Press Enter to check this Python."
    _paste(qtbot, dialog, second)
    qtbot.waitUntil(lambda: len(check.calls) == 2, timeout=1500)
    assert check.calls[0]["cancel"].is_set() and check.calls[1]["path"] == second
    assert _status(dialog) == "Checking this Python…"


def test_text_that_is_already_committed_is_not_checked_again(qtbot, tmp_path, make, check):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    dialog = make()
    _answer(qtbot, check, 0, LocalTracking(path, Problem("package_missing", {"package": "torch"})))
    _paste(qtbot, dialog, path)
    qtbot.wait(900)
    assert len(check.calls) == 1 and _status(dialog).startswith("torch is not installed")


@pytest.mark.parametrize("end", ["enter", "leave"])
def test_enter_or_leaving_after_a_paste_starts_no_second_check(qtbot, tmp_path, make, check, end):
    path = _python(tmp_path)
    dialog = make()
    _paste(qtbot, dialog, path)
    if end == "enter":                                             # before the moment is up
        qtbot.keyClick(dialog._path_edit, Qt.Key_Return)
    else:
        dialog._commands.setFocus()
    _pump(qtbot)
    qtbot.wait(900)
    assert len(check.calls) == 1
    _paste(qtbot, dialog, path)
    qtbot.wait(900)                                                # the pause first, then Enter
    qtbot.keyClick(dialog._path_edit, Qt.Key_Return)
    dialog._commands.setFocus()
    _pump(qtbot)
    assert len(check.calls) == 1


def test_enter_takes_the_pending_text_and_stops_the_pause(qtbot, make, check):
    dialog = make()
    _type(qtbot, dialog, "half typed")
    qtbot.keyClick(dialog._path_edit, Qt.Key_Return)
    _pump(qtbot)
    qtbot.wait(900)
    assert _status(dialog).startswith("There is no file at ")       # no "Press Enter" over it


@pytest.mark.parametrize("close", ["done", "esc", "button", "window"])
def test_nothing_is_committed_after_the_window_has_ended(qtbot, tmp_path, make, check, close):
    path = _python(tmp_path)
    dialog = make()
    _paste(qtbot, dialog, path)
    if close == "done":
        dialog.done(0)
    elif close == "esc":
        qtbot.keyClick(dialog, Qt.Key_Escape)
    elif close == "window":
        dialog.close()
    else:
        qtbot.mouseClick(dialog._close_btn, Qt.LeftButton)         # commits the text itself, then ends
    assert not dialog._pause_timer.isActive()
    qtbot.wait(900)
    if close == "button":
        assert len(check.calls) == 1 and check.calls[0]["cancel"].is_set()
    else:
        assert check.calls == []


def test_a_press_during_the_pause_starts_no_download_and_no_second_check(qtbot, tmp_path, make, check, setup):
    dialog, _path = _weights_missing(qtbot, tmp_path, make, check)
    other = _python(tmp_path, "other")
    _paste(qtbot, dialog, other)
    qtbot.mouseClick(dialog._test_btn, Qt.LeftButton)
    _pump(qtbot)
    qtbot.wait(900)
    assert [c["path"] for c in check.calls[1:]] == [other]
    assert not setup.calls and _status(dialog) == "Checking this Python…"


# ── what the form hears ──────────────────────────────────────────────────────

@pytest.mark.parametrize("code", sorted(tracking_env_dialog.NOT_SAVED - {"cancelled"}))
def test_a_saved_python_that_cannot_be_used_makes_the_form_look(qtbot, tmp_path, make, check, tab, code):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    tab._form_state.track_local_result = _ready(path)
    dialog = make(tab)
    values = {"path": path, "reason": "boom", "seconds": "120", "found": "3.9"}
    _answer(qtbot, check, 0, LocalTracking(path, Problem(code, values)))
    assert dialog.changed is True and tracking_local.saved_python() == path


def test_a_saved_python_that_is_gone_makes_the_form_look(qtbot, tmp_path, make, check, tab):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    tab._form_state.track_local_result = _ready(path)
    os.remove(path)
    dialog = make(tab)
    assert check.calls == [] and dialog.changed is True


def test_a_bad_path_that_is_not_the_saved_one_changes_nothing(qtbot, tmp_path, make, check, tab):
    path, other = _python(tmp_path), _python(tmp_path, "other")
    tracking_local.save_python(path)
    tab._form_state.track_local_result = _ready(path)
    dialog = make(tab)
    _answer(qtbot, check, 0, _ready(path))
    _enter(qtbot, dialog, other)
    _answer(qtbot, check, 1, LocalTracking(other, Problem("not_python", {"path": other})))
    _enter(qtbot, dialog, str(tmp_path / "gone" / "python"))
    assert dialog.changed is False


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


# ── Download and test ────────────────────────────────────────────────────────

class _Setup:
    """``download_and_test``'s stand-in: it does what the test tells it to, on the worker thread."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, path, *, on_stage, on_line, cancel, **_timeouts):
        call = {"path": path, "cancel": cancel, "do": queue.Queue(), "thread": threading.current_thread()}
        self.calls.append(call)
        while True:
            kind, value = call["do"].get(timeout=30)
            if kind == "stage":
                on_stage(value)
            elif kind == "line":
                on_line(value)
            elif kind == "raise":
                raise value
            else:
                return value

    def tell(self, kind: str, value, index: int = -1) -> None:
        self.calls[index]["do"].put((kind, value))

    def end(self, value, index: int = -1, *, kind: str = "return") -> None:
        self.tell(kind, value, index)
        self.calls[index]["thread"].join(10)
        assert not self.calls[index]["thread"].is_alive()

    def close(self) -> None:
        for call in self.calls:
            if call["thread"].is_alive():
                call["do"].put(("return", SetupResult(Problem("cancelled"))))
                call["thread"].join(10)
            assert not call["thread"].is_alive()


@pytest.fixture
def setup(monkeypatch):
    stand_in = _Setup()
    monkeypatch.setattr(tracking_env, "download_and_test", stand_in)
    yield stand_in
    stand_in.close()


def _weights_missing(qtbot, tmp_path, make, check, parent=None):
    """A dialog whose Python has the software and no models, and that path."""
    path = _python(tmp_path)
    tracking_local.save_python(path)
    dialog = make(parent)
    _answer(qtbot, check, len(check.calls) - 1, LocalTracking(path, Problem("weights_missing")))
    return dialog, path


def _press_test(qtbot, dialog, setup) -> None:
    before = len(setup.calls)
    assert dialog._test_btn.isEnabled()
    qtbot.mouseClick(dialog._test_btn, Qt.LeftButton)
    qtbot.waitUntil(lambda: len(setup.calls) == before + 1)


def _said(qtbot, dialog, text: str) -> None:
    qtbot.waitUntil(lambda: _status(dialog) == text, timeout=3000)


def _controls(dialog) -> tuple:
    """``(path on, browse on, primary on, primary's label, the other button's label, the foot's reason)``."""
    return (dialog._path_edit.isEnabled(), dialog._browse_btn.isEnabled(), dialog._test_btn.isEnabled(),
            dialog._test_btn.text(), dialog._close_btn.text(), dialog._foot.reason())


_RUNNING = (False, False, False, "Testing…", "Cancel", "")


def test_download_and_test_shows_each_stage(qtbot, tmp_path, make, check, setup):
    dialog, path = _weights_missing(qtbot, tmp_path, make, check)
    seen = [_status(dialog)]
    write = dialog._status_lbl.setText
    dialog._status_lbl.setText = lambda text: (seen.append(text) if not seen or seen[-1] != text else None,
                                               write(text))
    assert not dialog._log.isVisible()
    _press_test(qtbot, dialog, setup)
    assert [c["path"] for c in setup.calls] == [path]
    assert _controls(dialog) == _RUNNING
    assert dialog._path_edit.toolTip().endswith("Downloading the models…")
    _said(qtbot, dialog, "Downloading the models… 0:00")
    setup.tell("line", "model.pt: 40%")
    qtbot.waitUntil(dialog._log.isVisible)
    setup.tell("stage", "test")
    _said(qtbot, dialog, "Testing… 0:00")
    setup.tell("line", "self-test greedy: ok")
    setup.tell("stage", "check")
    _said(qtbot, dialog, "Checking this Python…")
    assert dialog.changed
    setup.end(SetupResult(status=_ready(path)))
    _said(qtbot, dialog, "Local tracking is ready.")
    assert seen[1:] == ["Downloading the models… 0:00", "Testing… 0:00", "Checking this Python…",
                    "Local tracking is ready."]
    assert dialog._log.toPlainText() == "model.pt: 40%\nself-test greedy: ok"
    assert _controls(dialog) == (True, True, True, "Download and test", "Close", "")
    assert len(check.calls) == 1                    # a success brings its own check
    _press_test(qtbot, dialog, setup)               # pressed again: the last log is not kept
    assert dialog._log.toPlainText() == "" and not dialog._log.isVisible()


def test_the_elapsed_time_counts_by_the_clock(qtbot, tmp_path, make, check, setup, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(tracking_env_dialog.time, "monotonic", lambda: now[0])
    dialog, _path = _weights_missing(qtbot, tmp_path, make, check)
    _press_test(qtbot, dialog, setup)
    now[0] += 75
    qtbot.waitUntil(lambda: _status(dialog) == "Downloading the models… 1:15", timeout=2500)
    setup.tell("stage", "test")
    _said(qtbot, dialog, "Testing… 0:00")           # each stage counts from its own start


@pytest.mark.parametrize("close", ["cancel", "esc", "window", "delete"])
def test_cancel_esc_and_close_all_stop_it(qtbot, tmp_path, make, check, setup, close):
    dialog, path = _weights_missing(qtbot, tmp_path, make, check)
    _press_test(qtbot, dialog, setup)
    if close == "cancel":
        qtbot.mouseClick(dialog._close_btn, Qt.LeftButton)
    elif close == "esc":
        qtbot.keyClick(dialog, Qt.Key_Escape)
    elif close == "window":
        dialog.close()
    else:
        dialog.hide()
        dialog.deleteLater()
        QApplication.sendPostedEvents(None, 52)
    assert setup.calls[0]["cancel"].is_set()
    setup.tell("line", "a late line")               # whatever it still says is dropped
    setup.end(SetupResult(status=_ready(path)))
    _pump(qtbot)
    if close != "delete":
        assert not dialog.isVisible()
        assert (dialog._log.toPlainText(), dialog._state.result.problem.code) == ("", "weights_missing")
    assert len(check.calls) == 1


def test_closing_does_not_wait_for_the_child(qtbot, tmp_path, make, check, setup):
    dialog, _path = _weights_missing(qtbot, tmp_path, make, check)
    _press_test(qtbot, dialog, setup)
    started = time.monotonic()
    dialog.done(0)
    assert time.monotonic() - started < 2.0
    assert setup.calls[0]["thread"].is_alive()


@pytest.mark.parametrize("end, kind, stage, text", [
    (SetupResult(Problem("selftest_failed", {"mode": "Optimised (ILP)", "reason": "no solver"})), "return", "test",
     "The test did not pass (Optimised (ILP): no solver). Press Download and test to try again."),
    (SetupResult(Problem("download_failed", {"reason": "no route to host"})), "return", "download",
     "The models could not be downloaded: no route to host. Check the internet connection, then try again."),
    (SetupResult(Problem("test_timeout", {"minutes": "10"})), "return", "test",
     "The test did not finish within 10 minutes. Press Download and test to try again."),
    (RuntimeError("broken pipe"), "raise", "download",
     "The models could not be downloaded: broken pipe. Check the internet connection, then try again."),
    (RuntimeError("broken pipe"), "raise", "test",
     "The test did not pass (the test itself: broken pipe). Press Download and test to try again."),
])
def test_a_failure_is_said_and_the_python_checked_again(qtbot, tmp_path, make, check, setup, end, kind, stage, text):
    dialog, path = _weights_missing(qtbot, tmp_path, make, check)
    _press_test(qtbot, dialog, setup)
    if stage == "test":
        setup.tell("stage", "test")
        _said(qtbot, dialog, "Testing… 0:00")
    setup.end(end, kind=kind)
    qtbot.waitUntil(lambda: len(check.calls) == 2)
    _said(qtbot, dialog, text)
    assert dialog._status_lbl.property("textTone") == "failure"
    assert _controls(dialog) == (True, True, False, "Download and test", "Close", "This Python is being checked")
    _answer(qtbot, check, 1, _ready(path, self_test="missing"))
    assert _status(dialog) == text                  # the failure stays said
    assert dialog._test_btn.isEnabled()
    _enter(qtbot, dialog, str(tmp_path / "gone"))   # another path: the old failure is not about it
    assert _status(dialog).startswith("There is no file at ")


def test_a_check_that_raises_after_the_test_is_only_checked_again(qtbot, tmp_path, make, check, setup):
    dialog, path = _weights_missing(qtbot, tmp_path, make, check)
    _press_test(qtbot, dialog, setup)
    setup.tell("stage", "check")
    _said(qtbot, dialog, "Checking this Python…")
    setup.end(RuntimeError("x"), kind="raise")
    qtbot.waitUntil(lambda: len(check.calls) == 2)
    _answer(qtbot, check, 1, _ready(path))
    assert _status(dialog) == "Local tracking is ready."


def test_a_failed_test_names_the_linking_and_leaves_tracking_available(qtbot, tmp_path, check, setup, monkeypatch, tab):
    """Through the form's own button: the tested versions stay available, and a success leaves the box unticked."""
    path = _python(tmp_path)
    tracking_local.save_python(path)
    tab._show_local_tracking(_ready(path, self_test="missing"))
    opened = []

    def drive(dialog):
        dialog.show()
        opened.append(dialog)
        _answer(qtbot, check, 0, _ready(path, self_test="missing"))
        _press_test(qtbot, dialog, setup)
        setup.end(SetupResult(Problem("selftest_failed", {"mode": "Greedy", "reason": "nan"})))
        qtbot.waitUntil(lambda: len(check.calls) == 2)
        assert dialog._state.result.ok and tab._form_state.track_local == "ready"     # not turned off by the failure
        _answer(qtbot, check, 1, _ready(path, self_test="missing"))
        assert _status(dialog) == "The test did not pass (Greedy: nan). Press Download and test to try again."
        dialog.done(0)
        return 0

    monkeypatch.setattr(LocalTrackingDialog, "exec", drive)
    tab.open_local_tracking_setup()
    qtbot.waitUntil(lambda: len(check.calls) == 3)       # the form looks again: a download ran
    _answer(qtbot, check, 2, _ready(path, self_test="missing"))
    assert len(opened) == 1
    assert tab._form_state.track_local == "ready"
    assert tab._track_on_cb.isEnabled() and not tab._track_on_cb.isChecked()


def test_after_a_success_the_form_offers_the_box_unticked(qtbot, tmp_path, check, setup, monkeypatch, tab):
    path = _python(tmp_path)
    tracking_local.save_python(path)
    tab._show_local_tracking(LocalTracking(path, Problem("weights_missing")))
    assert not tab._track_on_cb.isEnabled()

    def drive(dialog):
        dialog.show()
        _answer(qtbot, check, 0, LocalTracking(path, Problem("weights_missing")))
        _press_test(qtbot, dialog, setup)
        setup.end(SetupResult(status=_ready(path)))
        qtbot.waitUntil(lambda: _status(dialog) == "Local tracking is ready.")
        dialog.done(0)
        return 0

    monkeypatch.setattr(LocalTrackingDialog, "exec", drive)
    tab.open_local_tracking_setup()
    qtbot.waitUntil(lambda: len(check.calls) == 2)
    _answer(qtbot, check, 1, _ready(path))
    assert tab._track_on_cb.isEnabled() and not tab._track_on_cb.isChecked()


@pytest.mark.parametrize("problem, path, checking, running, reason", [
    (None, True, False, True, "A run is going on this computer"),
    (None, False, False, False, "Choose the Python in step 2 first"),
    (None, True, True, False, "This Python is being checked"),
    ("package_missing", True, False, False, "Run the commands in step 1 first"),
    ("import_failed", True, False, False, "Run the commands in step 1 first"),
    ("wrong_version", True, False, False, "Run the commands in step 1 first"),
    *[(code, True, False, False, "Choose another Python in step 2") for code in
      ("missing_file", "no_python_in_folder", "not_python", "could_not_start", "timeout", "check_failed",
       "wrong_arch")],
    ("weights_missing", True, False, False, ""),
    ("package_version", True, False, False, ""),
    (None, True, False, False, ""),
    # the first that holds is the one said
    ("package_missing", False, True, True, "A run is going on this computer"),
    ("package_missing", False, True, False, "Choose the Python in step 2 first"),
    ("package_missing", True, True, False, "This Python is being checked"),
])
def test_each_reason_the_button_is_off(make, problem, path, checking, running, reason):
    from analyze.domain.run_progress import RunProgress

    parent = QWidget()
    parent._running = running
    parent._run_progress = RunProgress()
    dialog = make(parent)
    state = dialog._state
    dialog._committed = state.path = "/some/python" if path else ""
    state.checking = checking
    values = {"path": "p", "reason": "r", "seconds": "1", "found": "3.8", "package": "torch", "wanted": "3.10"}
    state.result = LocalTracking("/some/python", Problem(problem, values) if problem else None)
    dialog._tick()
    assert (dialog._test_btn.isEnabled(), dialog._foot.reason()) == (not reason, reason)
    if reason:
        assert dialog._test_btn.toolTip() == reason
    parent.deleteLater()


def test_a_run_on_this_computer_holds_the_button_and_a_remote_one_does_not(qtbot, tmp_path, make, check, setup, tab):
    dialog, _path = _weights_missing(qtbot, tmp_path, make, check, tab)
    assert dialog._test_btn.isEnabled()
    tab._running = True                             # a queued run starts while the dialog is open
    qtbot.waitUntil(lambda: not dialog._test_btn.isEnabled(), timeout=2500)
    assert dialog._foot.reason() == "A run is going on this computer"
    tab._run_progress.remote = True
    qtbot.waitUntil(dialog._test_btn.isEnabled, timeout=2500)
    tab._run_progress.remote = False
    dialog._test_btn.click()                        # pressed before the clock has looked again
    assert setup.calls == [] and not dialog._test_btn.isEnabled()
    tab._running = False


# ── Layout ───────────────────────────────────────────────────────────────────

@pytest.fixture
def themed(qapp):
    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    yield
    qapp.setStyleSheet(before)


def test_the_commands_are_monospaced_and_the_box_holds_exactly_them(qtbot, themed, make):
    dialog = make()
    box = dialog._commands
    from PySide6.QtGui import QFontInfo

    assert QFontInfo(box.font()).fixedPitch() and QFontInfo(dialog._log.font()).fixedPitch()
    assert box.verticalScrollBar().maximum() == 0                    # nothing cut off
    _pump(qtbot)
    box.moveCursor(box.textCursor().MoveOperation.End)
    last = box.cursorRect(box.textCursor())
    assert 0 <= box.viewport().height() - last.bottom() <= box.fontMetrics().lineSpacing()   # and no room to spare
    wide = box.height()
    dialog.resize(360, 752)
    _pump(qtbot)
    assert box.height() > wide and box.verticalScrollBar().maximum() == 0       # wraps to more lines, all shown


def test_the_path_field_has_the_focus_when_the_window_opens(make):
    dialog = make()
    assert dialog.focusWidget() is dialog._path_edit


def test_the_end_of_a_long_log_stays_in_view(qtbot, tmp_path, themed, make, check, setup):
    dialog, _path = _weights_missing(qtbot, tmp_path, make, check)
    _press_test(qtbot, dialog, setup)
    for i in range(40):
        setup.tell("line", f"line {i}")
    qtbot.waitUntil(lambda: dialog._log.toPlainText().endswith("line 39"))
    dialog._log.verticalScrollBar().setValue(0)
    lines = dialog._log.viewport().height() / dialog._log.fontMetrics().lineSpacing()
    assert lines >= 5
    setup.end(SetupResult(Problem("selftest_failed", {"mode": "Greedy", "reason": "a long reason " * 12})))
    bar = dialog._log.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0 and bar.value() == bar.maximum(), timeout=2000)


def _overlaps(dialog) -> list:
    """Pairs of the cards' children that draw over each other."""
    from widgets.card import Card

    found = []
    for card in dialog.findChildren(Card):
        inside = [w for w in card.body().parentWidget().children() if isinstance(w, QWidget) and w.isVisible()]
        found += [(a, b) for i, a in enumerate(inside) for b in inside[i + 1:] if a.geometry().intersects(b.geometry())]
        found += [(card, w) for w in inside if w.height() < w.minimumSizeHint().height()]
    return found


def test_a_window_too_short_for_everything_scrolls_and_squeezes_nothing(qtbot, tmp_path, themed, make, check, setup,
                                                                        monkeypatch):
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _self: QRect(0, 0, 800, 452))       # a small screen
    dialog, _path = _weights_missing(qtbot, tmp_path, make, check)
    _press_test(qtbot, dialog, setup)
    setup.tell("line", "a line")
    setup.tell("stage", "test")
    _said(qtbot, dialog, "Testing… 0:00")
    _pump(qtbot)
    assert dialog.height() == 452 - 2 * theme.Spacing.xl            # no taller than the screen has room for
    assert _overlaps(dialog) == []
    bar = dialog._scroll.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(0)
    setup.tell("stage", "check")                                   # progress is brought into view
    qtbot.waitUntil(lambda: bar.value() > 0, timeout=2000)
    status = dialog._status_lbl
    top = status.mapTo(dialog._scroll.viewport(), status.rect().topLeft()).y()
    assert 0 <= top and top + status.height() <= dialog._scroll.viewport().height()
    foot = dialog._test_btn.mapTo(dialog, dialog._test_btn.rect().bottomRight())
    assert dialog.rect().contains(foot) and dialog._scroll.horizontalScrollBar().maximum() == 0


def test_the_window_grows_to_show_its_cards_when_there_is_room(qtbot, themed, make):
    dialog = make()
    dialog.resize(640, 300)
    dialog._fit()
    qtbot.waitUntil(lambda: dialog._scroll.verticalScrollBar().maximum() == 0, timeout=2000)
    assert dialog.height() <= dialog.screen().availableGeometry().height() - 2 * theme.Spacing.xl


def test_the_cards_narrow_to_a_narrow_window(qtbot, themed, make):
    dialog = make()
    dialog.resize(340, 700)
    _pump(qtbot)
    content, viewport = dialog._scroll.widget(), dialog._scroll.viewport()
    assert content.minimumSizeHint().width() <= viewport.width()       # nothing cut off at the right
    assert content.width() == viewport.width()


def _in_view(dialog, widget) -> bool:
    top = widget.mapTo(dialog._scroll.viewport(), widget.rect().topLeft()).y()
    return 0 <= top and top + widget.height() <= dialog._scroll.viewport().height()


def test_how_it_ended_is_in_view_after_a_failure(qtbot, tmp_path, themed, make, check, setup, monkeypatch):
    """A short screen: the failure's sentence is the one kept in view, and on a tall one the log's end is too."""
    screen = {"h": 752}
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _self: QRect(0, 0, 800, screen["h"]))
    for height in (752, 300):
        screen["h"] = height
        dialog, _path = _weights_missing(qtbot, tmp_path / str(height), make, check)
        _press_test(qtbot, dialog, setup)
        for i in range(20):
            setup.tell("line", f"line {i}")
        setup.end(SetupResult(Problem("selftest_failed", {"mode": "Greedy", "reason": "a long reason " * 12})))
        qtbot.wait(300)
        assert _in_view(dialog, dialog._status_lbl), height
        assert _in_view(dialog, dialog._log) == (height == 752), height
        dialog.done(0)


def test_what_is_selected_from_the_commands_is_the_three_lines_alone(qtbot, make):
    """The gap between the commands is a margin: no blank line, no added character, and no rich text that could carry
    one into the program they are pasted into."""
    dialog = make()
    box = dialog._commands
    for copy in (lambda: box.copy(), lambda: qtbot.keyClick(box, Qt.Key_C, Qt.ControlModifier)):
        QApplication.clipboard().clear()
        box.selectAll()
        copy()
        data = QApplication.clipboard().mimeData()
        assert data.text() == "\n".join(tracking_env.install_commands())
        assert data.formats() == ["text/plain"]
