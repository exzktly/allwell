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


def test_a_dictionary_changed_in_place_is_a_patch_too(counted, monkeypatch):
    """``monkeypatch.setitem`` on a module's dictionary rebinds no name, so a check of what each name is bound to sees
    nothing. Wrong implementation: comparing objects alone, which served the result computed with the plate formats as
    they were (WEEKLY_REVIEW_DEC26_TRACKER.md H2)."""
    locate, calls = counted
    locate(*_args())
    with monkeypatch.context() as patch:
        patch.setitem(nanowell_run.PLATE_FORMATS, "999um", (999.0, 1.0))
        assert locate(*_args()).grid == {"call": 2}
    assert locate(*_args()).grid == {"call": 1} and len(calls) == 2


def test_a_private_memo_a_detection_fills_is_no_patch(counted):
    """``tile_grid._SEAM_ESTIMATES`` is filled by the code a detection runs. Wrong implementation: reading the contents of
    every module-level dictionary, which would call the call after any detection patched and remember nothing."""
    from pipeline import tile_grid

    locate, calls = counted
    locate(*_args())
    tile_grid._SEAM_ESTIMATES["filled by a detection"] = 1
    try:
        assert locate(*_args()).grid == {"call": 1} and len(calls) == 1
    finally:
        tile_grid._SEAM_ESTIMATES.pop("filled by a detection", None)


def test_a_module_that_begins_with_a_patch_on_is_not_served_another_module_s_result(counted, monkeypatch):
    """The results are shared by every module of the process. A module whose tests begin with a patch already on (a
    module-scoped fixture) sees no change from its own start, so the state the result was computed in must be part of
    the key. Wrong implementation: keying on the input alone, which handed the second module the first one's result."""
    locate, calls = counted
    locate(*_args())
    monkeypatch.setattr(nanowell_detect, "_RAYS", 5)
    other_module = _located_once.remembered(lambda *a, **k: (calls.append("other"), _Found({"call": "other"}))[1])
    assert other_module(*_args()).grid == {"call": "other"} and calls == ["T0", "other"]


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
    """What ``locate_timepoint`` uses, followed: what makes leaving the measuring modules out of the key safe."""
    tree = parse_source(REPO_ROOT / "pipeline" / "nanowell_run.py")
    todo, seen = _used_by(tree, "locate_timepoint"), set()
    assert "pipeline.nanowell_detect" in todo
    while todo:
        name = todo.pop()
        path = REPO_ROOT / (name.replace(".", "/") + ".py")
        if name not in seen and path.is_file() and name != "pipeline.nanowell_run":
            seen.add(name)
            todo |= _pipeline_imports(parse_source(path))
    assert seen and not seen & set(_located_once._NOT_LOCATING), sorted(seen)


def _used_by(tree: ast.Module, function: str) -> set[str]:
    """The pipeline modules *function* uses: those it imports itself, and those the file imports whose names it, or a
    function of the file it calls, reads."""
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    out, todo, read = set(), [function], set()
    while todo:
        name = todo.pop()
        if name in read or name not in functions:
            continue
        read.add(name)
        out |= _pipeline_imports(functions[name])
        read_here = {n.id for n in ast.walk(functions[name]) if isinstance(n, ast.Name)}
        todo += read_here
        for top in tree.body:
            if isinstance(top, (ast.Import, ast.ImportFrom)) and {a.asname or a.name for a in top.names} & read_here:
                out |= _pipeline_imports(ast.ImportFrom(top.module, [a for a in top.names if (a.asname or a.name) in read_here], 0)
                                         if isinstance(top, ast.ImportFrom) else top)
    return out


def test_what_a_function_uses_is_followed_through_the_file():
    tree = ast.parse("from pipeline import near, far\nfrom pipeline.deep import one, two\nimport pipeline.whole as w\n"
                     "def helper():\n    return one(), w.x\n"
                     "def locate_timepoint():\n    from pipeline.own import thing\n    return near.f(), helper(), thing\n"
                     "def other():\n    return far, two\n")
    assert _used_by(tree, "locate_timepoint") == {"pipeline", "pipeline.near", "pipeline.deep", "pipeline.deep.one",
                                                  "pipeline.whole", "pipeline.own", "pipeline.own.thing"}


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
