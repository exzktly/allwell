"""Run the Z-stack GPU measurements on a remote host, through the launch a run uses.

``pipeline/zstack_measure.py`` asks four questions the Z-stack plan depends on and that only a host with a GPU and
the Cellpose environment can answer (the ``m2``, ``m6``, ``m8`` and ``m10`` cases). Manage remote
servers' **Z-stack measurements…** button runs it on the selected host; this module is what the button drives.

Two ssh sessions, in order:

1. **The file is sent**, on standard input, to ``<staging dir>/zstack_measure/zstack_measure.py``, with the two
   files it imports for the public dataset written beside it. Not through the
   code sync: a measurement must not depend on which version of the app last ran on the host, and the folder holds
   nothing else, so the script's own directory cannot shadow a library it imports (run from ``pipeline/``,
   ``import cellpose`` finds ``pipeline/cellpose.py``).
2. **It is launched as a run is**: :func:`services.remote_commands._compose_remote_cmd` with the host's scheduler
   command -- or, when the host has a granted node (Manage Remotes' Request a node), as a step of that node, after
   the claim a run makes on it (``services.remote_hold.GrantedRun``, so the node's idle rule cannot release it
   mid-measurement; the claim is given back when the measurements end or are cancelled) -- so it lands on the kind of node a run lands on, in the environment a Cellpose run uses
   (:func:`services.remote_conda.cellpose_env_selector`), over the host's own ``ssh -tt`` argv. Closing the session
   hangs up the scheduler's job, as it does for the scheduler test.

The script prints one ``[zmeasure] {json}`` line per finding. :func:`parse_lines` reads them back, and
:func:`summarize` turns them into the sentences the dialog shows: for each case, whether it ran, how long it took,
and what it held. :func:`report_json` is the whole result as text, which is what goes back to whoever is deciding
which Z methods to offer. Qt-free; the dialog runs :class:`MeasureRun` on a worker thread.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from pipeline import zstack_measure as script
from services.remote_commands import _compose_remote_cmd, pack_for_login_shell
from services.remote_conda import _conda_env_selector, _conda_run_prefix_for, cellpose_env_selector
from services.remote_config import RemoteHost
from services.remote_hold import GrantedRun, HoldError
from services.remote_manifest import repo_root
from services.remote_runner import RemoteRunner
from services.remote_transport import _remote_quote
from services.subprocess_kill import own_process_group_kwargs, signal_subprocess
from services.subprocess_text import TEXT_UTF8
from util.bounded_run import run_bounded

#: The script, relative to the repository root; it is in the upload manifest.
SCRIPT_FILE = "pipeline/zstack_measure.py"
#: The files the script imports, written beside it on the host (also in the upload manifest).
SCRIPT_COMPANIONS = ("util/public_archives.py", "util/public_data.py")
#: Ends each companion's text in the copy command; no line of one may be this.
_END_OF_FILE = "ALLWELL_END_OF_FILE"
#: Folder under the host's staging directory that holds the script, the downloaded dataset and ``results.json``.
REMOTE_SUBDIR = "zstack_measure"
#: The pipeline argv fragment that makes :func:`cellpose_env_selector` choose the Cellpose environment.
_AS_A_CELLPOSE_RUN = ("--segmentation_method", "cellpose")
#: How long the copy of one small file may take before the host is called unreachable.
COPY_TIMEOUT_S = 60

MEASUREMENTS = script.MEASUREMENTS


def remote_dir(host: RemoteHost) -> str:
    return f"{host.remote_staging_dir.rstrip('/')}/{REMOTE_SUBDIR}"


def script_source() -> str:
    """The measurement script's text, as it is sent. Read from the upload manifest's root, where a packaged app
    keeps the pipeline's source (the imported module there has no ``.py`` beside it)."""
    return (repo_root() / SCRIPT_FILE).read_text(encoding="utf-8")


def copy_payload(folder: str) -> str:
    """The shell script ``sh`` reads on the host: it writes :data:`SCRIPT_COMPANIONS` and the measurement script
    into *folder*. On standard input, not in the command, whose length is bounded."""
    sources = [(Path(rel).name, (repo_root() / rel).read_text(encoding="utf-8")) for rel in SCRIPT_COMPANIONS]
    sources.append((Path(SCRIPT_FILE).name, script_source()))
    return "".join(f"cat > {_remote_quote(f'{folder}/{name}')} <<'{_END_OF_FILE}' || exit 1\n{text}{_END_OF_FILE}\n"
                   for name, text in sources)


@dataclass
class MeasureResult:
    """What a measurement run reported, and how its launch ended."""

    returncode: int | None = None
    host: dict = field(default_factory=dict)
    records: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    done: dict = field(default_factory=dict)
    output: list[str] = field(default_factory=list)
    #: Set when the run never started: the file could not be sent.
    error: str = ""

    @property
    def completed(self) -> bool:
        return bool(self.done)


