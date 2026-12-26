"""Which cells a drawn figure counts, in words and numbers: the open dataset's gates, cutoffs and exclusions.

They belong to a dataset, so they are applied as they are saved and stated in every answer — with nothing saved, the
answer says that, rather than leaving the reader to wonder. An ON cutoff the dataset has none of is the one All-Well starts
at, and is said to be that.
"""

from __future__ import annotations

from review.domain.gating_state import CUT_SYMBOL
from review.domain.stats_compute import _thresh_on_col

from ._cell_rules import asked
from ._cutoffs import on_in_words
from .describe import _not_used_in_words, _quality_filters, _unused_gates

NO_GATES = "This dataset has no gates, so none were applied."


def in_force(ctx, block: dict, channel: str, metric: str = "mean_intensity") -> dict:
    """*block* is the gating the figure was drawn with, as ``build_gating_block`` spells it: the dataset's saved one, with
    what a setting or the request's own rules changed for this figure. Those rules are said as such, with what the dataset has
    saved in their place."""
    floors = dict(block.get("fluor_gates") or {}) if not block.get("use_scatter_gates") else {}
    cutoff, own = None, asked(ctx)
    said = _what_counts(block, floors)
    if not said:
        unused = _unused_gates(ctx)
        said.append(f"No gates were applied. {_not_used_in_words(unused)}" if unused else NO_GATES)
    elif unused := _unused_gates(ctx):
        said.append(_not_used_in_words(unused))
    if _thresh_on_col(ctx) is not None:
        said.append(f"A cell is ON inside the scatter gates: {_gates(block, 'scatter_gate_choices_thresh')}.")
    else:
        cutoff, words = on_in_words(ctx, channel, metric)
        said += words
    out = {"saved": bool(block) if own is None else own.saved, "inclusion_floors": floors, "on_cutoff": cutoff,
           "in_words": said, "other_exclusions": _quality_filters(ctx)}
    if own is not None:
        out["for_this_request"] = own.changes
    return out


#: For a figure on which no cell is ON or OFF, so a cutoff is nothing to it.
NO_GATE_SAVED = "This dataset has no gates saved, so none were applied."


def that_count(ctx, block: dict) -> dict:
    """:func:`in_force` for a figure that asks only which cells count (the Multivariate and Spatial pages)."""
    floors = dict(block.get("fluor_gates") or {}) if not block.get("use_scatter_gates") else {}
    said, own = _what_counts(block, floors), asked(ctx)
    out = {"saved": bool(said) if own is None else own.saved, "inclusion_floors": floors, "in_words": said or [NO_GATE_SAVED],
           "other_exclusions": _quality_filters(ctx)}
    if own is not None:
        out["in_words"] = said or ["No gate was applied."]
        out["for_this_request"] = own.changes
    return out


def _what_counts(block: dict, floors: dict) -> list[str]:
    said = [f"A cell counts only when its {ch} is {CUT_SYMBOL} {value:g}." for ch, value in sorted(floors.items())]
    if block.get("use_scatter_gates"):
        said.append(f"Only cells inside the scatter gates count: {_gates(block, 'scatter_gate_choices_gating')}.")
    if block.get("fov_selection") is not None:
        said.append(f"Only these fields count: {', '.join(block['fov_selection']) or 'none'}.")
    return said


def _gates(block: dict, choices: str) -> str:
    names = block.get(choices)
    if names is None:
        names = [str(g.get("name") or "unnamed") for g in block.get("scatter_gates") or []]
    return ", ".join(names) or "none"
