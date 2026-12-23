"""What an agent can set on each of the six plots: the plot's own control specs over its own stores.

:func:`page_for` puts a plot's page together from the modules that describe its controls: the band every plot shares, the
page's own ``controls``, the fold change, statistics and decoration panels it opens, its Appearance panel, and the few
settings no spec describes (``_settings_extra``). Which specs those are is read each time, so a control added to one of
them is offered with nothing changed here. What is written here is what an agent does not set, by spec id: a field of the
request that says it already (:data:`FIELDS`), a control it is not given with the reason (:data:`WITHHELD`), and one that
another row of the tracker owes (:data:`OWED`).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from importlib import import_module
from typing import Any

from agent.settings import Settings, Source
from review.core import decoration_specs, fold_change_specs, plotting_band, statistics_specs
from review.core.channel_state_controller import on_cut_not_set
from review.core.group_by_controller import DECORATED_TABS
from review.core.lazy import lazy, lazy_names
from review.core.ui_helpers import OWN_CHANNEL_LEAVES
from review.data.metric_labels import SYNTHETIC_METRIC_LABEL_TO_KEY
from review.domain.heatmap_metrics import METRIC_EVENTS, METRIC_FRACTION
from review.domain.time_rescale import DEFAULT_FACTOR, DEFAULT_OFFSET, observed_interval
from review.features.agent._settings_extra import CONTROL_OF, SCOPES, ExtraStore, HeatGrid
from review.features.agent._settings_extra import specs as extra_specs
from ui.controls.spec import ControlSpec

_style_sidebar = lazy("review.features.export.style", "style_sidebar")
_label_specs = lazy("review.features.heatmap.labels_view", "label_specs")
_active_layout = lazy("review.features.heatmap.controller", "active_layout")
_relative_specs = lazy("review.features.barplot.ratio_baseline_view", "specs")
_scatter_binder = lazy("review.features.scatter.controls", "binder_for")
_response_channel, _response_col = lazy_names("review.features.response.controller", "response_channel_key", "response_val_col")

#: Each plot's own controls: the module of its specs and the store they are on. Line Graphs has no control of its own.
_OWN = {
    "Bar Plots": ("review.features.barplot.controls", "BarStore"),
    "Distribution": ("review.features.distribution.controls", "DistributionStore"),
    "Scatter Plot": ("review.features.scatter.controls", "ScatterStore"),
    "Heat Map": ("review.features.heatmap.controls", "HeatmapStore"),
    "Response Curves": ("review.features.response.controls", "ResponseStore"),
}
#: The key each plot's Appearance panel opens under (``export/style.py``); Scatter Plot has one for each kind of point.
_STYLE = {"Bar Plots": "bar", "Line Graphs": "line", "Distribution": "distribution", "Scatter Plot": "scatter_cells",
          "Heat Map": "heatmap", "Response Curves": "response"}
KINDS_WITH_SETTINGS = tuple(_STYLE)
#: The Appearance panel's controls, and those of them that are kept as preferences.
_APPEARANCE = ("review.features.export.controls", "review.features.export._pref_controls")

_REPLICATES = {"stat_fov": "replicate_unit", "across": "replicate_unit"}
_CHANNEL = {"plotting_channel": "channel"}
#: ``{plot: {spec id: the field of the request that sets it}}``.
FIELDS: dict[str, dict[str, str]] = {
    "Bar Plots": {**_CHANNEL, **_REPLICATES, "timepoints": "timepoints_h"},
    "Line Graphs": {**_CHANNEL, **_REPLICATES},
    "Distribution": {**_CHANNEL, "timepoint": "timepoints_h"},
    "Scatter Plot": {"ch_x": "channel", "ch_y": "channel_y", "agg_ch_x": "channel", "agg_ch_y": "channel_y",
                     "timepoints": "timepoints_h", "agg_timepoints": "timepoints_h"},
    "Heat Map": {**_CHANNEL, **_REPLICATES, "timepoint": "timepoints_h"},
    "Response Curves": {**_REPLICATES, "channel": "channel", "x": "variable", "timepoints": "timepoints_h"},
}
#: Controls that hold a value and that an agent is not given, with the reason it is told.
WITHHELD = {
    "axis_target": "it chooses which panel the other settings are for. Give those a value for each panel instead, as "
                   '{"1": 10, "2": 12}.',
}
#: Controls another row owes: ``{spec id: (row, what an agent is told)}``. Each row empties its own.
OWED: dict[str, tuple[str, str]] = {
    "plotting_observations": ("AG26", "a plot drawn for an agent counts cells. draw_nanowells draws nanowells."),
    **{f"{page}nw_{picker}": ("AG26", "it belongs to a plot of nanowells, and this one is of cells. draw_nanowells draws "
                                      "nanowells.")
       for page in ("", "agg_") for picker in ("x", "y", "subset", "baseline")},
    "significance": ("AG27", "it draws the results of a test run on the Statistics page. compare_groups runs one and gives "
                             "its numbers."),
    "significance_label": ("AG27", "it words the brackets of a test run on the Statistics page. compare_groups runs one "
                                   "and gives its numbers."),
    "gate_names": ("AG27", "it renames the dataset's own gates."),
}


#: More bins than a figure has pixels across, at any size All-Well draws one.
MOST_BINS = 5000


@dataclass
class Page:
    """One plot's settings, with what a request does around them."""

    settings: Settings
    #: The value All-Well starts a setting at, for one a dataset keeps its own value of.
    known_defaults: dict[str, Any] = field(default_factory=dict)
    grid: HeatGrid | None = None

    def ready(self) -> None:
        """Before the settings are read or written, each time the figure has been drawn."""
        if self.grid is not None:
            self.grid.lay_out()


