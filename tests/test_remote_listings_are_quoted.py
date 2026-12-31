"""Every script and listing sent to a remote host is built with its paths quoted.

A path put into shell text as it stands breaks on a space and runs what follows a ``;`` or ``$(...)`` on the host. This
guard follows the text back from each call that sends it (``SENDERS``) and from the script builders handed on through
an argument (``BUILDERS``): through local names (every assignment, ``+=`` and ``.append``), string formatting of any
kind, and the return value of any function in ``services/`` the text comes from. Whatever is interpolated on the way
must be a constant, a number, a value from a quoting call (``QUOTING_CALLS``), or a row of ``UNQUOTED_ON_PURPOSE``
with its reason.

**What it does not see.** Text a function receives as a parameter and sends unchanged is taken as built by the caller,
so a *new* wrapper around a sender must be added to ``SENDERS``, or an unquoted path handed to that wrapper is missed.
The same goes for text built inside an argument of a builder's call, a builder reached only by being passed as an
argument (``BUILDERS`` names those there are), a sender called under another
name (``send = cache._ssh_script``), a call outside any function, and an argument list handed to rsync, which is not
shell text here. A function is looked up by its bare name, so two of one name are both checked.
"""

from __future__ import annotations

import ast
from collections import defaultdict

from tests._repo_scan import parse_source, python_sources, rel

#: The calls that send shell text to a host or put a path into it, and the position and keyword of that text.
SENDERS = {
    "_ssh_script": (0, "script"), "ssh_script": (0, "script"), "self._script": (0, "script"),
    "node._script": (0, "script"), "guard_script": (0, "script"), "pack_for_login_shell": (0, "command"),
    "write_launch_script": (2, "script"), "glob_script": (0, "path_glob"),
    "_rsync_glob": (0, "src_glob"), "_list_remote_glob": (0, "src_glob"), "list_remote_glob": (1, "src_glob"),
}

#: Script builders whose text reaches a sender through an argument list or another builder's parameter.
BUILDERS = (
    "_batch_driver_snippet", "_compose_reservation_cmd", "_handover_driver_body", "_handover_job_body",
    "_release_script", "_stale_reservations_script", "_write_command_script", "write_command",
)

QUOTING_CALLS = ("_remote_quote", "_remote_join", "_q", "scratch_word")
NUMBER_CALLS = ("int", "len", "max", "min", "hexdigest", "render_slurm_time")

#: Loop variables and parameters that are a well label (``A01``) wherever ``services/`` uses the name. One assigned in
#: the function is checked by what it is given instead.
LABELS = ("well",)

_NUMBER = "a number"
_CALLER = "the caller hands it over quoted"
_WHOLE = "a whole script, checked where it is built"
_CONSTANT = "every caller passes a constant of this repository"
_LAUNCHER = "a word of the host's own scheduler command, which is run there as the user wrote it"

