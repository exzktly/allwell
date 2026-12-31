"""Asking for a granted node (``services.remote_hold.GrantedNode``): the ``sbatch`` it sends, how it waits, and how it
gives the node back.

The scripts the app sends to the host are run for real under ``bash``, with stand-in ``sbatch``, ``scontrol``,
``scancel``, ``sinfo`` and ``squeue`` programs on the PATH and a throwaway HOME as the "remote" home directory
(the same approach as ``test_srun_boot_retry.py``). What the stand-ins do is driven by the test: a queue of job
states that advances each time the request naps, so a wait of minutes takes no time.

Wrong implementations these are written to reject: passing the scheduler command's own ``--time`` to the hold job;
resubmitting after a boot failure without excluding the node that failed; waiting for ever when the queue wait has
run out; forgetting to cancel the job when the request is abandoned.
"""

from __future__ import annotations

import shutil
import types

import pytest

from services.remote_config import RemoteHost
from services.remote_hold import (
    GrantedNode,
    HoldError,
    HoldQueueWaitSpent,
    HoldState,
    cancel_script,
    hold_paths,
    parse_partition_limit,
    StepTarget,
    parse_state,
    step_launcher,
    sbatch_options,
)
from services.remote_srun_retry import BOOT_RETRY_PAUSE_S

from tests._hold_cluster import HOST, Cluster as _Cluster, Script as _Script, granted_files as _gf

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

@pytest.fixture
def cluster(tmp_path):
    return _Cluster(tmp_path)


@pytest.fixture
def nodes():
    made: list[GrantedNode] = []
    yield made
    for node in made:
        node.release("test over")      # stops the heartbeat thread


def _node(cluster, nodes, sleep, **host_kw) -> tuple[GrantedNode, RemoteHost, list[str]]:
    host = RemoteHost(**{**HOST, **host_kw})
    lines: list[str] = []
    node = GrantedNode(host, cluster, log_fn=lines.append, sleep=sleep, clock=sleep.clock)
    nodes.append(node)
    return node, host, lines


def _granted_files(cluster, host, node="gpu-node-1", gpus="NVIDIA A10G") -> None:
    _gf(cluster, host, node, gpus)


def _opt(args: list[str], prefix: str) -> list[str]:
    return [a for a in args if a == prefix or a.startswith(prefix + "=")]


# ── the request ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_request_sends_sbatch_with_the_hosts_options_and_the_holds_own_time_limit(cluster, nodes):
    host = RemoteHost(**{**HOST, "granted_time_limit_h": 48})
    sleep = _Script(cluster, [
        ("PENDING", "Resources", ""),
        ("RUNNING", "None", "gpu-node-1"),
    ])
    sleep.steps.insert(1, lambda: _granted_files(cluster, host))
    node, _, lines = _node(cluster, nodes, sleep, granted_time_limit_h=48)
    state = node.request()

    assert state.phase in ("granted", "busy") and state.node == "gpu-node-1" and state.gpus == "NVIDIA A10G"
    (args,) = cluster.sbatch_calls()
    assert "--parsable" in args and "--job-name=allwell-hold" in args
    assert "--partition=gpu" in args and "--gres=gpu:1" in args and "--cpus-per-task=8" in args
    assert "--nodes=1" in args and "--ntasks=1" in args
    # The hold's own time limit (48 h), not the 4 h the scheduler command asks for one run.
    assert _opt(args, "--time") == ["--time=2-00:00:00"]
    assert not any("4:00:00" in a for a in args)
    assert args[-1].endswith("/hold.sh")
    # `--output ~/…` must reach sbatch expanded: Slurm does not expand `~`, so a single-quoted `--output=~/…` made the
    # log a path under the login shell's working directory that does not exist.
    out = args[args.index("--output") + 1]
    assert out.startswith("/") and out.endswith("/holds/" + hold_paths(host).dir.rsplit("/", 1)[1] + "/log"), out
    assert not any("~" in a for a in args), args
    # The job id was recorded, the script written, the app's heartbeat is there for the script to read.
    hold_dir = cluster.hold_dir(host)
    assert (hold_dir / "job").read_text(encoding="utf-8") == "4001"
    assert "_aw_end" in (hold_dir / "hold.sh").read_text(encoding="utf-8")
    assert (hold_dir / "heartbeat").exists()
    assert any("is granted" in line and "gpu-node-1" in line for line in lines)


def test_the_partition_limit_lowers_the_time_limit_and_infinite_does_not(cluster, nodes):
    host = RemoteHost(**HOST)
    for cap, expected in (("12:00:00\n", "--time=12:00:00"), ("infinite\n", "--time=1-00:00:00")):
        (cluster.fake / "sinfo.out").write_text(cap, encoding="utf-8")
        for p in cluster.fake.glob("sbatch.*.args"):
            p.unlink()
        (cluster.fake / "next_id").unlink(missing_ok=True)       # a fresh cluster each time round
        sleep = _Script(cluster, [("RUNNING", "None", "n1")])
        sleep.steps.insert(0, lambda: _granted_files(cluster, host))
        node, _, lines = _node(cluster, nodes, sleep)
        node.request()
        (args,) = cluster.sbatch_calls()
        assert _opt(args, "--time") == [expected]
        assert any("lowered" in line for line in lines) == (cap != "infinite\n")
        node.release("next case")
        (cluster.hold_dir(host) / "job").unlink(missing_ok=True)


