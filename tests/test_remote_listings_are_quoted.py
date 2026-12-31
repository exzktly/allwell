"""Every script sent to a remote host is built with its paths quoted, and taking one quote away is noticed.

A path put into shell text as it stands breaks on a space and runs what follows a ``;`` or ``$(...)`` on the host. A
remote shell reads only what ``pack_for_login_shell`` or ``guard_script`` was given
(``tests/test_every_ssh_command_is_packed.py`` holds every ``ssh_argv(...)`` to those two), so this check starts at each
call of them, and of ``_rsync_glob`` (``SENDERS``), and follows the text back:

- through a local name to everything it is given: ``=``, ``+=``, ``:=``, unpacking, ``append`` / ``extend`` /
  ``insert``, ``lines[0] =``, and what a ``for`` or a comprehension takes it from;
- through a parameter to that argument at **every** call of the function in the application, also under the name of a
  parameter or a local variable the function was handed on as, so a wrapper needs no entry anywhere;
- through a call to every value the function returns or yields, read with that call's own arguments;
- through string formatting of any kind, reading the literal text as the shell does, so a value inside ``"..."`` or
  ``'...'`` is told from one that stands as words of its own, and into a quoted value that a ``sh -c`` runs.

What it ends at must be a constant, a number, or the answer of a quoting call (``QUOTERS``) that is not itself inside
quotes (where its quotes would be text and a ``$`` in it would expand). **Anything else fails**, a path and a shape the
check cannot follow alike, unless it is a row of ``UNQUOTED_ON_PURPOSE`` with the reason.

The second half asks whether that check notices: every quoting call in ``services/`` is taken away in turn, its argument
put in its place, and the check must then fail. A call it does not notice is a row of ``HARMLESS_TO_LOSE`` with the
reason nothing is lost to a remote shell. The test prints the counts (``ALLWELL_TEST_WORKERS=0`` and ``-s`` show them).

**What it cannot see.**

- *A call it resolves wrongly.* Functions are looked up by name: a plain one in the module that defines or imports it, a
  method among the methods of every class. Two methods of one name are both followed. A function reached through a
  ``partial``, a ``Thread`` or a table is not a call of it here.
- *Order.* A name holds everything the function ever gives it, whichever comes first.
- *What another function puts into a list or dictionary* it was passed.
- *A script among the words of a list*, unless its ``-c`` and the script stand together in a list written out.
- *What an interpolated value leaves open.* A piece of shell text is taken to close the quotes it opens.
- *A number that is not one*: a parameter annotated ``int``, ``float`` or ``bool``, and an answer of ``NUMBER_CALLS``, is
  believed.
- *Whether a row is still true* of the code it describes: a row is a reason somebody wrote.
- *The paths handed to rsync itself*, but for ``_rsync_glob``'s: they are not text of a script here.
"""

from __future__ import annotations

import ast
import copy
import functools
import re
import string
from collections import defaultdict

import pytest

from tests._repo_scan import REPO_ROOT, parse_source, python_sources, rel

#: What a remote shell reads: the call, and the position of the text in it.
SENDERS = {"pack_for_login_shell": 0, "guard_script": 0, "_rsync_glob": 0}

#: The calls that quote for a shell. The first two are the standard library's; every other is a function of
#: ``services/`` made of them, which ``test_every_function_that_quotes_is_known`` finds.
QUOTERS = ("shlex.quote", "shlex.join", "_remote_quote", "_remote_join", "_q", "scratch_word", "_shell_word")

NUMBER_CALLS = ("int", "len", "max", "min", "round", "abs", "sum", "hexdigest", "token_hex", "getpid", "time")
#: Calls whose answer is their receiver's text, or a piece of it.
TEXT_METHODS = ("encode", "decode", "strip", "lstrip", "rstrip", "lower", "upper", "split", "rsplit", "splitlines",
                "partition", "rpartition", "removeprefix", "removesuffix", "replace", "expandtabs", "copy")
#: Calls whose answer is their first argument's text, or its elements.
PASSING_CALLS = ("str", "sorted", "list", "tuple", "set", "frozenset", "dict", "reversed", "iter", "next", "compress",
                 "b64encode", "fromkeys", "dedent", "shlex.split", "posixpath.dirname", "posixpath.basename",
                 "posixpath.normpath")

