"""How a test reads and writes one control of the Properties sidebar by its preference key.

The sidebar's figure-style preferences are specs bound to ``pref.<key>`` (``review/features/export/_pref_controls.py``);
the few that stay hand-built are still registered in its ``_getters`` / ``_setters``. A test names the key, and this
module goes through whichever the panel holds, so a test does not change when a control converts:

* :func:`get` is what the control shows (a spec's bound state read for the axis target; a hand-built control's widget);
* :func:`put` is what the user does (a spec's write through the binder, with the restyle it starts; a hand-built
  control's setter).
"""

from __future__ import annotations

from types import SimpleNamespace

from review.core.cell_gating_state import CellGatingState
from review.core.export_prefs_state import ExportPrefsState
from review.core.plot_state import PlotState
from review.features.registry import build_feature_registry
from review.features.scatter.state import ScatterState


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


# ── a fake app the sidebar builds against ───────────────────────────────────────────────────────────────────────────


def _mk_ctx(app):
    """The same shape every sidebar test builds: state, runtime and widgets all resolve through the fake app's own
    attributes."""
    from review.core.app_runtime import AppRuntime
    return SimpleNamespace(
        app=app,
        # The real declarations, so the panel offers each figure what the app would.
        features=build_feature_registry(),
        state=app._app_state,
        runtime=AppRuntime(app),
        widgets=SimpleNamespace(
            get_or_none=lambda n: getattr(app, n, None),
            register=lambda n, w: (setattr(app, n, w), w)[1],
        ),
        notify=SimpleNamespace(set_status=lambda _m: None),
    )


def _stub_app():
    """The smallest app the sidebar will build against.

    A real ``PlotState`` rather than a ``SimpleNamespace``: the field name is
    the point, and a stand-in would accept a misspelled one just as happily."""
    app = SimpleNamespace()
    app._app_state = SimpleNamespace(
        dataset=SimpleNamespace(data_dir=None),
        plot=PlotState(),
        selection=SimpleNamespace(selected_wells=["A01"]),
        scatter=ScatterState(),
        export_prefs=ExportPrefsState(),
        cell_gating=CellGatingState(),
    )
    app._app_state.cell_gating.scatter_gates = []
    app._ctx = _mk_ctx(app)
    app._rep_sets_active = lambda: []
    app._parse_rc = lambda lbl: (lbl, 0, 0)
    app._well_display_label = lambda w: w
    app._replicate_display_label = lambda rs: getattr(rs, "name", "")
    app._use_fov_spread_active = lambda: False
    app._toggle_sem = lambda: None
    app._toggle_fov_replicates = lambda: None
    app._scatter_gate_draw_mode = False
    app._scatter_gate_selector = None
    # What the handler tells the user when the redraw does not run. Recorded
    # rather than discarded: the message is half the control's contract, and
    # the half that was wrong.
    app._statuses = []
    app._set_status = app._statuses.append
    return app
