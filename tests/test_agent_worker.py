"""The agent worker's loop, without building the app (``allwell_agent.py``).

What needs the real app is in ``tests/test_agent_worker_app.py``. The suspension here is the real one
(``review.persistence._io``), and what the stand-in app writes is a real file.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import allwell_agent as A
from agent import protocol as P
from review.core import headless_session
from review.core.dataset_state import DatasetState
from review.persistence import _io
from tests._agent_worker import AgentProcess
from tests._real_state import real
from tests._repo_scan import REPO_ROOT


class _App:
    """Loads a folder that holds a ``well.csv``; every load first saves the outgoing dataset, as the app's does."""

    def __init__(self) -> None:
        self.dataset = real(DatasetState)
        self.gating = SimpleNamespace(worker=None)
        self.gating_error = ""
        self.pending: list[Path] = []
        self.refused: list[Path] = []
        persistence = SimpleNamespace(writes_suspended=_io.writes_suspended, flush_all=self._flush)
        self._ctx = SimpleNamespace(state=SimpleNamespace(dataset=self.dataset), persistence=persistence,
                                    runtime=SimpleNamespace(cell_gating=self.gating),
                                    features=SimpleNamespace(query=self._query))

    def _flush(self) -> None:
        while self.pending:
            self._save(self.pending.pop())

    def _save(self, folder: Path) -> None:
        try:
            _io.atomic_write_text(folder / "state.json", "written")
        except _io.WritesSuspended:
            self.refused.append(folder)

    def _load_path(self, path: Path) -> None:
        if self.dataset.data_dir:
            self._save(self.dataset.data_dir)
        if (path / "raises").exists():
            raise ValueError("a torn table")
        if not (path / "well.csv").exists():
            return
        self.dataset.well_paths, self.dataset.data_dir = {"A01": path / "well.csv"}, path
        self.pending.append(path)
        self.gating.worker = SimpleNamespace(error=self.gating_error)

    def _query(self, service, ctx, params):
        return {"service": service, "path": self.dataset.data_dir.name}


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(headless_session, "settle", lambda ctx: None)
    monkeypatch.setattr(headless_session, "forget_view", lambda ctx: None)
    yield (built := _App())
    # A worker holds its suspension until its process ends; this process has other tests to run.
    with _io._suspend_lock:
        _io._suspended_roots.clear()
    assert built is not None


@pytest.fixture(autouse=True, scope="module")
def _the_environment_is_put_back():
    """The worker sets variables of its own process, which here is the process every later test runs in.

    Looked at once the file has ended, because what a test set through ``monkeypatch`` is put back only after the test.
    """
    before = dict(os.environ)
    yield
    changed = {name for name in before.keys() | os.environ.keys() if before.get(name) != os.environ.get(name)}
    assert not changed - {"PYTEST_CURRENT_TEST"}, "a test here changed the environment of the tests after it"


def _folder(tmp_path, name, *files):
    folder = tmp_path / name
    folder.mkdir()
    for file in files:
        (folder / file).write_text("x")
    return folder


def _ask(worker, method, methods=None, **params):
    line = json.dumps({"id": 4, "method": method, "params": params})
    reply = json.loads(A.answer(worker, methods or {**A.METHODS_HERE}, line))
    assert reply["id"] == 4
    return reply


# ── hello and the table ──────────────────────────────────────────────────────
def test_hello_names_only_what_this_build_answers_and_loads_no_qt(tmp_path):
    seen = subprocess.run(
        [sys.executable, "-c", "import io, sys, allwell_agent as A\n"
         "out = io.StringIO(); A.serve(io.StringIO(''), out, A.Worker())\n"
         "print(out.getvalue(), end=''); print('PySide6' in sys.modules, 'matplotlib' in sys.modules)"],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=60, check=True).stdout.splitlines()
    from review.features.registry import build_feature_registry
    services = set(build_feature_registry().service_keys())
    built = {m for m, how in A.METHODS_HERE.items() if callable(how) or how in services}
    assert set(json.loads(seen[0])["hello"]["methods"]) == built >= {"open_dataset", "describe_dataset", "shutdown"}
    assert seen[1] == "False False"


