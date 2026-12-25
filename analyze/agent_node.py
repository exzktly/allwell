"""A node kept between runs, asked for by an AI agent: *Request a node* of Manage Remotes, without the window.

A kept node needs somebody who stays: the app beats for it, and the node ends itself two minutes after the last beat
(``services/remote_hold.py``). Here that is a job of its own (``agent/jobs.py``), which asks for the node, beats for it and
lives as long as the node does, whatever becomes of the agent or its server. The asking, the waiting, the rules that end a
node and the giving back are ``services.remote_hold.GrantedNode``'s, as they are the window's.

**Which runs use it.** What a host holds about its node lies on the host, one folder for each connection and user, and every
remote run looks there as it starts (``claim_node``). So an agent's run uses the node the agent keeps, and the node the
person's window keeps, and theirs uses the agent's. One run at a time: another waits.

**Whose it is.** A node is released here only by the job that asked for it. One the person's window keeps is shown and never
given back.
"""

from __future__ import annotations

import contextlib
import shlex
import threading
import time

from agent import jobs, plans
from agent.job_process import Failed, Job, Stopped
from agent.protocol import NodeStatus, Refused, RequestNode, need
from analyze.agent_run import _check_sign_in, _saved, _target
from services.job_lanes import WATCH
from services.remote_config import RemoteHost
from services.remote_hold import (HOLD_POLL_S, GrantedNode, HoldError, HoldState, can_request, describe_state,
                                  sbatch_options)
from services.remote_hold_owner import orphaned_by
from services.remote_srun_retry import _take_option, queue_wait_seconds
from services.remote_upload import DatasetCache

#: The kind of job that keeps a node.
KIND = "node"
#: How often a job looks whether it should give the node back.
_LOOK_EVERY_S = 0.5
#: How long a run waits for the scheduler to have the request for the node it is to go to.
_ASKED_WITHIN_S = 180
#: How often, and how far apart, a released node is looked for in the scheduler's list.
_LOOKS_AFTER_RELEASE, _BETWEEN_THEM_S = 10, 2.0
_IF_IT_STOPS = ("No node is kept by this job any more, and the next run on this host asks for one of its own. If the job's "
                "process was killed, the node ends itself within a few minutes, and a run that is on it goes on first. "
                "node_status says what the host has now. Request another only if the person wants one.")


def _host(name: str) -> RemoteHost:
    saved = _saved()
    need(name, list(saved), "saved connection")
    host = saved[name]
    can, why_not = can_request(host)
    if not can:
        raise Refused(f"{name} keeps no node: {why_not}")
    return host


def _state(node: GrantedNode) -> HoldState:
    try:
        return node.state()
    except HoldError as exc:
        raise Refused(f"{node.host.name}: {exc}") from exc


def _quiet(host: RemoteHost) -> GrantedNode:
    """A handle that only looks. The window's own look also beats for a node it finds; an agent's would keep a node nobody
    wants from ending."""
    return GrantedNode(host, DatasetCache(host), log_fn=lambda _text: None)


def _keeper(host: RemoteHost) -> str | None:
    """The live job that keeps this host's node, or asks for it."""
    for job_id in jobs.every():
        begun = jobs.read(jobs.jobs_dir() / job_id / "job.json") or {}
        if begun.get("kind") == KIND and begun["instructions"]["run_on"] == host.name and jobs.state(job_id) in jobs.LIVE:
            return job_id
    return None


def _progress(job_id: str) -> dict:
    return jobs.read(jobs.jobs_dir() / job_id / "progress.json") or {}


# ── asking for one ──────────────────────────────────────────────────────────

