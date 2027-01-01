"""The remote side of every rsync transfer is escaped for the shell that reads it.

rsync hands a remote path to the remote shell, so a folder with a space splits in two and ``;`` or ``$(...)`` in its name
runs on the host: below rsync 3.2.4 for every such character, and from 3.2.4 still for a backtick, a newline and a glob
character. ``remote_transport.rsync_remote`` is the one place a ``host:path`` argument is made. These tests hold the
words it writes, at each version that takes a different option, and that every rsync argument list in ``services/`` gets
its remote side from it. No test here runs rsync: the test container has none.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

from services import remote_transport
from services.acquisition_transport import ZippedInput
from services.remote_config import RemoteHost
from services.remote_run_state import LocalInputMode
from tests._repo_scan import parse_source, python_sources, rel

OLD, BETWEEN, NEW, NONE = (2, 6, 9), (3, 2, 3), (3, 2, 4), (0, 0, 0)

#: ``remote path -> the text the remote shell is given``.
ESCAPED = {
    "/data/runs/r1/A01_out.zip": "/data/runs/r1/A01_out.zip",
    "~/.allwell-staging/errors/": "~/.allwell-staging/errors/",
    "~": "~",
    "~bo/plates_2/a@b%c+d=e:f,g": "~bo/plates_2/a@b%c+d=e:f,g",
    "/s/g~h": "/s/g\\~h",
    "a=~": "a=\\~",
    "x=~/y z": "x=\\~/y\\ z",
    ":colon": "./:colon",
    "/données/é": "/données/é",
    "/s/my plate": "/s/my\\ plate",
    "~/my plate/x": "~/my\\ plate/x",
    "/s/a;touch pwned": "/s/a\\;touch\\ pwned",
    "/s/$(touch stray)": "/s/\\$\\(touch\\ stray\\)",
    "/s/$HOME": "/s/\\$HOME",
    "/s/`id`": "/s/\\`id\\`",
    "/s/qu'o\"te": "/s/qu\\'o\\\"te",
    "/s/run[1]*?": "/s/run\\[1\\]\\*\\?",
    "/s/a\\b": "/s/a\\\\b",
    "/s/two\nlines": "/s/two'\n'lines",
    "/s/a&b|c<d>e#f!g{h}": "/s/a\\&b\\|c\\<d\\>e\\#f\\!g\\{h\\}",
    "/s/tab\there": "/s/tab\\\there",
    "~$(id)/x": "\\~\\$\\(id\\)/x",
    "~my plate": "\\~my\\ plate",
    "-runs/x": "./-runs/x",
}
HOMES = [p for p, text in ESCAPED.items() if p == text and p.startswith("~")]
PLAIN = [p for p, text in ESCAPED.items() if p == text and p not in HOMES]


def _at(monkeypatch, version):
    monkeypatch.setattr(remote_transport, "_rsync_version", lambda: version)


@pytest.mark.parametrize("version, flags", [(OLD, []), ((3, 0, 0), ["--no-s"]), (BETWEEN, ["--no-s"]),
                                            (NEW, ["--old-args"]), ((3, 4, 1), ["--old-args"]), (NONE, [])])
@pytest.mark.parametrize("path", sorted(set(ESCAPED) - set(PLAIN)))
def test_a_path_the_shell_would_act_on_is_escaped(monkeypatch, version, flags, path):
    _at(monkeypatch, version)
    assert remote_transport.rsync_remote("me@box", path) == [*flags, f"me@box:{ESCAPED[path]}"]


@pytest.mark.parametrize("version", [OLD, BETWEEN, NEW, NONE])
def test_a_plain_path_is_passed_as_it_is_with_no_option(monkeypatch, version):
    _at(monkeypatch, version)
    assert len(PLAIN) == 2
    for path in PLAIN:
        assert remote_transport.rsync_remote("box", path) == [f"box:{path}"]


@pytest.mark.parametrize("version, flags", [(OLD, []), (BETWEEN, ["--no-s"]), (NEW, ["--old-args"]), (NONE, [])])
def test_a_home_path_is_unchanged_and_takes_the_option(monkeypatch, version, flags):
    """``RSYNC_PROTECT_ARGS`` keeps the remote shell from expanding ``~``, the default staging folder included."""
    _at(monkeypatch, version)
    assert len(HOMES) == 3
    for path in HOMES:
        assert remote_transport.rsync_remote("box", path) == [*flags, f"box:{path}"]
    assert remote_transport.rsync_remote("box", "/o/x", "~/y") == [*flags, "box:/o/x", "box:~/y"]


def _answers(monkeypatch, *answers):
    """``rsync --version`` answering each of *answers* in turn: ``(exit, first line)`` or an exception to raise."""
    asked = []

    def run(argv, **kw):
        answer = answers[len(asked)]
        asked.append(argv)
        if isinstance(answer, BaseException):
            raise answer
        return subprocess.CompletedProcess(argv, answer[0], stdout=f"{answer[1]}\n", stderr="")

    monkeypatch.setattr(remote_transport, "run_bounded", run)
    return asked


NEWEST = (0, "rsync  version 3.2.4  protocol version 31")


@pytest.mark.parametrize("answer, flags, asks", [
    (subprocess.TimeoutExpired("rsync", 5), ["--old-args"], 2),
    (OSError("no rsync"), ["--old-args"], 2),
    ((1, "rsync  version 3.2.3  protocol version 31"), ["--old-args"], 2),
    ((0, "openrsync: protocol version 29"), [], 1),
    ((0, "rsync  version 3.2.3  protocol version 31"), ["--no-s"], 1),
    (NEWEST, ["--old-args"], 1),
], ids=["timeout", "missing", "non-zero", "openrsync", "3.2.3", "3.2.4"])
def test_what_is_sent_for_each_answer_to_version(monkeypatch, answer, flags, asks):
    """A failed probe is asked again at the next transfer; an answer is kept."""
    remote_transport._rsync_version.cache_clear()
    asked = _answers(monkeypatch, answer, NEWEST)
    try:
        assert remote_transport.rsync_remote("box", "/s/my plate") == [*flags, "box:/s/my\\ plate"]
        remote_transport.rsync_remote("box", "/s/my plate")
        assert len(asked) == asks
    finally:
        remote_transport._rsync_version.cache_clear()


def test_a_home_path_of_an_rsync_that_could_not_be_asked_takes_no_option(monkeypatch):
    remote_transport._rsync_version.cache_clear()
    _answers(monkeypatch, (1, ""), (1, ""), (1, ""))
    try:
        assert remote_transport.rsync_remote("box", "~/staging/") == ["box:~/staging/"]
        assert not remote_transport._rsync_supports_info_flag()
        assert not remote_transport._rsync_supports_append_verify()
    finally:
        remote_transport._rsync_version.cache_clear()


def test_several_paths_share_one_option_that_comes_first(monkeypatch):
    _at(monkeypatch, NEW)
    assert remote_transport.rsync_remote("box", "/o/A01.csv", "/o/my B02.csv") == [
        "--old-args", "box:/o/A01.csv", "box:/o/my\\ B02.csv"]


@pytest.mark.parametrize("alias, host", [
    ("box", "box"), ("me@box", "me@box"), ("::1", "[::1]"), ("me@fe80::1%eth0", "me@[fe80::1%eth0]"),
    ("[::1]", "[::1]"), ("me@box:22", "me@box:22"), ("ssh://[::1]:22", "ssh://[::1]:22")])
def test_an_ipv6_address_is_bracketed(monkeypatch, alias, host):
    _at(monkeypatch, NEW)
    assert remote_transport.rsync_remote(alias, "/o/x") == [f"{host}:/o/x"]


@pytest.mark.parametrize("line, version", [
    ("rsync  version 3.2.4  protocol version 31", (3, 2, 4)),
    ("rsync  version v3.2.7  protocol version 31", (3, 2, 7)),
    ("rsync  version 2.6.9  protocol version 29", (2, 6, 9)),
    ("rsync  version 3.1  protocol version 31", (3, 1, 0)),
    ("openrsync: protocol version 29", (0, 0, 0)),
])
def test_the_version_is_read_to_its_patch_level(monkeypatch, line, version):
    remote_transport._rsync_version.cache_clear()
    monkeypatch.setattr(remote_transport, "run_bounded",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout=f"{line}\n", stderr=""))
    try:
        assert remote_transport._rsync_version() == version
    finally:
        remote_transport._rsync_version.cache_clear()


def test_a_small_file_pull_names_an_escaped_path(monkeypatch, tmp_path):
    """The whole command line, through one of the callers."""
    _at(monkeypatch, NEW)
    sent = []
    monkeypatch.setattr(remote_transport, "resolve_rsync_binary", lambda: "rsync")
    monkeypatch.setattr(remote_transport, "_rsync_ssh_transport", lambda host: ["-e", "ssh"])
    monkeypatch.setattr(remote_transport, "_rsync_with_retry",
                        lambda cmd, **kw: sent.append(cmd) or subprocess.CompletedProcess(cmd, 1))
    host = RemoteHost(name="b", ssh_alias="box")
    remote_transport.pull_small_file(host, "~/my plate/$(id).json", tmp_path / "w.json")
    assert sent == [["rsync", "-e", "ssh", "-a", "--old-args", "box:~/my\\ plate/\\$\\(id\\).json",
                     str(tmp_path / ".w.json.tmp")]]


def test_a_listing_takes_an_ipv6_alias_off_whole(monkeypatch):
    from services import remote_listing

    seen = []
    monkeypatch.setattr(remote_listing, "run_bounded", lambda argv, **kw: seen.append(kw["input"]) or
                        subprocess.CompletedProcess(argv, 0, stdout=b"/o/A01.csv\n", stderr=b""))
    host = RemoteHost(name="b", ssh_alias="me@fe80::1")
    monkeypatch.setattr(RemoteHost, "ssh_argv", lambda self, **kw: ["ssh"])
    monkeypatch.setattr(remote_listing, "guard_script", lambda script: script)
    answer = remote_listing.list_remote_glob(host, "me@fe80::1:/o/*.csv")
    assert answer == ("me@fe80::1", ["/o/A01.csv"], None)
    assert seen == [remote_listing.glob_script("/o/*.csv", with_bytes=True).encode()]


# ── every rsync argument list gets its remote side from rsync_remote ──

#: A function that calls one of these is building an rsync command.
_PROGRAM = ("resolve_rsync_binary", "_rsync_binary", "_upload_rsync_cmd")
#: Calls whose answer is a word of this computer: the program, or a local path.
_LOCAL = ("resolve_rsync_binary", "_rsync_binary", "to_rsync_path", "_to_rsync_path")
#: ``*call(...)`` in an argument list: the remote side, or options.
_WORDS = ("rsync_remote", "_rsync_ssh_transport", "_rsync_progress_flags")
#: ``(module.function, name)`` of a list of local files spread into an argument list.
_LOCAL_LISTS = {("remote_code_sync.sync_pipeline_code", "files")}     # manifest paths under cwd
#: ``module.function`` that names the program without building a transfer.
_NOT_A_TRANSFER = {
    "remote_bootstrap._rsync_binary",                                   # the lookup itself
    "remote_config.resolve_ssh_for_rsync",                              # Path(...) of it, to find the ssh beside it
}
#: How many places name a remote path: each is one ``rsync_remote`` call.
_REMOTE_SITES = 13
#: What ``*flags, target = rsync_remote(...)`` gives a name: options and the remote side, both this function's.
_FROM_RSYNC_REMOTE = ast.Constant("-rsync_remote")


def _name(node) -> str:
    return getattr(node.func, "attr", getattr(node.func, "id", "")) if isinstance(node, ast.Call) else ""


def _is_local(node, given, place, seen=()) -> bool:
    """Whether *node*, a word (or ``*words``) of an rsync argument list, is known not to name a remote path."""
    if isinstance(node, ast.Constant):
        return str(node.value).startswith("-") or node.value == "/"
    if isinstance(node, ast.JoinedStr):
        return str(getattr(node.values[0], "value", "")).startswith("-")
    if isinstance(node, ast.Starred):
        value = node.value
        if _name(value) in _WORDS:
            return True
        if isinstance(value, (ast.GeneratorExp, ast.ListComp)):
            return _is_local(value.elt, given, place, seen)
        if isinstance(value, ast.Name) and (place, value.id) in _LOCAL_LISTS:
            return True
        return _is_local(value, given, place, seen)
    if isinstance(node, ast.ListComp):
        return _is_local(node.elt, given, place, seen)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_local(node.left, given, place, seen) and _is_local(node.right, given, place, seen)
    if isinstance(node, ast.Call):
        if _name(node) == "rstrip":
            return _is_local(node.func.value, given, place, seen)
        return _name(node) in _LOCAL
    if isinstance(node, ast.Name) and node.id not in seen:
        return bool(given.get(node.id)) and all(_is_local(v, given, place, (*seen, node.id)) for v in given[node.id])
    return False


def _own_nodes(function) -> list[ast.AST]:
    """The nodes of *function* that are not a nested function's."""
    found, todo = [], list(ast.iter_child_nodes(function))
    while todo:
        node = todo.pop()
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append(node)
            todo.extend(ast.iter_child_nodes(node))
    return found


