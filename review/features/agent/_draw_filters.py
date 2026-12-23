"""Which cells a drawn figure counts, in words and numbers: the open dataset's gates, cutoffs and exclusions.

They belong to a dataset, so they are applied as they are saved and stated in every answer — with nothing saved, the
answer says that, rather than leaving the reader to wonder. The app's starting ON cutoff is not the dataset's: a channel
with none saved is drawn without one (``CellGatingState.starting_cutoffs``).
"""

from __future__ import annotations

from review.core.population_band import population_line, qc_params
from review.domain.gating_state import CUT_SYMBOL, resolve_gate_key
from review.domain.stats_compute import _thresh_on_col

from ._cell_rules import asked
from ._cutoffs import own_cutoff

NONE_SAVED = "This dataset has no gates or cutoffs saved, so none were applied."

#: The debris bounds of ``QCParams``, by field, in words.
_BOUNDS = (("min_area", "area at least {:g}"), ("max_area", "area at most {:g}"),
           ("min_solidity", "solidity at least {:g}"), ("max_region_area", "region area at most {:g}"),
           ("min_circularity", "circularity at least {:g}"), ("max_circularity", "circularity at most {:g}"))
_SWITCHES = (("exclude_flagged_fields", "Fields the run flagged are left out."),
             ("exclude_soft_cells", "Cells out of focus are left out."),
             ("exclude_border_cells", "Cells the run found cut by the image border are left out."),
             ("exclude_soft_nanowells", "Cells in nanowells out of focus are left out."))


def in_force(ctx, block: dict, channel: str) -> dict:
    """*block* is the gating the figure was drawn with, as ``build_gating_block`` spells it: the dataset's saved one, with
    what a setting or the request's own rules changed for this figure. Those rules are said as such, with what the dataset has
    saved in their place."""
    # A block also says that no starting cutoff was used, which is no gate a dataset has.
    block = {key: value for key, value in block.items() if key != "starting_cutoffs"}
    floors = dict(block.get("fluor_gates") or {}) if not block.get("use_scatter_gates") else {}
    cutoff = own_cutoff(ctx, channel)
    if cutoff is None:
        # One given for this figure is stated whatever its value; a dataset's file never holds the app's starting one.
        cutoff = (block.get("thresh_frac_on") or {}).get(resolve_gate_key(ctx.state.cell_gating, channel))
    own = asked(ctx)
    said = [f"A cell counts only when its {ch} is {CUT_SYMBOL} {value:g}." for ch, value in sorted(floors.items())]
    if block.get("use_scatter_gates"):
        said.append(f"Only cells inside the scatter gates count: {_gates(block, 'scatter_gate_choices_gating')}.")
    if block.get("fov_selection") is not None:
        said.append(f"Only these fields count: {', '.join(block['fov_selection']) or 'none'}.")
    if _thresh_on_col(ctx) is not None:
        said.append(f"A cell is ON inside the scatter gates: {_gates(block, 'scatter_gate_choices_thresh')}.")
    elif cutoff is not None:
        said.append(f"A cell is ON when its {channel} is {CUT_SYMBOL} {cutoff:g}.")
    elif own is not None:
        said.append(f"No ON cutoff was applied for {channel}.")
    elif block:
        said.append(f"This dataset has no ON cutoff saved for {channel}, so none was applied.")
    out = {"saved": bool(block) if own is None else own.saved, "inclusion_floors": floors, "on_cutoff": cutoff,
           "in_words": said or [NONE_SAVED], "other_exclusions": _exclusions(ctx)}
    if own is not None:
        out["for_this_request"] = own.changes
    return out


def _gates(block: dict, choices: str) -> str:
    names = block.get(choices)
    if names is None:
        names = [str(g.get("name") or "unnamed") for g in block.get("scatter_gates") or []]
    return ", ".join(names) or "none"


def _exclusions(ctx) -> list[str]:
    """What leaves cells out besides gates; an empty list when nothing does."""
    said, qc = [], qc_params(ctx)
    if qc is not None:
        bounds = [words.format(getattr(qc, name)) for name, words in _BOUNDS if getattr(qc, name) is not None]
        if qc.enabled and bounds:
            said.append(f"Debris is left out: a cell has {', '.join(bounds)}.")
        said += [words for name, words in _SWITCHES if getattr(qc, name)]
        line = population_line(ctx)
        if line:
            said.append(f"{line}.")
    left_out = getattr(ctx.state.cell_sets, "exclude", None)
    if left_out:
        said.append(f"The saved cell set {left_out!r} is left out.")
    if ctx.state.dataset.crop_region is not None:
        said.append("Only cells inside the crop region count.")
    if ctx.state.dataset.field_exclusions:
        said.append("Fields excluded by hand are left out.")
    return said
