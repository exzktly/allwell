"""``review.core.side_views_load.StackReader``, the one reader every side-views surface reads planes through (CLAUDE.md §7.7 #1: the
caller's sequence). Each test drives the order a surface performs — ask, ask again while the first read runs, the first lands — with
jobs held on events, so which job started, which landed and which was kept are counted, not inferred."""
from __future__ import annotations

import threading

import pytest

pytest.importorskip("PySide6")

from review.core.side_views_load import SUPERSEDED, StackReader  # noqa: E402
from review.domain import side_views as sv  # noqa: E402


_READ = object()


def _job(log, key, gate=None, result=_READ):
    def run():
        log.append(key)
        if gate is not None:
            gate.wait(5)
        return (f"planes of {key}",) if result is _READ else result
    return run


def test_a_burst_of_requests_starts_the_first_and_the_last_and_only_the_last_lands(qtbot):
    # Room for two results, so a read that was no longer wanted and kept anyway would still be there to see.
    reader, log, landed = StackReader(keep=2), [], []
    gate = threading.Event()
    assert reader.get("a", _job(log, "a", gate), lambda: landed.append("a")) == sv.READING
    for key in "bcd":
        assert reader.get(key, _job(log, key), lambda k=key: landed.append(k)) == sv.READING
    assert reader.started == 1 and reader.queued[0] == "d", "the newest replaces the waiting request; nothing else starts"
    gate.set()
    qtbot.waitUntil(lambda: landed == ["d"], timeout=5000)
    reader.wait()
    assert log == ["a", "d"] and reader.started == 2
    assert list(reader.held) == ["d"], "a read that is no longer wanted is neither shown nor kept"


def test_asking_again_for_the_read_under_way_drops_the_waiting_one(qtbot):
    reader, log, landed = StackReader(), [], []
    gate = threading.Event()
    reader.get("a", _job(log, "a", gate), lambda: landed.append("a"))
    reader.get("b", _job(log, "b"), lambda: landed.append("b"))
    reader.get("a", _job(log, "a"), lambda: landed.append("a"))       # back to the one already being read
    assert reader.queued is None
    gate.set()
    qtbot.waitUntil(lambda: landed == ["a"], timeout=5000)
    reader.wait()
    assert log == ["a"] and reader.get("a", _job(log, "a"), lambda: None) == ("planes of a",)


def test_a_superseded_job_is_not_remembered_as_a_failure_and_a_failed_one_is(qtbot):
    reader, log = StackReader(), []
    reader.get("a", _job(log, "a", result=SUPERSEDED), lambda: None)
    reader.wait()
    assert "a" not in reader.failed and reader.get("a", _job(log, "a"), lambda: None) == sv.READING, "asked again, it is read again"
    reader.wait()
    reader.get("b", _job(log, "b", result=None), lambda: None)          # the planes did not decode
    reader.wait()
    assert reader.get("b", _job(log, "b"), lambda: None) == sv.UNREADABLE and log.count("b") == 1


def test_clearing_while_a_read_runs_drops_it_and_its_waiting_request(qtbot):
    reader, log, landed = StackReader(), [], []
    gate = threading.Event()
    reader.get("a", _job(log, "a", gate), lambda: landed.append("a"))
    reader.get("b", _job(log, "b"), lambda: landed.append("b"))
    reader.clear()
    assert reader.superseded("a"), "a looping job learns at its next step that it is not wanted"
    gate.set()
    reader.wait()
    assert landed == [] and log == ["a"] and not reader.held


def test_keep_holds_that_many_results_the_least_recently_used_dropped_first(qtbot):
    reader = StackReader(keep=2)
    for key in "abc":
        reader.get(key, _job([], key), lambda: None)
        reader.wait()
        if key == "b":
            reader.get("a", _job([], "a"), lambda: None)                # "a" used again: "b" is now the oldest
    assert list(reader.held) == ["a", "c"]


def test_asking_again_after_a_clear_waits_for_the_cleared_job_which_stops(qtbot):
    """Side views unticked and ticked again during a long correction: the same key is asked for after the clear. The cleared job is
    told it is superseded (although its key is wanted again), and the new request waits for it, so two never run at once."""
    reader, log, landed = StackReader(), [], []
    live, peak, told = [0], [0], []
    started, release = threading.Event(), threading.Event()

    def looping(key):
        def run():
            live[0] += 1
            peak[0] = max(peak[0], live[0])
            log.append(key)
            started.set()
            release.wait(5)
            told.append(reader.superseded(key))
            live[0] -= 1
            return SUPERSEDED if told[-1] else (f"planes of {key}",)
        return run

    reader.get("k", looping("k"), lambda: landed.append("first"))
    assert started.wait(5)
    reader.clear()
    assert reader.get("k", looping("k"), lambda: landed.append("second")) == sv.READING
    assert reader.started == 1 and reader.queued is not None, "the second request waits behind the cleared job"
    release.set()
    qtbot.waitUntil(lambda: landed == ["second"], timeout=5000)
    reader.wait()
    assert told == [True, False], "the cleared job stops; the one started after it runs to the end"
    assert peak[0] == 1 and reader.started == 2 and list(reader.held) == ["k"]
