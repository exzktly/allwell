"""Every Datasets tool controller owns its worker through the shared base.

`stop`, `is_busy` and `shutdown` were six copies of the same eight lines,
differing only in which method asks the worker to stop and which label a
swallowed teardown error is logged under. They live on
`datasets.core.tool_controller.DatasetToolController` now, with those two
differences as a hook and a class attribute.

The hook is the load-bearing part, and this file is where its reason is
checked rather than only described: `import_loose`'s worker spends the run
blocked inside a subprocess's stdout read loop and never polls
`isInterruptionRequested()`, so Qt's cooperative flag is a no-op there and the
tracked child process would outlive the app. A base that hard-coded
`requestInterruption()` would have turned five correct implementations and one
deliberate exception into six wrong ones, silently — `shutdown` swallows the
failure it would then hit.

The three copy-into-a-destination tools share a second layer,
`DestinationToolController`, for the run-and-confirm-restart cluster. Its
`_destination_has_marker` is per tool on purpose: a folder holding *this*
tool's interrupted attempt is a resume, and the same folder holding another
tool's leftovers is not.

The queue request, the worker's four common signals, the ``jobFinished`` emit,
a queued start and the failed-run report are shared too, with the queue's name
for the tool as ``_queue_kind``; the last part of this file pins them.

Deliberately NOT shared, and asserted so below: `_on_finished` and
`_on_succeeded`, which differ between tools for real reasons.
"""

from __future__ import annotations

import importlib
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock


import pytest  # noqa: E402
from PySide6.QtCore import QObject, Signal  # noqa: E402

from datasets.core.tool_controller import (  # noqa: E402
    DatasetToolController, DestinationToolController, QueueingToolController,
)
from datasets.core.cancellation import CancelledText

#: Tools that copy a dataset into a destination the user names, with the marker
#: their own `apply.execute_plan` writes.
DESTINATION_TOOLS = {
    "subset": ".aw_subset_in_progress",
    "merge_plates": ".aw_merge_in_progress",
    "concatenate": ".aw_concat_in_progress",
}
NOT_SHARED = ("_on_finished", "_on_succeeded")


class _FakeWorker:
    """Records which stop method a controller reaches for."""

    def __init__(self):
        self.calls: list[str] = []

    def isRunning(self) -> bool:
        return True

    def requestInterruption(self) -> None:
        self.calls.append("requestInterruption")

    def request_stop(self) -> None:
        self.calls.append("request_stop")

    def wait(self, ms: int) -> None:
        self.calls.append(f"wait({ms})")


def _controllers() -> dict[str, type]:
    from datasets.tab import _FEATURES

    out = {}
    for feature in _FEATURES:
        if not feature.kind:
            continue
        module = importlib.import_module(f"datasets.{feature.kind}.controller")
        cls = next(obj for name, obj in vars(module).items()
                   if isinstance(obj, type) and name.endswith("Controller")
                   and obj.__module__ == module.__name__)
        out[feature.kind] = cls
    return out


ALL = sorted(_controllers())


def test_the_sweep_found_the_controllers():
    assert len(ALL) >= 6, f"only found {ALL}"


@pytest.mark.parametrize("kind", ALL)
def test_every_controller_uses_the_shared_base(kind):
    assert issubclass(_controllers()[kind], DatasetToolController)


@pytest.mark.parametrize("member", ["stop", "is_busy", "shutdown"])
def test_no_controller_re_hand_rolls_the_lifecycle(member):
    offenders = [k for k, cls in _controllers().items() if member in vars(cls)]
    assert not offenders, (
        f"{member} is re-defined on: {offenders}. Set `_shutdown_label`, or "
        "override `_request_worker_stop`, rather than restating the method."
    )


@pytest.mark.parametrize("kind", ALL)
def test_shutdown_reaches_the_stop_method_that_actually_works(qapp, kind):
    """Five tools stop on Qt's interruption flag; Import Loose cannot."""
    cls = _controllers()[kind]
    expected = "request_stop" if kind == "import_loose" else "requestInterruption"

    inst = cls.__new__(cls)          # lifecycle only; no page is built
    inst._worker = _FakeWorker()
    inst.stop()
    assert inst._worker.calls == [expected]
    assert inst.is_busy() is True

    inst._worker.calls.clear()
    inst.shutdown()
    assert inst._worker.calls == [expected, "wait(2000)"]


@pytest.mark.parametrize("kind", ALL)
def test_an_idle_controller_is_not_busy_and_shuts_down_quietly(qapp, kind):
    cls = _controllers()[kind]
    inst = cls.__new__(cls)
    inst._worker = None
    assert inst.is_busy() is False
    inst.stop()
    inst.shutdown()          # must not raise on a controller that never ran


