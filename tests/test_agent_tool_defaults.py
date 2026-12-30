"""An agent tool's default is its request's default, written once, in ``agent/protocol.py``.

Read from the syntax tree, because the tool modules need the agent's Python (``mcp``), which this lane does not have.
"""

from __future__ import annotations

import ast
import dataclasses
import subprocess

from agent import protocol
from agent.mcp_server import detach
from tests._repo_scan import REPO_ROOT, parse_source

TOOLS = sorted((REPO_ROOT / "agent" / "mcp_server" / "tools").glob("*.py"))


def _tools_with_a_request():
    """``(function, its request's dataclass)`` for every tool that sends a request the protocol names."""
    for path in TOOLS:
        for fn in ast.walk(parse_source(path)):
            if not isinstance(fn, ast.AsyncFunctionDef):
                continue
            for call in ast.walk(fn):
                if (isinstance(call, ast.Call) and getattr(call.func, "id", "") in ("ask", "picture") and call.args
                        and isinstance(call.args[0], ast.Constant)):
                    yield fn, protocol.METHODS[call.args[0].value]
                    break


def test_no_tool_types_out_a_default_its_request_has():
    seen, restated = 0, []
    for fn, request in _tools_with_a_request():
        defaults = {f.name: f.default for f in dataclasses.fields(request)}
        args = fn.args
        pairs = [*zip(args.args[len(args.args) - len(args.defaults):], args.defaults), *zip(args.kwonlyargs, args.kw_defaults)]
        for arg, default in pairs:
            if arg.arg not in defaults or default is None:
                continue
            seen += 1
            if isinstance(default, ast.Constant) and default.value is not None and default.value == defaults[arg.arg]:
                restated.append(f"{fn.name}.{arg.arg} = {default.value!r}: write protocol.{request.__name__}.{arg.arg}")
    assert seen > 100, "the scan no longer finds the tools"
    assert not restated, "\n".join(restated)


def test_a_child_gets_a_group_of_its_own_on_each_system(monkeypatch):
    monkeypatch.setattr(detach.os, "name", "posix")
    assert detach.detached_kwargs() == {"start_new_session": True}
    monkeypatch.setattr(detach.os, "name", "nt")
    monkeypatch.setattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    assert detach.detached_kwargs() == {"creationflags": 0x08000200}