#: ``(module.function, expression) -> why it needs no quoting``.
UNQUOTED_ON_PURPOSE: dict[tuple[str, str], str] = {
    ("remote_delete.command", "name"): "remote_delete.refusal lets through only [A-Za-z0-9._*+-]; its folder is quoted",
    ("remote_csv.run_csv_name", "csv_prefix"):
        "replaced by * just before unless remote_delete.refusal lets it through as a plain name",
    ("remote_fetch_tracks._glob_of", "alias"): "the host before the colon, which list_remote_glob takes off",
    ("remote_storage.set_expiry_script", "tag"): "_checked refuses a name that is not remote_storage._NAME_RE",
    ("remote_storage.delete_script", "tag"): "_checked refuses a name that is not remote_storage._NAME_RE",
    ("remote_storage._due_check", "n"): "delete_script's name, which _checked holds to remote_storage._NAME_RE",
    ("remote_hold_owner.takeover_script", "job_id"): "digits: remote_hold.parse_state refuses any other job id",
    ("remote_liveness._script", "hint"): "a job id, dropped just before unless it is all digits",
    ("remote_liveness.cancel_pending", "job_id"): "a job id, refused just before unless it is all digits",
    ("remote_process.launch_deferred_driver", "self._launch(*deferred)"):
        "what _start_driver put by, which is what it gives _launch itself, by name, where nothing is put by",
    ("remote_conda._conda_env_guard", "value.split()"): "the two environment names of this repository",
    ("remote_conda._conda_env_guard", "named"): "escaped for the double quotes it is in, in the line that names it",
    ("remote_conda._bootstrap_ready_fix", "env"): "an environment this repository names; the prefix kind has its own text",
}
_HELPER = "the quoting helper itself; {} holds what it writes"
_LOG = "text of a log line, sent nowhere"
_RSYNC_E = "rsync's own -e word, which it splits on this computer: a lost quote breaks a key path with a space, here"
_ENVIRONMENT = "one of the two environment names of this repository"
_LAUNCHER = ("a scheduler command, read back with shlex.split and quoted again by wrap_srun_launch: a lost quote makes "
             "two words of one with a space, and nothing the shell runs")
_STEP = ("the command of a step on a granted node, read back with shlex.split and quoted again by shlex.join in "
         "remote_commands._launch: a lost quote makes two words of one with a space, and nothing the shell runs")
_PASTED = "the command a person pastes into a terminal here, not text the app sends; {} compares it whole"

#: ``(module.function, quoting call) -> why nothing is lost to a remote shell without it``, for the calls whose
#: absence the check does not notice. A call it does notice may not have a row.
HARMLESS_TO_LOSE: dict[tuple[str, str], str] = {
    ("remote_transport._remote_quote", "shlex.quote(s[1:])"): _HELPER.format("tests/test_remote_scripts_quote_paths.py"),
    ("remote_transport._remote_quote", "shlex.quote(s)"): _HELPER.format("tests/test_remote_scripts_quote_paths.py"),
    ("remote_transport._remote_join", "_remote_quote(a)"): _HELPER.format("tests/test_remote_scripts_quote_paths.py"),
    ("remote_storage._q", "shlex.quote(text)"): "the quoting helper itself; its names are held to _NAME_RE as well",
    ("ssh_key_setup._shell_word", "shlex.quote(text)"): _HELPER.format("tests/test_ssh_key_setup.py"),
    ("ssh_key_setup.build_copy_command", "_shell_word(ssh_alias)"): _PASTED.format("tests/test_ssh_key_setup.py"),
    ("ssh_key_setup.build_copy_command", "_shell_word(str(pub_path))"): _PASTED.format("tests/test_ssh_key_setup.py"),
    ("tracking_env.install_commands", "shlex.quote(requirements)"): _PASTED.format("tests/test_track_local_env.py"),
    ("remote_bootstrap._ssh_run", "shlex.quote(c)"): _LOG,
    ("remote_hold._ask", "shlex.quote(o)"): _LOG,
    ("remote_runner._compose_launch", "_remote_join(remote_argv)"): _LOG,
    ("remote_upload.ensure_uploaded", "shlex.quote(c)"): _LOG,
    ("remote_upload.upload_subset", "shlex.quote(c)"): _LOG,
    ("remote_bootstrap.measure_bandwidth", "shlex.quote(a)"): _RSYNC_E,
    ("remote_bootstrap.measure_bandwidth", "shlex.quote(expanded_key)"): _RSYNC_E,
    ("remote_transport._rsync_ssh_transport", "shlex.quote(a)"): _RSYNC_E,
    ("remote_conda._conda_env_guard", "_remote_quote(first)"): _ENVIRONMENT,
    ("remote_conda._conda_env_guard", "_remote_quote(second)"): _ENVIRONMENT,
    ("remote_config._replace", "shlex.join(tokens)"): _LAUNCHER,
    ("remote_config.profile_launcher", "shlex.join(parts)"): _LAUNCHER,
    ("remote_hold.step_launcher", "shlex.join(parts)"): _STEP,
    ("slurm_batch_script.launcher_from_batch_script", "shlex.join([program, *flags])"): _LAUNCHER,
    ("remote_hold_owner.takeover_script", "_remote_quote(job_id)"): "digits: remote_hold.parse_state refuses any other",
    ("remote_storage._due_check", "_q(n)"): "a name _checked holds to remote_storage._NAME_RE",
}
_ROWS_IN: dict[str, set[tuple[str, str]]] = {}
for _row in UNQUOTED_ON_PURPOSE:
    _ROWS_IN.setdefault(_row[0], set()).add(_row)

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.GeneratorExp)
#: How a value stands in the text (:meth:`_Shell.place`): as words, inside quotes, or as the one word a ``sh -c`` runs.
#: ``ONE``: as one word, which is what an argument that lost its quotes has to be. ``ARGV``: a list of words that a
#: joining quoter quotes one by one.
WORDS, INSIDE, SCRIPT, ONE, ARGV = "words", "inside", "script", "one word", "argv"
_RUNS_NEXT = re.compile(r"(sh|python3?)\S*\s+-l?c\s+$")
_NOT_ONE_WORD = re.compile(r"[^\w./:=@%+,-]")
EACH = "*"          # a step of a path into a value: any element of it (a number is that element, a string that key)


