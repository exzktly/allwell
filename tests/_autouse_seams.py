"""What the conftest's hooks and autouse fixtures touch in the application, read from its syntax tree.

``tests/_lanes.py::AUTOUSE_SEAMS`` writes down every application name those fixtures touch and whether they replace
it or call it, and ``scripts/lane_needed.py`` runs a lane whole only for a change to a name they call. That roster
is a claim about ``tests/conftest.py``, so it is held against the file itself:
``tests/test_autouse_seams_are_declared.py`` compares it with :func:`seams_taken`.

**What is read.** The definitions every test receives are the hooks (``pytest_*``), the fixtures declared
``autouse=True``, and every conftest definition one of those mentions, to any depth (:func:`cone`). Inside them a
name stands for an application module when it is bound by an import of one, or by ``sys.modules.get("pkg.mod")``,
``sys.modules["pkg.mod"]`` or ``importlib.import_module("pkg.mod")``. Each use of such a name is then one of:

``REPLACED``
    ``<anything>.setattr(module, "name", ...)``: a monkeypatch puts a stand-in there. Nothing else is done with it.
``CALLED``
    ``module.name`` read, called or assigned, and ``getattr`` / ``hasattr`` / ``setattr(module, "name", ...)``.

``BY_NAME``
    ``o.name`` inside a lambda of a module-level table keyed by class names (``_RUN_THREAD_OWNERS``): a fixture finds
    an object of the class on a live thread and reads or calls ``name`` on it. It is filed as ``Class.name`` under
    the one first-party module that defines ``Class``; with none or several, under the module and name
    :data:`UNKNOWN`.

A table that looks like one of these and cannot be read is filed under :data:`UNKNOWN` too: a dict holding a
lambda with a key that is not a string or with a ``**`` spread, a later assignment into such a table
(``TABLE["Other"] = ...``), and a comparison with ``type(x).__name__``. **Limit:** these are read by their shape, and
other ways of finding an object by its class's name give nothing at all: a table of named functions or of method
names, one built by ``dict(Owner=...)``, one inside a function, one filled by ``update``, or a class name matched
with ``match`` or ``startswith``. What decides which object a thread belongs to is not read either:
``_UploadHeartbeat.start`` picks the thread's target, and a change there is selected per file.

``module is None`` and ``module is not None`` take nothing: they ask whether the module was imported.

A module read from a table (``importlib.import_module(<a variable>)``, as ``_no_modal_dialogs`` does over
``_MODAL_CALLS``) takes the names the table's row gives beside the module, ``REPLACED`` when the function never
calls what it looked up and ``CALLED`` otherwise.

**What cannot be read is said, not guessed.** A module name handed on whole (``vars(module)``, ``helper(module)``,
``getattr(module, <a variable>)``) is reported under the name :data:`UNKNOWN`, which no roster row can match, so the
guard fails until the fixture is written in a way this can follow.
"""
from __future__ import annotations

import ast
from collections.abc import Callable

REPLACED = "replaced"
CALLED = "called"
BY_NAME = "found by name"

#: The name a use is filed under when this cannot tell which name of the module it takes.
UNKNOWN = "<cannot tell>"


def _is_autouse(node: ast.AST) -> bool:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
        isinstance(d, ast.Call) and any(k.arg == "autouse" and isinstance(k.value, ast.Constant) and k.value.value
                                        for k in d.keywords)
        for d in node.decorator_list)


def _top_level(tree: ast.Module) -> dict[str, ast.stmt]:
    """The module's functions, classes and assignments by the name each binds."""
    out: dict[str, ast.stmt] = {}
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[stmt.name] = stmt
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    out[target.id] = stmt
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            out[stmt.target.id] = stmt
    return out


def cone(tree: ast.Module) -> dict[str, ast.stmt]:
    """Every definition of *tree* that every test receives: the hooks, the autouse fixtures, and whatever
    definition of the same module one of those mentions, to any depth."""
    defined = _top_level(tree)
    found = {name: node for name, node in defined.items() if name.startswith("pytest_") or _is_autouse(node)}
    todo = list(found.values())
    while todo:
        for sub in ast.walk(todo.pop()):
            name = sub.id if isinstance(sub, ast.Name) else sub.arg if isinstance(sub, ast.arg) else None
            if name in defined and name not in found:
                found[name] = defined[name]
                todo.append(defined[name])
    return found


def _module_string(node: ast.AST) -> str | None:
    """The module name in ``sys.modules.get("m")``, ``sys.modules["m"]`` or ``import_module("m")``."""
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "modules":
        key = node.slice
        return key.value if isinstance(key, ast.Constant) and isinstance(key.value, str) else None
    if not isinstance(node, ast.Call) or not node.args:
        return None
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    from_sys = name == "get" and isinstance(func, ast.Attribute) and isinstance(func.value, ast.Attribute) \
        and func.value.attr == "modules"
    if not (from_sys or name == "import_module"):
        return None
    first = node.args[0]
    return first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None