def _words(value: ast.List, given, place, argvs=()) -> list[ast.AST]:
    """The words of *value* not known to be local. The word after ``-e`` is the ssh command, on this computer."""
    after_e = [b for a, b in zip(value.elts, value.elts[1:]) if isinstance(a, ast.Constant) and a.value == "-e"]
    return [w for w in value.elts if w not in after_e and not _is_local(w, given, place)
            and not (isinstance(w, ast.Starred) and getattr(w.value, "id", None) in argvs)]


def _rsync_findings(path) -> tuple[list[str], int]:
    """``(what is wrong in *path*, how many rsync_remote calls its argument lists hold)``."""
    findings, sites = [], 0
    tree = parse_source(path)
    for function in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        nodes = _own_nodes(function)
        place = f"{path.stem}.{function.name}"

        def say(node, why, place=place):
            findings.append(f"{rel(path)}:{node.lineno} {ast.unparse(node)} in {place}: {why}")

        for node in nodes:
            if isinstance(node, ast.List) and node.elts and getattr(node.elts[0], "value", None) == "rsync":
                say(node, "rsync by its bare name: use resolve_rsync_binary and rsync_remote")
        calls = [n for n in nodes if _name(n) in _PROGRAM]
        if not calls or place in _NOT_A_TRANSFER:
            continue
        given: dict[str, list] = {}
        unpacked: list[tuple[ast.Assign, list[str]]] = []
        for n in nodes:
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
                given.setdefault(n.targets[0].id, []).append(n.value)
            elif isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Tuple) and _name(n.value) == "rsync_remote":
                sites += 1
                unpacked.append((n, [ast.unparse(target) for target in n.targets[0].elts]))
                for target in n.targets[0].elts:
                    name = target.value if isinstance(target, ast.Starred) else target
                    given.setdefault(name.id, []).append(_FROM_RSYNC_REMOTE)
        lists = [n for n in nodes if isinstance(n, ast.List) and any(e in calls for e in n.elts)]
        for call in calls:
            if _name(call) != "_upload_rsync_cmd" and not any(call in found.elts for found in lists):
                say(call, "the program named outside an argument list, so its words are not read")
        argvs = {n.targets[0].id for n in nodes if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                 and (n.value in lists or n.value in calls)}
        lists += [n for n in nodes if isinstance(n, ast.List) and n not in lists and any(
            isinstance(e, ast.Starred) and getattr(e.value, "id", None) in argvs for e in n.elts)]
        lists += [n.right for n in nodes if isinstance(n, ast.BinOp) and isinstance(n.right, ast.List)
                  and getattr(n.left, "id", None) in argvs]
        for n in nodes:
            if isinstance(n, ast.AugAssign) and getattr(n.target, "id", None) in argvs:
                if isinstance(n.value, ast.List):
                    lists.append(n.value)
                elif _name(n.value) not in _WORDS:
                    say(n, "added to an argument list in a shape the check cannot read")
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.args
                    and n.func.attr in ("append", "extend", "insert") and getattr(n.func.value, "id", None) in argvs
                    and not _is_local(n.args[-1], given, place)):
                say(n, "a word the check does not know to be local")
        for assign, names in unpacked:
            if not any(set(names) <= {ast.unparse(word) for word in found.elts} for found in lists):
                say(assign, f"{' and '.join(names)} are not both words of one argument list: an option or the remote "
                            "side is dropped")
        for found in lists:
            for word in _words(found, given, place, argvs):
                say(word, "a word of an rsync command not known to be local: name a remote path with rsync_remote")
            sites += sum(isinstance(w, ast.Starred) and _name(w.value) == "rsync_remote" for w in found.elts)
    return findings, sites


