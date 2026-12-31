"""An agent tool's default is its request's default, written once, in ``agent/protocol.py``.

Read from the syntax tree, because the tool modules need the agent's Python (``mcp``), which this lane does not have.
"""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import subprocess

import pytest

from agent import protocol
from agent.mcp_server import approval_windows, detach
from tests._repo_scan import REPO_ROOT, parse_source

TOOLS = sorted((REPO_ROOT / "agent" / "mcp_server" / "tools").glob("*.py"))


def _name_of(call):
    return getattr(call.func, "id", None) or getattr(call.func, "attr", None)


def _request_wrappers(trees) -> set[str]:
    """``ask``, and every function that hands the method name it was given on to it, however many functions deep."""
    functions = [fn for tree in trees for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))]
    wrappers = {"ask"}
    while True:
        found = {
            fn.name for fn in functions
            if "method" in [a.arg for a in fn.args.args if a.arg != "self"][:1]
            and any(isinstance(c, ast.Call) and _name_of(c) in wrappers and c.args
                    and getattr(c.args[0], "id", None) == "method" for c in ast.walk(fn))
        }
        if found <= wrappers:
            return wrappers
        wrappers |= found


def _tools_with_a_request(trees):
    """``(function, the dataclasses of the requests it sends)`` for every function that names a method it sends."""
    wrappers = _request_wrappers(trees)
    for tree in trees:
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.AsyncFunctionDef):
                continue
            requests = [protocol.METHODS[call.args[0].value] for call in ast.walk(fn)
                        if isinstance(call, ast.Call) and _name_of(call) in wrappers and call.args
                        and isinstance(call.args[0], ast.Constant)]
            if requests:
                yield fn, requests


def _is_typed_out(default: ast.expr, field: dataclasses.Field) -> bool:
    """Whether *default* is a value written here rather than read from the protocol. ``None`` is the request's own
    default only where the field starts as ``None``; over any other default it is a second, different value. An
    empty list for a field that starts as one (``default_factory``) has no class attribute to be read from."""
    try:
        value = ast.literal_eval(default)
    except ValueError:
        return False
    if value is None:
        return field.default is not None
    return field.default_factory is dataclasses.MISSING or value != field.default_factory()


def _scan(trees):
    """``(tools seen, defaults looked at, the ones typed out)``."""
    tools, seen, restated = 0, 0, []
    for fn, requests in _tools_with_a_request(trees):
        tools += 1
        fields = {f.name: (request, f) for request in reversed(requests) for f in dataclasses.fields(request)}
        args = fn.args
        positional = [*args.posonlyargs, *args.args]
        pairs = [*zip(positional[len(positional) - len(args.defaults):], args.defaults),
                 *zip(args.kwonlyargs, args.kw_defaults)]
        for arg, default in pairs:
            if arg.arg not in fields or default is None:
                continue
            seen += 1
            request, field = fields[arg.arg]
            if _is_typed_out(default, field):
                restated.append(f"{fn.name}.{arg.arg} = {ast.unparse(default)}: "
                                f"write protocol.{request.__name__}.{arg.arg}")
    return tools, seen, restated


def test_no_tool_types_out_a_default_its_request_has():
    tools, seen, restated = _scan([parse_source(path) for path in TOOLS])
    assert seen > 100, f"the scan no longer finds the tools ({tools} tools, {seen} defaults)"
    assert not restated, "\n".join(restated)


_WRAPPED = """
async def ask_of_run(method, **params):
    return await ask(method, **params)

async def ask_of_run_again(method, **params):
    return await ask_of_run(method, **params)

async def plan_run(replace: bool = False, path: str | None = None, after_job=None):
    return await ask_of_run("plan_run", replace=replace)

async def plan_subset(in_place: bool = False):
    return await ask_of_run_again("plan_subset", in_place=in_place)

async def draw_plot(*, dpi: int = 90):
    return await picture("draw_plot", dpi=dpi)

async def picture(method, **params):
    return await kit.ask(method, **params)
"""


def test_the_scan_bites_through_every_wrapper_and_on_a_value_that_has_drifted():
    assert protocol.DrawPlot.dpi != 90, "the drifted case needs a value that is not the protocol's"
    tools, _seen, restated = _scan([ast.parse(_WRAPPED)])
    assert tools == 3
    assert restated == ["plan_run.replace = False: write protocol.PlanRun.replace",
                        "plan_subset.in_place = False: write protocol.PlanSubset.in_place",
                        "draw_plot.dpi = 90: write protocol.DrawPlot.dpi"]


def test_the_scan_leaves_alone_what_is_read_from_the_protocol_and_an_empty_list():
    clean = """
async def plan_run(replace=protocol.PlanRun.replace, path=None):
    return await ask("plan_run", replace=replace)

async def plan_subset(after_jobs=[]):
    return await ask("plan_subset", after_jobs=after_jobs)
"""
    assert _scan([ast.parse(clean)])[2] == []
    assert _scan([ast.parse(clean.replace("after_jobs=[]", "after_jobs=['j1']"))])[2] == [
        "plan_subset.after_jobs = ['j1']: write protocol.PlanSubset.after_jobs"]


def test_a_child_gets_a_group_of_its_own_on_each_system(monkeypatch):
    real = detach.os.name
    monkeypatch.setattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    said = {}
    for name in ("posix", "nt"):
        monkeypatch.setattr(detach.os, "name", name)
        said[name] = detach.detached_kwargs()
    monkeypatch.setattr(detach.os, "name", real)        # before an assert: a failure cannot be reported under another name
    assert said == {"posix": {"start_new_session": True}, "nt": {"creationflags": 0x08000200}}


def test_the_approval_window_is_started_detached(monkeypatch):
    seen = {}

    class NotStarted(Exception):
        pass

    async def spawn(*_command, **kwargs):
        seen.update(kwargs)
        raise NotStarted

    monkeypatch.setattr(approval_windows.asyncio, "create_subprocess_exec", spawn)
    windows = approval_windows.ApprovalWindows(["all-well"])
    with pytest.raises(NotStarted):
        asyncio.run(windows._show(None, "text", "yes"))
    assert detach.detached_kwargs().items() <= seen.items() and seen["cwd"] == approval_windows.REPO
