"""Every remote listing is asked with its path quoted.

``glob_script`` puts the path it is given into shell text as it stands, so the four calls that reach it
(``_rsync_glob``, ``_list_remote_glob``, ``list_remote_glob``, ``glob_script``) must hand it a path already quoted
by ``services.remote_transport._remote_quote``: an unquoted folder name with a space lists nothing, and one with
``;`` or ``$(...)`` is run by the remote shell.
"""

from __future__ import annotations

import ast

from tests._repo_scan import parse_source, python_sources, rel

#: The listing calls, and which argument is the path.
LISTING_CALLS = {"_rsync_glob": 0, "_list_remote_glob": 0, "list_remote_glob": 1, "glob_script": 0}

#: Functions whose return value is already quoted. ``test_each_quoting_builder_quotes`` holds each to that.
QUOTING_BUILDERS = ("_glob_of", "remote_csv_globs")

#: Calls and names that only ever give a file name the shell reads as itself or as a ``*`` pattern.
NAME_CALLS = ("run_csv_name",)
NAMES = ("well",)


def _called(node: ast.AST) -> str:
    if not isinstance(node, ast.Call):
        return ""
    return getattr(node.func, "attr", getattr(node.func, "id", ""))


def _local_values(function: ast.AST) -> tuple[dict[str, ast.expr], set[str]]:
    """``({name: assigned value}, pass-through names)`` of *function*. A pass-through is a parameter, or a name
    unpacked from a method of one (``alias, glob = src_glob.split(":", 1)``)."""
    args = function.args
    passed = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    values: dict[str, ast.expr] = {}
    for node in ast.walk(function):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target, value = node.targets[0], node.value
        if isinstance(target, ast.Name):
            values[target.id] = value
        elif (isinstance(target, ast.Tuple) and isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                and isinstance(value.func.value, ast.Name) and value.func.value.id in passed):
            passed |= {t.id for t in target.elts if isinstance(t, ast.Name)}
    return values, passed


def _quoted(node: ast.expr, values: dict[str, ast.expr], passed: set[str], seen: frozenset = frozenset()) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        if node.id in values and node.id not in seen:
            return _quoted(values[node.id], values, passed, seen | {node.id})
        return node.id in passed
    if isinstance(node, ast.Call):
        return _called(node) in ("_remote_quote", *QUOTING_BUILDERS)
    if isinstance(node, ast.JoinedStr):
        for part in node.values:
            if not isinstance(part, ast.FormattedValue):
                continue
            value = part.value
            if isinstance(value, ast.Attribute) and value.attr == "ssh_alias":
                continue
            if _called(value) in NAME_CALLS or (isinstance(value, ast.Name) and value.id in NAMES):
                continue
            # A parameter inside an f-string is not a pass-through: what is built around it is new shell text.
            if not _quoted(value, values, set(), seen):
                return False
        return True
    return False


def _listing_calls(tree: ast.Module):
    """``(call, path argument, enclosing function)`` for every listing call in *tree*."""
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(function):
            index = LISTING_CALLS.get(_called(node))
            if index is None:
                continue
            if len(node.args) > index:
                path = node.args[index]
            else:
                path = next((k.value for k in node.keywords if k.arg in ("src_glob", "path_glob")), None)
            yield node, path, function


def test_every_remote_listing_path_is_quoted():
    """The rule, for the path argument of each call in ``services/``, with a local name read as the value assigned to
    it in the same function. It passes when it is one of:

    * a string literal;
    * a call to ``_remote_quote`` or to a builder in ``QUOTING_BUILDERS``;
    * a parameter of the enclosing function passed on unchanged (its caller is checked at its own call);
    * an f-string whose every ``{...}`` is ``<host>.ssh_alias``, one of the file names ``NAMES`` / ``NAME_CALLS``, or
      itself passes this rule.
    """
    unquoted = []
    for path in python_sources(roots=("services",), include_root_modules=False):
        for call, argument, function in _listing_calls(parse_source(path)):
            values, passed = _local_values(function)
            if argument is None or not _quoted(argument, values, passed):
                unquoted.append(f"{rel(path)}:{call.lineno} {_called(call)} in {function.name}()")
    assert not unquoted, "remote listing with an unquoted path (quote it with _remote_quote):\n" + "\n".join(unquoted)


def test_the_listing_scan_still_finds_the_calls():
    found = [c for path in python_sources(roots=("services",), include_root_modules=False) for c in _listing_calls(parse_source(path))]
    assert len(found) >= 8, f"only {len(found)} listing calls found: were they renamed?"


def test_each_quoting_builder_quotes():
    quoting = set()
    for path in python_sources(roots=("services",), include_root_modules=False):
        for function in ast.walk(parse_source(path)):
            if isinstance(function, ast.FunctionDef) and function.name in QUOTING_BUILDERS:
                if any(isinstance(n, ast.Name) and n.id == "_remote_quote" for n in ast.walk(function)):
                    quoting.add(function.name)
    assert quoting == set(QUOTING_BUILDERS)
