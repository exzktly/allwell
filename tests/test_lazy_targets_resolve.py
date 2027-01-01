"""Every ``lazy("module", "name")`` target names something the module defines.

``review/core/lazy.py`` defers an import until the proxy is first called, which
is how ``runtime_app`` and a few panels reach feature code without importing it
at module load. The cost is that the target is a pair of strings: nothing
resolves it until the call, so a name that has moved away fails only when a user
reaches the code path, as an ``AttributeError`` from inside the proxy.

Row A3 of the remediation plan (deleted when its last row closed; ``git log --
_Docs/Markdowns/IMPLEMENTATION_REMEDIATION_PLAN.md`` recovers it) removed the
re-exports ``barplot/controller`` carried for other modules. The four-form
facade scan saw every import, attribute reach and patch of them — and not four
names ``runtime_app`` resolved through ``_lazy_names`` strings, which would have
broken the bar tab's drag-to-reorder and its well labels at first use. The
feature registry's hooks (``_import_attr``) are the same shape and are read too:
one of them is the only thing that reaches ``export.style``'s clipboard name.
This resolves every target at test time instead, and refuses one it cannot read from its file: a module name built
with an f-string is read too, because a renamed module hides in one.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

from tests._repo_scan import REPO_ROOT, parse_source, python_sources, rel

#: ``lazy`` / ``lazy_names`` from ``review/core/lazy.py``, and the feature
#: registry's ``_import_attr`` and ``_lazy_projector``, which resolve their
#: hooks and cache projectors the same way.
_LAZY_CALLS = {"lazy", "_lazy", "lazy_names", "_lazy_names", "_import_attr",
               "_lazy_projector"}


#: What an optional page needs and the test stack leaves out. A target in a module that imports one is read off its file.
NOT_INSTALLED_HERE = {"vispy", "OpenGL"}


def _defined_in(module: str) -> set[str]:
    """The classes and functions at the top of *module*'s file, for a module that cannot be imported here."""
    path = REPO_ROOT.joinpath(*module.split(".")).with_suffix(".py")
    return {node.name for node in parse_source(path).body if isinstance(node, ast.ClassDef | ast.FunctionDef)}


