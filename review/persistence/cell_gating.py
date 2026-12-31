"""Cell-gating threshold persistence (within ``pipeline_info.json``)."""

from __future__ import annotations

import logging

from core.safe import swallow
from review.domain.gating_state import (
    CELL_GATING_KEY,
    CUTOFF_BANKS,
    SET_AT_START_KEY,
    gating_block_of,
    pipeline_info_available,
    read_gating_params,
    read_sidecar,
    save_gating_to_pipeline_info,
)
from review.persistence._doc import Dropped
from review.persistence.registry import say_not_saved

_logger = logging.getLogger("review")

#: Said when a save keeps gates a saved plot had taken out of the window.
OWN_GATES_KEPT = "The dataset's own gates that the saved plot did not have are kept, and used by nothing: {}."

#: Said by a save that finds the sidecar missing or unreadable, and again after each gating pass while that lasts.
CANNOT_BE_READ = ("pipeline_info.json is missing or cannot be read, so changes to gates and cutoffs are on screen only "
                  "and are not saved.")
#: Said after a gating pass in its place once the file can be read and nothing has been saved yet.
NOT_YET_SAVED = "Changes to gates and cutoffs are not saved yet; your next change of gating tries to save them."
#: Said by the first save that lands after one that did not, and once more when its gating pass ends.
SAVED_AGAIN = "The gates and cutoffs on screen are saved to pipeline_info.json again."


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _gate(value) -> bool:
    """A box with its four bounds; the columns it was drawn on are names, or absent in a gate of an early version."""
    return (isinstance(value, dict) and all(_number(value.get(k)) for k in ("x0", "x1", "y0", "y1"))
            and all(isinstance(value.get(k), str | None) for k in ("x_col", "y_col")))


def _name(value) -> bool:
    return isinstance(value, str)


def _field(value) -> bool:
    return isinstance(value, str) or _number(value)


#: The block's per-channel tables of numbers, its lists and its switches: the key, and the name on screen.
_TABLES = (("fluor_gates", "FluorGating floors"), *((bank.values_attr, bank.label) for bank in CUTOFF_BANKS))
_LISTS = (("scatter_gates", "scatter gates", _gate, "gate"),
          ("scatter_gate_choices_gating", "gates chosen for inclusion", _name, "name"),
          ("scatter_gate_choices_thresh", "gates chosen for thresholding", _name, "name"),
          ("fov_selection", "fields of view", _field, "label"))
_SWITCHES = (("use_scatter_gates", "the scatter-gate inclusion switch"),
             ("use_scatter_thresh", "the scatter-gate thresholding switch"))


def usable_block(block: dict) -> tuple[dict, list[str]]:
    """*block* without what cannot be used of it, and each thing left out by its name on screen.

    A value of the wrong type is left unset, never converted. ``null`` for a whole entry is an entry that is not there.
    A list with nothing usable in it is left out too: an empty selection of fields would keep no field at all.
    """
    kept, lost = dict(block), []

    def _left_out(key: str, name: str) -> None:
        del kept[key]
        lost.append(name)

    for key, name in _TABLES:
        table = block.get(key)
        if isinstance(table, dict):
            kept[key] = {ch: value for ch, value in table.items() if _number(value)}
            if bad := len(table) - len(kept[key]):
                lost.append(Dropped(bad, len(table), "value").text(name))
        elif table is not None:
            _left_out(key, name)
    for key, name, usable, noun in _LISTS:
        entries = block.get(key)
        if isinstance(entries, list):
            kept[key] = [entry for entry in entries if usable(entry)]
            if bad := len(entries) - len(kept[key]):
                said = Dropped(bad, len(entries), noun).text(name)
                if kept[key]:
                    lost.append(said)
                else:
                    _left_out(key, said)
        elif entries is not None:
            _left_out(key, name)
    for key, name in _SWITCHES:
        if not isinstance(block.get(key), bool | None):
            _left_out(key, name)
    if not isinstance(block.get(SET_AT_START_KEY), list | None):
        _left_out(SET_AT_START_KEY, "which ON cutoffs were set by hand")
    return kept, lost


def unusable_entries(data_dir) -> list[str]:
    """What of the dataset's saved gating cannot be used, for a load's report."""
    return usable_block(read_gating_params(data_dir) or {})[1]


def _sidecar_cannot_be_read(ctx, present: bool, data: dict | None) -> bool:
    """Whether what :func:`read_sidecar` found cannot be compared with the block Review holds: a file that cannot be
    parsed, one that this dataset had and is gone, or, after a block was read from it, something else in its place."""
    cg = ctx.state.cell_gating
    if data is None:
        return present or cg.sidecar_present
    block = data.get(CELL_GATING_KEY)
    return bool(cg.sidecar_seen) and block is not None and not isinstance(block, dict)


