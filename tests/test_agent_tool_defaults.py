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


def _is_the_requests_default(default: ast.expr, param: str, requests, field: dataclasses.Field) -> bool:
    """Whether *default* is the default of *param* in one of the *requests* the tool sends, read from the protocol.

    That is ``protocol.<Request>.<param>``, or ``int()`` of it. Three forms have no class attribute to be read from: an
    empty list or dict for a field that starts as one, and the constructor of the settings model for a field whose
    ``default_factory`` is the protocol's dataclass of the same name. ``None`` is the request's own default only where
    the field starts as ``None``.
    """
    source = default
    if isinstance(source, ast.Call) and getattr(source.func, "id", None) == "int" and len(source.args) == 1:
        source = source.args[0]
    if ast.unparse(source) in {f"protocol.{r.__name__}.{param}" for r in requests if hasattr(r, param)}:
        return True
    factory = field.default_factory
    if isinstance(default, ast.Call):
        return (isinstance(default.func, ast.Name) and not default.args and not default.keywords
                and factory is not dataclasses.MISSING and default.func.id == factory.__name__)
    try:
        value = ast.literal_eval(default)
    except ValueError:
        return False
    if value is None:
        return field.default is None
    return factory is not dataclasses.MISSING and value == factory()


#: A function whose request is not a tool's, so the scan need not see it through a lambda: ``(function, method)``.
_LAMBDAS_THAT_ARE_NO_TOOL = {("__init__", "open_dataset")}   # the kit's loader, which the kit itself calls


def _hidden_requests(trees):
    """Every use of a request wrapper that :func:`_tools_with_a_request` would not see: ``(the scope, what is wrong)``.

    A tool's request is read from a call that names the method as its first argument. So a wrapper may only be called
    that way (or handed on the ``method`` its own caller named), taken off the kit under its own name, and not called
    inside a lambda: a ``functools.partial``, an alias, ``method=`` or a computed name would send a request whose
    parameters go unchecked.
    """
    wrappers = _request_wrappers(trees)

    def is_wrapper(node):
        if isinstance(node, ast.Name):
            return node.id in wrappers and isinstance(node.ctx, ast.Load)
        return (isinstance(node, ast.Attribute) and node.attr in wrappers and isinstance(node.ctx, ast.Load)
                and getattr(node.value, "id", None) in {"kit", "self"})

    def _locals(fn):
        a = fn.args
        found = {arg.arg for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg] if arg is not None}
        found |= {n.name for n in fn.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and "method" not in [arg.arg for arg in n.args.args]}
        for statement in ast.walk(fn):
            if isinstance(statement, ast.Assign) and not any(is_wrapper(v) for v in ast.walk(statement.value)):
                found |= {n.id for t in statement.targets for n in ast.walk(t) if isinstance(n, ast.Name)}
        return found

    def walk(node, scope, own, in_lambda):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # A local of a wrapper's name is not that wrapper: a parameter, a variable, or a function of its own that
            # takes no ``method`` (the resolver the kit builds is called ask).
            own = own | _locals(node)
            scope = node.name
        in_lambda = in_lambda or isinstance(node, ast.Lambda)
        if isinstance(node, ast.Assign):
            targets, value = node.targets[0], node.value
            pairs = (zip(targets.elts, value.elts) if isinstance(targets, ast.Tuple) and isinstance(value, ast.Tuple)
                     else [(targets, value)])
            for target, item in pairs:
                if not (is_wrapper(item) and getattr(target, "id", None) == getattr(item, "attr", None)):
                    yield from walk(item, scope, own, in_lambda)
            return
        if isinstance(node, ast.Call) and is_wrapper(node.func):
            first = node.args[0] if node.args else None
            method = getattr(first, "value", None)
            if not (isinstance(method, str) or (getattr(first, "id", None) == "method" and scope in wrappers)):
                yield scope, f"{ast.unparse(node)}: name the method as the first argument"
            elif in_lambda and (scope, method) not in _LAMBDAS_THAT_ARE_NO_TOOL:
                yield scope, f"{ast.unparse(node)}: a lambda that sends a request is not followed"
            for child in [*node.args, *node.keywords]:
                yield from walk(child, scope, own, in_lambda)
            return
        if is_wrapper(node) and getattr(node, "id", None) not in own:
            yield scope, f"{ast.unparse(node)}: a wrapper passed on or renamed is not followed"
            return
        for child in ast.iter_child_nodes(node):
            yield from walk(child, scope, own, in_lambda)

    return [found for tree in trees for found in walk(tree, "<module>", frozenset(), False)]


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
            if not _is_the_requests_default(default, arg.arg, requests, field):
                restated.append(f"{fn.name}.{arg.arg} = {ast.unparse(default)}: "
                                f"write protocol.{request.__name__}.{arg.arg}")
    return tools, seen, restated