def test_a_service_this_build_lacks_is_left_out_and_refused_by_name(app, monkeypatch):
    monkeypatch.setitem(A.METHODS_HERE, "run_errors", "agent.no_such_service")
    methods = A.available_methods()
    assert "run_errors" not in methods and "describe_dataset" in methods
    error = _ask(A.Worker(lambda: app), "run_errors", methods, path="x")["error"]
    assert error["kind"] == "refused" and "Unknown method 'run_errors'" in error["message"]
    assert error["available"] == list(methods)


@pytest.mark.parametrize("build", ["thin", "plotting_only"])
def test_a_build_with_some_of_the_features_opens_no_dataset_and_says_what_is_needed(tmp_path, monkeypatch, build):
    """Such a build lacks the service that describes a dataset. The app is not even built to find that out."""
    monkeypatch.setenv("ALLWELL_PROFILE", build)
    error = _ask(A.Worker(lambda: pytest.fail("the app was built")), "open_dataset", path=str(tmp_path))["error"]
    assert error["kind"] == "refused" and error["message"] == (
        f'This build of All-Well ("{build}") cannot open a dataset for an agent: it has only some of the app\'s features. '
        "Install the full app. No dataset is open now.")


def test_every_method_in_the_table_is_one_the_protocol_has():
    assert set(A.METHODS_HERE) <= set(P.METHODS)


def test_the_methods_about_the_open_dataset_are_those_a_service_answers():
    """The MCP server reopens a lost dataset for these alone, and cannot read this table: it runs without the app."""
    assert {m for m, how in A.METHODS_HERE.items() if isinstance(how, str)} == P.ABOUT_THE_OPEN_DATASET


# ── open, and what stays shut ────────────────────────────────────────────────
def test_nothing_is_answered_before_a_dataset_is_open(app):
    error = _ask(A.Worker(lambda: app), "describe_dataset")["error"]
    assert error == {"kind": "refused", "message": "No dataset is open. Call open_dataset first."}


def test_the_open_dataset_is_never_written_across_requests_and_opens(app, tmp_path, monkeypatch):
    first, second = _folder(tmp_path, "first", "well.csv"), _folder(tmp_path, "second", "well.csv")
    worker = A.Worker(lambda: app)
    assert _ask(worker, "open_dataset", path=str(first))["result"] == {"service": "agent.describe", "path": "first"}
    app.pending.append(first)                       # a save a later request leaves queued
    assert _ask(worker, "describe_dataset")["ok"]
    assert app.refused == [first, first] and not app.pending
    # The next open saves the outgoing dataset, which must still be protected, and then lets it go. Resetting its view
    # queues one more save of it, which has to be met before the protection is given up.
    monkeypatch.setattr(headless_session, "forget_view", lambda ctx: app.pending.append(first))
    assert _ask(worker, "open_dataset", path=str(second))["result"]["path"] == "second"
    assert app.refused == [first, first, first, second, first]
    assert not (first / "state.json").exists() and not (second / "state.json").exists()
    assert _io.is_suspended(second / "state.json") and not _io.is_suspended(first / "state.json")


@pytest.mark.parametrize("bad, kind, says", [
    ((), "refused", "No wells could be loaded from"),
    (("raises",), "failed", "ValueError: a torn table. No dataset is open now."),
    (None, "refused", "is not a folder. No dataset is open now."),
])
def test_a_folder_that_does_not_open_leaves_none_open(app, tmp_path, bad, kind, says):
    good = _folder(tmp_path, "good", "well.csv")
    target = tmp_path / "missing" if bad is None else _folder(tmp_path, "bad", *bad)
    worker = A.Worker(lambda: app)
    assert _ask(worker, "open_dataset", path=str(good))["ok"]
    error = _ask(worker, "open_dataset", path=str(target))["error"]
    assert error["kind"] == kind and says in error["message"] and error["message"].endswith("No dataset is open now.")
    # The app still holds the good one, so an answer here would be about a dataset nobody asked for.
    assert _ask(worker, "describe_dataset")["error"]["message"] == A.NO_DATASET
    assert _io.is_suspended(good / "state.json"), "what the app still holds may yet be saved"


