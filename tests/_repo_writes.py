"""Find the places a test file writes, renames, moves or deletes something under the repository root.

The mistake this exists for: a test overwrote the real ``services/remote_bootstrap.py`` for the length of the test
(``target.rename(backup); target.write_text(shim)``), and under xdist (``--dist load``) another worker that imported the
real file in that window ran the shim. A test's files go in ``tmp_path`` or a scratch dir; the repository is read only.

What the AST can decide is a *taint* over path expressions inside one function (module-level names are inherited):

* a path is **repo-rooted** when it is built from ``__file__``, from a repository-root name (``REPO_ROOT``, ``ROOT``,
  ``repo_root()``, …) or from a variable assigned from either, through ``/``, ``.parent``, ``.parents[n]``,
  ``.resolve()``, ``.joinpath``, ``.with_suffix``, ``Path(...)``, ``str(...)``, ``os.path.join`` and the like;
* a variable assigned from anything else (``tmp_path / "x"``, a fixture argument) is not, from that line on.

A **write** is a method on a repo-rooted path (``write_text``, ``write_bytes``, ``rename``, ``replace``, ``unlink``,
``mkdir``, ``touch``, ``open`` for writing, …), a repo-rooted argument to ``os.remove``/``os.rename``/…, ``shutil.move``
or ``shutil.rmtree``, a repo-rooted *destination* of ``shutil.copy*``/``copytree``, or ``open()`` of a repo-rooted path in
a writing mode. Reading from the repository, and copying it into a scratch tree, are not writes.

What it cannot decide: a path reached through a function it does not know (``helper(ROOT)`` returning a path), a path
stored in an attribute, or a string spelled out by hand. Those are the guard's known blind spots; a test that does one of
them is a finding for a reviewer, not for this scan.
"""

from __future__ import annotations

import ast

#: Names that hold the repository root (or a directory inside it) wherever they are read.
ROOT_NAMES = frozenset({
    "REPO_ROOT", "_REPO_ROOT", "ROOT", "_ROOT", "REPO", "REPO_DIR", "PROJECT_ROOT", "TESTS_DIR", "_TESTS_DIR",
    "repo_root", "HERE", "_HERE", "BASE_DIR", "SRC_ROOT",
})
#: Functions whose call yields the repository root.
ROOT_CALLS = frozenset({"repo_root", "_repo_root", "get_repo_root"})

#: ``Path`` methods that change the file system, whatever their arguments.
WRITING_METHODS = frozenset({
    "write_text", "write_bytes", "rename", "replace", "unlink", "rmdir", "mkdir", "touch", "symlink_to",
    "hardlink_to", "chmod",
})
#: Attributes / methods of a path that are not themselves a repo-rooted path.
NOT_A_PATH = frozenset({
    "read_text", "read_bytes", "exists", "is_file", "is_dir", "stat", "samefile", "relative_to", "as_posix", "name",
    "stem", "suffix", "suffixes", "parts", "is_relative_to", "match", "open", "lstat", "is_symlink", "owner", "group",
})
#: Calls that carry a path through unchanged.
PATH_CARRIERS = frozenset({"Path", "PurePath", "str", "fspath", "join", "dirname", "abspath", "realpath", "normpath",
                           "expanduser", "PosixPath", "WindowsPath"})
OS_WRITES = frozenset({"remove", "unlink", "rename", "replace", "rmdir", "removedirs", "mkdir", "makedirs", "truncate",
                       "symlink", "link", "chmod"})
SHUTIL_ANY = frozenset({"move", "rmtree"})            # every argument is touched
SHUTIL_DEST = frozenset({"copy", "copy2", "copyfile", "copytree", "copymode", "copystat"})  # only the destination


def _is_writing_mode(call: ast.Call, position: int) -> bool:
    mode = None
    if len(call.args) > position:
        mode = call.args[position]
    for kw in call.keywords:
        if kw.arg == "mode":
            mode = kw.value
    return (isinstance(mode, ast.Constant) and isinstance(mode.value, str)
            and any(c in mode.value for c in "wax+"))