def test_the_default_partition_is_asked_about_when_the_command_names_none(cluster, nodes):
    (cluster.fake / "sinfo.out").write_text("gpu* 6:00:00\n", encoding="utf-8")
    host = RemoteHost(**{**HOST, "compute_launcher": "srun --gres=gpu:1"})
    sleep = _Script(cluster, [lambda: _granted_files(cluster, host), ("RUNNING", "None", "n1")])
    node, _, _ = _node(cluster, nodes, sleep, compute_launcher="srun --gres=gpu:1")
    node.request()
    assert _opt(cluster.sbatch_calls()[0], "--time") == ["--time=06:00:00"]


def test_a_node_that_waits_past_the_max_queue_wait_is_cancelled_and_reported(cluster, nodes):
    """Wrong implementation: waiting for ever (the stand-in sleep fails the test after 80 naps)."""
    host = RemoteHost(**{**HOST, "queue_wait_timeout_min": 1})
    sleep = _Script(cluster, [])
    node, _, _ = _node(cluster, nodes, sleep, queue_wait_timeout_min=1)
    with pytest.raises(HoldQueueWaitSpent) as exc:
        node.request()
    assert "within 1 min" in str(exc.value) and "Max queue wait" in str(exc.value)
    assert any("4001" in line for line in cluster.scancels()), "the queued job must be cancelled"
    assert sum(sleep.naps) >= 60
    assert (cluster.hold_dir(host) / "release").exists()


@pytest.mark.parametrize("raised_to, words", [(10, "10 min"), (0, "no limit")])
def test_raising_the_max_queue_wait_while_the_node_is_queued_keeps_the_job_in_the_queue(
        cluster, nodes, tmp_path, monkeypatch, raised_to, words):
    """The Max queue wait is the app's alone — Slurm is never told it — so the request's wait reads it again on every
    poll, from ``remotes.toml`` as Manage Remotes' Save writes it (``write_remote``), and a user who raises it, or sets
    it to no limit, while the node is still queued keeps the job's place in the queue.

    Wrong implementation: reading the limit once when the request is made — the edit reaches only the next request,
    the job is cancelled at the old minute (``HoldQueueWaitSpent``), and the only way to wait longer is to queue again
    at the back."""
    from dataclasses import replace

    from services.remote_config import write_remote

    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    host = RemoteHost(**{**HOST, "queue_wait_timeout_min": 1})
    write_remote(host)
    pending = ("PENDING", "Priority", "")
    sleep = _Script(cluster, [
        pending, pending,                                               # 30 s of the 1 min
        lambda: write_remote(replace(host, queue_wait_timeout_min=raised_to)),
        *[pending] * 5,                                                 # on to 2 min: past the old limit
        lambda: _granted_files(cluster, host),
        ("RUNNING", "None", "gpu-node-1"),
    ])
    node = GrantedNode(host, cluster, log_fn=(lines := []).append, sleep=sleep, clock=sleep.clock)
    nodes.append(node)

    state = node.request()

    assert state.phase in ("granted", "busy") and state.node == "gpu-node-1"
    assert sleep.now >= 120, "the wait must have run past the limit it was requested with"
    assert len(cluster.sbatch_calls()) == 1, "the job was queued once and kept its place"
    assert cluster.scancels() == [], "nothing was cancelled"
    said = [ln for ln in lines if "Max queue wait is now" in ln]
    assert said == [f"[remote] granted node: Max queue wait is now {words} (was 1 min); job 4001 has waited 0 min, "
                    "and it keeps its place in the queue.\n"], said


def test_lowering_the_max_queue_wait_below_the_time_already_waited_ends_the_request_at_the_next_poll(
        cluster, nodes, tmp_path, monkeypatch):
    """The limit still counts from the request: lowered below the time already waited, it ends the wait at once and
    cancels the job. Wrong implementation: reading the limit once (here, no limit) — the request waits for ever, which
    the stand-in sleep fails after 80 naps."""
    from dataclasses import replace

    from services.remote_config import write_remote

    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    host = RemoteHost(**{**HOST, "queue_wait_timeout_min": 0})
    write_remote(host)
    pending = ("PENDING", "Priority", "")
    sleep = _Script(cluster, [*[pending] * 6, lambda: write_remote(replace(host, queue_wait_timeout_min=1))])
    node = GrantedNode(host, cluster, log_fn=(lines := []).append, sleep=sleep, clock=sleep.clock)
    nodes.append(node)

    with pytest.raises(HoldQueueWaitSpent) as exc:
        node.request()

    assert "within 1 min" in str(exc.value)
    assert sleep.now == 105, "ended at the poll after the edit, not later"
    assert any("4001" in line for line in cluster.scancels()), "the queued job must be cancelled"
    assert any("Max queue wait is now 1 min (was no limit)" in ln and "the request ends now" in ln for ln in lines)