def test_every_rsync_remote_path_goes_through_rsync_remote():
    findings, sites = [], 0
    for path in python_sources(roots=("services",), include_root_modules=False):
        found, here = _rsync_findings(path)
        findings += found
        sites += here
    assert not findings, "an rsync command whose remote side may not be escaped:\n" + "\n".join(findings)
    assert sites == _REMOTE_SITES, f"{sites} rsync_remote calls in argument lists, {_REMOTE_SITES} expected"


@pytest.mark.parametrize("words, dropped", [
    ("[*flags, source, target]", False),
    ("[source, target]", True),                 # the option the path needs is not sent
    ("[*flags, source]", True),                 # nor is the remote side
    ("[*flags, source]\n    cmd += [target]", True),
])
def test_both_halves_of_what_rsync_remote_gives_must_be_sent(monkeypatch, words, dropped):
    source = (f"def send(host, source):\n    source = to_rsync_path(source)\n"
              f"    *flags, target = rsync_remote(host, '/o/')\n    cmd = [resolve_rsync_binary(), '-a']\n"
              f"    cmd += {words}\n")
    tree = ast.parse(source)
    monkeypatch.setitem(_rsync_findings.__globals__, "parse_source", lambda _path: tree)
    monkeypatch.setitem(_rsync_findings.__globals__, "rel", lambda path: path.name)
    findings, sites = _rsync_findings(Path("sender.py"))
    assert sites == 1
    assert [f.split(": ", 1)[1] for f in findings] == ([
        "*flags and target are not both words of one argument list: an option or the remote side is dropped"]
        if dropped else [])


