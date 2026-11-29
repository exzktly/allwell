"""How a test reads and writes one control of the Properties sidebar by its preference key.

The sidebar's figure-style preferences are specs bound to ``pref.<key>`` (``review/features/export/_pref_controls.py``);
the few that stay hand-built are still registered in its ``_getters`` / ``_setters``. A test names the key, and this
module goes through whichever the panel holds, so a test does not change when a control converts:

* :func:`get` is what the control shows (a spec's bound state read for the axis target; a hand-built control's widget);
* :func:`put` is what the user does (a spec's write through the binder, with the restyle it starts; a hand-built
  control's setter).
"""

from __future__ import annotations


def keys(sidebar) -> set[str]:
    """Every preference key the panel has a control for."""
    return set(sidebar._getters) | set(sidebar._store.prefs.keys)


def is_spec(sidebar, key: str) -> bool:
    return key in sidebar._store.prefs.keys or key == "axis_target" and "axis_target" not in sidebar._getters


def get(sidebar, key: str):
    getter = sidebar._getters.get(key)
    if getter is not None:
        return getter()
    return sidebar._store.prefs.read(key)


def put(sidebar, key: str, value) -> None:
    setter = sidebar._setters.get(key)
    if setter is not None:
        setter(value)
        return
    sidebar._binder.write(f"pref.{key}", value)


def bound_of_key(sidebar, key: str):
    """The spec-built control bound to ``pref.<key>``, or ``None`` for a hand-built one."""
    for bound in sidebar._binder.controls():
        if bound.spec.bind == f"pref.{key}":
            return bound
    return None


def shown(sidebar, key: str):
    """What the control on screen holds — not the state behind it — for a test that asks whether a rebuilt panel shows
    what was stored."""
    bound = bound_of_key(sidebar, key)
    if bound is not None:
        return bound.adapter.shown()
    return sidebar._getters[key]()