def test_a_max_queue_wait_saved_for_another_address_is_not_this_requests(cluster, nodes):
    """A host saved under the same name with another address is another machine's setting; the request keeps the
    limit it last saw. Wrong implementation: adopting it — here, no limit, and the request waits for ever."""
    host = RemoteHost(**{**HOST, "queue_wait_timeout_min": 1})
    elsewhere = RemoteHost(**{**HOST, "ssh_alias": "other-login", "queue_wait_timeout_min": 0})
    sleep = _Script(cluster, [])
    node = GrantedNode(host, cluster, log_fn=lambda _l: None, sleep=sleep, clock=sleep.clock,
                       saved_host=lambda: elsewhere)
    nodes.append(node)
    with pytest.raises(HoldQueueWaitSpent):
        node.request()
    assert cluster.scancels()


def test_a_node_that_fails_to_boot_is_not_asked_for_again(cluster, nodes):
    """Wrong implementation: resubmitting the same request, which Slurm may well give the same dead node."""
    host = RemoteHost(**{**HOST, "compute_launcher": HOST["compute_launcher"] + " --exclude=slow1"})
    sleep = _Script(cluster, [])

    def second_job_runs():
        cluster.set_job(4002, "RUNNING", "None", "gpu-node-2")
        _granted_files(cluster, host, node="gpu-node-2")

    # The first job's node never comes up; the retry's job (4002) is queued, then runs.
    sleep.steps = [("CONFIGURING", "None", "dead-1"), ("BOOT_FAIL", "None", "dead-1"), lambda: None,
                   second_job_runs]
    node, _, lines = _node(cluster, nodes, sleep, compute_launcher=HOST["compute_launcher"] + " --exclude=slow1")
    state = node.request()
    first, second = cluster.sbatch_calls()
    assert _opt(first, "--exclude") == ["--exclude=slow1"]
    assert _opt(second, "--exclude") == ["--exclude=slow1,dead-1"]          # the user's, and the one that failed
    assert state.node == "gpu-node-2"
    assert BOOT_RETRY_PAUSE_S in sleep.naps
    assert any("dead-1 failed to boot" in line for line in lines)


def test_an_option_the_scheduler_refuses_is_shown_in_the_schedulers_words(cluster, nodes):
    (cluster.fake / "sbatch.refuse").touch()
    node, host, _ = _node(cluster, nodes, _Script(cluster, []))
    with pytest.raises(HoldError, match="Requested node configuration is not available"):
        node.request()


def test_an_answer_that_is_no_job_id_ends_the_request(cluster, nodes):
    """Polled, it would be refused at every look, and the wait has no end of its own."""
    (cluster.fake / "next_id").write_text("welcome", encoding="utf-8")
    node, _, _ = _node(cluster, nodes, _Script(cluster, []))
    with pytest.raises(HoldError, match="^the scheduler's answer to the request is not a job id: 'welcome'$"):
        node.request()


def test_a_request_abandoned_while_queued_cancels_the_job_and_leaves_the_release_marker(cluster, nodes):
    """Wrong implementation: leaving the queued job to be granted a node nobody wants."""
    host = RemoteHost(**HOST)
    holder: dict = {}
    sleep = _Script(cluster, [lambda: None, lambda: holder["node"].release("the user pressed Release")])
    node, _, _ = _node(cluster, nodes, sleep)
    holder["node"] = node
    with pytest.raises(HoldError, match="cancelled"):
        node.request()
    assert any("4001" in line for line in cluster.scancels())
    assert (cluster.hold_dir(host) / "release").exists()


def test_a_second_request_is_refused_while_a_node_is_live(cluster, nodes):
    host = RemoteHost(**HOST)
    sleep = _Script(cluster, [lambda: _granted_files(cluster, host), ("RUNNING", "None", "n1")])
    first, _, _ = _node(cluster, nodes, sleep)
    first.request()
    second, _, _ = _node(cluster, nodes, _Script(cluster, []))
    with pytest.raises(HoldError, match="already"):
        second.request()
    assert len(cluster.sbatch_calls()) == 1


def test_a_stale_hold_directory_is_cleared_before_a_new_request(cluster, nodes):
    host = RemoteHost(**HOST)
    d = cluster.hold_dir(host)
    d.mkdir(parents=True)
    for name in ("ended", "granted", "release", "busy", "status"):
        (d / name).write_text("old\n", encoding="utf-8")
    sleep = _Script(cluster, [lambda: _granted_files(cluster, host), ("RUNNING", "None", "n1")])
    node, _, _ = _node(cluster, nodes, sleep)
    state = node.request()
    assert state.phase in ("granted", "busy")
    assert not (d / "ended").exists() and not (d / "release").exists() and not (d / "busy").exists()