def page_for(ctx, kind: str, *, own_groups: bool = False) -> Page:
    """The settings of *kind* on the figure now drawn. *own_groups* says the request names its groups."""
    grid = HeatGrid(ctx) if kind == "Heat Map" else None
    settings = Settings(kind, lambda: _sources(ctx, kind, own_groups, grid), FIELDS[kind],
                        WITHHELD | {name: words for name, (_row, words) in OWED.items()})
    known = {}
    if kind not in OWN_CHANNEL_LEAVES:
        # With no cutoff a channel is cut nowhere, which reads as no number at all.
        store = plotting_band.plotting_binder(ctx).store
        known["plotting_on_cutoff"] = -1 if store.on_cutoff_is_count() else None
    # The dataset's own correction of its hours stays on the figure, so it is what the figure reads without a setting.
    known |= {"time_interval": round(observed_interval(ctx.state.dataset.all_timepoints_cache) or DEFAULT_FACTOR, 3), "time_shift": DEFAULT_OFFSET}
    return Page(settings, known, grid)


def _sources(ctx, kind: str, own_groups: bool, grid: HeatGrid | None) -> Iterator[Source]:
    band = plotting_band.plotting_binder(ctx).store
    yield Source(lambda: _band_specs(kind), band)
    extra = ExtraStore(ctx, kind)
    yield Source(lambda: extra_specs(extra), extra, refuses=lambda spec, value: (
        "the request names its groups, so leave groups out to group by a sample variable."
        if spec.id == "group_by" and value and own_groups else ""))
    aggregate = kind == "Scatter Plot" and ctx.state.scatter.mode == "aggregate"
    if kind in _OWN:
        module, store_name = _OWN[kind]
        controls = import_module(module)
        # Scatter Plot's own store also holds what its nanowell pickers offer.
        store = _scatter_binder(ctx).store if kind == "Scatter Plot" else getattr(controls, store_name)(ctx)
        yield Source(lambda: [_within_memory(spec) for spec in controls.SPECS], store, refuses=_needs_cutoff(ctx),
                     no_use=_other_points(aggregate) if kind == "Scatter Plot" else lambda _spec: "")
    if kind == "Bar Plots":
        yield Source(lambda: _relative_specs().values(), store)
    if kind in SCOPES:
        yield Source(lambda: fold_change_specs.specs_for(SCOPES[kind]).values(), fold_change_specs.FoldChangeStore(ctx),
                     refuses=_not_a_control)
    if kind == "Scatter Plot":
        yield Source(lambda: statistics_specs.specs(with_fov=False), statistics_specs.StatisticsStore(ctx),
                     no_use=_other_points(aggregate))
    elif kind != "Distribution":
        yield Source(statistics_specs.specs, statistics_specs.StatisticsStore(ctx))
    if grid is not None:
        yield Source(grid.specs, grid)
        yield Source(lambda: _named_labels(grid), store)
    yield _style_source(ctx, "scatter_agg" if aggregate else _STYLE[kind])


def _within_memory(spec: ControlSpec) -> ControlSpec:
    """*spec*, with an end to a count of bins that has none. The Distribution page takes any number, and a person would stop
    at one that is slow; a billion, asked for by a slip, takes every byte of the computer and All-Well with it."""
    return replace(spec, maximum=MOST_BINS) if spec.id == "bins" and spec.maximum > MOST_BINS else spec


def _band_specs(kind: str) -> list[ControlSpec]:
    """The Plotting band's controls as *kind* shows them (``centre_view``): a plot with its own channel hides the band's."""
    own = kind in OWN_CHANNEL_LEAVES
    modes = [s for s in plotting_band.MODE_SPECS if s is not plotting_band.POINTS or kind == "Scatter Plot"]
    return [*(() if own else plotting_band.SPECS), *modes, *(() if own else (plotting_band.ON_CUTOFF,)),
            *(decoration_specs.specs() if kind in DECORATED_TABS else ())]


def _named_labels(grid: HeatGrid) -> list[ControlSpec]:
    layout = _active_layout(grid.ctx)
    return [*_label_specs("row", layout.rows), *_label_specs("col", layout.cols)]


