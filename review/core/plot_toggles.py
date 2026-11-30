"""Shared plot-toggle behaviour (SEM/SD spread, per-FOV replicates).

These helpers drive the two app-global plot settings: the SEM/SD error-band choice (``use_sem``) and the per-FOV
replicate switch (``use_fov_replicates``). They were previously scattered across the lineplot / barplot / preview
feature modules, which meant a non-plot feature that wanted to drive the same toggles (the batch-export inline
Error-Band row, the Properties sidebar) had to reach through the ``ReviewApp`` god-object — a direct
``from review.features...`` call would have been a banned cross-feature import.

Relocated here (A8 enabler E3) so any feature can call them through ``ctx`` with a plain ``core.`` import. The bodies
are ctx-native: they read/write typed plot state (``ctx.state.plot``). The controls themselves are specs
(``review.core.statistics_specs``) held by each page's binder: a change flips the state, refreshes every binder that
follows the specs (``statistics_specs.refresh_all``) and then notifies ``ctx.runtime.sem.observers`` /
``fov.observers`` — the single state-change path that the Properties sidebar's own Statistics segment
(``features/export/properties_view``) still listens to, because it is a control of the sidebar's own style store and
not one of these specs. The only feature-specific wiring — the bar-layout button refresh — is reached through a
``core.lazy`` proxy (a call, not an ``import`` statement), so this core module imports no feature at load time and
the bar feature stays independently deletable. The plots themselves are repainted through the scope registry rather
than by naming any tab.
"""

from __future__ import annotations

from review.core.plot_orchestrator import redraw_every_scope
from review.core.selection_controller import invalidate_threshold_results
from review.core.statistics_specs import refresh_all
from core.safe import swallowed
from review.core.lazy import lazy as _lazy

# Feature-specific wiring, bound as a lazy proxy so importing this module never
# imports the bar feature (a ``lazy(...)`` binding is a call, not an import
# statement — see core/lazy.py). The bar *redraw* used to be bound here too and
# is not any more: it reached the plots through a hardcoded "if Bar Plots is
# visible", which ``plot_orchestrator.redraw_every_scope`` now does for every
# registered scope rather than for one named tab.
_refresh_bar_layout_btn_state = _lazy(
    "review.features.barplot.controller", "refresh_bar_layout_btn_state"
)


def _notify_observers(bank, value) -> None:
    """Call each observer in *bank*, dropping the ones whose widget has died.

    The observer banks are append-only — a panel that listens appends and
    nothing removes — and an observer closing over a deleted widget raises
    ``RuntimeError`` on every toggle for the rest of the session. Guarding
    without pruning meant the failure was survivable but permanent: a log line
    per stale observer per click, for ever.

    Only a ``RuntimeError`` prunes. Any other exception is the observer's own
    bug, not a dead widget, and dropping it would silently unsubscribe a live
    listener; those are logged and the observer is kept.
    """
    live = []
    for obs in list(bank or []):
        try:
            obs(value)
        except RuntimeError:
            swallowed()
            continue
        except Exception:
            swallowed()  # was: pass (silent except)
        live.append(obs)
    if bank is not None and len(live) != len(bank):
        bank[:] = live


def refresh_fov_btn_state(ctx) -> None:
    """Bring every Statistics control up to date with the shared state, and tell the per-FOV observers.

    The name is the one callers have always used (a restored view, a change of group visibility); what it refreshes is
    the whole of the Statistics controls on every page that holds them, through their binders."""
    refresh_all(ctx)
    _notify_observers(ctx.runtime.fov.observers, bool(ctx.state.plot.use_fov_replicates))


def toggle_sem(ctx) -> None:
    invalidate_threshold_results(ctx)
    is_sem = ctx.state.plot.toggle_sem()
    refresh_all(ctx)
    _notify_observers(ctx.runtime.sem.observers, is_sem)
    redraw_every_scope(ctx)


def toggle_fov_replicates(ctx) -> None:
    ctx.state.plot.toggle_fov_replicates()
    invalidate_threshold_results(ctx)
    refresh_fov_btn_state(ctx)
    # Gated on the bar feature being *present*. This is an app-global button and
    # ``_refresh_bar_layout_btn_state`` is a lazy proxy into
    # ``features/barplot``: with that feature profiled out the call raised
    # ModuleNotFoundError *after* the state had already been flipped, so the
    # toggle both failed and took effect.
    if ctx.state.feature_slice("bar") is not None:
        _refresh_bar_layout_btn_state(ctx)
    redraw_every_scope(ctx)