# ── release ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_release_asks_the_script_to_end_and_cancels_only_this_users_job(cluster, nodes):
    host = RemoteHost(**HOST)
    d = cluster.hold_dir(host)
    d.mkdir(parents=True)
    (d / "job").write_text("4001", encoding="utf-8")
    cluster.set_job(4001, "RUNNING", "None", "n1")
    node, _, lines = _node(cluster, nodes, _Script(cluster, []))
    node.release("test")
    assert (d / "release").exists()
    assert any("-u" in line and "4001" in line for line in cluster.scancels())
    assert any("released" in line for line in lines)


def test_release_leaves_a_job_that_belongs_to_someone_else(cluster, nodes):
    host = RemoteHost(**HOST)
    d = cluster.hold_dir(host)
    d.mkdir(parents=True)
    (d / "job").write_text("4001", encoding="utf-8")
    cluster.set_job(4001, "RUNNING", "None", "n1")
    (cluster.fake / "squeue.owner").write_text("somebody-else\n", encoding="utf-8")
    node, _, lines = _node(cluster, nodes, _Script(cluster, []))
    node.release("test")
    assert cluster.scancels() == []
    assert any("belongs to another user" in line for line in lines)


def test_the_cancel_script_does_nothing_when_there_is_no_hold(cluster):
    host = RemoteHost(**HOST)
    result = cluster._ssh_script(cancel_script(hold_paths(host)), check=False)
    assert result.returncode == 0 and cluster.scancels() == []


# ── reading the state ─────────────────────────────────────────────────────────────────────────────────────────────

def _state_text(job="4001", scontrol="", granted="", status="", ended=""):
    return (f"##job\n{job}\n##scontrol\n{scontrol}\n##granted\n{granted}\n##status\n{status}\n##ended\n{ended}\n")


GRANTED = "node=n1\ngpus=NVIDIA A10G\ncpus=8\ngranted_at=1000\nlimit_s=86400\njob=4001"


@pytest.mark.parametrize("text, phase", [
    (_state_text(job=""), "none"),
    (_state_text(scontrol="JobId=4001 JobState=PENDING Reason=Resources NodeList=(null)"), "queued"),
    (_state_text(scontrol="JobId=4001 JobState=CONFIGURING Reason=None NodeList=n1"), "starting"),
    (_state_text(scontrol="JobId=4001 JobState=RUNNING Reason=None NodeList=n1"), "starting"),   # script not started
    (_state_text(scontrol="JobId=4001 JobState=RUNNING Reason=None NodeList=n1", granted=GRANTED,
                 status="state=idle\nidle_s=7"), "granted"),
    (_state_text(scontrol="JobId=4001 JobState=RUNNING Reason=None NodeList=n1", granted=GRANTED,
                 status="state=busy\nidle_s=0"), "busy"),
    (_state_text(scontrol="JobId=4001 JobState=RUNNING Reason=None NodeList=n1", granted=GRANTED,
                 ended="idle 30 min"), "ended"),
    (_state_text(scontrol="JobId=4001 JobState=TIMEOUT Reason=TimeLimit NodeList=n1", granted=GRANTED), "ended"),
    (_state_text(scontrol="slurm_load_jobs error: Invalid job id specified"), "ended"),   # the scheduler forgot the job
    # It did not answer: that says nothing about the job, and is not "ended".
    (_state_text(scontrol=""), "unknown"),
    (_state_text(scontrol="slurm_load_jobs error: Socket timed out on send/recv operation", granted=GRANTED), "unknown"),
])
def test_the_phase_is_read_from_the_schedulers_state_and_the_hold_files(text, phase):
    assert parse_state(text).phase == phase


@pytest.mark.parametrize("job", ["4001$(touch made)", "4001|.*", "4001 4002", "-1", "4001.2", "\u0664"])
def test_a_job_id_that_is_not_a_number_is_refused_where_it_is_read(job):
    """It goes into a ``grep`` pattern inside double quotes, ``squeue --jobs=`` and ``srun --jobid=``."""
    text = _state_text(job=job, scontrol="JobId=4001 JobState=RUNNING Reason=None NodeList=n1")
    with pytest.raises(HoldError, match="the job id recorded for this host's granted node is not a number") as said:
        parse_state(text)
    assert repr(job) in str(said.value)