def _aliases(scope: ast.AST, resolve: Callable[[str], str | None]) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    """The names *scope* binds to an application module (name -> the module's file), and the names it imports out
    of one (``from core.x import f``: (file, ``f``) -> the local name)."""
    modules: dict[str, str] = {}
    taken: dict[tuple[str, str], str] = {}
    for node in ast.walk(scope):
        if isinstance(node, ast.Import):
            for alias in node.names:
                file = resolve(alias.name)
                if file is not None and alias.asname:
                    modules[alias.asname] = file
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                file = resolve(f"{node.module}.{alias.name}")
                if file is not None:
                    modules[alias.asname or alias.name] = file
                elif (file := resolve(node.module)) is not None:
                    taken[(file, alias.name)] = alias.asname or alias.name
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            named = _module_string(node.value)
            file = resolve(named) if named else None
            if file is not None:
                modules[node.targets[0].id] = file
    return modules, taken


def _table_rows(node: ast.AST, resolve: Callable[[str], str | None]) -> dict[str, set[str]]:
    """For a table of rows that each start with a module's name: the module's file -> the other strings of its
    rows."""
    out: dict[str, set[str]] = {}
    for sub in ast.walk(node):
        if isinstance(sub, (ast.Tuple, ast.List)) and sub.elts and isinstance(sub.elts[0], ast.Constant) \
                and isinstance(sub.elts[0].value, str) and (file := resolve(sub.elts[0].value)) is not None:
            rest = {c.value for elt in sub.elts[1:] for c in ast.walk(elt)
                    if isinstance(c, ast.Constant) and isinstance(c.value, str)}
            out.setdefault(file, set()).update(rest)
    return out


def _tainted(func: ast.AST) -> set[str]:
    """The names of *func* that hold a module looked up by a computed name, or something taken from one."""
    names: set[str] = set()
    grew = True
    while grew:
        grew = False
        for node in ast.walk(func):
            if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
                continue
            value = node.value
            computed = isinstance(value, ast.Call) and getattr(value.func, "attr", getattr(value.func, "id", "")) \
                == "import_module" and value.args and not isinstance(value.args[0], ast.Constant)
            mentions = any(isinstance(sub, ast.Name) and sub.id in names for sub in ast.walk(value))
            if (computed or mentions) and node.targets[0].id not in names:
                names.add(node.targets[0].id)
                grew = True
    return names


def _calls(func: ast.AST, names: set[str]) -> bool:
    """Whether *func* calls one of *names* or something read from one (``mod.f()``, ``cls()``)."""
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            root = node.func
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name) and root.id in names:
                return True
    return False


def _owner_attributes(value: ast.AST) -> list[str]:
    """The attributes the lambdas in one row of a class-name table touch on their owner; :data:`UNKNOWN` for an
    entry that is not a lambda, or that hands the owner on whole."""
    out: list[str] = []
    for entry in value.elts if isinstance(value, (ast.Tuple, ast.List)) else [value]:
        if not isinstance(entry, ast.Lambda) or not entry.args.args:
            out.append(UNKNOWN)
            continue
        owner = entry.args.args[0].arg
        read: set[int] = set()
        for sub in ast.walk(entry.body):
            if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and sub.value.id == owner:
                out.append(sub.attr)
                read.add(id(sub.value))
        if any(isinstance(sub, ast.Name) and sub.id == owner and id(sub) not in read for sub in ast.walk(entry.body)):
            out.append(UNKNOWN)
    return out


def _is_lambda_table(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Dict) and any(isinstance(sub, ast.Lambda) for sub in ast.walk(node))


def _is_type_name(node: ast.AST) -> bool:
    """``type(x).__name__``."""
    return isinstance(node, ast.Attribute) and node.attr == "__name__" and isinstance(node.value, ast.Call) \
        and isinstance(node.value.func, ast.Name) and node.value.func.id == "type"


def _unread_owner_lookups(tree: ast.Module, received: list[ast.stmt]) -> list[str]:
    """Ways *received* finds objects by class name that no table row says: a comparison with ``type(x).__name__``,
    and an assignment into one of the tables anywhere in the module."""
    tables = {target.id for node in received if isinstance(node, (ast.Assign, ast.AnnAssign))
              and _is_lambda_table(node.value)
              for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
              if isinstance(target, ast.Name)}
    out = ["a comparison with type(...).__name__" for node in received for sub in ast.walk(node)
           if isinstance(sub, ast.Compare) and any(map(_is_type_name, [sub.left, *sub.comparators]))]
    out += [f"an assignment into {sub.value.id}" for sub in ast.walk(tree)
            if isinstance(sub, ast.Subscript) and isinstance(sub.ctx, ast.Store)
            and isinstance(sub.value, ast.Name) and sub.value.id in tables]
    return out


