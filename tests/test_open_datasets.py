"""Which dataset a running window has open (``core/open_datasets.py``), and who records it.

The windows here are processes of their own that hold a real ``WindowRecord``, except where what is asked is what a
window's own load writes. ``tests/test_agent_beside_a_window_app.py`` does it with the real window.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import subprocess
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from core import open_datasets as O
from core.open_datasets import WindowRecord, records_dir, windows_with
from review.core import load_controller
from review.core.dataset_state import DatasetState
from tests._repo_scan import REPO_ROOT, parse_source

_WINDOW = """
import sys
from core.open_datasets import WindowRecord
record = WindowRecord()
for line in sys.stdin:
    folders = line.split()
    record.holds(*folders) if folders else record.close()
    print("ok", flush=True)
"""


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))


@contextmanager
def _a_window():
    """``(its process, tell(folders))``: another process that says what it has open."""
    process = subprocess.Popen([sys.executable, "-c", _WINDOW], cwd=REPO_ROOT, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, text=True)

    def tell(*folders):
        process.stdin.write(" ".join(map(str, folders)) + "\n")
        process.stdin.flush()
        assert process.stdout.readline() == "ok\n"

    try:
        yield process, tell
    finally:
        process.kill()
        process.wait()
        process.stdin.close()
        process.stdout.close()


def _records() -> list[dict]:
    return [json.loads(p.read_text()) for p in records_dir().glob("*")]


def _folders(tmp_path, *names):
    made = [tmp_path / name for name in names]
    for folder in made:
        folder.mkdir(parents=True)
    return made


def test_two_windows_each_have_their_own_dataset(tmp_path):
    one, two, other = _folders(tmp_path, "one", "two", "one more")
    assert windows_with(one) == 0 and not records_dir().exists(), "asking makes nothing"
    with _a_window() as (_p, tell), _a_window() as (_q, tell_other):
        tell(one)
        tell_other(two)
        assert (windows_with(one), windows_with(two), windows_with(other)) == (1, 1, 0)
        assert windows_with(other, two) == 1
        tell_other(one)
        assert (windows_with(one), windows_with(two), windows_with(one, two)) == (2, 0, 2)
        # The first moves on and the second closes its dataset.
        tell(two)
        tell_other()
        assert (windows_with(one), windows_with(two)) == (0, 1) and len(_records()) == 1


def test_the_record_of_a_window_that_was_killed_counts_for_nothing_and_goes(tmp_path):
    plate, = _folders(tmp_path, "plate")
    with _a_window() as (process, tell):
        tell(plate)
        assert windows_with(plate) == 1
        process.kill()
        process.wait()
        assert windows_with(plate) == 0 and len(_records()) == 1
    # The same number given to another program that is running: this one.
    left, = records_dir().glob("*.json")
    left.write_text(json.dumps({**json.loads(left.read_text()), "pid": os.getpid()}))
    assert windows_with(plate) == 0
    # A home folder can serve several computers, and a process of another one cannot be looked for here.
    elsewhere = records_dir() / "7-elsewhere.json"
    elsewhere.write_text(json.dumps({"pid": 7, "started": "linux:1", "computer": "another", "folders": [str(plate)]}))
    assert windows_with(plate) == 0
    with _a_window() as (_p, tell):
        tell(plate)
        assert windows_with(plate) == 1 and not left.exists() and elsewhere.exists()


def test_the_dataset_is_known_by_what_it_is_and_not_by_its_name(tmp_path, monkeypatch):
    plate, other = _folders(tmp_path, "disk/plate/out", "disk/other/out")
    (tmp_path / "link").symlink_to(tmp_path / "disk")
    linked = tmp_path / "link" / "plate" / "out"
    mine = WindowRecord()
    mine.holds(linked)
    assert (windows_with(plate), windows_with(other)) == (1, 0)
    assert windows_with(plate / ".." / "out") == 1
    mine.holds(plate)
    assert (windows_with(linked), windows_with(tmp_path / "link" / "other" / "out")) == (1, 0)
    # Said from where the window was started, and read from somewhere else.
    monkeypatch.chdir(plate.parent)
    mine.holds("out")
    monkeypatch.chdir(tmp_path)
    assert windows_with(plate) == 1
    # A disk that is gone, or a folder not made yet, has only its name.
    mine.holds(tmp_path / "link" / "gone")
    assert (windows_with(tmp_path / "disk" / "gone"), windows_with(tmp_path / "gone"), windows_with(plate)) == (1, 0, 0)
    mine.close()


@pytest.mark.parametrize("why", ["folder", "start"])
def test_a_record_that_cannot_be_written_is_logged_and_nothing_else(tmp_path, monkeypatch, caplog, why):
    plate, = _folders(tmp_path, "plate")
    if why == "folder":
        monkeypatch.setenv(O.RECORDS_DIR_ENV, str(tmp_path / "file" / "records"))
        (tmp_path / "file").write_text("")
    else:
        monkeypatch.setattr(O, "process_started", lambda _pid: None)
    mine = WindowRecord()
    with caplog.at_level(logging.WARNING):
        mine.holds(plate)
    said, = caplog.records
    assert str(plate) in said.getMessage() and "cannot see" in said.getMessage() and said.levelno == logging.WARNING
    assert windows_with(plate) == 0
    mine.close()


def test_a_record_that_could_not_be_removed_goes_with_the_next(tmp_path, monkeypatch):
    """Windows refuses to remove a file somebody is reading."""
    one, two = _folders(tmp_path, "one", "two")
    mine = WindowRecord()
    mine.holds(one)
    with monkeypatch.context() as patch:
        patch.setattr(type(tmp_path), "unlink", lambda *_a, **_k: (_ for _ in ()).throw(PermissionError("in use")))
        mine.holds(two)
    assert (windows_with(one), windows_with(two)) == (1, 1)
    mine.close()
    assert _records() == []


def test_one_unreadable_record_hides_no_other(tmp_path, caplog):
    plate, = _folders(tmp_path, "plate")
    mine = WindowRecord()
    mine.holds(plate)
    (records_dir() / "0-first.json").write_text("{")
    with caplog.at_level(logging.WARNING):
        assert windows_with(plate) == 1
    assert "0-first.json" in caplog.text
    mine.close()


# ── what a window's load records ────────────────────────────────────────────

def _pane(record) -> SimpleNamespace:
    dataset = DatasetState()
    dataset.window_record = record
    return SimpleNamespace(state=SimpleNamespace(dataset=dataset), window=None)


def test_both_datasets_are_recorded_while_one_replaces_the_other(tmp_path):
    first, second, out, _in = _folders(tmp_path, "first", "second", "second/out", "second/in")
    ctx = _pane(WindowRecord())
    with load_controller._announce_opening(ctx, first):
        assert windows_with(first) == 1, "recorded before anything of it is read"
        ctx.state.dataset.data_dir = first
    # The folder that is opened is not always the one that is read and written.
    with load_controller._announce_opening(ctx, second):
        assert (windows_with(first), windows_with(out), windows_with(second)) == (1, 1, 0)
        with load_controller._announce_opening(ctx, out):
            pass
        assert windows_with(first) == 1, "a load inside a load ends nothing"
        ctx.state.dataset.data_dir = out
    assert (windows_with(first), windows_with(out)) == (0, 1)
    ctx.state.dataset.window_record.close()


def test_a_load_that_fails_leaves_the_record_at_what_is_still_open(tmp_path):
    first, second = _folders(tmp_path, "first", "second")
    ctx = _pane(WindowRecord())
    with load_controller._announce_opening(ctx, second):
        pass
    assert _records() == [], "nothing was opened"
    ctx.state.dataset.data_dir = first
    with pytest.raises(OSError), load_controller._announce_opening(ctx, second):
        raise OSError
    assert (windows_with(first), windows_with(second)) == (1, 0)
    ctx.state.dataset.window_record.close()


def test_the_worker_and_the_report_are_no_windows(tmp_path):
    plate, = _folders(tmp_path, "plate")
    with load_controller._announce_opening(_pane(None), plate):
        assert not records_dir().exists()
    makes = {path.relative_to(REPO_ROOT).as_posix() for folder in ("", "agent", "analyze", "core", "datasets", "review", "ui")
             for path in ((REPO_ROOT / folder).rglob("*.py") if folder else REPO_ROOT.glob("*.py"))
             for node in ast.walk(parse_source(path))
             if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "WindowRecord"}
    assert makes == {"allwell.py", "review/runtime_app.py"}
