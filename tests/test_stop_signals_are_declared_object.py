"""A Datasets signal that can carry a requested stop is declared ``Signal(object)``.

A stop travels as ``CancelledText`` (``datasets/core/cancellation.py``). A queued ``Signal(str)`` delivers a plain
``str``, so the type is lost and the stop reads as a failure. The rule, read off the syntax tree of ``datasets/``:

* every class attribute ``failed = Signal(...)`` is ``Signal(object)``, unless the class is listed in
  :data:`_NO_STOP_IN_FAILED` with the reason, and a listed class hands its ``failed`` no typed stop;
* every ``jobFinished = Signal(...)`` declares its second argument, the message, ``object``.
"""

from __future__ import annotations

import ast

import pytest

from tests._repo_scan import REPO_ROOT, parse_source

#: ``(file, class)`` whose ``failed`` stays a ``str``, with the reason.
_NO_STOP_IN_FAILED = {
    ("datasets/validate/worker.py", "ValidateWorker"): "it emits no stop",
    ("datasets/demo_data/worker.py", "SampleWorker"): "its stop is the state argument, not the message's type",
}

#: The names that make a message a typed stop.
_TYPED_STOP = {"CancelledText", "CANCELLED_MESSAGE", "failure_message"}


def _signal_types(node: ast.stmt, name: str) -> list[str] | None:
    """The type names of ``name = Signal(...)``, annotated or not, or ``None`` when *node* is not that."""
    targets = (node.targets if isinstance(node, ast.Assign)
               else [node.target] if isinstance(node, ast.AnnAssign) else [])
    if not (isinstance(getattr(node, "value", None), ast.Call)
            and getattr(node.value.func, "id", getattr(node.value.func, "attr", "")) == "Signal"
            and any(getattr(t, "id", "") == name for t in targets)):
        return None
    return [getattr(a, "id", "?") for a in node.value.args]


def _problems(relative: str, tree: ast.Module) -> list[str]:
    bad = []
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        listed = (relative, cls.name) in _NO_STOP_IN_FAILED
        for node in cls.body:
            failed = _signal_types(node, "failed")
            if failed is not None and not listed and failed != ["object"]:
                bad.append(f"{relative}:{node.lineno} {cls.name}.failed is Signal({', '.join(failed)})")
            finished = _signal_types(node, "jobFinished")
            if finished is not None and finished[1:2] != ["object"]:
                bad.append(f"{relative}:{node.lineno} {cls.name}.jobFinished is Signal({', '.join(finished)})")
        if listed and any(isinstance(n, ast.Name) and n.id in _TYPED_STOP for n in ast.walk(cls)):
            bad.append(f"{relative} {cls.name} is listed as emitting no typed stop and names one")
    return bad


def _datasets_modules():
    for path in sorted((REPO_ROOT / "datasets").rglob("*.py")):
        yield path.relative_to(REPO_ROOT).as_posix(), parse_source(path)


def test_every_datasets_signal_that_can_carry_a_stop_is_declared_object():
    assert [bad for relative, tree in _datasets_modules() for bad in _problems(relative, tree)] == []


def test_every_listed_worker_still_declares_a_failed_signal_that_is_not_object():
    declared = {(relative, cls.name): _signal_types(node, "failed")
                for relative, tree in _datasets_modules() for cls in ast.walk(tree) if isinstance(cls, ast.ClassDef)
                for node in cls.body if _signal_types(node, "failed") is not None}
    assert [key for key in _NO_STOP_IN_FAILED if declared.get(key, ["object"]) == ["object"]] == []


@pytest.mark.parametrize("relative, source, flagged", [
    ("datasets/x.py", "class W:\n    failed = Signal(str)", True),
    ("datasets/x.py", "class W:\n    failed = QtCore.Signal(str)", True),
    ("datasets/x.py", "class W:\n    failed = Signal(object)", False),
    ("datasets/x.py", "class W:\n    failed: Signal = Signal(str)", True),
    ("datasets/x.py", "class C:\n    jobFinished: Signal = Signal(bool, str, str)", True),
    ("datasets/x.py", "class W:\n    failed: Signal = Signal(object)", False),
    ("datasets/x.py", "class W:\n    failed: Signal", False),
    ("datasets/x.py", "class C:\n    jobFinished = Signal(bool, str, str)", True),
    ("datasets/x.py", "class C:\n    jobFinished = Signal(bool, object, str)", False),
    ("datasets/validate/worker.py", "class ValidateWorker:\n    failed = Signal(str)", False),
    ("datasets/validate/worker.py",
     "class ValidateWorker:\n    failed = Signal(str)\n    def run(self):\n        self.failed.emit(failure_message(e))", True),
])
def test_the_signal_check_bites(relative, source, flagged):
    assert bool(_problems(relative, ast.parse(source))) is flagged
