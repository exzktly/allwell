"""The MCP window (``ui/mcp_window/``): every button pressed, and what it wrote read back from the files an agent reads."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from agent import connecting, from_the_app, jobs, preferences, run_windows
from services.remote_config import RemoteHost, load_remotes, write_remote
from tests.test_agent_preferences import record
from ui.mcp_window import controller as controller_module
from ui.mcp_window.controller import McpController

SRUN = "srun -p gpu --gres=gpu:1 --time=04:00:00"


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("ALLWELL_REMOTES", raising=False)
    monkeypatch.setattr(connecting, "settings_files", lambda: [tmp_path / "claude.json"])
    monkeypatch.setattr(connecting, "desktop_is_open", lambda: False)
    monkeypatch.setattr(connecting, "make_environment", lambda env, tell, unchecked=False: Path("/env/python"))
    monkeypatch.setattr(connecting, "say_what_is_missing", lambda entry, tell: True)
    monkeypatch.setattr(connecting, "try_it", lambda python, entry: 91)
    (tmp_path / "plates").mkdir()
    (tmp_path / "state/agent").mkdir(parents=True)
    return tmp_path


@pytest.fixture
def opened(home, qtbot):
    def make() -> McpController:
        made = McpController()
        qtbot.addWidget(made.window)
        made.open()
        settled(qtbot, made)
        return made
    return make


def settled(qtbot, c: McpController) -> None:
    qtbot.waitUntil(lambda: not c._calls and not c.state.doing, timeout=10_000)


def press(c: McpController, spec_id: str) -> None:
    button = c.window.binder.widget(spec_id)
    assert button.isEnabled(), button.toolTip()
    QTest.mouseClick(button, Qt.LeftButton)


def choose(c: McpController, spec_id: str, value) -> None:
    combo = c.window.binder.widget(spec_id)
    combo.setCurrentIndex(combo.findData(value))


def reason(c: McpController, spec_id: str) -> str:
    button = c.window.binder.widget(spec_id)
    return "" if button.isEnabled() else button.toolTip()


def add(monkeypatch, c: McpController, folder: Path) -> None:
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a, **_k: str(folder))
    press(c, "mcp_add_folder")


def allowed(home) -> list[str]:
    args = json.loads((home / "claude.json").read_text())["mcpServers"]["allwell"]["args"]
    return args[args.index("--allow") + 1:]


def test_connecting_needs_a_folder_then_writes_the_entry_and_disconnecting_takes_it_out(home, opened, qtbot, monkeypatch):
    c = opened()
    assert "Add a folder first" in reason(c, "mcp_connect") and "not connected" in reason(c, "mcp_disconnect")
    add(monkeypatch, c, home / "plates")
    assert not (home / "claude.json").exists(), "choosing a folder connected"
    press(c, "mcp_connect")
    settled(qtbot, c)
    assert allowed(home) == [str(home / "plates")]
    said = c.window.log.toPlainText()
    assert c.window.log.isVisibleTo(c.window) and "91 tools are offered" in said and said.splitlines()[-1].startswith("Done: connected.")
    assert "/env/python is not there any more" in c.window.status.text()        # the stand-in environment
    assert c.window.binder.widget("mcp_connect").text() == "Connect again"
    press(c, "mcp_disconnect")
    settled(qtbot, c)
    assert json.loads((home / "claude.json").read_text())["mcpServers"] == {} and not c.state.connected


def test_folders_change_in_claudes_settings_once_connected_and_the_last_one_stays(home, opened, qtbot, monkeypatch):
    connecting.write_settings(home / "claude.json", connecting.entry_for(Path("/env/python"), "/app/python", [home / "plates"]), lambda _l: None)
    (home / "more").mkdir()
    c = opened()
    assert "Choose a folder" in reason(c, "mcp_remove_folder")
    c.window.folders.setCurrentRow(0)
    assert "At least one folder must stay" in reason(c, "mcp_remove_folder")
    add(monkeypatch, c, home / "more")
    settled(qtbot, c)
    assert allowed(home) == [str(home / "plates"), str(home / "more")]
    c.window.folders.setCurrentRow(0)
    press(c, "mcp_remove_folder")
    settled(qtbot, c)
    assert allowed(home) == [str(home / "more")] and c.window.folders.item(0).text() == str(home / "more")


def test_nothing_is_written_while_claude_is_open_unless_the_person_goes_on(home, opened, qtbot, monkeypatch):
    c = opened()
    add(monkeypatch, c, home / "plates")
    monkeypatch.setattr(connecting, "desktop_is_open", lambda: True)
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.Cancel)
    press(c, "mcp_connect")
    settled(qtbot, c)
    assert c.window.status.text().startswith("Not connected") and reason(c, "mcp_connect") == ""
    assert not (home / "claude.json").exists() and "Nothing was changed" in c.window.log.toPlainText()
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.Ok)
    press(c, "mcp_connect")
    settled(qtbot, c)
    assert allowed(home) == [str(home / "plates")]


def test_a_connection_that_fails_says_why_and_the_buttons_come_back(home, opened, qtbot, monkeypatch):
    c = opened()
    add(monkeypatch, c, home / "plates")

    def fails(*_a, **_k):
        raise connecting.CannotConnect("the download was refused")
    monkeypatch.setattr(connecting, "make_environment", fails)
    press(c, "mcp_connect")
    settled(qtbot, c)
    assert "the download was refused" in c.window.status.text() and reason(c, "mcp_connect") == ""


def test_the_check_shows_its_lines_and_changes_nothing(home, opened, qtbot, monkeypatch):
    c = opened()
    monkeypatch.setattr(connecting, "check", lambda tell: (tell("the first line"), False)[1])
    press(c, "mcp_check")
    settled(qtbot, c)
    lines = c.window.log.toPlainText().splitlines()
    assert len(lines) == 2 and reason(c, "mcp_check") == "" and c.window.status.text().startswith("Not connected")
    assert lines[0] == "the first line" and "does not start" in lines[1] and not (home / "claude.json").exists()


def test_the_packaged_app_names_the_extension_instead(home, opened, monkeypatch):
    monkeypatch.setattr(controller_module.sys, "frozen", True, raising=False)
    c = opened()
    assert ".mcpb" in c.window.status.text() and ".mcpb" in reason(c, "mcp_connect")


def held() -> preferences.Preferences:
    with preferences.in_the_agents_folder():
        return preferences.held()


def test_what_it_may_do_and_where_runs_go_are_saved_where_the_agent_reads_them(home, opened):
    write_remote(RemoteHost(name="lab", ssh_alias="lab"))
    write_remote(RemoteHost(name="cluster", ssh_alias="c", compute_launcher=SRUN))
    c = opened()
    combo = c.window.binder.widget("mcp_run_on")
    assert combo.currentText() == "The first saved connection (lab)" and not c.window.binder.widget("mcp_keep_node").isVisibleTo(c.window)
    choose(c, "mcp_may", preferences.LOOK)
    assert held() == preferences.Preferences(may="look", run_on=None)
    choose(c, "mcp_run_on", "cluster")
    assert held() == preferences.Preferences(may="look", run_on="cluster")
    keep = c.window.binder.widget("mcp_keep_node")
    assert keep.isVisibleTo(c.window) and keep.isChecked()
    keep.click()
    kept = load_remotes()
    assert not kept["cluster"].keep_node and kept["cluster"].compute_launcher == SRUN and kept["lab"].keep_node
    choose(c, "mcp_run_on", preferences.HERE)
    assert held().run_on == preferences.HERE
    choose(c, "mcp_run_on", "")
    assert held().run_on is None


def test_a_connection_that_is_gone_is_still_shown_as_the_choice(home, opened):
    with preferences.in_the_agents_folder():
        preferences.save(preferences.Preferences(run_on="old"))
    assert opened().window.binder.widget("mcp_run_on").currentText() == "old (not saved any more)"


def test_preferences_that_cannot_be_read_are_said_and_a_new_choice_mends_them(home, opened):
    path = home / "state/agent" / preferences.NAME
    path.write_text("{")
    c = opened()
    assert "Claude can only look" in c.window.may_problem.text() and c.window.binder.widget("mcp_may").currentIndex() == -1
    choose(c, "mcp_run_on", preferences.HERE)
    assert path.read_text() == "{", "choosing a place decided what an agent may do"
    choose(c, "mcp_may", preferences.CHANGE)
    assert held().may == preferences.CHANGE and not c.window.may_problem.isVisibleTo(c.window)


def test_a_running_job_is_stopped_once_the_person_says_yes_and_a_finished_one_cannot_be(home, opened, qtbot, monkeypatch):
    agent = home / "state/agent"
    running = record(agent, "run-2", state="running")
    record(agent, "tidy-1", kind="tidy", started="2026-12-25T10:00:00+00:00")
    monkeypatch.setattr(jobs, "STOP_WAIT_S", 0.0)
    shown = []
    monkeypatch.setattr(run_windows, "open_for", lambda job_id: shown.append(job_id) or "opened on the person's screen")
    c = opened()
    assert [c.window.jobs.item(i).text() for i in range(2)] == ["Work run-2 — running", "Work tidy-1 — done"]
    assert "Choose a job" in reason(c, "mcp_stop_job") and "Choose a job" in reason(c, "mcp_show_job")
    c.window.jobs.setCurrentRow(1)
    assert "not running" in reason(c, "mcp_stop_job") and "Only an analysis" in reason(c, "mcp_show_job")
    c.window.jobs.setCurrentRow(0)
    here = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc).astimezone()
    assert c.window.job_details.text() == f"Started {here:%Y-%m-%d %H:%M}\n/plates/p"
    press(c, "mcp_show_job")
    settled(qtbot, c)
    assert shown == ["run-2"] and "opened on" in c.window.job_details.text()
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.Cancel)
    press(c, "mcp_stop_job")
    assert not (running / "stop").exists()
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.Yes)
    press(c, "mcp_stop_job")
    qtbot.waitUntil(lambda: c.window.jobs.item(0).text() == "Work run-2 — stopping", timeout=10_000)
    assert (running / "stop").exists() and c.window.jobs.currentRow() == 0


def test_the_jobs_are_read_again_while_the_window_is_open_and_not_after(home, opened, qtbot):
    c = opened()
    assert c._timer.isActive() and c.window.jobs.item(0).text() == "No jobs yet"
    c.window.jobs.setCurrentRow(0)
    assert c.state.job is None
    record(home / "state/agent", "run-9")
    c._timer.timeout.emit()
    settled(qtbot, c)
    assert c.window.jobs.item(0).text() == "Work run-9 — done"
    press(c, "mcp_close")
    assert not c.window.isVisible() and not c._timer.isActive()


def notes(home) -> list[tuple[str, str]]:
    return [(n["topic"], n["note"]) for n in json.loads((home / "state/agent/lab_notes.json").read_text())["notes"]]


def test_notes_are_added_changed_and_deleted_for_the_agent(home, opened, qtbot):
    c = opened()
    assert "Write the note first" in reason(c, "mcp_save_note") and "Choose a note" in reason(c, "mcp_delete_note")
    field = c.window.binder.widget("mcp_note_text")
    choose(c, "mcp_note_topic", "channels")
    QTest.keyClicks(field, "GFP is the reporter")
    press(c, "mcp_save_note")
    QTest.keyClicks(field, "Blank is column 12")
    press(c, "mcp_save_note")
    assert notes(home) == [("channels", "GFP is the reporter"), ("channels", "Blank is column 12")] and field.text() == ""
    assert c.window.note_status.text() == "Saved."
    c.window.notes.setCurrentRow(1)
    assert field.text() == "Blank is column 12" and c.window.binder.widget("mcp_save_note").text() == "Save changes"
    choose(c, "mcp_note_topic", "plate layout")
    press(c, "mcp_save_note")
    assert notes(home)[1] == ("plate layout", "Blank is column 12")
    c.window.notes.setCurrentRow(0)
    press(c, "mcp_delete_note")
    assert notes(home) == [("plate layout", "Blank is column 12")] and c.window.note_status.text() == "Deleted."
    c.window.notes.setCurrentRow(0)
    press(c, "mcp_new_note")
    assert field.text() == "" and c.window.notes.currentRow() == -1 and c.window.binder.widget("mcp_save_note").text() == "Add note"
    QTest.keyClicks(field, "blank is column 12")
    press(c, "mcp_save_note")
    assert "says that already" in c.window.note_status.text() and field.text() == "blank is column 12" and len(notes(home)) == 1


def test_a_notes_file_that_cannot_be_read_is_said_and_left_alone(home, opened):
    path = home / "state/agent/lab_notes.json"
    path.write_text("{")
    c = opened()
    assert "could not be read" in c.window.note_status.text() and "could not be read" in reason(c, "mcp_new_note")
    assert path.read_text() == "{"


def test_an_answer_for_a_window_that_is_gone_is_dropped(home, qtbot):
    import shiboken6

    c = McpController()
    told = []
    c._off_thread("late", lambda: 1, told.append, told.append)
    held = len(c._calls)
    shiboken6.delete(c.window)
    qtbot.waitUntil(lambda: "late" not in c._calls, timeout=5_000)
    c._off_thread("later", lambda: 1, told.append, told.append)
    assert held == 1 and told == [] and not c._calls


def test_the_apps_python_is_the_one_that_can_be_read_from(tmp_path, monkeypatch):
    monkeypatch.setattr(controller_module.sys, "executable", str(tmp_path / "pythonw.exe"))
    assert controller_module.the_apps_python() == str(tmp_path / "pythonw.exe")
    (tmp_path / "python.exe").touch()
    assert controller_module.the_apps_python() == str(tmp_path / "python.exe")


def test_the_private_folders_are_not_looked_for_when_the_folder_is_named(home):
    assert from_the_app.homes() == [home / "state/agent"]


class Gate:
    """Work that stands still until the test lets it go."""

    def __init__(self, answer=None) -> None:
        self.answer, self.entered, self.leave = answer, threading.Event(), threading.Event()

    def __call__(self, *_a, **_k):
        self.entered.set()
        assert self.leave.wait(10)
        return self.answer


def test_before_anything_was_read_the_window_says_what_it_has(home, qtbot):
    c = McpController()
    qtbot.addWidget(c.window)
    assert c.window.status.text().startswith("Not connected") and c.window.folders.item(0).text() == "No folder yet"
    assert c.window.jobs.item(0).text() == "No jobs yet"


@pytest.mark.parametrize("button, says", [("mcp_connect", "Connecting"), ("mcp_check", "Checking")])
def test_while_claudes_connection_is_worked_on_nothing_else_can_touch_it(home, opened, qtbot, monkeypatch, button, says):
    c = opened()
    add(monkeypatch, c, home / "plates")
    c.window.append_log("from the time before")
    gate = Gate(True)
    monkeypatch.setattr(connecting, "check" if says == "Checking" else "make_environment", gate)
    press(c, button)
    assert c.window.status.text() == f"{says}…" and c.window.log.toPlainText() == "" and not c.window.log.isVisibleTo(c.window)
    for other in ("mcp_connect", "mcp_check", "mcp_disconnect", "mcp_add_folder", "mcp_remove_folder"):
        assert reason(c, other).endswith(f"{says}: wait until that is done."), other
    qtbot.waitUntil(gate.entered.is_set, timeout=10_000)
    gate.leave.set()
    settled(qtbot, c)
    assert reason(c, button) == ""


def test_disconnecting_starts_its_lines_afresh(home, opened, qtbot):
    connecting.write_settings(home / "claude.json", connecting.entry_for(Path("/env/python"), "/app/python", [home / "plates"]), lambda _l: None)
    c = opened()
    c.window.append_log("from the time before")
    press(c, "mcp_disconnect")
    settled(qtbot, c)
    assert "from the time before" not in c.window.log.toPlainText() and "Done: disconnected" in c.window.log.toPlainText()


def test_a_chosen_folder_that_is_gone_from_claudes_settings_is_no_longer_chosen(home, opened, qtbot):
    (home / "more").mkdir()

    def connected_with(*folders):
        connecting.write_settings(home / "claude.json", connecting.entry_for(Path("/env/python"), "/app/python", list(folders)), lambda _l: None)
    connected_with(home / "plates", home / "more")
    c = opened()
    c.window.folders.setCurrentRow(1)
    assert c.state.folder == str(home / "more")
    connected_with(home / "plates")
    c.read_connection()
    settled(qtbot, c)
    assert c.state.folder == "" and "Choose a folder" in reason(c, "mcp_remove_folder")


def test_what_cannot_be_read_is_said(home, opened, qtbot, monkeypatch):
    def fails(*_a):
        raise OSError("the disk is gone")
    monkeypatch.setattr(connecting, "standing", fails)
    monkeypatch.setattr(from_the_app, "every_job", fails)
    monkeypatch.setattr(controller_module, "load_remotes", fails)
    c = opened()
    assert "settings could not be read: " in c.window.status.text() and "the disk is gone" in c.window.status.text()
    assert "The jobs could not be read: " in c.window.job_details.text()
    assert "connections could not be read: the disk is gone" in c.window.may_problem.text()
    assert c.window.binder.widget("mcp_run_on").currentText() == "This computer (no connection is saved)"


def test_a_choice_that_cannot_be_saved_is_said_and_taken_back(home, opened, monkeypatch):
    c = opened()
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **_k: said.append(a[2]))

    def fails(_chosen):
        raise OSError("read-only disk")
    monkeypatch.setattr(preferences, "save", fails)
    choose(c, "mcp_may", preferences.LOOK)
    assert said == ["The choice could not be saved: read-only disk"]
    assert c.window.binder.widget("mcp_may").currentData() == preferences.CHANGE


def test_a_connection_that_keeps_no_node_is_shown_so(home, opened):
    write_remote(RemoteHost(name="cluster", ssh_alias="c", compute_launcher=SRUN, keep_node=False))
    keep = opened().window.binder.widget("mcp_keep_node")
    assert keep.isVisibleTo(keep.window()) and not keep.isChecked()


@pytest.mark.parametrize("fails", [False, True])
def test_a_job_is_asked_to_stop_once_and_a_failure_is_said(home, opened, qtbot, monkeypatch, fails):
    record(home / "state/agent", "run-2", state="running")
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.Yes)
    gate = Gate()

    def stop(_job):
        gate()
        if fails:
            raise OSError("no such folder")
    monkeypatch.setattr(from_the_app, "stop", stop)
    c = opened()
    c.window.jobs.setCurrentRow(0)
    press(c, "mcp_stop_job")
    assert reason(c, "mcp_stop_job") == "A job is being asked to stop."
    reads = []
    monkeypatch.setattr(from_the_app, "every_job", lambda: reads.append(1) or [])
    gate.leave.set()
    settled(qtbot, c)
    if fails:
        assert "It could not be stopped: " in c.window.job_details.text() and "no such folder" in c.window.job_details.text()
        assert reason(c, "mcp_stop_job") == "" and reads == []
    else:
        assert reads == [1] and "Choose a job" in reason(c, "mcp_stop_job")


def test_a_chosen_note_the_agent_has_deleted_meanwhile_leaves_the_fields_for_a_new_one(home, opened):
    from_the_app.save_note("channels", "GFP is the reporter")
    c = opened()
    c.window.notes.setCurrentRow(0)
    (home / "state/agent/lab_notes.json").write_text('{"notes": []}')
    c.read_notes()
    assert c.window.binder.widget("mcp_note_text").text() == "" and c.window.binder.widget("mcp_save_note").text() == "Add note"


def test_the_window_reads_down_with_every_part_in_it(home, opened):
    from PySide6.QtWidgets import QLabel, QScrollArea

    c = opened()
    w = c.window
    assert w.windowTitle() == "MCP" and w.log.isReadOnly()
    area = w.findChild(QScrollArea)
    for part in (w.log, w.folders, w.jobs, w.notes, w.status, w.may_problem, w.job_details, w.note_status,
                 *(w.binder.widget(spec) for spec in ("mcp_may", "mcp_run_on", "mcp_note_topic", "mcp_note_text"))):
        assert area.isAncestorOf(part)
    assert not any(line.isVisibleTo(w) for line in (w.log, w.may_problem, w.job_details, w.note_status)), "an empty line takes room"
    said = "\n".join(label.text() for label in w.findChildren(QLabel) if label.isVisibleTo(w))
    for words in ("Claude can read everything in these folders", "newest first", "It asks whether a note"):
        assert words in said
    tops = [part.mapTo(w, part.rect().topLeft()).y() for part in (w.status, w.folders, w.binder.widget("mcp_may"), w.jobs, w.notes)]
    assert tops == sorted(set(tops))
    assert area.widget().width() <= area.viewport().width(), "the window scrolls sideways"
    w.say(w.job_details, "<b>/plates/a&b</b>")
    assert w.job_details.isVisibleTo(w) and w.job_details.textFormat() == Qt.PlainText


def test_a_list_grows_with_its_rows_up_to_a_few_and_then_scrolls(opened):
    w = opened().window
    heights = []
    for count in (0, 1, 3, 40, 80):
        w.fill(w.jobs, [f"job {i}" for i in range(count)], -1, "No jobs yet")
        heights.append(w.jobs.height())
    assert heights[0] == heights[1] < heights[2] < heights[3] == heights[4]
    assert w.jobs.item(3).toolTip() == "job 3"


@pytest.mark.parametrize("copies", [True, False])
def test_the_note_about_certificates_is_beside_connect_and_its_command_can_be_copied(home, opened, monkeypatch, copies):
    from PySide6.QtWidgets import QApplication

    c = opened()
    add(monkeypatch, c, home / "plates")
    connect, about, check = (c.window.binder.widget(f"mcp_{name}") for name in ("connect", "certificate", "check"))
    left = [w.mapTo(c.window, w.rect().topLeft()).x() for w in (connect, about, check)]
    assert left == sorted(left) and about.isVisibleTo(c.window) and "certificate" in about.accessibleName()
    shown = []

    def shows(box):
        shown.append(box.informativeText())
        next(b for b in box.buttons() if (b.text() == "Copy command") is copies).click()
    monkeypatch.setattr(QMessageBox, "exec", shows)
    QApplication.clipboard().setText("before")
    press(c, "mcp_certificate")
    (text,) = shown
    command = connecting.unchecked_command([str(home / "plates")])
    assert "only on a network you trust" in text and "IT department" in text and text.endswith("\n\n" + command)
    assert QApplication.clipboard().text() == (command if copies else "before")