def test_the_granted_details_are_read_and_an_ended_reason_wins_over_the_schedulers_state():
    s = parse_state(_state_text(scontrol="JobId=4001 JobState=RUNNING Reason=None NodeList=n1", granted=GRANTED,
                                status="state=idle\nidle_s=7"))
    assert (s.node, s.gpus, s.cpus, s.granted_at, s.limit_s, s.idle_s, s.job_id) == (
        "n1", "NVIDIA A10G", "8", 1000, 86400, 7, "4001")
    assert s.live
    ended = parse_state(_state_text(scontrol="JobId=4001 JobState=COMPLETED Reason=None NodeList=n1",
                                    granted=GRANTED, ended="idle 30 min"))
    assert ended.ended_reason == "idle 30 min" and not ended.live
    assert parse_state(_state_text(scontrol="JobId=4001 JobState=TIMEOUT Reason=None NodeList=n1")
                       ).ended_reason == "the scheduler ended the job (TIMEOUT)"
    assert HoldState().phase == "none"


# ── the options ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_sbatch_options_keep_the_resources_and_drop_what_belongs_to_one_run():
    options, excluded, partition = sbatch_options(
        "srun --partition=gpu --gres=gpu:1 -n 4 -c 2 --mem=64G --time=4:00:00 -o run.log --pty --exclude=bad1 "
        "--exclusive --some-new-option=x")
    assert partition == "gpu" and excluded == ["bad1"]
    assert options == ["--partition=gpu", "--gres=gpu:1", "--mem=64G", "--exclusive", "--some-new-option=x",
                       "--cpus-per-task=8", "--nodes=1", "--ntasks=1"]
    assert not any(o.startswith(("--time", "-t", "-o", "--output", "--pty")) for o in options)


def test_a_scheduler_command_that_is_not_srun_cannot_request_a_node():
    with pytest.raises(HoldError, match="srun"):
        sbatch_options("sbatch --wrap=foo")


@pytest.mark.parametrize("text, seconds", [("infinite", None), ("UNLIMITED", None), ("", None), ("n/a", None),
                                           ("12:00:00", 43200), ("2-00:00:00", 172800), ("30:00", 1800)])
def test_a_partition_limit_is_seconds_or_none(text, seconds):
    assert parse_partition_limit(text) == seconds


@pytest.mark.parametrize("scontrol, gres", [
    ("TresPerJob=gres/gpu:2", "gpu:2"),                  # sbatch --gpus=2
    ("TresPerTask=gres/gpu:1", "gpu:1"),                 # --gpus-per-task=1
    ("TresPerNode=gres/gpu:1 TresPerJob=gres/gpu:4", "gpu:1"),     # per-node wins
    ("TresPerTask=cpu=8", ""),                           # --cpus-per-task=8 on Slurm 23.11+: not a GRES
    ("TresPerTask=cpu=8,gres/gpu:1", "gpu:1"),           # --cpus-per-task with --gpus-per-task
    ("TresPerNode=cpu=4 TresPerTask=gres/gpu:1", "gpu:1"),         # a field with no GRES is passed over
])
def test_a_gpu_asked_for_any_way_is_asked_for_again_by_the_step(scontrol, gres):
    """Wrong implementation: reading only TresPerNode. A step does not inherit the GPU on Slurm 21.08+, so it would run
    the pipeline on the CPU and say nothing."""
    state = parse_state(_state_text(scontrol=f"JobId=4001 JobState=RUNNING Reason=None NodeList=n1 {scontrol}",
                                    granted=GRANTED))
    assert state.gres == gres


def test_a_cpu_only_granted_node_launches_its_step_with_no_gres():
    """Wrong implementation: ``TresPerTask=cpu=8`` taken whole as GRES, which made every step on a CPU-only granted
    node launch with ``--gres=cpu=8`` — rejected by srun (review tracker N15)."""
    state = parse_state(_state_text(scontrol="JobId=4001 JobState=RUNNING Reason=None NodeList=n1 NumCPUs=8 "
                                             "TresPerTask=cpu=8", granted=GRANTED))
    launcher = step_launcher(StepTarget.from_state(state))
    assert "--gres" not in launcher and "--jobid=4001" in launcher


def test_a_scheduler_that_did_not_answer_is_neither_ended_nor_a_reason_to_request_another(cluster, nodes):
    """Wrong implementation: "no answer" read as "the job is gone", which let a second node be requested beside a live
    one and orphaned the first."""
    host = RemoteHost(**HOST)
    d = cluster.hold_dir(host)
    d.mkdir(parents=True)
    (d / "job").write_text("4001", encoding="utf-8")
    cluster.set_job(4001, "RUNNING", "None", "n1")
    (cluster.fake / "scontrol.down").touch()
    node, _, _ = _node(cluster, nodes, _Script(cluster, []))
    assert node.state().phase == "unknown" and node.state().live
    with pytest.raises(HoldError, match="did not answer"):
        node.request()
    assert cluster.sbatch_calls() == []


def test_srun_s_unbuffered_flag_is_not_passed_to_sbatch_where_it_means_usage():
    options, _, _ = sbatch_options("srun -u --unbuffered --partition=gpu")
    assert "-u" not in options and "--unbuffered" not in options and "--partition=gpu" in options


