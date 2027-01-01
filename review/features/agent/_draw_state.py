"""The app's state for the length of one drawn plot: held, made neutral, and put back however the draw ends.

A plot reads shared state, so drawing one for an agent means describing it there. :func:`held_view` copies every slice a
plot reads, yields, and puts the copies back in place — the slices keep their identity, because pages hold references to
them. Inside it :func:`open_page` gives the page what the dataset has saved for it, as a person's first visit does.
:func:`make_neutral` takes the saved view off again, for reading what All-Well starts each setting at.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import fields

from core.safe import swallow
from review.core import background_read
from review.core.channel_state_controller import set_active_metric
from review.domain.state_defaults import restore_defaults
from review.domain.time_rescale import CORRECTION_FIELDS
from review.domain.viewer_state import resolve_pipeline_info_path
from review.core import view_state_controller as view_state

#: The state slices a plot reads its settings from. ``dataset`` and ``qc`` are the data's own and stay as they are.
_SLICES = ("plot", "export_prefs", "channel", "selection", "cell_gating", "cell_sets",
           "bar", "scatter", "distribution", "response", "heatmap", "stats")
#: The fields held of a slice that is the data's own but for them: which saved cell set is highlighted, not the sets.
_FIELDS = {"cell_sets": ("highlight", "missing_highlight")}
#: Runtime values a plot reads besides the slices: ``(namespace, name)``.
_RUNTIME = (("scatter", "tp_selections"), ("scatter", "agg_tp_selections"), ("heatmap", "layouts"),
            ("view_state", "pending"), ("view_state", "absent_wells"), ("view_state", "absent_solo"))

#: What a saved view can hold that changes a figure's numbers or which members it shows, in the words the app uses.
_TAKEN_OFF = (
    ("fold change vs control", lambda p: p.fc_vs_control_on),
    ("fold change vs a timepoint", lambda p: p.fc_vs_t0_on),
    ("group by variable", lambda p: p.group_by_variable),
    ("color by variable", lambda p: p.colour_by_variable),
    ("split by variable", lambda p: p.split_by_variable or p.sub_split_by_variable),
    ("nanowells as observations", lambda p: p.observations != "cells"),
    ("replicates drawn separately", lambda p: not p.bar_pool_replicates),
    ("error-bar choice", lambda p: not p.use_sem or p.bar_err_kind != "sem" or p.bar_show_mode != "mean_spread"),
)


def _slices(ctx) -> dict[str, object]:
    found = {}
    for name in _SLICES:
        slice_ = getattr(ctx.state, name, None) if name in _CORE else ctx.state.feature_slice(name)
        if slice_ is not None:
            found[name] = slice_
    return found


_CORE = frozenset({"plot", "export_prefs", "channel", "selection", "cell_gating", "cell_sets"})


def _dataset_files(ctx) -> list:
    data_dir = ctx.state.dataset.data_dir
    return [data_dir, resolve_pipeline_info_path(data_dir)] if data_dir else []


@contextmanager
def held_view(ctx, kind: str) -> Iterator[None]:
    """Everything the plot *kind* reads as it is now, put back on exit; nothing of the dataset is written meanwhile."""
    from review.core.selection_controller import note_group_visibility_changed
    from review.core.tab_controller import current_centre_tab

    slices = _slices(ctx)
    kept = {name: {f.name: copy.deepcopy(getattr(s, f.name)) for f in fields(s)
                   if f.name in _FIELDS.get(name, (f.name,))} for name, s in slices.items()}
    runtime = {(ns, name): copy.deepcopy(getattr(getattr(ctx.runtime, ns), name)) for ns, name in _RUNTIME}
    reads, tab = ctx.runtime.reads, current_centre_tab(ctx)
    page = ctx.features.get(kind).view_state_io
    block = page()[0](ctx) if page is not None else None
    # A setting written through the page's own store asks for a save half a second later. What was owed before is written
    # first, and what the figure asked for meets the suspension.
    ctx.persistence.flush_all()
    with ctx.persistence.writes_suspended(*_dataset_files(ctx)):
        try:
            # A read still under way would draw over this figure when it ends; with no place to keep a new one, a
            # plot reads its wells before it returns rather than showing "Reading … from disk".
            background_read.cancel(ctx, "distribution")
            ctx.runtime.reads = None
            yield
        finally:
            ctx.runtime.reads = reads
            if block:
                # Some of a page's state is in its widgets (the Bar page's timepoint list), which its own block covers.
                with swallow(f"agent plot: put {kind}'s controls back"):
                    page()[1](ctx, block)
            for name, values in kept.items():
                for attr, value in values.items():
                    setattr(slices[name], attr, value)
            for (ns, name), value in runtime.items():
                setattr(getattr(ctx.runtime, ns), name, value)
            # The draw told the Statistics controls its own replicate unit, so they are told the restored one. The
            # statistics memo is keyed by wells, gates and cutoffs, so it needs nothing.
            note_group_visibility_changed(ctx)
            _tell_controls(ctx)
            with swallow("agent plot: go back to the tab that was open"):
                notebook = getattr(ctx.window, "_notebook", None)
                if notebook is not None and tab:
                    notebook.setCurrentByName(tab)
            ctx.persistence.flush_all()


#: The binders of the pages a request draws on.
_BINDERS = ("_plotting_binder", "_bar_binder", "_distribution_binder", "_scatter_binder", "_heatmap_binder", "_response_binder")


def _tell_controls(ctx) -> None:
    """Once the state is back, the pages' controls and their Appearance panels read it again. A panel keeps a copy of each
    axis's preferences, which would otherwise put a request's on the figure at the person's next edit."""
    for name in _BINDERS:
        binder = ctx.widgets.get_or_none(name)
        if binder is not None:
            with swallow(f"agent plot: refresh {name}"):
                binder.refresh()
    for sidebar in (ctx.widgets.get_or_none("_export_style_sidebars") or {}).values():
        with swallow("agent plot: give an Appearance panel its own values back"):
            sidebar._resync_pref_fields()
            sidebar._resync_plot_state_segments()


def open_page(ctx, kind: str) -> None:
    """Go to the page *kind* of the dataset as it was opened: what the dataset has saved for that page is taken up on the
    first visit (``view_state.apply_pending_tab_state``)."""
    view_state._activate_tab(ctx, kind)
    view_state.apply_pending_tab_state(ctx, kind)


def make_neutral(ctx) -> list[str]:
    """Take the saved view off the pages, which leaves each setting where All-Well starts it; what was in force and is not any
    more, by name.

    The dataset's own replicate unit is kept, and so are its gates and cutoffs, which are part of the data, and the
    correction of its hours, which says when its images were taken.
    """
    channel, plot = ctx.state.channel, ctx.state.plot
    taken = [label for label, is_on in _TAKEN_OFF if is_on(plot)]
    if any(ctx.state.export_prefs.axis_prefs.values()):
        taken.append("figure and axis settings")
    restore_defaults(plot, keep=CORRECTION_FIELDS | {"use_fov_replicates", "held_for", "fc_dirty_scopes"})
    if channel.active_channel in channel.fluor_channels:
        set_active_metric(ctx, "mean_intensity")
    ctx.state.export_prefs.axis_prefs = {}
    keep = {"bar": {"tp_selections"}, "distribution": {"tp_options"}, "heatmap": {"tp_values", "active_layout_name"},
            "response": {"tp_selections"}, "scatter": set()}
    for name, kept in keep.items():
        slice_ = ctx.state.feature_slice(name)
        if slice_ is not None:
            restore_defaults(slice_, keep=frozenset(kept))
    ctx.runtime.view_state.pending = {}
    return taken
