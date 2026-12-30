"""One well is tracked at a time, whole or not at all (tracker row D3).

``pipeline.tracking_launch.track_finished_well`` takes ``pipeline.file_lock.exclusive_file_lock`` on
``<output>/.aw_tracking.lock`` around the step, releases the worker's GPU cache first, and when the run is asked to
suspend while it waits or while the step runs it stops the step, removes that well's tracking files and returns
``"suspended"``, which the caller answers by not sealing the well.

POSIX only: the lock is ``flock``. The step is a small script that records when it starts and ends.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fcntl")

import pipeline.suspend as suspend  # noqa: E402
import pipeline.tracking_launch as tl  # noqa: E402
import process_microscopy as pm  # noqa: E402
from pipeline.file_lock import exclusive_file_lock  # noqa: E402
from tests._pipeline_plate import _plate, run_main, stubbed_segmenter  # noqa: E402,F401 — a fixture, used by name

_STEP = '''#!@PY@
import json, os, sys, time
from pathlib import Path

cfg = json.loads(Path("@CFG@").read_text())
args = sys.argv[1:]
well = args[args.index("--well") + 1]
tracks = Path(args[args.index("--tracks_dir") + 1])
tracks.mkdir(parents=True, exist_ok=True)


def mark(kind):
    with open(cfg["marks"], "a") as f:
        f.write(f"{kind} {os.getpid()} {well} {time.monotonic()}\\n")
        f.flush()
        os.fsync(f.fileno())


mark("start")
if cfg.get("stage"):       # what a step killed part way leaves: a finished file and a staging file with its pid
    (tracks / f"{well}_links.csv.gz").write_text("whole")
    (tracks / f"__aw_tmp_{well}_tracks.csv.gz.pid{os.getpid()}").write_text("half")
time.sleep(cfg.get("sleep", 0.5))
(tracks / f"{well}_record.json").write_text("{}")
mark("end")
'''


def make_step(tmp_path: Path, **config) -> tuple[Path, Path]:
    marks = tmp_path / "marks.txt"
    (tmp_path / "step_config.json").write_text(json.dumps({"marks": str(marks), **config}))
    step = tmp_path / "step"
    step.write_text(_STEP.replace("@PY@", sys.executable).replace("@CFG@", str(tmp_path / "step_config.json")))
    step.chmod(0o755)
    return step, marks


def options(python) -> dict:
    return {"mode": "greedy", "model": "general_2d", "drift": True, "division_filter": True, "interval_min": None, "python": str(python),
            "nuclear_token": "DAPI", "schema": "experiment:channel:well:fov:timepoint", "sep": "_"}


def launch(tmp_path: Path, python, well: str = "A1", log=None) -> str:
    return tl.track_finished_well(
        well=well, in_zip=tmp_path / "in" / f"{well}.zip", out_zip=tmp_path / "out" / f"{well}_out.zip",
        output_dir=tmp_path / "out", options=options(python), log=log or logging.getLogger("test.lock"))


@pytest.fixture(autouse=True)
def _a_node_local_folder_of_its_own(tmp_path, monkeypatch):
    """The tracking lock lives on the node's own disk, shared by every process; one test's turn is not another's."""
    monkeypatch.setattr(tl, "_node_local_folder", lambda: tmp_path / "node-local")
    (tmp_path / "node-local").mkdir()


@pytest.fixture(autouse=True)
def _a_fresh_suspend_flag(monkeypatch):
    """``is_suspended`` latches into this event; a test that asks for a suspend must not leave it set for the next."""
    monkeypatch.setattr(suspend, "_SUSPENDED", threading.Event())
    monkeypatch.delenv(suspend.REQUEST_FILE_ENV, raising=False)


def _worker(tmp_path: str, well: str, barrier, results) -> None:
    barrier.wait(timeout=60)
    results.put((well, launch(Path(tmp_path), Path(tmp_path) / "step", well)))


# (1) ---------------------------------------------------------------------------------------------------------------


