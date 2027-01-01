"""What the app has set up that an export group takes with it: its value column, its ratios and variables, and the
control a fold change divides by.

Functions over a panel; they read ``panel._ctx`` and change nothing. ``_app_val_col_scope`` and ``_app_group_scope``
stay on the panel as one-line methods, so a test or a subclass can replace the answer for one panel."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from review.features.batch_export._common import (
    BarGroup,
)
from review.domain import thread_scoped
from review.domain.control_ref import KIND_SET
from review.domain.fold_change import resolve_control

_logger = logging.getLogger(__name__)


@contextmanager
def app_val_col_scope(panel, val_col: str):
    """Temporarily override the app's ``_active_val_col``.

    Several core helpers consult ``_active_val_col`` directly instead
    of accepting an explicit ``val_col`` parameter (e.g.
    ``_compute_rep_stats``), so a batch export that wants its
    (Channel, Property) selection to govern the figure has to swap
    the app's value for the duration of the render. Cache entries
    keyed by ``_active_val_col`` (``_stats_cache``) include the
    column in their key, so this swap doesn't pollute the cache.
    """
    # For the exporting thread only (``review.domain.thread_scoped``): the export runs on a worker while the window
    # is live, so the window must keep seeing the column the user chose. Nothing is written to the shared state,
    # so there is nothing to put back — which is also what keeps the batch's own column from staying behind on it
    # after the export, as a guarded restore once let it.
    with thread_scoped.scoped(panel._ctx.state.channel, active_val_col=val_col):
        yield


@contextmanager
def app_group_scope(panel, grp: BarGroup):
    """Temporarily make the app's selection state describe just *grp*: one
    selection per replicate-set member, plus the group's solo wells as
    single-well selections.

    The plotting-tab collectors (``collect_line_series`` /
    ``collect_bar_items`` / ``collect_scatter_data``) read
    ``app._rep_sets_active()`` / ``app._app_state.selection.selected_wells``
    (both derived from ``app._app_state.selection.selections``). Swapping
    ``selections`` for the duration lets the batch export reuse those tab
    collectors verbatim — so a batch group behaves exactly like the tab,
    honouring replicate-set aggregation inside the group. Solo wells are
    represented as single-well selections so the mode-exclusive collectors
    (rep-sets *or* raw ``selected_wells``, never both) still include them:
    ``active_replicate_sets`` treats any non-hidden selection with a loaded
    well as a rep-set, and a one-well rep-set's *mean* equals the raw
    well's, so a solo's drawn value is unchanged while pooled members get
    the tab's mean-of-per-well-means.

    Its **spread** is not the same statistic, and one path can see the
    difference: a one-well set has no cross-well spread, while the well
    itself has a within-well one. The member's own numerator is unaffected
    — ``collect_line_series_for_group`` aggregates a solo with
    ``aggregate_well`` rather than through this list — but a fold-change
    control naming that well as a **legacy bare label** is classified by
    set-before-well precedence (``fold_change.classify_control_label``) and
    so takes the pseudo-set's denominator here and the well's on the tab,
    which changes the propagated ``fold_change_<band>``. A control saved
    the way the app writes them today — a ``ControlRef`` that states its
    own kind — is immune, because ``resolve_control`` never guesses for
    one; ``tests/test_batch_export_fold_change.py`` pins that.

    The swap **replaces** the list rather than adding to it, which is what
    made a fold-change control naming a replicate set in a *different* batch
    group resolve to nothing: ``resolve_control`` finds a ``kind="set"``
    reference by scanning exactly this list, and one batch group per
    condition with the control as its own group is the normal layout. Every
    curve in the group then drew blank. So any replicate set the panel's
    control names is carried in **hidden**, which is not a trick — hiding a
    group takes it off the plot and does not stop it being usable as a
    control: ``active_replicate_sets`` skips hidden entries, so nothing
    extra is drawn, and ``resolve_control`` does not, so the control
    resolves."""
    # replaced by tests: and a guard reads this file for the call by name
    from domain.selections_format import make_selection
    sel = panel._ctx.state.selection
    # For the exporting thread only (``review.domain.thread_scoped``): the window keeps seeing, and an autosave keeps
    # writing, the user's own selections while a worker draws this group.
    used_names: set = set()
    used_ids: set = set()
    # ``name_is_verbatim`` travels with the member. This scope exists
    # so a batch group behaves exactly like the tab, and the collectors
    # it re-runs read the *rebuilt* selections through
    # ``active_replicate_sets`` — so a flag left behind here made
    # ``replicate_display_label`` relabel a variable-named group on the
    # exported figure and not on the tab's. Worse, within one export:
    # the line and bar panels read ``grp.members`` directly and kept the
    # name, so a `Dose` group came out ``10`` on one panel and
    # ``A01,A02`` on the next.
    selections = [
        make_selection(name=m.name, wells=list(m.wells), source="rep_set",
                       name_is_verbatim=getattr(m, "name_is_verbatim", False),
                       used_names=used_names, used_ids=used_ids,
                       fallback_color_idx=i)
        for i, m in enumerate(grp.members)
    ]
    for j, w in enumerate(grp.solo_wells):
        selections.append(
            make_selection(name=w, wells=[w], source="well",
                           used_names=used_names, used_ids=used_ids,
                           fallback_color_idx=len(grp.members) + j)
        )
    selections.extend(control_selections(panel,
        sel.selections, used_names, used_ids, len(selections)))
    with thread_scoped.scoped(sel, selections=selections, current_selection_id=None,
                              selected_wells=set(grp.solo_wells)):
        yield


def control_selections(panel, live_selections, used_names: set,
                        used_ids: set, color_idx: int) -> list:
    """Hidden entries for the replicate sets this panel's control names.

    Carried into the group scope so a control belonging to another batch
    group still resolves. Hidden, so nothing new is drawn. Their wells come
    from the pre-swap list: the group being scoped does not contain them,
    which is the whole problem.

    Which controls those are comes from
    :meth:`_fold_change_control_refs`, because the answer is not the same
    on every mode — see that method.
    """
    # replaced by tests: and a guard reads this file for the call by name
    from domain.selections_format import make_selection
    wanted: list[str] = []
    for ref in panel._fold_change_control_refs():
        if ref is None or getattr(ref, "kind", "") != KIND_SET:
            continue
        if ref.name not in wanted:
            wanted.append(ref.name)
    by_name = {s.get("name"): s for s in (live_selections or [])}
    out: list = []
    for i, name in enumerate(wanted):
        if name in used_names:
            continue    # the group already carries it
        src = by_name.get(name)
        if src is None:
            # Names nothing that is loaded. Left alone so the outcome
            # vocabulary reports it as unresolved rather than a synthetic
            # empty group standing in for one the user deleted.
            continue
        out.append(make_selection(
            name=name, wells=list(src.get("wells") or []), source="rep_set",
            name_is_verbatim=bool(src.get("name_is_verbatim")),
            hidden=True, used_names=used_names, used_ids=used_ids,
            fallback_color_idx=color_idx + i,
        ))
    return out


def note_unresolved_control(panel, grp) -> None:
    """Record that *grp*'s control names no loaded well, in the Per-sample control table's words. Called by a run's job
    inside the group's scope, where a replicate set the control names can be found."""
    state = panel._run_control
    if state is None or not state.vs_control_on:
        return
    refs = [state.control]
    if state.control_mode == "per_sample":
        control_map = dict(state.control_map)
        keys = [*(m.name for m in grp.members), *(w for m in grp.members for w in m.wells), *grp.solo_wells]
        refs = [control_map.get(key) for key in keys]
    missing = sorted({ref.name for ref in refs if ref is not None and not resolve_control(panel._ctx, ref)[0]})
    if missing:
        # Not ``_note_shortfall``: the figure is made, and an agent's run takes each note for one that was not.
        note = f"{grp.name}: control not found ({', '.join(missing)})"
        _logger.warning("Batch export: %s", note)
        panel._run_unresolved[grp.name] = missing


def fold_change_control_refs(self) -> list:
    """The control references this mode's export will actually normalise by.

    This panel's own, seeded from the plot tab at construction and never
    written back, because a batch job must not follow the live figure — and
    the panel's Control combo is what edits it.

    A mode with **no** fold-change controls of its own overrides this. Its
    collector reads the shared state live, so this snapshot is not what its
    export normalises by: taken at construction, a control the user set on
    the plotting band *after* opening the mode would be missing from the
    list, its replicate set would never be carried into the group scope,
    and ``resolve_control_wells`` — which scans exactly that scope — would
    find nothing. The figure then comes out empty under a y axis reading
    "÷ DMSO", while the plotting tab draws the same group correctly.
    """
    state = self._run_control
    if state is None:
        return [self._fc_control, *(self._fc_control_map or {}).values()]
    return [state.control, *dict(state.control_map).values()]
