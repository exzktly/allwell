"""A requested stop travels as ``CancelledText``: through each worker's queued ``failed`` signal, through
``jobFinished`` to the job queue, and from every place that words one."""

from __future__ import annotations

import ast
import re
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from datasets.concatenate import worker as concat_worker
from datasets.concatenate.concatenate_compute import ConcatError
from datasets.core import packed_convert
from datasets.core.cancellation import CancelledText, is_cancelled
from datasets.core.tool_controller import DatasetToolController
from datasets.import_loose import worker as loose_worker
from datasets.job_queue.controller import QueueBridge
from datasets.merge_plates import worker as merge_worker
from datasets.subset import worker as subset_worker
from tests._repo_scan import REPO_ROOT, parse_source

STOP = CancelledText("Cancelled — stopped.")


def _raise(exc):
    raise exc


def _delivered(qapp, worker) -> list:
    got: list = []
    worker.failed.connect(got.append, Qt.QueuedConnection)
    worker.start()
    assert worker.wait(10_000)
    qapp.processEvents()
    return got


def _plan():
    return SimpleNamespace(in_place=False, wells_ds1=[], wells_ds2=[], wells_both=[], wells_ds1_only=[],
                           wells_ds2_only=[], wells_kept=[], dest=SimpleNamespace(root="d"))


@pytest.mark.parametrize("module, error, planner, executor, args", [
    (concat_worker, ConcatError, "build_merge_plan", "execute_plan", ("a", "b", "d")),
    (subset_worker, subset_worker.SubsetError, "build_subset_plan", "execute_plan", ("a", "d", None)),
    (merge_worker, merge_worker.MergePlatesError, "build_plate_merge_plan", "execute_plan", ("a", "b", "d", {})),
])
@pytest.mark.parametrize("phase", ["planning", "running"])
def test_a_stop_survives_the_queue_from_a_copying_worker(qapp, monkeypatch, module, error, planner, executor,
                                                         args, phase):
    if module is concat_worker:
        monkeypatch.setattr(module, "recover_dataset", lambda *a: None)
    stop = lambda *a, **k: _raise(error(STOP))
    monkeypatch.setattr(module, planner, stop if phase == "planning" else lambda *a, **k: _plan())
    monkeypatch.setattr(module, executor, stop)
    cls = next(v for k, v in vars(module).items() if k.endswith("Worker") and not k.startswith("Undo")
               and getattr(v, "__module__", "") == module.__name__)

    got = _delivered(qapp, cls(*args))

    assert got == [STOP] and is_cancelled(got[0])


@pytest.mark.parametrize("in_place", [False, True])
def test_a_stop_survives_the_queue_from_the_loose_import(qapp, monkeypatch, in_place):
    preview = SimpleNamespace(matched=True, problem=lambda: "", wells=[], files=[], schema_fields=[],
                              twice_note=lambda done: "")
    monkeypatch.setattr(loose_worker, "scan_folder", lambda *a, **k: preview)
    monkeypatch.setattr(loose_worker, "unreadable_images", lambda *a, **k: [])
    monkeypatch.setattr(loose_worker, "unreadable_sentence", lambda *a, **k: "")
    worker = loose_worker.ImportLooseWorker("s", "d", filename_schema="well", filename_sep="_", in_place=in_place)

    def zipper_killed(*a, **k):
        worker.requestInterruption()
        raise RuntimeError("zipper exited 1")

    monkeypatch.setattr(loose_worker, "convert_in_place", zipper_killed)
    monkeypatch.setattr(loose_worker, "convert_to_new_destination", lambda *a, **k: _raise(ValueError(STOP)))

    got = _delivered(qapp, worker)

    assert len(got) == 1 and is_cancelled(got[0]), got


def test_a_stop_survives_the_queue_from_a_packed_conversion(qapp):
    class Stopped(Exception):
        pass

    spec = SimpleNamespace(noun="x", label="x", read_source=lambda *a, **k: None, read_kwargs={},
                           plan=lambda *a: None, plan_refusals=(), refusals=(), cancelled=Stopped,
                           reports_status=False, convert=lambda *a, **k: _raise(Stopped()))
    worker_cls = next(v for v in vars(packed_convert).values()
                      if isinstance(v, type) and v.__module__ == packed_convert.__name__ and hasattr(v, "failed"))

    got = _delivered(qapp, worker_cls(spec, "s", "d", None))

    assert got == [packed_convert.CANCELLED_MESSAGE] and is_cancelled(got[0])


def test_the_queue_reads_a_stop_from_job_finished_by_its_type(qapp):
    got: list = []
    host = DatasetToolController()
    host.jobFinished.connect(lambda ok, message, root: got.append(message), Qt.QueuedConnection)

    host.jobFinished.emit(False, STOP, "")
    host.jobFinished.emit(False, str(STOP), "")
    qapp.processEvents()

    queue = SimpleNamespace(_runners={})
    assert [QueueBridge._was_cancelled(queue, "subset", message) for message in got] == [True, False]