class _Scan(ast.NodeVisitor):
    def __init__(self, env: set[str], where: str, found: list[tuple[int, str, str]]):
        self.env = env            # names currently holding a repo-rooted path
        self.where = where        # qualified name of the enclosing function ("<module>" at top level)
        self.found = found

    # ── taint ───────────────────────────────────────────────────────────
    def rooted(self, node: ast.AST | None) -> bool:
        if node is None:
            return False
        if isinstance(node, ast.Name):
            return node.id == "__file__" or node.id in self.env or (node.id in ROOT_NAMES and node.id not in self._cleared)
        if isinstance(node, ast.Constant):
            return False
        if isinstance(node, ast.Attribute):
            if node.attr in NOT_A_PATH:
                return False
            if isinstance(node.value, ast.Name) and node.value.id == "__file__":
                return True
            return self.rooted(node.value) or (node.attr in ROOT_NAMES and node.attr != "HERE")
        if isinstance(node, ast.Subscript):
            return self.rooted(node.value)
        if isinstance(node, ast.BinOp):
            return self.rooted(node.left) or self.rooted(node.right)
        if isinstance(node, ast.IfExp):
            return self.rooted(node.body) or self.rooted(node.orelse)
        if isinstance(node, ast.JoinedStr):
            return any(self.rooted(v.value) for v in node.values if isinstance(v, ast.FormattedValue))
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
            if name in ROOT_CALLS:
                return True
            if isinstance(fn, ast.Attribute) and name not in NOT_A_PATH and name not in PATH_CARRIERS:
                if self.rooted(fn.value):          # a method of a repo-rooted path: .resolve(), .glob(), .joinpath(), …
                    return True
            if name in PATH_CARRIERS or (isinstance(fn, ast.Attribute) and name in ("joinpath",)):
                return any(self.rooted(a) for a in node.args)
            return False
        return False

    _cleared: frozenset = frozenset()

    def bind(self, target: ast.AST, rooted: bool) -> None:
        if isinstance(target, ast.Name):
            if rooted:
                self.env.add(target.id)
            else:
                self.env.discard(target.id)
                if target.id in ROOT_NAMES:
                    self._cleared = self._cleared | {target.id}
        elif isinstance(target, (ast.Tuple, ast.List)):
            for t in target.elts:
                self.bind(t, rooted)

    # ── sinks ───────────────────────────────────────────────────────────
    def hit(self, node: ast.AST, what: str) -> None:
        self.found.append((node.lineno, self.where, what))

    def visit_Call(self, node: ast.Call) -> None:
        self.generic_visit(node)
        fn = node.func
        if isinstance(fn, ast.Attribute):
            attr = fn.attr
            base = fn.value
            base_name = base.id if isinstance(base, ast.Name) else ""
            if base_name == "os" and attr in OS_WRITES and any(self.rooted(a) for a in node.args):
                self.hit(node, f"os.{attr}")
            elif base_name == "shutil" and attr in SHUTIL_ANY and any(self.rooted(a) for a in node.args):
                self.hit(node, f"shutil.{attr}")
            elif base_name == "shutil" and attr in SHUTIL_DEST:
                dst = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "dst"), None)
                if self.rooted(dst):
                    self.hit(node, f"shutil.{attr} into the repository")
            elif attr == "open" and self.rooted(base) and _is_writing_mode(node, 0):
                self.hit(node, ".open for writing")
            elif attr in WRITING_METHODS and self.rooted(base):
                self.hit(node, f".{attr}")
            elif attr in ("rename", "replace") and any(self.rooted(a) for a in node.args):
                self.hit(node, f".{attr} into the repository")
        elif isinstance(fn, ast.Name) and fn.id == "open" and node.args and self.rooted(node.args[0]) \
                and _is_writing_mode(node, 1):
            self.hit(node, "open() for writing")

    # ── order-preserving binding ────────────────────────────────────────
    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        r = self.rooted(node.value)
        for t in node.targets:
            self.bind(t, r)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self.visit(node.value)
            self.bind(node.target, self.rooted(node.value))

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        self.bind(node.target, self.rooted(node.value))

    def visit_For(self, node: ast.For) -> None:
        self.visit(node.iter)
        self.bind(node.target, self.rooted(node.iter))
        for s in node.body + node.orelse:
            self.visit(s)

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars is not None:
                self.bind(item.optional_vars, False)
        for s in node.body:
            self.visit(s)

    def _function(self, node) -> None:
        inner = _Scan(set(self.env), f"{self.where}.{node.name}" if self.where != "<module>" else node.name, self.found)
        inner._cleared = self._cleared
        for a in node.args.args + node.args.kwonlyargs + node.args.posonlyargs:
            inner.bind(ast.Name(id=a.arg), False)      # a parameter is whatever the caller passes, not the repo root
        for s in node.body:
            inner.visit(s)

    visit_FunctionDef = visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        inner = _Scan(self.env, f"{self.where}.{node.name}" if self.where != "<module>" else node.name, self.found)
        for s in node.body:
            inner.visit(s)


def repo_writes(tree: ast.Module) -> list[tuple[int, str, str]]:
    """``(line, enclosing function, what)`` for every write under a repo-rooted path in *tree*."""
    found: list[tuple[int, str, str]] = []
    scan = _Scan(set(), "<module>", found)
    for stmt in tree.body:
        scan.visit(stmt)
    return sorted(found)
