"""Drive ``allwell_agent.py`` as its MCP server does: a child process, one JSON line each way."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from tests._repo_scan import REPO_ROOT


class AgentProcess:
    """The worker, or *script* (a program that prepares ``allwell_agent`` and calls its ``main``)."""

    def __init__(self, tmp_path, script: str | None = None) -> None:
        self.log = tmp_path / "worker-stderr.txt"
        self.state = tmp_path / "state"
        self.state.mkdir(exist_ok=True)
        argv = [str(REPO_ROOT / "allwell_agent.py")] if script is None else ["-c", script]
        env = dict(os.environ, ALLWELL_STATE_DIR=str(self.state), PYTHONPATH=os.pathsep.join(
            filter(None, (str(REPO_ROOT), os.environ.get("PYTHONPATH")))))
        with self.log.open("w") as log:
            self.proc = subprocess.Popen([sys.executable, *argv], cwd=tmp_path, env=env, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=log, text=True)
        self.hello = self._read()["hello"]
        self._id = 0

    def _read(self) -> dict:
        line = self.proc.stdout.readline()
        assert line, f"the worker ended: {self.log.read_text()[-3000:]}"
        return json.loads(line)

    def send(self, line: str) -> dict:
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        return self._read()

    def ask(self, method: str, **params) -> dict:
        self._id += 1
        reply = self.send(json.dumps({"id": self._id, "method": method, "params": params}))
        assert reply["id"] == self._id
        return reply

    def __enter__(self) -> AgentProcess:
        return self

    def __exit__(self, *_exc) -> None:
        self.proc.stdin.close()
        try:
            self.proc.wait(60)
        finally:
            self.proc.kill()
            self.proc.stdout.close()
