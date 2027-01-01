"""Put the dataset's cell gating on screen and keep ``pipeline_info.json`` up to date with it.

``review.persistence.cell_gating`` reads and writes the block and the typed slice. What follows from a read or a
refused write (the Cell Gating tab's widgets, the gating pass, the status line) is done here.
"""

from __future__ import annotations

import logging

from core.safe import swallow
from review.core.channel_state_controller import ensure_cell_gating_tab_built, refresh_thresh_frac_quick_edit
from review.core.selection_controller import invalidate_stats_cache
from review.data.fov_selection import apply_fov_selection_to_cache
from review.domain.gating_state import (
    CELL_GATING_KEY, CUTOFF_BANKS, gating_block_of, pipeline_info_available, read_gating_params, read_sidecar,
    save_gating_to_pipeline_info,
)
from review.persistence import keep_copy
from review.persistence.cell_gating import (
    CANNOT_BE_READ, SAVED_AGAIN, live_block, note_sidecar_block, sidecar_cannot_be_read, usable_block,
    write_gating_block_to_slice,
)
from review.persistence.registry import say_not_saved

_logger = logging.getLogger("review")

#: Said when a save keeps gates a saved plot had taken out of the window.
OWN_GATES_KEPT = "The dataset's own gates that the saved plot did not have are kept, and used by nothing: {}."


def save_to_pipeline_info(ctx) -> bool:
    """Persist non-default cell gating params to pipeline_info.json.

    Called from the Cell Gating tab whenever the user edits a value. Silently
    no-ops when no data directory is loaded or the dataset never had a sidecar.
    A write that does not land is said on screen, and again after the gating
    pass the edit starts, and the slice is kept until one does.

    Epic-cellgating: fully ``ctx``-native. Both the gate *values* (R6:
    ``fluor_gates`` / ``thresh_frac_on``) and the scatter-gate *config*
    (``scatter_gates`` + use-flags + per-layer gate selections) live on the
    typed ``ctx.state.cell_gating`` slice, so nothing is read off the god-object.
    ``fluor_gates`` is snapshotted via the core accessor (which iterates the
    fluor channels and applies the 0.0 default), matching the historical block —
    ratio entries stay out of ``fluor_gates`` exactly as before.

    Returns True when the save was **refused** because the sidecar's block changed under Review (see
    :func:`_sidecar_moved_under_review`); the caller must then not apply the edit it was saving. A sidecar that cannot
    be read changes nothing on screen: the edit is applied, :data:`CANNOT_BE_READ` says it is not saved, and the next
    save that lands writes it with everything else.
    """
    state = ctx.state
    if not state.dataset.data_dir:
        return False
    present, data = read_sidecar(state.dataset.data_dir)
    if sidecar_cannot_be_read(ctx, present, data):
        state.cell_gating.unsaved = True
        state.cell_gating.sidecar_present |= present
        state.cell_gating.notice_after_pass = CANNOT_BE_READ
        ctx.notify.set_status(CANNOT_BE_READ)
        ctx.notify.toast(CANNOT_BE_READ, kind="error", msec=8000)
        return False
    if _sidecar_moved_under_review(ctx, gating_block_of(data)):
        return True

    _take_back_own_gates(ctx)
    # What was not read when the dataset was opened is replaced only once the file has been kept.
    if not keep_copy.may_replace_block(ctx, state.dataset.data_dir, CELL_GATING_KEY):
        state.cell_gating.unsaved = True
        return False
    written = save_gating_to_pipeline_info(state.dataset.data_dir, live_block(ctx),
                                           record=keep_copy.record_of(state.dataset))
    if written is None and (state.cell_gating.sidecar_present or pipeline_info_available(state.dataset.data_dir)):
        state.cell_gating.unsaved = True
        state.cell_gating.notice_after_pass = say_not_saved(
            ctx, "cell gating", "pipeline_info.json refused the update; see the log")
        return False
    note_sidecar_block(ctx)
    if keep_copy.block_is_noted(state.dataset, CELL_GATING_KEY):
        keep_copy.wrote_block(state.dataset, CELL_GATING_KEY, read_gating_params(state.dataset.data_dir))
    # A save that lands is the user's edit against the values now on disk, so the refusal notice is out of date.
    state.cell_gating.notice_after_pass = None
    if state.cell_gating.unsaved:
        state.cell_gating.unsaved = False
        # The pass the edit starts writes its own lines, so this one is posted again when it ends.
        state.cell_gating.notice_after_pass = SAVED_AGAIN
        ctx.notify.set_status(SAVED_AGAIN)
    return False