def test_no_tool_types_out_a_default_its_request_has():
    tools, seen, restated = _scan([parse_source(path) for path in TOOLS])
    assert seen > 100, f"the scan no longer finds the tools ({tools} tools, {seen} defaults)"
    assert not restated, "\n".join(restated)


def test_no_tool_sends_a_request_the_scan_does_not_see():
    hidden = _hidden_requests([parse_source(path) for path in TOOLS])
    assert not hidden, "\n".join(f"{scope}: {what}" for scope, what in hidden)


def test_the_one_lambda_left_out_is_still_there():
    lambdas = {(fn.name, call.args[0].value) for path in TOOLS for fn in ast.walk(parse_source(path))
               if isinstance(fn, ast.FunctionDef) for node in ast.walk(fn) if isinstance(node, ast.Lambda)
               for call in ast.walk(node) if isinstance(call, ast.Call) and _name_of(call) == "ask"}
    assert _LAMBDAS_THAT_ARE_NO_TOOL <= lambdas


@pytest.mark.parametrize("body", [
    "    draw = functools.partial(ask, 'draw_plot')\n    return await draw(dpi=dpi)",
    "    draw = lambda **p: ask('draw_plot', **p)\n    return await draw(dpi=dpi)",
    "    draw = kit.ask\n    return await draw('draw_plot', dpi=dpi)",
    "    draw = ask\n    return await draw('draw_plot', dpi=dpi)",
    "    return await ask(method='draw_plot', dpi=dpi)",
    "    return await ask(NAME, dpi=dpi)",
    "    ask = kit.ask\n    go = ask\n    return await go('draw_plot', dpi=dpi)",
])
def test_a_request_sent_round_about_is_refused(body):
    assert _hidden_requests([ast.parse(f"async def draw_plot(dpi=90):\n{body}\n")]) != []


@pytest.mark.parametrize("default", [
    "protocol.StopJob.force",                  # another request's, which this tool does not send
    "protocol.PlanSubset.after_jobs",          # its own request, another parameter
    "IN_PLACE",                                # held in a module constant
    "bool()",
    "protocol.PlanSubset.in_place or True",
])
def test_a_default_must_be_the_same_parameter_of_a_request_the_tool_sends(default):
    source = f"async def plan_subset(in_place={default}):\n    return await ask('plan_subset', in_place=in_place)\n"
    assert _scan([ast.parse(source)])[2] == [
        f"plan_subset.in_place = {default}: write protocol.PlanSubset.in_place"]


def test_a_local_that_only_shares_a_wrappers_name_is_left_alone():
    source = """
def _kind_of(picture: str) -> str:
    return picture[:1]

async def explain_value(dpi=protocol.DrawPlot.dpi):
    picture = drawn()
    return {**picture, **await ask("draw_plot", dpi=dpi)}
"""
    assert _hidden_requests([ast.parse(source)]) == []


def test_the_int_of_the_protocols_value_and_a_settings_model_are_read_from_it():
    source = """
async def volume_image(azimuth=int(protocol.VolumeImage.azimuth)):
    return await ask("volume_image", azimuth=azimuth)

async def plan_run(settings=RunSettings()):
    return await ask("plan_run", settings=settings)
"""
    assert _scan([ast.parse(source)])[2] == []
    assert len(_scan([ast.parse(source.replace("RunSettings()", "ConversionSettings()"))])[2]) == 1
    assert len(_scan([ast.parse(source.replace("RunSettings()", "RunSettings(chunk=1)"))])[2]) == 1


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