def _called(node: ast.AST) -> str:
    return getattr(node.func, "attr", getattr(node.func, "id", "")) if isinstance(node, ast.Call) else ""


def _is_quoter(func: ast.expr) -> bool:
    name = ast.unparse(func)
    return name in QUOTERS or name.rsplit(".", 1)[-1] in QUOTERS


# ── reading shell text ──

class _Shell:
    """Where in shell text a value stands, from the literal text before it: ``words``, or inside ``quotes``."""

    def __init__(self) -> None:
        self.stack: list[str] = []
        self.before = "\n"
        self.tail = ""

    def read(self, text: str) -> None:
        self.tail = (self.tail + text)[-40:]
        i = 0
        while i < len(text):
            c, top = text[i], self.stack[-1] if self.stack else ""
            two = text[i:i + 2]
            if top == "#":
                if c == "\n":
                    self.stack.pop()
            elif top == "'":
                if c == "'":
                    self.stack.pop()
            elif c == "\\":
                i += 1
            elif two == "$(":
                self.stack.append("(")
                i += 1
            elif top == '"':
                if c == '"':
                    self.stack.pop()
            elif c in "'\"":
                self.stack.append(c)
            elif c == "(":
                self.stack.append("(")
            elif c == ")" and top == "(":
                self.stack.pop()
            elif c == "#" and self.before.isspace():
                self.stack.append("#")
            self.before = text[i] if i < len(text) else "x"
            i += 1

    @property
    def quoted(self) -> bool:
        return bool(self.stack) and self.stack[-1] in "'\""

    def value(self) -> None:
        self.before = self.tail = "x"

    @property
    def place(self):
        """How the value that comes next stands: ``INSIDE`` quotes, as the ``SCRIPT`` of a ``sh -c``, or as ``WORDS``."""
        return INSIDE if self.quoted else SCRIPT if _RUNS_NEXT.search(self.tail) else WORDS


# ── the functions of the application ──

class _Function:
    def __init__(self, path, node, outer, method: bool) -> None:
        self.path, self.node, self.outer, self.method = path, node, outer, method
        self.name = getattr(node, "name", "<module>")
        args = getattr(node, "args", None)
        self.positional = [a.arg for a in (*args.posonlyargs, *args.args)] if args else []
        self.params = {a.arg: a for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)} if args else {}
        self._given = None
        self._own = None

    def scopes(self) -> list[_Function]:
        """This function and the ones it is nested in."""
        return [self, *(self.outer.scopes() if self.outer is not None else [])]

    def own(self) -> list[ast.AST]:
        """The nodes of this function that are not a nested function's."""
        if self._own is None:
            self._own, todo = [], list(ast.iter_child_nodes(self.node))
            while todo:
                n = todo.pop()
                self._own.append(n)
                if not isinstance(n, (*_FUNCTIONS, ast.ClassDef)):
                    todo.extend(ast.iter_child_nodes(n))
        return self._own

    def given(self) -> dict[str, list[tuple[tuple, ast.expr, bool]]]:
        """``name -> [(steps into the value, the value, whether it is one element of the name)]``."""
        if self._given is None:
            self._given = defaultdict(list)
            for n in self.own():
                if isinstance(n, ast.Assign):
                    for target in n.targets:
                        self._bind(target, (), n.value)
                elif isinstance(n, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
                    self._bind(n.target, (), n.value)
                elif isinstance(n, (ast.For, ast.AsyncFor)):
                    self._bind(n.target, (EACH,), n.iter)
                elif isinstance(n, ast.comprehension):
                    self._bind(n.target, (EACH,), n.iter)
                elif isinstance(n, ast.withitem) and n.optional_vars is not None:
                    self._bind(n.optional_vars, (), n.context_expr)
                elif isinstance(n, ast.ExceptHandler) and n.name:
                    self._given[n.name].append(((), ast.Name(id="an_exception"), False))
                elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name):
                    if n.func.attr in ("append", "insert", "add", "appendleft", "setdefault") and n.args:
                        self._given[n.func.value.id].append(((), n.args[-1], True))
                    elif n.func.attr in ("extend", "update") and n.args:
                        self._given[n.func.value.id].append(((), n.args[0], False))
        return self._given

    def _bind(self, target, steps: tuple, value) -> None:
        if isinstance(target, ast.Name):
            self._given[target.id].append((steps, value, False))
        elif isinstance(target, (ast.Tuple, ast.List)):
            for i, t in enumerate(target.elts):
                starred = isinstance(t, ast.Starred)
                self._bind(t.value if starred else t, steps if starred else (*steps, i), value)
        elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
            self._given[target.value.id].append((steps, value, True))


