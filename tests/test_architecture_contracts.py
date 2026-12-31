"""Architectural-contract guardrails — the static, machine-checkable rules from
ARCHITECTURE.md, encoded as AST tests.

Companion to the existing guards (`test_guardrails`, `test_layering`,
`test_no_silent_except`, `test_remote_manifest`, `test_monolith_budgets`). Each
test here maps to a documented rule; the docstring names the §. These catch
contract drift that ruff can't express.
"""

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REVIEW = REPO_ROOT / "review"

QT_ROOTS = {"PySide6", "PyQt5", "PyQt6", "shiboken6"}


def _all_imports(tree: ast.Module):
    """Yield (node, top_module) for every Import/ImportFrom at any nesting."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node, alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                yield node, node.module.split(".")[0]


def _parse(path: Path) -> ast.Module:
    return parse_source(path)


def _walk_py(root: Path):
    return [p for p in sorted(root.rglob("*.py")) if "__pycache__" not in p.parts]


# ── §6.2 — the pipeline is self-sufficient: no review/widgets/Qt ─────────

# Whole directories, not a hand-written file list. The list this replaced named
# twelve files and had fallen five `pipeline/` modules and nine `util/` modules
# behind the tree — every one of them covered by the same §3 Qt-free claim as
# the three `util/` modules that were listed. A directory walk cannot drift the
# same way, which is why `test_services_have_no_qt_imports` (below) never did.
PIPELINE_ROOTS = ["pipeline", "util"]
# Entry points that live in no package of their own.
PIPELINE_FILES = [
    "process_microscopy.py",
]


def _pipeline_paths():
    for root in PIPELINE_ROOTS:
        yield from _walk_py(REPO_ROOT / root)
    for name in PIPELINE_FILES:
        path = REPO_ROOT / name
        if path.exists():
            yield path


def test_pipeline_is_self_sufficient():
    """§6.2: the pipeline (`process_microscopy` + the Qt-free `pipeline/` and
    `util/` packages) must run on a headless worker with no GUI installed — so it
    must never import `review`, `widgets`, or Qt, at ANY level (module *or*
    function-local, since a function-local import still crashes when the path
    runs on the worker)."""
    forbidden = {"review", "widgets"} | QT_ROOTS
    offenders = []
    for path in _pipeline_paths():
        name = path.relative_to(REPO_ROOT).as_posix()
        for node, top in _all_imports(_parse(path)):
            if top in forbidden:
                offenders.append(f"{name}:{node.lineno} imports {top}")
    assert not offenders, (
        "Pipeline self-sufficiency (ARCHITECTURE §6.2) violated — these files "
        "must not import review / widgets / Qt at any level:\n  "
        + "\n  ".join(offenders)
    )


# ── services/ deliberately have no Qt imports (CLI-reusable) ──────────────────

def test_services_have_no_qt_imports():
    """ARCHITECTURE §13: `services/` modules deliberately have no Qt imports, so
    they stay reusable for a headless CLI driver."""
    offenders = []
    for path in _walk_py(REPO_ROOT / "services"):
        for node, top in _all_imports(_parse(path)):
            if top in QT_ROOTS:
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno} imports {top}")
    assert not offenders, (
        "services/ must stay Qt-free (CLI-reusable):\n  " + "\n  ".join(offenders)
    )


def test_services_do_not_import_review():
    """ARCHITECTURE §13: `services/` stays Qt-free specifically so it can be
    reused headless — but nothing stopped a service from reaching into the
    Review pane's package for a helper and dragging its whole (Qt-heavy)
    import graph in transitively. `services/run_spec.py` and
    `services/job_queue.py` are the modules this protects: a job queue that
    imports `review` for a convenience helper stops being usable from a
    headless worker even though it imports no Qt module directly itself."""
    offenders = []
    for path in _walk_py(REPO_ROOT / "services"):
        for node, top in _all_imports(_parse(path)):
            if top == "review":
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno} imports review")
    assert not offenders, (
        "services/ must not import review (would pull Qt in transitively "
        "through a package the Qt-free contract can't see):\n  " + "\n  ".join(offenders)
    )


def test_core_does_not_import_a_pane():
    """`core/` is infrastructure the panes reach into, never the reverse.

    The package exists because the Review pane held five modules that all three
    panes used. The one thing that keeps it from becoming a fourth pane is the
    direction of the arrow: a module that has to reach back down into
    `review/`, `analyze/` or `datasets/` is not shared infrastructure, it is a
    pane's module that happens to sit here, and its presence would re-create
    exactly the tangle the lift removed — `analyze` importing `core` importing
    `review`.

    Its docstring already claims this. A claim is worth what its guard is worth,
    which is why this exists rather than the sentence alone.
    """
    panes = {"review", "analyze", "datasets"}
    offenders = []
    for path in _walk_py(REPO_ROOT / "core"):
        for node, top in _all_imports(_parse(path)):
            if top in panes:
                offenders.append(
                    f"{path.relative_to(REPO_ROOT)}:{node.lineno} imports {top}")
    assert not offenders, (
        "core/ must not import a pane — the dependency runs one way, from a "
        "pane into this package:\n  " + "\n  ".join(offenders) + "\n\n"
        "A module here that needs a pane has been misfiled by that fact. Move "
        "it back into the pane that owns it, or push the part the panes share "
        "down into core/ and leave the rest behind."
    )


def test_domain_imports_nothing_above_it():
    """`domain/` is the bottom of the shared stack: no pane, no GUI, no infra.

    It holds the application's shared subject matter — what an image filename
    means, when two timepoints are the same measurement — which Review and
    Datasets must answer identically or they disagree about the same plate.
    A module here that reaches up into a pane inverts the dependency that makes
    it shareable, and one that reaches into `core/`, `ui/` or `widgets/` drags
    the GUI into code the pipeline's own docstrings already cite as canonical.

    `util/` is excluded from the forbidden set deliberately: it is Qt-free and
    below this layer, so a domain module may use its string and path helpers.
    """
    forbidden = {"review", "analyze", "datasets", "core", "ui", "widgets"}
    offenders = []
    for path in _walk_py(REPO_ROOT / "domain"):
        for node, top in _all_imports(_parse(path)):
            if top in forbidden:
                offenders.append(
                    f"{path.relative_to(REPO_ROOT)}:{node.lineno} imports {top}")
    assert not offenders, (
        "domain/ must not import a pane, the GUI layers, or core/:\n  "
        + "\n  ".join(offenders) + "\n\n"
        "The arrow runs one way — panes and infrastructure depend on shared "
        "domain, never the reverse. If a domain module needs something from "
        "above, either the thing it needs is itself domain (move it down) or "
        "the module is not shared domain at all (move it back into the pane "
        "that owns it)."
    )


# ── agent/ is the seam between the headless worker and the panes ─────────────

#: Every import of a pane (or of ``ui``, ``widgets`` or Qt) under ``agent/``, by ``(file, imported module)``, with why
#: it is there.
AGENT_PANE_IMPORTS = {
    ("agent/app_jobs.py", "analyze.agent_run_settings"):
        "the options of an untouched Analyze form, to tell which ones a saved queue job or recipe step set",
    ("agent/check/sections.py", "review.data.dataset_layout"):
        "the check opens a dataset from where Review would find its results",
    ("agent/check/sections.py", "review.features.registry"):
        "the check asks the features how much memory there is, and to keep their cached tables out of the dataset",
    ("agent/job_process.py", "analyze.agent_connection"):
        "a job process runs the pane code of its kind: a test of a saved connection",
    ("agent/job_process.py", "analyze.agent_node"): "a job process runs the pane code of its kind: a cluster node kept",
    ("agent/job_process.py", "analyze.agent_run"): "a job process runs the pane code of its kind: an analysis",
    ("agent/job_process.py", "analyze.agent_storage"):
        "a job process runs the pane code of its kind: deleting what All-Well keeps on a host",
    ("agent/job_process.py", "datasets.agent_change"): "a job process runs the pane code of its kind: a dataset change",
    ("agent/job_process.py", "datasets.agent_conversion"): "a job process runs the pane code of its kind: a conversion",
    ("agent/job_process.py", "datasets.agent_sample"): "a job process runs the pane code of its kind: making a sample",
    ("agent/recipe_runs.py", "datasets.agent_change"):
        "a recipe's step in place is planned, checked again and started by the change it is",
    ("agent/samples.py", "datasets.agent_sample"):
        "which sample a folder is, and its run options, are defined with what makes the samples",
    ("agent/settings.py", "ui.controls.spec"):
        "the control specs, which import no Qt, are the one description of every setting an agent may set",
    ("agent/steps.py", "analyze.agent_run"): "each step of a recipe or watch is planned and started by its own kind: a run",
    ("agent/steps.py", "datasets.agent_change"):
        "each step of a recipe or watch is planned and started by its own kind: a dataset change",
    ("agent/steps.py", "datasets.agent_conversion"):
        "each step of a recipe or watch is planned and started by its own kind: a conversion",
    ("agent/watches.py", "analyze.agent_run"):
        "where each analysis will run, and what it must ask, is settled before the images exist",
    ("agent/watches.py", "datasets.core.agent_conversion"):
        "a watch refuses a destination that could not be made, by the conversions' own test",
    ("agent/watches.py", "datasets.watch_folder.watch_folder_compute"):
        "an agent's watch decides that a folder has settled by the Watch Folder tool's own rule",
}


def _imported_from(node):
    """The modules *node* imports. ``from X import name`` names ``X.name`` where that is a module or a package of the
    tree, so that a package on a roster does not let in its submodules."""
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    out = []
    for alias in node.names:
        path = REPO_ROOT.joinpath(*node.module.split("."), alias.name)
        is_module = path.with_suffix(".py").is_file() or path.is_dir()
        out.append(f"{node.module}.{alias.name}" if is_module else node.module)
    return out


def test_agent_imports_a_pane_only_where_declared():
    """ARCHITECTURE §3: ``agent/`` imports the panes on purpose, and only where ``AGENT_PANE_IMPORTS`` says why.

    Imports at any nesting count, since most of these are inside the function that needs them. A roster entry that no
    longer matches an import fails too, so that it cannot go on excusing a later one.
    """
    checked = {"analyze", "datasets", "review", "ui", "widgets"} | QT_ROOTS
    found = {}
    for path in _walk_py(REPO_ROOT / "agent"):
        name = path.relative_to(REPO_ROOT).as_posix()
        for node, top in _all_imports(_parse(path)):
            if top not in checked:
                continue
            for module in _imported_from(node):
                if module.split(".")[0] in checked:
                    found.setdefault((name, module), node.lineno)
    problems = [f"{name}:{line} imports {module}, which is not in AGENT_PANE_IMPORTS"
                for (name, module), line in sorted(found.items()) if (name, module) not in AGENT_PANE_IMPORTS]
    problems += [f"AGENT_PANE_IMPORTS lists {name} -> {module}, which that file no longer imports: delete the entry"
                 for name, module in sorted(set(AGENT_PANE_IMPORTS) - set(found))]
    assert not problems, (
        "agent/ imports a pane only where the roster says why (ARCHITECTURE §3):\n  " + "\n  ".join(problems))


# ── widgets/ have no All-Well app coupling ────────────────────────────────────

def test_widgets_do_not_import_the_app():
    """ARCHITECTURE §13 (widgets): reusable widgets carry no All-Well-specific
    knowledge — they must not import `review`, `analyze`, or `allwell`.
    (They may compose other `widgets.*` primitives.)"""
    forbidden = {"review", "analyze", "allwell"}
    offenders = []
    for path in _walk_py(REPO_ROOT / "widgets"):
        for node, top in _all_imports(_parse(path)):
            if top in forbidden:
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno} imports {top}")
    assert not offenders, (
        "widgets/ must not couple to the app (review / analyze / "
        "allwell):\n  " + "\n  ".join(offenders)
    )


# ── controllers/state never import ReviewApp at runtime (circular) ────────

def _type_checking_line_ranges(tree: ast.Module):
    """Line ranges of `if TYPE_CHECKING:` bodies (imports there are type-only)."""
    ranges = []
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            t = node.test
            is_tc = (isinstance(t, ast.Name) and t.id == "TYPE_CHECKING") or (
                isinstance(t, ast.Attribute) and t.attr == "TYPE_CHECKING")
            if is_tc:
                for stmt in node.body:
                    ranges.append((stmt.lineno, getattr(stmt, "end_lineno", stmt.lineno)))
    return ranges


def test_nothing_imports_reviewapp_at_runtime():
    """ARCHITECTURE §9: controllers reach the app via the `app` argument and must
    NOT import `ReviewApp` (that's circular). Allowed: `runtime_app.py` (home),
    `review/__init__.py` (lazy PEP-562 getattr), and `TYPE_CHECKING`-only
    imports for type hints."""
    offenders = []
    for path in _walk_py(REVIEW):
        if path.name == "runtime_app.py" or path == REVIEW / "__init__.py":
            continue
        tree = _parse(path)
        tc_ranges = _type_checking_line_ranges(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and any(
                a.name == "ReviewApp" for a in node.names
            ):
                if any(lo <= node.lineno <= hi for lo, hi in tc_ranges):
                    continue  # type-only import
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")
    assert not offenders, (
        "Runtime import of ReviewApp (circular) — reach the app via the "
        "`app` arg, or guard the import under `if TYPE_CHECKING:`:\n  "
        + "\n  ".join(offenders)
    )


# ── removable features must stay importable-on-demand (removability) ─────────
#
# Two rules, one machinery. Both ask "who imports a package the profile may
# delete", and they differ only in *when* the import counts:
#
#   * A top-level removable feature (``features/stats``) is dropped by commenting
#     its descriptor out or deleting its directory. A function-local import is the
#     sanctioned way to reach one, because the call site is guarded by the feature
#     being present. Only import-time imports are violations.
#   * A nested removable sub-package (``features/home/ratios``) is a directory
#     ``derive_profile`` deletes on its own, and the shape that reaches for one is
#     usually a plain helper call with no guard in front of it. Deferring that
#     import defers the crash rather than avoiding it, so **function-local imports
#     count too** — with one narrow, listed exemption for a container dispatching
#     to its own sub-tabs by tab name.
#
# The extractor below is shared so the two cannot drift apart in what they can
# see, which is how `playground/worker.py` reached into `image_table` unnoticed:
# `ast.Import`, relative imports and imports nested in a module-level `try:`/`if:`
# were invisible to both.

from tests._repo_scan import python_sources  # noqa: E402
from tests._repo_scan import parse_source

# Support libs under features/ that are always present (not removable rail tabs):
# importing THEM at module scope is fine. Everything else under features/ is a
# removable feature whose package must be importable-on-demand only.
_SUPPORT_LIBS = {"export", "preview", "crop", "qc"}


def _feature_pkg_of(path: Path):
    """The ``features/<pkg>`` package a file belongs to, or None if not under
    features/."""
    try:
        parts = path.relative_to(REVIEW).parts
    except ValueError:
        return None
    if len(parts) >= 2 and parts[0] == "features":
        return parts[1]
    return None


def _module_of(path: Path) -> str:
    """Dotted module name for a repo file, e.g. ``review.features.home.controller``."""
    return ".".join(path.relative_to(REPO_ROOT).with_suffix("").parts)


def _deferred_node_ids(tree: ast.Module) -> set:
    """Ids of every node inside a function body — i.e. not run at import time.

    A class body *is* run at import, and so is anything inside a module-level
    ``try:`` or ``if:``; only a function defers execution.
    """
    out: set = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for child in ast.walk(node):
                if child is not node:
                    out.add(id(child))
    return out


def _imported_modules(node: ast.AST, here: str):
    """Every module string an import node names, absolute.

    Handles ``from x import y`` (``ImportFrom``), ``import x.y`` (``Import``,
    which the first version of both guards never looked at) and relative
    ``from .y import z``, resolved against *here*'s own package.
    """
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    if not node.level:
        return [node.module or ""]
    parts = here.split(".")[:-1]                 # the file's own package
    base = parts[:len(parts) - (node.level - 1)] if node.level > 1 else parts
    return [".".join([*base, node.module]) if node.module else ".".join(base)]


def _import_nodes(tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node


def test_no_module_scope_imports_of_removable_features():
    """Every removable feature (every ``features/<X>`` except the support libs
    ``export`` / ``preview`` / ``crop`` / ``qc`` and the assembly module
    ``registry.py``) must be importable on demand only: nothing may import
    ``review.features.<X>`` at import time, except inside
    ``features/registry.py`` (the sanctioned lazy-wrapper assembly point) and
    intra-feature imports. This is what makes a feature removable by commenting
    its descriptor out — AND deletable from disk — without breaking startup."""
    offenders = []
    for path in python_sources():
        if path == REVIEW / "features" / "registry.py":
            continue
        tree = _parse(path)
        here = _module_of(path)
        importer_pkg = _feature_pkg_of(path)
        deferred = _deferred_node_ids(tree)
        tc_ranges = _type_checking_line_ranges(tree)
        for node in _import_nodes(tree):
            if id(node) in deferred:
                continue                          # lazy — the sanctioned shape
            if any(lo <= node.lineno <= hi for lo, hi in tc_ranges):
                continue                          # type-only
            for mod in _imported_modules(node, here):
                if not mod.startswith("review.features."):
                    continue
                target = mod.split(".")[2]
                if target == "registry" or target in _SUPPORT_LIBS:
                    continue
                if target == importer_pkg:        # intra-feature — allowed
                    continue
                offenders.append(
                    f"{path.relative_to(REPO_ROOT)}:{node.lineno} -> {mod}")
    assert not offenders, (
        "Import-time import of a removable feature — make it function-local "
        "(lazy), use the existing runtime_app `_lazy(...)` proxy, or move shared "
        "code to a lower layer (core/data). This import would break the feature's "
        "removal/deletion:\n  " + "\n  ".join(sorted(offenders)))


def _nested_removable_packages() -> dict[str, str]:
    """``{"review.features.home.ratios": "Ratios", …}`` — every removable
    unit in ``profiles/full.toml`` whose package sits *inside* another feature.

    The catalog is the authority on what gets physically deleted, so it is also
    the authority on which sub-packages a container may not bind.
    """
    import tomllib

    catalog = tomllib.loads((REPO_ROOT / "profiles" / "full.toml")
                            .read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for entry in catalog.get("feature", []):
        for rel in entry.get("paths") or []:
            parts = Path(rel).parts
            # review / features / <container> / <sub-package>
            if len(parts) == 4 and parts[:2] == ("review", "features"):
                out[".".join(parts)] = str(entry.get("name"))
    return out


#: Reaches into a nested removable sub-package from outside it that are
#: sanctioned, per ``(importer, target package)``. Empty: the one shape that
#: needed it — Image Browser's container selecting a sub-tab's builder by the
#: tab's name — is gone, because each sub-leaf's builder is its descriptor's
#: ``build`` in ``features/registry.py`` (the assembly point, exempt
#: wholesale and skipped before this is consulted). A new entry needs a reason
#: why the import is unreachable in a build that strips the package.
_DISPATCH_EXEMPT: set[tuple[str, str]] = set()


def _nested_offenders():
    """``(rel, pkg, lineno, mod, name, deferred)`` for every reach into a nested
    removable package from outside it — at import time *or* inside a function."""
    nested = _nested_removable_packages()
    found = []
    for path in python_sources():
        if path == REVIEW / "features" / "registry.py":
            continue
        rel = str(path.relative_to(REPO_ROOT))
        here = _module_of(path)
        tree = _parse(path)
        deferred = _deferred_node_ids(tree)
        tc_ranges = _type_checking_line_ranges(tree)
        for node in _import_nodes(tree):
            if any(lo <= node.lineno <= hi for lo, hi in tc_ranges):
                continue
            for mod in _imported_modules(node, here):
                for pkg, name in nested.items():
                    if mod != pkg and not mod.startswith(pkg + "."):
                        continue
                    if here == pkg or here.startswith(pkg + "."):
                        continue      # inside the sub-package itself — allowed
                    found.append((rel, pkg, node.lineno, mod, name,
                                  id(node) in deferred))
    return found


def test_a_container_feature_does_not_import_its_own_removable_sub_packages():
    """§5.3 removability, for the nested case the sibling guard cannot see.

    The rule above compares only the first path segment under ``features/``, so
    it reads an import from ``features/home/ratios`` by
    ``features/home/controller.py`` as intra-feature and waves it through. But
    Ratios is its own removable unit with its own ``[[feature]]`` block:
    ``derive_profile`` deletes that directory, and an import in the container
    would then fail at startup — the whole app, not just the tab. The same
    applies to Image Browser's three sub-tabs.

    **A function-local import is not a fix here**, which is the lesson that cost
    this branch a defect. `playground/worker.py` reached into the Image Table
    from inside a function, so the first version of this guard could not see it,
    and the Playground's reference-field modes died on a daemon thread in a build
    that had dropped the Image Table. A deferred import of a deleted module
    raises just as surely, one frame later. The only exemption is a container
    dispatching to its own sub-tabs by tab name, where the branch cannot be
    reached once the tab is gone — see ``_DISPATCH_EXEMPT``.
    """
    nested = _nested_removable_packages()
    assert nested, "profiles/full.toml lists no nested removable package"
    offenders = [
        f"{rel}:{lineno} -> {mod} (removable unit {name!r}"
        + (", function-local — still fatal once the directory is gone)"
           if deferred else ")")
        for rel, pkg, lineno, mod, name, deferred in _nested_offenders()
        if (rel, pkg) not in _DISPATCH_EXEMPT
    ]
    assert not offenders, (
        "Import of a removable SUB-package from outside it. `derive_profile` "
        "deletes this directory, so the import breaks the app, not just the tab "
        "— and making it function-local only moves the failure to the first call. "
        "Move the shared code down to `data/` where every sibling can reach it, "
        "or reach the sub-tab through its descriptor's build adapter in "
        "features/registry.py:\n  " + "\n  ".join(sorted(offenders)))


def test_the_dispatch_exemption_still_describes_real_imports():
    """An allowlist that outlives what it excuses starts hiding the next one.

    Every entry in ``_DISPATCH_EXEMPT`` must still name an import this guard
    would otherwise reject. When a container stops reaching for a sub-package,
    its entry must go — and this is what says so.
    """
    live = {(rel, pkg) for rel, pkg, *_ in _nested_offenders()}
    stale = _DISPATCH_EXEMPT - live
    assert not stale, (
        "These entries no longer describe a real import — delete them from "
        f"_DISPATCH_EXEMPT: {sorted(stale)}")


def test_disabling_a_leaf_feature_drops_it_everywhere():
    """Commenting a descriptor out of ``FEATURES`` removes the feature's rail
    entry, dispatch, and state slice — with no dangling references. Exercised on
    a leaf feature (Review CSV) by filtering the registry and asserting it
    vanishes from every surface the core consults."""
    from review.core.app_state import AppState
    from review.core.feature_registry import FeatureRegistry
    from review.features.registry import attach_feature_state, build_feature_registry

    full = build_feature_registry()
    assert full.get("Review CSV") is not None  # present by default

    pruned = FeatureRegistry(d for d in full.all() if d.name != "Review CSV")
    # Gone from lookup, group enumeration, and every hook fan-out.
    assert pruned.get("Review CSV") is None
    assert "Review CSV" not in {d.name for d in pruned.in_group("Inspect")}
    assert "Review CSV" not in {d.name for d in pruned.with_hook("on_activate")}
    # State attach still works and contributes the same non-Review slices.
    state = AppState()
    attach_feature_state(state, pruned)
    assert hasattr(state, "bar") and hasattr(state, "stats")


# ── EventBus signal catalogue is capped ───────────────────────────────────────

def test_event_bus_signal_catalogue_is_capped():
    """ARCHITECTURE §9 (EventBus): a small, capped catalogue of exactly five
    cross-cutting signals. Adding one is a real architectural decision — update
    the docstring + this guard deliberately, don't let it creep.

    Freezing a roster keeps signals from creeping in; it does not keep a dead
    one from staying. ``redraw_requested`` sat here with no emitter and no
    subscriber, held in place by this very assertion, while the docstring
    beside it called the bus load-bearing. The companion test below is the
    other half: every name in this set has to be reachable from somewhere."""
    expected = {
        "channel_changed", "selection_changed", "dataset_loaded",
        "plot_options_changed", "focused_cell_changed",
    }
    tree = _parse(REVIEW / "core" / "event_bus.py")
    signals = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fn = node.value.func
            if (isinstance(fn, ast.Name) and fn.id == "Signal") or (
                isinstance(fn, ast.Attribute) and fn.attr == "Signal"):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        signals.add(t.id)
    assert signals == expected, (
        f"EventBus signal catalogue changed: {sorted(signals)} != "
        f"{sorted(expected)}. The bus is intentionally capped at 5 — if this is "
        "deliberate, update ARCHITECTURE.md §9 and this guard together."
    )


def test_every_event_bus_signal_is_reachable():
    """A frozen roster stops signals creeping in; it does not stop one dying.

    ``redraw_requested`` lived on the bus with no emitter and no subscriber,
    held in place by the roster above while the module docstring cited the
    catalogue as evidence that the bus is load-bearing. This is the other
    direction: every signal declared on ``EventBus`` must be named somewhere
    outside its own module and outside the tests — an ``.emit(`` or a
    ``.connect(`` on ``bus.<name>``, or a subscriber wiring it up.
    """
    tree = _parse(REVIEW / "core" / "event_bus.py")
    signals = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fn = node.value.func
            if (isinstance(fn, ast.Name) and fn.id == "Signal") or (
                isinstance(fn, ast.Attribute) and fn.attr == "Signal"):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        signals.add(t.id)

    from tests._repo_scan import python_sources

    seen: set[str] = set()
    for path in python_sources():
        if path.name == "event_bus.py" or "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for name in signals:
            if f".{name}." in text or f".{name}\n" in text:
                seen.add(name)

    dead = sorted(signals - seen)
    assert not dead, (
        f"EventBus signals with no emitter and no subscriber anywhere: {dead}. "
        "A signal nobody sends is a claim about the design the code does not "
        "support — remove it, or wire it up."
    )


# ── feature module naming convention ──────────────────────────────────────────

# Documented bare/legacy exceptions (ARCHITECTURE §3 "Known exceptions") + the
# cohesive sub-modules extracted during the P4 split. New feature files should
# match the pattern (controller/renderer/state/worker/callbacks/__init__, or a
# *_view.py / *_panel.py / _private.py) rather than extend this list.
FEATURE_NAME_EXCEPTIONS = {
    # "view.py" was removed (audit A17): features/stats and features/grouping
    # were normalized from bare view.py → tab_view.py, so no feature file uses
    # the bare name anymore.
    "models.py", "params.py", "region.py", "service.py", "style.py",
    "box_select.py",
    "export.py", "grid_layout.py", "image_compose.py",
    # scatter density-coloring + rectangular-gating helpers (point rendering,
    # density math, gate stats, RectangleSelector wiring) — a draw-mode of the
    # scatter canvas, paired with scatter/controller.py.
    "gating.py",
    # image_table right-click per-cell override popover, paired with
    # image_table/controller.py.
    "grid_ops.py",
    # image_table smart-layout builders (flat + nested/compound-axis grid assembly,
    # per-channel LUT re-keying, Build presets), split out of image_table/
    # controller.py to hold its line budget; paired with it and the grid_layout math.
    "build_layout.py",
    # the feature registry: the single assembly point for FeatureDescriptors and
    # the sole sanctioned importer of review.features.* (the import-inversion
    # seam) — not a per-feature module, so it sits outside the naming scheme.
    "registry.py",
    # image_table's feature-owned view-state (de)serialization — the snapshot /
    # apply pair persistence/view_state.py fans out via the ``view_state_io``
    # FeatureDescriptor hook, so a profiled-out Image Table takes its own
    # persistence with it. A persistence-IO module, not a view/compute one.
    "view_state_io.py",
    # features/agent: one module per question an agent asks about the open
    # dataset, named for the question; a service, with no tab behind it.
    "describe.py",
    "draw.py",
    "draw_multivariate.py",
    "draw_spatial.py",
    "compare.py",
    "plate_briefing.py",
    "explain_value.py",
    "list_settings.py",
    "field_image.py",
    "image_grid.py",
    "image_movie.py",
    "cell_images.py",
    "read_cells.py",
    "cell_lists.py",
    "edit_image.py", "image_files.py",
    "plate_map.py",
    "export_report.py",
    "batch_export.py",
    "save_groups.py",
    "save_cell_rules.py",
    "save_ratios.py",
    "suggest_cutoff.py",
    "save_plot.py",
}


def _feature_name_ok(name: str) -> bool:
    if name in {"controller.py", "renderer.py", "collect.py", "state.py",
                "worker.py", "callbacks.py", "controls.py", "__init__.py"}:
        return True
    # ``_compute.py`` — the documented pure-math suffix (ARCHITECTURE §3;
    # e.g. domain/stats_compute.py, grouping/cell_gating_compute.py from A3).
    if name.endswith("_view.py") or name.endswith("_panel.py") or name.endswith("_compute.py"):
        return True
    if name.startswith("_"):
        return True
    return name in FEATURE_NAME_EXCEPTIONS


def test_feature_module_naming():
    """ARCHITECTURE §3: per-feature files follow a small naming scheme
    (`controller`/`renderer`/`collect`/`state`/`worker`/`callbacks`, `*_view`,
    `*_panel`, `_private`), with a fixed list of documented exceptions. A new
    name outside the scheme should be a deliberate choice — add it here + to the
    doc. ``collect.py`` is the pure data-collection half paired with a
    ``renderer.py`` (e.g. scatter)."""
    offenders = [
        str(p.relative_to(REPO_ROOT))
        for p in _walk_py(REVIEW / "features")
        if not _feature_name_ok(p.name)
    ]
    assert not offenders, (
        "Feature module(s) outside the naming scheme (ARCHITECTURE §3). Rename "
        "to the convention, or add to FEATURE_NAME_EXCEPTIONS + document it:\n  "
        + "\n  ".join(offenders)
    )


# ── a renderer.py draws: no Qt, no controller ───────────────────────────────

#: The imports of a controller a feature's ``renderer.py`` still makes, each with why it is there.
RENDERER_IMPORT_EXCEPTIONS = {
    ("home/cell_gating/renderer.py", "review.core.channel_state_controller"):
        "the CDF cards draw the cutoff in force, which that controller resolves for a well and column",
    ("home/cell_gating/renderer.py", "review.features.qc.controller"):
        "the cell-area card draws the QC rule's smallest area as a line, which that controller holds",
}


def _every_import(path):
    """Every module *path* imports, at any nesting: ``from a import b`` names both ``a`` and ``a.b``, and a ``lazy`` or
    ``import_module`` call names the module it is given."""
    for node in ast.walk(parse_source(path)):
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if called in ("lazy", "lazy_names", "import_module") and isinstance(node.args[0].value, str):
                yield node.args[0].value
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            yield base
            yield from (f"{base.rstrip('.')}.{alias.name}" for alias in node.names)


def _is_qt_or_controller(module: str) -> bool:
    parts = module.lstrip(".").split(".")
    return (parts[0] in ("PySide6", "shiboken6") or any(p.startswith(("backend_qt", "qt_compat")) for p in parts)
            or parts[-1] == "controller" or parts[-1].endswith("_controller"))


def _renderer_imports(features_dir):
    """``(path under features/, module)`` for each Qt or controller import a ``renderer.py`` makes."""
    return {(path.relative_to(features_dir).as_posix(), module)
            for path in sorted(features_dir.rglob("renderer.py"))
            for module in _every_import(path)
            if _is_qt_or_controller(module)}


def test_a_renderer_imports_no_qt_and_no_controller():
    """ARCHITECTURE §3: ``renderer.py`` is pure matplotlib — values and axes in, artists out."""
    offenders = _renderer_imports(REVIEW / "features") - set(RENDERER_IMPORT_EXCEPTIONS)
    assert not offenders, (
        "A renderer.py imports Qt or a controller. Read the state in the controller and hand the renderer "
        "values, or name a module that paints with Qt `*_view.py`:\n  "
        + "\n  ".join(f"{path}: {module}" for path, module in sorted(offenders))
    )


def test_every_renderer_import_exception_is_still_made():
    stale = set(RENDERER_IMPORT_EXCEPTIONS) - _renderer_imports(REVIEW / "features")
    assert not stale, f"Remove these rows from RENDERER_IMPORT_EXCEPTIONS: {sorted(stale)}"
