"""Every feature-service key core calls is one some feature declares.

The service lookup (``ctx.features.call`` / ``.query`` / ``.service``) is how ``core/`` reaches
a named feature without importing it — the mechanism behind the roadmap's
terminal condition 3. It buys the decoupling by addressing the feature through a
**string**, and a string key has a failure mode an import does not: a typo, a
rename on one side only, or a feature that stops declaring a service does not
raise. ``call`` simply returns ``False`` and the refresh silently never happens,
which is the exact shape of defect this codebase keeps paying for — degraded
behaviour indistinguishable from working behaviour.

So the two sides are related here, in both directions:

* a key called from the tree must be declared by some descriptor, or the call is
  dead;
* a declared key must be called from somewhere, or the declaration is dead.

Both halves matter. The first catches the typo; the second catches the service
left behind by a call site that was rewritten, which would otherwise sit there
looking like live wiring.
"""

from __future__ import annotations

import ast

import pytest

from tests._repo_scan import parse_source, python_sources, rel


def _declared_keys() -> set[str]:
    pytest.importorskip("PySide6")
    from review.features.registry import build_feature_registry

    # The full profile deliberately: a subset build drops features *and* their
    # services together, which is the point of the seam, not a violation of it.
    return set(build_feature_registry().service_keys())


#: The registry's spellings as call sites hold it: ``ctx.features`` in
#: ctx-native code, ``app._features`` on the window shell.
_REGISTRY_ATTRS = frozenset({"features", "_features"})


def _keys_in_tree(tree: ast.AST) -> set[str]:
    """Every literal service key addressed in *tree*."""
    keys: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if isinstance(fn, ast.Name) and fn.id == "CutoffBank":
            # A Cell Gating cutoff bank names the two services core dispatches for it
            # (``ctx.features.call(bank.changed_service, ctx)`` and ``bank.load_service``),
            # so the keys written into the bank are the keys called: positions 6 and 7,
            # or the keywords of the same names.
            named = {kw.arg: kw.value for kw in node.keywords}
            for pos, name in ((6, "changed_service"), (7, "load_service")):
                val = node.args[pos] if len(node.args) > pos else named.get(name)
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    keys.add(val.value)
            continue
        # ``service`` hands back the callable itself, for a caller that tests whether the feature is in the build before it
        # builds a control and then calls the service (``ctx.features.service("view_3d.open")``): it addresses the key as
        # surely as ``call`` does, and a typo in it is the same silent no-op.
        if not (isinstance(fn, ast.Attribute) and fn.attr in ("call", "query", "service")):
            continue
        # The receiver has to be the feature registry, or every ``.call`` in the
        # app matches — a predicate applied outside its domain. A process with
        # no window (``allwell_agent.py``) builds one where it asks.
        recv = fn.value
        built_here = isinstance(recv, ast.Call) and "build_feature_registry" == getattr(
            recv.func, "id", getattr(recv.func, "attr", None))
        if not (built_here or isinstance(recv, ast.Attribute) and recv.attr in _REGISTRY_ATTRS):
            continue
        if not node.args:
            continue
        key = node.args[0]
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            keys.add(key.value)
        elif isinstance(key, ast.IfExp):
            # ``call("a" if flag else "b", …)`` — both branches are real keys,
            # and reading only the first lets a typo in the second through.
            for branch in (key.body, key.orelse):
                if isinstance(branch, ast.Constant) and isinstance(branch.value, str):
                    keys.add(branch.value)
    return keys


def _called_keys() -> dict[str, list[str]]:
    """Every literal key passed to ``.call(...)`` / ``.query(...)`` / ``.service(...)``, by file."""
    found: dict[str, list[str]] = {}
    for path in python_sources():
        try:
            tree = parse_source(path)
        except (SyntaxError, UnicodeDecodeError):  # pragma: no cover
            continue
        for key in _keys_in_tree(tree):
            found.setdefault(key, []).append(rel(path))
    return found


def test_every_called_service_key_is_declared():
    declared = _declared_keys()
    called = _called_keys()
    assert called, "no feature-service calls found — the scan has stopped working"

    unknown = {k: v for k, v in called.items() if k not in declared}
    assert not unknown, (
        "these feature-service keys are called but no descriptor declares them, "
        "so the call is a silent no-op: "
        + ", ".join(f"{k!r} (from {', '.join(sorted(set(v)))})"
                    for k, v in sorted(unknown.items()))
    )


