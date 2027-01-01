"""``scripts/test.sh`` stops, and runs nothing, when the test files it was meant to run are missing.

A list of files that came out empty once became a run of the guard files alone, reported for a while as a run of 93 test
files: to pytest, "no files" means "every file". So a list goes through ``--files-from``, which checks it, and an empty
argument is refused. These tests drive the real script; ``--collect-only`` keeps them from running anything.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
ONE = "tests/test_a_file_list_is_never_empty.py"


def _run(tmp_path: Path, *args: str, cwd: Path = REPO) -> subprocess.CompletedProcess:
    env = {**os.environ, "ALLWELL_TEST_GATE_HELD": "1", "ALLWELL_TEST_WORKERS": "0", "TMPDIR": str(tmp_path),
           "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(["bash", str(REPO / "scripts" / "test.sh"), *args], cwd=cwd, env=env, capture_output=True,
                          text=True, timeout=120)


def _files_in(run: subprocess.CompletedProcess) -> set[str]:
    assert run.returncode == 0, run.stdout + run.stderr
    return {f"tests/{name}" for name in re.findall(r"<Module (\S+)>", run.stdout)}


@pytest.mark.parametrize("text, said", [
    ("", "names no test file"),
    ("\n  \n", "names no test file"),
    (f"{ONE}\ntests/test_not_there.py\n", "names 'tests/test_not_there.py', which does not exist"),
    (None, "cannot read"),
])
def test_a_list_that_names_nothing_to_run_stops_the_run(tmp_path, text, said):
    listed = tmp_path / "files"
    if text is not None:
        listed.write_text(text)
    run = _run(tmp_path, "--files-from", str(listed), "--collect-only")
    assert run.returncode == 2 and said in run.stderr and "Nothing was run" in run.stderr, run.stderr
    assert run.stdout == ""


def test_an_empty_argument_stops_the_run_and_an_empty_marker_does_not(tmp_path):
    run = _run(tmp_path, "", "--collect-only")
    assert run.returncode == 2 and "an argument is empty" in run.stderr, run.stderr
    assert _files_in(_run(tmp_path, ONE, "--collect-only", "-m", "")) == {ONE}


def test_a_list_runs_the_files_it_names_and_is_found_from_where_it_was_given(tmp_path):
    (tmp_path / "files").write_text(f"{ONE}\r\n\ntests/test_atomic_write_retry.py")
    run = _run(tmp_path, "--files-from", "files", "--collect-only", cwd=tmp_path)
    assert _files_in(run) == {ONE, "tests/test_atomic_write_retry.py"}
    assert "running the 2 test file(s)" in run.stderr


def test_a_long_list_runs_the_files_it_names(tmp_path):
    names = sorted(f"tests/{p.name}" for p in (REPO / "tests").glob("test_a_*.py"))[:25]
    (tmp_path / "files").write_text("\n".join(names))
    asked = _files_in(_run(tmp_path, f"--files-from={tmp_path / 'files'}", "--collect-only", "-m", ""))
    assert len(names) == 25 and asked == set(names)
    # Handed to pytest as one lane file: named as arguments, tests/ is collected again for each of them.
    assert [f.read_text().split() for f in tmp_path.glob("allwell-lane-files.*")] == [names]


def test_a_list_and_a_lane_cannot_be_given_together(tmp_path):
    (tmp_path / "files").write_text(ONE)
    run = _run(tmp_path, "--remote", "--files-from", str(tmp_path / "files"))
    assert run.returncode == 2 and "--remote cannot be given with it" in run.stderr, run.stderr
