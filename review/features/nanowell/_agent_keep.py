"""Hand a nanowell figure drawn for an agent over to be saved (``agent.save_plot``), whole and with its description.

The figure is kept at 300 dpi and as a vector, in one piece however tall it is: the PDF report cuts it between its own
sections (``saved_plots/_pages.py``), where the answer's pictures are cut for a reader's screen. It is saved as its picture.
The page's saved record holds one subset, and no other groups than the plate's, so the page could not draw it again.

The description is written from what the answer says was drawn, never from the request. Its timepoints are written as every
figure title writes them, with the time correction beside them while one is in force.
"""

from __future__ import annotations

import io

from review.core.lazy import lazy
from review.domain.time_rescale import figure_timepoint_label, rescale_for
from widgets.rc_lock import rc_overrides

from .distribution_style_compute import AUTO

#: The Agent feature is removable, so it is reached when called.
_keep = lazy("review.features.agent._figures", "keep")
_figure = lazy("review.features.agent.state", "DrawnFigure")

_DPI = 300


def keep_figure(ctx, fig, drawn: dict) -> str:
    """Keep *fig*, whose answer is *drawn*; the id it can be saved by."""
    png, svg = io.BytesIO(), io.BytesIO()
    with rc_overrides({"svg.fonttype": "none"}):      # text stays text, so the report can read its size
        fig.savefig(png, format="png", dpi=_DPI, facecolor=fig.get_facecolor())
        fig.savefig(svg, format="svg", facecolor=fig.get_facecolor())
    return _keep(ctx, _figure(tab="Nanowells", png=png.getvalue(), svg=svg.getvalue(),
                              caption=caption(drawn, rescale_for(ctx.state.plot))), drawn)


def caption(drawn: dict, rescale=None) -> str:
    """What the figure shows, a line a fact."""
    channel = f" of {drawn['channel']}" if drawn["channel"] else ""
    measured = drawn["metric_is"] + channel + (f" at {_hours(drawn['timepoint'], rescale)}" if drawn["timepoint"] else "")
    if "verdicts" in drawn:
        lines = [f"{drawn['kind']}: {measured}, {drawn['direction']} than {drawn['control']}"]
        lines += [f"{v['treatment']}: {v['verdict']}" for v in drawn["verdicts"]]
        lines.append(f"Stratified by {drawn['stratify_by']['variable']}: {drawn['stratify_by']['is']}"
                     if drawn["stratify_by"]["variable"] else "")
    elif "view" in drawn:
        lines = [f"{drawn['kind']}: {measured}, image of {drawn['image_of']}", drawn["is"]]
        if "range" in drawn:
            lines.append(f"From {drawn['range']['low']:g} to {drawn['range']['high']:g}: {drawn['nanowells_in_range']:,} nanowells, "
                         f"page {drawn['page']} of {drawn['pages']}")
    elif "comparisons" in drawn:
        lines = [f"{drawn['kind']}: {measured}, {drawn['test']}, {drawn['compares']} compared"]
        lines += [f"{c['a']} vs {c['b']}: {_p(c)}" for c in drawn["comparisons"]]
    else:
        over = " over time" if drawn["axis"] == "time" else ""
        lines = [f"{drawn['kind']}: {measured}{over}, {_style(drawn)}, each {drawn['observation']} on its own"]
        lines.append(f"Responding above: {drawn['responding_above']:g}" if drawn["responding_above"] is not None else "")
    if used := drawn["settings_in_force"]:
        lines.append("Settings: " + "; ".join(f"{row['label']} {_plain(row.get('reads', row['value']))}" for row in used))
    counted = drawn["nanowells"]
    lines.append(f"Groups ({len(counted)}): " + "; ".join(f"{g['group']} ({', '.join(w['well'] for w in g['wells'])})" for g in counted))
    lines.append("Nanowells used: " + "; ".join(f"{g['group']} {g['kept']:,} of {g['nanowells']:,}" for g in counted))
    lines += _rules(drawn["rules"], rescale)
    lines += [f"Cell gate: {_gate(g)}" for g in drawn["gates"]] + drawn["quality_filters"]
    return "\n".join(line for line in lines if line)


def _style(drawn: dict) -> str:
    """What the nanowells are drawn as, which the page's Auto chooses by how many there are."""
    return drawn["style"] if drawn["style"] != AUTO else f"{' and '.join(drawn['marks_drawn'])} (chosen by the app)"


def _p(comparison: dict) -> str:
    if "not_computed" in comparison:
        return f"not computed: {comparison['not_computed']}"
    adjusted = comparison["p_adjusted"]
    return f"p = {comparison['p']:.3g}" + ("" if adjusted is None else f", adjusted {adjusted:.3g}")


def _plain(value) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def _hours(timepoint: dict, rescale) -> str:
    """A timepoint of the answer (``timepoint_said``): its hours, or its own name when it states none."""
    return timepoint["name"] if timepoint["h"] is None else figure_timepoint_label(timepoint["h"], rescale)


def _rules(rules: dict, rescale) -> list[str]:
    base, own = rules["base"], rules["dataset"]
    if base["applied"] or base["lifted"]:
        lines = [f"Base rules: {'; '.join(base['conditions'])}{' (LIFTED: not applied)' if base['lifted'] else ''}"]
    else:
        lines = [f"The dataset's own Subset: {('; ', ' or ')[own['match'] == 'any'].join(own['conditions']) or own['name']}"]
    added = [("the request's rule", rules["request"])]
    added += [(f"the saved subset {rule['name']}", rule) for rule in rules["saved"]]
    for whose, rule in added:
        if rule:
            joined = f"{'; '.join(rule['conditions'])}{' (any of these)' if rule['match'] == 'any' else ''}"
            lines.append(f"Also only ({whose}): {joined}")
    first = rules["first_timepoint"]
    return [*lines, f"First timepoint: {first['is']}{f' ({_hours(first, rescale)})' if first['name'] else ''}"]


def _gate(gate: dict) -> str:
    if gate["kind"] == "fluorescence":
        return f"{gate['channel']} above {gate['keeps_above']:g}"
    if gate["kind"] == "scatter":
        return f"inside {gate['name']} ({gate['x']} against {gate['y']})"
    return f"fields {', '.join(map(str, gate['keeps_fields']))} only"
