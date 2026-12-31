"""Cell-gating threshold persistence (within ``pipeline_info.json``)."""

from __future__ import annotations

import logging

from core.safe import swallow
from review.persistence.registry import say_not_saved

_logger = logging.getLogger("review")

#: Said when a save keeps gates a saved plot had taken out of the window.
OWN_GATES_KEPT = "The dataset's own gates that the saved plot did not have are kept, and used by nothing: {}."


def save_to_pipeline_info(ctx) -> bool:
    """Persist non-default cell gating params to pipeline_info.json.

    Called from the Cell Gating tab whenever the user edits a value. Silently
    no-ops when no data directory is loaded or the sidecar is missing. A sidecar
    that is there and refuses the write (unreadable, unwritable) is said on
    screen, and again after the gating pass the edit starts.

    Epic-cellgating: fully ``ctx``-native. Both the gate *values* (R6:
    ``fluor_gates`` / ``thresh_frac_on``) and the scatter-gate *config*
    (``scatter_gates`` + use-flags + per-layer gate selections) live on the
    typed ``ctx.state.cell_gating`` slice, so nothing is read off the god-object.
    ``fluor_gates`` is snapshotted via the core accessor (which iterates the
    fluor channels and applies the 0.0 default), matching the historical block —
    ratio entries stay out of ``fluor_gates`` exactly as before.

    Returns True when the save was **refused** because the sidecar's block changed under Review (see
    :func:`_sidecar_moved_under_review`); the caller must then not apply the edit it was saving.
    """
    state = ctx.state
    if not state.dataset.data_dir:
        return False
    if _sidecar_moved_under_review(ctx):
        return True
    from review.domain.gating_state import pipeline_info_available, save_gating_to_pipeline_info

    _take_back_own_gates(ctx)
    written = save_gating_to_pipeline_info(state.dataset.data_dir, live_block(ctx))
    if written is None and pipeline_info_available(state.dataset.data_dir):
        state.cell_gating.notice_after_pass = say_not_saved(
            ctx, "cell gating", "pipeline_info.json refused the update; see the log")
        return False
    _note_sidecar_block(ctx)
    # A save that lands is the user's edit against the values now on disk, so the refusal notice is out of date.
    state.cell_gating.notice_after_pass = None
    return False


def live_block(ctx) -> dict:
    """The ``cell_gating`` block of the live slice, as a save writes it; empty with everything at its default."""
    from review.core.channel_state_controller import (
        stored_fluor_gates,
        seg_channel_token_of,
    )
    from review.domain.gating_state import (
        build_gating_block,
        count_cutoff_values,
    )
    cg = ctx.state.cell_gating

    def _sorted_or_none(s):
        return None if s is None else sorted(s)

    return build_gating_block(
        stored_fluor_gates(ctx),
        # ``thresh_frac_on`` carries every non-default Cell Gating row (fluor
        # channels + ``ratio:<name>`` keys); ``build_gating_block`` drops any at
        # the default that nobody set (``own_cutoffs``).
        dict(cg.thresh_frac_on),
        scatter_gates=cg.scatter_gates or None,
        use_scatter_gates=cg.use_scatter_gates,
        scatter_gate_choices_gating=_sorted_or_none(cg.gating_choices),
        scatter_gate_choices_thresh=_sorted_or_none(cg.thresh_choices),
        use_scatter_thresh=cg.use_scatter_thresh,
        # The nuclear channel's ThreshFracOn default differs from the readout
        # default, so the block builder needs to know which channel it is to
        # diff each value against the right one.
        seg_channel_token=seg_channel_token_of(ctx),
        fov_selection=_sorted_or_none(cg.fov_selection),
        own_cutoffs=cg.own_cutoffs,
        # Each count cutoff bank (the voxel count's, the 3-D spot count's) is its own keyword and its own sidecar row.
        **count_cutoff_values(cg),
    )


def reread(ctx) -> None:
    """Take the sidecar's block into a slice the caller has cleared, without starting a gating pass or writing anything."""
    from review.domain.gating_state import read_gating_params

    block = read_gating_params(ctx.state.dataset.data_dir) or {}
    _note_sidecar_block(ctx, block)
    _write_gating_block_to_slice(ctx.state.cell_gating, block)
    runtime = getattr(ctx.runtime, "cell_gating", None)
    if runtime is not None and runtime.fluor_gate_edits is not None:
        _mirror_gating_to_widgets(ctx)


SIDECAR_MOVED_NOTICE = (
    "This dataset's cell gating changed on disk after it was opened here. Review now shows the saved values and "
    "your last edit was not saved; make it again if you still want it."
)


