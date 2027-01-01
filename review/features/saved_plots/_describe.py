"""What a saved plot shows, in words: the title it is filed under when nobody named it, and its caption's lines.

Both are read from the record's own parameters, which hold the settings of every tab at the moment of the save. A tab
reads few of them, so each tab has its own reader here (:data:`_READERS`), which names only what its figure used: the
Nanowells page has a metric of its own, so the shared Channel and Property are not printed under it, and a page that
draws no error bar has no error band. A tab with no reader is described by its name and its wells.

Pure: no context and no widget, so a record from another version or another dataset is described the same way.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from types import SimpleNamespace

from core.safe import swallowed
from review.core.lazy import lazy
from review.core.plot_state import spread_kind_label
from review.data.metric_labels import METRIC_KEY_TO_LABEL, METRIC_LABEL_TO_KEY, spread_label
from review.domain.gating_state import CUTOFF_BANKS, FRAC_BANK, count_bank_for_metric
from review.domain.metric_registry import CUTOFF_COUNT, CUTOFF_NONE, cutoff_kind_for_column
from review.domain.ratio_models import is_ratio_key, ratio_name_from_key
from review.domain.time_rescale import figure_timepoint_label, figure_timepoints_label, is_active, rescale_for
from util.timepoint import label as timepoint_label, parse_hours

#: The nanowell page's own words for its saved block: the feature is removable, so it is reached on first use.
_describe_nanowells = lazy("review.features.nanowell.saved_words_compute", "describe_saved")

#: Wells named before the rest are counted, in all and in one group, and the groups named.
_WELLS_NAMED, _GROUP_WELLS_NAMED, _GROUPS_NAMED = 8, 6, 24


@dataclass
class Described:
    """A figure in words. *measures* are the ``(channel, metric)`` pairs whose cutoffs shaped it."""

    title: str = ""
    lines: list[str] = field(default_factory=list)
    measures: list[tuple[str, str]] = field(default_factory=list)
    fold_change: bool = False                 # whether the tab applies the shared fold change
    band: str = ""                            # what its error bars are, "" when it draws none
    brackets: bool = False                    # whether it draws the Statistics tab's comparisons
    samples: bool = True                      # whether it draws the groups or wells shown (a layout names its own)
    gated: bool = True                        # whether Cell Gating chose its cells


def _block(tab: str, params: dict) -> dict:
    block = (params.get("tabs") or {}).get(tab)
    return block if isinstance(block, dict) else {}


def measure_words(channel: str, metric: str) -> str:
    """A measurement as the plots name it: ``GFP Mean Intensity``, a ratio or a shape by its own name."""
    channel, metric = str(channel or ""), str(metric or "")
    if is_ratio_key(channel):
        return f"Ratio {ratio_name_from_key(channel)}"
    if cutoff_kind_for_column(channel) == CUTOFF_NONE:
        return channel.replace("_", " ").strip().capitalize()
    return " ".join(part for part in (channel.upper(), METRIC_KEY_TO_LABEL.get(metric, metric)) if part)


def _correction(params: dict):
    """The time correction (Interval per timepoint, and Offset) in force when the plot was saved."""
    return rescale_for(SimpleNamespace(**params))


def _token_words(params: dict) -> Callable[[object], str]:
    """How one timepoint token (``"24h"``) is written: its corrected hour with the correction beside it while one is in
    force, as :func:`_hours` writes them. The Nanowells page and the Image Table print the filename's hour on the figure
    itself, so the marker is what ties the two numbers together. A token that states no hour is kept as it is."""
    rescale = _correction(params)

    def words(token) -> str:
        hours = parse_hours(token)
        return figure_timepoint_label(hours, rescale) if hours is not None and is_active(rescale) else timepoint_label(token)

    return words


def _hours(params: dict, chosen) -> str:
    """The timepoints *chosen* (one, a list, or ``{timepoint: shown}``) as the figure's titles write them."""
    if isinstance(chosen, dict):
        chosen = [tp for tp, shown in chosen.items() if shown]
    elif not isinstance(chosen, (list, tuple)):
        chosen = [chosen]
    hours = []
    for tp in chosen:
        try:
            hours.append(float(tp))
        except (TypeError, ValueError):
            continue
    return figure_timepoints_label(sorted(hours), _correction(params)) if hours else ""


