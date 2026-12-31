"""What the tracking launcher does when its surroundings fail (review round on rows C11, D3, D7 and D6).

* the tracking lock lives on the node's own disk, and a filesystem that cannot lock does not stop the plate being
  tracked;
* a step whose launcher is killed outright ends itself;
* a suspend is decided before anything that can raise, and the stop escalates to ``kill``;
* the staging folder the exchange writer leaves is removed with the well's other staging files;
* a remote run is refused ``--incremental`` beside ``--track`` by the runner, because the host never sees the flag.
"""

from __future__ import annotations

import errno
import logging
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import pipeline.file_lock as file_lock
import pipeline.suspend as suspend
import pipeline.tracking_launch as tl
from tests.test_track_launch_lock import launch, make_step

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(tl, "_node_local_folder", lambda: tmp_path / "node-local")
    (tmp_path / "node-local").mkdir()
    monkeypatch.setattr(file_lock, "_warned_unavailable", False)
    monkeypatch.setattr(suspend, "_SUSPENDED", threading.Event())
    monkeypatch.delenv(suspend.REQUEST_FILE_ENV, raising=False)


# (1) the lock --------------------------------------------------------------------------------------------------------


def test_the_lock_sits_on_the_nodes_own_disk_and_not_beside_the_output(tmp_path):
    path = tl.tracking_lock_path(tmp_path / "out")
    assert path.parent == tmp_path / "node-local"
    assert path.name.startswith(".allwell_tracking_") and path.suffix == ".lock"


def test_without_a_local_disk_the_lock_falls_back_to_the_output_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(tl, "_node_local_folder", lambda: None)
    path = tl.tracking_lock_path(tmp_path / "out" / "deeper")
    assert path == tmp_path / "out" / "deeper" / tl.TRACKING_LOCK_NAME and path.parent.is_dir()


def test_a_filesystem_that_cannot_lock_still_tracks_every_well_and_warns_once(tmp_path, monkeypatch, caplog):
    import fcntl

    def no_locks(handle, operation):
        raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(fcntl, "flock", no_locks)
    step, marks = make_step(tmp_path, sleep=0.05)
    with caplog.at_level(logging.WARNING):
        results = [launch(tmp_path, step, well=w) for w in ("A1", "A2", "A3")]
    assert results == ["tracked", "tracked", "tracked"]
    assert len([line for line in marks.read_text().splitlines() if line.startswith("end")]) == 3
    warnings = [r for r in caplog.records if r.name == "pipeline.file_lock" and r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "not available" in warnings[0].getMessage(), [r.getMessage() for r in caplog.records]


@pytest.mark.parametrize("code", sorted(file_lock.LOCKING_UNAVAILABLE))
def test_each_errno_that_means_no_locking_is_taken_as_held(tmp_path, monkeypatch, code):
    import fcntl

    monkeypatch.setattr(fcntl, "flock", lambda *a: (_ for _ in ()).throw(OSError(code, "no")))
    with file_lock.exclusive_file_lock(tmp_path / "x.lock") as lock:
        assert lock.held
    with file_lock.exclusive_file_lock(tmp_path / "x.lock", give_up=lambda: False) as lock:
        assert lock.held


def test_an_error_that_is_not_about_locking_still_raises_and_closes_the_file(tmp_path, monkeypatch):
    import fcntl

    monkeypatch.setattr(fcntl, "flock", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, "disk")))
    lock = file_lock.exclusive_file_lock(tmp_path / "x.lock")
    with pytest.raises(OSError) as raised:
        lock.__enter__()
    assert raised.value.errno == errno.EIO and lock.handle is None


def test_the_nanowell_copy_lock_degrades_the_same_way(tmp_path, monkeypatch):
    """``pipeline.nanowell_tiles`` takes its turn with the same lock: ENOLCK there no longer fails the copy."""
    import fcntl

    monkeypatch.setattr(fcntl, "flock", lambda *a: (_ for _ in ()).throw(OSError(errno.ENOLCK, "no locks")))
    with file_lock.exclusive_file_lock(tmp_path / ".allwell_archive_copy.lock") as lock:
        assert lock.held


# (2) the step ends with its launcher ----------------------------------------------------------------------------------

_PARENT = textwrap.dedent('''
    import logging, sys
    import pipeline.tracking_launch as tl
    tl._run_step([sys.executable, sys.argv[1]], logging.getLogger("orphan"))
''')

