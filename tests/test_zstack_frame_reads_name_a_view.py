"""Guard: every frame a Review feature decodes names its Z view (tracker row T3).

A stack member holds many planes, and Review's Z bar (R3) lets the user say which one they are looking at. Every
door through which Review decodes a frame therefore takes a Z keyword with a default (``ZView.MEASURED`` / ``None``),
and a default is exactly how a reader silently shows the measured frame while the bar says plane 6. This test holds
each feature's call to that door to passing the keyword **explicitly**, so a new reader has to decide which view it
shows rather than inherit one.

* **The scan surface comes from the feature registry**, not from a glob of ``review/features/``: every string
  literal ``review.features.<package>...`` in ``review/features/registry.py`` (the lazy builders, hooks, state
  factories and services name their modules that way) names a package, and the packages named are the files
  scanned. ``test_every_feature_package_is_named_by_the_registry`` holds the registry and the directory tree to
  each other, so a package mounted from elsewhere (or one the registry forgot) is a decision in
  :data:`_NOT_A_FEATURE`, never an omission.
* **The doors** are :data:`DOORS`: the called name, matched whether it is reached as a bare name (including one
  imported under another name, ``load_frame_array as _load_array``), as ``frame_load.load_frame_array``, or, for
  ``array``, as a method of ``ImageRepository`` or of the repository instance a context carries
  (``ctx.state.images``), so ``np.array`` is not a door. A call to ``pipeline.zstack.read_plane`` /
  ``read_stack`` from a feature is flagged too: a feature reads through the door (R1, R11).
* **The shared view.** The single-frame viewers (Segmentation, Playground, smFISH) show what the Z bar says, so
  their door calls (:data:`SHARED_VIEW_SITES`) must pass a value that reads ``z_view`` from the shared state.
  Every other site may pass any explicit value (``ZView.MEASURED`` for cell tiles, the Image Table's own pinned
  plane).

**What it cannot see.** A keyword reached through ``**kwargs``, a door called through a variable
(``f = load_frame_array; f(...)``) or a wrapper in another package, and a value that is explicit but wrong (a
``z_view`` named in the expression and never used) are for review. The shared-view rule looks for the
identifier ``z_view`` in the keyword's value, not for what the value then means.
"""

from __future__ import annotations

import ast
import re

from tests._repo_scan import REPO_ROOT, parse_source, python_sources, rel
from tests.test_one_image_reader import _dotted, _own_nodes, _scopes

#: Door -> the keyword that names the view. The names are R1's. ``load_well_channel`` is not a door: it returns the
#: ``(fov, tp) -> ImgRef`` map and decodes nothing, so it has no Z keyword to name (the decode that follows it is
#: ``ImageRepository.array``, which is).
DOORS: dict[str, str] = {
    "load_frame_array": "z_view",
    "load_cell": "z_view",
    "array": "z",
    "open_imgref_as_array": "z",
}

#: Reads that a feature may not make itself: it goes through a door above.
_SHARED_READERS = ("read_plane", "read_stack")

#: The receivers whose ``.array`` is ``ImageRepository.array``: the class, and the instance on ``ctx.state``.
_REPOSITORY_RECEIVERS = ("ImageRepository", "images")

#: Directories under ``review/features/`` with an ``__init__.py`` that the registry does not name, with why.
_NOT_A_FEATURE: dict[str, str] = {}

#: Door calls that may leave the keyword to its default, with why. ``"<path>::<qualname>"``; a key that stops
#: naming a door call without the keyword fails ``test_the_allowed_roster_is_live`` (CLAUDE.md §7.5 #10).
ALLOWED: dict[str, str] = {
    "review/features/image_browser/review_image/collect.py::_load_arrays_from_refs": (
        "Loads the blank-well frames for the Segmentation page's flat-field view. Blank wells are not shown under a "
        "look-only Z view (the Stage is Raw there), so this read takes no Z view and page 0 is what the design "
        "means (tracker R5, Change point 5)."
    ),
    "review/features/image_browser/review_image/renderer.py::_decode_frame": (
        "A Segmentation frame whose read is ``None`` (the frame the run measured, or a 2-D dataset) is decoded "
        "with no ``z``, as every read here was before the Z work; the other branch of the same conditional passes "
        "the read it was given. The view is chosen before this call, in ``z_frame`` from the shared view."
    ),
    "review/features/image_browser/playground/worker.py::build_reference_fields": (
        "OPEN FINDING, not a decision: samples up to ``max_samples`` frames of the well's channel to estimate the "
        "flat-field and background, and decodes each with no ``z``, so a stack member contributes page 0. No "
        "tracker row names this site; it is listed here so the guard passes today and so that deciding which "
        "plane the estimate should use removes this entry."
    ),
    "review/features/smfish/controller.py::read_image_arrays": (
        "Reads the run's measured LoG image and its label image from the run's own output archives, plane 0 of "
        "each: a stage-1 run writes one plane per field, so plane 0 is the whole image (tracker R9). The pair is "
        "the measured frame by construction, whatever the Z bar shows."
    ),
    "review/features/smfish/controller.py::read_labels": (
        "Reads the label member of the run's own output archive, plane 0, which is the whole of it (a run writes "
        "one plane per field); the same measured mask :func:`read_image_arrays` pairs with the LoG image."
    ),
    "review/features/smfish/worker.py::_process_well": (
        "Reads the run's measured LoG image and labels, plane 0 of each, to count spots and write them into the "
        "run's own per-well CSV; the counts belong to the measured image, never to a plane the viewer chose."
    ),
    "review/features/tracking/_smfish_overlay.py::Overlay.count": (
        "Counts spots on plane 0 of the run's measured smFISH output, which holds one plane per field; the "
        "docstring states it needs no Z view because the outlines and counts belong to the measured image "
        "whatever the Z bar of the viewers shows (tracker R9)."
    ),
}