def _visible_groups(params: dict) -> list[tuple[str, list[str]]]:
    hidden = {str(i) for i in (params.get("selection_visibility") or {}).get("hidden_ids") or ()}
    return [(str(s.get("name") or "unnamed"), [str(w) for w in s.get("wells") or ()])
            for s in params.get("selections") or () if isinstance(s, dict)
            and s.get("wells") and not s.get("hidden") and str(s.get("id")) not in hidden]


def grouping(params: dict) -> str:
    """What the figure sets side by side: ``"group"`` when groups were shown, else ``"well"``."""
    return "group" if params.get("group_by_variable") or _visible_groups(params) else "well"


def _named(items: list[str], limit: int) -> str:
    more = f" (+{len(items) - limit})" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


def samples_lines(params: dict) -> list[str]:
    """The groups the figure pooled its wells into, or the wells it drew one by one. The plots draw the groups and the
    wells shown alone beside them, never the rest of the selection (``plot_members.plot_replicate_sets``)."""
    if params.get("group_by_variable"):
        return ["Grouped by: a sample variable"]
    groups = _visible_groups(params)
    alone = [str(w) for w in params.get("active_solo_wells") or ()]
    if groups:
        named = [f"{name} ({_named(wells, _GROUP_WELLS_NAMED)})" for name, wells in groups[:_GROUPS_NAMED]]
        more = f" and {len(groups) - _GROUPS_NAMED} more" if len(groups) > _GROUPS_NAMED else ""
        lines = [f"Groups ({len(groups)}): " + "; ".join(named) + more]
        return lines + ([f"Wells shown alone ({len(alone)}): {_named(alone, _WELLS_NAMED)}"] if alone else [])
    wells = alone or [str(w) for w in params.get("selected_wells") or ()]
    return [f"Wells ({len(wells)}): {_named(wells, _WELLS_NAMED)}"] if wells else []


# ── one reader a tab ─────────────────────────────────────────────────────────


def _shared(params: dict) -> tuple[str, str]:
    return str(params.get("active_channel") or ""), str(params.get("active_metric") or "")


def _measured(params: dict, channel: str, metric: str) -> tuple[str, list[tuple[str, str]], list[str]]:
    """What a plot of one measurement drew: its words, the measures whose cutoffs shaped it, and the caption's lines for it.
    Under Observations: Nanowells that is the band's nanowell metric, one value a nanowell, and the cells' Channel and
    Property are not in it (``observation_band``). A record that does not state its observations is read as cells."""
    if params.get("observations") != "nanowells":
        return measure_words(channel, metric), [(channel, metric)], []
    words = str(params.get("nanowell_metric_label") or params.get("nanowell_metric") or "nanowells")
    return words, [], ["Observations: nanowells", f"Measurement: {words}"]


def _value_of(params: dict) -> str:
    return "nanowell" if params.get("observations") == "nanowells" else "cell"


def _error_bars(params: dict) -> tuple[str, bool]:
    """The error bars' kind, and whether they were drawn (``plot_state.error_bar_settings``). One choice for every plot;
    a record written before the view stated it has it in the Bar page's block."""
    bars = _block("Bar Plots", params)
    kind = str(params.get("err_kind") or bars.get("bar_err_kind") or "")
    return kind, kind != "none" and (params.get("show_mode") or bars.get("bar_show_mode")) != "mean"


def _band(params: dict) -> str:
    return "" if params.get("use_sem") is None else spread_label(params["use_sem"])