def test_release_acts_only_on_the_job_it_asked_for(cluster, nodes):
    """The hold directory is shared by every window. Wrong implementation: releasing whatever job the directory names
    now, which cancelled the node another window had requested since."""
    host = RemoteHost(**HOST)
    d = cluster.hold_dir(host)
    d.mkdir(parents=True)
    (d / "job").write_text("4009", encoding="utf-8")          # another window's node
    cluster.set_job(4009, "RUNNING", "None", "n9")
    node, _, lines = _node(cluster, nodes, _Script(cluster, []))
    node.owned, node.job_id = True, "4001"                     # this window's, long since released
    node.release("quitting")
    assert cluster.scancels() == [] and not (d / "release").exists()
    assert any("no longer the one this window asked for" in line for line in lines)
    assert node.owned is False and node.job_id == ""


def test_a_node_found_after_one_was_released_is_not_owned(cluster, nodes):
    host = RemoteHost(**HOST)
    d = cluster.hold_dir(host)
    d.mkdir(parents=True)
    (d / "job").write_text("4009", encoding="utf-8")
    cluster.set_job(4009, "RUNNING", "None", "n9")
    _gf(cluster, host, "n9", "NVIDIA A10G", job=4009)
    node, _, _ = _node(cluster, nodes, _Script(cluster, []))
    node.owned, node.job_id = True, "4001"
    node.attach()
    assert node.owned is False and node.job_id == "4009"


# ── the record of what was sent and heard (Show log) ──────────────────────────────────────────────────────────────

def test_a_request_leaves_a_record_of_the_sbatch_sent_and_each_change_the_scheduler_reported(cluster, nodes):
    """Wrong implementation: no record, so a queued request that is slow or refused can only be diagnosed by logging
    into the cluster."""
    host = RemoteHost(**HOST)
    sleep = _Script(cluster, [
        ("PENDING", "Resources", ""),
        ("PENDING", "Resources", ""),                              # the same again: one line, not two
        ("PENDING", "ReqNodeNotAvail", ""),
        lambda: (cluster.set_job(4001, "RUNNING", "None", "gpu-node-1"), _gf(cluster, host, "gpu-node-1", "NVIDIA A10G")),
    ])
    node, _, _ = _node(cluster, nodes, sleep)
    node.request()
    record = "\n".join(node.transcript.lines())
    assert "sbatch --partition=gpu --gres=gpu:1 --cpus-per-task=8 --nodes=1 --ntasks=1 --time=1-00:00:00  →  job 4001" in record
    assert record.count("scheduler state PENDING · reason Resources") == 1
    assert "scheduler state PENDING · reason ReqNodeNotAvail" in record
    assert "node gpu-node-1 · → granted" in record
    # In the order it happened.
    assert record.index("sbatch ") < record.index("Resources") < record.index("ReqNodeNotAvail") < record.index("→ granted")


def test_a_refused_request_is_in_the_record_with_the_schedulers_words(cluster, nodes):
    (cluster.fake / "sbatch.refuse").touch()
    node, _, _ = _node(cluster, nodes, _Script(cluster, []))
    with pytest.raises(HoldError):
        node.request()
    record = "\n".join(node.transcript.lines())
    assert "Requested node configuration is not available" in record
    assert "the request did not complete" in record
    # The sbatch that was refused, with what it asked for: the record promises "the sbatch that was sent".
    sent = [line for line in node.transcript.lines() if "sbatch " in line and "refused" in line]
    assert sent and "--time=" in sent[0], record


def test_release_and_the_runs_own_lines_are_in_the_record_too(cluster, nodes):
    host = RemoteHost(**HOST)
    d = cluster.hold_dir(host)
    d.mkdir(parents=True)
    (d / "job").write_text("4001", encoding="utf-8")
    cluster.set_job(4001, "RUNNING", "None", "n1")
    node, _, _ = _node(cluster, nodes, _Script(cluster, []))
    node.job_id = "4001"
    node.release("released from Manage Remotes")
    assert any("released — released from Manage Remotes" in line for line in node.transcript.lines())


def test_an_answer_that_was_not_ok_is_recorded_once_however_often_the_poll_repeats_it(cluster, nodes, monkeypatch):
    node, _, _ = _node(cluster, nodes, _Script(cluster, []))
    monkeypatch.setattr(cluster, "_ssh_script", lambda script, *, check, timeout_s=60: types.SimpleNamespace(
        returncode=255, stdout="", stderr="ssh: connect to host login port 22: Connection timed out\n"))
    for _ in range(3):
        with pytest.raises(HoldError):
            node.state()
    lines = [ln for ln in node.transcript.lines() if "not ok" in ln]
    assert len(lines) == 1 and "exit 255" in lines[0] and "Connection timed out" in lines[0]


