"""What a saved Nanowells figure shows, in the page's own words: its title and the settings it was drawn with.

Read from the page's saved block alone (``state.NanowellState.to_config``), so a plot saved by an earlier version, or on
another dataset, is described the same way. Only the settings the saved view reads are named: a fold change's baseline
is not printed under a figure of cell counts, nor a control group under a view that compares nothing.

Reached by Saved Plots through a lazy proxy (``saved_plots/_describe.py``). Qt-free.
"""

from __future__ import annotations

from review.features.nanowell import moving_compute
from review.features.nanowell.distribution_compute import BASELINE_METRICS, METRICS, PER_NANOWELL, metric_column, metric_label
from review.features.nanowell.distribution_style_compute import AUTO, STYLES
from review.features.nanowell.series_compute import baseline_text
from review.features.nanowell.statistics_compute import UNIT_LABELS, test_spec
from review.features.nanowell.subset_compute import figure_label, restore
from util.timepoint import label as timepoint_label

#: The views that draw no nanowell's value, so no metric, subset or average applies (``controls.NO_VALUE_VIEWS``).
_NO_VALUES = ("qc", "identity")
_VIEW_TITLES = {"qc": "Nanowell QC", "identity": "Identity check", "array": "Array", "trajectories": "Trajectories",
                "position": "Position on the array", "extremes": "Extremes"}


def _metric(block: dict, channel: str) -> tuple[str, str]:
    """The metric's key and its label, a fluorescence metric naming the channel it was drawn for."""
    key = str(block.get("metric") or "n")
    if key not in METRICS:
        return key, key
    return key, metric_label(key, str(block.get("channel") or channel or "").upper() or None)


def _over_time(block: dict, key: str) -> bool:
    view = block.get("view") or "distribution"
    return view == "trajectories" or view == "distribution" and block.get("axis", "time") == "time" and key not in PER_NANOWELL


def _title(block: dict, key: str, label: str, grouping: str) -> str:
    view = str(block.get("view") or "distribution")
    when = timepoint_label(block["timepoint"]) if block.get("timepoint") and key not in PER_NANOWELL else ""
    at = f" at {when}" if when else ""
    if view in _NO_VALUES:
        return _VIEW_TITLES[view] + at
    if view == "statistics":
        test = test_spec(block.get("stats_test"))
        name = "Rare responders" if test["kind"] == "rare" else test["label"].split(" (")[0]
        control = f", against {block['control']}" if test["kind"] != "pairwise" and block.get("control") else ""
        return f"{name}: {label}{at}{control}"
    if view != "distribution":
        return f"{_VIEW_TITLES.get(view, view)}: {label}{'' if _over_time(block, key) else at}"
    style = dict(STYLES).get(block.get("dist_style"), "") if block.get("dist_style") != AUTO else ""
    drawn = f", {style.lower()}" if style else ""
    return f"{label}{' over time' if _over_time(block, key) else at} by {grouping}{drawn}"


def describe_saved(block: dict, *, channel: str = "", grouping: str = "well") -> tuple[str, list[str]]:
    """``(title, caption lines)`` for the saved *block*. *channel* is the app's channel when the plot was saved, which a
    page with no channel of its own followed; *grouping* is what the figure sets side by side (``"group"``/``"well"``)."""
    view = str(block.get("view") or "distribution")
    key, label = _metric(block, channel)
    title = _title(block, key, label, grouping)
    lines = []
    if view == "statistics":
        test = test_spec(block.get("stats_test"))
        lines.append(f"Test: {test['label']}")
        if test["kind"] == "rare":
            lines.append(f"Looks for: nanowells {'below' if block.get('rare_direction') == 'lower' else 'above'} the control's")
        else:
            lines.append(f"Compared: {UNIT_LABELS.get(block.get('stats_unit'), UNIT_LABELS['nanowells'])}")
    if view not in _NO_VALUES:
        lines.append(f"Metric: {label}")
    if not _over_time(block, key) and key not in PER_NANOWELL and block.get("timepoint"):
        lines.append(f"Timepoint: {timepoint_label(block['timepoint'])}")
    if block.get("control") and (view == "statistics" or view == "distribution" and not _over_time(block, key)):
        lines.append(f"Control group: {block['control']}")
    if view not in _NO_VALUES:
        lines += _values_from(block, key, view, channel)
    if block.get("excluded_wells"):
        lines.append("Wells left out by hand: " + ", ".join(str(w) for w in block["excluded_wells"]))
    return title, lines


def _values_from(block: dict, key: str, view: str, channel: str) -> list[str]:
    """How the values were chosen and measured: the subset, the baseline, the averages and the cut."""
    subset = restore(block.get("subset"))
    lines = [figure_label(subset, {name: restore(saved) for name, saved in (block.get("saved_subsets") or {}).items()})
             or "Subset: all nanowells"]
    baseline = block.get("baseline") or "earliest"
    if key in BASELINE_METRICS or view == "extremes" or subset.uses_baseline():
        lines.append(f"Baseline: {timepoint_label(baseline_text(baseline)) if baseline.startswith('tp:') else baseline_text(baseline)}")
    if key in PER_NANOWELL or view not in ("distribution", "trajectories", "statistics"):
        return lines
    needs_channel = key in METRICS and METRICS[key][1]
    drawn_channel = str(block.get("channel") or channel or "")
    column = metric_column(key, drawn_channel) if key in METRICS and (drawn_channel or not needs_channel) else key
    average = moving_compute.figure_tag(block.get("moving") or 0, column, baseline, block.get("baseline_moving") or 0,
                                        bool(block.get("moving_centred")))
    if average:
        lines.append(average)
    if block.get("cohort"):
        lines.append("Fixed cohort: only nanowells with a value at every timepoint")
    cut = (block.get("thresholds") or {}).get(column)
    if cut is not None and view == "distribution":
        lines.append(f"Responding above: {cut:g}")
    return lines