#: The door calls of the single-frame viewers. Each key still calls a door
#: (``test_the_shared_view_roster_is_live``) and passes a value that reads ``z_view``.
SHARED_VIEW_SITES: dict[str, str] = {
    "review/features/image_browser/playground/controller.py::_resolve_frame": (
        "The Playground shows the plane the Z bar names: it resolves the field through ``zbar_view.dataset_z``, "
        "which starts from ``ctx.state.image_view.z_view``, and hands that view to the decode door, so the live "
        "correction and segmentation run on the frame the user is looking at."
    ),
}

_FEATURES = REPO_ROOT / "review" / "features"
_REGISTRY = _FEATURES / "registry.py"


_PACKAGE_IN_NAME = re.compile(r"review\.features\.([A-Za-z_][A-Za-z0-9_]*)")


def registry_packages() -> set[str]:
    """Feature package names the registry points at: in a string literal (the lazy builders, hooks and factories)
    or in an ``import`` / ``from ... import`` of a ``review.features.<package>`` module (the registry's own hook
    bodies; ``preview`` is named only that way)."""
    found: set[str] = set()
    for node in ast.walk(parse_source(_REGISTRY)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            names = [node.value]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        for name in names:
            found.update(_PACKAGE_IN_NAME.findall(name))
    return found


def scanned_files() -> list:
    """The source files of the packages the registry names."""
    names = registry_packages()
    return [p for p in python_sources(roots=("review",), include_root_modules=False)
            if p.is_relative_to(_FEATURES) and p.relative_to(_FEATURES).parts[0] in names]


def _aliases(tree: ast.Module) -> dict[str, str]:
    """``{local name: original}`` for ``from x import door as local`` of the doors and shared readers."""
    wanted = set(DOORS) | set(_SHARED_READERS)
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in wanted:
                    out[alias.asname or alias.name] = alias.name
    return out


def _door_of(call: ast.Call, aliases: dict[str, str]) -> str | None:
    """Which door (or shared reader) *call* is, ``None`` for any other call."""
    func = call.func
    if isinstance(func, ast.Name):
        name = aliases.get(func.id, func.id)
        return name if (name in DOORS and name != "array") or name in _SHARED_READERS else None
    if isinstance(func, ast.Attribute):
        if func.attr == "array":
            tail = _dotted(func.value).split(".")[-1]
            return "array" if tail in _REPOSITORY_RECEIVERS else None
        if func.attr in DOORS or func.attr in _SHARED_READERS:
            return func.attr
    return None


def door_calls(tree: ast.Module) -> list[tuple[str, ast.Call, str]]:
    """``(qualname, call, door)`` for every door call in *tree*."""
    aliases = _aliases(tree)
    out: list[tuple[str, ast.Call, str]] = []
    for qual, scope in _scopes(tree):
        nodes = _own_nodes(scope) if qual != "<module>" else _module_calls(tree)
        for node in nodes:
            if isinstance(node, ast.Call):
                door = _door_of(node, aliases)
                if door:
                    out.append((qual, node, door))
    return out


def _module_calls(tree: ast.Module):
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _keyword(call: ast.Call, door: str) -> ast.keyword | None:
    wanted = DOORS.get(door)
    return next((k for k in call.keywords if k.arg == wanted), None)


def unnamed_calls(tree: ast.Module) -> list[tuple[str, int, str]]:
    """``(qualname, line, door)`` for each door call that does not pass its Z keyword, and each feature read of
    ``read_plane`` / ``read_stack``."""
    found = []
    for qual, call, door in door_calls(tree):
        if door in _SHARED_READERS or _keyword(call, door) is None:
            found.append((qual, call.lineno, door))
    return found


#: Functions that return the shared view (or a record built from it): a local bound from a call to one of these
#: carries the user's Z view. ``shared_view`` is ``ctx.state.image_view.z_view`` behind a bare-ctx fallback, and
#: ``dataset_z`` is the Playground's resolver, which starts from it.
_SHARED_VIEW_READERS = ("shared_view", "dataset_z")


def _mentions_shared_view(node: ast.AST) -> bool:
    for n in ast.walk(node):
        if (isinstance(n, ast.Attribute) and n.attr == "z_view") or (isinstance(n, ast.Name) and n.id == "z_view"):
            return True
        if isinstance(n, ast.Call):
            name = n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "")
            if name in _SHARED_VIEW_READERS:
                return True
    return False