def test_the_hold_log_keeps_the_newest_lines_and_tells_a_subscriber_until_it_stops():
    from services.remote_hold import HoldLog

    log = HoldLog(limit=3)
    heard: list[str] = []
    stop = log.subscribe(heard.append)
    for word in ("a", "b", "c", "d"):
        log.add(word)
    assert [ln[10:] for ln in log.lines()] == ["b", "c", "d"]                 # (after the 8-char time and two spaces)
    assert [ln[10:] for ln in heard] == ["a", "b", "c", "d"]
    stop()
    log.add("e")
    assert len(heard) == 4
    log.add("line one\nline two")
    assert [ln[10:] for ln in log.lines()][-2:] == ["line one", "line two"]


def test_the_cluster_side_log_shows_the_hold_jobs_output_why_it_ended_and_the_schedulers_record(cluster, nodes):
    """Wrong implementation: reading only the file the job writes, which says nothing for a job that never started."""
    host = RemoteHost(**HOST)
    d = cluster.hold_dir(host)
    d.mkdir(parents=True)
    (d / "job").write_text("4001", encoding="utf-8")
    (d / "log").write_text("[remote] scheduler: allocation granted — job 4001 on gpu-node-1\n", encoding="utf-8")
    (d / "ended").write_text("idle 30 min\n", encoding="utf-8")
    cluster.set_job(4001, "COMPLETED", "None", "gpu-node-1")
    node, _, _ = _node(cluster, nodes, _Script(cluster, []))
    text = node.read_remote_log()
    assert "allocation granted — job 4001 on gpu-node-1" in text
    assert "=== why it ended ===\nidle 30 min" in text
    assert "JobState=COMPLETED" in text and "record of job 4001" in text


def test_the_cluster_side_log_of_a_host_with_no_hold_says_so_instead_of_failing(cluster, nodes):
    node, _, _ = _node(cluster, nodes, _Script(cluster, []))
    text = node.read_remote_log()
    assert "(none yet)" in text and "(it has not ended)" in text and "(no job recorded)" in text


def test_a_host_that_does_not_answer_is_an_error_not_an_empty_log(cluster, nodes, monkeypatch):
    node, _, _ = _node(cluster, nodes, _Script(cluster, []))
    monkeypatch.setattr(cluster, "_ssh_script", lambda script, *, check, timeout_s=60: types.SimpleNamespace(
        returncode=255, stdout="", stderr="ssh: connect to host login port 22: Connection timed out\n"))
    with pytest.raises(HoldError, match="could not read the hold job's log.*Connection timed out"):
        node.read_remote_log()


def test_an_answer_that_is_no_job_id_leaves_no_record_to_refuse_the_next_request(cluster, nodes):
    """Wrong implementation: leaving ``welcome`` in ``job``, which every later look refuses until a person deletes it."""
    (cluster.fake / "next_id").write_text("welcome", encoding="utf-8")
    node, host, lines = _node(cluster, nodes, _Script(cluster, []))
    with pytest.raises(HoldError, match="is not a job id"):
        node.request()
    assert not (cluster.hold_dir(host) / "job").exists()
    assert node.state().phase == "none"
    assert not any("could not remove" in line for line in lines)


@pytest.mark.parametrize("recorded, stays", [("4002", True), ("wel come", False), ("12a", False)])
def test_only_a_record_that_is_not_a_number_is_forgotten(cluster, nodes, recorded, stays):
    """A number written since is another window's job."""
    node, host, _ = _node(cluster, nodes, _Script(cluster, []))
    cluster.hold_dir(host).mkdir(parents=True)
    (cluster.hold_dir(host) / "job").write_text(recorded, encoding="utf-8")
    node._forget_answer()
    assert (cluster.hold_dir(host) / "job").exists() is stays


def test_a_record_that_cannot_be_removed_is_named(cluster, nodes, monkeypatch):
    node, host, lines = _node(cluster, nodes, _Script(cluster, []))
    monkeypatch.setattr(node, "_script", lambda script, **kw: types.SimpleNamespace(returncode=255, stdout="", stderr=""))
    node._forget_answer()
    assert lines == [f"[remote] granted node: WARN could not remove the record of that answer ({node.paths.job}); "
                     "delete it before asking again.\n"]


def test_a_record_that_is_not_a_number_is_named_by_its_path(cluster, nodes):
    node, host, _ = _node(cluster, nodes, _Script(cluster, []))
    cluster.hold_dir(host).mkdir(parents=True)
    (cluster.hold_dir(host) / "job").write_text("welcome", encoding="utf-8")
    with pytest.raises(HoldError) as said:
        node.state()
    assert str(said.value) == (
        "the job id recorded for this host's granted node is not a number: 'welcome'. Delete that record on the host "
        f"(the file {node.paths.job}) if no node is held.")
    assert node.paths.job.endswith("/job") and node.paths.job.startswith(host.remote_staging_dir)


