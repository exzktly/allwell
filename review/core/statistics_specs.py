"""The shared Statistics controls — the error band's SEM / SD choice and the per-FOV spread switch — as specs
(``ui.controls``), held by every page that carries them.

Two settings of ``ctx.state.plot`` change the numbers every plot draws, wherever they are pressed: ``use_sem`` (the
error band is the standard error of the mean, or the standard deviation) and ``use_fov_replicates`` (the spread is
taken over per-FOV means). Each is one spec here: the **spread** a two-segment control labelled *SEM* and *SD*
(``review.data.metric_labels.spread_label``), the **FOV** switch labelled *Spread across FOVs*. A page renders them
into its Statistics panel (``review.core.statistics_panel``) and a Batch Export panel into its Plot form; the
rendered controls are held by that host's own binder, whose store resolves the two ``stat.*`` paths through
:func:`read` and :func:`write` (:class:`StatisticsStore` is a store of just these, for a page with no spec module of
its own: Line Graphs).

There is no list of buttons to keep in step. A write goes through ``plot_toggles.toggle_sem`` /
``toggle_fov_replicates``, which flip the state, run the page-external observers (the Properties sidebar's own
Statistics segment) and call :func:`refresh_all`; that refreshes every binder that holds these specs, so each page's
controls — and each Statistics row's summary, ``SEM · per FOV`` — are re-read from the state, whichever page the
change was made on and whether it was a click, a restored view or another page. A binder joins by :func:`follow`
(held weakly: a closed Batch Export panel's binder leaves on its own).

The spread is never greyed. The FOV switch is greyed, saying why (:data:`FOV_DISABLED_REASON`), while replicate sets
are active — the same answer Bar's *Pool replicates* uses (``plot_members.plot_replicate_sets``: the visible sets, the
solo wells beside them, or the sets of the Group-by variable). That is presentation only: the stored
``use_fov_replicates`` is not changed by greying the switch, and nothing that computes reads whether it is greyed.
A change of the groups reaches the switch through ``selection_controller.invalidate_stats_cache`` (every path that adds,
removes or redefines a group, via ``rebuild_all``) and ``note_group_visibility_changed`` (showing or hiding one), both of
which call ``plot_toggles.refresh_fov_btn_state`` and so :func:`refresh_all`.
"""

from __future__ import annotations

import weakref
from typing import Any

from core.safe import swallow
from review.data.metric_labels import spread_label
from review.domain.plot_members import plot_replicate_sets
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

SPREAD_PATH = "stat.spread"
FOV_PATH = "stat.fov"
PATHS = (SPREAD_PATH, FOV_PATH)

SPREAD_TIP = "The error band: the standard error of the mean, or the standard deviation."
FOV_TIP = (
    "Compute error bands across per-FOV means.\n"
    "With replicate sets active, FOVs are pooled across all wells in each set;\n"
    "otherwise FOVs are pooled within each well. Pairs with the SEM / SD choice."
)

#: Why the FOV switch is greyed while replicate sets are active.
FOV_DISABLED_REASON = "Turn off replicate sets to choose per-FOV spread"

#: The spread's two choices, the value the state holds (``use_sem``) and the words a reader sees.
_SPREAD_OPTIONS = (Option(True, spread_label(True)), Option(False, spread_label(False)))


def _ctx_of(store):
    """The context behind a host's store: ``store.ctx``, or Batch Export's ``store.panel._ctx``."""
    ctx = getattr(store, "ctx", None)
    return ctx if ctx is not None else store.panel._ctx


def _fov_disabled(store) -> str | None:
    """Greyed while replicate sets are active — presentation only; the stored value is left as it is."""
    return FOV_DISABLED_REASON if plot_replicate_sets(_ctx_of(store)) else None


def specs(*, with_fov: bool = True, grouped: bool = True) -> tuple[ControlSpec, ...]:
    """The Statistics specs, spread first: both when *with_fov*, else the spread alone (the aggregate Scatter page
    has no replicate unit to choose). *grouped* puts the two in one row, as a Statistics panel draws them; a host
    that gives each its own row (Batch Export) asks for them ungrouped."""
    group = "spread" if grouped else ""
    place = k.data("Statistics", group)
    out = [ControlSpec(id="stat_spread", kind=k.SEGMENTED, label="Error band", place=place, bind=SPREAD_PATH,
                       options=_SPREAD_OPTIONS, tooltip=SPREAD_TIP)]
    if with_fov:
        out.append(ControlSpec(id="stat_fov", kind=k.SWITCH, label="Spread across FOVs", place=place,
                               bind=FOV_PATH, tooltip=FOV_TIP, disabled=_fov_disabled))
    return tuple(out)


def read(ctx, path: str) -> Any:
    """The value of a ``stat.*`` path on ``ctx.state.plot``."""
    plot = ctx.state.plot
    if path == SPREAD_PATH:
        return bool(plot.use_sem)
    if path == FOV_PATH:
        return bool(plot.use_fov_replicates)
    raise KeyError(path)


def write(ctx, path: str, value) -> None:
    """Set a ``stat.*`` path through the one entry point for each setting (``plot_toggles``), which invalidates what
    the setting changes, refreshes every page's controls and redraws every plot. Writing the value already in force
    does nothing: the toggles flip, so they are asked only when the value differs."""
    from review.core import plot_toggles

    if path == SPREAD_PATH:
        if bool(value) != bool(ctx.state.plot.use_sem):
            plot_toggles.toggle_sem(ctx)
    elif path == FOV_PATH:
        if bool(value) != bool(ctx.state.plot.use_fov_replicates):
            plot_toggles.toggle_fov_replicates(ctx)
    else:
        raise KeyError(path)


class StatisticsStore:
    """A store of just these controls, for a page with no spec module of its own (the Line Graphs page)."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def read(self, path: str) -> Any:
        return read(self.ctx, path)

    def write(self, path: str, value) -> None:
        write(self.ctx, path, value)


def follow(ctx, binder) -> None:
    """Have *binder* re-read its controls whenever either setting changes (:func:`refresh_all`). Held weakly."""
    held = ctx.runtime.sem.binders
    if held is None:
        held = weakref.WeakSet()
        ctx.runtime.sem.binders = held
    held.add(binder)


def refresh_all(ctx) -> None:
    """Re-read every followed binder from the state: each page's Statistics controls and the row summaries."""
    # A context built without the Statistics bank (a page that has none) follows no binders.
    bank = getattr(ctx.runtime, "sem", None)
    for binder in list(getattr(bank, "binders", None) or ()):
        with swallow("Statistics: refresh a page's controls"):
            binder.refresh()
