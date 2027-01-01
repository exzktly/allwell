"""Code that is started by path, or shipped without the rest of the repository, imports only what is there.

``python some/folder/file.py`` puts the file's folder on ``sys.path``, not the repository root, so a module-level import of
the repository's own packages ends the run in ``ModuleNotFoundError`` before the file can put the root there. The same
happens in a bundle or an upload that holds only part of the tree. The app's own tests never see either, because pytest
has the whole repository importable.
"""
from __future__ import annotations

import ast
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from services import remote_manifest
from tests._repo_scan import parse_source

ROOT = Path(__file__).resolve().parents[1]

#: Every file the app, a script or a person starts as ``python <path>``, and what starts it. ``--help`` must be harmless.
STARTED_BY_PATH = {
    "allwell.py": "a person, and the shortcuts",
    "allwell_agent.py": "agent/run_windows.py and the MCP server's supervisor",
    "allwell_check.py": "agent/check/run.py",
    "allwell_report.py": "a person",
    "all_well_launcher.py": "PyInstaller boots it",
    "process_microscopy.py": "services/pipeline_service.py and the remote runner",
    "pipeline/well_plate_zipper.py": "datasets/import_loose/zipper.py",
    "services/remote_bootstrap.py": "the Remotes dialog and scripts/bootstrap_remote.sh / .ps1",
    "services/nanowell_preview_job.py": "itself, as the preview's child process",
    "agent/mcp_server/plain_question.py": "agent/mcp_server/__main__.py",
    "review/features/tracking/_motile_launcher.py": "review/features/tracking/_motile_env.py",
    "review/features/view_3d/_gl_probe.py": "review/features/view_3d/controller.py",
    "review/features/view_3d/_gl_still.py": "the 3-D still, in a process of its own",
    "scripts/connect_claude.py": "agent/connecting.py",
}
# Not here, because nothing starts them by path: agent/job_process.py (`-m`, agent/jobs.py), pipeline/tracking.py and
# pipeline/tracking_check.py (`-m`, services/tracking_env.py and tracking_launch.py),
# pipeline/nanowell_square_calibration.py (`-m`, or the launcher's sentinel) and agent/mcpb/start.py (run from the
# bundle's root, where build_mcpb.py puts it beside `agent/`).


@pytest.mark.parametrize("path", sorted(STARTED_BY_PATH))
def test_a_file_started_by_path_finds_its_imports(path, tmp_path):
    if path.startswith("review/features/") and not (ROOT / path).parent.is_dir():
        pytest.skip("this build leaves the feature out")
    assert (ROOT / path).is_file(), f"{path} is gone: take it off the roster, or name the file that took its place"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["QT_QPA_PLATFORM"] = "offscreen"
    done = subprocess.run([sys.executable, str(ROOT / path), "--help"], cwd=tmp_path, env=env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=180)
    assert "ModuleNotFoundError" not in done.stderr, f"{path}: {done.stderr.strip().splitlines()[-1]}"


def _at_module_scope(tree: ast.Module):
    """The imports that run when the module is loaded (not in a function, ``TYPE_CHECKING`` or ``__main__``)."""
    todo = list(tree.body)
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if isinstance(node, ast.If) and {"TYPE_CHECKING", "__name__"} & {
                getattr(n, "id", getattr(n, "attr", None)) for n in ast.walk(node.test)}:
            todo += node.orelse
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        else:
            todo += [c for c in ast.iter_child_nodes(node) if isinstance(c, (ast.stmt, ast.excepthandler))]


def _module_of(node: ast.ImportFrom, importer: str) -> str:
    """The module *node* names, written out when the import is relative to *importer*, a path from the repository's root."""
    above = importer.split("/")[:-node.level] if node.level else []
    return ".".join([*above, *([node.module] if node.module else [])])


def test_a_relative_import_is_written_out():
    def module(line):
        return _module_of(ast.parse(line).body[0], "review/features/stats/controller.py")
    assert module("from . import state") == "review.features.stats"
    assert module("from ..spatial import collect") == "review.features.spatial"
    assert module("from util import well_token") == "util"


def _files_loaded_by(node: ast.Import | ast.ImportFrom, importer: str):
    """The repository's files that *node* loads, the packages on the way included."""
    if isinstance(node, ast.Import):
        names = [alias.name for alias in node.names]
    else:
        module = _module_of(node, importer)
        names = [module, *(f"{module}.{alias.name}" for alias in node.names)]
    for name in names:
        parts = name.split(".")
        for depth in range(1, len(parts) + 1):
            path = ROOT.joinpath(*parts[:depth])
            for file in (path.with_suffix(".py"), path / "__init__.py"):
                if file.is_file():
                    yield file.relative_to(ROOT).as_posix()


def _imports_outside(shipped: set[str]) -> list[str]:
    return sorted({f"{path} -> {target}" for path in shipped for node in _at_module_scope(parse_source(ROOT / path))
                   for target in _files_loaded_by(node, path) if target not in shipped})


def _the_extension_bundle() -> set[str]:
    spec = importlib.util.spec_from_file_location("build_mcpb_for_the_guard", ROOT / "scripts" / "build_mcpb.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    return {name for name in build.contents() if name.endswith(".py") and (ROOT / name).is_file()}


def _the_remote_upload() -> set[str]:
    files: set[str] = set()
    for entry in remote_manifest._REQUIRED_REMOTE_FILES:
        path = ROOT / entry
        found = path.rglob("*.py") if path.is_dir() else [path] if entry.endswith(".py") else []
        files |= {f.relative_to(ROOT).as_posix() for f in found}
    return files


@pytest.mark.parametrize("shipped", [_the_extension_bundle, _the_remote_upload],
                         ids=["claude-desktop-bundle", "remote-upload"])
def test_what_is_shipped_imports_only_what_is_shipped(shipped):
    files = shipped()
    assert len(files) > 5
    assert not _imports_outside(files)


def test_the_scan_sees_an_import_that_leaves_what_is_shipped():
    tree = ast.parse("from util import bounded_run\nif TYPE_CHECKING:\n    import core\ndef f():\n    import review\n")
    loaded = {target for node in _at_module_scope(tree) for target in _files_loaded_by(node, "probe.py")}
    assert loaded == {"util/__init__.py", "util/bounded_run.py"}