class _App:
    """Every function, call and module constant of the files given."""

    def __init__(self, paths) -> None:
        self.functions: list[_Function] = []
        self.named: dict[str, list[_Function]] = defaultdict(list)
        self.calls: dict[str, list[tuple[ast.Call, _Function]]] = defaultdict(list)
        #: ``name -> [(reference, the call it is an argument of or None, function)]`` where the name is not called.
        self.handed: dict[str, list[tuple]] = defaultdict(list)
        self.modules: dict[object, _Function] = {}
        self.imports: dict[object, dict[str, tuple[str, str]]] = {}
        for path in paths:
            self.add(path, parse_source(path))

    def add(self, path, tree) -> None:
        module = self.modules[path] = _Function(path, tree, None, False)
        self.imports[path] = {}
        self._visit(module, tree, path)

    def _visit(self, function: _Function, node, path, in_class=False) -> None:
        call = node if isinstance(node, ast.Call) else None
        for n in ast.iter_child_nodes(node):
            if isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load) and not (call and n is call.func):
                self.handed[getattr(n, "attr", getattr(n, "id", ""))].append((n, call, function))
            if isinstance(n, _FUNCTIONS):
                inner = _Function(path, n, function, in_class)
                self.functions.append(inner)
                self.named[n.name].append(inner)
                self._visit(inner, n, path)
                continue
            if isinstance(n, ast.Call):
                self.calls[_called(n)].append((n, function))
            elif isinstance(n, ast.ImportFrom) and n.module:
                for a in n.names:
                    self.imports[path][a.asname or a.name] = (n.module, a.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    self.imports[path][a.asname or a.name] = (a.name, "")
            self._visit(function, n, path, isinstance(n, ast.ClassDef))

    def module(self, dotted: str) -> _Function | None:
        path = REPO_ROOT.joinpath(*dotted.split(".")).with_suffix(".py")
        if path not in self.modules and path.is_file():
            self.modules[path] = _Function(path, parse_source(path), None, False)
        return self.modules.get(path)

    def constant(self, node, path) -> tuple[_Function, str] | None:
        """The module, and the name in it, that *node* reads: ``NAME`` or ``module.NAME``."""
        imported = self.imports.get(path, {})
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in imported:
            package, name = imported[node.value.id]
            module, wanted = self.module(f"{package}.{name}" if name else package), node.attr
        elif isinstance(node, ast.Name) and node.id in imported:
            package, wanted = imported[node.id]
            module = self.module(package)
        elif isinstance(node, ast.Name):
            module, wanted = self.modules.get(path), node.id
        else:
            return None
        return (module, wanted) if module is not None and wanted in module.given() else None

    def targets(self, call: ast.Call, path) -> list[_Function]:
        """The functions *call* may be of: the one its module defines or imports, else, for ``x.name(...)``, every
        method of that name (its own class's file first for ``self.name(...)``)."""
        name, imported = _called(call), self.imports.get(path, {})
        if isinstance(call.func, ast.Attribute):
            on = call.func.value
            if isinstance(on, ast.Name) and on.id in imported:
                package, inner = imported[on.id]
                return self._plain(name, REPO_ROOT.joinpath(*f"{package}.{inner}".strip(".").split(".")))
            if name in TEXT_METHODS:
                return []
            methods = [f for f in self.named.get(name, []) if f.method]
            own = [f for f in methods if f.path == path] if isinstance(on, ast.Name) and on.id == "self" else []
            return own or methods
        here = [f for f in self.named.get(name, []) if not f.method and f.path == path]
        if here or name not in imported:
            return here
        package, name = imported[name]
        return self._plain(name, REPO_ROOT.joinpath(*package.split(".")))

    def _plain(self, name: str, module) -> list[_Function]:
        return [f for f in self.named.get(name, []) if not f.method and f.path == module.with_suffix(".py")]


# ── following the text back ──

class _Via:
    """The call a function's answer is being read for, so its parameters are that call's arguments and no other's."""

    def __init__(self, call, caller, callee, before) -> None:
        self.call, self.caller, self.callee, self.before = call, caller, callee, before
        self.depth = before.depth + 1 if before else 1


class _Scan:
    """What the text of every script sent is made of. *removed* is a quoting call to read as its argument."""

    def __init__(self, app: _App, removed: ast.Call | None = None) -> None:
        self.app, self.removed = app, removed
        self.sent = 0
        self.findings: dict[str, None] = {}
        self.exempted: set[tuple[str, str]] = set()
        #: Every quoting call reached, and each way it was: ``id(call) -> [(function, steps, inside, via, entered)]``.
        self.quoted: dict[int, list[tuple]] = defaultdict(list)
        self.seen: set = set()
        self.todo: list = []
        self.via: _Via | None = None
        #: ``file:line`` of each place the value being followed was put into shell text, the last one first.
        self.entered: tuple[str, ...] = ()
        self.inside = WORDS
        self.vias: dict[tuple, _Via] = {}

    def run(self) -> _Scan:
        for sender, index in SENDERS.items():
            for call, function in self.app.calls.get(sender, []):
                self.sent += 1
                if len(call.args) > index:
                    self.follow(call.args[index], function)
                else:
                    self.fail(call, function, "a sender called without its text in place")
        return self.work()

    def work(self) -> _Scan:
        while self.todo:
            node, function, steps, inside, self.via, self.entered = self.todo.pop()
            self.inside = inside
            handler = getattr(self, f"_{type(node).__name__}", None)
            if handler is None or len(steps) > 6:
                self.fail(node, function, "cannot follow")
            else:
                handler(node, function, steps, inside)
        return self

    def fail(self, node, function, why: str) -> None:
        if self.inside != ARGV and not self.on_purpose(node, function):     # in ARGV every word is quoted, whatever it is
            self.findings.setdefault(f"{_rel(function.path)}:{getattr(node, 'lineno', 0)} {ast.unparse(node)} in "
                                     f"{function.name}(): {why}"
                                     + (f" (enters the script at {', '.join(self.entered)})" if self.entered else ""))

    def follow(self, node, function, steps: tuple = (), inside: str = WORDS, *via) -> None:
        """Check the value *steps* leads to in *node*; *inside* says how it stands in the text (``WORDS`` …)."""
        via = via[0] if via else self.via
        key = (id(node), id(function), steps, inside, id(via))
        if key in self.seen:
            return
        self.seen.add(key)
        if not self.on_purpose(node, function):
            self.todo.append((node, function, steps, inside, via, self.entered))

    def on_purpose(self, node, function) -> bool:
        """Whether *node* is a row of ``UNQUOTED_ON_PURPOSE``. A row for a name holds while the function gives the
        name its value in one place, which is the place the row's reason is about."""
        place = f"{function.path.stem}.{function.name}"
        rows = _ROWS_IN.get(place, ())
        row = (place, ast.unparse(node)) if rows else None
        if row not in rows or (isinstance(node, ast.Name)
                               and len(function.given().get(node.id, ())) + (node.id in function.params) > 1):
            return False
        self.exempted.add(row)
        return True

    # each kind of expression

    def _Constant(self, node, function, steps, inside):
        if inside in (SCRIPT, ONE) and isinstance(node.value, str) and _NOT_ONE_WORD.search(node.value):
            self.fail(node, function, "more than one word, unquoted")

    def _Compare(self, node, function, steps, inside):
        pass

    def _UnaryOp(self, node, function, steps, inside):
        pass                                                    # a number, or ``not``

    def _IfExp(self, node, function, steps, inside):
        self.follow(node.body, function, steps, inside)
        self.follow(node.orelse, function, steps, inside)

    def _BoolOp(self, node, function, steps, inside):
        for value in node.values:
            self.follow(value, function, steps, inside)

    def _NamedExpr(self, node, function, steps, inside):
        self.follow(node.value, function, steps, inside)

    def _Starred(self, node, function, steps, inside):
        self.follow(node.value, function, (EACH, *steps), inside)

    def _Tuple(self, node, function, steps, inside):
        if steps and isinstance(steps[0], int) and -len(node.elts) <= steps[0] < len(node.elts) and not any(
                isinstance(e, ast.Starred) for e in node.elts):
            self.follow(node.elts[steps[0]], function, steps[1:], inside)
            return
        for i, element in enumerate(node.elts):
            if isinstance(element, ast.Starred):
                self.follow(element.value, function, steps or (EACH,), inside)
            elif inside == ARGV:
                if i and isinstance(node.elts[i - 1], ast.Constant) and node.elts[i - 1].value in ("-c", "-lc"):
                    self.follow(element, function)
            else:
                self.follow(element, function, steps[1:], inside)

    _List = _Set = _Tuple

    def _ListComp(self, node, function, steps, inside):
        self.follow(node.elt, function, steps[1:], inside)

    _SetComp = _GeneratorExp = _ListComp

    def _Dict(self, node, function, steps, inside):
        step = steps[0] if steps else EACH
        if step == EACH:
            values = [k for k in node.keys if k is not None]
        else:
            keyed = [v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant) and k.value == step]
            values = keyed or list(node.values)
        for value in values:
            self.follow(value, function, steps[1:], inside)

    def _DictComp(self, node, function, steps, inside):
        self.follow(node.key if steps and steps[0] == EACH else node.value, function, steps[1:], inside)

    def _Subscript(self, node, function, steps, inside):
        if isinstance(node.slice, ast.Slice):
            self.follow(node.value, function, steps, inside)
            return
        key = node.slice
        if isinstance(key, ast.UnaryOp) and isinstance(key.op, ast.USub) and isinstance(key.operand, ast.Constant):
            step = -key.operand.value
        else:
            step = key.value if isinstance(key, ast.Constant) else "any key"
        self.follow(node.value, function, (step, *steps), inside)

    def _JoinedStr(self, node, function, steps, inside):
        self.text(node, function, inside)

    def _BinOp(self, node, function, steps, inside):
        if isinstance(node.op, (ast.Add, ast.Mod)):
            if steps:
                self.follow(node.left, function, steps, inside)
                self.follow(node.right, function, steps, inside)
            else:
                self.text(node, function, inside)
        else:                                                   # arithmetic, ``"x" * n``, sets, or a ``Path`` with ``/``
            self.follow(node.left, function, steps, inside)
            self.follow(node.right, function, steps, inside)

    def _Name(self, node, function, steps, inside):
        where, via = function, self.via
        while where is not None:
            while via is not None and via.callee is not where:
                via = via.before
            given = where.given().get(node.id, [])
            for more, value, element in given:
                if not element:
                    self.follow(value, where, (*more, *steps), inside, via)
                elif steps:
                    self.follow(value, where, (*more, *steps[1:]), inside, via)
                else:
                    self.follow(value, where, more, inside, via)
            if node.id in where.params:
                self.parameter(node, where, steps, inside, via)
                return
            if given:
                return
            where = where.outer
        self._constant(node, function, steps, inside)

    def _Attribute(self, node, function, steps, inside):
        self._constant(node, function, steps, inside)

    def _constant(self, node, function, steps, inside):
        found = self.app.constant(node, function.path)
        if found is None:
            self.fail(node, function, "inside quotes" if inside == INSIDE else "unquoted")
            return
        module, name = found
        for more, value, element in module.given()[name]:
            self.follow(value, module, (*more, *steps), inside, None)

    def parameter(self, node, function: _Function, steps, inside, via) -> None:
        """What every caller passes for a parameter, or the one call the function's answer is read for."""
        annotation = function.params[node.id].annotation
        if annotation is not None and ast.unparse(annotation).strip("'\"") in ("int", "float", "bool"):
            return
        args = function.node.args
        defaults = dict(zip(reversed(function.positional), reversed(args.defaults)))
        defaults.update({a.arg: d for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None})
        calls = [(via.call, via.caller)] if via is not None else [
            (c, f) for c, f in self.app.calls.get(function.name, []) if function in self.app.targets(c, f.path)]
        before = via.before if via is not None else None
        if via is None:
            calls += self.under_another_name(function)
        if not calls:
            self.fail(node, function, "a parameter of a function nothing calls by its name")
        for call, caller in calls:
            bound = function.method
            keyword = [k.value for k in call.keywords if k.arg == node.id]
            index = function.positional.index(node.id) - bound if node.id in function.positional else None
            if keyword:
                self.follow(keyword[0], caller, steps, inside, before)
            elif index is not None and index < len(call.args) and not any(
                    isinstance(a, ast.Starred) for a in call.args[:index + 1]):
                self.follow(call.args[index], caller, steps, inside, before)
            elif any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
                self.fail(call, caller, f"cannot follow {node.id} through * or **")
            elif node.id in defaults:
                self.follow(defaults[node.id], function, steps, inside, None)
            else:
                self.fail(call, caller, f"cannot find {node.id} in this call")

    def under_another_name(self, function: _Function) -> list[tuple[ast.Call, _Function]]:
        """The calls of *function* under the name of a parameter it was handed over as, or a local name it was given."""
        found = []
        for reference, call, caller in self.app.handed.get(function.name, []):
            if isinstance(reference, ast.Attribute) != function.method:
                continue
            names = [(name, caller) for name, values in caller.given().items()
                     if any(value is reference for _steps, value, _element in values)]
            for callee in self.app.targets(call, caller.path) if call is not None else ():
                bound = callee.method and isinstance(call.func, ast.Attribute)
                names += [(callee.positional[i + bound], callee) for i, a in enumerate(call.args)
                          if a is reference and i + bound < len(callee.positional)]
                names += [(k.arg, callee) for k in call.keywords if k.value is reference]
            found += [(c, f) for name, place in names for c, f in self.app.calls.get(name, [])
                      if isinstance(c.func, ast.Name) and place in f.scopes()]
        return found

    def _Call(self, node, function, steps, inside):
        name, on, args = _called(node), getattr(node.func, "value", None), node.args
        if _is_quoter(node.func):
            joins = name.endswith("join")
            if node is self.removed:
                self.follow(args[0], function, (EACH,) if joins else (), ONE if inside == WORDS else inside)
                return
            self.quoted[id(node)].append((function, steps, inside, self.via, self.entered))
            if inside == INSIDE:
                self.fail(node, function, "a quoted value inside quotes")
            elif joins and inside in (SCRIPT, ONE):
                self.fail(node, function, "more than one word, where one is read")
            elif joins:
                self.follow(args[0], function, (EACH,), ARGV)       # one of the words may be the script of a ``sh -c``
            elif inside == SCRIPT:
                self.follow(args[0], function)
        elif name in NUMBER_CALLS:
            pass
        elif name == "join" and on is not None and ast.unparse(on) == "posixpath":
            for part in args:
                self.follow(part, function, (), inside)
        elif name in ("join", "format") and on is not None and args + node.keywords:
            self.text(node, function, inside)
        elif name in ("enumerate", "zip"):
            if len(steps) > 1 and isinstance(steps[1], int):
                if name == "zip":
                    self.follow(args[steps[1]], function, (EACH, *steps[2:]), inside)
                elif steps[1]:
                    self.follow(args[0], function, (EACH, *steps[2:]), inside)
            else:
                self.fail(node, function, "cannot follow")
        elif name == "range" or name in ("set", "list", "dict", "tuple", "frozenset") and not args + node.keywords:
            pass
        elif name == "map" and len(args) == 2:
            if _is_quoter(args[0]):
                self.quoted[id(node)].append((function, steps, inside, self.via, self.entered))
                if node is self.removed:
                    self.follow(args[1], function, (EACH,), ONE if inside == WORDS else inside)
                elif inside == INSIDE:
                    self.fail(node, function, "a quoted value inside quotes")
            else:
                self.fail(node, function, "cannot follow")
        elif name == "sub" and on is not None and ast.unparse(on) == "re":
            for part in args[1:3]:
                self.follow(part, function, (), inside)
        elif name in ("get", "pop") and on is not None and args:
            step = args[0].value if isinstance(args[0], ast.Constant) else "any key"
            self.follow(on, function, (step, *steps), inside)
            for other in args[1:]:
                self.follow(other, function, steps, inside)
        elif name in ("items", "values") and on is not None and not args:
            if name == "items" and len(steps) > 1 and steps[1] == 0:
                self.follow(on, function, (EACH, *steps[2:]), inside)
            else:
                self.follow(on, function, ("any key", *steps[1 if name == "values" else 2:]), inside)
        elif (name if isinstance(node.func, ast.Name) or ast.unparse(node.func) not in PASSING_CALLS
              else ast.unparse(node.func)) in PASSING_CALLS and args:
            self.follow(args[0], function, steps, inside)
        elif self.app.targets(node, function.path):
            for callee in self.app.targets(node, function.path):
                self.returned(callee, steps, inside, node, function)
        elif name in TEXT_METHODS and on is not None and (name != "replace" or len(args) == 2):
            for part in (on, *args[1:2]) if name == "replace" else (on,):
                self.follow(part, function, (), inside)
        else:
            self.fail(node, function, "cannot follow")

    def returned(self, callee: _Function, steps, inside, call, function) -> None:
        via = None
        if self.via is None or self.via.depth < 12:
            via = self.vias.setdefault((id(call), id(callee), id(self.via)), _Via(call, function, callee, self.via))
        yields = [n.value for n in callee.own() if isinstance(n, ast.Yield) and n.value is not None]
        for value in yields:
            self.follow(value, callee, steps[1:], inside, via)
        for n in callee.own():
            if isinstance(n, ast.Return) and n.value is not None:
                self.follow(n.value, callee, steps, inside, via)

    # text put together from parts

    def text(self, node, function, inside: str) -> None:
        if inside == ARGV:
            return
        shell, parts = _Shell(), list(self.parts(node, function))
        if (len(parts) > 2 and parts[0] == "" and isinstance(parts[1], tuple) and isinstance(parts[1][0], ast.Attribute)
                and parts[1][0].attr == "ssh_alias" and isinstance(parts[2], str) and parts[2].startswith(":")):
            parts = parts[2:]                       # ``host:path``, as rsync reads it: only the path is shell text
        if inside in (SCRIPT, ONE) and len([part for part in parts if part != ""]) > 1:
            self.fail(node, function, "more than one word, unquoted")
            return
        before = self.entered
        for part in parts:
            if isinstance(part, str):
                shell.read(part)
                continue
            value, steps = part
            place = f"{_rel(function.path)}:{getattr(value, 'lineno', node.lineno)}"
            self.entered = before if place in before else (place, *before)
            self.follow(value, function, steps, shell.place if inside == WORDS else inside)
            shell.value()
        self.entered = before

    def parts(self, node, function):
        """Literal strings and ``(expression, steps)`` pairs, in the order the text has them."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value
        elif isinstance(node, ast.JoinedStr):
            yield ""
            for part in node.values:
                if isinstance(part, ast.FormattedValue):
                    yield (part, ()) if part.conversion != -1 else (part.value, ())
                else:
                    yield str(part.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            yield from self.parts(node.left, function)
            yield from self.parts(node.right, function)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and (
                "%(" in str(getattr(node.left, "value", "")) or isinstance(node.right, (ast.Dict, ast.DictComp))):
            self.fail(node, function, "cannot follow a % template filled by name")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
            values = list(node.right.elts) if isinstance(node.right, ast.Tuple) else [node.right]
            for i, literal in enumerate(re.split(r"%[-0-9.]*[a-z]", str(node.left.value).replace("%%", "\0"))):
                if i:
                    yield (values[i - 1] if i <= len(values) else node.right, ())
                yield literal.replace("\0", "%")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            yield (node.left, ())
            yield (node.right, ())
        elif _called(node) == "format" and any(k.arg is None for k in node.keywords):
            self.fail(node, function, "cannot follow format(**…)")
        elif _called(node) == "format" and isinstance(node.func.value, ast.Constant):
            taken = 0
            for literal, field, _spec, _conversion in string.Formatter().parse(node.func.value.value):
                yield literal
                if field is None:
                    continue
                named = [k.value for k in node.keywords if k.arg == field]
                if named:
                    yield (named[0], ())
                elif field in ("", *map(str, range(len(node.args)))):
                    yield (node.args[int(field) if field else taken], ())
                    taken += 1
                else:
                    self.fail(node, function, f"cannot follow the format field {field!r}")
        elif _called(node) == "format":
            yield (node.func.value, ())
            yield from ((v, ()) for v in (*node.args, *(k.value for k in node.keywords)))
        elif _called(node) == "join" and ast.unparse(getattr(node.func, "value", node)) == "posixpath":
            yield (node, ())                                    # a path's parts, not a separator and what it joins
        elif _called(node) == "join" and isinstance(node.args[0], (ast.Tuple, ast.List)):
            for element in node.args[0].elts:
                if isinstance(element, ast.Starred):
                    yield (element.value, (EACH,))
                else:
                    yield from self.parts(element, function)
                yield from self.parts(node.func.value, function)
        elif _called(node) == "join" and node.args:
            yield (node.args[0], (EACH,))
            yield (node.func.value, ())
        else:
            yield (node, ())


def _rel(path) -> str:
    return rel(path)


@functools.lru_cache(maxsize=2)
def _app_of(paths: tuple) -> _App:
    return _App(paths)


def _app() -> _App:
    """The application's functions: ``services/``, and the panes and commands that call it."""
    return _app_of(tuple(python_sources(roots=("services", "analyze", "agent", "scripts"), include_root_modules=False)))