def reread(ctx) -> None:
    """Take the sidecar's block into a slice the caller has cleared, without starting a gating pass or writing anything."""
    block = read_gating_params(ctx.state.dataset.data_dir) or {}
    note_sidecar_block(ctx, block)
    write_gating_block_to_slice(ctx.state.cell_gating, block)
    runtime = getattr(ctx.runtime, "cell_gating", None)
    if runtime is not None and runtime.fluor_gate_edits is not None:
        _mirror_gating_to_widgets(ctx)


SIDECAR_MOVED_NOTICE = (
    "This dataset's cell gating changed on disk after it was opened here. Review now shows the saved values and "
    "your last edit was not saved; make it again if you still want it."
)


#: The same, when earlier changes that had not been saved are replaced as well.
MOVED_AFTER_UNSAVED = (
    "This dataset's cell gating changed on disk after it was opened here. Review now shows the saved values. Your last "
    "edit, and earlier changes that had not been saved, are not among them; make them again if you still want them."
)


def set_own_gates_aside(ctx) -> None:
    """Hold the drawn gates of the dataset's file that the window no longer has, for the next save to keep.

    Called once a saved plot has put its own gates in the window. The figure is then drawn with those alone, as it was
    saved, while a save writes every gate of the window over the file's."""
    cg = ctx.state.cell_gating
    own = (cg.sidecar_seen or {}).get("scatter_gates") or []
    own = usable_block({"scatter_gates": own})[0].get("scatter_gates", [])
    cg.own_gates_aside = [dict(g) for g in own if g not in cg.scatter_gates]


def _take_back_own_gates(ctx) -> None:
    """Put the gates :func:`set_own_gates_aside` holds back among the window's, used by nothing, and say so.

    A layer that uses "every gate" uses those it had, by name, so that no cell's verdict moves. A gate whose name a gate
    of the plot has as well gets a number after it."""
    cg = ctx.state.cell_gating
    aside, cg.own_gates_aside = cg.own_gates_aside, []
    if not aside:
        return
    names = {str(g.get("name")) for g in cg.scatter_gates}
    if cg.use_scatter_gates and cg.gating_choices is None:
        cg.gating_choices = set(names)
    if cg.use_scatter_thresh and cg.thresh_choices is None:
        cg.thresh_choices = set(names)
    back = []
    for gate in aside:
        name, n = str(gate.get("name")), 2
        while name in names:
            name, n = f"{gate.get('name')} ({n})", n + 1
        names.add(name)
        back.append({**gate, "name": name})
    cg.scatter_gates = [*cg.scatter_gates, *back]
    ctx.notify.set_status(OWN_GATES_KEPT.format(", ".join(g["name"] for g in back)))
    for told in (ctx.runtime.scatter.gate_count_cb, ctx.runtime.scatter.gates_changed_cb):
        if callable(told):
            with swallow("cell gating: show the dataset's own gates again"):
                told()


def _sidecar_moved_under_review(ctx, block: dict | None) -> bool:
    """Whether the sidecar's ``cell_gating`` block is no longer the one Review holds, and if so, take it in.

    A save writes the whole block from the live slice. After an Analyze run that finished without handing the
    dataset to Review (it failed, was suspended, or the window never reloaded), the file carries the run's
    thresholds, automatic records and Z stamp while the slice still holds the ones from before, so the save would put
    the old values back and — their automatic records gone — make them the user's. So the file is compared with the
    block Review last read or wrote; when it differs, the block is re-read into the slice, nothing is written, and the
    status line says so. The edit that triggered the save is not kept: it was made against thresholds that no longer
    stand, and the user sees the run's values and decides again.
    """
    cg = ctx.state.cell_gating
    if cg.sidecar_seen is None:
        return False
    on_disk = block or {}
    if on_disk == cg.sidecar_seen:
        return False
    _logger.info("cell_gating in %s changed since Review read it; re-reading it instead of saving over it",
                 ctx.state.dataset.data_dir)
    # Recorded before the restore, from the block the restore applies: the restore kicks a gating pass whose own
    # status lines would otherwise race this, and a second read could see a newer file than the one applied.
    note_sidecar_block(ctx, on_disk)
    restore_gating_block(ctx, on_disk)
    notice = MOVED_AFTER_UNSAVED if cg.unsaved else SIDECAR_MOVED_NOTICE
    cg.unsaved = False
    if lost := usable_block(on_disk)[1]:
        notice += f" Not read from the file: {'; '.join(lost)}."
    ctx.notify.set_status(notice)
    # The pass the restore kicks overwrites the status line ("Applying cell gating", "Cell gating applied."), so the
    # notice is posted again when that pass ends (``_cell_gating_on_finished`` / ``_cell_gating_on_failed``).
    cg.notice_after_pass = notice
    return True