def _reads_shared_view(value: ast.AST, scope: ast.AST) -> bool:
    """*value* names the shared view directly, or is built from a local of *scope* that was bound from it."""
    if _mentions_shared_view(value):
        return True
    names = {n.id for n in ast.walk(value) if isinstance(n, ast.Name)}
    for node in _own_nodes(scope):
        if isinstance(node, ast.Assign) and _mentions_shared_view(node.value):
            targets = {t.id for target in node.targets for t in ast.walk(target) if isinstance(t, ast.Name)}
            if targets & names:
                return True
    return False


def not_the_shared_view(tree: ast.Module, path: str, sites: dict[str, str]) -> list[str]:
    """The ``sites`` door calls in *tree* whose keyword value does not read ``z_view``."""
    bad = []
    scopes = dict(_scopes(tree))
    for qual, call, door in door_calls(tree):
        if f"{path}::{qual}" not in sites or door in _SHARED_READERS:
            continue
        kw = _keyword(call, door)
        if kw is None or not _reads_shared_view(kw.value, scopes[qual]):
            bad.append(f"{path}:{call.lineno} {path}::{qual}")
    return bad


def _every_unnamed() -> list[str]:
    out = []
    for path in scanned_files():
        for qual, line, door in unnamed_calls(parse_source(path)):
            out.append(f"{rel(path)}::{qual}")
    return sorted(set(out))


def test_every_feature_package_is_named_by_the_registry():
    named = registry_packages()
    on_disk = {p.name for p in _FEATURES.iterdir() if p.is_dir() and (p / "__init__.py").is_file()}
    unnamed = sorted(on_disk - named - set(_NOT_A_FEATURE))
    ghosts = sorted(named - on_disk)
    assert not unnamed, (
        "feature packages the registry does not name, so the Z-view guard would not scan them: "
        + ", ".join(unnamed) + ". Register them, or add them to _NOT_A_FEATURE with the reason they are not features."
    )
    assert not ghosts, f"the registry names packages that are not on disk: {ghosts}"
    assert not (set(_NOT_A_FEATURE) & named), "a package is both registered and exempt as not a feature"


def test_every_door_call_names_its_view():
    offenders = []
    for path in scanned_files():
        for qual, line, door in unnamed_calls(parse_source(path)):
            key = f"{rel(path)}::{qual}"
            if key not in ALLOWED:
                offenders.append(f"{key} ({door}, line {line})")
    offenders = sorted(set(offenders))
    assert not offenders, (
        f"{len(offenders)} call(s) decode a frame without naming the Z view ("
        + ", ".join(f"{d}(…, {k}=)" for d, k in DOORS.items())
        + "; a feature may not call pipeline.zstack.read_plane / read_stack): " + "; ".join(offenders)
        + ". Pass the keyword explicitly (ZView.MEASURED where the site is always the measured frame), or add the "
        "site to ALLOWED with the reason it may leave it to the default."
    )


def test_the_single_frame_viewers_pass_the_shared_view():
    bad = []
    for path in scanned_files():
        bad += not_the_shared_view(parse_source(path), rel(path), SHARED_VIEW_SITES)
    assert not bad, (
        "the single-frame viewers must show the plane the Z bar names, so their door calls pass a value read from "
        "ctx.state.image_view.z_view; these pass something else: " + "; ".join(sorted(bad))
    )


def test_the_allowed_roster_is_live():
    unnamed = set(_every_unnamed())
    dead = sorted(k for k in ALLOWED if (REPO_ROOT / k.split("::")[0]).is_file() and k not in unnamed)
    assert not dead, (
        "ALLOWED names a function that no longer calls a door without its Z keyword (a stale entry would let a "
        "future call in under its name): " + ", ".join(dead)
    )


def test_the_shared_view_roster_is_live():
    calling = set()
    for path in scanned_files():
        for qual, _call, door in door_calls(parse_source(path)):
            if door not in _SHARED_READERS:
                calling.add(f"{rel(path)}::{qual}")
    dead = sorted(k for k in SHARED_VIEW_SITES if (REPO_ROOT / k.split("::")[0]).is_file() and k not in calling)
    assert not dead, "SHARED_VIEW_SITES names a function that no longer calls a door: " + ", ".join(dead)


def test_every_reason_is_written_for_its_site():
    short = sorted(k for roster in (ALLOWED, SHARED_VIEW_SITES) for k, r in roster.items() if len(r.split()) < 8)
    assert not short, f"entries with a reason too short to be about the site: {short}"