def test_gates_that_could_not_be_applied_fail_the_open(app, tmp_path):
    folder = _folder(tmp_path, "gated", "well.csv")
    worker = A.Worker(lambda: app)
    app.gating_error = "no column gfp"
    error = _ask(worker, "open_dataset", path=str(folder))["error"]
    assert error["kind"] == "failed" and "saved gates could not be applied: no column gfp" in error["message"]
    app.gating_error = ""
    assert _ask(worker, "open_dataset", path=str(folder))["ok"]


def test_a_half_done_addition_is_left_for_the_person_to_undo(app, tmp_path):
    from util.zip_append import RUN_JOURNAL_NAME

    root = tmp_path / "exp"
    (root / "out").mkdir(parents=True)
    (root / "in").mkdir()
    (root / "out" / "well.csv").write_text("x")
    (root / "in" / RUN_JOURNAL_NAME).write_text("{}")
    for path in (root, root / "out"):
        error = _ask(A.Worker(lambda: app), "open_dataset", path=str(path))["error"]
        assert error["kind"] == "refused" and "unfinished in-place addition" in error["message"]
    assert (root / "in" / RUN_JOURNAL_NAME).read_text() == "{}" and app.dataset.data_dir is None


# ── one reply per request, whatever happens ──────────────────────────────────
def test_a_crash_is_a_failed_reply_and_the_worker_goes_on(app, capfd):
    def crash(_worker, _params):
        raise KeyError("gfp")

    methods = {"describe_dataset": crash, "shutdown": A.Worker.shutdown}
    worker = A.Worker(lambda: app)
    assert _ask(worker, "describe_dataset", methods)["error"] == {"kind": "failed", "message": "KeyError: 'gfp'"}
    assert "Traceback" in capfd.readouterr().err
    unsayable = {"describe_dataset": lambda w, p: {"at": object()}}
    assert _ask(worker, "describe_dataset", unsayable)["error"]["message"].startswith("TypeError: object has no JSON")
    assert _ask(worker, "shutdown", methods)["ok"]


def test_the_loop_ends_at_shutdown_and_at_the_end_of_input(app):
    asked = ['{"id": 1, "method": "describe_dataset"}', "", "not json", '{"id": 2, "method": "shutdown"}',
             '{"id": 3, "method": "describe_dataset"}']
    out = io.StringIO()
    A.serve(io.StringIO("\n".join(asked) + "\n"), out, A.Worker(lambda: app))
    assert [json.loads(x).get("id") for x in out.getvalue().splitlines()] == [None, 1, -1, 2]
    out = io.StringIO()
    A.serve(io.StringIO(asked[0]), out, A.Worker(lambda: app))
    assert [json.loads(x).get("id") for x in out.getvalue().splitlines()] == [None, 1]


_NOISY = """
import os, subprocess, sys
import allwell_agent as A
def noisy(worker, params):
    print("from Python"); sys.stdout.flush()
    os.write(1, b"from C\\n")
    took = subprocess.run([sys.executable, "-c", "import sys; print('child read', repr(sys.stdin.read()))"]).returncode
    return {"answer": 42, "child": took}
A.METHODS_HERE["describe_dataset"] = noisy
sys.exit(A.main())
"""


def test_nothing_printed_reaches_a_reply_and_no_child_takes_a_request(tmp_path):
    with AgentProcess(tmp_path, _NOISY) as worker:
        # Both requests are sent at once, so the second is waiting on the input while the first one's child reads it.
        worker.proc.stdin.write('{"id": 1, "method": "describe_dataset"}\n{"id": 2, "method": "describe_dataset"}\n')
        worker.proc.stdin.flush()
        for n in (1, 2):
            assert worker._read() == {"id": n, "ok": True, "result": {"answer": 42, "child": 0}}
        assert worker.ask("shutdown")["ok"]
        assert worker.proc.wait(30) == 0
    log = worker.log.read_text()
    assert log.count("from Python") == log.count("from C") == log.count("child read ''") == 2


