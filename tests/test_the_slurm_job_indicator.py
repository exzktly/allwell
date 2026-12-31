"""The Analyze pane's Slurm-job indicator: lit only while a job is open.

The chain has four links, and each is driven here through the real code:

1. the pipeline, starting inside a Slurm job, logs what the node is
   (``pipeline.slurm_node``, from ``plan_parallelism``) — with real
   ``nvidia-smi`` / ``squeue`` stand-ins on ``PATH``, so the probes run;
2. ``PipelineRunner`` prints the job-closed line once the remote process that
   held the job has exited, and only on a host that has a launcher;
3. ``ProgressTracker`` turns those lines into ``slurm_job`` events;
4. a real ``AnalyzeTab``, fed through the queue its runner fills, shows the
   icon dimmed while queued, lit with the node's specs while open, and hides it
   once the job closes or the run settles.
"""

from __future__ import annotations

import logging
import os
import types
from pathlib import Path



from analyze.domain import slurm_job as sj
from pipeline.slurm_node import NODE_SPECS_PREFIX, node_specs_line, parse_node_specs
from services.pipeline_runner import JOB_CLOSED_LINE, ProgressTracker

# As the remote pipeline's log line reaches the app: its own time and level
# first, then the message.
_SPECS_LINE = (
    f"2026-10-15 10:00:00  INFO      {NODE_SPECS_PREFIX}node=gpu07 | partition=gpu | "
    "cpus_allocated=8 | cpus_node=64 | cpu_model=AMD EPYC 7763 64-Core Processor | "
    "mem_allocated_mb=32768 | mem_per_cpu_mb=? | mem_node_mb=515703 | "
    "gpus=NVIDIA A100-SXM4-80GB (81920 MiB) | time_limit=4:00:00\n"
)


# ── 1. the pipeline says what the node is ────────────────────────────────────