@pytest.mark.parametrize("kind", sorted(DESTINATION_TOOLS))
def test_a_destination_tool_recognises_only_its_own_marker(qapp, kind):
    cls = _controllers()[kind]
    assert issubclass(cls, DestinationToolController)
    inst = cls.__new__(cls)
    marker = DESTINATION_TOOLS[kind]

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        assert inst._destination_is_restart(str(root)) is False
        (root / marker).write_text("")
        assert inst._destination_is_restart(str(root)) is True
        (root / marker).unlink()
        (root / ".aw_someone_elses_in_progress").write_text("")
        assert inst._destination_is_restart(str(root)) is False


@pytest.mark.parametrize("member", NOT_SHARED)
def test_the_per_tool_handlers_stay_per_tool(member):
    """A regression guard pointing the other way: these differ between tools
    for real reasons, so finding them on the base means someone merged
    distinct behaviours behind a flag."""
    assert member not in vars(DatasetToolController)
    assert member not in vars(QueueingToolController)
    assert member not in vars(DestinationToolController)


# ── the deadline the shutdown does not wait past ─────────────────────────────


class _StubbornWorker:
    """A worker that ignores the stop request, as a blocked one does.

    `wait(msec)` returning False is Qt's way of saying the thread is still
    running. Nothing read that return value, so a worker that outlived the
    deadline was abandoned without a word — and `AllWellApp.closeEvent` goes
    straight on to tear the widget tree down around it.
    """

    def __init__(self) -> None:
        self.stop_requested = False
        self.waited_ms: list[int] = []

    def isRunning(self) -> bool:
        return True

    def requestInterruption(self) -> None:
        self.stop_requested = True

    def wait(self, msec: int) -> bool:
        self.waited_ms.append(msec)
        return False


class _CompliantWorker(_StubbornWorker):
    def wait(self, msec: int) -> bool:
        self.waited_ms.append(msec)
        return True


def _controller_with(worker):
    ctrl = DatasetToolController.__new__(DatasetToolController)
    ctrl._worker = worker
    ctrl._shutdown_label = "probe tool"
    return ctrl


def test_a_worker_that_outlives_the_deadline_is_named_in_the_log(caplog):
    import logging

    worker = _StubbornWorker()
    ctrl = _controller_with(worker)

    with caplog.at_level(logging.WARNING, logger="review"):
        ctrl.shutdown()

    assert worker.stop_requested, "the worker was never asked to stop"
    assert worker.waited_ms == [2000], "the deadline changed"
    messages = [r.getMessage() for r in caplog.records]
    assert any("probe tool" in m for m in messages), (
        f"nothing named the tool whose worker was still running: {messages}"
    )


def test_a_worker_that_stops_in_time_says_nothing(caplog):
    """A warning on every quit would train the user to ignore this one."""
    import logging

    ctrl = _controller_with(_CompliantWorker())

    with caplog.at_level(logging.WARNING, logger="review"):
        ctrl.shutdown()

    assert [r.getMessage() for r in caplog.records] == []


# ── what the base does for every tool ────────────────────────────────────────

QUEUE_KINDS = {
    "concatenate": "concatenate", "subset": "subset", "merge_plates": "merge_plates",
    "import_loose": "import_loose", "validate": "validate", "watch_folder": "watch_folder",
    "czi_import": "czi_import", "nd2_import": "nd2_import", "ome_import": "ome_import",
}


@pytest.mark.parametrize("kind", sorted(QUEUE_KINDS))
def test_add_to_queue_names_its_own_kind_and_spec(qapp, kind):
    cls = _controllers()[kind]
    added = []
    inst = cls(on_add_to_queue=lambda *a: added.append(a))
    try:
        inst.collect_spec = lambda: {"of": kind}
        inst.page.queueRequested.emit()
        assert added == [(QUEUE_KINDS[kind], {"of": kind})]
    finally:
        inst.shutdown()
        inst.page.deleteLater()


class _Recorder:
    """A page or dashboard that records every call made on it."""

    def __init__(self):
        self.calls: list[tuple] = []

    def __getattr__(self, name):
        if name == "dashboard":
            self.dashboard = _Recorder()
            return self.dashboard
        return lambda *a: self.calls.append((name, *a))


@pytest.mark.parametrize("kind", ["subset", "merge_plates", "import_loose", "concatenate"])
@pytest.mark.parametrize("message, verdict", [(CancelledText("Cancelled by the user."), "set_cancelled"),
                                              ("Disk full.", "set_failed"),
                                              ("Cancelled by the user.", "set_failed")])