def _text(node: ast.expr, named: dict[str, str]) -> str | None:
    """The string *node* is, where the source alone says so: a literal, a module-level name of one (this module's, or
    ``alias.NAME`` of a module it imports), or an f-string of those. ``None`` otherwise."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name | ast.Attribute):
        return named.get(ast.unparse(node))
    if isinstance(node, ast.FormattedValue):
        return _text(node.value, named) if node.conversion == -1 and node.format_spec is None else None
    if isinstance(node, ast.JoinedStr):
        parts = [_text(value, named) for value in node.values]
        return None if None in parts else "".join(parts)
    return None


def _module_strings(tree: ast.Module, path: Path | None = None) -> dict[str, str]:
    """The module-level names of *tree* that hold a readable string; with *path*, also ``alias.NAME`` for the modules
    it imports from its own folder (``from . import x as alias``)."""
    named: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and path is not None and node.level == 1 and node.module is None:
            for alias in node.names:
                other = path.parent / f"{alias.name}.py"
                if other.is_file():
                    named.update({f"{alias.asname or alias.name}.{key}": value
                                  for key, value in _module_strings(parse_source(other)).items()})
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target, value = node.targets[0], node.value
        pairs = (zip(target.elts, value.elts) if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple)
                 else [(target, value)])
        for name, item in pairs:
            text = _text(item, named)
            if isinstance(name, ast.Name) and text is not None:
                named[name.id] = text
    return named


def _called(node: ast.AST) -> str:
    if not isinstance(node, ast.Call):
        return ""
    return node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")


def _params(fn) -> list[str]:
    return [a.arg for a in [*fn.args.posonlyargs, *fn.args.args]]


def read_targets(tree: ast.Module, path: Path | None = None) -> tuple[list[tuple[int, str, str | None]],
                                                                      list[tuple[int, str]]]:
    """``(targets, refused)``. A target is ``(line, module, name)`` for every ``lazy``/``lazy_names`` call, and for
    every ``import_module`` of a name the source spells (``name`` is ``None`` where nothing is taken from it at once).

    A function that hands one of its own parameters to such a call (``_svc_view_3d(attr)``) is read where it is called.
    Refused is ``(line, source)``: a lazy call, or an ``import_module`` of an f-string, that cannot be read.
    """
    named, found, refused = _module_strings(tree, path), [], []
    taken = {id(node.value): node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    outer: dict[int, list] = {}                        # the functions round each call, the outermost first
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(fn):
                outer.setdefault(id(node), []).append(fn)
    forwarders: dict[str, tuple[list[str], list[ast.expr]]] = {}
    for node in ast.walk(tree):
        name = _called(node)
        if name == "import_module" and node.args:
            module = _text(node.args[0], named)
            if module is not None:
                found.append((node.lineno, module, taken.get(id(node))))
            elif isinstance(node.args[0], ast.JoinedStr):
                refused.append((node.lineno, ast.unparse(node)))
        elif name in _LAZY_CALLS and (node.args or node.keywords):
            texts = [_text(a, named) for a in node.args]
            if node.args and None not in texts:
                module, *names = texts
                found += [(node.lineno, module, attr) for attr in names]
                continue
            passed = {a.id for a, text in zip(node.args, texts) if text is None and isinstance(a, ast.Name)}
            fn = next((f for f in outer.get(id(node), []) if passed and passed <= set(_params(f))), None)
            if fn is None or len(passed) != texts.count(None):
                refused.append((node.lineno, ast.unparse(node)))
            elif fn.name not in _LAZY_CALLS:           # a lazy call by another name is read above where it is called
                forwarders[fn.name] = (_params(fn), node.args)
    for node in ast.walk(tree):
        if _called(node) not in forwarders:
            continue
        params, template = forwarders[_called(node)]
        given = dict(zip(params, node.args))
        texts = [_text(given[a.id], named) if isinstance(a, ast.Name) and a.id in given else _text(a, named)
                 for a in template]
        if None in texts:
            refused.append((node.lineno, ast.unparse(node)))
            continue
        module, *names = texts
        found += [(node.lineno, module, attr) for attr in names]
    return found, refused


def lazy_targets(tree: ast.Module, path: Path | None = None) -> list[tuple[int, str, str]]:
    """The targets of :func:`read_targets` that name something in their module, for the guards that judge each name."""
    return [(line, module, attr) for line, module, attr in read_targets(tree, path)[0] if attr is not None]


def _resolves(module: str, attr: str | None) -> bool:
    try:
        imported = importlib.import_module(module)
    except ModuleNotFoundError as exc:
        if exc.name == module or module.startswith(f"{exc.name}."):
            return False
        if exc.name not in NOT_INSTALLED_HERE:
            raise
        return attr is None or attr in _defined_in(module)
    return attr is None or hasattr(imported, attr)


def test_every_lazy_target_resolves():
    missing, unread = [], []
    for path in python_sources():
        if rel(path) == "review/core/lazy.py":
            continue
        targets, refused = read_targets(parse_source(path), path)
        unread += [f"{rel(path)}:{line}: {source}" for line, source in refused]
        missing += [f"{rel(path)}:{line}: {module}.{attr or ''}" for line, module, attr in targets
                    if not _resolves(module, attr)]
    assert not missing, (
        "These lazy targets name nothing in their module; point each at the "
        "module that defines it:\n  " + "\n  ".join(missing))
    assert not unread, (
        "These targets cannot be read from their file, so nothing holds them; spell the module and the names as "
        "literals, module-level names of literals or f-strings of those:\n  " + "\n  ".join(unread))


@pytest.mark.parametrize("source, targets, refused", [
    ('P = "a.b"\nf = lazy(f"{P}.c", "g")', [("a.b.c", "g")], 0),
    ('P = "a"\nQ = f"{P}.b"\nf, g = lazy_names(Q, "f", "g")', [("a.b", "f"), ("a.b", "g")], 0),
    ('P = "a"\nimport_module(f"{P}.c").thing()', [("a.c", "thing")], 0),
    ('P = "a"\nm = import_module(f"{P}.c")', [("a.c", None)], 0),
    ('f = lazy(f"{unknown}.c", "g")', [], 1),
    ('f = lazy("a" + ".b", "g")', [], 1),
    ('f = lazy("a.b", name)', [], 1),
    ('f = lazy(*pair)', [], 1),
    ('import_module(f"{unknown}.c")', [], 1),
    ('for name in NAMES:\n    import_module(name)', [], 0),
    ('P, Q = "a", "b"\nf = lazy(Q, "g")', [("b", "g")], 0),
    ('def svc(attr):\n    def make():\n        return _import_attr("a.b", attr)\n    return make\nx = svc("c")',
     [("a.b", "c")], 0),
    ('def svc(attr):\n    return _import_attr("a.b", attr)\nx = svc(name)', [], 1),
    ('def _lazy_projector(module, name):\n    return _import_attr(module, name)\n_lazy_projector("a", "b", k=1)',
     [("a", "b")], 0),
])
def test_the_target_reader(source, targets, refused):
    found, unread = read_targets(ast.parse(source))
    assert ([(module, attr) for _line, module, attr in found], len(unread)) == (targets, refused)


def test_a_name_held_by_a_module_of_the_same_folder_is_read():
    path = REPO_ROOT / "review" / "features" / "agent" / "image_movie.py"
    source = 'from . import _image_page as ip\nf = lazy(f"{ip._PACKAGE}.export", "g")'
    assert read_targets(ast.parse(source), path) == (
        [(2, "review.features.image_browser.image_table.export", "g")], [])


def test_a_module_that_is_not_there_does_not_resolve():
    assert not _resolves("review.features.no_such_feature.state", None)
    assert not _resolves("review.core.no_such_module", "lazy")
    assert _resolves("review.core.lazy", "lazy")


def test_a_target_in_a_module_that_cannot_be_imported_here_is_read_off_its_file():
    assert "VolumeCanvas" in _defined_in("review.features.view_3d.canvas_view")
    assert "NoSuchCanvas" not in _defined_in("review.features.view_3d.canvas_view")
