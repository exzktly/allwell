"""The one All-Well worker process, and what becomes of every request sent to it.

The worker holds one headless window and answers in order, so requests go to it one at a time. Three rules follow from
its being a separate process that can hang, crash or be left behind:

* **Whatever goes wrong ends the worker.** A request past its limit, a line that is not a reply, a reply with another
  request's id: after any of them nothing later on that pipe can be matched to a question, so the process is killed and
  the next request starts a new one.
* **A caller that gives up does not stop the request.** The worker cannot be interrupted, so the request keeps its turn
  until its reply has been read and dropped. The next caller waits, and never receives an answer meant for another.
* **What changed behind the caller's back is said.** A restart, a dataset reopened, a cancelled ``open_dataset`` that
  finished anyway: each is a notice on the next answer, whether that answer is a result or an error.

Standard library only: ``agent.mcp_server.server`` is the half that knows MCP.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from agent import protocol
from agent.protocol import ABOUT_THE_OPEN_DATASET, FAILED, PROTOCOL_VERSION, REFUSED, Refused

#: Seconds each request may take. Opening reads every CSV of the plate, from a network drive as often as not. Planning a
#: conversion reads the directory of every CZI file, which for hundreds of them on a network drive has taken an hour, and
#: what was read is remembered only once all of it was: stopped short, the next try would start from nothing. Planning a
#: run lists every archive of the plate, and starting one may also wait for a host to answer. A batch of figures ends itself
#: before its limit here, which is under the 180 s Claude Desktop waits. Saving spot counts gives up on its own clock, before
#: it writes; its limit is far past that, because a worker stopped while it writes would leave wells at two thresholds.
LIMITS_S = {"open_dataset": 3600.0, "validate_dataset": 600.0, "inspect_input": 600.0, "plan_conversion": 5400.0,
            "start_conversion": 5400.0, "plan_concatenate": 600.0, "plan_subset": 600.0, "plan_merge_plates": 600.0,
            "plan_repair": 600.0, "plan_undo_addition": 600.0, "start_dataset_change": 600.0, "plan_run": 600.0, "start_run": 600.0,
            "node_status": 300.0, "request_node": 300.0, "release_node": 300.0, "stop_job": 300.0,
            "plan_recipe": 5400.0, "start_recipe": 5400.0, "continue_recipe": 5400.0, "batch_export": 170.0, "plate_briefing": 170.0, "save_spot_counts": 600.0, "volume_image": 170.0,
            "shutdown": 5.0}
DEFAULT_LIMIT_S = 120.0
#: The worker says hello before it imports Qt, so this is a slow disk's allowance and not the app's start.
HELLO_LIMIT_S = 30.0
#: An idle worker's time to leave once its input closes. A client gives this server two seconds before it kills it.
CLOSE_GRACE_S = 1.5
#: The longest line read. asyncio's own limit is 64 KB, and a picture is one line.
LINE_LIMIT_BYTES = 128 * 2**20

_POLL_S = 0.1
#: How long to wait for what a process wrote just before it exited, or for its exit once its output has closed.
_EXIT_GRACE_S = 1.0
#: A worker that stops within this of being sent a request was going before it read it.
_AT_ONCE_S = 1.0

REPO = Path(__file__).resolve().parents[2]
WORKER_SCRIPT = REPO / "allwell_agent.py"


class WorkerError(Exception):
    """The request was not answered, for a reason in the worker rather than in the request."""


class _StoppedAtOnce(WorkerError):
    """The worker had stopped, or was stopping, when the request reached it: the request is not why."""


class _Lost(Exception):
    """The worker is unusable from here on. The text completes "All-Well …". *stopped*: its process ended by itself."""

    def __init__(self, text: str, stopped: bool = False) -> None:
        super().__init__(text)
        self.stopped = stopped


@dataclass(frozen=True)
class Hello:
    app_version: str
    methods: tuple[str, ...]
    #: The packages All-Well cannot start without that its Python does not have. Then it answers nothing.
    missing: tuple[str, ...] = ()


@dataclass
class Answer:
    """A result, or the error that stands in for it, with what the caller should be told besides."""

    result: dict = field(default_factory=dict)
    error: Exception | None = None
    notices: list[str] = field(default_factory=list)


def worker_command(app_python: str) -> list[str]:
    return [app_python, str(WORKER_SCRIPT)]


class Supervisor:
    def __init__(self, command: list[str], log_path: Path | None = None, *, limits: dict[str, float] | None = None,
                 hello_limit_s: float = HELLO_LIMIT_S) -> None:
        self._command = command
        self._log_path = log_path
        self._limits = LIMITS_S if limits is None else limits
        self._hello_limit_s = hello_limit_s
        self._turn = asyncio.Lock()
        self._proc: asyncio.subprocess.Process | None = None
        self._running: asyncio.Task | None = None
        self._last_id = 0
        self._closed = False
        #: The dataset open in the worker that is running now.
        self._open: str | None = None
        #: The dataset that was open in a worker that is gone, until a request needs it.
        self._to_reopen: str | None = None
        #: Why the last worker is gone, until the caller has been told that there is a new one.
        self._lost_because: str | None = None
        #: Notices whose caller had gone when they were ready.
        self._held: list[str] = []

    # ── what the server calls ────────────────────────────────────────────

    async def start(self) -> Hello:
        """Start the worker and read its hello. Raises :class:`WorkerError`."""
        command = " ".join(self._command)
        kwargs: dict = {"cwd": REPO}
        if os.name == "posix":
            # A group of its own, so that killing it takes what it started along.
            kwargs["start_new_session"] = True
        else:
            kwargs["env"] = with_conda_folders(self._command[0])
            kwargs["creationflags"] = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                                       | getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log = open(self._log_path, "ab") if self._log_path else contextlib.nullcontext()
        with log as stderr:
            try:
                self._proc = await asyncio.create_subprocess_exec(
                    *self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                    limit=LINE_LIMIT_BYTES, **kwargs)
            except OSError as exc:
                raise WorkerError(f"All-Well could not be started ({command}): {exc}") from exc
        try:
            return _read_hello(await self._talk(b"", self._hello_limit_s))
        except _Lost as exc:
            await self._lose(str(exc))
            raise WorkerError(f"All-Well did not start: it {exc}. {self._see_log()} The command was: {command}") from exc

    async def call(self, method: str, params: dict, *, again: bool = False) -> Answer:
        """Ask the worker. The answer carries the error, if any, so that its notices are never lost with it.

        *again* says that the request changes nothing, so it may be sent once more, to a new worker, when the one it was
        sent to was just stopping."""
        await self._turn.acquire()
        if self._closed:
            self._turn.release()
            return Answer(error=WorkerError("The server is closing."))
        task = asyncio.create_task(self._answer(method, params, again))
        self._running = task
        task.add_done_callback(lambda _: self._turn.release())
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            task.add_done_callback(lambda done: self._abandoned(method, params, done))
            raise

    @property
    def to_reopen(self) -> str | None:
        """The dataset the next request about one would first have to load again, because the worker that had it is gone."""
        gone = self._proc is not None and self._proc.returncode is not None
        return self._to_reopen or (self._open if gone else None)

    def tell_next(self, notices: list[str]) -> None:
        """Put *notices* into the next answer."""
        self._held = notices + self._held

    async def close(self) -> None:
        """End the worker: at once if it is answering something, politely if it is idle."""
        self._closed = True
        if self._running is not None and not self._running.done():
            self._running.cancel()
            await asyncio.wait({self._running})
            self.kill()
        proc = self._proc
        if proc is None:
            return
        if proc.returncode is None:
            with contextlib.suppress(OSError):
                proc.stdin.write(protocol.encode_request(self._last_id + 1, "shutdown", {}).encode())
            proc.stdin.close()
            await _exited(proc, CLOSE_GRACE_S)
        self.kill()
        await _exited(proc, _EXIT_GRACE_S)
        _let_go(proc)
        self._proc = None

    def kill(self) -> None:
        """Kill the worker now. Not a coroutine, because a signal handler calls it."""
        if self._proc is not None and self._proc.returncode is None:
            _kill_group(self._proc)

    # ── one request ──────────────────────────────────────────────────────

    async def _answer(self, method: str, params: dict, again: bool = False) -> Answer:
        answer = Answer(notices=self._held)
        self._held = []
        try:
            await self._make_ready(method, answer.notices)
            try:
                answer.result = await self._exchange(method, params)
            except _StoppedAtOnce:
                if not again:
                    raise
                await self._make_ready(method, answer.notices)
                answer.result = await self._exchange(method, params)
        except (Refused, WorkerError) as exc:
            answer.error = exc
        if method == "open_dataset":
            # A dataset that failed to open leaves none open, and the one before it is not brought back: the caller
            # asked to leave it, and would be reading the wrong plate.
            self._open = None if answer.error else params["path"]
            self._to_reopen = None
        return answer

    def _abandoned(self, method: str, params: dict, task: asyncio.Task) -> None:
        """The caller gave up on *task*, which has now ended: keep what the next caller has to know."""
        if task.cancelled():
            return
        answer = task.result()
        self._held = answer.notices + self._held
        if method == "open_dataset":
            self._held.append(f"The cancelled open_dataset call finished: {params['path']} is the open dataset."
                              if answer.error is None else
                              "The cancelled open_dataset call failed, so no dataset is open.")

    async def _make_ready(self, method: str, notices: list[str]) -> None:
        """A running worker, with the last dataset open in it if *method* is about one."""
        if self._proc is not None and self._proc.returncode is not None:
            await self._lose(f"had stopped between requests ({_exit_words(self._proc)})")
        if self._proc is None:
            await self.start()
            if self._lost_because:
                notices.append(f"All-Well was started again, because it {self._lost_because}.")
                self._lost_because = None
        if self._to_reopen is None or method not in ABOUT_THE_OPEN_DATASET:
            return
        path, self._to_reopen = self._to_reopen, None
        try:
            await self._exchange("open_dataset", {"path": path})
        except (Refused, WorkerError) as exc:
            # Whatever the open did to this worker, trying the same dataset again would do it to the next one.
            self._to_reopen = None
            raise WorkerError(f"{path} was open before All-Well was started again, and could not be reopened: {exc} "
                              "No dataset is open. Call open_dataset.") from exc
        self._open = path
        notices.append(f"{path} was reopened after that restart.")

    async def _exchange(self, method: str, params: dict) -> dict:
        self._last_id += 1
        line = protocol.encode_request(self._last_id, method, params).encode()
        limit, sent = self._limits.get(method, DEFAULT_LIMIT_S), asyncio.get_running_loop().time()
        try:
            return _read_reply(await self._talk(line, limit), self._last_id)
        except _Lost as exc:
            at_once = exc.stopped and asyncio.get_running_loop().time() - sent < _AT_ONCE_S
            await self._lose(f"{exc} during {method}")
            raise (_StoppedAtOnce if at_once else WorkerError)(f"{method} was not answered: All-Well {exc}. {self._see_log()} "
                              "The next request starts it again.") from exc
        except WorkerError as exc:
            raise WorkerError(f"{exc} {self._see_log()}") from exc

    async def _talk(self, send: bytes, limit_s: float) -> bytes:
        """Write *send*, then read one whole line, all within *limit_s*. Raises :class:`_Lost`."""
        proc = self._proc

        async def turn() -> bytes:
            # A worker that has gone cannot be written to; the empty read that follows is what reports it.
            with contextlib.suppress(ConnectionError):
                proc.stdin.write(send)
                await proc.stdin.drain()
            return await proc.stdout.readline()

        loop = asyncio.get_running_loop()
        deadline = loop.time() + limit_s
        task = asyncio.create_task(turn())
        try:
            while not task.done():
                left = deadline - loop.time()
                if left <= 0:
                    raise _Lost(f"was stopped for taking longer than {limit_s:g} s")
                # Watched beside the read, because a process the worker started can hold the pipe open after it.
                exited = proc.returncode is not None
                await asyncio.wait({task}, timeout=min(left, _EXIT_GRACE_S if exited else _POLL_S))
                if exited and not task.done():
                    _kill_group(proc)
                    raise _Lost(f"stopped ({_exit_words(proc)})", stopped=True)
            line = task.result()
        except ValueError as exc:
            raise _Lost(f"wrote a line longer than {LINE_LIMIT_BYTES} bytes") from exc
        except OSError as exc:
            raise _Lost(f"could not be read from ({exc})") from exc
        finally:
            task.cancel()
        if not line.endswith(b"\n"):
            await _exited(proc, _EXIT_GRACE_S)
            _kill_group(proc)
            raise _Lost(f"stopped ({_exit_words(proc)})", stopped=True)
        return line

    async def _lose(self, because: str) -> None:
        """End the worker and remember what the next request has to put back and say."""
        proc, self._lost_because = self._proc, because
        self._to_reopen = self._open or self._to_reopen
        self._open = None
        self.kill()
        await _exited(proc, _EXIT_GRACE_S)
        _let_go(proc)
        self._proc = None

    def _see_log(self) -> str:
        return f"Its log is {self._log_path}." if self._log_path else "Its log is in the client's log of this server."


def _read_json(line: bytes) -> dict:
    try:
        data = json.loads(line)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise _Lost(f"wrote something that is not a reply: {line[:200].decode('utf-8', 'replace').strip()!r}")
    return data


def _read_hello(line: bytes) -> Hello:
    hello = _read_json(line).get("hello")
    if not isinstance(hello, dict):
        raise _Lost("did not say hello first")
    if missing := hello.get("missing"):
        return Hello("", (), tuple(map(str, missing)))
    version, spoken = hello.get("app_version"), hello.get("protocol")
    unknown = protocol.not_known_to(hello.get("params"))
    if spoken != PROTOCOL_VERSION:
        older = not isinstance(spoken, int) or spoken < PROTOCOL_VERSION
        why = f"it speaks protocol {spoken} and this server speaks {PROTOCOL_VERSION}"
    else:
        # An app that knows more than this server is no obstacle: what it is not asked for is left at its default.
        older, why = bool(unknown), f"it does not know {', '.join(unknown[:5])}{' and more' if unknown[5:] else ''}"
    if older:
        raise _Lost(f"is All-Well {version}, which is older than this server: {why}. Install the newest All-Well, or use "
                    f"the server that came with {version}")
    if spoken != PROTOCOL_VERSION:
        raise _Lost(f"is All-Well {version}, which is newer than this server: {why}. Install the server, or the extension, "
                    f"that came with {version}")
    methods = hello.get("methods")
    if not isinstance(methods, list):
        raise _Lost("did not say which methods it answers")
    return Hello(str(version), tuple(map(str, methods)))


def _read_reply(line: bytes, id: int) -> dict:
    reply = _read_json(line)
    if reply.get("id") != id:
        raise _Lost(f"answered request {reply.get('id')} when asked {id}")
    result, error = reply.get("result"), reply.get("error")
    if reply.get("ok") is True and isinstance(result, dict):
        return result
    if reply.get("ok") is False and isinstance(error, dict) and error.get("kind") in (REFUSED, FAILED):
        message = str(error.get("message"))
        if error["kind"] == REFUSED:
            raise Refused(message, error.get("available"))
        raise WorkerError(f"All-Well failed: {message}")
    raise _Lost("wrote a reply that is neither a result nor an error")


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    """Kill *proc* and what it started. Also for a worker that has just exited and may have left something behind, but
    not for one found dead later: by then its number can belong to another process."""
    # PermissionError is macOS's answer for a group whose only member has exited and is not reaped yet.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()


async def _exited(proc: asyncio.subprocess.Process, within_s: float) -> None:
    """Wait for *proc* to exit. Not ``proc.wait()``, which on some Pythons also waits for every holder of its pipes."""
    deadline = asyncio.get_running_loop().time() + within_s
    while proc.returncode is None and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.02)


def _let_go(proc: asyncio.subprocess.Process) -> None:
    """Close this side of *proc*'s pipes. asyncio offers no public way (the MCP SDK does the same), and left to the
    garbage collector it happens after the event loop has gone, which prints an exception into the client's log."""
    transport = getattr(proc, "_transport", None)
    if transport is not None:
        transport.close()


def with_conda_folders(python: str, environ=None) -> dict[str, str]:
    """The environment for *python*, with its conda environment's folders on ``PATH`` if it is in one. A client starts this server
    outside any activated environment, and a conda Python on Windows may then fail to load libraries that lie in them."""
    env = dict(os.environ if environ is None else environ)
    folder = Path(python).parent
    if (folder / "conda-meta").is_dir():
        places = [folder, *(folder / "Library" / part for part in ("mingw-w64/bin", "usr/bin", "bin")), folder / "Scripts", folder / "bin"]
        env["PATH"] = os.pathsep.join([*map(str, places), *filter(None, [env.get("PATH")])])
        env["CONDA_PREFIX"] = str(folder)
    return env


def _exit_words(proc: asyncio.subprocess.Process) -> str:
    code = proc.returncode
    if code is None:
        return "its output closed while it was still running"
    return f"signal {-code}" if code < 0 else f"exit code {code}"
