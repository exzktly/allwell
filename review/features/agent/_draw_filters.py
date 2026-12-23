"""Which cells a drawn figure counts, in words and numbers: the open dataset's gates, cutoffs and exclusions.

They belong to a dataset, so they are applied as they are saved and stated in every answer — with nothing saved, the
answer says that, rather than leaving the reader to wonder. The app's starting ON cutoff is not the dataset's: a channel
with none saved is drawn without one (``CellGatingState.starting_cutoffs``).
"""

from __future__ import annotations

from review.domain.gating_state import CUT_SYMBOL
from review.domain.stats_compute import _thresh_on_col

from ._cutoffs import own_cutoff
from .describe import _quality_filters

NONE_SAVED = "This dataset has no gates or cutoffs saved, so none were applied."


def in_force(ctx, block: dict, channel: str) -> dict:
    """*block* is the dataset's saved gating, as ``build_gating_block`` spells it."""
    floors = dict(block.get("fluor_gates") or {}) if not block.get("use_scatter_gates") else {}
    cutoff = own_cutoff(ctx, channel)
    said = [f"A cell counts only when its {ch} is {CUT_SYMBOL} {value:g}." for ch, value in sorted(floors.items())]
    if block.get("use_scatter_gates"):
        said.append(f"Only cells inside the scatter gates count: {_gates(block, 'scatter_gate_choices_gating')}.")
    if block.get("fov_selection") is not None:
        said.append(f"Only these fields count: {', '.join(block['fov_selection']) or 'none'}.")
    if _thresh_on_col(ctx) is not None:
        said.append(f"A cell is ON inside the scatter gates: {_gates(block, 'scatter_gate_choices_thresh')}.")
    elif cutoff is not None:
        said.append(f"A cell is ON when its {channel} is {CUT_SYMBOL} {cutoff:g}.")
    elif block:
        said.append(f"This dataset has no ON cutoff saved for {channel}, so none was applied.")
    return {"saved": bool(block), "inclusion_floors": floors, "on_cutoff": cutoff,
            "in_words": said or [NONE_SAVED], "other_exclusions": _quality_filters(ctx)}


def _gates(block: dict, choices: str) -> str:
    names = block.get(choices)
    if names is None:
        names = [str(g.get("name") or "unnamed") for g in block.get("scatter_gates") or []]
    return ", ".join(names) or "none"