_ORPHAN_STEP = textwrap.dedent('''
    import os, sys, time
    from pathlib import Path
    from pipeline.tracking import exit_with_launcher
    Path(sys.argv[0] + ".pid").write_text(str(os.getpid()))
    print("started", exit_with_launcher(poll_s=0.2), flush=True)
    time.sleep(120)
''')


def _alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False
    return state not in ("Z", "X")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc to tell a live step from a reaped one")
def test_a_step_ends_when_the_process_that_launched_it_is_killed(tmp_path):
    step = tmp_path / "orphan_step.py"
    step.write_text(_ORPHAN_STEP)
    parent_file = tmp_path / "parent.py"
    parent_file.write_text(_PARENT)
    parent = subprocess.Popen([sys.executable, str(parent_file), str(step)], cwd=REPO,
                              env={**os.environ, "PYTHONPATH": str(REPO)})
    pid_file = Path(str(step) + ".pid")
    step_pid = None
    try:
        deadline = time.monotonic() + 30
        # The step creates the file and then writes its pid, so an existing but empty file is a step still starting.
        while time.monotonic() < deadline and not (pid_file.is_file() and pid_file.read_text().strip()):
            time.sleep(0.1)
        assert pid_file.is_file() and pid_file.read_text().strip(), "the step never started"
        step_pid = int(pid_file.read_text())
        time.sleep(0.5)                     # let its watcher thread start
        assert _alive(step_pid)
        parent.kill()                       # SIGKILL: no handler runs, no group signal is sent
        parent.wait()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and _alive(step_pid):
            time.sleep(0.1)
        assert not _alive(step_pid), "the step outlived its launcher"
    finally:
        if step_pid is not None and _alive(step_pid):
            os.kill(step_pid, signal.SIGKILL)
        if parent.poll() is None:
            parent.kill()


def test_the_launcher_hands_the_step_its_own_pid(monkeypatch):
    assert tl.step_environ()[tl.PARENT_PID_ENV] == str(os.getpid())


def test_the_step_command_watches_its_launcher_before_it_does_any_work(monkeypatch):
    import pipeline.tracking as trk

    order: list[str] = []
    monkeypatch.setattr(trk, "exit_with_launcher", lambda *a, **k: order.append("watch") or True)
    monkeypatch.setattr(trk, "track_well", lambda **k: order.append("track") or {"fields": {}})
    code = trk.main(["--in_zip", "a", "--out_zip", "b", "--tracks_dir", "c", "--well", "A1", "--nuclear_token", "D",
                    "--filename_schema", "well:fov:channel:timepoint", "--filename_sep", "_"])
    assert order == ["watch", "track"], (order, code)


def test_a_process_with_no_launcher_does_not_watch_for_one(monkeypatch):
    import pipeline.tracking as trk

    monkeypatch.delenv(tl.PARENT_PID_ENV, raising=False)
    assert trk.exit_with_launcher() is False


def test_the_group_wide_sigterm_of_stop_still_reaches_the_step(tmp_path):
    """The step stays in its launcher's process group: Stop's group-wide SIGTERM is how it ends on cancel."""
    seen = {}
    real = subprocess.Popen

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)

    step, _marks = make_step(tmp_path, sleep=0.05)
    import unittest.mock as mock

    with mock.patch.object(subprocess, "Popen", spy):
        assert launch(tmp_path, step) == "tracked"
    assert not seen.get("start_new_session") and not seen.get("process_group") and "preexec_fn" not in seen


# (3) a suspend is decided before anything that can raise --------------------------------------------------------------

_GRANDCHILD_STEP = textwrap.dedent('''
    import json, os, subprocess, sys, time
    from pathlib import Path
    cfg = json.loads(Path("@CFG@").read_text())
    args = sys.argv[1:]
    well = args[args.index("--well") + 1]
    tracks = Path(args[args.index("--tracks_dir") + 1])
    tracks.mkdir(parents=True, exist_ok=True)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])   # inherits stdout
    Path(cfg["child_pid"]).write_text(str(child.pid))
    print("holding the pipe", flush=True)
    time.sleep(60)
''')


class _AlwaysMutating(list):
    """A tail whose iteration always fails the way a deque does when a reader appends meanwhile."""

    def __init__(self, *a, **k):
        super().__init__()

    def append(self, item):
        pass

    def __iter__(self):
        raise RuntimeError("deque mutated during iteration")