def set_own_gates_aside(ctx) -> None:
    """Hold the drawn gates of the dataset's file that the window no longer has, for the next save to keep.

    Called once a saved plot has put its own gates in the window. The figure is then drawn with those alone, as it was
    saved, while a save writes every gate of the window over the file's."""
    cg = ctx.state.cell_gating
    own = (cg.sidecar_seen or {}).get("scatter_gates") or []
    cg.own_gates_aside = [dict(g) for g in own if isinstance(g, dict) and g not in cg.scatter_gates]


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


def _note_sidecar_block(ctx, block: dict | None = None) -> None:
    """Record the sidecar's ``cell_gating`` block as Review now holds it (see ``CellGatingState.sidecar_seen``).

    *block* is the block the caller has just read and is about to apply; passing it records exactly that block, so no
    second read can see a file a run rewrote in between. Without it the file is read here (after Review's own write).
    """
    import copy
    from review.domain.gating_state import read_gating_params

    if block is None:
        block = read_gating_params(ctx.state.dataset.data_dir)
    ctx.state.cell_gating.sidecar_seen = copy.deepcopy(block or {})


def _sidecar_moved_under_review(ctx) -> bool:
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
    from review.domain.gating_state import read_gating_params

    on_disk = read_gating_params(ctx.state.dataset.data_dir) or {}
    if on_disk == cg.sidecar_seen:
        return False
    _logger.info("cell_gating in %s changed since Review read it; re-reading it instead of saving over it",
                 ctx.state.dataset.data_dir)
    # Recorded before the restore, from the block the restore applies: the restore kicks a gating pass whose own
    # status lines would otherwise race this, and a second read could see a newer file than the one applied.
    _note_sidecar_block(ctx, on_disk)
    restore_gating_block(ctx, on_disk)
    ctx.notify.set_status(SIDECAR_MOVED_NOTICE)
    # The pass the restore kicks overwrites the status line ("Applying cell gating", "Cell gating applied."), so the
    # notice is posted again when that pass ends (``_cell_gating_on_finished`` / ``_cell_gating_on_failed``).
    cg.notice_after_pass = SIDECAR_MOVED_NOTICE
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
    from review.domain.gating_state import read_gating_params
    block = read_gating_params(state.dataset.data_dir)
    _note_sidecar_block(ctx, block)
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
    applied = _write_gating_block_to_slice(ctx.state.cell_gating, block)
    changed = _reproject_fov_selection(ctx, previous)
    if not _mirror_gating_to_widgets(ctx):
        return False
    if changed:
        _reread_cell_gating_cdfs(ctx)
    return applied


def clear_from_pipeline_info(ctx) -> None:
    """Reset the live gating slice and drop the sidecar's ``cell_gating`` block.

    The title bar's "Reset all saved state" action deletes ``persistence.json``,
    but the fluorescence gates, the ThreshFracOn / ThreshCountOn cutoffs, and
    the drawn scatter gates are not stored there — they live in ``pipeline_info.json`` so they
    travel with the dataset. Deleting the one file therefore left every gate in
    place, and the reload restored them from the sidecar as if nothing had
    happened. This clears both halves: the slice first (so nothing in the reload
    can write the old values back), then the sidecar block. Pipeline-owned keys
    in the sidecar are untouched.
    """
    from review.domain.gating_state import save_gating_to_pipeline_info

    restore_gating_block(ctx, {})
    data_dir = ctx.state.dataset.data_dir
    if data_dir:
        # An empty block removes the key outright — see save_gating_to_pipeline_info.
        save_gating_to_pipeline_info(data_dir, {})
        _note_sidecar_block(ctx)
        ctx.state.cell_gating.notice_after_pass = None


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
    from review.domain.gating_state import CUTOFF_BANKS
    cg = ctx.state.cell_gating
    starting = not (isinstance(block, dict) and block.get("starting_cutoffs") is False)
    if not starting:
        # Building the page writes the starting value into the slice for every channel, so it comes before the clear.
        from review.core.channel_state_controller import ensure_cell_gating_tab_built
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
        _write_gating_block_to_slice(cg, block)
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
    from review.core.selection_controller import invalidate_stats_cache
    from review.data.fov_selection import apply_fov_selection_to_cache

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
    from core.safe import swallow

    features = getattr(ctx, "features", None)
    if features is None:
        return
    with swallow("re-read the Cell Gating CDFs after the FOV selection changed"):
        features.call("cell_gating.load_cell_areas", ctx)


