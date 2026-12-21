"""A callable for a Qt signal that names the window's context without holding it.

A signal's connection is held by Qt, and Python's cycle collector cannot see through that hold: whatever the connected callable
refers to is kept alive for as long as the signal's owner is, which is for ever when the owner is itself reachable from the
callable (a worker kept on the window's runtime state, a thread kept in a set on the job runner). ``lambda: handler(ctx)`` is that
shape, and so is ``functools.partial(handler, ctx)``: the window's whole ``ViewerContext`` (its event bus, its state, its widgets'
Python wrappers) then outlives the window it belonged to, once per window ever opened.

:func:`weak_ctx_slot` is the same call with the context held by weak reference. It lives in ``core`` because every feature wires
workers and threads this way and none owns the rule.
"""

from __future__ import annotations

import weakref
from collections.abc import Callable
from typing import Any


def weak_ctx_slot(ctx: Any, handler: Callable[..., Any]) -> Callable[..., None]:
    """Return a callable that runs ``handler(ctx, *args)`` while *ctx* is alive and does nothing once it is gone.

    The returned callable accepts exactly the arguments the signal emits, so it connects where ``lambda a, b: handler(ctx, a, b)``
    did. *handler* must not itself close over *ctx* (a module-level function taking it as the first argument).
    *ctx* must support weak references: a ``ViewerContext`` does, a ``types.SimpleNamespace`` stand-in does not and raises
    ``TypeError`` here, at connect time.
    """
    ref = weakref.ref(ctx)

    def _slot(*args: Any) -> None:
        live = ref()
        if live is not None:
            handler(live, *args)

    return _slot


class _Gate:
    """What a signal is connected to when the handler must be let go of at a known moment (see :func:`connect_for_window_life`)."""

    def __init__(self, handler: Callable[..., Any]) -> None:
        self._handler: Callable[..., Any] | None = handler

    def __call__(self, *args: Any) -> None:
        handler = self._handler
        if handler is not None:
            handler(*args)

    def release(self, *_args: Any) -> None:
        self._handler = None


def connect_for_window_life(ctx: Any, signal: Any, handler: Callable[..., Any]) -> None:
    """Connect *signal* to *handler* for as long as the window of *ctx* exists, and let go of *handler* when it is deleted.

    For a handler that closes over widgets of the window (a canvas, the card that owns it) which reach the context in turn, so
    that naming the context weakly (:func:`weak_ctx_slot`) frees nothing. The connection itself is held by Qt on the signal's
    owner, which belongs to the context; the handler is reached only through a gate this function empties when the window's
    ``destroyed`` signal fires, and the window's own connection to that is gone with the window. A context whose window is not
    a Qt object has nothing that is deleted, and is connected plainly.
    """
    gate = _Gate(handler)
    signal.connect(gate)
    destroyed = getattr(getattr(ctx, "window", None), "destroyed", None)
    if destroyed is not None:
        destroyed.connect(gate.release)