def _bars(params: dict, block: dict) -> Described:
    shown = next((name for key, name in (("swarm", "beeswarm"), ("violin", "violin"), ("histogram", "histogram"))
                  if block.get(key)), "")
    when = _hours(params, block.get("timepoint_selections") or block.get("timepoint"))
    kind, draws_band = _error_bars(params)
    draws_band = draws_band and not shown
    measure, measures, lines = _measured(params, *_shared(params))
    if when:
        lines.append(f"Timepoints: {when}")
    if shown:
        lines.append(f"Drawn as: {shown}, one value per {_value_of(params)}")
    if block.get("relative_to"):
        lines.append("Then relative to: one value of a sample variable")
    title = f"{measure}{f' at {when}' if when else ''} by {grouping(params)}{f', {shown}' if shown else ''}"
    band = spread_kind_label(kind, bool(params.get("use_sem"))) \
        if draws_band and params.get("use_sem") is not None else ""
    return Described(title, lines, measures, True, band, bool(params.get("show_significance", True)))


def _lines(params: dict, _block: dict) -> Described:
    measure, measures, lines = _measured(params, *_shared(params))
    return Described(f"{measure} over time by {grouping(params)}", lines, measures, True, _band(params))


def _response(params: dict, block: dict) -> Described:
    channel, metric = _shared(params)
    channel = str(block.get("channel") or channel)
    label = str(block.get("metric_label") or "")
    metric = METRIC_LABEL_TO_KEY.get(label, label) or metric
    when = _hours(params, block.get("tp_selections"))
    lines = [f"Timepoints: {when}"] if when else []
    if block.get("fit_model") not in (None, "", "none"):
        lines.append(f"Fit: {str(block['fit_model']).upper() if block['fit_model'] == '4pl' else str(block['fit_model']).capitalize()}")
    return Described(f"Response curve: {measure_words(channel, metric)}{f' at {when}' if when else ''}", lines,
                     [(channel, metric)], True, _band(params))


def _scatter(params: dict, block: dict) -> Described:
    per_group = block.get("mode") == "aggregate"
    prefix = "agg_" if per_group else ""
    axes = [(str(block.get(f"{prefix}ch_{a}") or ""), str(block.get(f"{prefix}metric_{a}") or "")) for a in "xy"]
    axes = [(channel, METRIC_LABEL_TO_KEY.get(label, label)) for channel, label in axes]
    when = _hours(params, block.get(f"{prefix}tp_selections") or block.get("timepoint"))
    x, y = (measure_words(*axis) for axis in axes)
    if params.get("observations") == "nanowells":
        axes = []
        x, y = (*(str(word) for word in block.get("nw_axis_labels") or ()), "a nanowell metric", "a nanowell metric")[:2]
    lines = [f"x: {x}", f"y: {y}", f"One dot is: {f'a {grouping(params)}' if per_group else f'a {_value_of(params)}'}"]
    return Described(f"{y} against {x}{f' at {when}' if when else ''}", lines + ([f"Timepoints: {when}"] if when else []),
                     axes, False, _band(params) if per_group else "")


def _distribution(params: dict, block: dict) -> Described:
    when = _hours(params, block.get("timepoint"))
    mode = str(block.get("mode") or "")
    logs = [axis for axis in "xy" if block.get(f"log_{axis}")]
    measure, measures, lines = _measured(params, *_shared(params))
    if mode:
        lines.append(f"Drawn as: {mode}, one value per {_value_of(params)}")
    if when:
        lines.append(f"Timepoint: {when}")
    if logs:
        lines.append(f"Log scale: {' and '.join(logs)}")
    return Described(f"Distribution of {measure}{f' at {when}' if when else ''} by {grouping(params)}", lines, measures)


def _heatmap(params: dict, block: dict) -> Described:
    when = _hours(params, block.get("tp_value"))
    measure, measures, lines = _measured(params, *_shared(params))
    if when:
        lines.append(f"Timepoint: {when}")
    if block.get("active_layout_name"):
        lines.append(f"Layout: {block['active_layout_name']}")
    if block.get("log_scale"):
        lines.append("Color scale: logarithmic")
    if block.get("aggregation"):
        lines.append(f"Each square: {block['aggregation']}")
    kind, draws_band = _error_bars(params)
    band = spread_kind_label(kind, bool(params.get("use_sem"))) if block.get("show_error") and draws_band else ""
    return Described(f"Heat map: {measure}{f' at {when}' if when else ''}", lines, measures, False, band, samples=False)