def _class_tables(nodes: list[ast.stmt]) -> list[tuple[str, str]]:
    """(class name, attribute) for every row of a table among *nodes*: a dict keyed by strings, with a lambda."""
    out: list[tuple[str, str]] = []
    for node in nodes:
        table = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if not _is_lambda_table(table):
            continue
        if not all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in table.keys):
            out.append((UNKNOWN, "a table with a key that cannot be read"))
            continue
        out.extend((key.value, attr) for key, value in zip(table.keys, table.values)
                   for attr in _owner_attributes(value))
    return out


def seams_taken(source: str, resolve: Callable[[str], str | None],
                classes: Callable[[str], list[str]] = lambda _name: []) -> dict[str, dict[str, str]]:
    """Every application name the conftest *source*'s hooks and autouse fixtures touch: the module's file -> name ->
    :data:`REPLACED`, :data:`CALLED` or :data:`BY_NAME`. *resolve* gives the repository file of a dotted first-party
    module name, or ``None`` for anything else; *classes* gives the first-party files that define a class of a name.
    A name touched both ways is ``CALLED``; a use that cannot be read is filed under :data:`UNKNOWN`."""
    tree = ast.parse(source)
    defined = _top_level(tree)
    received = cone(tree)
    shared_modules, shared_taken = _aliases(ast.Module(body=[s for s in tree.body if isinstance(
        s, (ast.Import, ast.ImportFrom, ast.Assign))], type_ignores=[]), resolve)
    out: dict[str, dict[str, str]] = {}

    def note(file: str, name: str, how: str) -> None:
        names = out.setdefault(file, {})
        if names.get(name) != CALLED:
            names[name] = how

    for node in received.values():
        local_modules, local_taken = _aliases(node, resolve)
        modules = {**shared_modules, **local_modules}
        taken = {**shared_taken, **local_taken}
        accounted: set[int] = set()            # the uses of a module's name that are read below
        for sub in ast.walk(node):
            if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and sub.value.id in modules:
                note(modules[sub.value.id], sub.attr, CALLED)
                accounted.add(id(sub.value))
            elif isinstance(sub, ast.Compare) and all(isinstance(op, (ast.Is, ast.IsNot)) for op in sub.ops):
                # ``if theme is None``: asks whether the module was imported, and takes nothing from it.
                accounted.update(id(side) for side in [sub.left, *sub.comparators] if isinstance(side, ast.Name))
            elif isinstance(sub, ast.Call):
                func = sub.func
                called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                first = sub.args[0] if sub.args else None
                if called in {"setattr", "getattr", "hasattr", "delattr"} and isinstance(first, ast.Name) \
                        and first.id in modules:
                    accounted.add(id(first))
                    second = sub.args[1] if len(sub.args) > 1 else None
                    if isinstance(second, ast.Constant) and isinstance(second.value, str):
                        # ``monkeypatch.setattr(module, "f", stand_in)`` replaces; the builtins read or write.
                        note(modules[first.id], second.value,
                             REPLACED if called == "setattr" and isinstance(func, ast.Attribute) else CALLED)
                    else:
                        note(modules[first.id], UNKNOWN, CALLED)
        bound = {id(sub.value) for sub in ast.walk(node) if isinstance(sub, ast.Assign) and len(sub.targets) == 1
                 and isinstance(sub.targets[0], ast.Name)}
        for sub in ast.walk(node):
            named = _module_string(sub) if id(sub) not in bound else None
            if named and resolve(named) is not None:
                note(resolve(named), UNKNOWN, CALLED)               # used where it is looked up, under no name
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                if sub.id in modules and id(sub) not in accounted:
                    note(modules[sub.id], UNKNOWN, CALLED)          # handed on whole: vars(module), helper(module)
                for (file, name), local in taken.items():
                    if sub.id == local:
                        note(file, name, CALLED)
        # A module looked up by a computed name: the rows of the tables the function reads say which and what.
        looked_up = _tainted(node)
        if looked_up:
            how = CALLED if _calls(node, looked_up) else REPLACED
            tables = [defined[sub.id] for sub in ast.walk(node)
                      if isinstance(sub, ast.Name) and sub.id in defined and isinstance(defined[sub.id], ast.Assign)]
            rows: dict[str, set[str]] = {}
            for table in tables:
                for file, names in _table_rows(table, resolve).items():
                    rows.setdefault(file, set()).update(names)
            for file, names in rows.items():
                for name in names or {UNKNOWN}:
                    note(file, name, how)
    for what in _unread_owner_lookups(tree, list(received.values())):
        note(UNKNOWN, what, BY_NAME)
    for cls, attr in _class_tables(list(received.values())):
        files = classes(cls)
        if len(files) == 1 and attr != UNKNOWN:
            note(files[0], f"{cls}.{attr}", BY_NAME)
        else:
            note(files[0] if len(files) == 1 else UNKNOWN, f"{cls}.{UNKNOWN}" if attr == UNKNOWN else f"{cls}.{attr}",
                 BY_NAME)
    return out
