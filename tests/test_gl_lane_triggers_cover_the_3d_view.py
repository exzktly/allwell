"""The GL lane's hand-written triggers (``tests/_lanes.py::GATES["gl"]``) cover what the 3-D view reaches, and are alive.

``scripts/lane_needed.py`` follows names through imports. It cannot follow the 3-D view's two reaches that go by a string: the
window calls the Segmentation page's stack reader through ``ctx.features.service("image_browser.read_stack")``, which the registry
resolves to ``_side_views_page.read_stack`` by a module name and an attribute name written as strings, so a change to that function
selects no lane by the graph alone (measured: removing the two path patterns left a change to ``canvas_view.py``, ``controller.py``,
``volume_compute.py`` and ``read_stack`` selecting nothing). The patterns make up for it, and this file holds the two ways they go
wrong without anything failing: a service the window starts to call that resolves to a module no pattern names, and a pattern that
stops matching any file (a rename leaves it in the list and the lane quietly runs on less).

Its reach is one hop: the modules the 3-D view's services resolve to, not what those modules call in turn. That is on purpose. A
change one hop further — inside ``review_image/collect.flatfield_field_async``, which ``image_browser.flat_plan`` builds on — selects no
GL test (measured with ``scripts/lane_needed.py gl --base``), and needs none: the GL lane checks that the window draws on real OpenGL,
while what is read (the flat-field, the Stage, the channel) is held by the fast lane's ``tests/test_view_3d_window_reads.py``. The
Segmentation page's modules reach the lane's child through the import graph as well, because ``tests/_view_3d_gl_child.py`` takes its
world (``volume_world``) from ``tests/test_side_views_page.py``, which imports the page; that import is the child's real dependency,
not an accident of it."""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

from tests import _lanes
from tests._repo_scan import parse_source

ROOT = Path(__file__).resolve().parents[1]
VIEW_3D = "review/features/view_3d"


def _patterns(gate: str = "gl") -> list[str]:
    return list(_lanes.GATES[gate][1])


def _called_service_keys() -> dict[str, str]:
    """``{key: file}`` of every ``….service("<literal>")`` and ``….query("<literal>", …)`` the 3-D view's modules call."""
    found: dict[str, str] = {}
    for path in sorted((ROOT / VIEW_3D).glob("*.py")):
        tree = parse_source(path)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("service", "query")
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                found.setdefault(node.args[0].value, path.relative_to(ROOT).as_posix())
    return found


def _module_file(key: str) -> str | None:
    """The repository file of the module the registry resolves service *key* to, ``None`` when no feature offers it."""
    from review.features.registry import build_feature_registry

    fn = build_feature_registry().service(key)
    if fn is None:
        return None
    return fn.__module__.replace(".", "/") + ".py"


def services_no_pattern_names(patterns: list[str]) -> dict[str, str]:
    """``{key: module file}`` of the services the 3-D view calls whose module no pattern in *patterns* matches."""
    missed = {}
    for key in _called_service_keys():
        target = _module_file(key)
        if target is not None and not any(re.search(p, target) for p in patterns):
            missed[key] = target
    return missed


def test_the_view_calls_the_services_this_guard_expects_to_find():
    """A guard that scans nothing passes for ever: the scan finds the Segmentation page's services and the registry resolves them."""
    keys = _called_service_keys()
    assert {"image_browser.stack_source", "image_browser.read_stack", "image_browser.flat_plan",
            "image_browser.included_ids"} <= set(keys)
    assert _module_file("image_browser.read_stack") == "review/features/image_browser/review_image/_side_views_page.py"
    assert _module_file("view_3d.open") == "review/features/view_3d/controller.py"


def test_every_service_the_3d_view_calls_is_in_a_module_the_gl_triggers_name():
    assert services_no_pattern_names(_patterns()) == {}


def test_the_guard_fires_when_the_page_pattern_is_missing():
    """Wrong implementation: a guard that passes whatever the patterns are."""
    kept = [p for p in _patterns() if "_side_views_page" not in p and "image_browser" not in p]
    missed = services_no_pattern_names(kept)
    assert set(missed) == {"image_browser.stack_source", "image_browser.read_stack", "image_browser.flat_plan",
                           "image_browser.included_ids"}
    assert set(missed.values()) == {"review/features/image_browser/review_image/_side_views_page.py"}


def test_every_gl_pattern_matches_a_tracked_file():
    tracked = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.split()
    dead = [p for p in _patterns() if not any(re.search(p, f) for f in tracked)]
    assert dead == [], f"these GL-lane triggers match no file in the repository: {dead}"
