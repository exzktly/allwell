"""What the source says about the app's controls, for ``tests/test_agent_settings_cover_the_app.py``.

:func:`specs_made` finds every ``ControlSpec`` made in the tree: a direct call, or a call of a function of the same
module that makes one from an id it is given. :func:`inputs_built` finds every input widget built in one module. Both
read the shared parse of ``tests/_repo_scan``.
"""

from __future__ import annotations

import ast
import re
from difflib import get_close_matches

from tests._repo_scan import REPO_ROOT, parse_source, python_sources

#: Qt's own widgets that hold a value a person sets. What subclasses one is found from the tree.
QT_INPUTS = frozenset({"QComboBox", "QFontComboBox", "QLineEdit", "QPlainTextEdit", "QTextEdit", "QSpinBox", "QDoubleSpinBox",
                       "QAbstractSpinBox", "QCheckBox", "QRadioButton", "QSlider", "QDial", "QDateEdit", "QTimeEdit",
                       "QDateTimeEdit", "QButtonGroup"})
#: The app's own inputs that are not a subclass of one, being painted or put together from others.
OWN_INPUTS = frozenset({"Stepper", "SegmentedControl", "ToggleSwitch", "MultiSelect", "PathField", "LutSelector", "RangeSlider",
                        "SearchableCombo", "ColorButton"})
#: Kinds that hold no value.
_NO_VALUE = ("ACTION", "PAGE_ROW")


def _names(why: str, method: str) -> bool:
    """Whether *why* writes *method* as a word of its own, in any case and with ``-`` or ``_`` between its parts."""
    spelled = "[-_]".join(map(re.escape, method.split("_")))
    return re.search(rf"(?<!\w){spelled}(?!\w)", why, re.IGNORECASE) is not None


def misnamed_requests(entries: dict[str, tuple[tuple[str, ...], str]], methods) -> list[str]:
    """What is wrong between the sentences of a roster and the requests it names beside them. *entries* is
    ``{page or module: (requests, why)}`` and *methods* the names an agent can call."""
    out = []
    for name, (requests, why) in entries.items():
        if not why.strip():
            out.append(f"{name}: no sentence")
        out += [f"{name}: {request!r} is no request" for request in requests if request not in methods]
        out += [f"{name}: its requests hold {request}, which the sentence does not name"
                for request in requests if request in methods and not _names(why, request)]
        out += [f"{name}: the sentence names {method}, which its requests do not"
                for method in sorted(set(methods) - set(requests)) if _names(why, method)]
    return out


def module_name(path) -> str:
    return ".".join(path.relative_to(REPO_ROOT).with_suffix("").parts)


def called(node: ast.Call) -> str:
    return getattr(node.func, "id", getattr(node.func, "attr", ""))


def _argument(call: ast.Call, name: str, position: int) -> ast.expr | None:
    hit = next((kw.value for kw in call.keywords if kw.arg == name), None)
    return hit if hit is not None or len(call.args) <= position else call.args[position]


def pattern_of(node: ast.expr | None) -> str:
    """An id as it can be compared: a literal is itself, a computed part is ``*``."""
    if isinstance(node, ast.Constant):
        return str(node.value)
    if isinstance(node, ast.JoinedStr):
        return "".join(str(part.value) if isinstance(part, ast.Constant) else "*" for part in node.values)
    return "*"


def _makers(tree: ast.Module) -> tuple[dict[str, tuple[str, int, bool]], set[ast.Call]]:
    """``({function: (the parameter that is the id, its position, whether the spec holds a value)}, the calls inside)``."""
    makers: dict[str, tuple[str, int, bool]] = {}
    inside: set[ast.Call] = set()
    for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
        params = [a.arg for a in (*fn.args.args, *fn.args.kwonlyargs)]
        for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call) and called(n) == "ControlSpec"):
            spec_id = _argument(call, "id", 0)
            if isinstance(spec_id, ast.Name) and spec_id.id in params:
                makers[fn.name] = (spec_id.id, params.index(spec_id.id), _valued(call))
                inside.add(call)
    return makers, inside


def _imported_makers(tree: ast.Module, modules: dict[str, ast.Module]) -> dict[str, tuple[str, int, bool]]:
    """The makers *tree* takes from other modules of the app, by the names it calls them."""
    found = {}
    for node in (n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module in modules):
        theirs = _makers(modules[node.module])[0]
        found |= {a.asname or a.name: theirs[a.name] for a in node.names if a.name in theirs}
    return found


def specs_made(tree: ast.Module, modules: dict[str, ast.Module] | None = None) -> dict[str, bool]:
    """``{id pattern: whether it holds a value}`` for each spec *tree* makes, with makers from *modules* where it imports one."""
    makers, inside = _makers(tree)
    makers = {**_imported_makers(tree, modules or {}), **makers}
    found: dict[str, bool] = {}
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        if called(call) == "ControlSpec" and call not in inside:
            found[pattern_of(_argument(call, "id", 0))] = _valued(call)
        elif called(call) in makers:
            name, position, valued = makers[called(call)]
            found[pattern_of(_argument(call, name, position))] = valued
    return found