def test_a_failed_run_is_logged_and_shown_and_remembered(qapp, kind, message, verdict):
    cls = _controllers()[kind]
    inst = cls.__new__(cls)
    inst.page = _Recorder()
    inst._on_failed(message)
    blank = [("append_log", "")] if kind == "concatenate" else []
    assert inst.page.calls == [*blank, ("append_log", f"✗ {message}")]
    assert inst.page.dashboard.calls == [(verdict, message)]
    assert inst._last_result == (False, message, "")


@pytest.mark.parametrize("kind", ["merge_plates", "import_loose", "concatenate"])
def test_a_queued_job_is_shown_and_then_launched(qapp, kind):
    cls = _controllers()[kind]
    inst = cls.__new__(cls)
    seen = []
    inst.show_job = lambda spec: seen.append(("show", spec))
    inst._launch = lambda: seen.append(("launch",))
    inst.start_from_queue({"a": 1})
    assert seen == [("show", {"a": 1}), ("launch",)]


@pytest.mark.parametrize("kind", ["merge_plates", "concatenate"])
def test_pending_inputs_reach_the_page(qapp, kind):
    cls = _controllers()[kind]
    inst = cls.__new__(cls)
    inst.page = _Recorder()
    inst.set_pending_inputs({"x": "y"}, {"wells": []})
    assert inst.page.calls == [("set_pending_inputs", {"x": "y"})]


class _SignalWorker(QObject):
    logLine = Signal(str)
    succeeded = Signal(str, str)
    failed = Signal(object)
    finished = Signal()


def test_wiring_a_worker_connects_each_signal_to_its_own_handler(qapp):
    seen = []

    class Tool(DatasetToolController):
        def _on_succeeded(self, root, summary):
            seen.append(("succeeded", root, summary))

        def _on_failed(self, message):
            seen.append(("failed", message))

        def _on_finished(self):
            seen.append(("finished",))

    tool = Tool()
    tool.page = _Recorder()
    worker = _SignalWorker()
    tool._wire_worker(worker)
    worker.logLine.emit("line")
    worker.succeeded.emit("/d", "done")
    worker.failed.emit(CancelledText("no"))
    worker.finished.emit()
    assert tool.page.calls == [("append_log", "line")]
    assert seen == [("succeeded", "/d", "done"), ("failed", "no"), ("finished",)]
    assert type(seen[1][1]) is CancelledText


def test_a_slot_that_raises_on_job_finished_does_not_stop_the_caller(qapp):
    got = []

    class _Raising:
        def emit(self, *a):
            got.append(a)
            raise RuntimeError("slot")

    host = SimpleNamespace(jobFinished=_Raising(), _shutdown_label="probe")
    DatasetToolController._emit_job_finished(host, True, "m", "/d")
    assert got == [(True, "m", "/d")]


def test_a_tool_that_cannot_be_queued_offers_no_queueing():
    from datasets.demo_data.controller import DemoDataController

    assert issubclass(DemoDataController, DatasetToolController)
    for member in ("_queue_kind", "_on_queue_requested", "start_from_queue"):
        assert not hasattr(DemoDataController, member), member
    assert [k for k in ALL if not issubclass(_controllers()[k], QueueingToolController)] == []


class _Raising:
    def __init__(self):
        self.got = []

    def emit(self, *args):
        self.got.append(args)
        raise RuntimeError("slot")


def _subset_with_a_raising_slot(page):
    cls = _controllers()["subset"]
    inst = cls.__new__(cls)
    inst.page = page
    inst._worker = None
    inst.jobFinished = _Raising()
    inst.show_job = lambda spec: None
    return inst


@pytest.mark.parametrize("case", ["plane_refusal", "shortfall", "unreadable_record"])
def test_a_slot_that_raises_does_not_stop_a_subset_that_ran_nothing(qapp, monkeypatch, case):
    from datasets.subset import controller as module

    page = MagicMock()
    page.plane_refusal.return_value = "No planes here." if case == "plane_refusal" else ""
    page.interrupted_filter.return_value = None
    inst = _subset_with_a_raising_slot(page)
    if case == "unreadable_record":
        page.interrupted_edit.return_value = {"marker": 1}
        inst._launch()
        said = "This dataset holds an interrupted in-place edit whose record can't be read; nothing was run."
    else:
        monkeypatch.setattr(module, "missing_from_source", lambda **k: ["well B02", "FOV 3"])
        monkeypatch.setattr(module, "preview_wells", lambda path: [])
        inst.start_from_queue({"plane_indices": [1]} if case == "plane_refusal" else {})
        said = ("No planes here." if case == "plane_refusal" else
                "The source doesn't hold everything this job keeps — no well B02; FOV 3. Nothing was copied; "
                "edit the job to choose from what the source holds.")

    assert inst.jobFinished.got == [(False, said, "")]