def test_a_suspend_is_reported_even_when_the_tail_cannot_be_read_and_a_grandchild_holds_stdout(tmp_path, monkeypatch):
    cfg = tmp_path / "grand.json"
    child_pid = tmp_path / "child.pid"
    cfg.write_text(__import__("json").dumps({"child_pid": str(child_pid)}))
    step = tmp_path / "grand_step"
    step.write_text("#!" + sys.executable + "\n" + _GRANDCHILD_STEP.replace("@CFG@", str(cfg)))
    step.chmod(0o755)
    monkeypatch.setattr(tl, "POLL_S", 0.1)
    monkeypatch.setattr(tl, "READER_JOIN_S", 0.3)
    monkeypatch.setattr(tl, "deque", _AlwaysMutating)
    monkeypatch.setattr(suspend, "is_suspended", lambda: child_pid.is_file())
    started = time.monotonic()
    try:
        assert launch(tmp_path, step) == "suspended"
        assert time.monotonic() - started < 20, "the launcher waited on the grandchild's pipe"
    finally:
        if child_pid.is_file():
            try:
                os.kill(int(child_pid.read_text()), signal.SIGKILL)
            except OSError:
                pass


def test_the_snapshot_retries_a_tail_that_is_mutated_and_gives_up_empty(monkeypatch):
    from collections import deque

    calls = []

    class Flaky(deque):
        def __iter__(self):
            calls.append(1)
            if len(calls) < 3:
                raise RuntimeError("deque mutated during iteration")
            return super().__iter__()

    assert tl._snapshot(Flaky(["a", "b"], maxlen=5)) == ["a", "b"] and len(calls) == 3
    assert tl._snapshot(_AlwaysMutating()) == []


# (4) the kill escalation ----------------------------------------------------------------------------------------------

_DEAF_STEP = textwrap.dedent('''
    import signal, sys, time
    from pathlib import Path
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    Path(sys.argv[1]).write_text("ready")
    time.sleep(120)
''')


def test_a_step_that_ignores_sigterm_is_killed_after_the_grace_period(tmp_path, monkeypatch):
    monkeypatch.setattr(tl, "TERMINATE_GRACE_S", 0.5)
    ready = tmp_path / "ready"
    proc = subprocess.Popen([sys.executable, "-c", _DEAF_STEP, str(ready)])
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not ready.is_file():
            time.sleep(0.05)
        assert ready.is_file()
        stopper = threading.Thread(target=tl._stop, args=(proc,), daemon=True)
        started = time.monotonic()
        stopper.start()
        stopper.join(15)
        assert not stopper.is_alive(), "_stop waited for ever on a step that ignores SIGTERM"
        assert proc.returncode == -signal.SIGKILL
        assert time.monotonic() - started >= 0.5, "killed before the grace period was given"
    finally:
        if proc.poll() is None:
            proc.kill()


# (5) staging folders --------------------------------------------------------------------------------------------------


def test_the_exchange_writers_scratch_folder_is_removed_with_the_well_and_a_neighbours_is_not(tmp_path):
    tracks = tmp_path / "tracks"
    tracks.mkdir()
    mine = tracks / "__aw_tmp_A1_exchange.zip.geff-x1y2"
    mine.mkdir()
    (mine / "tracks.geff").mkdir()
    (mine / "tracks.geff" / "zarr.json").write_text("{}")
    neighbour = tracks / "__aw_tmp_A10_exchange.zip.geff-q9"
    neighbour.mkdir()
    edits = tracks / "A1_edits.json"
    edits.write_text("{}")
    tl.remove_well_files(tracks, "A1")
    assert not mine.exists()
    assert neighbour.is_dir(), "A1's cleanup reached A10's folder"
    assert edits.is_file(), "the user's corrections were removed with the step's files"


def test_a_staging_folder_that_cannot_be_removed_is_a_warning_and_the_rest_is_still_removed(
        tmp_path, monkeypatch, caplog):
    """The removal is best effort, but a folder left behind has to be visible in the log (WARNING), not only at
    DEBUG where nobody reads it, and the well's own files beside it are still removed."""
    tracks = tmp_path / "tracks"
    tracks.mkdir()
    stuck = tracks / "__aw_tmp_A1_exchange.zip.geff-x1y2"
    stuck.mkdir()
    links = tracks / "A1_links.csv.gz"
    links.write_text("x")

    def refuse(path, **kw):
        raise OSError(errno.EBUSY, "device or resource busy")

    monkeypatch.setattr("util.safe_delete.safe_rmtree", refuse)
    with caplog.at_level(logging.DEBUG):
        tl.remove_well_files(tracks, "A1")
    [record] = [r for r in caplog.records if "removing the staging folder" in r.getMessage()]
    assert record.levelno == logging.WARNING and str(stuck) in record.getMessage()
    assert record.exc_info and record.exc_info[0] is OSError
    assert stuck.is_dir() and not links.exists()