# ── the callers hand it the path they mean ──

@pytest.mark.parametrize("call", ["_rsync_optional", "_pull_sidecar_once"])
def test_a_source_given_as_alias_and_path_is_escaped_once_the_alias_is_off(monkeypatch, tmp_path, call):
    """Wrong implementations: escaping the whole ``alias:path``, or splitting it at an IPv6 address's own colons."""
    import threading
    from types import SimpleNamespace

    from services import remote_fetch

    _at(monkeypatch, NEW)
    sent = []
    monkeypatch.setattr(remote_fetch, "resolve_rsync_binary", lambda: "rsync")
    monkeypatch.setattr(remote_fetch, "_rsync_ssh_transport", lambda host: ["-e", "ssh"])
    monkeypatch.setattr(remote_fetch, "_rsync_with_retry",
                        lambda cmd, **kw: sent.append(cmd) or subprocess.CompletedProcess(cmd, 1))
    owner = SimpleNamespace(host=RemoteHost(name="b", ssh_alias="me@::1"), _cancelled=threading.Event(),
                            _stop=threading.Event(), _log=lambda _m: None)
    src, dest = "me@::1:/o/my plate/pipeline_info.json", tmp_path / "pipeline_info.json"
    if call == "_rsync_optional":
        remote_fetch.FetchedOutputVerifier._rsync_optional(owner, src, dest, log_fn=lambda _m: None)
    else:
        remote_fetch.Fetcher._pull_sidecar_once(owner, src, dest)
    (cmd,) = sent
    assert cmd[-3:-1] == ["--old-args", "me@[::1]:/o/my\\ plate/pipeline_info.json"]