@pytest.mark.parametrize("printed", ["welcome\n4002", "4002\nsubmitted"])
def test_a_notice_printed_beside_the_job_id_keeps_the_record(cluster, nodes, printed):
    """A wrapper's notice around the id: the record is all that says a job was submitted, so it stays, and no second
    node is asked for over it."""
    (cluster.fake / "next_id").write_text(printed, encoding="utf-8")
    node, host, _ = _node(cluster, nodes, _Script(cluster, []))
    record = cluster.hold_dir(host) / "job"
    with pytest.raises(HoldError) as said:
        node.request()
    end = " If the job is still queued or running, end it with `scancel 4002` on the host."
    assert str(said.value) == (
        f"the scheduler's answer to the request is not a job id: {printed!r}. It holds a number, so a job may "
        f"be queued; its record is kept on the host (the file {node.paths.job}).{end}")
    assert record.read_text(encoding="utf-8") == printed
    with pytest.raises(HoldError) as again:
        node.state()
    assert str(again.value) == (
        f"the job id recorded for this host's granted node is not a number: {printed!r}. Delete that record on the "
        f"host (the file {node.paths.job}) if no node is held.{end}")


def _end(job):
    return f" If the job is still queued or running, end it with `scancel {job}` on the host."


_UNSURE = (" Which number in it is the job is not certain, so none is given here: find the job named allwell-hold with "
           "`squeue -u $USER` on the host and end it with `scancel <number>`.")


@pytest.mark.parametrize("printed, end", [
    ("Submitted batch job 4002", _end(4002)),
    ("Maintenance on 2026-12-31\nSubmitted batch job 4002", _end(4002)),
    ("Submitted batch job 4002 on cluster c1", _end(4002)),
    ("welcome\n 4002;c1 \nbye", _end(4002)),
    ("2 days until maintenance; save your work\n4002;c1", _UNSURE),
    ("Jobs running:\n12\nyour job 4002 is queued", _UNSURE),
    ("submitted batch job 4002\n12", _UNSURE),
    ("Previous: Submitted batch job 77\nnow 4002", _UNSURE),
    ("2026; maintenance on 5 Jan\nqueued: 4002", _UNSURE),
    ("2026; maintenance", _UNSURE),
    ("Submitted batch job 4002_1", _UNSURE),
    ("queued as job4002", _UNSURE),
    ("Maintenance on 2026-12-31: queued as 4002", _UNSURE),
    ("queued as 4002", _UNSURE),
    ("1234\nSubmitted batch job 4002", _UNSURE),
    ("17\n4002", _UNSURE),
], ids=["sbatch's sentence", "a date before it", "sbatch's sentence with a cluster",
        "an id line among words", "a ; and a number before the id", "a count alone on a line", "a sentence in lower case",
        "an earlier job's sentence", "a year and a ; first", "a year and a ; on one line", "an array's id",
        "a number in a word", "a date and no sentence", "one number, no form",
        "two forms that disagree", "two bare lines"])
def test_a_number_anywhere_keeps_the_record_and_only_a_certain_one_is_given(cluster, nodes, printed, end):
    (cluster.fake / "answer").write_text(printed, encoding="utf-8")
    node, host, lines = _node(cluster, nodes, _Script(cluster, []))
    with pytest.raises(HoldError) as said:
        node.request()
    assert str(said.value) == (
        f"the scheduler's answer to the request is not a job id: {printed!r}. It holds a number, so a job may "
        f"be queued; its record is kept on the host (the file {node.paths.job}).{end}")
    assert (cluster.hold_dir(host) / "job").read_text(encoding="utf-8") == printed
    assert not (cluster.fake / "scancel.log").exists(), "words that are no job id were given to scancel"
    assert not any("released" in line or "could not" in line for line in lines), lines
    assert node.last_state is None, "the record was read again for a node the header could show"


def test_a_job_whose_id_is_not_known_is_still_told_to_end(cluster, nodes):
    """Nothing can be passed to ``scancel``, so the release marker is all that ends the queued job once it starts."""
    node, host, _ = _node(cluster, nodes, _Script(cluster, []))
    d = cluster.hold_dir(host)
    d.mkdir(parents=True)
    (d / "job").write_text("queued as 4002", encoding="utf-8")
    node.release("quitting")
    assert (d / "release").exists() and cluster.scancels() == []


def test_a_cluster_name_after_the_id_is_not_recorded(cluster, nodes):
    """``--parsable`` prints ``id;cluster``; the record and the answer are the id alone."""
    from services.remote_hold import prepare_script, submit_script

    (cluster.fake / "answer").write_text("4002;c1", encoding="utf-8")
    node, host, _ = _node(cluster, nodes, _Script(cluster, []))
    cluster._ssh_script(prepare_script(node.paths), check=True)
    sent = cluster._ssh_script(submit_script(node.paths, "#!/bin/sh\n", [], limit_s=60), check=True)
    assert sent.stdout == "4002\n"
    assert (cluster.hold_dir(host) / "job").read_text(encoding="utf-8") == "4002"
