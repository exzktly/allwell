"""CI's ``agent`` job runs when a pull request changes code the agent server is made of.

The job's step "Does this change touch the agent server?" matches the changed paths against one regular expression
written by hand in ``.github/workflows/ci.yml``. The import graph of ``scripts/lane_needed.py`` cannot replace it,
because the job's tests start the server, the worker and the pipeline as processes. A file the expression misses is
a change that reaches ``main`` without ``tests/test_agent_mcp_server.py``, which the fast lane skips. This test reads
the expression out of the workflow and holds it against the tree.
"""

from __future__ import annotations

import ast
import re

import pytest

from tests._repo_scan import REPO_ROOT, parse_source, python_sources, rel

STEP = "Does this change touch the agent server?"
RUN_STEPS = ("The server with a worker that pretends", "The server with the real worker, and the whole workflow")
REGISTRY = "review/features/registry.py"
WORKER = "allwell_agent.py"


def _ci_text() -> str:
    return (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def _step(ci: str, name: str) -> str:
    """The text of the workflow step called *name*, up to the next step or job."""
    found = re.search(rf"^      - name: {re.escape(name)}\n(.*?)(?=^      - |^  \S|\Z)", ci, re.M | re.S)
    assert found, f"ci.yml has no step named {name!r}"
    return found.group(1)


def _pattern(ci: str) -> str:
    found = re.search(r"grep -qE '([^']+)'", _step(ci, STEP))
    assert found, f"the step {STEP!r} holds no quoted `grep -qE` pattern"
    return found.group(1)


def _imports_agent(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module or ""]
        else:
            continue
        if any(name.split(".")[0] == "agent" for name in names):
            return True
    return False


def _importers() -> set[str]:
    return {rel(path) for path in python_sources() if _imports_agent(parse_source(path))}


def _service_homes() -> dict[str, str]:
    """``{"agent.x": "review/features/…/_agent_x.py"}`` as the feature registry declares it, read without Qt."""
    homes: dict[str, str] = {}
    for node in ast.walk(parse_source(REPO_ROOT / REGISTRY)):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if not (isinstance(key, ast.Constant) and str(key.value).startswith("agent.")):
                continue
            modules = [call.args[0].value for call in ast.walk(value)
                       if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "_import_attr"]
            assert modules, f"{REGISTRY} gives {key.value} no home this test can read"
            homes[key.value] = modules[0].replace(".", "/") + ".py"
    return homes


def _services_the_worker_names() -> set[str]:
    return {node.value for node in ast.walk(parse_source(REPO_ROOT / WORKER))
            if isinstance(node, ast.Constant) and re.fullmatch(r"agent\.[a-z_]+", str(node.value))}


def _named_by_the_run_steps(ci: str) -> set[str]:
    return {name for step in RUN_STEPS
            for name in re.findall(r"\b(?:tests|scripts)/[\w/]+\.(?:py|sh)\b", _step(ci, step))}


def _named_for_the_agent() -> set[str]:
    paths = (rel(p) for p in (REPO_ROOT / "tests").rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    return {p for p in paths if re.search("agent|mcp", p.removeprefix("tests/"))}


def required_paths(ci: str) -> set[str]:
    """Every path whose change the agent job must run for."""
    server = {rel(p) for p in (REPO_ROOT / "agent").rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    return (server
            | {WORKER, "allwell_check.py", "all_well_launcher.py", "requirements-agent.txt"}
            | _importers()
            | set(_service_homes().values())
            | _named_by_the_run_steps(ci)
            | _named_for_the_agent())


def test_every_path_of_the_agent_server_runs_the_agent_job():
    ci = _ci_text()
    pattern = re.compile(_pattern(ci))
    unmatched = sorted(p for p in required_paths(ci) if not pattern.search(p))
    assert not unmatched, (
        f"{len(unmatched)} paths do not run the agent job; widen the `grep -qE` pattern of the step {STEP!r} "
        "in ci.yml:\n  " + "\n  ".join(unmatched))


def test_the_paths_are_found_at_all():
    """Each source of paths is non-empty and whole, so an empty scan cannot pass for a matching pattern."""
    homes, ci = _service_homes(), _ci_text()
    assert _services_the_worker_names() <= set(homes), sorted(_services_the_worker_names() - set(homes))
    assert "review/features/home/triage/_agent_triage.py" in homes.values()
    assert {"ui/mcp_window/controller.py", "allwell_check.py"} <= _importers()
    assert {"tests/test_agent_mcp_server.py", "tests/test_agent_workflow.py",
            "scripts/junit_gate.py"} <= _named_by_the_run_steps(ci)
    assert "tests/test_mcp_window.py" in _named_for_the_agent()
    for path in homes.values():
        assert (REPO_ROOT / path).is_file(), path


@pytest.mark.parametrize("source, expected", [
    ("import agent", True),
    ("def f():\n    import os, agent.jobs", True),
    ("from agent import jobs", True),
    ("from agent.jobs import start", True),
    ("import agentless\nfrom review.features.agent import draw\nfrom .agent import x", False),
])
def test_an_import_of_the_agent_package_is_recognised(source, expected):
    assert _imports_agent(ast.parse(source)) is expected


def test_the_step_reader_stops_at_the_next_step():
    ci = "      - name: a\n        run: one\n      - name: b\n        run: grep -qE 'two' x\n"
    assert _step(ci, "a") == "        run: one\n"
    with pytest.raises(AssertionError, match="no step named"):
        _step(ci, "c")