def test_two_processes_never_run_the_step_at_the_same_time(tmp_path):
    """Two real pool-worker-like processes: a thread test proves nothing about ``flock``."""
    import multiprocessing

    ctx = multiprocessing.get_context("spawn")
    _step, marks = make_step(tmp_path, sleep=1.0)
    (tmp_path / "out").mkdir()
    barrier, results = ctx.Barrier(2), ctx.Queue()
    procs = [ctx.Process(target=_worker, args=(str(tmp_path), well, barrier, results)) for well in ("A1", "B2")]
    for p in procs:
        p.start()
    got = sorted(results.get(timeout=120) for _ in procs)
    for p in procs:
        p.join(timeout=60)
    assert got == [("A1", "tracked"), ("B2", "tracked")]
    kinds = [line.split()[0] for line in marks.read_text().splitlines()]
    assert kinds == ["start", "end", "start", "end"], f"the steps overlapped: {kinds}"
    pids = [line.split()[1] for line in marks.read_text().splitlines()]
    assert pids[0] == pids[1] and pids[2] == pids[3] and pids[0] != pids[2]


# (2) ---------------------------------------------------------------------------------------------------------------


def _wait_for(path: Path, seconds: float = 30.0) -> None:
    deadline = time.monotonic() + seconds
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.05)


def test_a_suspend_stops_the_step_and_leaves_none_of_the_well_s_files(tmp_path, monkeypatch):
    _step, marks = make_step(tmp_path, sleep=30, stage=True)
    request = tmp_path / "suspend-request"
    monkeypatch.setenv(suspend.REQUEST_FILE_ENV, str(request))       # the route a remote host's Suspend takes
    timer = threading.Timer(0.1, lambda: (_wait_for(marks), request.write_text("")))
    timer.start()
    started = time.monotonic()
    try:
        assert launch(tmp_path, tmp_path / "step") == "suspended"
    finally:
        timer.cancel()
    assert time.monotonic() - started < 15, "the step was not stopped promptly"
    pid = int(marks.read_text().split()[1])
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)                                              # the stub's process is gone
    tracks = tmp_path / "out" / "tracks"
    assert sorted(p.name for p in tracks.iterdir()) == [], "a file of the suspended well was left"


def test_a_suspend_through_main_leaves_the_well_unsealed_and_unrecorded(tmp_path, monkeypatch, stubbed_segmenter,
                                                                         caplog):
    plate = _plate(tmp_path)
    _step, marks = make_step(tmp_path, sleep=30, stage=True)
    sealed: list[str] = []
    recorded: list[str] = []
    returned: list[tuple] = []
    real_task = pm.process_well_zip_task
    monkeypatch.setattr(pm, "seal_well_complete", lambda out, well, **kw: sealed.append(well))
    monkeypatch.setattr(pm, "record_well_settings", lambda out, well, *a, **kw: recorded.append(well))
    monkeypatch.setattr(pm, "process_well_zip_task",
                        lambda *a, **kw: returned.append(real_task(*a, **kw)) or returned[-1])
    with caplog.at_level(logging.INFO):
        run_main(monkeypatch, plate, suspended_when=marks.exists,
                 extra=("--track", "greedy", "--track_python", str(tmp_path / "step")))
    assert sealed == [] and recorded == [], "a well whose tracking was cut off was sealed or had its settings recorded"
    assert len(returned) == 1 and returned[0][0], "the well's records were not returned to the caller"
    texts = [r.getMessage() for r in caplog.records]
    assert not any(t.startswith("Well C01") and t.endswith("done.") for t in texts)
    assert "Well C01: tracking stopped by a suspend; the well will be tracked again on resume from its saved segmentation." in texts
    assert sorted(p.name for p in (plate / "out" / "tracks").iterdir()) == []


def test_a_resume_after_a_suspend_in_tracking_tracks_the_well_without_segmenting_it_again(
        tmp_path, monkeypatch, stubbed_segmenter):
    """Decision (user, review round): a well a suspend cut off in its tracking keeps its per-field checkpoints, so
    the resume re-tracks it and does not segment its fields again. Through ``main`` twice, as a remote resume runs."""
    from pipeline.run_report import complete_seal_path

    plate = _plate(tmp_path)
    _step, marks = make_step(tmp_path, sleep=30)
    first: list[str] = []
    run_main(monkeypatch, plate, suspended_when=marks.exists, groups_run=first,
             extra=("--track", "greedy", "--track_python", str(tmp_path / "step")))
    assert len(first) == 3, "the first run did not segment the well's three fields"
    assert not complete_seal_path(plate / "out", "C01").is_file()
    marks.unlink()
    make_step(tmp_path, sleep=0.1)                       # the resume's step finishes
    second: list[str] = []
    assert run_main(monkeypatch, plate, groups_run=second,
                    extra=("--track", "greedy", "--track_python", str(tmp_path / "step"))) == 0
    assert second == [], f"the resume segmented fields again: {second}"
    assert [line.split()[0] for line in marks.read_text().splitlines()] == ["start", "end"], "tracking did not run"
    assert (plate / "out" / "tracks" / "C01_record.json").is_file()
    assert complete_seal_path(plate / "out", "C01").is_file()