def owed_notice(ctx) -> str | None:
    """The gating notice to show as a pass ends, brought up to date with the file.

    :data:`SAVED_AGAIN` is said once. :data:`CANNOT_BE_READ` gives way to :data:`NOT_YET_SAVED` when the file has
    been repaired, and back when it breaks again."""
    cg = ctx.state.cell_gating
    notice = cg.notice_after_pass
    if notice == SAVED_AGAIN:
        cg.notice_after_pass = None
    elif notice in (CANNOT_BE_READ, NOT_YET_SAVED):
        cannot = _sidecar_cannot_be_read(ctx, *read_sidecar(ctx.state.dataset.data_dir))
        cg.notice_after_pass = notice = CANNOT_BE_READ if cannot else NOT_YET_SAVED
    return notice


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
    if _sidecar_cannot_be_read(ctx, present, data):
        state.cell_gating.unsaved = True
        state.cell_gating.sidecar_present |= present
        state.cell_gating.notice_after_pass = CANNOT_BE_READ
        ctx.notify.set_status(CANNOT_BE_READ)
        ctx.notify.toast(CANNOT_BE_READ, kind="error", msec=8000)
        return False
    if _sidecar_moved_under_review(ctx, gating_block_of(data)):
        return True

    _take_back_own_gates(ctx)
    written = save_gating_to_pipeline_info(state.dataset.data_dir, live_block(ctx))
    if written is None and (state.cell_gating.sidecar_present or pipeline_info_available(state.dataset.data_dir)):
        state.cell_gating.unsaved = True
        state.cell_gating.notice_after_pass = say_not_saved(
            ctx, "cell gating", "pipeline_info.json refused the update; see the log")
        return False
    _note_sidecar_block(ctx)
    # A save that lands is the user's edit against the values now on disk, so the refusal notice is out of date.
    state.cell_gating.notice_after_pass = None
    if state.cell_gating.unsaved:
        state.cell_gating.unsaved = False
        # The pass the edit starts writes its own lines, so this one is posted again when it ends.
        state.cell_gating.notice_after_pass = SAVED_AGAIN
        ctx.notify.set_status(SAVED_AGAIN)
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


def _note_sidecar_block(ctx, block: dict | None = None) -> None:
    """Record the sidecar's ``cell_gating`` block as Review now holds it (see ``CellGatingState.sidecar_seen``).

    *block* is the block the caller has just read and is about to apply; passing it records exactly that block, so no
    second read can see a file a run rewrote in between. Without it the file is read here (after Review's own write).
    """
    import copy

    if block is None:
        block = read_gating_params(ctx.state.dataset.data_dir)
    ctx.state.cell_gating.sidecar_present |= pipeline_info_available(ctx.state.dataset.data_dir)
    ctx.state.cell_gating.sidecar_seen = copy.deepcopy(block or {})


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
    _note_sidecar_block(ctx, on_disk)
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
        if cg.sidecar_seen is None or not _sidecar_cannot_be_read(ctx, present, data):
            block = gating_block_of(data)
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
    # An empty block removes the key outright — see save_gating_to_pipeline_info.
    if save_gating_to_pipeline_info(data_dir, {}) is None:
        present, data = read_sidecar(data_dir)
        if present and (data is None or gating_block_of(data) is not None):
            return False
    _note_sidecar_block(ctx)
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
    from review.domain.gating_state import FRAC_BANK
    block, _lost = usable_block(block)
    # ``cell_area_threshold`` is retired from this block — the QC layer now owns
    # cell-area gating and migrates any legacy value (see QCParams.from_pipeline_info).
    applied = False
    for ch, val in (block.get("fluor_gates") or {}).items():
        cg.fluor_gates[str(ch)] = float(val)
        applied = True

    # Each ON-cutoff bank reads alike. A bank's row is absent from every sidecar written before it existed (the count
    # cutoff, then the 3-D spot cutoff, arrived later); nothing to migrate: the bank's default then applies.
    for bank in CUTOFF_BANKS:
        for ch, val in (block.get(bank.values_attr) or {}).items():
            getattr(cg, bank.values_attr)[str(ch)] = float(val)
            if bank is FRAC_BANK and ch in (block.get(SET_AT_START_KEY) or ()):
                cg.own_cutoffs.add(str(ch))
            applied = True

    # Restore the scatter-gate inclusion / thresholding config. The gates already
    # carry their axis columns, so they are usable straight from the sidecar.
    if block.get("scatter_gates"):
        cg.scatter_gates = [dict(g) for g in block["scatter_gates"]]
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
    cg.fov_selection = None if sel is None else {str(f) for f in sel}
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
