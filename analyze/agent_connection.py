"""Testing a saved connection, for an AI agent: the three tests of Manage Remotes, without the window.

=============  ================================================================================================
``ssh``        *Test* of the list: whether the host lets All-Well in (``ssh_key_setup.probe_ssh_connection``)
``scheduler``  *Test* of the scheduler command: a job that only looks at where it landed, launched as a run is
``node``       *Test the node*: the same look, as a step on the node that is kept between runs
=============  ================================================================================================

None changes anything on the host. The first is an answer. The other two may wait in the cluster's queue, longer than a client
waits for a call, so each is a job (``agent/jobs.py``), given up after a while. What the launch prints is not passed on, only
what the test found and, of one that failed, its last lines without the account the scheduler command names.
"""

from __future__ import annotations

import shlex
import threading
import time

from agent import jobs
from agent.job_process import Job, Stopped
from agent.protocol import Refused, TestConnection
from analyze import agent_node
from analyze.agent_run import _WANTS_A_PERSON, _check_sign_in, _needs_sign_in, _saved, _target, need_connection
from services.job_lanes import WATCH
from services.remote_config import RemoteHost, left_out_refusal
from services.remote_hold import StepTarget, srun_program, step_launcher
from services.remote_srun_retry import ALLOCATION_GRANTED, _take_option
from services.scheduler_probe import ProbeRun, summarize
from services.ssh_key_setup import probe_ssh_connection

KIND = "connection-test"
#: How long a test may take, the wait in the cluster's queue included, before it is given up.
LIMIT_S = 60 * 60.0
_LOOK_EVERY_S = 0.5
_IF_IT_STOPS = "Nothing was changed on the host. Test the connection again if the person still wants to know."


def test(asked: TestConnection) -> dict:
    """What the ssh test found, or the job that does one of the others."""
    saved = _saved()
    need_connection(asked.run_on, saved)
    host = saved[asked.run_on]
    if asked.test == "ssh":
        passed, why = probe_ssh_connection(host.ssh_alias, host.ssh_key_path)
        if not passed and _WANTS_A_PERSON.search(why):
            raise Refused(_needs_sign_in(host))
        return {"run_on": _target(host), "test": "ssh", "passed": passed,
                "said": [f"{host.ssh_alias} responded." if passed else why]}
    _check_sign_in(host)
    _probe(host, asked.test)            # refused now rather than in the job
    what = "scheduler" if asked.test == "scheduler" else "kept node"
    return jobs.start(KIND, {"run_on": host.name, "test": asked.test}, writes=None, lane=WATCH, brief=True,
                      title=f"Test the {what} of {host.name}", if_it_stops=_IF_IT_STOPS)


def _probe(host: RemoteHost, which: str) -> ProbeRun:
    if not host.compute_launcher.strip():
        raise Refused(f"{host.name} has no scheduler: runs there start over ssh alone. Its test is ssh.")
    launcher = None
    if which == "node":
        state = agent_node._state(agent_node._quiet(agent_node._host(host.name)))
        if state.phase not in ("granted", "busy"):
            raise Refused(f"{host.name} has no node to test: {state.phase}. The test scheduler asks the cluster for one of its own.")
        launcher = step_launcher(StepTarget.from_state(state), srun=srun_program(host.launch_command))
    try:
        return ProbeRun(host, launcher=launcher)
    except ValueError as exc:
        raise Refused(f"The scheduler command of {host.name} cannot be used as it is, for a run neither. The person can correct it in "
                      f"Manage Remotes. {_without_the_account(host, str(exc))}") from exc


def _without_the_account(host: RemoteHost, text: str) -> str:
    try:
        named = _take_option(shlex.split(host.compute_launcher), "-A", "--account")[1]
    except ValueError:
        return ""               # a command that cannot be read cannot be searched for what may not be told
    text = text.replace(host.compute_launcher, "(the scheduler command)").replace(host.launch_command, "(the scheduler command)")
    for account in filter(None, named):
        text = text.replace(account, "(the account)")
    return text


def run(instructions: dict, job: Job) -> dict:
    """The job: launch the test, follow it, and say what it found."""
    host = _saved().get(instructions["run_on"])
    if host is None:
        why = left_out_refusal(instructions["run_on"])
        raise Refused(why or f"There is no saved connection {instructions['run_on']} any more.")
    probe, ended = _probe(host, instructions["test"]), []
    job.progress(stage="Waiting for the scheduler to grant a node")

    def heard(line: str) -> None:
        if ALLOCATION_GRANTED in line:
            job.progress(stage="Running on the node")

    def work() -> None:
        try:
            ended.append(probe.run(heard))
        except Exception as exc:
            ended.append(exc)

    launched, until = threading.Thread(target=work, daemon=True, name="aw-connection-test"), time.monotonic() + LIMIT_S
    launched.start()
    while launched.is_alive():
        stopped = job.stop_asked()
        if stopped or time.monotonic() > until:
            probe.cancel()              # its session ends, and with it what it asked the scheduler for
            launched.join(30)
            raise Stopped("The test was given up" + (", as asked." if stopped else f": it had not ended after {LIMIT_S / 60:.0f} minutes."))
        launched.join(_LOOK_EVERY_S)
    if isinstance(ended[0], Exception):
        raise ended[0]
    passed, said = summarize(ended[0])
    return {"run_on": _target(host), "test": instructions["test"], "passed": passed,
            "said": [_without_the_account(host, line) for line in said]}