def _write_gating_block_to_slice(cg, block: dict) -> bool:
    """Write a gating *block*'s gate values + scatter-gate config onto the typed
    ``CellGatingState`` slice *cg*. Pure state mutation — no widgets, no worker.

    R6 + Epic-cellgating: the typed slice is the source of truth. Additive for
    ``fluor_gates`` / ``thresh_frac_on`` / ``thresh_count_on`` / ``thresh_spots3d_on`` (only keys the
    block carries are written); callers wanting a clean reset clear the dicts
    first.
    """
    from review.domain.gating_state import CUTOFF_BANKS, FRAC_BANK, SET_AT_START_KEY
    # ``cell_area_threshold`` is retired from this block — the QC layer now owns
    # cell-area gating and migrates any legacy value (see QCParams.from_pipeline_info).
    applied = False
    fluor_gates = block.get("fluor_gates") or {}
    if isinstance(fluor_gates, dict):
        for ch, val in fluor_gates.items():
            try:
                fval = float(val)
            except (ValueError, TypeError):
                continue
            cg.fluor_gates[str(ch)] = fval
            applied = True

    # Each ON-cutoff bank reads alike. A bank's row is absent from every sidecar written before it existed (the count
    # cutoff, then the 3-D spot cutoff, arrived later); nothing to migrate: the bank's default then applies.
    for bank in CUTOFF_BANKS:
        stored = block.get(bank.values_attr) or {}
        if isinstance(stored, dict):
            for ch, val in stored.items():
                try:
                    fval = float(val)
                except (ValueError, TypeError):
                    continue
                getattr(cg, bank.values_attr)[str(ch)] = fval
                if bank is FRAC_BANK and ch in (block.get(SET_AT_START_KEY) or ()):
                    cg.own_cutoffs.add(str(ch))
                applied = True

    # Restore the scatter-gate inclusion / thresholding config. The gates already
    # carry their axis columns, so they are usable straight from the sidecar.
    scatter_gates = block.get("scatter_gates")
    if isinstance(scatter_gates, list) and scatter_gates:
        cg.scatter_gates = [dict(g) for g in scatter_gates if isinstance(g, dict)]
        applied = True
    cg.use_scatter_gates = bool(block.get("use_scatter_gates", False))
    cg.use_scatter_thresh = bool(block.get("use_scatter_thresh", False))
    # Per-layer gate selections: a list of names, or absent ⇒ None (all).
    # Migration of older single-selection schemas: ``scatter_gate_choices`` (one
    # combined list) and ``scatter_gate_choice`` (one name) both seed BOTH layers.
    def _legacy_selection():
        if "scatter_gate_choices" in block and isinstance(block["scatter_gate_choices"], list):
            return set(str(n) for n in block["scatter_gate_choices"])
        legacy = block.get("scatter_gate_choice")
        return {str(legacy)} if legacy else None
    for key, attr in (
        ("scatter_gate_choices_gating", "gating_choices"),
        ("scatter_gate_choices_thresh", "thresh_choices"),
    ):
        if key in block:
            sel = block.get(key)
            setattr(cg, attr, set(str(n) for n in sel) if isinstance(sel, list) else None)
        else:
            setattr(cg, attr, _legacy_selection())
    # The fields of view every calculation is restricted to; absent ⇒ every
    # field. Set (rather than merged) because a selection is one decision.
    sel = block.get("fov_selection")
    cg.fov_selection = {str(f) for f in sel} if isinstance(sel, list) else None
    if cg.fov_selection is not None:
        applied = True
    return applied


def _mirror_gating_to_widgets(ctx, *, run_worker: bool = False) -> bool:
    """Materialize the lazily-built Cell Gating tab and mirror the typed slice
    onto its widgets. When *run_worker*, also kick the gating worker so the
    Included population is recomputed. Returns False when the tab can't be built.
    """
    # Materialize the lazily-built tab (core seam; the one app-bound step) so its
    # QLineEdits + checkboxes exist, then mirror the typed slice onto them.
    from review.core.channel_state_controller import (
        ensure_cell_gating_tab_built,
        refresh_thresh_frac_quick_edit,
    )
    if not ensure_cell_gating_tab_built(ctx):
        return False
    from review.features.home.cell_gating.controller import (
        cell_gating_apply_persisted_state,
        cell_gating_start_gating_worker,
    )
    cell_gating_apply_persisted_state(ctx)

    # Mirror the just-loaded value into Plotting's band quick-edit so it
    # shows the persisted threshold on load (guarded; no-op before it's built).
    refresh_thresh_frac_quick_edit(ctx)

    if run_worker:
        cell_gating_start_gating_worker(ctx)
    return True