def test_an_upload_names_its_folder_escaped(monkeypatch, tmp_path):
    from services import remote_upload

    _at(monkeypatch, NEW)
    sent = []
    monkeypatch.setattr(remote_upload, "_upload_rsync_cmd", lambda host: ["rsync", "-aH"])
    monkeypatch.setattr(remote_upload, "_stream_rsync_with_retry",
                        lambda cmd, **kw: sent.append(cmd) or (0, 0.0, 0, 1))
    wells = [tmp_path / "A01.zip", tmp_path / "B02.zip"]
    for well in wells:
        well.write_bytes(b"z")
    cache = remote_upload.DatasetCache(RemoteHost(name="b", ssh_alias="box"))
    cache.upload_subset(wells, "/s/my plate/run")
    from types import SimpleNamespace

    monkeypatch.setattr(remote_upload.DatasetCache, "cache_key", staticmethod(lambda zipped: "k"))
    monkeypatch.setattr(remote_upload.DatasetCache, "_ssh_run",
                        lambda self, argv, *, check: SimpleNamespace(returncode=0, stdout=""))
    monkeypatch.setattr(remote_upload.DatasetCache, "_ssh_script",
                        lambda self, script, *, check: SimpleNamespace(returncode=0, stdout="2\n", stderr=""))
    monkeypatch.setattr(remote_upload, "update_bandwidth", lambda *a: None)
    monkeypatch.setattr(remote_upload.DatasetCache, "remote_dataset_dir", lambda self, key: "/s/my plate/run")
    cache.ensure_uploaded(ZippedInput(tmp_path, LocalInputMode.ZIP, tuple(wells)))
    assert sent == [["rsync", "-aH", "--old-args", str(wells[0]), str(wells[1]), "box:/s/my\\ plate/run/"]] * 2