def _valued(call: ast.Call) -> bool:
    kind = _argument(call, "kind", 1)
    return getattr(kind, "attr", getattr(kind, "id", "")) not in _NO_VALUE


def _every_spec(valued: bool) -> dict[str, set[str]]:
    """``{module: the id patterns of the controls it makes that hold a value, or of those that hold none}``, without the
    machinery of ``ui/controls``."""
    out = {}
    modules = {module_name(path): parse_source(path) for path in python_sources()}
    for name, tree in modules.items():
        if not name.startswith("ui.controls") and (ids := {i for i, v in specs_made(tree, modules).items() if v is valued}):
            out[name] = ids
    return out


def every_valued_spec() -> dict[str, set[str]]:
    """``{module: the id patterns of the controls it makes that hold a value}``."""
    return _every_spec(True)


def every_command_spec() -> dict[str, set[str]]:
    """``{module: the id patterns of the specs it makes that hold no value}``: the command buttons and the page rows."""
    return _every_spec(False)


def command_faults(found: dict[str, set[str]], listed: dict[str, dict]) -> tuple[list[str], list[str]]:
    """``(found and not listed, listed and gone from the app)`` of the command specs *found*, against the roster *listed*
    (``{module: {id: ...}}``). Every id is compared as it is: ``"*"`` is the id the scan reads where one is wholly
    computed, and stands for no other."""
    unlisted, gone = [], []
    for module in sorted(found.keys() | listed.keys()):
        ids, said = found.get(module, set()), set(listed.get(module, {}))
        unlisted += [f"{module}: {i}" for i in sorted(ids - said)]
        gone += [f"{module}: {i}" for i in sorted(said - ids)]
    return unlisted, gone


def unknown_requests(sentences: dict[str, str], methods) -> list[str]:
    """What is named like a request in a sentence that has no tuple beside it, and is none. *sentences* is
    ``{module or site: sentence}`` and *methods* the names an agent can call. A word is compared in any case and with ``-``
    read as ``_``, as :func:`_names` matches. One joined by ``_`` is named like a request whatever it says; English joins
    words with ``-`` too, so one joined by ``-`` alone is only named like a request where it is close to one."""
    out = []
    for name, why in sentences.items():
        for word in re.findall(r"\b[A-Za-z0-9]+(?:[_-][A-Za-z0-9]+)+\b", why):
            spelled = word.lower().replace("-", "_")
            if spelled not in methods and ("_" in word or get_close_matches(spelled, methods, n=1, cutoff=0.85)):
                out.append(f"{name}: {word!r} is no request")
    return out


def input_classes() -> frozenset[str]:
    """Every class of the tree that is an input, by its bases as far up as the tree goes, and every function of
    ``widgets/`` that says it returns one."""
    bases: dict[str, set[str]] = {}
    for path in python_sources():
        for node in ast.walk(parse_source(path)):
            if isinstance(node, ast.ClassDef):
                bases.setdefault(node.name, set()).update(getattr(b, "id", getattr(b, "attr", "")) for b in node.bases)
        if path.is_relative_to(REPO_ROOT / "widgets"):
            for node in parse_source(path).body:
                if isinstance(node, ast.FunctionDef) and isinstance(node.returns, (ast.Name, ast.Constant)):
                    bases.setdefault(node.name, set()).add(getattr(node.returns, "id", getattr(node.returns, "value", "")))
    known = set(QT_INPUTS | OWN_INPUTS)
    while more := {name for name, parents in bases.items() if parents & known} - known:
        known |= more
    return frozenset(known)


def inputs_built(tree: ast.Module, classes: frozenset[str]) -> set[tuple[str, str]]:
    """``(function, widget class)`` for each input *tree* builds, and ``(function, "setCheckable")`` for a button that is
    made to hold on or off."""
    found = set()
    # A class met under another name: ``import QComboBox as _QComboBox``, or an assignment.
    renamed = {a.asname: a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names if a.asname}
    renamed |= {t.id: n.value.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Name)
                for t in n.targets if isinstance(t, ast.Name)}

    def walk(node: ast.AST, where: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = child.name if isinstance(child, (ast.FunctionDef, ast.ClassDef)) else where
            if isinstance(child, ast.Call):
                name = renamed.get(called(child), called(child))
                on = child.args and not (isinstance(child.args[0], ast.Constant) and child.args[0].value is False)
                if name in classes or (name == "setCheckable" and on):
                    found.add((where, name))
            walk(child, inner)

    walk(tree, "")
    return found