#: ``(function, interpolated expression) -> why it needs no quoting``.
UNQUOTED_ON_PURPOSE: dict[tuple[str, str], str] = {
    ("find_leftovers", "i"): _NUMBER,
    ("remove_if_idle_script", "stale"): _NUMBER,
    ("cksum", "~crc"): _NUMBER,
    ("_target_script", "index"): _NUMBER,
    ("_max_wait_words", "queue_wait_s"): _NUMBER,
    ("_script", "job_hint"): "a job id, dropped just before unless it is all digits",
    ("cancel_pending", "job_id"): "a job id, refused just before unless it is all digits",
    ("takeover_script", "job_id"): "the job id Slurm printed; it is inside a grep pattern",
    ("wrap_srun_launch", "remote_pidfile_q"): _CALLER,
    ("wrap_srun_launch", "err_file_q"): _CALLER,
    ("wrap_srun_launch", "inner_quoted"): _CALLER,
    ("_queue_deadline", "granted_q"): _CALLER,
    ("glob_script", "path_glob"): "quoted by the caller but for its pattern; each call to it is checked here",
    ("list_remote_glob", "src_glob.split(':', 1)"): "the glob_script argument after the host; each call is checked here",
    ("guard_script", "script"): _WHOLE,
    ("_script", "script"): _WHOLE,
    ("submit_script", "script_text"): "a whole script, sent through a quoted here-document",
    ("_compose_driver_cmd", "driver_script"): _WHOLE,
    ("_handover_driver_body", "driver_script"): _WHOLE,
    ("ssh_control", "stdin.decode('utf-8')"): _WHOLE,
    ("ssh_control", "str(a)"): "a command line its caller joined with _remote_join",
    ("_ssh_run", "str(a)"): "the bootstrap's own commands, which hold no path a user typed",
    ("_write_command_script", "base64.b64encode(gzip.compress(body.encode('utf-8'), mtime=0)).decode('ascii')"):
        "base64 has no character the shell reads",
    ("ssh_control", "subprocess.CompletedProcess(cmd, SSH_TIMED_OUT, '', reason)"): "a result, not text that is sent",
    ("ssh_control", "subprocess.CompletedProcess(getattr(raw, 'args', cmd), raw.returncode, "
                    "_as_text(getattr(raw, 'stdout', '')), _as_text(getattr(raw, 'stderr', '')))"):
        "a result, not text that is sent",
    ("adopt_finished", "glob"): "a pattern of this module's constants with the well label in it",
    ("adopt_earlier_holds", "sorted({z.stem for batch in getattr(proc, '_batches', None) or [] for z in batch})"):
        "well labels: the stems of the batches' archives",
    ("command", "t.rsplit('/', 1)"): "remote_delete.refusal allows only a plain name there; the folder is quoted",
    ("run_csv_name", "csv_prefix"): "replaced by * just before unless remote_delete.refusal allows it as a plain name",
    ("_glob_of", "alias"): "the host before the colon, which list_remote_glob takes off",
    ("_guard_functions", "m"): _CONSTANT,
    ("_liveness_functions", "f"): _CONSTANT,
    ("squeue_listing", "jid_var"): _CONSTANT,
    ("squeue_listing", "fmt"): _CONSTANT,
    ("_only_my_job", "jid_var"): _CONSTANT,
    ("_only_my_job", "marker"): _CONSTANT,
    ("_heartbeat_stale_snippet", "message"): _CONSTANT,
    ("_heartbeat_stale_snippet", "on_stale"): "one command its caller builds, with the path quoted there",
    ("_conda_env_guard", "value.split()"): "the two environment names of this repository",
    ("_conda_env_guard", "selector"): "quoted as value_q in every command, which test_remote_scripts_quote_paths.py holds",
    ("_conda_env_guard", "re.sub('([\\\\\\\\\"$`])', '\\\\\\\\\\\\1', what)"): "escaped for the double quotes it is in",
    ("_bootstrap_ready_fix", "env"): "the environment this repository names",
    ("_track_resolve", "_TRACK_RESOLVE_TEMPLATE.replace('__TRACK_NEED__', TRACK_VOLUME if track == TRACK_VOLUME "
                       "else '\"\"')"): _CONSTANT,
    ("_split_launcher", "tokens[i]"): _LAUNCHER,
    ("_split_launcher", "tokens[i + 1]"): _LAUNCHER,
    ("_split_launcher", "e"): _LAUNCHER,
    ("_split_launcher", "tok.split('=', 1)[1]"): _LAUNCHER,
}


def _called(node: ast.AST) -> str:
    if not isinstance(node, ast.Call):
        return ""
    return getattr(node.func, "attr", getattr(node.func, "id", ""))


def _sender(node: ast.Call) -> tuple[int, str] | None:
    if isinstance(node.func, ast.Attribute) and node.func.attr == "_script":      # not the module functions of that name
        return SENDERS.get(ast.unparse(node.func))
    return SENDERS.get(_called(node))


def _values(function: ast.AST) -> dict[str, list[ast.expr]]:
    """Everything each local name of *function* is given: assignments, ``+=``, ``:=`` and what is appended to it."""
    values: dict[str, list[ast.expr]] = defaultdict(list)
    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    values[target.id].append(node.value)
                elif isinstance(target, ast.Tuple):
                    same = isinstance(node.value, ast.Tuple) and len(node.value.elts) == len(target.elts)
                    for i, name in enumerate(target.elts):
                        if isinstance(name, ast.Name):
                            values[name.id].append(node.value.elts[i] if same else node.value)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)):
            if isinstance(node.target, ast.Name) and node.value is not None:
                values[node.target.id].append(node.value)
        elif (_called(node) in ("append", "extend", "insert") and node.args and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)):
            values[node.func.value.id].append(node.args[-1])
    return values


