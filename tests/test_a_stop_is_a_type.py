"""A requested stop travels as ``CancelledText``: through each worker's queued ``failed`` signal, through
``jobFinished`` to the job queue, and from every place that words one."""

from __future__ import annotations

import ast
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


def test_every_datasets_message_that_words_a_stop_carries_the_type():
    """``demo_data`` has an exception class of its own for this, so it is not asked."""
    bare: list[str] = []
    for path in sorted((REPO_ROOT / "datasets").rglob("*.py")):
        if "demo_data" in path.parts:
            continue
        tree = parse_source(path)
        typed = {id(n) for call in ast.walk(tree)
                 if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "CancelledText"
                 for n in ast.walk(call)}
        bare += [f"{path.relative_to(REPO_ROOT)}:{n.lineno}" for n in ast.walk(tree)
                 if isinstance(n, ast.Constant) and isinstance(n.value, str)
                 and n.value.startswith(("Cancelled —", "Cancelled.")) and id(n) not in typed]
    assert bare == []