def test_a_stop_is_recognised_from_the_exception_and_never_from_its_words():
    assert is_cancelled(ValueError(STOP))
    assert not is_cancelled(ValueError(str(STOP)))
    assert not is_cancelled(ValueError())
    assert not is_cancelled(str(STOP))


#: The words that say a run ended early by someone's choice. "Interrupted" counts only where it opens the text: "an
#: interrupted run" describes an earlier one.
_STOP_WORDS = re.compile(r"\b(cancell?ed|stopped|aborted|stop requested)\b|^\W*interrupted\b", re.IGNORECASE)

#: Texts that are also the key of a state (``outcome == "cancelled"``). One is a message where it is raised or emitted.
_STATE_KEYS = ("cancelled", "canceled", "interrupted")

#: Calls whose arguments carry a stop as a type: the message type itself, and the agent's ``Stopped`` exception.
_TYPED_CALLS = ("CancelledText", "Stopped")

#: Words that name a stop without reporting one as a message, each by file and the start of the text.
_NOT_A_STOP_MESSAGE = {
    ("datasets/concatenate/agent_in_place.py", "Every image dataset 1 holds now"): "a plan's description",
    ("datasets/concatenate/in_place.py", "it was cancelled"): "the undo failed, so the run is a failure",
    ("datasets/concatenate/in_place.py", "Adding in place stopped because"): "the undo failed, so the run is a failure",
    ("datasets/import_loose/import_loose_compute.py", "Zip Loose Folder was stopped while"): "what a folder holds, read later",
    ("datasets/import_loose/resume.py", "Zip Loose Folder was stopped while"): "a refusal about an earlier run",
    ("datasets/import_loose/view.py", "This will finish the zipping that was stopped"): "a confirmation's wording",
    ("datasets/import_loose/zipper.py", "stopping the zipper after"): "a log label for a swallowed error",
    ("datasets/job_queue/controls.py", "Remove every finished job"): "a button's tooltip",
    ("datasets/job_queue/row.py", "Cancelled"): "the word a job row puts before a stored message",
    ("datasets/subset/agent_in_place.py", "If the work is stopped"): "a plan's description",
    ("datasets/watch_folder/worker.py", "Watching stopped on an error"): "a failure",
}


def _bare_stop_messages(tree: ast.Module) -> list[ast.Constant]:
    """The string constants in *tree* that word a stop outside a typed call. Docstrings are not messages, and neither
    is a state key (:data:`_STATE_KEYS`) that is neither raised, nor emitted, nor handed to an exception."""
    skipped = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    skipped |= {id(n) for call in ast.walk(tree)
                if isinstance(call, ast.Call) and getattr(call.func, "id", "") in _TYPED_CALLS
                for n in ast.walk(call)}
    said = {id(n) for statement in ast.walk(tree) if isinstance(statement, ast.Raise) for n in ast.walk(statement)}
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        name = getattr(call.func, "attr", getattr(call.func, "id", ""))
        if name == "emit" or name.endswith(("Error", "Exception")):
            said |= {id(a) for a in call.args}
    return [n for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skipped
            and (n.value not in _STATE_KEYS or id(n) in said) and _STOP_WORDS.search(n.value)]


def _datasets_stop_messages():
    """``demo_data`` has an exception class of its own for this, so it is not asked."""
    for path in sorted((REPO_ROOT / "datasets").rglob("*.py")):
        if "demo_data" not in path.parts:
            relative = path.relative_to(REPO_ROOT).as_posix()
            yield from ((relative, n) for n in _bare_stop_messages(parse_source(path)))


def _is_listed(relative: str, text: str) -> bool:
    return any(relative == file and text.startswith(start) for file, start in _NOT_A_STOP_MESSAGE)


def test_every_datasets_message_that_words_a_stop_carries_the_type():
    bare = [f"{relative}:{n.lineno} {n.value!r}" for relative, n in _datasets_stop_messages()
            if not _is_listed(relative, n.value)]
    assert bare == []


def test_every_listed_exception_still_names_a_message():
    found = [(relative, n.value) for relative, n in _datasets_stop_messages()]
    stale = [(file, start) for file, start in _NOT_A_STOP_MESSAGE
             if not any(relative == file and text.startswith(start) for relative, text in found)]
    assert stale == []


@pytest.mark.parametrize("source, flagged", [
    ('raise E("Stopped.")', True),
    ('raise E("the run was ABORTED by the user")', True),
    ('say(f"cancelled after {n} wells")', True),
    ('raise E(CancelledText("Stopped."))', False),
    ('raise Stopped("It was stopped.")', False),
    ('state = "cancelled"', False),
    ('done = outcome == "interrupted"', False),
    ('raise E("Canceled by the user")', True),
    ('say("Interrupted.")', True),
    ('say(f"Stop requested after {n} wells")', True),
    ('raise E("cancelled")', True),
    ('self.failed.emit("cancelled")', True),
    ('job.fail(ValueError("interrupted"))', True),
    ('self.failed.emit("canceled")', True),
    ('say("This folder holds an interrupted run")', False),
    ('def f():\n    """Stopped early."""', False),
])
def test_the_stop_wording_check_bites(source, flagged):
    assert bool(_bare_stop_messages(ast.parse(source))) is flagged
