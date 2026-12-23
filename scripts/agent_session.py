"""One session of a language model with All-Well's MCP server, for ``agent_workflow_trial.py`` and ``agent_evaluation.py``.

Claude Code is started with All-Well's tools and no others, so it can read and make nothing except through them. What
All-Well asks a person to approve is answered by a hook, which is this file run as a program, and which writes down what
was asked. Everything of a session is in one folder: the server's configuration, the request, the record and the state.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def server_python() -> str:
    """The Python the server runs in, or the end of the program with what is missing."""
    from tests._real_agent import PYTHON_ENV

    python = os.environ.get(PYTHON_ENV, "")
    if not python or subprocess.run([python, "-c", "import mcp"], capture_output=True).returncode:
        sys.exit(f"{PYTHON_ENV} must name a Python made from requirements-agent.txt.")
    return python


def write(path: Path, what: dict) -> None:
    from util.json_write import write_json_atomic       # here, after the repository is on the path

    write_json_atomic(path, what, indent=1)


def set_up(folder: Path, python: str, allow: list[Path], request: str, *, approves: bool = True,
           env: dict[str, str] | None = None) -> None:
    """Write what one session needs into *folder*. The person agrees to all that is asked of them, or to none of it."""
    from tests._real_agent import server_command

    (folder / "state").mkdir(exist_ok=True)
    env = {**(env or {}), "ALLWELL_STATE_DIR": str(folder / "state"), "PYTHONPATH": str(REPO), "QT_QPA_PLATFORM": "offscreen"}
    command = server_command(python, allow, folder / "logs")
    write(folder / "mcp.json", {"mcpServers": {"allwell": {"command": command[0], "args": command[1:], "env": env}}})
    answer = shlex.join([sys.executable, str(Path(__file__).resolve()), "yes" if approves else "no", str(folder)])
    write(folder / "settings.json", {"hooks": {"Elicitation": [
        {"matcher": "allwell", "hooks": [{"type": "command", "command": answer}]}]}})
    (folder / "request.txt").write_text(request, encoding="utf-8")


def answer_as_the_person(answer: str, folder: Path) -> None:
    """The hook: writes down what was asked, and gives the one answer."""
    asked = json.load(sys.stdin)
    with (folder / "asked.jsonl").open("a", encoding="utf-8") as record:
        record.write(json.dumps(asked["message"]) + "\n")
    said = {"action": "decline"} if answer == "no" else {
        "action": "accept", "content": {name: True for name in asked["requested_schema"]["properties"]}}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "Elicitation", **said}}))


def ask_the_model(folder: Path, model: str | None = None, *more: str, timeout_s: float | None = None) -> int:
    """Start Claude Code on the request. *more* are flags of its own, such as a limit."""
    command = ["claude", "-p", "--strict-mcp-config", "--mcp-config", "mcp.json", "--settings", "settings.json",
               "--setting-sources", "", "--tools", "", "--allowedTools", "mcp__allwell", "--output-format", "stream-json",
               "--verbose", *(["--model", model] if model else []), *more]
    with (folder / "request.txt").open() as request, (folder / "session.jsonl").open("w") as session:
        return subprocess.run(command, cwd=folder, stdin=request, stdout=session, timeout=timeout_s).returncode


@dataclass
class Call:
    tool: str
    arguments: dict
    answer: str = ""
    refused: bool = False


@dataclass
class Session:
    calls: list[Call] = field(default_factory=list)
    reply: str = ""
    cost_usd: float = 0.0
    #: Why the session cannot be judged; "" when it ran to its end with the server there and an answer given.
    broken: str = "it left no result"

    @property
    def tools(self) -> list[str]:
        return [call.tool for call in self.calls]


def _text(content) -> str:
    return content if isinstance(content, str) else "\n".join(
        part.get("text", "") for part in content or [] if part.get("type") == "text")


def read_session(lines: Iterable[str]) -> Session:
    """What the model called, what it was answered, and its last words, from Claude Code's record."""
    session, by_id, connected = Session(), {}, False
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:          # the process was ended in the middle of a line
            session.broken = "its record is cut off"
            return session
        kind, message = event.get("type"), event.get("message") or {}
        if kind == "system" and event.get("subtype") == "init":
            connected = any(s["name"] == "allwell" and s["status"] == "connected" for s in event["mcp_servers"])
        elif kind == "assistant":
            for block in message["content"]:
                if block["type"] == "tool_use":
                    by_id[block["id"]] = call = Call(block["name"].removeprefix("mcp__allwell__"), block["input"])
                    session.calls.append(call)
        elif kind == "user" and isinstance(message.get("content"), list):
            for block in message["content"]:
                if block.get("type") == "tool_result" and block["tool_use_id"] in by_id:
                    call = by_id[block["tool_use_id"]]
                    call.answer, call.refused = _text(block.get("content")), bool(block.get("is_error"))
        elif kind == "result":
            session.reply, session.cost_usd = event.get("result") or "", event.get("total_cost_usd") or 0.0
            ended = event.get("subtype")
            session.broken = (f"it ended with {ended}: {session.reply[:200]}" if ended != "success" or event.get("is_error") else
                              "All-Well's server was not connected" if not connected else
                              "the answer is empty" if not session.reply.strip() else "")
    return session


if __name__ == "__main__":
    answer_as_the_person(sys.argv[1], Path(sys.argv[2]))