def _quoting_calls(app: _App) -> list[tuple[ast.Call, _Function]]:
    """Every call in ``services/`` that quotes, ``map(_remote_quote, …)`` among them."""
    found = [(call, function) for calls in app.calls.values() for call, function in calls
             if _is_quoter(call.func) or (_called(call) == "map" and _is_quoter(call.args[0]))]
    return [(c, f) for c, f in found if "services" in f.path.parts]


def _without(app: _App, base: _Scan, call: ast.Call) -> _Scan:
    """What the check finds with *call* taken away: its argument followed from every place the call was reached."""
    scan = _Scan(app, removed=call)
    for function, steps, inside, via, scan.entered in base.quoted.get(id(call), ()):
        scan.follow(call, function, steps, inside, via)
    return scan.work()


def _place(function: _Function) -> str:
    return f"{function.path.stem}.{function.name}"


def test_every_remote_script_quotes_its_paths():
    findings = _Scan(_app()).run().findings
    assert not findings, ("in remote shell text and not known to be safe there (quote it with _remote_quote, write it "
                          "so the check can follow it, or add it to UNQUOTED_ON_PURPOSE with the reason):\n"
                          + "\n".join(findings))


def test_the_check_still_reaches_the_scripts():
    scan = _Scan(_app()).run()
    assert scan.sent >= 18 and len(scan.quoted) >= 165, f"only {scan.sent} sends and {len(scan.quoted)} quoting calls"
    unused = set(UNQUOTED_ON_PURPOSE) - scan.exempted
    assert not unused, f"rows of UNQUOTED_ON_PURPOSE that exempt nothing: {sorted(unused)}"


