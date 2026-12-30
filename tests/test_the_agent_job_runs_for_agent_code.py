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
#: What no rule below derives: the job's own gate, what builds the bundle and drives it as installed, the painted
#: nanowell plate's helpers, the stand-in cluster, and the block every save of the worker goes through.
NAMED = (".github/workflows/ci.yml", "scripts/build_mcpb.py", "tests/_installed_app.py",
         "tests/_nanowell_czi_plate.py", "tests/_standin_remote.py", "review/persistence/checked_update.py")


def _ci_text() -> str:
    return (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def _step(ci: str, name: str) -> str:
    """The text of the workflow step called *name*, up to the next step or job."""
    found = re.search(rf"^      - name: {re.escape(name)}\n(.*?)(?=^      - |^  \S|\Z)", ci, re.M | re.S)
    assert found, f"ci.yml has no step named {name!r}"
    return found.group(1)


def _pattern(ci: str) -> str:
    step = _step(ci, STEP)
    greps = re.findall(r"\bgrep\b[^\n]*", step)
    assert len(greps) == 1, f"the step {STEP!r} must decide by one grep, and holds {len(greps)}: {greps}"
    excluding = re.findall(r"--invert-match|\bgrep\s+(?:-\w+\s+)*-\w*v|!\s*grep|:!|:\(exclude\)", step)
    assert not excluding, f"the step {STEP!r} excludes paths ({excluding}); this test reads only what it includes"
    found = re.search(r"grep -qE '([^']+)'", step)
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


def _module_files(tree: ast.Module) -> set[str]:
    """The repository's files that *tree* imports, anywhere in it; ``from a import b`` names ``a/b.py`` if it is one."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                joined = f"{node.module}.{alias.name}"
                names.add(joined if _file_of(joined) else node.module)
    return {found for found in map(_file_of, names) if found}


def _file_of(module: str) -> str | None:
    base = module.replace(".", "/")
    return next((p for p in (f"{base}.py", f"{base}/__init__.py") if (REPO_ROOT / p).is_file()), None)


def _helpers_of_the_job_tests(ci: str) -> set[str]:
    """Every module under ``tests/`` that the test files the job runs import, directly or through another."""
    found: set[str] = set()
    todo = [p for p in _named_by_the_run_steps(ci) if p.startswith("tests/")]
    while todo:
        for path in _module_files(parse_source(REPO_ROOT / todo.pop())):
            if path.startswith("tests/") and path not in found:
                found.add(path)
                todo.append(path)
    return found


def _worker_imports() -> set[str]:
    return _module_files(parse_source(REPO_ROOT / WORKER))


def required_paths(ci: str) -> set[str]:
    """Every path whose change the agent job must run for."""
    server = {rel(p) for p in (REPO_ROOT / "agent").rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    return (server
            | {WORKER, "allwell_check.py", "all_well_launcher.py", "requirements-agent.txt"}
            | set(NAMED)
            | _importers()
            | _worker_imports()
            | _helpers_of_the_job_tests(ci)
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
    # One helper imported by a job test directly, one only through another helper, one inside a function.
    assert {"tests/fixtures/compare_dataset.py", "tests/_pdf_pages.py",
            "tests/_nanowell_anchor_plate.py",
            "tests/_nanowell_synth.py"} <= _helpers_of_the_job_tests(ci)
    assert {"allwell_report.py", "review/core/headless_session.py", "widgets/menu_exec.py"} <= _worker_imports()
    for path in homes.values():
        assert (REPO_ROOT / path).is_file(), path


def _alternatives(pattern: str) -> list[str]:
    """The top-level alternatives of ``^(a|b|…)``."""
    assert pattern.startswith("^(") and pattern.endswith(")"), pattern
    parts, depth = [""], 0
    for char in pattern[2:-1]:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "|" and not depth:
            parts.append("")
        else:
            parts[-1] += char
    return parts


def test_every_alternative_of_the_pattern_is_needed_by_a_required_path():
    """So an alternative cannot be deleted while this file stays green."""
    ci = _ci_text()
    parts, paths = _alternatives(_pattern(ci)), required_paths(ci)
    unheld = [part for part in parts
              if all(re.search("^(" + "|".join(p for p in parts if p != part) + ")", path) for path in paths)]
    assert not unheld, f"no required path depends on {unheld}; name one in NAMED or drop it from ci.yml"


def test_the_named_paths_exist():
    assert [p for p in NAMED if not (REPO_ROOT / p).is_file()] == []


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