def _fake_tools(tmp_path: Path) -> Path:
    """An ``nvidia-smi`` and a ``squeue`` that answer the way a GPU node does."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "nvidia-smi").write_text(
        "#!/bin/sh\necho 'NVIDIA A100-SXM4-80GB, 81920 MiB'\n"
        "echo 'NVIDIA A100-SXM4-80GB, 81920 MiB'\n")
    (bin_dir / "squeue").write_text("#!/bin/sh\necho '4:00:00'\n")
    for tool in bin_dir.iterdir():
        tool.chmod(0o755)
    return bin_dir


_SLURM_ENV = {"SLURM_JOB_ID": "42", "SLURMD_NODENAME": "gpu07",
              "SLURM_JOB_PARTITION": "gpu", "SLURM_CPUS_ON_NODE": "8",
              "SLURM_MEM_PER_NODE": "32768"}


def test_a_pipeline_started_inside_a_job_logs_the_node(monkeypatch, tmp_path, caplog):
    from pipeline.parallelism import plan_parallelism

    for k, v in _SLURM_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("SLURM_MEM_PER_CPU", raising=False)
    monkeypatch.setenv("PATH", f"{_fake_tools(tmp_path)}:{os.environ['PATH']}")
    args = types.SimpleNamespace(tf_threads=0, workers=0, cpu_only=True,
                                 segmentation_method="stardist")
    caplog.set_level(logging.INFO, logger="test.pipeline")
    plan_parallelism(args, logging.getLogger("test.pipeline"))
    lines = [r.getMessage() for r in caplog.records
             if r.getMessage().startswith(NODE_SPECS_PREFIX)]
    assert len(lines) == 1
    specs = parse_node_specs(lines[0])
    # The node's own CPU count, model and memory come from this machine, so
    # they are checked for presence; everything Slurm exports, exactly.
    assert {k: specs[k] for k in ("node", "partition", "cpus_allocated",
                                  "mem_allocated_mb", "gpus", "time_limit")} == {
        "node": "gpu07", "partition": "gpu", "cpus_allocated": "8",
        "mem_allocated_mb": "32768",
        "gpus": "NVIDIA A100-SXM4-80GB (81920 MiB) + NVIDIA A100-SXM4-80GB (81920 MiB)",
        "time_limit": "4:00:00",
    }
    assert specs["cpus_node"] == str(os.cpu_count())
    assert "mem_per_cpu_mb" not in specs, "unset in the job, so not shown"


def test_outside_a_job_there_is_no_line(monkeypatch):
    monkeypatch.delenv("SLURM_JOB_ID", raising=False)
    assert node_specs_line() == ""


def test_a_node_with_none_of_the_tools_still_gets_a_line(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))      # no nvidia-smi, no squeue
    specs = parse_node_specs(node_specs_line({"SLURM_JOB_ID": "7"}))
    assert specs["gpus"] == "none"
    assert "time_limit" not in specs and "cpus_allocated" not in specs


def test_a_separator_inside_a_value_cannot_forge_a_field():
    specs = parse_node_specs(node_specs_line(
        {"SLURM_JOB_ID": "7", "SLURM_JOB_PARTITION": "gpu | cpus_allocated=999"}))
    assert specs["partition"] == "gpu / cpus_allocated=999"
    assert "cpus_allocated" not in specs


def test_any_other_line_is_not_a_specs_line():
    assert parse_node_specs("[remote] scheduler: allocation granted — job 1") is None


# ── 2. the runner says when the job is over ──────────────────────────────────

def _run_remote(monkeypatch, tmp_path, *, launcher: str):
    import services.pipeline_runner as pr
    from services.pipeline_service import build_pipeline_args
    from services.remote_run_state import _RemoteRun
    from services.remote_runner import LocalInputMode, ZippedInput

    zipped = ZippedInput(zip_dir=tmp_path, mode=LocalInputMode.ZIP,
                         well_zips=(tmp_path / "A01.zip",), up_to_date_wells=())
    monkeypatch.setattr(pr, "stage_local_zips", lambda *a, **k: zipped)
    # The job is called closed only once the host confirms it; that check runs
    # against stand-in binaries in tests/test_a_remote_run_says_how_it_ended.py,
    # and here the host simply says so, because this file is about the order.
    from services.remote_liveness import GONE, Liveness

    monkeypatch.setattr(pr, "probe", lambda *a, **k: Liveness(GONE, "the scheduler no longer lists job 42"))
    order: list[str] = []

    class _Proc:
        pid = 1
        returncode = 0
        stdout = iter([
            "[remote] scheduler: allocation granted — job 42 on gpu07 (partition gpu)\n",
            _SPECS_LINE, "Well A01 — done.\n"])
        _ssh = None

        def poll(self):
            return 0

        def wait(self, timeout=None):
            order.append("wait")
            return 0

    submitted = _RemoteRun(run_id="r", cache_key="k", remote_input_dir="~/r/in", remote_output_dir="~/r/out",
                           remote_pidfile="~/r/run.pid", local_output_dir=tmp_path / "out", local_input_mode=LocalInputMode.ZIP,
                           owns_remote_job=True)
    remote = types.SimpleNamespace(
        claim_granted_node=lambda **k: None,  # no granted node on this host
        host=types.SimpleNamespace(compute_launcher=launcher),
        estimate=lambda z: types.SimpleNamespace(format=lambda: "est"),
        spawn=lambda *a, **k: _Proc(), verify_and_cleanup=lambda ok, **k: True,
        close_remote_job=lambda **k: None, cancel=lambda proc: None,
        can_request_suspend=False, run=submitted)
    r = pr.PipelineRunner()
    r._run.remote = types.SimpleNamespace(name="h")
    r._run.remote_runner = remote
    opts = {"filename_schema": "experiment:channel:well:fov:timepoint",
            "filename_sep": "_", "fluor_tokens": ["GFP"], "nuclear_token": "DAPI",
            "csv_prefix": "measurements"}
    args = build_pipeline_args(Path("process_microscopy.py"), tmp_path / "in",
                               tmp_path / "out", opts)
    r._run_pipeline_remote(tmp_path / "in", tmp_path / "out", args, opts)
    lines = []
    while not r.log_q.empty():
        kind, payload = r.log_q.get_nowait()
        if kind == "line":
            lines.append(payload)
    return lines


def test_the_job_is_reported_closed_after_its_process_exits(monkeypatch, tmp_path):
    lines = _run_remote(monkeypatch, tmp_path, launcher="srun -p gpu")
    assert lines.count(JOB_CLOSED_LINE) == 1
    # After everything the job printed, not before it.
    assert lines.index(JOB_CLOSED_LINE) > lines.index("Well A01 — done.\n")


def test_a_host_without_a_scheduler_says_nothing_about_a_job(monkeypatch, tmp_path):
    lines = _run_remote(monkeypatch, tmp_path, launcher="")
    assert JOB_CLOSED_LINE not in lines


# ── 3. the tracker ───────────────────────────────────────────────────────────

def _slurm_events(line):
    return [p for k, p in ProgressTracker().parse(line) if k == "slurm_job"]


def test_the_tracker_turns_the_lines_into_events():
    assert _slurm_events(_SPECS_LINE) == [("specs", parse_node_specs(_SPECS_LINE))]
    assert _slurm_events(JOB_CLOSED_LINE) == [("closed", {})]
    assert _slurm_events("[remote] releasing the allocation\n") == [("closed", {})]
    assert _slurm_events("[remote] scheduler: allocation granted — job 9\n") == []


# ── the state and the tooltip ────────────────────────────────────────────────

def test_the_fold_distinguishes_open_from_queued_and_closed():
    job = sj.on_sched(sj.SlurmJob(), "waiting", "")
    assert job.state == sj.QUEUED
    job = sj.on_sched(job, "queued", "42")
    assert (job.state, job.job_id) == (sj.QUEUED, "42")
    job = sj.on_sched(job, "granted", "")
    assert (job.state, job.job_id) == (sj.OPEN, "42"), "keeps the id it was queued under"
    job = sj.on_specs(job, {"node": "gpu07"})
    assert job.specs == {"node": "gpu07"}
    assert sj.on_closed(job) == sj.SlurmJob()
    # A new request is a new job: the previous node's specs must not survive.
    assert sj.on_sched(job, "waiting", "") == sj.SlurmJob(state=sj.QUEUED)


def test_the_open_tooltip_names_the_node():
    job = sj.on_specs(sj.SlurmJob(state=sj.OPEN, job_id="42"), parse_node_specs(_SPECS_LINE))
    assert sj.tooltip(job) == (
        "Slurm job 42 is open.\n"
        "\n"
        "Node: gpu07\n"
        "Partition: gpu\n"
        "CPUs: 8 allocated of 64 on the node\n"
        "CPU model: AMD EPYC 7763 64-Core Processor\n"
        "Memory: 32.0 GB allocated of 503.6 GB on the node\n"
        "GPUs: NVIDIA A100-SXM4-80GB (81920 MiB)\n"
        "Time limit: 4:00:00"
    )


def test_memory_asked_per_cpu_is_labelled_per_cpu():
    job = sj.SlurmJob(state=sj.OPEN, specs={"mem_per_cpu_mb": "4096"})
    assert "Memory: 4.0 GB per CPU allocated" in sj.tooltip(job)


def test_the_other_tooltips():
    assert sj.tooltip(sj.SlurmJob(state=sj.QUEUED, job_id="7")) == (
        "Slurm job 7 is queued — waiting for the scheduler to grant a node.")
    assert sj.tooltip(sj.SlurmJob()) == "No Slurm job is open."
    assert sj.tooltip(sj.SlurmJob(state=sj.OPEN)) == (
        "Slurm job is open.\n\nThe node did not report its specifications.")


# ── 4. the real Analyze tab ──────────────────────────────────────────────────

def _feed(tab, *lines):
    for line in lines:
        tab._log_q.put(("line", line))
    tab._poll_log()


def test_the_analyze_tab_lights_the_icon_only_while_the_job_is_open(qapp):
    from analyze.tab import AnalyzeTab
    from ui import theme

    tab = AnalyzeTab()
    icon = tab._slurm_indicator
    assert icon.isHidden(), "no job yet"

    _feed(tab, "[remote] scheduler: requesting allocation via: srun -p gpu\n",
          "srun: job 42 queued and waiting for resources\n")
    assert not icon.isHidden()
    assert icon.toolTip() == ("Slurm job 42 is queued — waiting for the scheduler "
                              "to grant a node.")
    queued_px = icon.pixmap().toImage()

    _feed(tab, "[remote] scheduler: allocation granted — job 42 on gpu07 (partition gpu)\n",
          _SPECS_LINE)
    assert not icon.isHidden()
    assert icon.toolTip().startswith("Slurm job 42 is open.\n\nNode: gpu07\n")
    # Lit: drawn in the success colour, not the muted one it was queued in.
    lit_px = icon.pixmap().toImage()
    assert lit_px != queued_px
    from widgets.icons import make_pixmap
    assert lit_px == make_pixmap("server", theme.Colors.success, 16,
                                 icon.devicePixelRatioF()).toImage()

    _feed(tab, JOB_CLOSED_LINE)
    assert icon.isHidden()
    assert icon.toolTip() == "No Slurm job is open."


def test_a_settled_run_puts_the_icon_out(qapp):
    from analyze.tab import AnalyzeTab

    tab = AnalyzeTab()
    _feed(tab, "[remote] scheduler: allocation granted — job 42 on gpu07 (partition gpu)\n")
    assert not tab._slurm_indicator.isHidden()
    tab._on_run_settled()
    assert tab._slurm_indicator.isHidden()


def test_the_icon_sits_in_the_run_dashboard_s_status_line_not_the_form(qapp):
    """It qualifies the run's status, so it is shown with it — in the main panel for the whole run — and not in the
    form's *Run on:* row, which is the sidebar the user is not looking at once the run has started."""
    from analyze.tab import AnalyzeTab

    tab = AnalyzeTab()
    icon = tab._slurm_indicator
    assert icon.parentWidget() is tab._dashboard
    header = tab._dashboard._header
    # Right-aligned: after the stretch and the ETA, at the end of the line (the dashboard no longer folds, so
    # there is no collapse toggle after it), not trailing the status text.
    assert header.indexOf(icon) == header.count() - 1
    assert header.indexOf(icon) > header.indexOf(tab._dashboard._eta)
    assert tab._remote_cb.parentWidget().findChildren(type(icon)) == [], "a second icon is still in the form"


def test_a_job_that_could_not_be_confirmed_closed_stays_shown(qtbot):
    """The run is over and the host could not confirm the job closed (tracker D3): the indicator is not put
    out — a job that may still be running is the one it must not hide — and its tooltip says so."""
    from analyze.slurm_job_view import SlurmJobIndicator

    ind = SlurmJobIndicator()
    qtbot.addWidget(ind)
    ind.on_sched("granted", "42")
    ind.on_slurm_job("unknown", {})
    assert ind.job.state == sj.UNKNOWN and not ind.isHidden()
    assert ind.toolTip().startswith("Slurm job 42 could not be confirmed closed — it may still be running.")
    ind.on_slurm_job("closed", {})
    assert ind.job.state == sj.NONE and ind.isHidden()