@pytest.mark.parametrize("prefix, name", [("measurements", "measurements_A01.csv"), ("a b;$(touch x)/d", "*_A01.csv"),
                                          ("run/measurements", "*_A01.csv"), ("my plate", "*_A01.csv")])
def test_a_csv_prefix_that_holds_a_folder_is_not_put_into_a_script(prefix, name):
    """``remote_delete.refusal`` looks only at the last part of a path, so ``a b;$(touch x)/d`` passed it."""
    from services.remote_csv import run_csv_name

    assert run_csv_name(prefix, "A01") == name


@pytest.mark.usefixtures("offline_transport")
def test_a_reanchored_well_is_pulled_by_its_real_csv_name(monkeypatch, tmp_path):
    """Wrong implementation: handing ``run_csv_name``'s ``*_A01.csv`` pattern to a pull, which names no file once the
    ``*`` is escaped, so the copy here keeps its numbers from before the re-anchoring."""
    import functools
    import json
    import threading
    from types import SimpleNamespace

    from services import remote_fetch
    from services.remote_fetch_nanowells import pull_nanowell_results

    _at(monkeypatch, NEW)
    sent = []
    monkeypatch.setattr(remote_fetch, "resolve_rsync_binary", lambda: "rsync")
    monkeypatch.setattr(remote_fetch, "_rsync_ssh_transport", lambda host: ["-e", "ssh"])
    monkeypatch.setattr(remote_fetch, "_rsync_with_retry",
                        lambda cmd, **kw: sent.append(cmd[-3:-1]) or subprocess.CompletedProcess(cmd, 0))
    nanowells = tmp_path / "nanowells"
    nanowells.mkdir()
    for well in ("A01", "B02"):
        (nanowells / f"{well}_grid.json").write_text(json.dumps(
            {"well": well, "timepoints": {"0h": {"status": "ok", "origin_method": "plate_rigid"}}}))
    run = SimpleNamespace(local_output_dir=tmp_path, remote_output_dir="/o/my run", nanowell=True,
                          nanowell_released=set(), csv_prefix="my plate", fetched_wells={"A01", "B02"})
    verifier = SimpleNamespace(_run=run, host=RemoteHost(name="b", ssh_alias="box"), _cancelled=threading.Event())
    verifier._rsync_optional = functools.partial(remote_fetch.FetchedOutputVerifier._rsync_optional, verifier)

    assert pull_nanowell_results(verifier, log=lambda _m: None) == []
    assert [words for words in sent if words[-1].endswith(".csv.gz")] == [
        ["--old-args", "box:/o/my\\ run/my\\ plate_A01.csv.gz"],
        ["--old-args", "box:/o/my\\ run/my\\ plate_B02.csv.gz"]]