def _other_points(aggregate: bool) -> Callable[[ControlSpec], str]:
    """Scatter Plot keeps two pages, one for each kind of point, whose specs say it only by name and by section."""
    def why(spec: ControlSpec) -> str:
        for_aggregate = spec.id.startswith("agg_") or spec.bind in statistics_specs.PATHS
        for_cells = spec.id.startswith(("ch_", "metric_"))
        if for_aggregate and not aggregate:
            return "it is for one point per well: set plotting_points to aggregate."
        return "it is for one point per cell, and plotting_points is aggregate." if for_cells and aggregate else ""
    return why


def _not_a_control(spec: ControlSpec, value: Any) -> str:
    from review.core.fold_change_controls_view import PER_SAMPLE

    return f"set {CONTROL_OF}<group> for each group that has a control of its own." if value is PER_SAMPLE else ""


def _needs_cutoff(ctx) -> Callable[[ControlSpec, Any], str]:
    """A share of ON cells needs a cutoff. With none saved the app would draw every cell as ON, which measures nothing."""
    def why(spec: ControlSpec, value: Any) -> str:
        if spec.bind == "response.metric" and value in SYNTHETIC_METRIC_LABEL_TO_KEY:
            channel = _response_channel(ctx)
            none = on_cut_not_set(ctx, f"{channel}_mean_intensity", channel=channel)
        elif spec.bind == "heatmap.aggregation" and value in (METRIC_FRACTION, METRIC_EVENTS):
            channel = ctx.state.channel.active_channel
            none = on_cut_not_set(ctx, ctx.state.channel.active_val_col, channel=channel)
        elif spec.bind.startswith("scatter.agg_metric") and value in SYNTHETIC_METRIC_LABEL_TO_KEY:
            channel = str(getattr(ctx.state.scatter, f"agg_ch_{spec.bind[-1]}") or "").lower()
            none = on_cut_not_set(ctx, f"{channel}_mean_intensity", channel=channel)
        else:
            return ""
        return f"this dataset has no ON cutoff for {channel}, so no cell of it is ON or OFF." if none else ""
    return why


# ── the Appearance panel ───────────────────────────────────────────────────

class _Panels:
    """The panels of a figure, for the preferences kept for each (the Appearance panel's *Axis #*)."""

    def __init__(self, sidebar) -> None:
        self.sidebar = sidebar

    def names(self, spec: ControlSpec) -> dict[str, str]:
        per_panel = import_module(_APPEARANCE[1]).AXIS_KEYS
        if not spec.bind.startswith("pref.") or spec.bind.removeprefix("pref.") not in per_panel:
            return {}
        axes = self.sidebar._fig.axes
        return {n: _shown_on(axes[int(n) - 1]) for n in self.sidebar._targetable_axis_numbers()}

    @contextmanager
    def on(self, name: str) -> Iterator[None]:
        self.sidebar._store.prefs.retarget(name)
        try:
            yield
        finally:
            # The panel's own way back to every axis, which files what was typed for one under that one.
            self.sidebar._current_axis = self.sidebar._open_on_all_axes()


def _shown_on(ax) -> str:
    return " ".join((ax.get_title() or ax.get_title(loc="left") or ax.get_ylabel() or ax.get_xlabel()).split())


class _Facets:
    """The panel's store, noting which style facet a spec's predicate asks about."""

    def __init__(self, store) -> None:
        self._store = store
        self.asked: list[str] = []

    def facet_live(self, facet: str) -> bool:
        self.asked.append(facet)
        return True

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)


def _style_source(ctx, key: str) -> Source:
    sidebar = _style_sidebar(ctx.window, key)
    store, facets = sidebar._store, sidebar._facets
    built = {bound.spec.id for bound in sidebar._binder.controls()}

    def reason(spec: ControlSpec, lacks) -> str:
        probe = _Facets(store)
        spec.visible(probe)
        return next((lacks[f] for f in probe.asked if f in lacks), "")

    def absent(spec: ControlSpec) -> str:
        if spec.id in built:
            return ""
        return reason(spec, facets.lacks) or "its Appearance panel has no such control."

    def hidden(spec: ControlSpec) -> str:
        view = facets.views.get(sidebar._style_view() or facets.default_view, {})
        if why := reason(spec, {**view, **sidebar._figure_lacks()}):
            return why
        return _POSITIONS if spec.bind.endswith("_log") else ""

    def no_log(spec: ControlSpec) -> str:
        return _POSITIONS if spec.bind.endswith("_log_base") and not store.prefs.log_offered(spec.bind[5]) else ""

    return Source(lambda: [spec for name in _APPEARANCE for spec in import_module(name).SPECS], store, absent=absent, why_hidden=hidden,
                  no_use=no_log, panels=_Panels(sidebar))


_POSITIONS = "that axis places groups or wells rather than values, so it has no log scale."