def load_from_pipeline_info(ctx) -> bool:
    """Apply any saved cell_gating block in pipeline_info.json.

    Returns True when a block was found and applied. The gate values + scatter
    config are written to the typed ``ctx.state.cell_gating`` slice (the source
    of truth); the (lazily-built) Cell Gating tab is then materialized and its
    widgets are seeded from the slice.

    Epic-cellgating: fully ``ctx``-native. The scatter-gate config joins the
    R6 gate values on ``ctx.state.cell_gating``, so persistence writes typed
    state directly. The lazy-tab force-build is delegated to the core seam
    ``ensure_cell_gating_tab_built`` (persistence never names the god-object nor
    imports ``AppRuntime``); the widget mirror is a ``ctx``-native feature call.
    """
    state = ctx.state
    if not state.dataset.data_dir:
        return False
    cg = state.cell_gating
    # The slice is kept as it is while it holds changes the file does not, and, once a block has been read, while the
    # file cannot be: this is called again on a change of channel.
    block = None
    if not cg.unsaved:
        present, data = read_sidecar(state.dataset.data_dir)
        if cg.sidecar_seen is None or not sidecar_cannot_be_read(ctx, present, data):
            block = gating_block_of(data)
            note_sidecar_block(ctx, block)
            if data is not None:
                keep_copy.note_block_read(state, CELL_GATING_KEY, got=True)
    if not block:
        # A tab built for an earlier dataset still shows that one's cutoffs, and a commit reads every field back.
        runtime = getattr(getattr(ctx, "runtime", None), "cell_gating", None)
        if runtime is not None and runtime.fluor_gate_edits is not None:
            _mirror_gating_to_widgets(ctx)
        return False
    return apply_gating_block(ctx, block)


def apply_gating_block(ctx, block) -> bool:
    """Apply a ``cell_gating`` *block* (as produced by ``build_gating_block``)
    onto the live ``ctx.state.cell_gating`` slice + Cell Gating tab widgets.

    Extracted from :func:`load_from_pipeline_info` so both the sidecar load path
    AND Saved-Plots restore can re-apply the same gating state (gate values +
    scatter-gate config) from an in-memory block, not just the on-disk sidecar.
    Returns True when the block was applied (the tab materialised + widgets
    mirrored); False for an empty block or when the tab could not be built.

    Note: this seeds the typed slice + widgets but does NOT reset pre-existing
    slice values and does NOT run the gating worker — the sidecar-load path
    applies it onto a freshly-cleared slice and recomputes the Included
    population separately (``_kick_off_gating_after_load``). Saved-Plots restore
    wants a reset + a worker kick, so it uses :func:`restore_gating_block`.
    """
    if not isinstance(block, dict) or not block:
        return False
    previous = _fov_selection_of(ctx)
    applied = write_gating_block_to_slice(ctx.state.cell_gating, block)
    changed = _reproject_fov_selection(ctx, previous)
    if not _mirror_gating_to_widgets(ctx):
        return False
    if changed:
        _reread_cell_gating_cdfs(ctx)
    return applied


def clear_from_pipeline_info(ctx) -> bool:
    """Reset the live gating slice and drop the sidecar's ``cell_gating`` block.

    The title bar's "Reset all saved state" action deletes ``persistence.json``,
    but the fluorescence gates, the ThreshFracOn / ThreshCountOn cutoffs, and
    the drawn scatter gates are not stored there — they live in ``pipeline_info.json`` so they
    travel with the dataset. Deleting the one file therefore left every gate in
    place, and the reload restored them from the sidecar as if nothing had
    happened. This clears both halves: the slice first (so nothing in the reload
    can write the old values back), then the sidecar block. Pipeline-owned keys
    in the sidecar are untouched.

    Returns ``False`` when the saved block could not be removed, so it is still in the file.
    """
    restore_gating_block(ctx, {})
    data_dir = ctx.state.dataset.data_dir
    if not data_dir:
        return True
    if not keep_copy.may_replace_block(ctx, data_dir, CELL_GATING_KEY):
        return False
    # An empty block removes the key outright — see save_gating_to_pipeline_info.
    if save_gating_to_pipeline_info(data_dir, {}) is None:
        present, data = read_sidecar(data_dir)
        if present and (data is None or gating_block_of(data) is not None):
            return False
    note_sidecar_block(ctx)
    ctx.state.cell_gating.notice_after_pass = None
    ctx.state.cell_gating.unsaved = False
    return True