def _asked_for(host: RemoteHost, limit_s: int) -> dict:
    """What the person approves. Of the scheduler command only the amounts: the rest of it can name an account."""
    from services.remote_batch_auto import launcher_resources

    asks = launcher_resources(host.compute_launcher)
    memory = _take_option(shlex.split(host.compute_launcher), "", "--mem")[1]
    # The time limit of a run's own node, which the target has, is not a kept node's.
    target = {key: value for key, value in _target(host).items() if key != "time_limit"}
    return {"run_on": target, "time_limit_min": limit_s // 60, "memory": memory[-1] if memory else None,
            "whole_node": asks.exclusive, "idle_release_min": int(host.granted_idle_release_min),
            "queue_wait_min": queue_wait_seconds(host) // 60}


def _planned(host: RemoteHost) -> dict:
    """What asking for a node would ask for, or why it cannot be asked for now."""
    keeper = _keeper(host)
    if keeper:
        raise Refused(f"Job {keeper} keeps a node on {host.name} already, or is asking for one. Runs there use it. Look at it "
                      "with node_status, or give it back with release_node.", [keeper])
    _check_sign_in(host)
    node = _quiet(host)
    state = _state(node)
    if state.phase == "unknown":
        raise Refused(f"The scheduler on {host.name} did not answer about a node just now. Try again in a moment.")
    if state.live:
        raise Refused(f"{host.name} has a node already (job {state.job_id}, {state.phase}), kept by the person's All-Well or one "
                      "on another computer. Runs there use it, an agent's too, so none was asked for beside it.")
    limit_s, _cap = node.time_limit_s(sbatch_options(host.launch_command)[2])
    asked = _asked_for(host, limit_s)
    # The whole command is in the id, and nowhere else: an option the form does not show may have been changed too.
    return {**asked, "plan_id": plans.plan_id({"work": KIND, **asked, "command": host.compute_launcher,
                                               "alias": host.ssh_alias})}


def request(asked: RequestNode) -> dict:
    """Begin the job that asks for a node and keeps it. Without the person's approval, what would be asked for and no job."""
    host = _host(asked.run_on)
    planned = _planned(host)
    if not asked.approved:
        return planned
    if planned["plan_id"] != asked.plan_id:
        raise Refused(f"What would be asked for on {host.name} is not what the person approved: the connection was changed "
                      "since. Ask again.")
    # A lane of its own, which keeps no other job waiting: the runs that are to use the node must not wait for its end.
    return jobs.start(KIND, _instructions(host), writes=None,
                      lane=WATCH, title=f"Keep a node on {host.name}", if_it_stops=_IF_IT_STOPS)


def keep_for_a_run(host: RemoteHost, job: Job) -> dict:
    """See that *host* has a node for the run that *job* is about to start there, asking for one where it has none, and answer
    ``{"job_id": the agent's job that keeps it or None, "note": what the person is to know of it}``. It returns once the scheduler has the request, so that the run
    finds it and prepares its images while the node queues. Where none can be had, the run asks for a node of its own, and
    the note and the job's log say why."""
    try:
        keeper = _keeper(host)
        if keeper is None:
            if (state := _state(_quiet(host))).live:
                note = f"{host.name} has a node already (job {state.job_id}), which this run uses and leaves there."
                job.log(note)
                return {"job_id": None, "note": note}
            keeper = jobs.start(KIND, _instructions(host), writes=None, lane=WATCH, title=f"Keep a node on {host.name}",
                                if_it_stops=_IF_IT_STOPS)["job_id"]
        until = time.monotonic() + _ASKED_WITHIN_S
        while not job.stop_asked() and time.monotonic() < until:
            if _progress(keeper).get("scheduler_job"):
                job.log(f"Job {keeper} keeps the node on {host.name}. It stays when this run ends.")
                return {"job_id": keeper, "note": (
                    f"The node on {host.name} is kept, whatever became of this run, and the next run there goes to it without "
                    "queuing. It costs what the cluster charges also while nothing runs on it, so say to the person that it is "
                    "there: release_node with this job_id gives it back.")}
            if jobs.state(keeper) not in jobs.LIVE:
                break
            time.sleep(_LOOK_EVERY_S)
        why = f"job {keeper}, which asked for one, did not get it to the scheduler"
    except Refused as exc:
        why = str(exc)
    note = f"No node is kept on {host.name}: {why}. This run asks for one of its own, which ends with the run."
    job.log(f"WARN {note}")
    return {"job_id": None, "note": note}


def _instructions(host: RemoteHost) -> dict:
    return {"run_on": host.name, "command": host.compute_launcher, "alias": host.ssh_alias}


# ── the job ─────────────────────────────────────────────────────────────────

def keep(instructions: dict, job: Job) -> dict:
    """The job: ask for the node, beat for it until it ends, and give it back when that is asked."""
    host = _host(instructions["run_on"])
    if (host.compute_launcher, host.ssh_alias) != (instructions["command"], instructions["alias"]):
        raise Refused(f"The connection {host.name} was changed since the person approved the node. Ask again.")
    given_up = threading.Event()

    def tell(state: HoldState) -> None:
        job.progress(stage=" ".join(describe_state(state, int(host.granted_idle_release_min))), phase=state.phase,
                     node=state.node or None, scheduler_job=state.job_id)

    node = GrantedNode(host, DatasetCache(host), log_fn=job.log, on_state=tell, sleep=given_up.wait)
    outcome: list = []

    def ask() -> None:
        try:
            outcome.append(node.request())
        except Exception as exc:
            outcome.append(exc)

    asking = threading.Thread(target=ask, daemon=True, name="aw-granted-node-request")
    job.progress(stage="Asking the scheduler for a node")
    asking.start()
    try:
        while asking.is_alive():
            if job.stop_asked():
                _give_back(node, asking, given_up)
            asking.join(_LOOK_EVERY_S)
        if isinstance(outcome[0], HoldError):
            raise Failed(str(outcome[0]))
        if isinstance(outcome[0], Exception):
            raise outcome[0]
        return _until_it_ends(node, outcome[0], job, asking, given_up, tell)
    finally:
        if node.owned and node.job_id:          # not by either of the two ways it should: nobody is left to beat for it
            node.release("the job that kept it ended")
        node.stop_beating()


def _until_it_ends(node: GrantedNode, state: HoldState, job: Job, asking: threading.Thread, given_up: threading.Event,
                   tell) -> dict:
    mine, name, unanswered = node.job_id, state.node, False
    looked = time.monotonic()
    while True:
        if job.stop_asked():
            _give_back(node, asking, given_up)
        if time.monotonic() - looked >= HOLD_POLL_S:
            looked = time.monotonic()
            try:
                state = node.state()
            except HoldError as exc:            # says nothing about the node, which is still there and still beaten for
                if not unanswered:
                    job.log(f"The host did not answer about the node; it is asked again. {exc}")
                unanswered = True
                continue
            unanswered = False
            if state.job_id != mine or not state.live:
                node.owned, node.job_id = False, ""
                why = state.ended_reason if state.job_id == mine else ""
                return {"node": name, "scheduler_job": mine, "ended_because": why or "the host has no more of it"}
            tell(state)
        time.sleep(_LOOK_EVERY_S)


def _give_back(node: GrantedNode, asking: threading.Thread, given_up: threading.Event) -> None:
    """Release the node, or give up the request for it, and raise what the job ends with."""
    mine, until = "", time.monotonic() + 3 * 60         # the request ends within the host's answers it is waiting for
    while True:
        # Never without the number: a release that names no job cancels whatever node the host has, and that may be the
        # person's. A request that is on its way to the scheduler is let through, and released once it has its number.
        still_asking = asking.is_alive()
        if node.job_id:
            mine = node.job_id
            node.release("asked by the agent")
            given_up.set()          # the request looks up from its nap, and finds that it was released
        if not still_asking or time.monotonic() > until:
            break
        asking.join(_LOOK_EVERY_S)
    if mine and not _is_gone(node, mine):
        raise Stopped(f"The release was asked for, and {node.host.name} did not confirm that job {mine} has ended. The node ends "
                      "itself within a few minutes. Look with node_status.")
    raise Stopped("The node was released." if mine else "The request was given up before the scheduler had it.")


def _is_gone(node: GrantedNode, mine: str) -> bool:
    for _ in range(_LOOKS_AFTER_RELEASE):
        with contextlib.suppress(HoldError):
            state = node.state()
            if state.job_id != mine or state.phase in ("ended", "none"):
                return True
        time.sleep(_BETWEEN_THEM_S)
    return False


# ── looking at one, and giving it back ──────────────────────────────────────

#: The parts of the host's record an answer has (``services.remote_hold.remote_log_script``). The scheduler's own record of the
#: job names the account, the user and the folders, so it stays in the window's *Show log*.
_TOLD = ("hold job output", "why it ended")


def _told_of(log: str) -> list[str]:
    lines, told = [], False
    for line in log.splitlines():
        if line.startswith("=== "):
            told = line[4:].startswith(_TOLD)
        elif told and line.strip():
            lines.append(line[:500])
    return lines[-jobs.LOG_LINES:]


def status(asked: NodeStatus) -> dict:
    """The node *asked*'s host has, whoever keeps it, and what the host's own log says of it."""
    host = _host(asked.run_on)
    _check_sign_in(host)
    node = _quiet(host)
    state, keeper = _state(node), _keeper(host)
    try:
        log = _told_of(node.read_remote_log(tail=jobs.LOG_LINES))
    except HoldError as exc:
        log = [str(exc)]
    kept_by = None
    if keeper and state.job_id == _progress(keeper).get("scheduler_job", state.job_id):
        kept_by = "an agent's job"
    elif state.live:
        keeper, kept_by = None, "the person's All-Well, or one on another computer"
    return {"run_on": _target(host), "phase": state.phase, "node": state.node or None, "scheduler_job": state.job_id or None,
            "gpus": state.gpus or None, "seconds_left": state.time_left_s, "idle_seconds": state.idle_s,
            "said": describe_state(state, int(host.granted_idle_release_min)), "kept_by": kept_by, "job_id": keeper, "log": log}


def release(job_id: str, force: bool = False) -> dict:
    """End the job that keeps a node, which gives the node back, and answer its status. Refused while a run is on the node:
    the window asks the person then, since releasing it ends the run."""
    begun = jobs.asked(job_id)
    if begun["kind"] != KIND:
        raise Refused(f"Job {job_id} ({begun['title']}) keeps no node. Only a node an agent asked for can be released here; one "
                      "that the person's All-Well keeps is theirs, in Manage Remotes.")
    if jobs.state(job_id) in jobs.LIVE and _in_use(job_id, begun["instructions"]["run_on"]):
        raise Refused(f"A run is on the node that job {job_id} keeps, and releasing the node would end that run. Wait for the run, "
                      "or stop it first if the person wants that (stop_job, for an agent's). The person can release the node "
                      "all the same, in All-Well's Manage Remotes.")
    return jobs.stop(job_id, force)


def _in_use(job_id: str, run_on: str) -> bool:
    last, host = _progress(job_id), _saved().get(run_on)
    if host is not None:
        with contextlib.suppress(HoldError):
            state = _quiet(host).state()
            # The node itself says that it is in use only at its next look, some seconds after a run has claimed it.
            claimed = bool(state.phase == "granted" and state.busy_by and orphaned_by(state.busy_by) is None)
            return (state.phase == "busy" or claimed) and state.job_id == last.get("scheduler_job", state.job_id)
    return last.get("phase") == "busy"          # what the job itself heard last
