"""One nanowell detection per distinct input, for tests whose subject comes after it.

``pipeline.nanowell_run.locate_timepoint`` takes 2 to 3 s, and across the end-to-end lane 43% of the time spent in it
went on inputs it had already been given. Importing :func:`located_once` into a test module gives the module's tests,
and its module-scoped fixtures, a ``locate_timepoint`` that returns a fresh copy of the first result for the same input.

It is reused only where that cannot hide anything:

* the key is the whole input — the record, every tile's pixels, dtype and shape, the settings and each argument;
* a call made while anything in the ``pipeline`` modules differs from what was there when the module's tests began (a
  test's monkeypatch, a name rebound or a public module-level dictionary, list, set or array changed in place) is computed and
  not kept, because the patch is an input too; and the state of those modules is part of every key, since the results are
  shared by every module of the process;
* so is a call whose tiles are not a plain dictionary of arrays, since when those are read may be what a test counts,
  and a call with an argument that cannot be pickled.

A module whose subject is locating, its repeatability, its reads or its threads does not import this.
"""

from __future__ import annotations

import copy
import hashlib
import importlib
import pickle
import pkgutil
import sys
import threading
from collections import OrderedDict
from contextlib import contextmanager

import numpy as np
import pytest

import pipeline

#: Results kept per process, least recently used out first. Each holds its well's montage, about 10 MB.
_KEPT = 12
_RESULTS: "OrderedDict[bytes, object]" = OrderedDict()
_LOCK = threading.Lock()
_NAME = "locate_timepoint"
#: ``pipeline.nanowell_parallel`` makes its thread pools on first use, which is no patch and changes no result.
_POOLS = ("_POOL", "_POOL_SIZE", "_AHEAD")

#: Modules no locating uses (``test_nothing_a_detection_uses_imports_a_module_left_out_of_the_check``): the two that
#: measure and write a well once it is located, and the run's stop handling. Most end-to-end tests put a stand-in
#: segmenter or a stand-in signal handler into one of these, and neither is an input of a detection.
_NOT_LOCATING = ("pipeline.nanowell_measure", "pipeline.nanowell_task", "pipeline.suspend")


#: Module-level values whose contents a test can change in place (``monkeypatch.setitem``, an array written into): for a
#: public name their contents are part of the state, not only what the name is bound to (a few dozen values, about 8 ms
#: to read them all). A private one (``_SEAM_ESTIMATES``, ``_WARNED_NO_STAT``) is a memo a detection fills as it runs, so
#: reading its contents would call every second call a patch and keep nothing; it compares by the object alone.
_MUTABLE = (dict, list, set, np.ndarray)


def _bound(value, name: str = "") -> tuple[int, bytes | None]:
    """What a name is bound to: the object, and for a public container a digest of what it holds (``None`` when it
    cannot be pickled, which then compares by the object alone)."""
    if type(value) not in _MUTABLE or name.startswith("_"):
        return id(value), None
    try:
        return id(value), hashlib.sha256(pickle.dumps(value)).digest()
    except Exception:  # noqa: BLE001 — whatever pickle raises, the object alone stands for it
        return id(value), None


def _pipeline_state() -> dict[tuple[str, str], tuple[int, bytes | None]]:
    """What every name in the loaded ``pipeline`` modules, and every attribute of their classes, is bound to, with what
    each module-level container holds: rebinding a name and changing a dictionary in place are both patches."""
    state = {}
    for module_name, module in list(sys.modules.items()):
        if module is None or not module_name.startswith("pipeline.") or module_name in _NOT_LOCATING:
            continue
        for name, value in list(vars(module).items()):
            if name == _NAME or name in _POOLS:
                continue
            state[module_name, name] = _bound(value, name)
            if isinstance(value, type) and value.__module__ == module_name:
                for attr, held in list(vars(value).items()):
                    state[module_name, f"{name}.{attr}"] = _bound(held, attr)
    return state


def _key(args, images, settings, kwargs) -> bytes | None:
    if type(images) is not dict or not all(type(image) is np.ndarray for image in images.values()):
        return None
    tiles = [(name, image.dtype.str, image.shape, image.tobytes()) for name, image in images.items()]
    try:
        return pickle.dumps((args, tiles, settings, sorted(kwargs.items())))
    except Exception:  # noqa: BLE001 — whatever pickle raises, the input has no key and is computed
        return None


def remembered(locate):
    """*locate*, computing each distinct input once while the ``pipeline`` modules are as they are now."""
    # Every module a detection can reach is loaded before the snapshot, so none is first seen with a patch already on it.
    for info in pkgutil.iter_modules(pipeline.__path__, "pipeline."):
        if info.name.split(".")[1].startswith(("nanowell_", "tile_")):
            importlib.import_module(info.name)
    before = _pipeline_state()

    def call(timepoint, record, well, images, settings, **kwargs):
        now = _pipeline_state()
        patched = any(now.get(name) != value for name, value in before.items())
        key = None if patched else _key((timepoint, record, well), images, settings, kwargs)
        if key is None:
            return locate(timepoint, record, well, images, settings, **kwargs)
        # The results are shared by every module of the process, and each module's tests begin from their own state: the
        # state a result was computed in is part of its key, so one module's patch is never served another's result.
        key = hashlib.sha256(key + pickle.dumps(sorted(now.items()))).digest()
        with _LOCK:
            held = _RESULTS.get(key)
            if held is not None:
                _RESULTS.move_to_end(key)
        if held is None:
            located = locate(timepoint, record, well, images, settings, **kwargs)
            held = copy.deepcopy(located)
            with _LOCK:
                _RESULTS[key] = held
                while len(_RESULTS) > _KEPT:
                    _RESULTS.popitem(last=False)
            return located
        return copy.deepcopy(held)
    return call


@contextmanager
def remembering():
    """``nanowell_run.locate_timepoint`` remembered for as long as the block runs."""
    from pipeline import nanowell_run

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(nanowell_run, _NAME, remembered(nanowell_run.locate_timepoint))
        yield


@pytest.fixture(autouse=True, scope="module")
def located_once():
    with remembering():
        yield