def restore_gating_block(ctx, block) -> None:
    """Reset the live gating slice to defaults, apply *block*, and recompute the
    Included population (kicks the gating worker).

    Saved-Plots restore uses this so a restored plot recreates the EXACT gated
    population behind the saved figure: the reset clears any gate the user added
    after saving (``build_gating_block`` / the block only carry non-default
    values), and the worker kick refreshes the Included flags every plot reads.
    Best-effort — a missing / empty / all-default block still resets + refreshes.

    A block may say ``"starting_cutoffs": false``, which no sidecar does: the figure was drawn with a channel that has no
    saved ON cutoff cut nowhere (an agent's earlier figures), so it is redrawn that way. A block that does not say is a figure of
    the app's own, which starts such a channel at its default.
    """
    cg = ctx.state.cell_gating
    starting = not (isinstance(block, dict) and block.get("starting_cutoffs") is False)
    if not starting:
        # Building the page writes the starting value into the slice for every channel, so it comes before the clear.
        ensure_cell_gating_tab_built(ctx)
    cg.starting_cutoffs = starting
    previous = _fov_selection_of(ctx)
    cg.fluor_gates.clear()
    for bank in CUTOFF_BANKS:
        getattr(cg, bank.values_attr).clear()
    cg.own_cutoffs.clear()
    cg.scatter_gates = []
    cg.own_gates_aside = []
    cg.use_scatter_gates = False
    cg.use_scatter_thresh = False
    cg.gating_choices = None
    cg.thresh_choices = None
    cg.fov_selection = None
    # The pass this kicks records its own configuration when it starts; until
    # then a well read from disk must not be re-gated with the one just cleared.
    cg.applied_gating = None
    if isinstance(block, dict) and block:
        write_gating_block_to_slice(cg, block)
    changed = _reproject_fov_selection(ctx, previous)
    _mirror_gating_to_widgets(ctx, run_worker=True)
    if changed:
        _reread_cell_gating_cdfs(ctx)


def _fov_selection_of(ctx) -> frozenset | None:
    """The live FOV selection as a comparable value (``None`` = every field)."""
    selection = getattr(ctx.state.cell_gating, "fov_selection", None)
    return None if selection is None else frozenset(selection)


def _reproject_fov_selection(ctx, previous) -> bool:
    """Project the just-written FOV selection onto the frames already cached,
    if it differs from *previous*. Returns whether it did.

    The other gating values reach the frames through the gating pass this
    module's callers start; the FOV selection is its own verdict layer
    (``FOV_Pass``), so without this the wells cached before the block was read
    would go on counting every field until something else re-projected them.

    Nothing is done when the selection did not change — which is every dataset
    load whose block carries no selection, and every saved-plot restore drawn
    under the selection already live. Re-projecting then would rewrite nothing
    and still throw away every memoised statistic and population on the plate.
    """
    if _fov_selection_of(ctx) == previous:
        return False
    apply_fov_selection_to_cache(ctx, None)
    # A context with no statistics cache (a persistence-only test context) has
    # nothing derived from the frames to throw away.
    if getattr(ctx.state, "stats_cache", None) is not None:
        invalidate_stats_cache(ctx)
    return True


def _reread_cell_gating_cdfs(ctx) -> None:
    """Re-read the Cell Gating CDFs after the FOV selection changed under them.

    They are drawn from the first frame of the first *kept* field, so a restored
    or loaded selection moves them exactly as an edit on the picker does
    (``controller.apply_fov_selection_with_progress`` re-reads them too). Without this they kept
    showing the previous selection's field, and a threshold set from them was
    set against cells no calculation used. A no-op until the tab is built; during
    a dataset load the reading is owed to the end of the load, as always.
    """
    features = getattr(ctx, "features", None)
    if features is None:
        return
    with swallow("re-read the Cell Gating CDFs after the FOV selection changed"):
        features.call("cell_gating.load_cell_areas", ctx)


def _mirror_gating_to_widgets(ctx, *, run_worker: bool = False) -> bool:
    """Materialize the lazily-built Cell Gating tab and mirror the typed slice
    onto its widgets. When *run_worker*, also kick the gating worker so the
    Included population is recomputed. Returns False when the tab can't be built.
    """
    # Materialize the lazily-built tab (the one app-bound step) so its
    # QLineEdits + checkboxes exist, then mirror the typed slice onto them.
    if not ensure_cell_gating_tab_built(ctx):
        return False
    ctx.features.call("cell_gating.apply_persisted_state", ctx)

    # Mirror the just-loaded value into Plotting's band quick-edit so it
    # shows the persisted threshold on load (guarded; no-op before it's built).
    refresh_thresh_frac_quick_edit(ctx)

    if run_worker:
        ctx.features.call("cell_gating.start_worker", ctx)
    return True
