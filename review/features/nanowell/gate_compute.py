"""A Distribution window held in the Subset: what the inspector's Detail tab says about it.

*Use as subset* (``_window_controller.use_window_as_subset``) freezes the nanowells inside a window into the Subset as
its window condition (``subset_compute.WINDOW``) and clears the box from the figure. Without more, the window then
left no trace a person could act on: the box was gone, the Window chip with it, and the Subset chip that replaced it
is the first thing a narrow status line moves into its ⋯ menu — on a phone, always. So while the Subset holds a
window condition and no nanowell is selected, the Detail tab is the condition's own page (``gate_view``): what it
keeps and from which wells, **Remove from subset** (which takes it out of the Subset and puts the box back as it was
drawn), where the box was drawn, and the nanowells themselves, each with the values the figure plots for it.

The page is read top down in the order a person needs it (the design review's D3): what this is, what it kept, the
way back, how it was made, then the list. Everything a person must know is on the page, never only in a tooltip,
which a finger never raises.

The box is kept beside the Subset in ``NanowellState.gate_windows`` (condition name -> ``DistributionWindow``), so
the undo restores what was drawn rather than an approximation of it. A condition with no box kept — one saved before
the box was, or one in a saved subset chosen by name — is still removed by the button; there is then no box to put
back, and the page says so.

Qt-free.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from review.features.nanowell import subset_compute as ss
from review.features.nanowell.distribution_compute import METRICS, TIME
from review.features.nanowell.renderer import site_name

#: The most values a member's row lists over a window's timepoints before it gives the first and the last.
_ROW_VALUES = 3


@dataclass(frozen=True)
class GateSummary:
    """What the Detail tab says about one window condition, a field per line of the page."""

    name: str                 # "Window 1"
    heading: str              # "Window 1 · in the Subset"
    kept: str                 # "2 nanowells kept: 1 in A01, 1 in B01"
    after_remove: str         # the line under Remove from subset: what removing it does to the plot
    drawn: str                # where the box was drawn, or "" when its box was not kept
    others: str               # the Subset's other conditions, or ""
    sites: tuple              # ((well, q, r), ...): the nanowells it keeps, in the condition's order
    rows: tuple               # the list's text for each of ``sites``, in the same order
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


def kept_sentence(sites) -> str:
    """``2 nanowells kept: 1 in A01, 1 in B01`` — the count, then each well's share of it."""
    n = len(sites)
    if not n:
        return "No nanowell is kept."
    wells = ", ".join(f"{k:,} in {well}" for well, k in per_well(sites))
    return f"{n:,} nanowell{'' if n == 1 else 's'} kept: {wells}"


def _joined(names: list) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def drawn_sentence(window, tp_names: dict | None = None) -> str:
    """Where the box was drawn: ``Drawn on Cell count, 1.5–4.5, at 0 h and 5 h; inside at every one.`` Timepoints are
    named as the axis names them (*tp_names*, ``controller.timepoint_names``), the range to three figures as the
    Window chip writes it."""
    metric = METRICS.get(window.column, (window.column, False))[0]
    keys = list(window.all_keys())
    names = [(tp_names or {}).get(k, k) for k in keys] if window.axis == TIME else keys
    said = f"Drawn on {metric}, {window.lo:.3g}–{window.hi:.3g}, {'at' if window.axis == TIME else 'over'} " \
           f"{_joined(names)}"
    if window.axis == TIME and len(keys) > 1:
        said += "; inside at every one" if window.rule == "every" else "; inside at any one"
    boxes = len(window.boxes())
    if boxes > 1:
        said += f"; the newest of {boxes} boxes"
    if window.panel_only and window.panel:
        said += f"; in panel {window.panel} only"
    return said + "."


def _value_text(value: float) -> str:
    return f"{value:.3g}" if math.isfinite(value) else "–"


def plotted_values(model, window) -> dict:
    """``(well, q, r) -> [value, ...]``: what the figure drawn now (*model*, ``NanowellState.window_model``) plots for
    each nanowell at the window's columns, in the window's order — the values the box was judged on, smoothing and all.
    Empty when the figure drawn is not of the window's metric and axis, whose values would be of something else."""
    if model is None or window is None or model.column != window.column or model.axis != window.axis:
        return {}
    keys = list(window.all_keys())
    at: dict = {}
    for swarm in model.swarms():
        key = swarm.label if window.axis == TIME else swarm.group
        if key not in keys:
            continue
        for site, value in zip(swarm.sites, swarm.values):
            at.setdefault(tuple(site), {})[key] = float(value)
    return {site: [by_key.get(k, math.nan) for k in keys] for site, by_key in at.items()}


def row_text(site, values=None) -> str:
    """A member as the list writes it: named as the site detail names it (``renderer.site_name``), then the values
    the figure plots for it at the window's columns — ``A01 · nanowell 1,0 · 2 → 4``, the first and the last when
    there are more than :data:`_ROW_VALUES`."""
    name = site_name(site)
    if not values:
        return name
    shown = values if len(values) <= _ROW_VALUES else [values[0], values[-1]]
    joiner = " → " if len(values) <= _ROW_VALUES else " → … → "
    return f"{name} · {joiner.join(_value_text(v) for v in shown)}"


def summarise(subset, gate_windows: dict, *, model=None, tp_names: dict | None = None) -> GateSummary | None:
    """The Detail tab's page for *subset*'s window condition, or ``None`` when it holds none. *gate_windows* is
    ``NanowellState.gate_windows``: the box each condition was made from, when it was kept. *model* is the figure
    drawn now, which gives each member's plotted values; *tp_names* how the axis names each timepoint."""
    condition = window_condition(subset)
    if condition is None:
        return None
    name = condition_name(condition)
    sites = tuple(tuple(site) for site in condition.sites)
    window = (gate_windows or {}).get(name)
    values = plotted_values(model, window)
    if window is not None:
        after, drawn = "Its box is drawn on the plot again.", drawn_sentence(window, tp_names)
    else:
        after, drawn = "Its box was not kept, so none is drawn again.", ""
    others = len(subset.conditions) - 1
    others_text = (f"The Subset's {others:,} other condition{'s' if others != 1 else ''} stay{'s' if others == 1 else ''}."
                   if others else "")
    return GateSummary(name, f"{name} · in the Subset", kept_sentence(sites), after, drawn, others_text, sites,
                       tuple(row_text(site, values.get(site)) for site in sites), window is not None)