def test_taking_any_quoting_call_away_is_noticed(capsys):
    app = _app()
    base = _Scan(app).run()
    calls = _quoting_calls(app)
    missed = [(f"{_place(function)}", ast.unparse(call), call, function) for call, function in calls
              if not _without(app, base, call).findings]
    rostered = [m for m in missed if m[:2] in HARMLESS_TO_LOSE]
    with capsys.disabled():
        print(f"\n{len(calls)} quoting calls: {len(calls) - len(missed)} noticed when taken away, {len(rostered)} "
              f"harmless to lose ({len(HARMLESS_TO_LOSE)} rows)")
    unnoticed = [f"{_rel(function.path)}:{call.lineno} {text} in {place}" for place, text, call, function in missed
                 if (place, text) not in HARMLESS_TO_LOSE]
    assert not unnoticed, ("a quoting call the check would not miss: make the check reach it, or add it to "
                           "HARMLESS_TO_LOSE with the reason:\n" + "\n".join(unnoticed))
    unused = set(HARMLESS_TO_LOSE) - {m[:2] for m in missed}
    assert not unused, f"rows of HARMLESS_TO_LOSE for a call that is gone or is noticed: {sorted(unused)}"
    assert len(calls) >= 200, f"only {len(calls)} quoting calls found"