# (3) ---------------------------------------------------------------------------------------------------------------


def test_another_well_s_files_survive_a_suspended_well(tmp_path, monkeypatch):
    tracks = tmp_path / "out" / "tracks"
    tracks.mkdir(parents=True)
    others = ["A10_links.csv.gz", "A10_record.json", "__aw_tmp_A10_links.csv.gz.pid1"]
    for name in others:
        (tracks / name).write_text("x")
    _step, marks = make_step(tmp_path, sleep=30, stage=True)
    request = tmp_path / "suspend-request"
    monkeypatch.setenv(suspend.REQUEST_FILE_ENV, str(request))
    timer = threading.Timer(0.1, lambda: (_wait_for(marks), request.write_text("")))
    timer.start()
    try:
        assert launch(tmp_path, tmp_path / "step", "A1") == "suspended"
    finally:
        timer.cancel()
    assert sorted(p.name for p in tracks.iterdir()) == sorted(others)


# (4) ---------------------------------------------------------------------------------------------------------------


# A run suspended while it waits for its turn -------------------------------------------------------------------------


def test_a_run_suspended_while_waiting_for_its_turn_starts_nothing(tmp_path, monkeypatch):
    import subprocess

    def refuse(*a, **k):
        raise AssertionError("the step was started by a worker that never had its turn")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    step, _marks = make_step(tmp_path)
    (tmp_path / "out").mkdir()
    request = tmp_path / "suspend-request"
    monkeypatch.setenv(suspend.REQUEST_FILE_ENV, str(request))
    threading.Timer(1.0, request.write_text, args=("",)).start()
    with exclusive_file_lock(tl.tracking_lock_path(tmp_path / "out")) as other:    # another worker's turn
        assert other.held
        assert launch(tmp_path, step) == "suspended"
    assert not (tmp_path / "out" / "tracks").exists() or not list((tmp_path / "out" / "tracks").iterdir())


def test_the_lock_reports_whether_it_was_taken(tmp_path):
    path = tmp_path / "x.lock"
    with exclusive_file_lock(path) as first:
        assert first.held
        with exclusive_file_lock(path, give_up=lambda: True) as second:
            assert not second.held
        calls: list[int] = []

        def give_up():
            calls.append(1)
            return len(calls) > 3
        with exclusive_file_lock(path, give_up=give_up, poll_s=0.01) as third:
            assert not third.held and len(calls) == 4, "it did not keep trying until told to stop"
    with exclusive_file_lock(path, give_up=lambda: False, poll_s=0.01) as free:
        assert free.held


def test_a_local_resume_after_a_suspend_in_tracking_reads_its_saved_fields(tmp_path, monkeypatch, stubbed_segmenter):
    """The same on this computer, where no suspend request file is published: a tracked run cannot be incremental, so
    its resume goes well by well and reads the fields the suspended run saved."""
    plate = _plate(tmp_path)
    _step, marks = make_step(tmp_path, sleep=30)
    first: list[str] = []
    run_main(monkeypatch, plate, remote=False, suspended_when=marks.exists, groups_run=first,
             extra=("--track", "greedy", "--track_python", str(tmp_path / "step")))
    assert len(first) == 3
    marks.unlink()
    make_step(tmp_path, sleep=0.1)
    second: list[str] = []
    assert run_main(monkeypatch, plate, remote=False, groups_run=second,
                    extra=("--track", "greedy", "--track_python", str(tmp_path / "step"))) == 0
    assert second == [], f"the resume segmented fields again: {second}"
    assert (plate / "out" / "tracks" / "C01_record.json").is_file()


def test_an_untracked_local_suspend_still_removes_its_staging(tmp_path, monkeypatch, stubbed_segmenter):
    plate = _plate(tmp_path)
    ran: list[str] = []
    run_main(monkeypatch, plate, remote=False, suspend_after=1, groups_run=ran)
    assert ran, "the run segmented nothing, so there was no staging to remove"
    left = sorted(p.name for p in (plate / "scratch").rglob(".fov_*.done"))
    assert left == [], f"an untracked local run kept checkpoints nothing reads: {left}"
