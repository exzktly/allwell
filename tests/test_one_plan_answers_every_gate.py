"""One plan answers every gate, and it is never read for a tree it was not computed from.

``scripts/lane_plan.py`` computes every gate's answer with one import graph and stores it;
``scripts/lane_needed.py``'s command line reads it when asked again. A stale plan silently skips tests, so most of
this file changes one thing at a time and requires the stored plan to go unread.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = (r"^harness\.txt$",)
FILES = {
    "pkg/__init__.py": "",
    "pkg/core.py": "def used():\n    return 1\n\n\ndef unused():\n    return 2\n",
    "pkg/other.py": "def other():\n    return 3\n",
    "tests/test_a.py": "from pkg.core import used\n\n\ndef test_a():\n    used()\n",
    "tests/test_b.py": "from pkg.other import other\n\n\ndef test_b():\n    other()\n",
    "tests/test_quick.py": "from pkg.core import used\n\n\ndef test_quick():\n    used()\n",
    "harness.txt": "one\n",
    "notes.txt": "one\n",
    ".gitignore": "__pycache__/\n*.log\n",
}


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_under_plan", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(root: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True, check=True).stdout


def _write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


def _repo(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        _write(root, rel, text)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "checkout", "-q", "-b", "work")
    return root


@pytest.fixture(autouse=True)
def plans(tmp_path, monkeypatch) -> Path:
    """The plan directory of this test, which no other test or run shares."""
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    monkeypatch.delenv("ALLWELL_LANE_PLAN", raising=False)
    return temp / "allwell-lane-plans"


@pytest.fixture()
def lane(monkeypatch):
    """``lane_needed`` with one gated lane beside the fast one, for the scratch tree."""
    module = _load("lane_needed")
    monkeypatch.setattr(module, "GATES", {"g": ((("test_a.py", "test_b.py"),), HARNESS), "fast": ((), HARNESS)})
    return module


@pytest.fixture()
def plan(monkeypatch):
    return _load("lane_plan")


@pytest.fixture()
def repo(tmp_path) -> Path:
    return _repo(tmp_path / "repo", FILES)


def _trees(lane, monkeypatch) -> list:
    built = []

    class Spy(lane.Tree):
        def __init__(self, *args):
            built.append(args)
            super().__init__(*args)

    monkeypatch.setattr(lane, "Tree", Spy)
    return built


@pytest.mark.parametrize("rel, old, new, expected", [
    ("pkg/core.py", "return 1", "return 10", {"g": ["tests/test_a.py"], "fast": ["tests/test_quick.py"]}),
    ("notes.txt", "one", "two", {"g": [], "fast": []}),
    ("harness.txt", "one", "two", {"g": "whole", "fast": "whole"}),
], ids=["reaches-some", "reaches-none", "runs-whole"])
def test_the_plan_says_what_each_gate_says(lane, plan, repo, rel, old, new, expected):
    _write(repo, rel, FILES[rel].replace(old, new))
    built = plan.build("main", repo, lane)
    assert set(built["gates"]) == {"g", "fast"}
    for gate, want in expected.items():
        direct = lane.select(gate, "main", repo)
        entry = built["gates"][gate]
        assert plan.answer(lane, gate, "main", repo) == direct
        if want == "whole":
            assert entry["whole"] == direct[lane.ALL] and entry["files"] == [] and entry["why"] == {}
        else:
            assert entry == {"files": want, "whole": None, "why": direct} and sorted(direct) == want


def test_every_gate_is_answered_from_one_graph_and_a_second_question_builds_none(lane, plan, repo, monkeypatch):
    for rel in ("pkg/core.py", "pkg/other.py"):
        _write(repo, rel, FILES[rel].replace("return", "return 1 +"))
    built = _trees(lane, monkeypatch)
    paths, asked = [], lane.changed_paths
    monkeypatch.setattr(lane, "changed_paths", lambda *a: paths.append(a) or asked(*a))
    assert set(plan.answer(lane, "g", "main", repo)) == {"tests/test_a.py", "tests/test_b.py"}
    assert (len(built), len(paths)) == (1, 1)
    assert set(plan.answer(lane, "fast", "main", repo)) == {"tests/test_quick.py"}
    assert set(plan.answer(lane, "g", "main", repo)) == {"tests/test_a.py", "tests/test_b.py"}
    assert (len(built), len(paths)) == (1, 1)


def test_one_gate_does_not_take_another_gates_version_line_away(lane, plan, repo, monkeypatch):
    """The affected names of a file are computed once and each gate trims its own copy of them."""
    _write(repo, "version.py", '__version__ = "1"\nNAME = 1\n')
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a version file")
    _git(repo, "branch", "-qf", "main")
    _write(repo, "version.py", '__version__ = "2"\nNAME = 2\n')
    shared: dict = {}
    lane.select("g", "main", repo, shared=shared)
    assert shared[("names", "version.py")] == {"__version__", "NAME"}


def test_the_version_number_alone_reaches_no_test(lane, repo):
    _write(repo, "version.py", '__version__ = "1"\n')
    _write(repo, "tests/test_a.py", "from version import __version__\n\n\ndef test_a():\n    assert __version__\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "a test that reads the version")
    _git(repo, "branch", "-qf", "main")
    _write(repo, "version.py", '__version__ = "2"\n')
    assert lane.select("g", "main", repo) == {}


# ── the key ──────────────────────────────────────────────────────────────────


def _stored(lane, plan, repo) -> None:
    assert plan.plan_for("main", repo, lane)
    assert plan.load("main", repo) is not None


def _base_moves(repo, monkeypatch, plan) -> Path:
    _git(repo, "branch", "-qf", "main", _git(repo, "commit-tree", "main^{tree}", "-p", "main", "-m", "more").strip())
    return repo


def _head_moves(repo, monkeypatch, plan) -> Path:
    _git(repo, "commit", "-q", "--allow-empty", "-m", "the same tree at another commit")
    return repo


def _edited(repo, monkeypatch, plan) -> Path:
    _write(repo, "pkg/core.py", FILES["pkg/core.py"].replace("return 1", "return 10"))
    return repo


def _untracked(repo, monkeypatch, plan) -> Path:
    _write(repo, "pkg/new.py", "X = 1\n")
    return repo


def _another_python(repo, monkeypatch, plan) -> Path:
    monkeypatch.setattr(plan.platform, "python_version", lambda: "0.0.0")
    return repo


def _another_checkout(repo, monkeypatch, plan) -> Path:
    other = repo.parent / "copy"
    shutil.copytree(repo, other)
    return other


@pytest.mark.parametrize("change", [_base_moves, _head_moves, _edited, _untracked, _another_python,
                                    _another_checkout])
def test_a_plan_is_not_read_once_part_of_its_key_changes(lane, plan, repo, monkeypatch, change):
    _stored(lane, plan, repo)
    where = change(repo, monkeypatch, plan)
    assert plan.load("main", where) is None


@pytest.mark.parametrize("source", ["scripts/lane_needed.py", "scripts/lane_plan.py", "scripts/change_scope.py",
                                    "tests/_lanes.py"])
def test_a_plan_is_not_read_once_the_selector_changes(lane, plan, repo, monkeypatch, tmp_path, source):
    """The selector here lives outside the tree it analyses, so only the hash of its own sources can notice."""
    home = tmp_path / "selector"
    for name in ("scripts/lane_needed.py", "scripts/lane_plan.py", "scripts/change_scope.py", "tests/_lanes.py"):
        _write(home, name, "X = 1\n")
    monkeypatch.setattr(plan, "HOME", home)
    _stored(lane, plan, repo)
    _write(home, source, "X = 2\n")
    assert plan.load("main", repo) is None


def test_the_tree_is_hashed_without_touching_the_index(plan, repo):
    _write(repo, "pkg/new.py", "X = 1\n")
    _write(repo, "notes.txt", "two\n")
    status = _git(repo, "status", "--porcelain")            # first: status itself may rewrite the index
    index = (repo / ".git" / "index").read_bytes()
    assert plan.key_of("main", repo)["tree"] != _git(repo, "rev-parse", "HEAD^{tree}").strip()
    assert (repo / ".git" / "index").read_bytes() == index
    assert _git(repo, "status", "--porcelain") == status


def test_an_ignored_file_that_is_tracked_is_part_of_the_tree(plan, repo):
    _write(repo, "kept.log", "one\n")
    _git(repo, "add", "-f", "kept.log")
    before = plan.key_of("main", repo)["tree"]
    _write(repo, "kept.log", "other\n")
    assert plan.key_of("main", repo)["tree"] != before


def test_a_file_rewritten_in_the_instant_the_index_was_written_is_seen(plan, repo):
    """Same size, same modification time: git reads such a file again only because the index is no newer than it. A
    copy of the index stamped with the present would take the old content for the new."""
    _git(repo, "config", "core.trustctime", "false")
    stamp = 1_000_000_000 * 10**9
    os.utime(repo / "notes.txt", ns=(stamp, stamp))
    _git(repo, "add", "-A")
    os.utime(repo / ".git" / "index", ns=(stamp, stamp))
    before = plan.key_of("main", repo)["tree"]
    _write(repo, "notes.txt", "two\n")
    os.utime(repo / "notes.txt", ns=(stamp, stamp))
    os.utime(repo / ".git" / "index", ns=(stamp, stamp))
    assert plan.key_of("main", repo)["tree"] != before


def test_no_key_means_no_plan(lane, plan, repo, plans):
    assert plan.key_of("no-such-ref", repo) is None
    assert plan.load("no-such-ref", repo) is None
    assert plan.plan_for("no-such-ref", repo, lane) is None
    assert plan.answer(lane, "g", "no-such-ref", repo) is None
    assert not plans.exists()


# ── storing ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("damage", [
    lambda text: text[: len(text) // 2],
    lambda text: "",
    lambda text: "[1]",
    lambda text: json.dumps({**json.loads(text), "key": {}}),
    lambda text: json.dumps({**json.loads(text), "gates": []}),
    lambda text: json.dumps({**json.loads(text), "gates": {"g": {"files": [], "why": {}}}}),
    lambda text: json.dumps({**json.loads(text), "gates": {"g": {"files": [], "whole": None, "why": []}}}),
    lambda text: json.dumps({**json.loads(text), "gates": {"g": []}}),
    lambda text: "\udcff",
], ids=["truncated", "empty", "not-a-plan", "another-key", "no-gates", "no-verdict", "why-not-a-table",
        "gate-not-a-table", "not-utf-8"])
def test_a_damaged_plan_is_computed_again_and_replaced(lane, plan, repo, plans, damage):
    _write(repo, "pkg/core.py", FILES["pkg/core.py"].replace("return 1", "return 10"))
    _stored(lane, plan, repo)
    (stored,) = plans.iterdir()
    stored.write_bytes(damage(stored.read_text(encoding="utf-8")).encode("utf-8", "surrogateescape"))
    assert plan.load("main", repo) is None
    assert plan.answer(lane, "g", "main", repo) == {"tests/test_a.py": lane.select("g", "main", repo)["tests/test_a.py"]}
    assert plan.load("main", repo) is not None


def test_a_plan_is_renamed_into_place(lane, plan, repo, plans, monkeypatch, capsys):
    """A write that fails half way leaves the stored plan whole, so no reader sees half a file."""
    _stored(lane, plan, repo)
    good = plan.load("main", repo)

    def half(value, out):
        out.write('{"key"')
        raise OSError("disk full")

    monkeypatch.setattr(plan.json, "dump", half)
    plan.save(good)
    assert plan.load("main", repo) == good
    assert "not stored" in capsys.readouterr().err


def test_a_temp_directory_that_cannot_be_written_costs_only_the_stored_plan(lane, plan, repo, monkeypatch, tmp_path):
    (tmp_path / "file").write_text("", encoding="utf-8")
    monkeypatch.setenv("TMPDIR", str(tmp_path / "file"))
    _write(repo, "pkg/core.py", FILES["pkg/core.py"].replace("return 1", "return 10"))
    assert set(plan.answer(lane, "g", "main", repo)) == {"tests/test_a.py"}


def test_a_gate_that_cannot_be_decided_runs_whole_and_nothing_is_stored(lane, plan, repo, plans, monkeypatch):
    real = lane.select

    def breaks(gate, *args, **kwargs):
        if gate == "g":
            raise KeyError("boom")
        return real(gate, *args, **kwargs)

    monkeypatch.setattr(lane, "select", breaks)
    assert plan.answer(lane, "g", "main", repo) == {lane.ALL: "could not decide (KeyError: 'boom'), so the whole lane "
                                                              "runs"}
    assert plan.answer(lane, "fast", "main", repo) == {}
    assert not plans.exists()


def test_a_diff_git_could_not_make_is_not_stored(lane, plan, repo, plans, monkeypatch):
    monkeypatch.setattr(lane, "changed_paths", lambda *args: None)
    assert plan.answer(lane, "g", "main", repo) == {lane.ALL: "could not diff against main"}
    assert not plans.exists()


def test_a_file_edited_while_the_plan_is_computed_keeps_it_from_being_stored(lane, plan, repo, plans, monkeypatch):
    real = lane.select

    def edits(gate, *args, **kwargs):
        _write(repo, "notes.txt", "edited meanwhile\n")
        return real(gate, *args, **kwargs)

    monkeypatch.setattr(lane, "select", edits)
    assert plan.plan_for("main", repo, lane) is not None
    assert not plans.exists()


# ── through the command lines ────────────────────────────────────────────────


@pytest.fixture()
def scripted(tmp_path) -> Path:
    """A repository holding the selector itself, with one change that reaches a fast-lane test."""
    root = tmp_path / "scripted"
    for rel in ("scripts/lane_needed.py", "scripts/lane_plan.py", "scripts/change_scope.py", "tests/_lanes.py"):
        _write(root, rel, (ROOT / rel).read_text(encoding="utf-8"))
    _repo(root, {**FILES, ".gitignore": "__pycache__/\n"})
    _write(root, "pkg/core.py", FILES["pkg/core.py"].replace("return 1", "return 10"))
    return root


def _run(root: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=root, capture_output=True, text=True,
                          env={**os.environ, **env})


def _ask(root: Path, gate: str, *args: str, **env: str) -> subprocess.CompletedProcess:
    return _run(root, "scripts/lane_needed.py", gate, "--base", "main", *args, **env)


def _said(done: subprocess.CompletedProcess) -> tuple:
    return done.returncode, done.stdout, done.stderr


def _doctor(plans: Path, why: dict) -> None:
    """Make the stored plan say something no computation would, so that an answer shows where it came from."""
    (stored,) = plans.iterdir()
    data = json.loads(stored.read_text(encoding="utf-8"))
    data["gates"]["fast"] = {"files": list(why), "whole": None, "why": why}
    stored.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("args", [(), ("--files",)], ids=["report", "files"])
def test_the_command_says_the_same_with_and_without_a_plan(scripted, plans, args):
    for gate, status in (("fast", 0), ("remote", 3)):
        without = _ask(scripted, gate, *args, ALLWELL_LANE_PLAN="0")
        assert without.returncode == status, _said(without)
        assert _said(_ask(scripted, gate, *args)) == _said(without)      # computed and stored
        assert _said(_ask(scripted, gate, *args)) == _said(without)      # read
    assert len(list(plans.iterdir())) == 1


def test_the_command_reads_the_stored_plan_and_the_variable_stops_it(scripted, plans):
    assert _ask(scripted, "fast").returncode == 0
    _doctor(plans, {"tests/test_stored.py": "from the plan"})
    assert "tests/test_stored.py  [from the plan]" in _ask(scripted, "fast").stdout
    off = _ask(scripted, "fast", ALLWELL_LANE_PLAN="0")
    assert "from the plan" not in off.stdout and "tests/test_a.py" in off.stdout, _said(off)


def test_the_variable_stops_the_plan_being_written(scripted, plans):
    assert _ask(scripted, "fast", ALLWELL_LANE_PLAN="0").returncode == 0
    assert _run(scripted, "scripts/lane_plan.py", "--base", "main", ALLWELL_LANE_PLAN="0").returncode == 0
    assert not plans.exists()


def test_a_plan_that_fails_leaves_the_command_to_compute_the_gate(scripted, plans):
    _write(scripted, "scripts/lane_plan.py", "def enabled():\n    raise RuntimeError('broken')\n")
    want = _ask(scripted, "fast", ALLWELL_LANE_PLAN="0")
    assert want.returncode == 0 and "needed" in want.stdout, _said(want)
    assert "lane plan: not used (RuntimeError: broken)" in want.stderr
    (scripted / "scripts" / "lane_plan.py").unlink()
    gone = _ask(scripted, "fast")
    assert gone.returncode == 0 and "needed" in gone.stdout and gone.stderr == "", _said(gone)


def test_the_plan_command_prints_every_gate(scripted, plans):
    text = _run(scripted, "scripts/lane_plan.py", "--base", "main")
    assert text.returncode == 0, _said(text)
    lines = dict(line.split(": ", 1) for line in text.stdout.splitlines())
    assert set(lines) == {"fast", "gl", "nanowell-e2e", "nanowell-features", "public-data", "remote"}
    assert lines["remote"] == "not needed" and lines["fast"].endswith(" test files")
    printed = json.loads(_run(scripted, "scripts/lane_plan.py", "--base", "main", "--json").stdout)
    (stored,) = plans.iterdir()
    assert printed == json.loads(stored.read_text(encoding="utf-8"))
    _write(scripted, "tests/requirements-dev.txt", "pytest\n")
    whole = _run(scripted, "scripts/lane_plan.py", "--base", "main")
    assert "remote: whole — tests/requirements-dev.txt is part of the harness" in whole.stdout, _said(whole)


def test_the_plan_command_answers_without_a_key(scripted, plans):
    done = _run(scripted, "scripts/lane_plan.py", "--base", "no-such-ref")
    assert done.returncode == 0 and "fast: whole — could not diff against no-such-ref" in done.stdout, _said(done)
    assert not plans.exists()


def test_a_caller_that_passes_no_selector_gets_the_one_beside_the_plan(scripted):
    """``build(base)`` as another script calls it: nothing has put ``scripts/`` on ``sys.path`` for it."""
    code = ("import importlib.util as u\n"
            "spec = u.spec_from_file_location('by_path', 'scripts/lane_plan.py')\n"
            "plan = u.module_from_spec(spec); spec.loader.exec_module(plan)\n"
            "print(plan.build('main')['gates']['fast']['files'])\n")
    done = _run(scripted, "-c", code)
    assert done.returncode == 0 and "tests/test_a.py" in done.stdout, _said(done)