def test_a_code_sync_names_the_folder_with_its_slash_and_puts_the_option_first(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from services import remote_code_sync

    _at(monkeypatch, NEW)
    sent = []
    monkeypatch.setattr(remote_code_sync, "resolve_rsync_binary", lambda: "rsync")
    monkeypatch.setattr(remote_code_sync, "_rsync_ssh_transport", lambda host: ["-e", "ssh"])
    monkeypatch.setattr(remote_code_sync, "_rsync_supports_info_flag", lambda: False)
    monkeypatch.setattr(remote_code_sync, "_rsync_with_retry",
                        lambda cmd, **kw: sent.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    for name in ("a.py", "b.py"):
        (tmp_path / name).write_text("x")
    host = RemoteHost(name="b", ssh_alias="box", remote_project_dir="~/my code")
    remote_code_sync.sync_pipeline_code(host, SimpleNamespace(_ssh_run=lambda *a, **k: None), tmp_path,
                                        ["a.py", "b.py"], versioned=False)
    assert sent == [["rsync", "-e", "ssh", "-aR", "--old-args", "a.py", "b.py", "box:~/my\\ code/"]]


@pytest.mark.usefixtures("offline_transport")
def test_the_errors_folder_is_pulled_by_its_alias_with_its_slash(monkeypatch, tmp_path):
    """Without the slash rsync copies the folder into itself, as ``errors/errors``."""
    from types import SimpleNamespace

    from services import remote_fetch
    from services.remote_run_state import LocalInputMode, _RemoteRun

    run = _RemoteRun(run_id="r1", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                     remote_pidfile="/r/pid", local_output_dir=tmp_path, local_input_mode=LocalInputMode.ZIP)
    cache = SimpleNamespace(_ssh_script=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    verifier = remote_fetch.FetchedOutputVerifier(RemoteHost(name="t", ssh_alias="cluster"), run, cache, None)
    pulled = []
    monkeypatch.setattr(verifier, "_rsync_optional", lambda src, dest, **kw: pulled.append((src, dest)) or False)
    monkeypatch.setattr(remote_fetch, "pull_nanowell_results", lambda *a, **k: ())
    verifier.verify(True, log=lambda _m: None)
    assert [p for p in pulled if "errors" in p[0]] == [("cluster:/r/out/errors/", tmp_path / "errors")]


def test_the_bandwidth_probe_names_its_host(monkeypatch):
    from services import remote_bootstrap

    sent = []
    monkeypatch.setattr(remote_bootstrap, "_rsync_binary", lambda: "rsync.exe")
    monkeypatch.setattr(remote_bootstrap, "_ssh_run", lambda *a, **k: None)
    monkeypatch.setattr("subprocess.run",
                        lambda cmd, *a, **k: sent.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    remote_bootstrap.measure_bandwidth("lobby")
    (cmd,) = [c for c in sent if c[0] == "rsync.exe"]
    assert cmd[-1] == "lobby:/tmp/allwell-bw-probe"


def test_the_plate_s_records_are_sent_with_the_option_before_the_sources(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from services import remote_config, remote_plate_grids

    _at(monkeypatch, NEW)
    sent = []
    monkeypatch.setattr(remote_config, "resolve_rsync_binary", lambda: "rsync")
    monkeypatch.setattr(remote_transport, "_rsync_ssh_transport", lambda host: ["-e", "ssh"])
    monkeypatch.setattr(remote_transport, "_rsync_with_retry",
                        lambda cmd, **kw: sent.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    record, folder = tmp_path / "B02_grid.json", tmp_path / "reference"
    monkeypatch.setattr(remote_plate_grids, "plate_grid_records", lambda *a: [record])
    monkeypatch.setattr(remote_plate_grids, "confluence_reference_to_send", lambda *a: folder)
    cache = SimpleNamespace(host=RemoteHost(name="b", ssh_alias="box"), _ssh_run=lambda *a, **k: None)
    run = SimpleNamespace(nanowell=True, local_output_dir=tmp_path, remote_output_dir="/o/my run")
    assert remote_plate_grids.seed_plate_grids(cache, run, ["A01"], lambda _m: None) == 1
    assert remote_plate_grids.seed_confluence_reference(cache, run, ["A01"], lambda _m: None)
    assert sent == [["rsync", "-e", "ssh", "-a", "--update", "--old-args", str(source), "box:/o/my\\ run/nanowells/"]
                    for source in (record, folder)]