@pytest.mark.parametrize("module, function, call", [
    ("remote_hold", "compose_hold_script", "_remote_quote(getattr(paths, name))"),
    ("remote_batch_resume", "adopt_finished", "_remote_quote(ref)"),
    ("remote_commands", "_launch", "shlex.quote(inner)"),
])
def test_a_call_taken_away_reads_as_the_source_without_it(module, function, call):
    """The sweep reads a call as its argument; here the call is really gone, from a copy of the module's tree."""
    path = REPO_ROOT / "services" / f"{module}.py"
    tree = copy.deepcopy(parse_source(path))
    taken = []

    class Remove(ast.NodeTransformer):
        def visit_Call(self, node):
            self.generic_visit(node)
            if ast.unparse(node) != call:
                return node
            taken.append(node)
            return node.args[0]

    for node in ast.walk(tree):
        if isinstance(node, _FUNCTIONS) and node.name == function:
            Remove().visit(node)
    assert taken, f"{call} is no longer in {module}.{function}"
    app = _App(p for p in _app().modules if p != path and "tests" not in p.parts)
    app.add(path, tree)
    assert any(f"{module}.py" in finding or function in finding for finding in _Scan(app).run().findings)


def test_every_function_that_quotes_is_known():
    """A new wrapper that quotes its argument joins ``QUOTERS``, or its own calls would be left out of the sweep; and a
    quoting function under another name would be missed by both halves."""
    app, wrappers, renamed = _app(), set(), []
    for function in app.functions:
        if "services" not in function.path.parts or not 1 <= len(function.params) - function.method <= 1:
            continue
        for node in function.own():
            if isinstance(node, ast.Return) and isinstance(node.value, ast.Call) and _is_quoter(node.value.func) \
                    and isinstance(node.value.args[0], ast.Name) and node.value.args[0].id in function.params:
                wrappers.add(function.name)
    for name in {q.rsplit(".", 1)[-1] for q in QUOTERS} - {"join", "_q"}:
        renamed += [f"{_rel(f.path)}:{n.lineno} {ast.unparse(n)}" for n, call, f in app.handed.get(name, [])
                    if "services" in f.path.parts and _called(call) != "map"]
    for path, names in app.imports.items():
        renamed += [f"{_rel(path)} imports {name}" for name, (package, _inner) in names.items()
                    if package == "shlex" and name != "shlex"]
    assert wrappers and wrappers <= set(QUOTERS), f"not in QUOTERS: {sorted(wrappers - set(QUOTERS))}"
    assert not renamed, f"a quoting function under another name: {renamed}"
