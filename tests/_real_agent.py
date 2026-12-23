"""All-Well as an AI agent meets it: a real MCP client, the real server and the real worker, each in its own process.

The server needs a package that cannot be installed beside the app's, so the client and the server run in another Python,
named by ``ALLWELL_AGENT_PYTHON``: one made from ``requirements-agent.txt``. Without it the tests that need it skip and say
so; ``ALLWELL_AGENT_REQUIRED=1`` makes that a failure.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from tests._repo_scan import REPO_ROOT

PYTHON_ENV, REQUIRED_ENV = "ALLWELL_AGENT_PYTHON", "ALLWELL_AGENT_REQUIRED"


def agent_python() -> str:
    """The Python the server runs in. Skips the test when there is none, unless the environment says there must be."""
    import pytest

    python = os.environ.get(PYTHON_ENV, "")
    if not python:
        why = f"{PYTHON_ENV} does not name a Python with the MCP server's packages (requirements-agent.txt)"
    elif subprocess.run([python, "-c", "import mcp"], capture_output=True, timeout=60).returncode:
        why = f"{PYTHON_ENV}={python} cannot import mcp (requirements-agent.txt)"
    else:
        return python
    if os.environ.get(REQUIRED_ENV) == "1":
        pytest.fail(why)
    pytest.skip(why)


@dataclass
class Answer:
    """What the agent got back from one tool."""

    is_error: bool
    text: str
    data: dict | None
    pictures: list[bytes]


def says_yes(form: dict) -> dict:
    """The person ticks the form's one box."""
    return {"action": "accept", "content": {name: True for name in form["properties"]}}


def says_no(_form: dict) -> dict:
    return {"action": "decline"}


def server_command(python: str, allow: list[Path], logs: Path) -> list[str]:
    """What a person's MCP configuration holds, with the Python running this as the app's."""
    allowed = [part for folder in allow for part in ("--allow", str(folder))]
    return [python, "-m", "agent.mcp_server", "--app-python", sys.executable, *allowed, "--log-dir", str(logs)]


def _children(pid: int) -> list[int]:
    return [int(child) for task in Path(f"/proc/{pid}/task").iterdir() for child in (task / "children").read_text().split()]


class RealAgent:
    """One client session. ``person`` answers what the client asks them, and ``asked`` holds what they were shown."""

    def __init__(self, tmp_path: Path, allow: list[Path], *, person: Callable[[dict], dict] = says_yes,
                 can_ask: bool = True) -> None:
        python = agent_python()
        self.person, self.asked, self.logs = person, [], tmp_path / "logs"
        self.state = tmp_path / "state"
        self.state.mkdir(exist_ok=True)
        command = server_command(python, allow, self.logs)
        env = {**os.environ, "ALLWELL_STATE_DIR": str(self.state)}
        settings = {"command": command[0], "args": command[1:], "cwd": str(REPO_ROOT), "env": env, "can_ask": can_ask}
        self._stderr = (tmp_path / "client-stderr.txt").open("w")
        self.proc = subprocess.Popen([python, str(REPO_ROOT / "tests" / "_mcp_client_process.py"), json.dumps(settings)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._stderr, text=True)
        self.ready = self._read()["ready"]

    def log(self) -> str:
        log = self.logs / "worker.log"
        return log.read_text(errors="replace") if log.exists() else ""

    def _read(self) -> dict:
        line = self.proc.stdout.readline()
        assert line, f"the client ended: {Path(self._stderr.name).read_text()[-3000:]}\n{self.log()[-3000:]}"
        return json.loads(line)

    def _send(self, what: dict) -> None:
        self.proc.stdin.write(json.dumps(what) + "\n")
        self.proc.stdin.flush()

    def call(self, tool: str, **arguments) -> Answer:
        self._send({"tool": tool, "arguments": arguments})
        while "asks" in (said := self._read()):
            self.asked.append(said["asks"])
            self._send(self.person(said["form"]))
        return Answer(said["is_error"], said["text"], said["data"], [base64.b64decode(p) for p in said["pictures"]])

    def do(self, tool: str, **arguments) -> dict:
        """What *tool* answered, which must not be an error."""
        got = self.call(tool, **arguments)
        assert not got.is_error, f"{tool}: {got.text}\n{self.log()[-3000:]}"
        return got.data

    def refused(self, tool: str, **arguments) -> str:
        """What *tool* said in refusing."""
        got = self.call(tool, **arguments)
        assert got.is_error, f"{tool} was not refused: {got.text[:2000]}"
        return got.text

    def worker(self) -> int:
        """The process id of the All-Well worker that serves this session: the server's child, the client's grandchild."""
        (server,) = _children(self.proc.pid)
        (worker,) = _children(server)
        return worker

    def follow(self, job_id: str, *, limit_s: float) -> dict:
        """The job's last status, once it has ended, waiting as the server's instructions say to."""
        deadline = time.monotonic() + limit_s
        while (status := self.do("job_status", job_id=job_id, wait_s=110))["state"] in ("starting", "running", "stopping"):
            assert time.monotonic() < deadline, f"job {job_id} had not ended after {limit_s:.0f} s: {status}"
        return status

    def __enter__(self) -> RealAgent:
        return self

    def __exit__(self, *_exc) -> None:
        self.proc.stdin.close()
        try:
            self.proc.wait(30)
        finally:
            self.proc.kill()
            self.proc.stdout.close()
            self._stderr.close()