# ── the machine it runs on ───────────────────────────────────────────────────
def test_it_keeps_its_own_state_folder_with_the_persons_settings(tmp_path, monkeypatch):
    from core.open_datasets import records_dir
    from util.state_dir import gui_state_dir, on_the_desktop

    shared = tmp_path / "state"
    shared.mkdir()
    (shared / "settings.ini").write_text("[ui]\npalette=light\n")
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(shared))
    monkeypatch.setenv("ALLWELL_DESKTOP", "")
    monkeypatch.setenv("ALLWELL_OPEN_DATASETS_DIR", "")
    monkeypatch.setenv("ALLWELL_APP_STATE_DIR", "")
    # Set by the call below. Named here so that it is put back: every later test in this process would read it.
    monkeypatch.setenv("ALLWELL_REMOTES", "")
    A.use_own_state_folder()
    assert on_the_desktop(), "the pipeline's caches would go to the folder a remote host uses"
    assert gui_state_dir() == shared / "agent"
    assert records_dir() == shared / "open-datasets", "no window would be seen"
    assert (shared / "agent" / "settings.ini").read_text() == "[ui]\npalette=light\n"


_DIALOGS = """
import json, sys
import allwell_agent as A
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox
from widgets import menu_exec
q = QApplication([])
A.refuse_dialogs()
from PySide6 import QtWidgets
said = {}
def attempt(name, call):
    try: call(); said[name] = "WAITED"
    except A.DialogRefused as exc: said[name] = str(exc)
for module, cls, names in json.loads(sys.argv[1]):
    if cls is None: continue
    for n in names:
        attempt(f"{cls}.{n}", lambda: getattr(getattr(QtWidgets, cls), n)(None, "A title", "Some\\n  words"))
box = QMessageBox(QMessageBox.Icon.Question, "Import", "Replace the groups?")
attempt("box", box.exec)
plain = QDialog(); plain.setWindowTitle("Pick a name")
attempt("dialog", plain.exec)
attempt("menu", lambda: menu_exec.exec_menu(object(), None))
print(json.dumps(said))
"""


def test_no_call_that_waits_for_a_person_is_left_waiting():
    from tests.conftest import _MODAL_CALLS

    out = subprocess.run([sys.executable, "-c", _DIALOGS, json.dumps(_MODAL_CALLS)], cwd=REPO_ROOT, timeout=60,
                         capture_output=True, text=True, check=True).stdout
    said = json.loads(out)
    assert "WAITED" not in said.values(), said
    assert said["QMessageBox.warning"] == "A title: Some words"
    assert said["QFileDialog.getOpenFileName"] == "A title"
    assert (said["box"], said["dialog"]) == ("Import: Replace the groups?", "Pick a name")
    assert said["menu"] == "All-Well asked a question only a person can answer."


# ── finishing a load (review/core/headless_session.py) ───────────────────────
@pytest.mark.parametrize("owes", ["busy", "frames_busy", "running"])
def test_settle_waits_for_each_kind_of_work(qtbot, monkeypatch, owes):
    from review.core import background_read, idle_memory, progress_jobs

    left = [3]

    def owed(*_a):
        left[0] -= 1
        return left[0] >= 0

    for module, name in ((idle_memory, "busy"), (progress_jobs, "frames_busy"), (background_read, "running")):
        monkeypatch.setattr(module, name, owed if name == owes else lambda *_a: False)
    ctx = SimpleNamespace(runtime=SimpleNamespace(reads=SimpleNamespace(jobs={"plot": object()})))
    headless_session.settle(ctx)
    assert left[0] < 0
    left[0] = 10**9
    with pytest.raises(TimeoutError, match=r"still working on the dataset after 0\.05 s"):
        headless_session.settle(ctx, limit_s=0.05)


def test_settle_carries_out_deferred_deletions(qtbot, monkeypatch):
    from PySide6.QtCore import QObject

    from review.core import idle_memory, progress_jobs

    monkeypatch.setattr(idle_memory, "busy", lambda ctx: False)
    monkeypatch.setattr(progress_jobs, "frames_busy", lambda ctx: False)
    gone, doomed = [], QObject()
    doomed.destroyed.connect(lambda *_: gone.append(True))
    doomed.deleteLater()
    headless_session.settle(SimpleNamespace(runtime=SimpleNamespace(reads=SimpleNamespace(jobs=None))))
    assert gone == [True]
