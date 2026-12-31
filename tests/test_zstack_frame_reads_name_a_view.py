"""Guard: every frame a Review feature decodes names its Z view.

A stack member holds many planes, and Review's Z bar lets the user say which one they are looking at. Every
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
  ``read_stack`` from a feature is flagged too: a feature reads through the door.
* **The shared view.** The single-frame viewers (Segmentation, Playground, smFISH) show what the Z bar says, so
  their door calls (:data:`SHARED_VIEW_SITES`) must pass a value that reads ``z_view`` from the shared state.
  Every other site may pass any explicit value (``ZView.MEASURED`` for cell tiles, the Image Table's own pinned
  plane).

A door name used anywhere but as the function of a call (``functools.partial(load_frame_array, ctx)``, ``f =
ImageRepository.array``, a callback, ``getattr(repo, "array")``) is flagged too, since the keyword is then never
visible at a call. A call that reaches its keyword through ``**kwargs`` is flagged as well: the keyword is never
named at the call.

**What it cannot see.** A wrapper in another package that calls a door for a feature, and a value that is explicit
but wrong (a ``z_view`` named in the expression and never used). The shared-view rule looks for the identifier
``z_view`` (or a call to ``shared_view`` / ``dataset_z``) in the keyword's value or in a local it is built from,
not for what the value then means, and a local bound from the shared view on any branch satisfies it for a door
call on another branch. A viewer that is handed its view as a parameter is held at the function that reads the
view instead (:data:`SHARED_VIEW_SOURCES`).
"""

from __future__ import annotations

import ast
import re

