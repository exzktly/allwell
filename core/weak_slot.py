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
    """
    ref = weakref.ref(ctx)

    def _slot(*args: Any) -> None:
        live = ref()
        if live is not None:
            handler(live, *args)

    return _slot