def _image_table(params: dict, block: dict) -> Described:
    cells = [cell for row in block.get("cells") or () for cell in row if isinstance(cell, dict) and cell]
    lines = []
    for key, name in (("well", "Wells"), ("chan", "Channels"), ("tp", "Timepoints")):
        write = _token_words(params) if key == "tp" else str
        values = list(dict.fromkeys(write(cell[key]) for cell in cells if cell.get(key)))
        if values:
            lines.append(f"{name}: {_named(values, _GROUPS_NAMED)}")
    size = f"{block['rows']} × {block['cols']}" if block.get("rows") and block.get("cols") else ""
    return Described(f"Image table, {size}" if size else "", lines, samples=False, gated=False)


def _nanowells(params: dict, block: dict) -> Described:
    if not block:
        return Described()
    title, lines = _describe_nanowells(block, channel=str(params.get("active_channel") or ""), grouping=grouping(params),
                                        when=_token_words(params))
    return Described(title, lines)


def _tracking(_params: dict, block: dict) -> Described:
    view = str(block.get("view") or "")
    measure = measure_words(block.get("channel") or "", block.get("metric") or "") if view in ("traces", "lineage") else ""
    return Described(f"Tracking, {view}{f': {measure}' if measure else ''}" if view else "",
                     [f"Measurement: {measure}"] if measure else [])


_READERS: dict[str, Callable[[dict, dict], Described]] = {
    "Bar Plots": _bars, "Line Graphs": _lines, "Response Curves": _response, "Scatter Plot": _scatter,
    "Distribution": _distribution, "Heat Map": _heatmap, "Image Table": _image_table, "Nanowells": _nanowells,
    "Tracking": _tracking,
}


def read(tab: str, params: dict) -> Described:
    """What *tab*'s figure with *params* shows. A build without the tab's feature, or a block its reader cannot read,
    leaves the plot described by its tab and wells: a plot that cannot be described still opens."""
    reader = _READERS.get(tab)
    if reader is None or not params:
        return Described()
    try:
        return reader(params, _block(tab, params))
    except (ImportError, AttributeError, KeyError, TypeError, ValueError):
        swallowed(f"saved_plots: a {tab} plot could not be described from its settings")
        return Described()


def derived_title(tab: str, params: dict) -> str:
    """The title of a plot nobody named: what it shows, or its tab's name when the record does not say."""
    return read(tab, params).title.strip() or tab


def cutoff_lines(measures, thresholds: dict) -> list[str]:
    """The gates every cell passed, and the ON cutoff of each measurement drawn, as Cell Gating names them. A shape has
    no ON cutoff, and a spot count has its own rather than the intensity's."""
    lines = [f"FluorGating[{channel}]: {value:g}" for channel, value in (thresholds.get("fluor_gates") or {}).items()]
    for channel, metric in dict.fromkeys(measures):
        kind = cutoff_kind_for_column(f"{channel}_{metric}" if metric else channel)
        if kind == CUTOFF_NONE or cutoff_kind_for_column(channel) == CUTOFF_NONE:
            continue
        # A record that does not name its metric keeps every cutoff its channel has.
        banks = CUTOFF_BANKS if not metric else (count_bank_for_metric(metric),) if kind == CUTOFF_COUNT else (FRAC_BANK,)
        for bank in banks:
            values = thresholds.get(bank.values_attr) or {}
            value = values.get(channel, values.get(channel.lower()))
            if value is not None:
                lines.append(f"{bank.label}[{channel}]: {value:g}")
    return list(dict.fromkeys(lines))         # two metrics of one channel share its cutoff


def refreshed(tab: str, title: str, params: dict, thresholds: dict, summary: str) -> tuple[str, str]:
    """The title and caption a stored record is shown with. A plot saved without a name is stored under its tab's name,
    and a caption All-Well wrote begins with the tab: both are read again from the parameters, so a plot saved by an
    earlier version is described as one saved now. A person's title and a caption written for one figure are kept."""
    # heavy: would load numpy, pandas, tifffile
    from .collect import build_summary

    if title in ("", tab):
        title = derived_title(tab, params)
    if params and summary.startswith("Tab: "):
        summary = build_summary(tab, params, thresholds)
    return title, summary
