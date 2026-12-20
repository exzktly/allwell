"""vispy and PyOpenGL are imported in one module of the app, and that module only on demand.

Below OpenGL 2.1 vispy's first draw ends the process with a segmentation fault, so All-Well's own process may not import vispy
until the graphics check, run in a child process, has drawn with it (``review/features/view_3d/probe_compute.py``). That holds
only while every import of vispy or PyOpenGL is in ``canvas_view.py`` (imported by nothing at module scope) or in the check's own
script. A module-level ``import vispy`` in ``window_view.py`` would crash the app on such a machine before any check ran, and no
other test would notice on a machine with good graphics.
"""

from __future__ import annotations

import ast

from tests._repo_scan import parse_source, python_sources, rel

GL_PACKAGES = ("vispy", "OpenGL")
#: The modules allowed to import them, each with its reason.
ALLOWED = {
    # The canvas: the one drawing module, imported only after a passing verdict.
    "review/features/view_3d/canvas_view.py",
    # The graphics check itself, which runs in a child process (python _gl_probe.py, or the launcher's --run-gl-probe).
    "review/features/view_3d/_gl_probe.py",
}
CANVAS = "review.features.view_3d.canvas_view"


def _imports(tree: ast.Module):
    """``(node, module, deferred)`` for every import in *tree*; *deferred* is whether it sits inside a function body."""
    deferred: set[int] = set()
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(fn):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    deferred.add(id(node))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node, alias.name, id(node) in deferred
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node, node.module, id(node) in deferred
            for alias in node.names:
                yield node, f"{node.module}.{alias.name}", id(node) in deferred


def _allowed(path) -> bool:
    text = str(path).replace("\\", "/")
    return any(text.endswith(a) for a in ALLOWED)


def test_vispy_and_pyopengl_are_imported_only_by_the_canvas_and_the_check():
    offenders = []
    for path in python_sources():
        if _allowed(path):
            continue
        for node, module, _deferred in _imports(parse_source(path)):
            if module.split(".")[0] in GL_PACKAGES:
                offenders.append(f"{rel(path)}:{node.lineno} imports {module}")
    assert not offenders, (
        "vispy / PyOpenGL imported outside review/features/view_3d/canvas_view.py and _gl_probe.py; a machine with OpenGL "
        "below 2.1 would crash in the app's own process:\n  " + "\n  ".join(sorted(set(offenders))))


def test_the_canvas_is_imported_only_inside_a_function():
    offenders = []
    for path in python_sources():
        for node, module, deferred in _imports(parse_source(path)):
            if (module == CANVAS or module.startswith(CANVAS + ".")) and not deferred:
                offenders.append(f"{rel(path)}:{node.lineno}")
    assert not offenders, (
        "review.features.view_3d.canvas_view imported at module scope (it imports vispy, which must wait for the graphics "
        "check):\n  " + "\n  ".join(sorted(set(offenders))))
