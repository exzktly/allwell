"""The window that shows a run an agent started (``agent/run_windows.py``, ``ui/job_window.py``,
``analyze/run_window.py``, ``datasets/job_window.py``).

Wrong implementations these reject: one that counts the time left from when it was opened, one that calls a short or failed run complete,
one that says "running" for ever over a process that died, and a second window for the same run at every look.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from agent import jobs, run_windows as W  # noqa: E402
from agent.protocol import Refused  # noqa: E402
from tests._repo_scan import REPO_ROOT  # noqa: E402
from ui.job_window import JobWindow  # noqa: E402
from util.process_identity import process_started  # noqa: E402

BEGIN = ("begin", {"remote": True, "tracking": False})
#: Two of four wells are in, 100 seconds after the pipeline began, and the third is half way.
HALF = [(0, *BEGIN), (0, "zipper_start", 4), (1, "zipper_well", "A01"), (2, "zipper_done", None), (2, "well_total", 4),
        (52, "well_stage", ["A01", "process", "analysed"]), (52, "well_done", [1, 4]),
        (102, "well_stage", ["A02", "process", "analysed"]), (102, "well_done", [2, 4]),
        (110, "well_stage", ["A03", "active"]), (112, "well_fov", ["A03", 1, 2])]


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path))
    folder = jobs.jobs_dir() / "run-1"
    folder.mkdir(parents=True)

    def write(name, what):
        (folder / f"{name}.json").write_text(json.dumps(what))

    write("job", {"kind": "run", "title": "Analyse 4 wells of plate on hpc", "created": time.time(), "after": [], "lane": "remote",
                  "reads": [], "writes": None, "instructions": {}})
    write("process", {"pid": os.getpid(), "started": process_started(os.getpid())})
    folder_events = folder / W.EVENTS

    def events(*items, ago=0.0):
        with open(folder_events, "a") as out:
            out.writelines(json.dumps([time.time() - ago + at, *what]) + "\n" for at, *what in items)

    return folder, write, events


@pytest.fixture
def opened(job, qtbot):
    from analyze.run_window import RunWindow

    def make():
        window = RunWindow(job[0])
        qtbot.addWidget(window)
        while window._waiting:
            window.look()
        return window
    return make


def test_it_draws_the_run_as_the_analyze_page_does(job, opened):
    job[2](*HALF, ago=112)
    window = opened()
    dash = window._dashboard
    assert dash.headline_text() == "Processing 2 / 4 wells  (50%)"
    assert dash._well_fraction("A03") == 0.5 and dash.stage_progress("process") == (2, 4)


def test_one_opened_late_counts_from_when_things_happened(job, opened):
    """Fifty seconds a well, two to go, and ten seconds gone since the second: ninety. From its own opening it would be none."""
    job[2](*HALF, ago=112)
    window = opened()
    assert 80 <= window._run_progress.eta_deadline - window._now() <= 92


def test_what_comes_later_is_drawn_too_and_half_a_line_waits(job, opened):
    folder, _write, events = job
    events(*HALF[:7], ago=60)
    window = opened()
    line = json.dumps([time.time(), "well_done", [2, 4]]) + "\n"
    with open(folder / W.EVENTS, "a") as out:
        out.write(line[:20])
    window.look()
    assert window._dashboard.headline_text() == "Processing 1 / 4 wells  (25%)"
    with open(folder / W.EVENTS, "a") as out:
        out.write(line[20:])
    window.look()
    assert window._dashboard.headline_text() == "Processing 2 / 4 wells  (50%)"


def test_before_the_run_begins_it_says_what_it_waits_for(job, opened):
    window = opened()
    assert window._dashboard.headline_text() == "Waiting for its turn…"
    job[1]("progress", {"stage": "Asking for a node to keep"})
    window.look()
    assert window._dashboard.headline_text() == "Asking for a node to keep…"


@pytest.mark.parametrize("end, outcome, headline, note", [
    ({"state": "done", "result": {"wells_measured": ["A01", "A02", "A03", "A04"]}}, "done", "Complete: 4 well(s) measured", ""),
    ({"state": "partial", "error": "Of 4 wells, 2 are complete.", "result": {"wells_measured": ["A01", "A02"]}}, "",
     "Ended short: 2 well(s) complete", "Of 4 wells, 2 are complete."),
    ({"state": "failed", "error": "UnicodeEncodeError: →"}, "failed", "The run failed", "UnicodeEncodeError: →"),
    ({"state": "stopped", "error": "It was stopped."}, "cancelled", "Stopped", "It was stopped."),
    ({"state": "suspended", "error": "In order."}, "", "Suspended", "In order."),
])
def test_how_it_ended_is_said_as_it_ended(job, opened, end, outcome, headline, note):
    job[2](*HALF, ago=112)
    job[1]("result", {"error": None, "result": None, **end})
    window = opened()
    window.look()
    dash = window._dashboard
    assert window.ended and dash.outcome() == outcome and headline in dash.headline_text() and window.note.text() == note
    assert window.note.isHidden() == (not note)
    assert dash.partial_count() == 1, "A03 was in the middle of its work"


def test_a_run_whose_process_is_gone_is_not_shown_as_running(job, opened):
    job[2](*HALF, ago=112)
    job[1]("process", {"pid": 2 ** 22 - 3, "started": 1.0})
    window = opened()
    assert window.ended and "failed" in window._dashboard.headline_text() and "without saying" in window.note.text()


# ── conversions and changes of datasets ──────────────────────────────────────

@pytest.fixture
def datasets_window(job, qtbot):
    from datasets.job_window import DatasetsWindow

    def make(kind, *items, end=None):
        job[1]("job", {**jobs.read(job[0] / "job.json"), "kind": kind})
        job[2](*[(i, *item) for i, item in enumerate(items)], ago=60)
        if end:
            job[1]("result", {"error": None, "result": None, **end})
        window = DatasetsWindow(job[0])
        qtbot.addWidget(window)
        window.look()
        return window
    return make


def test_a_conversion_fills_each_well_s_dial_on_the_converter_s_own_plate(job, datasets_window):
    job[1]("progress", {"stage": "7 of 12 images"})
    window = datasets_window("conversion", ("plate", {"tool": "conversion", "wells": [["A01", "B02", "C03"]]}), ("well", ["A01", [4, 4]]),
                             ("well", ["B02", [1, 4]]))
    dash = window._dashboard
    assert type(dash).__name__ == "ConverterDashboard" and dash._fraction == {"A01": 1.0, "B02": 0.25, "C03": 0.0}
    assert dash.headline_text() == "7 of 12 images" and dash._pick_row.isHidden(), "nothing to pick in a window that only shows"


@pytest.mark.parametrize("tool, wells, step, dashboard", [
    ("concatenate", [["A01", "A02"]], "merged", "ConcatDashboard"), ("subset", [["A01", "A02"]], "done", "SubsetDashboard"),
    ("merge_plates", [["A01"], ["A02"]], "merged", "MergePlatesDashboard")])
def test_each_tool_has_its_own_page_s_dashboard(datasets_window, tool, wells, step, dashboard):
    window = datasets_window("dataset-change", ("plate", {"tool": tool, "wells": wells}), ("well", ["A02", step]))
    assert type(window._dashboard).__name__ == dashboard and window._dashboard._well_stage == {"A01": "pending", "A02": step}
    assert window._column.indexOf(window._dashboard) >= 0


def test_every_tool_that_changes_wells_has_a_dashboard():
    from datasets.agent_change import CHANGES, IN_PLACE
    from datasets.job_window import DASHBOARDS

    without_wells = {"repair", "undo_addition"}
    assert {*CHANGES, *IN_PLACE} - without_wells <= set(DASHBOARDS)


@pytest.mark.parametrize("end, outcome, headline", [
    ({"state": "done", "result": {"shortfall": None}}, "done", "Complete: 2 well(s)"),
    ({"state": "done", "result": {"shortfall": {"wells": ["A02"]}}}, "", "Ended short"),
    ({"state": "failed", "error": "The disk is full."}, "failed", "failed")])
def test_a_conversion_s_end_is_said_as_it_ended(datasets_window, end, outcome, headline):
    window = datasets_window("conversion", ("plate", {"tool": "conversion", "wells": [["A01", "A02"]]}), ("well", ["A01", [1, 1]]), end=end)
    assert window._dashboard.outcome() == outcome and headline in window._dashboard.headline_text()
    assert window.note.isHidden() == (outcome == "done")


@pytest.mark.parametrize("state, error, goes", [("done", None, True), ("partial", "Of 2 wells, 1 is complete.", False)])
def test_a_whole_one_goes_when_the_next_step_has_a_window_and_a_short_one_stays(job, opened, state, error, goes):
    job[1]("result", {"state": state, "error": error, "result": {}})
    window = opened()
    window.show()
    window.look()
    assert window.isVisible(), "nothing has gone on from it yet"
    after = jobs.jobs_dir() / "run-2"
    after.mkdir()
    (after / "job.json").write_text(json.dumps({"kind": "run", "after": ["run-1"], "created": 2.0}))
    window.look()
    assert window.isVisible(), "the next has no window yet"
    (after / W.WINDOW).write_text("{}")
    window.look()
    assert window.isVisible() != goes


# ── what is written for it ───────────────────────────────────────────────────

def test_the_runner_s_items_are_the_events_the_page_draws():
    from analyze.agent_run import _for_the_window
    from services.pipeline_runner import ProgressTracker

    tracker = ProgressTracker()
    assert _for_the_window(tracker, "remote_xfer", ("up", 0.5)) == [("remote_xfer", ("up", 0.5))]
    assert _for_the_window(tracker, "finished", 0) == [] == _for_the_window(tracker, "line", "nothing to draw\n")
    assert ("well_fov", ("A03", 1, 2)) in _for_the_window(tracker, "line", "INFO Well A03 — FOV 1/2 done\n")


# ── opening it ───────────────────────────────────────────────────────────────

@pytest.fixture
def started(monkeypatch):
    made = []

    class Popen:
        def __init__(self, command, **kwargs):
            made.append((command, kwargs))

        pid = os.getpid()

        def poll(self):
            return None

    monkeypatch.setattr(W.subprocess, "Popen", Popen)
    monkeypatch.setattr(W, "_opened", [])
    return made


def test_it_opens_once_and_on_the_person_s_screen_not_the_worker_s(job, started, monkeypatch):
    monkeypatch.setattr(W, "SCREEN", True)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    assert W.open_for("run-1") == W.OPENED
    (command, kwargs), = started
    assert command[-2:] == [W.FLAG, str(job[0])] and "QT_QPA_PLATFORM" not in kwargs["env"]
    assert W.open_for("run-1") == W.OPEN_ALREADY and len(started) == 1, "noted before the window can say so itself"
    job[1]("window", {"pid": os.getpid(), "started": 1.0})
    assert W.open_for("run-1") == W.OPENED, "another program has that number now"


def test_a_job_opens_its_own_only_if_it_has_had_none(job, started, monkeypatch):
    from agent.job_process import Job

    monkeypatch.setattr(W, "SCREEN", True)
    Job(job[0]).show("begin", {"remote": False, "tracking": False})
    assert len(started) == 1 and "begin" in (job[0] / W.EVENTS).read_text()
    job[1]("window", {"pid": 2 ** 22 - 3, "started": 1.0})
    Job(job[0]).show("begin", {})
    assert len(started) == 1, "the person closed it"


def test_a_worker_s_jobs_know_of_the_screen_it_does_not_draw_on():
    ask = "import os; from agent import run_windows as W; {}; print(W.SCREEN)"
    tell = "W.SCREEN = True; W.tell_the_jobs(); import subprocess, sys; subprocess.run([sys.executable, '-c', sys.argv[1]])"
    done = subprocess.run([sys.executable, "-c", ask.format(tell), ask.format("0")], capture_output=True, text=True, cwd=REPO_ROOT, timeout=60,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.stdout.split() == ["True", "True"], done.stderr


def test_without_a_screen_or_for_other_work_there_is_none(job, started, monkeypatch):
    monkeypatch.setattr(W, "SCREEN", False)
    assert W.open_for("run-1") == W.NO_SCREEN
    job[1]("job", {**jobs.read(job[0] / "job.json"), "kind": "node"})
    with pytest.raises(Refused, match="Only an analysis, a conversion"):
        W.open_for("run-1")
    assert started == []


def test_the_worker_s_command_with_the_flag_is_the_window(job):
    done = subprocess.run([sys.executable, str(REPO_ROOT / "allwell_agent.py"), W.FLAG, str(job[0])], capture_output=True, timeout=60,
                          stdin=subprocess.DEVNULL, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 3 and not (job[0] / W.WINDOW).exists()


@pytest.mark.parametrize("kind, window", [("run", "RunWindow"), ("conversion", "DatasetsWindow")])
def test_showing_a_job_opens_its_pane_s_window_and_writes_down_the_process(job, qtbot, monkeypatch, kind, window):
    """``--show-run`` past its refusals: the window of the job's kind, shown, and the exit code of the event loop."""
    import allwell_agent
    import ui.approval_window

    job[1]("job", {**jobs.read(job[0] / "job.json"), "kind": kind})
    shown = []

    class App:
        def exec(self):
            shown.extend(w for w in QApplication.topLevelWidgets() if isinstance(w, JobWindow) and w.isVisible())
            for w in shown:
                qtbot.addWidget(w)
            return 7

    monkeypatch.setattr(W, "has_a_screen", lambda: True)  # the suite draws offscreen, which ``show`` refuses
    monkeypatch.setattr(ui.approval_window, "start_app", App)
    made = []
    build = allwell_agent._window_of
    monkeypatch.setattr(allwell_agent, "_window_of", lambda *args: made.append(build(*args)) or made[-1])
    assert allwell_agent.show(job[0]) == 7
    assert [type(w).__name__ for w in shown] == [window] and shown == made
    assert jobs.read(job[0] / W.WINDOW) == {"pid": os.getpid(), "started": process_started(os.getpid())}