def parse_lines(lines: Iterable[str], returncode: int | None) -> MeasureResult:
    """Read the script's ``[zmeasure]`` lines out of everything the launch printed. A line that carries the prefix
    and does not parse is kept as a note, so a truncated record is seen rather than lost."""
    lines = list(lines)
    result = MeasureResult(returncode=returncode, output=lines)
    for raw in lines:
        at = raw.find(script.PREFIX)
        if at < 0:
            continue
        text = raw[at + len(script.PREFIX):].strip()
        try:
            item = json.loads(text)
        except ValueError:
            result.notes.append(f"unreadable record: {text[:200]}")
            continue
        kind = item.pop("kind", "")
        if kind == "host":
            result.host = item
        elif kind == "case":
            result.records.append(item)
        elif kind == "note":
            result.notes.append(str(item.get("text", "")))
        elif kind == "done":
            result.done = item
    return result


def _memory(record: dict) -> str:
    gpu = record.get("gpu_peak_mb")
    parts = ([f"GPU {gpu:,} MB"] if gpu is not None else ["no GPU used"])
    if record.get("rss_peak_mb") is not None:
        parts.append(f"host up to {record['rss_peak_mb']:,.0f} MB")
    return ", ".join(parts)


def _detail(record: dict) -> str:
    """What a case found beyond time and memory, in the order a reader wants it."""
    parts = []
    if record.get("f1") is not None:
        parts.append(f"F1 {record['f1']} against the reference ({record.get('matched')} of "
                     f"{record.get('truth_objects')} matched)")
    elif record.get("objects") is not None:
        parts.append(f"{record['objects']} object(s)")
    if record.get("mask_shape"):
        parts.append(f"labels {tuple(record['mask_shape'])}")
    if record.get("nodes") is not None:
        parts.append(f"{record['nodes']} node(s), {record['edges']} link(s)")
    if record.get("z_used") is not None:
        parts.append("the links follow Z: two cells apart only in Z stayed two tracks" if record["z_used"] else
                     f"the links do not follow Z: two cells apart only in Z were joined as {record.get('links')}")
    if record.get("seconds_per_crop") is not None:
        parts.append(f"{record['seconds_per_crop']} s per crop")
    if record.get("exact_fraction") is not None:
        parts.append(f"count exact in {record['exact_fraction']:.0%} of crops, mean error "
                     f"{record['mean_abs_error']} cell(s)")
    return "; ".join(parts)


def case_sentence(record: dict) -> str:
    where = f" [{record['data']}]" if record.get("data") else ""
    head = f"{record.get('measurement', '?').upper()} · {record.get('case', '?')}{where}"
    if not record.get("ok"):
        return f"✗ {head}: {record.get('error', 'failed with no message')}"
    detail = _detail(record)
    return f"✓ {head}: {record.get('seconds')} s, {_memory(record)}" + (f"; {detail}" if detail else "")


def summarize(result: MeasureResult) -> tuple[bool, list[str]]:
    """``(the run finished, sentences)`` for the dialog. A case that failed does not make the run unfinished: a
    refusal is a finding. The run is unfinished when the script never printed its last line."""
    if result.error:
        return False, [f"✗ {result.error}"]
    lines: list[str] = []
    host = result.host
    if host:
        gpu = f"{host.get('gpu')} ({host.get('gpu_total_mb', 0):,} MB)" if host.get("cuda") else "no GPU usable by Torch"
        lines.append(f"Ran on {host.get('node', '?')}: {gpu}; Cellpose {host.get('cellpose', '?')}, "
                     f"Trackastra {host.get('trackastra', '?')}, Torch {host.get('torch', '?')}.")
        if not host.get("cuda"):
            lines.append("⚠ No GPU was usable, so every time below is a CPU time and says nothing about a GPU run.")
    lines += [case_sentence(record) for record in result.records]
    if not result.completed:
        tail = [ln.rstrip() for ln in result.output if ln.strip()][-8:]
        lines.append(f"✗ The measurements did not finish (exit code {result.returncode}); "
                     f"{len(result.records)} case(s) reported before that. The last lines printed:")
        return False, lines + tail
    failed = result.done.get("failed", 0)
    lines.append(f"Finished: {result.done.get('cases', len(result.records))} case(s), {failed} of them refused or "
                 f"failed. The full record is {result.done.get('out', 'results.json')} on the host.")
    return True, lines


def report_json(result: MeasureResult, host_name: str, which: Iterable[str]) -> str:
    """The whole result as text: what to save or copy and hand back."""
    return json.dumps({"remote": host_name, "which": list(which), "completed": result.completed,
                       "returncode": result.returncode, "host": result.host, "records": result.records,
                       "notes": result.notes, "error": result.error}, indent=1, sort_keys=True, default=str)


