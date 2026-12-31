"""Cell-gating threshold persistence (within ``pipeline_info.json``): what of the saved block can be used, the live
block as a save writes it, and a block read into the typed slice. ``review.core.cell_gating_controller`` saves, loads
and shows it."""

from __future__ import annotations

from review.domain.cutoffs import seg_channel_token_of, stored_fluor_gates
from review.domain.gating_state import (
    CELL_GATING_KEY,
    CUTOFF_BANKS,
    FRAC_BANK,
    SET_AT_START_KEY,
    build_gating_block,
    count_cutoff_values,
    pipeline_info_available,
    read_gating_params,
    read_sidecar,
)
from review.persistence._doc import Dropped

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


def sidecar_cannot_be_read(ctx, present: bool, data: dict | None) -> bool:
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
        cannot = sidecar_cannot_be_read(ctx, *read_sidecar(ctx.state.dataset.data_dir))
        cg.notice_after_pass = notice = CANNOT_BE_READ if cannot else NOT_YET_SAVED
    return notice


def live_block(ctx) -> dict:
    """The ``cell_gating`` block of the live slice, as a save writes it; empty with everything at its default."""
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


def note_sidecar_block(ctx, block: dict | None = None) -> None:
    """Record the sidecar's ``cell_gating`` block as Review now holds it (see ``CellGatingState.sidecar_seen``).

    *block* is the block the caller has just read and is about to apply; passing it records exactly that block, so no
    second read can see a file a run rewrote in between. Without it the file is read here (after Review's own write).
    """
    import copy

    if block is None:
        block = read_gating_params(ctx.state.dataset.data_dir)
    ctx.state.cell_gating.sidecar_present |= pipeline_info_available(ctx.state.dataset.data_dir)
    ctx.state.cell_gating.sidecar_seen = copy.deepcopy(block or {})


def write_gating_block_to_slice(cg, block: dict) -> bool:
    """Write a gating *block*'s gate values + scatter-gate config onto the typed
    ``CellGatingState`` slice *cg*. Pure state mutation — no widgets, no worker.

    R6 + Epic-cellgating: the typed slice is the source of truth. Additive for
    ``fluor_gates`` / ``thresh_frac_on`` / ``thresh_count_on`` / ``thresh_spots3d_on`` (only keys the
    block carries are written); callers wanting a clean reset clear the dicts
    first.
    """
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

