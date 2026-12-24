"""``tests/_located_once.py`` reuses a detection only for the input, and the pipeline, it was computed with."""

from __future__ import annotations

import ast
from dataclasses import dataclass

import numpy as np
import pytest

from pipeline import nanowell_detect, nanowell_measure, nanowell_run, suspend, tile_register
from tests import _located_once
from tests._repo_scan import REPO_ROOT, parse_source


@dataclass
class _Found:
    grid: dict


@pytest.fixture
def counted(monkeypatch):
    """``(locate, calls)``: the remembering wrapper round a stand-in that says how often it was run."""
    monkeypatch.setattr(_located_once, "_RESULTS", type(_located_once._RESULTS)())
    calls = []

    def locate(timepoint, record, well, images, settings, **kwargs):
        calls.append(timepoint)
        return _Found({"call": len(calls)})
    return _located_once.remembered(locate), calls


def _args(value=1.0, dtype=np.float32, timepoint="T0", well="A01", record=None):
    image = np.ones((4, 4), dtype=dtype)
    image[2, 3] = value
    return timepoint, record or {"tiles": [1]}, well, {"F0": image}, "settings"


def test_the_same_input_is_located_once_and_each_caller_gets_its_own_copy(counted):
    locate, calls = counted
    first = locate(*_args(), stored=None)
    first.grid["call"] = "changed by the caller"
    second = locate(*_args(), stored=None)
    second.grid["call"] = "changed again"
    assert locate(*_args(), stored=None).grid == {"call": 1} and len(calls) == 1


@pytest.mark.parametrize("args, kwargs", [
    (_args(value=1.0001), {}), (_args(dtype=np.float64), {}), (_args(timepoint="T1"), {}), (_args(well="A02"), {}),
    (_args(record={"tiles": [2]}), {}), ((*_args()[:4], "other settings"), {}), (_args(), {"stored": [1]}),
], ids=["a pixel", "the dtype", "the timepoint", "the well", "the record", "the settings", "an argument"])
def test_any_other_input_is_located_again(counted, args, kwargs):
    locate, calls = counted
    locate(*_args())
    locate(*args, **kwargs)
    assert len(calls) == 2


@pytest.mark.parametrize("module, name, value", [
    (nanowell_detect, "detect_sites", lambda *a, **k: None), (nanowell_detect, "_RAYS", 5),
    (tile_register.TileObservation, "__repr__", lambda self: ""),
], ids=["a function", "a constant", "a method"])
def test_a_patched_pipeline_neither_takes_nor_leaves_a_result(counted, monkeypatch, module, name, value):
    locate, calls = counted
    locate(*_args())
    with monkeypatch.context() as patch:
        patch.setattr(module, name, value)
        assert locate(*_args()).grid == {"call": 2}
    assert locate(*_args()).grid == {"call": 1} and len(calls) == 2


def test_tiles_that_are_read_when_asked_for_are_always_located(counted):
    class Lazy(dict):
        pass

    locate, calls = counted
    for _ in range(2):
        timepoint, record, well, images, settings = _args()
        locate(timepoint, record, well, Lazy(images), settings)
    assert len(calls) == 2


def test_no_more_results_are_held_than_the_limit(counted):
    locate, _calls = counted
    for n in range(_located_once._KEPT + 3):
        locate(*_args(timepoint=f"T{n}"))
    assert len(_located_once._RESULTS) == _located_once._KEPT


@pytest.mark.parametrize("module, name", [(nanowell_measure, "cellpose_segmenter"), (suspend, "install_handlers")])
def test_a_stand_in_for_what_a_detection_does_not_use_is_no_input_of_it(counted, monkeypatch, module, name):
    locate, calls = counted
    locate(*_args())
    monkeypatch.setattr(module, name, lambda *a, **k: None)
    locate(*_args())
    assert len(calls) == 1


def test_nothing_a_detection_uses_imports_a_module_left_out_of_the_check():
    """``locate_timepoint``'s own imports, followed: what makes leaving the measuring modules out of the key safe."""
    tree = parse_source(REPO_ROOT / "pipeline" / "nanowell_run.py")
    locate = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "locate_timepoint")
    todo, seen = _pipeline_imports(locate), set()
    assert "pipeline.nanowell_detect" in todo
    while todo:
        name = todo.pop()
        path = REPO_ROOT / (name.replace(".", "/") + ".py")
        if name not in seen and path.is_file() and name != "pipeline.nanowell_run":
            seen.add(name)
            todo |= _pipeline_imports(parse_source(path))
    assert seen and not seen & set(_located_once._NOT_LOCATING), sorted(seen)


def _pipeline_imports(node: ast.AST) -> set[str]:
    out = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.ImportFrom) and (sub.module or "").startswith("pipeline"):
            out |= {sub.module, *(f"{sub.module}.{alias.name}" for alias in sub.names)}
        elif isinstance(sub, ast.Import):
            out |= {alias.name for alias in sub.names if alias.name.startswith("pipeline")}
    return out


def test_the_real_detection_is_the_one_remembered_and_is_put_back():
    real = nanowell_run.locate_timepoint
    with _located_once.remembering():
        assert nanowell_run.locate_timepoint is not real
    assert nanowell_run.locate_timepoint is real
