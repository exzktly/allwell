"""What the person sets in the MCP window holds: *look only* refuses every change, and a run goes where they chose."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import allwell_agent as A
from agent import from_the_app, jobs, preferences
from agent import protocol as P
from analyze import agent_run
from services.remote_config import RemoteHost, write_remote
from tests.test_agent_worker import _ask
from util import state_dir
from util.process_identity import process_started


@pytest.fixture(autouse=True)
def app_folder(tmp_path, monkeypatch):
    """The app's own folder. A worker's is ``agent`` in it."""
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("ALLWELL_REMOTES", raising=False)
    return tmp_path / "state"


def _worker() -> A.Worker:
    return A.Worker(lambda: pytest.fail("the app was built"))


def _set(may=preferences.CHANGE, run_on=None) -> None:
    preferences.save(preferences.Preferences(may=may, run_on=run_on))


def test_look_only_refuses_a_change_and_not_a_look_and_holds_from_the_next_request_on():
    worker = _worker()
    assert "result" in _ask(worker, "save_lab_note", note="Blank is column 12.", topic="plate layout")
    _set(preferences.LOOK)
    refused = _ask(worker, "save_lab_note", note="And column 1.", topic="plate layout")["error"]
    assert refused["kind"] == P.REFUSED and "to Look only" in refused["message"]
    assert [n["note"] for n in _ask(worker, "lab_notes")["result"]["notes"]] == ["Blank is column 12."]
    _set(preferences.CHANGE)
    assert "result" in _ask(worker, "save_lab_note", note="And column 1.", topic="plate layout")


def test_a_method_nobody_classified_counts_as_a_change():
    _set(preferences.LOOK)
    with pytest.raises(P.Refused):
        preferences.refuse_a_change("a_method_of_next_year")
    assert P.CHANGES_SOMETHING < set(P.METHODS)
    for method in P.CHANGES_SOMETHING:
        with pytest.raises(P.Refused):
            preferences.refuse_a_change(method)


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"may": "anything", "run_on": null}', '{"may": "change", "run_on": 3}'])
def test_a_file_that_does_not_say_what_was_chosen_allows_no_change(text):
    preferences.path().write_text(text)
    with pytest.raises(P.Refused, match="cannot tell whether the person allows changes"):
        preferences.refuse_a_change("start_run")
    preferences.refuse_a_change("describe_dataset")
    assert preferences.run_on() is None


def test_a_run_goes_where_the_person_chose_unless_a_place_is_named():
    for name in ("first", "second"):
        write_remote(RemoteHost(name=name, ssh_alias=name))
    assert agent_run._where(None).name == "first"
    _set(run_on="second")
    assert agent_run._where(None).name == "second" and agent_run._where("first").name == "first"
    _set(run_on=preferences.HERE)
    assert agent_run._where(None) is None
    _set(run_on="gone")
    with pytest.raises(P.Refused, match="The person chose gone") as refused:
        agent_run._where(None)
    assert refused.value.available == [preferences.HERE, "first", "second"]


# ── the agent's records, from the app ───────────────────────────────────────

def test_a_stand_in_folder_is_one_threads_alone(tmp_path):
    there: list[Path] = []
    with state_dir.state_dir_is(tmp_path / "other"):
        thread = threading.Thread(target=lambda: there.append(state_dir.gui_state_dir()))
        thread.start()
        thread.join()
        assert state_dir.gui_state_dir() == tmp_path / "other"
    assert there == [tmp_path / "state"] == [state_dir.gui_state_dir()]


def record(home: Path, job_id: str, *, state: str = "done", kind: str = "run", started: str = "2026-12-26T10:00:00+00:00") -> Path:
    """A job as ``agent.jobs`` keeps one; "running" is one whose process is this test's."""
    folder = home / "jobs" / job_id
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({"kind": kind, "title": f"Work {job_id}", "writes": "/plates/p", "reads": [], "lane": "local",
                                                 "after": [], "if_it_stops": "", "created": 1.0, "started_at": started}))
    if state == "running":
        (folder / "process.json").write_text(json.dumps({"pid": os.getpid(), "started": process_started(os.getpid())}))
        (folder / "began.json").write_text("{}")
    else:
        (folder / "result.json").write_text(json.dumps({"state": state, "ended_at": started}))
    return folder


@pytest.fixture
def packaged(tmp_path, monkeypatch) -> Path:
    """The private copy of the agent's folder that Windows keeps for a packaged Claude Desktop."""
    monkeypatch.delenv("ALLWELL_STATE_DIR")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(state_dir, "is_windows", lambda: True)
    home = tmp_path / "Local/Packages/Claude_x1/LocalCache/Local/allwell/agent"
    home.mkdir(parents=True)
    (tmp_path / "Local/allwell/agent").mkdir(parents=True)
    return home


def test_jobs_and_notes_are_found_where_a_packaged_claude_has_them(tmp_path, packaged, monkeypatch):
    usual = tmp_path / "Local/allwell/agent"
    record(usual, "run-1", started="2026-12-25T10:00:00+00:00")
    running = record(packaged, "run-2", state="running")
    found = from_the_app.every_job()
    assert [(job.job_id, job.state, job.home) for job in found] == [("run-2", "running", packaged), ("run-1", "done", usual)]
    monkeypatch.setattr(jobs, "STOP_WAIT_S", 0.0)
    assert from_the_app.stop(found[0]) == "stopping" and (running / "stop").exists()

    from_the_app.save_note("other", "Kept at the usual place while there is no other.")
    assert (usual / "lab_notes.json").is_file()
    (packaged / "lab_notes.json").write_text('{"notes": []}')
    from_the_app.save_note("other", "The agent reads this one.")
    assert "The agent reads" in (packaged / "lab_notes.json").read_text() and len(from_the_app.notes()) == 1


def test_the_worker_reads_the_choice_from_the_folder_the_app_writes_it_in(tmp_path):
    """Two processes, as in use: what the app saves is what a worker then finds."""
    with preferences.in_the_agents_folder():
        _set(preferences.LOOK)
    said = subprocess.run(
        [sys.executable, "-c", "import allwell_agent as A; A.use_own_state_folder(); from agent import preferences as p; print(p.held().may)"],
        capture_output=True, text=True, encoding="utf-8", cwd=Path(__file__).resolve().parents[1])
    assert said.stdout.strip() == preferences.LOOK, said.stderr


def test_a_progress_window_opened_from_the_app_reads_the_agents_folder(tmp_path, packaged, monkeypatch):
    from agent import run_windows
    from agent.mcp_server.detach import detached_kwargs

    started, launched = [], {}

    class Popen:
        pid = 1

        def __init__(self, command, env, **kwargs) -> None:
            started.append((command, env))
            launched.update(kwargs)
    monkeypatch.setattr(run_windows.subprocess, "Popen", Popen)
    monkeypatch.setattr(run_windows, "SCREEN", True)
    monkeypatch.setattr(run_windows, "_opened", [])
    folder = record(packaged, "run-2")
    assert from_the_app.show(from_the_app.every_job()[0]) == run_windows.OPENED
    (command, env), = started
    assert str(folder) in command and env["ALLWELL_STATE_DIR"] == str(packaged)
    assert detached_kwargs().items() <= launched.items()


def test_a_stand_in_folder_that_is_not_there_yet_is_made(tmp_path):
    with preferences.in_the_agents_folder():
        _set(preferences.LOOK)
    assert (tmp_path / "state/agent/preferences.json").is_file()
