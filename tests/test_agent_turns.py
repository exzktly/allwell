"""Whose turn it is among an agent's jobs (``agent/turns.py``): what waits, for what, in what order, and what never begins.

The jobs are real processes that decide for themselves, as in the app. ``polite`` works until it is asked to stop."""

from __future__ import annotations

import json
import os
import re
import time

import pytest

from agent import jobs, turns
from agent.persons_files import APP_FOLDER_ENV
from agent.protocol import Refused
from services.job_lanes import REMOTE, WATCH
from services.job_queue import JobSpec
from tests._agent_job_children import own_jobs, start, until_ended  # noqa: F401 — a fixture


@pytest.fixture(autouse=True)
def quick_looks(own_jobs, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv(APP_FOLDER_ENV, str(tmp_path / "app"))


def _until(condition, limit_s=20):
    deadline = time.monotonic() + limit_s
    while not condition():
        assert time.monotonic() < deadline, turns.listed()
        time.sleep(0.05)


def _stage(job_id):
    return (jobs.status(job_id)["progress"] or {}).get("stage", "")


def _order():
    return [job["job_id"] for job in turns.listed()["jobs"]]


def test_one_job_at_a_time_and_the_next_begins_by_itself(tmp_path):
    first = start("polite", tmp_path / "a")["job_id"]
    second = start("polite", tmp_path / "b")["job_id"]
    third = start("quick", tmp_path / "c", n=1)["job_id"]
    assert [jobs.state(j) for j in (first, second, third)] == ["running", "waiting", "waiting"]
    assert _stage(second) == f"Waiting for {first} (A polite one) to end: one job at a time runs here."
    assert _order() == [first, second, third]
    jobs.stop(first)
    _until(lambda: jobs.state(second) == "running")
    assert jobs.state(third) == "waiting" and turns.listed()["ended"][0]["job_id"] == first
    jobs.stop(second)
    assert until_ended(third)["result"] == {"double": 2}


def test_one_that_waits_behind_another_that_waits_says_who_is_next(tmp_path, monkeypatch):
    first = start("polite", tmp_path / "a")["job_id"]
    second = start("polite", tmp_path / "b")["job_id"]
    third = start("polite", tmp_path / "c")["job_id"]
    # Between one job's end and the next one's own look, nothing has begun: the third may not slip in.
    (jobs.jobs_dir() / first / "result.json").write_text(json.dumps({"state": "stopped"}))
    monkeypatch.setattr(turns, "_live", lambda real=turns._live: [_not_begun(q) for q in real()])
    assert turns.waits_for(third) == f"{second} (A polite one), which is next" and turns.waits_for(second) is None


def _not_begun(queued):
    queued.began = False
    return queued


def test_a_remote_job_and_a_watch_do_not_take_this_computers_turn(tmp_path):
    here = start("polite", tmp_path / "a")["job_id"]
    away = start("polite", tmp_path / "b", how={"lane": REMOTE})["job_id"]
    watch = start("polite", None, how={"lane": WATCH, "reads": [tmp_path / "w"]})
    second_watch = start("polite", None, how={"lane": WATCH, "reads": [tmp_path / "w"]})["job_id"]
    also_away = start("polite", tmp_path / "c", how={"lane": REMOTE})["job_id"]
    assert [jobs.state(j) for j in (here, away, watch["job_id"], second_watch, also_away)] == [*["running"] * 4, "waiting"]
    assert "one job at a time runs on a remote host" in _stage(also_away)
    assert watch["folder"] == str(tmp_path / "w"), "it writes nowhere, and is about the folder it looks at"


def test_a_job_does_not_run_beside_one_that_writes_what_it_reads(tmp_path):
    writes = start("polite", tmp_path / "plate")["job_id"]
    reads = start("quick", tmp_path / "copy", how={"lane": REMOTE, "reads": [tmp_path / "plate"]}, n=1)["job_id"]
    assert _stage(reads) == f"Waiting for {writes} (A polite one) to end: both use the same folder."
    # Another in that lane, with nothing in its way, does not wait behind the one that cannot begin.
    assert until_ended(start("quick", tmp_path / "else", how={"lane": REMOTE}, n=2)["job_id"])["state"] == "done"
    jobs.stop(writes)
    assert until_ended(reads)["state"] == "done"


@pytest.mark.parametrize("kind, state, says", [
    ("failed", "failed", 'did not finish: it is "failed".*The disk is full'), ("short", "partial", 'it is "partial"'),
    ("deaf", "died", 'it is "died"')])
def test_nothing_starts_after_a_link_that_did_not_end_whole(tmp_path, kind, state, says):
    blocker = start("polite", tmp_path / "x")["job_id"]
    first = start(kind, tmp_path / "a")["job_id"]
    second = start("quick", tmp_path / "b", how={"after": [first]}, n=1)["job_id"]
    third = start("quick", tmp_path / "c", how={"after": [second]}, n=1)["job_id"]
    jobs.stop(blocker)
    if kind == "deaf":
        _until(lambda: jobs.state(first) == "running")
        os.killpg(jobs.read(jobs.jobs_dir() / first / "process.json")["pid"], 9)
    ended = [until_ended(job_id) for job_id in (first, second, third)]
    assert [e["state"] for e in ended] == [state, "failed", "failed"]
    assert re.search(f"Job {first} .*{says}", ended[1]["error"]) and f"Job {second}" in ended[2]["error"]
    assert ended[1]["result"] is None and not (jobs.jobs_dir() / second / "began.json").exists()


def test_a_job_that_ended_with_a_shortfall_is_not_followed(tmp_path):
    first = start("lacks", tmp_path / "a")["job_id"]
    second = until_ended(start("quick", tmp_path / "b", how={"after": [first]}, n=1)["job_id"])
    assert jobs.state(first) == "done" and second["state"] == "failed" and second["error"].endswith("with the folder's path, /made.")
    assert "ended short of what it was asked for" in second["error"]


def test_a_waiting_job_is_taken_out_by_stopping_it(tmp_path):
    first = start("polite", tmp_path / "a")["job_id"]
    second = start("quick", tmp_path / "b", n=1)["job_id"]
    third = start("quick", tmp_path / "c", how={"after": [second]}, n=1)["job_id"]
    got = jobs.stop(second)
    until_ended(second)
    assert jobs.status(second)["error"] == "It was stopped while it waited, and nothing was done.", got
    assert until_ended(third)["state"] == "failed" and jobs.state(first) == "running"


def test_the_order_of_what_waits_can_be_changed(tmp_path):
    first = start("polite", tmp_path / "a")["job_id"]
    b, c, d = (start("polite", tmp_path / name)["job_id"] for name in "bcd")
    assert [j["job_id"] for j in turns.move(d, b)["jobs"]] == [first, d, b, c]
    turns.move(d, None)
    assert _order() == [first, b, c, d]
    turns.move(d, c)
    assert _order() == [first, b, d, c]
    with pytest.raises(Refused, match="before itself"):
        turns.move(b, b)
    for args in ((first, None), (b, first)):
        with pytest.raises(Refused, match=f"Job {first} does not wait any more") as said:
            turns.move(*args)
        assert said.value.available == [b, d, c]
    with pytest.raises(Refused, match="There is no job 'nope'"):
        turns.move(b, "nope")
    turns.move(c, b)
    jobs.stop(first)
    _until(lambda: jobs.state(c) == "running")
    assert jobs.state(b) == jobs.state(d) == "waiting"


def test_no_job_is_moved_ahead_of_the_one_it_follows(tmp_path):
    first = start("polite", tmp_path / "a")["job_id"]
    b = start("quick", tmp_path / "b", n=1)["job_id"]
    c = start("quick", tmp_path / "c", how={"after": [b]}, n=1)["job_id"]
    d = start("quick", tmp_path / "d", how={"after": [c]}, n=1)["job_id"]
    with pytest.raises(Refused, match=f"Job {d} follows {b} .*cannot stand ahead of it"):
        turns.move(d, b)
    with pytest.raises(Refused, match=f"follows {b}, so {b} cannot stand behind it"):
        turns.move(b, None)
    assert _order() == [first, b, c, d]


def test_two_that_look_at_once_cannot_both_begin(tmp_path):
    """Each decides under one lock, and has taken its turn before the lock goes."""
    first = start("polite", tmp_path / "a")["job_id"]
    waiting = [start("polite", tmp_path / name)["job_id"] for name in "bcdef"]
    jobs.stop(first)
    _until(lambda: any(jobs.state(j) == "running" for j in waiting))
    time.sleep(1.5)
    assert [jobs.state(j) for j in waiting] == ["running", *["waiting"] * 4]


# ── the person's own queue ──────────────────────────────────────────────────

def test_the_persons_queue_is_told_as_it_is_and_never_written(tmp_path):
    assert turns.persons_queue() == {"jobs": [], "note": "The person's own Job Queue is empty."}
    path = tmp_path / "app" / "job_queue.json"
    path.parent.mkdir()
    entries = [JobSpec("1", "validate", "Validate — plate", {"dataset": "/data/plate"}, state="running"),
               JobSpec("2", "subset", "", {"source": "/data/plate", "destination": "/data/part"}, message="Waits for 1")]
    text = json.dumps({"jobs": [e.to_json() for e in entries]})
    path.write_text(text)
    got = turns.persons_queue()
    # A window that is running it says "running". Loaded as the page loads it, that reads as left by a crash.
    assert [(j["title"], j["state"], j["message"]) for j in got["jobs"]] == [
        ("Validate — plate", "running", ""), ("Subset", entries[1].state, "Waits for 1")]
    assert got["jobs"][1]["reads"] == ["/data/plate"] and got["jobs"][1]["writes"] == ["/data/part"]
    assert "only" in got["note"] or "nothing here can" in got["note"]
    assert path.read_text() == text and [p.name for p in path.parent.iterdir()] == ["job_queue.json"]


@pytest.mark.parametrize("text", ["{", '{"jobs": [{"id": 1}]}', "[]"])
def test_a_queue_that_cannot_be_read_is_not_called_empty(tmp_path, text):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "job_queue.json").write_text(text)
    assert "could not be read" in turns.persons_queue()["note"]