from tests import _track_build
from tests._repo_scan import REPO_ROOT, parse_source, python_sources, rel
from tests.test_one_image_reader import _dotted, _own_nodes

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
    "review/features/smfish/controller.py::read_image_arrays": (
        "Reads the run's measured LoG image and its label image from the run's own output archives, plane 0 of "
        "each: a stage-1 run writes one plane per field, so plane 0 is the whole image. The pair is "
        "the measured frame by construction, whatever the Z bar shows."
    ),
    "review/features/smfish/_agent_image.py::_refuse_before_reading": (
        "Compares the sizes of the measured image and its label image before the page reads the same pair "
        "(read_image_arrays above), and draws or counts nothing of either."
    ),
    "review/features/smfish/controller.py::read_volume_frame": (
        "Reads the whole stacks of the run's measured smFISH and label members, every plane, because the count of a 3-D cell "
        "is over the whole cell: the page's two whole-cell totals and the Apply global threshold worker "
        "both go through it, so they count the same frame. The pair is the measured frame by construction, whatever "
        "plane the Z bar shows."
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
        "whatever the Z bar of the viewers shows."
    ),
    "review/features/tracking/_frame_masks.py::frame_image": (
        "The volume-plane branch names the acquisition plane with ``plane=``, which replaces what a Z view would resolve "
        "to (``load_frame_array`` documents it): the raw member and the corrected stack answer for the same plane. A "
        "``z_view`` passed beside it would be ignored for the read and, being a non-measured view, would also switch the "
        "top-hat correction off, which a volume run's per-plane corrected image must keep. The other branch of the same "
        "function passes ``z_view=z.view`` explicitly."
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

#: Functions that read the shared view where it is chosen, for the viewers that are handed it as a parameter further
#: down (their door call cannot show ``z_view``). Each key must exist and still mention the shared view
#: (``test_the_viewers_read_the_shared_view_at_its_source``).
SHARED_VIEW_SOURCES: dict[str, str] = {
    "review/features/image_browser/review_image/display_view.py::z_frame": (
        "Segmentation reads ``state.image_view.z_view`` here and resolves the read its decode door is given from "
        "it; ``_decode_frame`` and the prefetch receive only that resolved ``z`` and cannot show where it came from."
    ),
    "review/features/smfish/tab_view.py::_smfish_z_of_field": (
        "smFISH reads ``ctx.state.image_view.z_view`` here and hands it down as ``view`` to "
        "``_smfish_load_input_view``, which passes it to ``read_input_view``; the door call there sees only a "
        "parameter."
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


#: Receivers whose ``.array`` is a numpy / pandas constructor, never a decode door.
_ARRAY_LIBRARIES = ("np", "_np", "numpy", "pd", "pandas")

_ALL_NAMES = frozenset(DOORS) | frozenset(_SHARED_READERS)


def _door_of(call: ast.Call, aliases: dict[str, str]) -> str | None:
    """Which door (or shared reader) *call* is, ``None`` for any other call. ``.array`` on any receiver but a
    numpy / pandas name is the repository's (it is reached as ``ImageRepository``, ``ctx.state.images`` or a local
    bound from either), so a receiver cannot be renamed out of the guard."""
    func = call.func
    if isinstance(func, ast.Name):
        name = aliases.get(func.id, func.id)
        return name if (name in DOORS and name != "array") or name in _SHARED_READERS else None
    if isinstance(func, ast.Attribute):
        if func.attr == "array":
            root = _dotted(func.value).split(".")[0]
            return None if root in _ARRAY_LIBRARIES else "array"
        if func.attr in _ALL_NAMES:
            return func.attr
    return None


def _all_scopes(tree: ast.Module):
    """``(qualname, node)`` for the module, every class body and every function, however deeply nested (under
    ``async with``, ``match`` or a class), which H7's ``_scopes`` does not walk into."""
    yield "<module>", tree

    def walk(node, prefix: str):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qual = f"{prefix}{child.name}"
                yield qual, child
                yield from walk(child, qual + ".")
            elif isinstance(child, ast.Lambda):
                qual = f"{prefix}<lambda>@{child.lineno}"
                yield qual, child
                yield from walk(child, prefix)
            else:
                yield from walk(child, prefix)

    yield from walk(tree, "")


def _module_calls(tree: ast.AST):
    """The nodes of a module (or class body) outside any function, class or lambda nested in it."""
    stack = list(ast.iter_child_nodes(tree))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _nodes_of(qual: str, scope: ast.AST):
    return _own_nodes(scope) if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) \
        else _module_calls(scope)


def door_calls(tree: ast.Module) -> list[tuple[str, ast.Call, str]]:
    """``(qualname, call, door)`` for every door call in *tree*."""
    aliases = _aliases(tree)
    out: list[tuple[str, ast.Call, str]] = []
    for qual, scope in _all_scopes(tree):
        for node in _nodes_of(qual, scope):
            if isinstance(node, ast.Call):
                door = _door_of(node, aliases)
                if door:
                    out.append((qual, node, door))
    return out


def door_references(tree: ast.Module) -> list[tuple[str, int, str]]:
    """``(qualname, line, text)`` for each door named somewhere that is not the function of a call:
    ``functools.partial(load_frame_array, ctx)``, ``f = ImageRepository.array``, a callback, ``getattr(r, "array")``.
    The keyword is never visible at such a use, so the use is the finding."""
    aliases = _aliases(tree)
    names = (_ALL_NAMES - {"array"}) | set(aliases)
    out: list[tuple[str, int, str]] = []
    for qual, scope in _all_scopes(tree):
        nodes = list(_nodes_of(qual, scope))
        called = {id(n.func) for n in nodes if isinstance(n, ast.Call)}
        for node in nodes:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in names \
                    and id(node) not in called:
                out.append((qual, node.lineno, node.id))
            elif isinstance(node, ast.Attribute) and id(node) not in called:
                root = _dotted(node.value).split(".")[0]
                if node.attr in names and node.attr != "array":
                    out.append((qual, node.lineno, node.attr))
                elif node.attr == "array" and root not in _ARRAY_LIBRARIES \
                        and _dotted(node.value).split(".")[-1] in _REPOSITORY_RECEIVERS:
                    out.append((qual, node.lineno, "array"))
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr":
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) \
                        and node.args[1].value in _ALL_NAMES:
                    out.append((qual, node.lineno, f"getattr(..., {node.args[1].value!r})"))
    return out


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
    found += [(qual, line, f"{text} used without a call") for qual, line, text in door_references(tree)]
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
    scopes = dict(_all_scopes(tree))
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
    # The registry's lazy-build strings name Tracking whether or not the feature is in this build.
    ghosts = sorted(named - on_disk - ({"tracking"} if not _track_build.in_this_build() else set()))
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
    # Only the Tracking feature is deletable (``tests/test_track_feature_removable.py``): its entries are let off when the
    # feature is absent from the build, never per file, so a stale entry under its folder fails in a build that has it.
    allowed = _track_build.keep(ALLOWED, tracking=lambda k: k.startswith("review/features/tracking/"))
    dead = sorted(k for k in allowed if k not in unnamed)
    assert not dead, (
        "ALLOWED names a function that no longer calls a door without its Z keyword, or a file that is gone (a "
        "stale entry would let a future call in under its name; a deleted site is removed from the roster, never "
        "skipped): " + ", ".join(dead)
    )


def test_the_shared_view_roster_is_live():
    calling = set()
    for path in scanned_files():
        for qual, _call, door in door_calls(parse_source(path)):
            if door not in _SHARED_READERS:
                calling.add(f"{rel(path)}::{qual}")
    dead = sorted(k for k in SHARED_VIEW_SITES if k not in calling)
    assert not dead, "SHARED_VIEW_SITES names a function that no longer calls a door: " + ", ".join(dead)


def test_every_reason_is_written_for_its_site():
    short = sorted(k for roster in (ALLOWED, SHARED_VIEW_SITES, SHARED_VIEW_SOURCES) for k, r in roster.items() if len(r.split()) < 8)
    assert not short, f"entries with a reason too short to be about the site: {short}"


def sources_not_reading_shared_view(tree: ast.Module, path: str, sources: dict[str, str]) -> list[str]:
    """The ``sources`` keys of *path* whose function is missing from *tree* or does not mention the shared view."""
    scopes = dict(_all_scopes(tree))
    bad = []
    for key in sources:
        file, _, qual = key.partition("::")
        if file != path:
            continue
        scope = scopes.get(qual)
        if scope is None or not _mentions_shared_view(scope):
            bad.append(key)
    return bad


def test_the_viewers_read_the_shared_view_at_its_source():
    bad = []
    for key in SHARED_VIEW_SOURCES:
        file = key.partition("::")[0]
        path = REPO_ROOT / file
        if not path.is_file():
            bad.append(f"{key} (file is gone)")
            continue
        bad += [f"{k} (function missing, or no longer reads the shared view)"
                for k in sources_not_reading_shared_view(parse_source(path), file, SHARED_VIEW_SOURCES)]
    assert not bad, (
        "the viewers that are handed their Z view as a parameter are held at the function that reads it from "
        "ctx.state.image_view.z_view; these no longer do (or are gone, which is an entry to remove): " + "; ".join(bad)
    )
