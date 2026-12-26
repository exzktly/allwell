"""``scripts/diff_mutants.py`` breaks each statement a branch adds and names the ones no test notices.

The fixture repository's branch adds statements its one test covers and statements it does not, so a tool that called
every mutant killed, or every mutant survived, answers wrongly.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import diff_mutants as dm  # noqa: E402

_BASE = "def old(x):\n    return x\n"
_BRANCH = '''def old(x):
    return x


def grade(score):
    """A docstring is no statement to break."""
    log = []
    if score > 5:
        log.append("high")
    print(score)
    return (score > 5, log)


def alone():
    return 1
'''
_TEST = ("import app\n\n\ndef test_grade():\n    assert app.grade(9) == (True, ['high'])\n"
         "    assert app.grade(1) == (False, [])\n")


def _git(root: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True, check=True).stdout


def _repo(tmp_path: Path, branch: str = _BRANCH, test: str = _TEST) -> Path:
    root = tmp_path / "repo"
    for rel in ("scripts/test.sh", "scripts/lane_needed.py", "scripts/run_estimate.py", "scripts/diff_mutants.py",
                "tests/_lanes.py", "tests/_lane_files.py", "tests/_results_log.py", "services/subprocess_kill.py",
                "util/__init__.py", "util/aw_safe.py", "util/bounded_run.py",
                "util/foreign_python.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    (root / ".gitignore").write_text("__pycache__/\n")
    (root / "services" / "__init__.py").write_text("")      # the real one imports the whole package
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\npythonpath = ['.']\ntestpaths = ['tests']\n")
    (root / "app.py").write_text(_BASE)
    (root / "tests" / "conftest.py").write_text("")
    (root / "tests" / "test_app.py").write_text(test)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "checkout", "-q", "-b", "work")
    (root / "app.py").write_text(branch)               # uncommitted: the tool reads the tree as it is
    return root


def _run(root: Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("ALLWELL_FULL_LANE", "ALLWELL_RESUME", "ALLWELL_SCOPE_BASE")}
    return subprocess.run([sys.executable, "scripts/diff_mutants.py", "--base", "main", *args], cwd=root, env=env,
                          capture_output=True, text=True, timeout=85)


def test_a_covered_statement_is_killed_and_an_uncovered_one_is_named(tmp_path):
    root = _repo(tmp_path)
    before = _git(root, "status", "--porcelain"), _git(root, "log", "--oneline", "--all")
    done = _run(root)
    assert done.stdout.splitlines() == [
        "6 mutants of 6 added statements, over 1 test files",
        "SURVIVED app.py:10 statement deleted (1 test files passed)",
        "SURVIVED app.py:15 return value replaced by None (no fast-lane test reaches it)",
        "4 killed, 2 survived, 0 undecided"], done.stdout + done.stderr
    assert done.returncode == 1
    assert (root / "app.py").read_text() == _BRANCH
    assert (_git(root, "status", "--porcelain"), _git(root, "log", "--oneline", "--all")) == before
    assert len(_git(root, "worktree", "list").splitlines()) == 1, "a worktree was left behind"


def test_a_run_whose_mutants_all_die_exits_0(tmp_path):
    done = _run(_repo(tmp_path, _BASE + "\n\ndef one():\n    return 1\n",
                      "import app\n\n\ndef test_one():\n    assert app.one() == 1\n"))
    assert (done.returncode, done.stdout.splitlines()[-1]) == (0, "1 killed, 0 survived, 0 undecided"), done.stdout


def test_the_cap_is_honoured_and_what_it_left_out_is_said(tmp_path):
    done = _run(_repo(tmp_path), "--max", "2")
    # An even spread of the six: the first and the fourth, not the first two.
    assert done.stdout.splitlines() == ["2 mutants of 6 added statements, over 1 test files",
                                        "SURVIVED app.py:10 statement deleted (1 test files passed)",
                                        "1 killed, 1 survived, 0 undecided; 4 more statements were not tried (--max 2)"]
    done = _run(_repo(tmp_path / "killed"), "--max", "1")
    assert (done.returncode, done.stdout.splitlines()[-1].split(";")[0]) == (3, "1 killed, 0 survived, 0 undecided")


def test_a_mutant_that_never_ends_is_undecided_not_killed(tmp_path):
    branch = _BASE + "\n\ndef down(n):\n    while n > 0:\n        n -= 1\n    return n\n"
    root = _repo(tmp_path, branch, "import app\n\n\ndef test_down():\n    assert app.down(3) == 0\n")
    done = _run(root, "--timeout", "12", "--jobs", "3")
    # Deleting the decrement loops for ever; negating the condition returns 3.
    assert done.stdout.splitlines()[1:] == ["UNDECIDED app.py:7 statement deleted (its tests ran past 12 s)",
                                            "2 killed, 0 survived, 1 undecided"], done.stdout + done.stderr
    assert done.returncode == 3


def test_a_stopped_run_ends_its_tests_and_leaves_no_worktree(tmp_path):
    branch = _BASE + "\n\ndef down(n):\n    while n > 0:\n        n -= 1\n    return n\n"
    ran = tmp_path / "ran"
    root = _repo(tmp_path, branch, "import os, pathlib\nimport app\n\n\ndef test_down():\n"
                 f"    pathlib.Path({str(ran)!r}).open('a').write(f'{{os.getpid()}}\\n')\n    assert app.down(3) == 0\n")
    proc = subprocess.Popen([sys.executable, "scripts/diff_mutants.py", "--base", "main", "--jobs", "1",
                             "--timeout", "600"], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    # The test runs unbroken, then with the loop's condition negated, then with its decrement gone: that one never ends.
    end = time.monotonic() + 60
    while time.monotonic() < end and (not ran.exists() or len(ran.read_text().splitlines()) < 3):
        time.sleep(0.1)
    endless = int(ran.read_text().splitlines()[2])
    os.kill(endless, 0)
    proc.terminate()
    out = proc.communicate(timeout=25)[0].decode()
    assert proc.returncode == 143, out
    assert len(_git(root, "worktree", "list").splitlines()) == 1, "a worktree was left behind"
    end = time.monotonic() + 10
    with pytest.raises(ProcessLookupError):               # the test run does not outlive the tool that started it
        while time.monotonic() < end:
            os.kill(endless, 0)
            time.sleep(0.1)


def test_a_run_stopped_during_its_unbroken_test_run_ends_that_run_too(tmp_path):
    """Stopped while the tests run with nothing broken (the baseline, run on the main thread, where the signal handler's
    ``SystemExit`` lands mid-sleep), the tool still ends that run before removing its worktree. Wrong implementation:
    stopping a run only when a later poll sees the stop flag, which a ``SystemExit`` raised in the poll never reaches, so
    the run went on writing into a deleted worktree (WEEKLY_REVIEW_DEC26_TRACKER.md H1)."""
    branch = _BASE + "\n\ndef one():\n    return 1\n"
    ran = tmp_path / "ran"
    root = _repo(tmp_path, branch, "import os, pathlib, time\nimport app\n\n\ndef test_slow():\n"
                 f"    pathlib.Path({str(ran)!r}).write_text(str(os.getpid()))\n    assert app.one() == 1\n"
                 "    time.sleep(600)\n")
    proc = subprocess.Popen([sys.executable, "scripts/diff_mutants.py", "--base", "main", "--jobs", "1"], cwd=root,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    end = time.monotonic() + 60
    while time.monotonic() < end and not (ran.exists() and ran.read_text()):
        time.sleep(0.1)
    sleeping = int(ran.read_text())
    os.kill(sleeping, 0)
    proc.terminate()
    out = proc.communicate(timeout=25)[0].decode()
    assert proc.returncode == 143, out
    assert len(_git(root, "worktree", "list").splitlines()) == 1, "a worktree was left behind"
    end = time.monotonic() + 10
    with pytest.raises(ProcessLookupError):               # the unbroken run does not outlive the tool either
        while time.monotonic() < end:
            os.kill(sleeping, 0)
            time.sleep(0.1)


def test_a_mutant_every_test_receives_is_undecided(tmp_path):
    root = _repo(tmp_path, _BASE + "\n\ndef one():\n    return 1\n")
    (root / "tests" / "conftest.py").write_text(
        "import app\nimport pytest\n\n\n@pytest.fixture(autouse=True)\ndef _one():\n    app.one()\n")
    done = _run(root)
    assert done.stdout.splitlines()[1:] == [
        "UNDECIDED app.py:6 return value replaced by None (it reaches every test in the lane)",
        "0 killed, 0 survived, 1 undecided"], done.stdout + done.stderr


def test_tests_that_fail_unbroken_measure_nothing(tmp_path):
    done = _run(_repo(tmp_path, test=_TEST + "    assert False\n"))
    assert done.returncode == 2 and "the tests fail with nothing broken" in done.stdout, done.stdout
    assert " survived, " not in done.stdout


def test_a_file_is_put_back_before_the_next_one_is_broken(tmp_path):
    root = _repo(tmp_path, _BASE + "\n\ndef one():\n    return 1\n",
                 "import app\nimport other\n\n\ndef test_both():\n    other.f()\n    assert app.one() == 1\n")
    (root / "other.py").write_text("def f():\n    return 2\n")
    # Nothing checks what other.f returns, so its mutant survives, unless app.py is still broken when it runs.
    done = _run(root, "--jobs", "1")
    assert done.stdout.splitlines()[1:] == ["SURVIVED other.py:2 return value replaced by None (1 test files passed)",
                                            "1 killed, 1 survived, 0 undecided"], done.stdout + done.stderr


def test_only_the_named_files_and_nothing_under_tests_are_broken(tmp_path):
    root = _repo(tmp_path)
    (root / "other.py").write_text("def f():\n    return 2\n")
    (root / "tests" / "helper.py").write_text("def g():\n    return 2\n")
    done = _run(root, "other.py")
    assert done.stdout.splitlines()[1:] == [
        "SURVIVED other.py:2 return value replaced by None (no fast-lane test reaches it)",
        "0 killed, 1 survived, 0 undecided"], done.stdout + done.stderr
    assert _run(root, "tests/helper.py").stdout == "no added statement to break\n"


_SHAPES = '''"""Module docstring."""
import os
def f(é, b):
    if (é
            and b):
        x = "é"; y = 1
        return
    elif b: raise ValueError(
        "two lines")
    try:
        with b:
            b.go()
    except OSError:
        return None
    finally:
        b.end()
    match b:
        case 1:
            return b
if __name__ == "__main__":
    f(1, 2)
'''


@pytest.mark.parametrize(("line", "expected"), [
    (1, []), (2, []), (3, []), (7, []), (10, []), (11, []), (14, []), (17, []), (21, []),
    (4, ["    if ((not (é and b))):\n"]),
    (5, ["    if ((not (é and b))):\n"]),
    (6, ['        pass; y = 1\n', '        x = "é"; pass\n']),
    (8, ["    elif (not (b)): raise ValueError(\n", "    elif b: pass\n"]),
    (9, ["    elif b: pass\n"]),
    (12, ["            pass\n"]), (16, ["        pass\n"]), (19, ["            return None\n"]),
])
def test_each_statement_is_broken_in_place(line, expected):
    got = []
    for mutant in dm.mutants_of("m.py", _SHAPES, {line}):
        compile(mutant.source, "m.py", "exec")
        old, new = _SHAPES.splitlines(keepends=True), mutant.source.splitlines(keepends=True)
        first = next(i for i, (a, b) in enumerate(zip(old, new)) if a != b)
        assert len(old) - len(new) == (1 if mutant.line in (4,) or "raise" not in new[first] and mutant.line == 8 else 0)
        got.append(new[first])
    assert got == expected
