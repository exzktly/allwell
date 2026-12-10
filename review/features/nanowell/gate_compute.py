"""A Distribution window held in the Subset: what the inspector's Detail tab says about it.

*Use as subset* (``_window_controller.use_window_as_subset``) freezes the nanowells inside a window into the Subset as
its window condition (``subset_compute.WINDOW``) and clears the box from the figure. Without more, the window then
left no trace a person could act on: the box was gone, the Window chip with it, and the Subset chip that replaced it
is the first thing a narrow status line moves into its ⋯ menu — on a phone, always. So while the Subset holds a
window condition and no nanowell is selected, the Detail tab is the condition's own page (``gate_view``): what it
keeps, from which wells, the nanowells themselves, and **Remove from subset**, which takes it out of the Subset and
puts the box back as it was drawn.

The box is kept beside the Subset in ``NanowellState.gate_windows`` (condition name -> ``DistributionWindow``), so
the undo restores what was drawn rather than an approximation of it. A condition with no box kept — one saved before
the box was, or one in a saved subset chosen by name — is still removed by the button; there is then no box to put
back, and the page says so.

Qt-free.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from review.features.nanowell import subset_compute as ss
from review.features.nanowell.distribution_compute import METRICS, TIME


@dataclass(frozen=True)
class GateSummary:
    """What the Detail tab says about one window condition."""

    name: str                 # "Window 1"
    heading: str              # "Window 1 · in the Subset"
    lines: tuple              # the sentences under the heading, in order
    sites: tuple              # ((well, q, r), ...): the nanowells it keeps, in the condition's order
    restorable: bool          # whether its box was kept, so Remove from subset can draw it again


def window_condition(subset) -> ss.Condition | None:
    """The window condition of *subset* — the Subset holds one at a time — or ``None``."""
    return next((c for c in getattr(subset, "conditions", ()) if ss.is_window(c.field) and c.op == "in"), None)


def condition_name(condition) -> str:
    """The window condition's name, ``Window k``; ``"Window"`` for one that carries none."""
    return str(condition.values[0]) if condition is not None and condition.values else "Window"


def per_well(sites) -> tuple:
    """``((well, how many of *sites* are in it), ...)``, wells in plate order."""
    counts = Counter(str(site[0]) for site in sites)
    return tuple(sorted(counts.items()))


def site_text(site) -> str:
    """One nanowell as a row of the Detail tab's list: its well and its address on the lattice."""
    well, q, r = site
    return f"{well} · q {q}, r {r}"


def _drawn_sentence(window) -> str:
    """Where the box was drawn: the metric, the range, the columns and the rule."""
    metric = METRICS.get(window.column, (window.column, False))[0]
    keys = window.all_keys()
    over = ("timepoint" if window.axis == TIME else "column") + ("s" if len(keys) != 1 else "")
    rng = f"{window.lo:.3g}–{window.hi:.3g}"           # as the Window chip reads it
    boxes = len(window.boxes())
    said = f"Drawn on {metric}, {rng}, over {over} {', '.join(keys)}"
    if boxes > 1:
        said += f" (the newest of {boxes} boxes)"
    if window.axis == TIME and len(keys) > 1:
        said += f", inside at {window.rule} covered timepoint"
    if window.panel_only and window.panel:
        said += f", in panel {window.panel} only"
    return said + "."


def summarise(subset, gate_windows: dict) -> GateSummary | None:
    """The Detail tab's page for *subset*'s window condition, or ``None`` when it holds none. *gate_windows* is
    ``NanowellState.gate_windows``: the box each condition was made from, when it was kept."""
    condition = window_condition(subset)
    if condition is None:
        return None
    name = condition_name(condition)
    sites = tuple(tuple(site) for site in condition.sites)
    wells = per_well(sites)
    lines = [f"{len(sites):,} nanowell{'s' if len(sites) != 1 else ''} kept, from "
             + ", ".join(f"{well} ({n:,})" for well, n in wells) + "." if wells else "No nanowell is kept."]
    window = (gate_windows or {}).get(name)
    if window is not None:
        lines.append(_drawn_sentence(window))
        lines.append("Remove from subset takes it out of the Subset and draws the box again, as it was.")
    else:
        lines.append("Remove from subset takes it out of the Subset. Its box was not kept, so none is drawn again.")
    others = len(subset.conditions) - 1
    if others:
        lines.append(f"The Subset holds {others:,} other condition{'s' if others != 1 else ''}, which stay.")
    lines.append("Tap a nanowell to see its detail; Clear selection comes back here.")
    return GateSummary(name, f"{name} · in the Subset", tuple(lines), sites, window is not None)