# (6) the remote refusal -----------------------------------------------------------------------------------------------


def test_the_refusal_names_the_pair_and_only_the_pair():
    from services.remote_run_state import TRACKED_REMOTE_INCREMENTAL_REFUSAL, refuse_remote_tracked_incremental

    refuse_remote_tracked_incremental(["--track", "greedy"])
    refuse_remote_tracked_incremental(["--incremental"])
    refuse_remote_tracked_incremental([])
    with pytest.raises(ValueError) as raised:
        refuse_remote_tracked_incremental(["--input_dir", "in", "--track", "greedy", "--incremental"])
    assert str(raised.value) == TRACKED_REMOTE_INCREMENTAL_REFUSAL


def _runner(events):
    import services.pipeline_runner as pr

    runner = pr.PipelineRunner.__new__(pr.PipelineRunner)
    runner._run = pr._RunState()
    runner.touched = []                 # what a refused run must not have reached
    runner._run.remote_runner = SimpleNamespace(
        spawn=lambda *a, **k: runner.touched.append("spawn"),
        claim_granted_node=lambda **k: runner.touched.append("claim_granted_node"))
    runner._run.output_filter = "full"
    runner._run.remote = SimpleNamespace(name="bench-box")
    runner._run.stop_requested = threading.Event()
    runner._run.job_settled = True
    runner._enqueue = events.append
    runner._enqueue_error = lambda text: events.append(("error", text))
    runner._enqueue_stopped = lambda **k: events.append(("stopped", k))
    return runner


def test_the_runner_refuses_an_incremental_tracked_remote_run_before_staging_anything(monkeypatch, tmp_path):
    import services.pipeline_runner as pr
    from services.remote_run_state import TRACKED_REMOTE_INCREMENTAL_REFUSAL

    monkeypatch.setattr(pr, "recover_finished_outputs",
                        lambda *a, **k: SimpleNamespace(ok=True, pulled=[], still_missing=[]))
    monkeypatch.setattr(pr, "stage_local_zips", lambda *a, **k: pytest.fail("staged before refusing"))
    events: list = []
    argv = ["--input_dir", "in", "--output_dir", "out", "--track", "greedy", "--incremental"]
    runner = _runner(events)
    runner._run_pipeline_remote(tmp_path / "in", tmp_path / "out", argv, {"incremental": True})
    assert runner.touched == [], "the run reached the host before it was refused"
    assert ("error", f"Failed to run pipeline remotely: {TRACKED_REMOTE_INCREMENTAL_REFUSAL}\n") in events


def test_recovering_wells_does_not_make_a_tracked_remote_run_incremental():
    import services.pipeline_runner as pr

    runner = _runner([])
    lines: list = []
    runner._enqueue = lines.append
    pulled = SimpleNamespace(ok=True, pulled=["A01"], still_missing=[])
    import unittest.mock as mock

    with mock.patch.object(pr, "recover_finished_outputs", lambda *a, **k: pulled):
        plain = ["--input_dir", "in", "--output_dir", "out"]
        assert runner._recover_remote_outputs(Path("out"), plain + ["--track", "greedy"], {}) is False
        assert any("a tracked run cannot add to a well part-way" in line[1] for line in lines), lines
        assert not any("staging incrementally" in line[1] for line in lines), lines
        assert runner._recover_remote_outputs(Path("out"), plain, {}), "an untracked run reuses the pulled wells"


# (7) allwell-remote ---------------------------------------------------------------------------------------------------


def test_allwell_remote_passes_the_tracking_flags_on():
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        import allwell_remote
    finally:
        sys.path.remove(str(REPO / "scripts"))
    from services.pipeline_service import build_pipeline_args

    parser = allwell_remote._build_argv_parser()
    args = parser.parse_args(["--remote", "bench", "--input_dir", "in", "--output_dir", "out", "--track", "ilp",
                              "--track_model", "ctc", "--track_no_drift", "--track_interval_min", "7.5"])
    argv = build_pipeline_args(Path("p.py"), Path("in"), Path("out"), allwell_remote._args_to_opts(args))
    assert argv[argv.index("--track") + 1] == "ilp"
    assert argv[argv.index("--track_model") + 1] == "ctc"
    assert "--track_no_drift" in argv
    assert argv[argv.index("--track_interval_min") + 1] == "7.5"
    plain = parser.parse_args(["--remote", "bench", "--input_dir", "in", "--output_dir", "out"])
    assert "--track" not in build_pipeline_args(Path("p.py"), Path("in"), Path("out"),
                                                allwell_remote._args_to_opts(plain))