class MeasureRun:
    """One measurement launch. :meth:`run` blocks (call it off the GUI thread); :meth:`cancel` may be called from
    any thread."""

    def __init__(self, host: RemoteHost, which: Iterable[str], *, quick: bool = False, synthetic: bool = False,
                 launcher: str | None = None, granted_node: bool = False) -> None:
        """*granted_node*: :meth:`run` first claims the host's granted node, as a remote run does
        (``services.remote_hold.GrantedRun``), and launches as a step of it; a host with none is launched on as
        before. *launcher* names the scheduler command outright and is not combined with it."""
        self.host = host
        self.which = script.parse_which(",".join(which))
        if not self.which:
            raise ValueError("Tick at least one measurement.")
        folder = remote_dir(host)
        self.remote_script = f"{folder}/zstack_measure.py"
        base, self.env_warning = _conda_env_selector(host.remote_python)
        self._selector = cellpose_env_selector(base, _AS_A_CELLPOSE_RUN)
        self._inner = [*_conda_run_prefix_for(self._selector), "python", self.remote_script, "--which",
                       ",".join(self.which), "--out", folder, "--data", f"{folder}/data"]
        self._inner += ["--quick"] if quick else []
        self._inner += ["--synthetic"] if synthetic else []
        # Raises ValueError for a scheduler command a run would refuse, as the scheduler test does.
        self.argv = self._launch_argv(host.launch_command if launcher is None else launcher)
        self.copy_argv = host.ssh_argv(allocate_tty=False) + [pack_for_login_shell(
            f"mkdir -p {_remote_quote(folder)} && sh")]
        self.copy_input = copy_payload(folder)
        self._claim_node = granted_node and launcher is None
        #: True once :meth:`run` has launched as a step of the host's granted node (the dialog says so).
        self.on_granted_node = False
        self._proc: subprocess.Popen | None = None
        self._cancelled = False
        self._stop = threading.Event()

    def _launch_argv(self, launcher: str) -> list[str]:
        pidfile = f"/tmp/allwell-zstack-measure-{secrets.token_hex(4)}.pid"
        launch = _compose_remote_cmd(launcher, pidfile, self._inner, cache_hit=False, env_selector=self._selector,
                                     scratch_dir=self.host.remote_scratch_dir)
        return self.host.ssh_argv(allocate_tty=True) + [pack_for_login_shell(launch)]

    def _send_script(self) -> str:
        """Put the script on the host; the reason it could not be, or ``""``."""
        try:
            sent = run_bounded(self.copy_argv, input=self.copy_input, capture_output=True,
                                  timeout=COPY_TIMEOUT_S, **TEXT_UTF8)
        except subprocess.TimeoutExpired:
            return f"The host did not take the measurement script within {COPY_TIMEOUT_S} s."
        except OSError as exc:
            return f"ssh could not be started: {exc}"
        if sent.returncode != 0:
            return ("The measurement script could not be written to the host "
                    f"(exit {sent.returncode}): {(sent.stderr or sent.stdout or '').strip()[-400:]}")
        return ""

    def run(self, on_line: Callable[[str], None]) -> MeasureResult:
        """Claim the granted node when asked to (and give the claim back however this ends), send the script, launch."""
        granted: GrantedRun | None = None
        try:
            if self._claim_node:
                runner = RemoteRunner(self.host)
                granted = GrantedRun(runner, batch_size=0, nanowell=False, stop_event=self._stop,
                                     log_fn=lambda m: on_line(m))
                granted.claim()
                runner.await_granted_node()
                if granted.active:
                    self.argv = self._launch_argv(runner.launcher())
                    self.on_granted_node = True
            return self._send_and_launch(on_line)
        except HoldError as exc:
            return MeasureResult(error=f"The granted node could not be used: {exc}")
        finally:
            if granted is not None:
                granted.release()

    def _send_and_launch(self, on_line: Callable[[str], None]) -> MeasureResult:
        on_line(f"Sending the measurement script to {self.remote_script}…\n")
        error = self._send_script()
        if error or self._cancelled:
            return MeasureResult(error=error or "Cancelled before the measurements started.")
        lines: list[str] = []
        self._proc = subprocess.Popen(
            self.argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            bufsize=1, **TEXT_UTF8, **own_process_group_kwargs())
        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            lines.append(line)
            on_line(line)
        rc = self._proc.wait()
        return parse_lines(lines, None if self._cancelled else rc)

    def cancel(self) -> None:
        """End the ssh session. Its terminal closing hangs up the scheduler's job, which hands the node back."""
        self._cancelled = True
        self._stop.set()                # a wait for the granted node ends at once
        signal_subprocess(self._proc)
