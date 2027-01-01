"""``review.domain.thread_scoped``: an override one thread sees and every other thread does not.

Qt-free and fast, so CI runs it on every change that reaches the module (the threaded Batch Export tests that use it
are the slow real-app file and the minimal-shell file beside this one). Every test here runs two threads against one
object and asserts what **each** sees at the same moment: a version of ``scoped`` that swapped the shared attribute
in place (what it replaced) passes any single-thread test and fails these.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

import pytest

from review.domain import thread_scoped
from review.domain.thread_scoped import ThreadScoped, adopted, scoped, snapshot


@dataclass
class Shared(ThreadScoped):
    THREAD_SCOPED = frozenset({"group", "column"})

    group: list = field(default_factory=lambda: ["user"])
    column: str = "user column"
    other: str = "not scoped"


class Plain:
    """An object that did not opt in (a test's stand-in context)."""

    def __init__(self) -> None:
        self.group = ["user"]


def _on_another_thread(fn):
    """``fn()`` on a fresh thread; its result, or what it raised, re-raised here."""
    box: dict = {}

    def run():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - handed back to the test
            box["error"] = exc

    t = threading.Thread(target=run)
    t.start()
    t.join(10)
    assert not t.is_alive(), "the other thread did not finish"
    if "error" in box:
        raise box["error"]
    return box["value"]


def test_the_entering_thread_sees_the_override_and_another_thread_sees_the_shared_value_at_the_same_time():
    obj = Shared()
    inside, other_saw, go_on = threading.Event(), {}, threading.Event()

    def worker():
        with scoped(obj, group=["export"], column="export column"):
            other_saw["worker"] = (list(obj.group), obj.column)
            inside.set()
            assert go_on.wait(10)
            other_saw["worker after"] = (list(obj.group), obj.column)

    t = threading.Thread(target=worker)
    t.start()
    assert inside.wait(10)
    window = (list(obj.group), obj.column)          # read while the worker's override is in force
    go_on.set()
    t.join(10)

    assert other_saw["worker"] == (["export"], "export column")
    assert other_saw["worker after"] == (["export"], "export column")
    assert window == (["user"], "user column"), "the shared value was swapped for every thread"
    assert (obj.group, obj.column) == (["user"], "user column")
    assert thread_scoped._live == 0


def test_a_write_inside_the_scope_stays_in_it_and_a_write_from_another_thread_reaches_the_shared_value():
    obj = Shared()
    inside, written = threading.Event(), threading.Event()

    def worker():
        with scoped(obj, group=["export"]):
            obj.group = ["drawn by the export"]      # a drawer assigning to a scoped name
            seen = list(obj.group)
            inside.set()
            assert written.wait(10)
            return seen, list(obj.group)

    result: dict = {}
    t = threading.Thread(target=lambda: result.update(r=worker()))
    t.start()
    assert inside.wait(10)
    obj.group = ["the user's new choice"]           # the window edits while the export draws
    written.set()
    t.join(10)

    assert result["r"] == (["drawn by the export"], ["drawn by the export"])
    assert obj.group == ["the user's new choice"], "the window's own edit was lost, or the export's write leaked"
    obj.other = "set"                                # a name not listed is never intercepted
    assert obj.other == "set"


def test_nested_scopes_show_the_innermost_and_unwind_in_order_even_when_the_body_raises():
    obj = Shared()

    def worker():
        seen = []
        with scoped(obj, group=["outer"], column="outer column"):
            seen.append((obj.group, obj.column))
            with pytest.raises(RuntimeError):
                with scoped(obj, group=["inner"]):
                    seen.append((obj.group, obj.column))
                    raise RuntimeError("a figure failed")
            seen.append((obj.group, obj.column))
        seen.append((obj.group, obj.column))
        return seen

    assert _on_another_thread(worker) == [
        (["outer"], "outer column"), (["inner"], "outer column"), (["outer"], "outer column"),
        (["user"], "user column")]
    assert thread_scoped._live == 0, "a layer was left behind after a raise"


def test_two_objects_of_one_class_are_scoped_separately():
    a, b = Shared(), Shared(group=["b's"])

    def worker():
        with scoped(a, group=["export"]):
            return list(a.group), list(b.group)

    assert _on_another_thread(worker) == (["export"], ["b's"])


def test_a_name_the_class_does_not_scope_is_refused_rather_than_swapped():
    obj = Shared()
    with pytest.raises(AttributeError, match="does not scope other"):
        with scoped(obj, other="x"):
            pass
    assert obj.other == "not scoped" and thread_scoped._live == 0


def test_an_object_that_did_not_opt_in_is_swapped_and_restored_in_place():
    obj = Plain()
    with pytest.raises(RuntimeError):
        with scoped(obj, group=["export"]):
            assert obj.group == ["export"]
            assert _on_another_thread(lambda: list(obj.group)) == ["export"], "a stand-in is not isolated, as documented"
            raise RuntimeError
    assert obj.group == ["user"]


def test_adopted_layers_show_another_thread_what_the_worker_sees_for_the_block_only():
    obj = Shared()
    layers_box: dict = {}
    taken, done = threading.Event(), threading.Event()

    def worker():
        with scoped(obj, group=["export"]):
            layers_box["layers"] = snapshot()
            taken.set()
            assert done.wait(10)

    t = threading.Thread(target=worker)
    t.start()
    assert taken.wait(10)
    try:
        with adopted(layers_box["layers"]):
            during = list(obj.group)
        after = list(obj.group)
    finally:
        done.set()
        t.join(10)
    assert (during, after) == (["export"], ["user"])
    assert thread_scoped._live == 0


def test_the_runtime_namespaces_scope_any_name():
    from review.core.app_runtime import AppRuntime

    runtime = AppRuntime(store={})
    ns = runtime.scatter
    ns.metadata = {"Live group": 1}

    def worker():
        with scoped(ns, metadata=None):
            md = ns.metadata
            ns.metadata = {"Export group": 2}
            return md, ns.metadata

    assert _on_another_thread(worker) == (None, {"Export group": 2})
    assert ns.metadata == {"Live group": 1}


def test_the_statistics_stores_are_scoped_and_their_versions_are_shared():
    from review.core.stats_cache_state import StatsCacheState
    from review.data.population_store import PopulationStore

    store = StatsCacheState()
    store.cache["window"] = 1
    window_cache, window_pops = store.cache, store.populations

    def worker():
        with scoped(store, cache={}, populations=PopulationStore(budget_bytes=2**20)):
            store.cache["run"] = 2
            store.populations["run"] = object()
            return dict(store.cache), len(store.populations), store.epoch

    assert _on_another_thread(worker) == ({"run": 2}, 1, 0)
    assert store.cache is window_cache and store.cache == {"window": 1}
    assert store.populations is window_pops and len(window_pops) == 0
    with pytest.raises(AttributeError):
        with scoped(store, epoch=5):
            pass


# ── the run's population store ───────────────────────────────────────────────────────────────────────────────────

class _Pop:
    def __init__(self, n: int) -> None:
        self.nbytes = n


def test_a_run_store_reads_what_the_window_built_and_keeps_what_it_builds_to_itself():
    from review.data.population_store import PopulationStore, RunPopulationStore

    shared = PopulationStore(budget_bytes=10_000)
    window_pop, run_pop = _Pop(10), _Pop(20)
    shared["window"] = window_pop
    run = RunPopulationStore(shared)

    assert run.get("window") is window_pop and "window" in run and run["window"] is window_pop
    run["built by the run"] = run_pop
    assert run.get("built by the run") is run_pop and "built by the run" in run
    assert "built by the run" not in shared and shared.get("built by the run") is None
    assert run.get("missing", "default") == "default" and "missing" not in run
    with pytest.raises(KeyError):
        run["missing"]
    assert run.budget_bytes == shared.budget_bytes and run.held_bytes == 20
    shared.clear()                                   # the window invalidates
    assert run.get("window") is None and run.get("built by the run") is run_pop
    run.clear()
    assert len(shared) == 0 and run.get("built by the run") is None


def test_live_state_sets_the_thread_s_overrides_aside_and_keeps_its_own_stores():
    class Box(thread_scoped.ThreadScoped):
        THREAD_SCOPED = frozenset({"setting", "store"})

        def __init__(self):
            self.setting, self.store = "window", "window's"

    box = Box()
    with thread_scoped.scoped(box, setting="held"), thread_scoped.scoped_store(box, store="run's"):
        with thread_scoped.live_state():
            assert (box.setting, box.store) == ("window", "run's")
        assert (box.setting, box.store) == ("held", "run's")
    assert (box.setting, box.store) == ("window", "window's")


def test_live_state_gives_the_overrides_back_after_a_raise():
    class Box(thread_scoped.ThreadScoped):
        THREAD_SCOPED = frozenset({"setting"})
        setting = "window"

    box = Box()
    with thread_scoped.scoped(box, setting="held"):
        with pytest.raises(RuntimeError), thread_scoped.live_state():
            raise RuntimeError
        assert box.setting == "held"