# ── the rule itself, for the places jobs seldom stand in ────────────────────

def _q(name, order, *, reads=(), writes=(), lane="local", began=False, leaving=False):
    return turns._Queued(name, name, [], lane, (set(reads), set(writes)), order, began, leaving)


def _waits(monkeypatch, *live):
    monkeypatch.setattr(turns, "_live", lambda: list(live))
    return turns.waits_for(live[-1].id)


def test_one_that_waits_ahead_keeps_its_folder_even_from_another_lane(monkeypatch):
    """The first cannot begin yet, and the last would otherwise change what it reads before it does."""
    first, last = _q("first", 1.0, reads=["/d"]), _q("last", 2.0, writes=["/d"], lane="remote")
    assert _waits(monkeypatch, first, last) == "first (first) to end: both use the same folder"
    assert _waits(monkeypatch, _q("behind", 3.0, reads=["/d"]), last) is None, "one behind it takes nothing from it"


def test_one_that_was_asked_to_stop_is_not_waited_for(monkeypatch):
    mine = _q("mine", 2.0)
    assert _waits(monkeypatch, _q("next", 1.0), mine) == "next (next), which is next"
    assert _waits(monkeypatch, _q("next", 1.0, leaving=True), mine) is None


def test_one_that_was_asked_to_stop_has_no_place_any_more(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "asked", lambda _id: {})
    (jobs.jobs_dir()).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(turns, "_live", lambda: [_q("going", 1.0, leaving=True), _q("stays", 2.0)])
    with pytest.raises(Refused, match="Job going does not wait any more") as said:
        turns.move("going", None)
    assert said.value.available == ["stays"]


def test_a_long_history_is_told_from_its_newest(monkeypatch):
    monkeypatch.setattr(jobs, "every", lambda: [f"job{n}" for n in range(40)])
    monkeypatch.setattr(turns, "_live", list)
    monkeypatch.setattr(turns, "_told", lambda job_id: job_id)
    assert turns.listed()["ended"] == [f"job{n}" for n in range(turns.MOST_ENDED)]