class _Scan:
    def __init__(self, paths):
        self.functions = [(path, node) for path in paths for node in ast.walk(parse_source(path))
                          if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
        self.named = defaultdict(list)
        for path, function in self.functions:
            self.named[function.name].append((path, function))
        self.sent = 0
        self.builders: set[str] = set()
        self.exempted: set[tuple[str, str]] = set()
        self.unquoted: list[str] = []

    def run(self) -> _Scan:
        for path, function in self.functions:
            values = _values(function)
            for call in ast.walk(function):
                sender = _sender(call) if isinstance(call, ast.Call) else None
                if sender is None:
                    continue
                self.sent += 1
                index, keyword = sender
                text = (call.args[index] if len(call.args) > index
                        else next((k.value for k in call.keywords if k.arg == keyword), None))
                if text is not None:
                    self.follow(text, path, function, values)
        for name in BUILDERS:
            self.builder(name)
        return self

    def builder(self, name: str) -> None:
        if name in self.builders:
            return
        self.builders.add(name)
        for path, function in self.named[name]:
            values = _values(function)
            for node in ast.walk(function):
                if isinstance(node, ast.Return) and node.value is not None:
                    self.follow(node.value, path, function, values)

    def follow(self, node, path, function, values, seen=frozenset(), whole=True) -> None:
        """Check the text *node* is; *whole* while nothing has been built around it yet."""
        def each(nodes, whole=False):
            for n in nodes:
                self.follow(n, path, function, values, seen, whole)

        if isinstance(node, ast.Constant):
            return
        if isinstance(node, ast.JoinedStr):
            return each(part.value for part in node.values if isinstance(part, ast.FormattedValue))
        if isinstance(node, ast.BinOp):
            return each((node.left, node.right))
        if isinstance(node, ast.IfExp):
            return each((node.body, node.orelse), whole)
        if isinstance(node, ast.BoolOp):
            return each(node.values, whole)
        if isinstance(node, (ast.Tuple, ast.List)):
            return each(node.elts)
        if isinstance(node, (ast.GeneratorExp, ast.ListComp)):
            return each((node.elt,))
        if isinstance(node, ast.DictComp):
            return each((node.value,))
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in values:
            return each((node.value,))
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = getattr(node, "id", getattr(node, "attr", ""))
            if name.strip("_").isupper() or name == "ssh_alias":     # a module constant; the host before the ``:``
                return None
            if isinstance(node, ast.Name) and name in values:
                if name not in seen:
                    for value in values[name]:
                        self.follow(value, path, function, values, seen | {name}, whole)
                return None
            args = function.args
            if whole and name in {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}:
                return None                                          # handed on unchanged: the caller built it
            if name in LABELS and isinstance(node, ast.Name):
                return None
        if isinstance(node, ast.Call):
            called, on = _called(node), getattr(node.func, "value", None)
            if called in QUOTING_CALLS or called in NUMBER_CALLS or ast.unparse(node.func) in ("shlex.quote", "shlex.join"):
                return None
            if called == "join" and isinstance(node.args[0], ast.Call) and _called(node.args[0]) == "map":
                return each((ast.Call(func=node.args[0].args[0], args=[], keywords=[]),))
            if called in ("join", "format"):
                return each((*node.args, *(k.value for k in node.keywords)))
            if called == "rstrip" and isinstance(on, ast.Name):
                return each((on,), whole)
            if called in self.named:
                return self.builder(called)
        expression = ast.unparse(node)
        if (function.name, expression) in UNQUOTED_ON_PURPOSE:
            self.exempted.add((function.name, expression))
        else:
            self.unquoted.append(f"{rel(path)}:{node.lineno} {expression} in {function.name}()")
        return None


def _scan() -> _Scan:
    return _Scan(python_sources(roots=("services",), include_root_modules=False)).run()


def test_every_remote_script_quotes_its_paths():
    unquoted = _scan().unquoted
    assert not unquoted, ("put into remote shell text unquoted (quote it with _remote_quote, or add it to "
                          "UNQUOTED_ON_PURPOSE with the reason):\n" + "\n".join(dict.fromkeys(unquoted)))


def test_the_scan_still_reaches_the_scripts():
    scan = _scan()
    missing = [name for name in BUILDERS if not scan.named[name]]
    assert not missing, f"no longer in services/: {missing}"
    assert scan.sent >= 45 and len(scan.builders) >= 45, f"only {scan.sent} sends and {len(scan.builders)} builders"
    unused = set(UNQUOTED_ON_PURPOSE) - scan.exempted
    assert not unused, f"rows of UNQUOTED_ON_PURPOSE that exempt nothing: {sorted(unused)}"
