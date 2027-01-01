"""Per-thread overrides of shared state: what lets an export run beside the window.

Batch Export draws a group's figure by making the app's shared state *describe that group* for the length of the
draw: the plot collectors it reuses read ``selection.selections``, ``channel.active_val_col`` and the Scatter
page's ``gates_hidden`` / ``color_by_tp`` straight off the shared state, so the export swaps those in and puts them
back. On the GUI thread that was safe, because nothing else ran while the swap was in force. Once the export runs on
a worker thread the window keeps running during it — a redraw, an autosave, a plate click — and every one of them
would read, and an autosave would *persist*, the export's group in place of the user's own selections.

This module is the answer that leaves every collector as it is: a **thread-scoped** override. Inside
``with scoped(obj, name=value)`` the thread that entered it sees ``obj.name == value`` and every other thread
(the window) sees the real attribute, untouched. A write to a name the override holds, from the entering thread,
lands in the override and is gone when the block ends — which is what the old swap-and-restore did for names a
drawer assigned to along the way (the Scatter page's ``gate_render`` and ``metadata``).

A class opts in by listing the names in ``THREAD_SCOPED`` and inheriting :class:`ThreadScoped`; the runtime
namespaces opt in for every name (:data:`ANY`). An object that has not opted in (a test's stand-in context) is
swapped and restored in place, exactly as before, so a stub keeps working and is simply not isolated.

**Cost when nothing is scoped:** one integer compare per read of an opted-in attribute (``_live`` is zero except
while an export is running), and only for the names listed.

Qt-free: imports only the standard library.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager

_local = threading.local()
_count_lock = threading.Lock()
#: How many layers exist, on any thread. Zero outside an export, which is the fast path for every read.
_live = 0


class _Any:
    """A ``THREAD_SCOPED`` that names every attribute (the runtime namespaces: any name may be set)."""

    def __contains__(self, _name: object) -> bool:
        return True


ANY = _Any()


class _Layer:
    """One ``with scoped(...)`` block: the object it covers and the values it shows this thread."""

    __slots__ = ("obj", "values", "own_store")

    def __init__(self, obj, values: dict, own_store: bool = False) -> None:
        self.obj = obj
        self.values = values
        #: A store of the thread's own rather than a view of the window's state (:func:`scoped_store`).
        self.own_store = own_store


def _stack() -> list[_Layer]:
    stack = getattr(_local, "layers", None)
    if stack is None:
        stack = _local.layers = []
    return stack


def _push(layers) -> None:
    global _live
    _stack().extend(layers)
    with _count_lock:
        _live += len(layers)


def _pop(layers) -> None:
    global _live
    stack = _stack()
    for layer in layers:
        # Newest first and by identity: blocks nest, so a layer is always the one on top when it ends.
        for i in range(len(stack) - 1, -1, -1):
            if stack[i] is layer:
                del stack[i]
                break
    with _count_lock:
        _live -= len(layers)


def supports(obj) -> bool:
    """Whether *obj*'s class opted in to thread-scoped names."""
    return getattr(type(obj), "THREAD_SCOPED", None) is not None


def lookup(obj, name: str) -> tuple[bool, object]:
    """``(True, value)`` when this thread has *name* of *obj* overridden, else ``(False, None)``."""
    for layer in reversed(_stack()):
        if layer.obj is obj and name in layer.values:
            return True, layer.values[name]
    return False, None


def assign(obj, name: str, value) -> bool:
    """Write *value* into this thread's override of *obj.name*; ``False`` when it has none (a write to the real one)."""
    for layer in reversed(_stack()):
        if layer.obj is obj and name in layer.values:
            layer.values[name] = value
            return True
    return False


@contextmanager
def scoped_store(obj, **values):
    """:func:`scoped` for a store the thread fills for itself (a run's statistics stores), which :func:`live_state`
    leaves in place."""
    with scoped(obj, **values):
        if supports(obj):
            _stack()[-1].own_store = True
        yield


@contextmanager
def live_state():
    """For this thread, read the shared state as the window has it, setting aside every override but its own stores.

    For work whose result is shared: a verdict column written onto a frame in the row cache is read by the window
    too, so it may not be judged by the values an export holds for itself.
    """
    stack = _stack()
    held = stack[:]
    stack[:] = [layer for layer in held if layer.own_store]
    try:
        yield
    finally:
        stack[:] = held


@contextmanager
def scoped(obj, **values):
    """For this thread only, make ``obj.<name>`` read *value* — and put nothing back on the shared object.

    An object that did not opt in is swapped in place and restored, which is the behaviour this replaces.
    """
    if supports(obj):
        names = type(obj).THREAD_SCOPED
        missing = [name for name in values if name not in names]
        if missing:
            raise AttributeError(f"{type(obj).__name__} does not scope {', '.join(missing)}")
        layer = _Layer(obj, dict(values))
        _push([layer])
        try:
            yield
        finally:
            _pop([layer])
        return
    saved = {name: getattr(obj, name) for name in values}
    try:
        for name, value in values.items():
            setattr(obj, name, value)
        yield
    finally:
        for name, value in saved.items():
            setattr(obj, name, value)


def snapshot() -> tuple[_Layer, ...]:
    """This thread's open overrides, to be handed to :func:`adopted` on another thread."""
    return tuple(_stack())


@contextmanager
def adopted(layers):
    """Show *layers* (from :func:`snapshot`, taken on another thread) to the calling thread for the block.

    What lets the GUI thread run one call **on behalf of** the worker — the export's gallery capture reads widgets,
    so it runs on the GUI thread — and see the group and column the worker was drawing, not the user's.
    """
    layers = tuple(layers)
    _push(layers)
    try:
        yield
    finally:
        _pop(layers)


class ThreadScoped:
    """Mixin: the names in ``THREAD_SCOPED`` honour this thread's :func:`scoped` overrides."""

    THREAD_SCOPED: frozenset[str] = frozenset()

    def __getattribute__(self, name):
        if _live and name in type(self).THREAD_SCOPED:
            hit, value = lookup(self, name)
            if hit:
                return value
        return object.__getattribute__(self, name)

    def __setattr__(self, name, value) -> None:
        if _live and name in type(self).THREAD_SCOPED and assign(self, name, value):
            return
        object.__setattr__(self, name, value)