#: Services addressed by a key the caller builds rather than writes: a declared key ending in one of these suffixes is
#: called by the function named, which builds ``<feature>.<suffix>`` from a value it holds. Each entry says why the key
#: cannot be a literal; :func:`test_each_computed_key_is_built_where_the_roster_says` holds the function to it.
COMPUTED_KEY_SUFFIXES: dict[str, tuple[str, str, str]] = {
    ".render_saved": (
        "review/features/saved_plots/controller.py", "render_service_for",
        "Saved Plots draws a record through the service of the feature that saved it, named from the record's tab; it "
        "cannot name the feature itself, or every feature that saves its own drawing would be a literal in Saved Plots"),
    ".restore_saved": (
        "review/features/saved_plots/controller.py", "restore_service_for",
        "Saved Plots' Restore hands a record to the feature that saved it, named from the record's tab, for the same "
        "reason as render_saved"),
    ".card_for_view": (
        "review/features/saved_plots/controller.py", "_card_for_tab",
        "Saved Plots asks a tab that draws on several cards which one a record's view is drawn on, named from the record's "
        "tab, for the same reason as render_saved"),
}


def _built_suffixes(path: str, function: str) -> set[str]:
    """The suffixes the f-strings inside *function* of *path* end in (``f"{x}.render_saved"`` gives ``.render_saved``)."""
    from pathlib import Path

    tree = parse_source(Path(__file__).resolve().parents[1] / path)
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == function:
            for sub in ast.walk(node):
                if isinstance(sub, ast.JoinedStr) and sub.values and isinstance(sub.values[-1], ast.Constant):
                    found.add(str(sub.values[-1].value))
    return found


def test_each_computed_key_is_built_where_the_roster_says():
    """A roster entry describes a real call: its function builds a key ending in the suffix, and some feature declares one."""
    declared = _declared_keys()
    for suffix, (path, function, why) in COMPUTED_KEY_SUFFIXES.items():
        assert why, suffix
        assert suffix in _built_suffixes(path, function), f"{path}::{function} builds no key ending {suffix!r}"
        assert any(k.endswith(suffix) for k in declared), f"no feature declares a {suffix!r} service: delete the entry"


def test_every_declared_service_is_called():
    from allwell_agent import METHODS_HERE

    declared = _declared_keys()
    called = set(_called_keys())
    # The agent worker calls a service by the name its table gives for the method asked. Only in this direction: a row
    # whose service this build lacks is left out of what the worker offers, by design.
    called |= {how for how in METHODS_HERE.values() if isinstance(how, str)}
    called |= {k for k in declared if any(k.endswith(suffix) for suffix in COMPUTED_KEY_SUFFIXES)}

    unused = sorted(declared - called)
    assert not unused, (
        f"these feature services are declared but never called: {unused}. A "
        f"service nobody addresses is dead wiring that reads as live — delete "
        f"it, or fix the call site that was meant to use it."
    )


# ── the scan itself, on synthetic sources ─────────────────────────────────


def _keys_in(source: str) -> set[str]:
    """The guard's own extractor over a snippet, so these cases exercise the
    scan itself rather than a paraphrase of it."""
    return _keys_in_tree(ast.parse(source))


@pytest.mark.parametrize("source, expected", [
    # The plain shapes.
    ('ctx.features.call("a.b", ctx)', {"a.b"}),
    ('ctx.features.query("a.b", ctx, default=0.0)', {"a.b"}),
    ('self._features.call("a.b", ctx)', {"a.b"}),
    ('build_feature_registry().service("a.b")', {"a.b"}),
    ('registry.build_feature_registry().service("a.b")', {"a.b"}),
    ('build_something_else().service("a.b")', set()),
    # The lookup that hands back the callable (a presence check, then a call through the name it returns).
    ('opener = ctx.features.service("a.b")', {"a.b"}),
    ('if self.ctx.features.service("a.b") is not None: pass', {"a.b"}),
    # The conditional key: both branches are real call sites, and reading only
    # the first would let a typo in the second through unseen.
    ('ctx.features.call("a.b" if flag else "c.d", ctx)', {"a.b", "c.d"}),
    # Not the registry: any object in the app may have a .call().
    ('worker.call("a.b")', set()),
    ('ctx.bus.call("a.b")', set()),
    ('worker.service("a.b")', set()),
    # No key to check.
    ('ctx.features.call()', set()),
    ('ctx.features.call(key_var, ctx)', set()),
])
def test_the_scan_reads_the_shapes_it_claims_to(source, expected):
    assert _keys_in(source) == expected
