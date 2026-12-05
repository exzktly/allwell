"""What a run's own stream says about how it ended, read as it goes.

``PipelineRunner`` knows two things about a run that has stopped: its exit code
and whether *the user* asked it to stop or suspend. Neither says why a run
nobody stopped came to an end, and both of the misreports this module exists to
end came from treating the exit code as the whole story:

* **A termination the app did not ask for was reported as the user's Suspend**
  (tracker D1). The pipeline catches SIGTERM as a cooperative suspend and says
  so (``pipeline.suspend.LOG_MARKER``), and a SIGTERM reaches it for many
  reasons besides the Suspend button — the scheduler's walltime, a preemption,
  an administrator's ``scancel``, the batch driver's own time budget. The
  headline read "Cancelled — suspended; resume to finish", the raw log stayed
  shut, and the journal recorded ``suspended``, while the real cause —
  slurmstepd's ``CANCELLED AT … DUE TO TIME LIMIT`` — sat in the log unread.
* **A dropped connection was reported as "Remote pipeline exited with code
  255"** (tracker D3): ssh's own reason ("Timeout, server … not responding",
  "Connection … closed", "Broken pipe") was in the stream and classed as an
  ordinary line, and nothing said that the job on the host might still be
  running.

So the runner hands every line to :meth:`RunEvidence.note`, and asks it at the
end. Qt-free and import-light, so it can be read beside the runner and tested
without one.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from pipeline.suspend import LOG_MARKER as SUSPEND_MARKER
from services.remote_srun_retry import REFUSAL_RETRIED_BOOT_EXCLUSIONS, REFUSAL_RETRIED_POWERED_ON

# slurmstepd, when the scheduler ends a job or a step:
#   slurmstepd: error: *** JOB 4242 ON gpu07 CANCELLED AT 2026-10-28T10:00:00 DUE TO TIME LIMIT ***
#   slurmstepd: error: *** STEP 4242.0 ON gpu07 CANCELLED AT 2026-10-28T10:00:00 DUE TO PREEMPTION ***
#   slurmstepd: error: *** JOB 4242 ON gpu07 CANCELLED AT 2026-10-28T10:00:00 ***   (an scancel)
_RE_SLURM_CANCELLED = re.compile(
    r"\*\*\* (?:JOB|STEP) (?P<job>[\w.]+) ON (?P<node>\S+) CANCELLED AT (?P<at>\S+)"
    r"(?: DUE TO (?P<cause>[A-Z][A-Z _]*[A-Z]))?[^*]*\*\*\*")
# Slurm refusing a request outright: its own line, and the srun wrapper's explanation beside it
# (``remote_srun_retry.NO_NODE_FITS``). Cleared by a later grant — a retry that was granted is not a failure — and
# by the srun wrapper saying it asks again past the refusal: Slurm refused the wrapper's own narrowing of the
# request (the powered-on preference, or the nodes that failed to boot), not the scheduler command, so a run that
# then waits out Max queue wait or loses its connection did not end because no node fits.
_RE_NO_NODE_FITS = re.compile(r"Requested node configuration is not available")
_RE_REFUSAL_RETRIED = re.compile(
    "|".join(re.escape(said) for said in (REFUSAL_RETRIED_POWERED_ON, REFUSAL_RETRIED_BOOT_EXCLUSIONS)))
# The batch driver's own per-batch budget (``remote_commands``): a batch whose
# pipeline outlived it is reported with its number.
_RE_TIME_BUDGET = re.compile(r"batch (?P<batch>\d+)(?:/\d+)? exceeded its time budget")

#: ssh's own words for a connection that broke or never formed. Matched on the
#: phrase rather than on a prefix: OpenSSH prints them bare ("Timeout, server …"),
#: prefixed ("client_loop: send disconnect: Broken pipe") or from its multiplexer
#: ("mux_client_request_session: …"). ``classify_log_line`` calls these errors.
#:
#: ``Connection to <host> closed by remote host`` is a break; the bare
#: ``Connection to <host> closed.`` is not. ssh prints the bare form as its
#: sign-off whenever a session that holds a PTY ends — and the run's output
#: stream always holds one (``-tt``), so every remote job that finishes cleanly
#: ends its stream with it, just before the fetcher drains the wells still
#: queued for download on connections of their own. Matching the bare form
#: painted every clean run's last ssh line red, reading as a connection that
#: dropped before the downloads. On a real break ssh says why first ("closed by
#: remote host", "Timeout, server …", "Broken pipe"), so the bare sign-off is
#: never the reason itself.
_RE_SSH_REASON = re.compile(
    r"(Timeout, server \S+ not responding"
    r"|Connection to \S+ closed by remote host"
    r"|Connection closed by \S+"
    r"|Connection reset by \S+"
    r"|client_loop: send disconnect"
    r"|packet_write_wait: .*"
    r"|Broken pipe"
    r"|ssh: connect to host .*"
    r"|ssh: Could not resolve hostname .*"
    r"|kex_exchange_identification: .*)",
    re.IGNORECASE)

# The job id the scheduler named on the run's own stream, for a probe that has
# no sidecar to read it from (the job never started).
_RE_JOB_ID = re.compile(
    r"(?:srun: job (\d+) (?:queued|has been allocated)|allocation granted — job (\d+))", re.IGNORECASE)

# The two ends of a wait for a node: the app's own request line (single-shot
# and batched) or Slurm's "queued", then the job's own line from inside the
# allocation, or a well starting — anything that means the pipeline is running.
# Slurm's "has been allocated resources" is not one: it names the node Slurm
# picked, which on a cluster that powers nodes down has yet to boot and may fail
# to, after which the wrapper asks for another (``services.remote_srun_retry``).
_RE_NODE_REQUESTED = re.compile(
    r"\[remote\] scheduler: (?:batch \d+: |early: )?requesting allocation via|srun: job \d+ queued and waiting",
    re.IGNORECASE)
_RE_NODE_GRANTED = re.compile(
    r"\[remote\] scheduler: allocation granted|Well \S+\s+\S+\s+starting", re.IGNORECASE)

#: The start of the reason a granted node's script writes when it stops hearing from the app
#: (``services.remote_hold.compose_hold_script``).
APP_SILENT_RELEASE = "All-Well stopped answering"

#: What each slurmstepd cause means, said for the person reading the headline.
_CAUSE_WORDS = {
    "TIME LIMIT": "the scheduler ended job {job} at its time limit",
    "PREEMPTION": "the scheduler preempted job {job} for another job",
    "NODE FAILURE": "job {job}'s node ({node}) failed",
}


def _silent_words(released: str) -> str:
    """What a node's release reason means for the person reading it, when the node released itself because it stopped
    hearing from this app; ``""`` for any other reason."""
    if APP_SILENT_RELEASE not in released:
        return ""
    return (" — the node could not hear from this app, which usually means this computer slept "
            "(closing a laptop's lid sleeps it even during a run) or lost its network")


def is_ssh_reason(line: str) -> bool:
    """Whether *line* is ssh saying why a connection broke or never formed."""
    return bool(_RE_SSH_REASON.search(line))


#: The line ``services.remote_reservation`` logs once the run is handed to the job it asked for early. From then on
#: that job is the run's own, and what it said about how it ended is the run's evidence.
EARLY_JOB_HANDED_OVER = "[remote] scheduler: the run is handed to the node asked for early."


class RunEvidence:
    """What one run's stream said about how it ended. One per run.

    A run may queue a scheduler job before it is staged (``services.remote_reservation``), and that job can end, be
    refused or lose its connection before the run is handed to it; the run then asks for another. What that early
    job said about its own end is not the run's, so a line read with ``early=True`` keeps its cancellation, its
    refusal and its ssh break aside, and they become the run's only at the hand-over (:data:`EARLY_JOB_HANDED_OVER`).
    Before it, a slurmstepd TIME LIMIT on the early job headlined a run whose own job went on to finish."""

    def __init__(self) -> None:
        self.suspend_seen = False
        self.cancelled: re.Match | None = None
        self.budget_line = ""
        self.ssh_reason = ""
        self.job_id = ""
        #: Slurm refused the scheduler command ("Requested node configuration is not available") and neither a
        #: grant nor the srun wrapper's retry past the refusal has followed: no node the cluster can give matches it.
        self.no_node_fits = False
        #: True between a request for a node and its grant: nothing has run.
        self.waiting_for_node = False
        #: What the early job said about its own end, held until the run is handed to it (see the class docstring).
        self._early = {"cancelled": None, "ssh_reason": "", "no_node_fits": False}
        self._early_handed_over = False

    def note(self, line: str, *, early: bool = False) -> None:
        """Read one line of the run's output; *early* when it is the early scheduler job's, before the hand-over."""
        if early and not self._early_handed_over:
            if EARLY_JOB_HANDED_OVER in line:
                self._adopt_early()
            else:
                self._note_end(line, self._early)
        else:
            facts = {"cancelled": self.cancelled, "ssh_reason": self.ssh_reason, "no_node_fits": self.no_node_fits}
            self._note_end(line, facts)
            self.cancelled, self.ssh_reason, self.no_node_fits = (
                facts["cancelled"], facts["ssh_reason"], facts["no_node_fits"])
        if not self.suspend_seen and SUSPEND_MARKER in line:
            self.suspend_seen = True
        if not self.budget_line and _RE_TIME_BUDGET.search(line):
            self.budget_line = line.strip()
        job = _RE_JOB_ID.search(line)
        if job:
            self.job_id = job.group(1) or job.group(2)
        if _RE_NODE_GRANTED.search(line):
            self.waiting_for_node = False
        elif _RE_NODE_REQUESTED.search(line):
            self.waiting_for_node = True

    @staticmethod
    def _note_end(line: str, facts: dict) -> None:
        """What *line* says about how a job ended, into *facts* (the run's own, or the early job's)."""
        found = _RE_SLURM_CANCELLED.search(line)
        if found and facts["cancelled"] is None:
            facts["cancelled"] = found
        reason = _RE_SSH_REASON.search(line)
        if reason and not facts["ssh_reason"]:
            # The first one: it is the break itself; what follows is fallout —
            # including the app's own later probes of a host that is gone.
            facts["ssh_reason"] = reason.group(0).strip().rstrip(".")
        if _RE_NO_NODE_FITS.search(line):
            facts["no_node_fits"] = True
        if _RE_NODE_GRANTED.search(line) or _RE_REFUSAL_RETRIED.search(line):
            facts["no_node_fits"] = False

    def _adopt_early(self) -> None:
        """The run has been handed to the early job: what that job said about its end is now the run's."""
        self._early_handed_over = True
        early = self._early
        self.cancelled = self.cancelled or early["cancelled"]
        self.ssh_reason = self.ssh_reason or early["ssh_reason"]
        self.no_node_fits = self.no_node_fits or early["no_node_fits"]

    def termination(self, where: str = "Remote pipeline", *,
                    node_ended: Callable[[str], str] | None = None) -> str | None:
        """The failure text for a run something other than the user ended, or
        ``None`` when the stream holds no such evidence.

        Asked only of a run the user neither stopped nor suspended through the
        run's own Stop or Suspend. A suspend marker on such a run is a SIGTERM
        the run did not ask for: when the run is a step of a granted node, most
        often that node's job ending under it — the node's own script releasing
        it (idle, or this app's heartbeat gone quiet), a Release pressed in
        Manage Remotes, or the scheduler ending the node's job — and otherwise
        a time limit, a preemption or an administrator. The cause is named when
        slurmstepd, the driver or the granted node's own record said it; only
        when none did is the run said to have ended on a signal this app did
        not send.

        *node_ended* is asked, with the cancelled job's id, when slurmstepd named
        no cause: it returns why the granted node that job is a step of ended
        (``services.remote_hold.GrantedRun.why_ended``), or ``""``. A step is
        cancelled without a cause whenever the node's own job ends, and that is
        then the reason, not an ``scancel``. It is asked with ``""`` — the run's
        own granted node — when the stream holds a suspend marker and no
        slurmstepd line at all, which is how such a cancellation often reads.
        """
        resume = ("The wells that finished are kept; resume from the Analyze banner, or re-run "
                  "with 'incremental', to run the rest")
        if self.no_node_fits:
            return (f"{where} could not start: Slurm has no node that matches the scheduler command "
                    "(Requested node configuration is not available). The log shows what the command asked "
                    "for beside what the partition's nodes have; change the scheduler command in the Remotes "
                    "dialog, or pick another profile, so that it fits one of them.\n")
        if self.cancelled is not None:
            job, node = self.cancelled.group("job"), self.cancelled.group("node")
            cause = (self.cancelled.group("cause") or "").strip()
            released = node_ended(job) if node_ended is not None and not cause else ""
            if released:
                said = f"the granted node {node} ended, and step {job} with it: {released}{_silent_words(released)}"
            else:
                said = _CAUSE_WORDS.get(cause, "job {job} was cancelled outside this app "
                                        "(an scancel by you or an administrator)").format(job=job, node=node)
            hint = " — with a longer --time in the host's launcher, or a smaller batch" \
                if cause == "TIME LIMIT" else ""
            return (f"{where} was terminated: {said}. {resume}{hint}. "
                    f"(slurmstepd: {self.cancelled.group(0).strip('* ')})\n")
        if self.budget_line:
            return (f"{where} was terminated: a batch exceeded its time budget and the driver "
                    f"stopped it ({self.budget_line}). {resume}, or raise the per-batch budget.\n")
        if self.suspend_seen:
            # The pipeline caught a SIGTERM and slurmstepd said nothing — which is what a step sees when the granted
            # node's own job ends under it: the hold script exits, Slurm signals the step, and the stream has closed
            # before any CANCELLED line could reach it. So the node is asked here too (``""``: the run's own node,
            # there being no job id on the stream to check against); without it the headline blamed "a signal this
            # app did not send" while the node's own record said it had released itself because this app went quiet.
            released = node_ended("") if node_ended is not None else ""
            if released:
                return (f"{where} was terminated: the granted node ended, and this run's step with it: "
                        f"{released}{_silent_words(released)}. {resume}.\n")
            return (f"{where} was terminated by a signal this app did not send — on a cluster "
                    f"usually the job's time limit, a preemption or an administrator. {resume}.\n")
        return None

    def connection_lost(self, host: str, *, job_words: str = "") -> str:
        """The failure text for a run whose ssh exited 255 (the connection
        broke, or never formed): ssh's own reason, and what that means for the
        job on the host, which may well still be running."""
        why = f" ({self.ssh_reason})" if self.ssh_reason else ""
        job = f" {job_words}" if job_words else (
            " The job may still be running on the host.")
        return (f"Connection to {host} lost{why}.{job} Resume from the Analyze banner "
                f"downloads the wells it finished and runs the rest. "
                f"(remote pipeline exited with code 255)\n")
