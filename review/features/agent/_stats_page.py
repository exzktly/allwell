"""The Statistics page as a request to ``compare_groups`` fills it in: which value is tested, and what a test needs beside
its groups.

The page's own control specs say what can be set (``agent.settings``). They are read and written on the page's state, held
for the moment that takes and put back before anything is computed; a request without settings changes nothing there. The
page's pickers start on the first group and the first variable, which nobody chose, so what a test needs has to be given.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from importlib import import_module

from agent.protocol import Refused, need
from agent.settings import Settings, Source
from review.core.channel_state_controller import ratio_label_for
from review.core.lazy import lazy
from review.data.metric_labels import METRIC_KEY_TO_LABEL, METRIC_LABEL_TO_KEY
from review.domain.gating_state import count_bank_for_metric
from review.domain.metric_registry import CUTOFF_COUNT, cutoff_kind_for_column
from review.domain.ratio_models import is_ratio_key
from review.domain.size_classes import shape_column_label

_CONTROLS, _CONTROLLER = "review.features.stats.controls", "review.features.stats.controller"
_Store, _test_spec = lazy(_CONTROLS, "StatsStore"), lazy(_CONTROLLER, "test_spec")
_pages_cutoff, _selected_channel = lazy(_CONTROLLER, "threshold_for_val_col"), lazy(_CONTROLLER, "selected_channel")

PAGE = "Statistics"
#: The page's controls that the request has a field for.
FIELDS = {"channel": "channel", "statistic": "statistic", "timepoint": "timepoint_h", "test": "test"}
#: The settings a test needs, by what its roster entry calls them.
NEEDS = {"control": "control", "pairing": "var_a", "factor_a": "var_a", "factor_b": "var_b"}
_WHY = {"control": "it is the group the others are compared with", "var_a": "it is a sample variable to pair or split wells by",
        "var_b": "it is a second sample variable to split wells by"}


@dataclass(frozen=True)
class Value:
    """The per-cell value a test is of, and the ON cutoff it has."""

    channel: str
    metric: str
    #: Its column in the tables of measurements.
    column: str
    #: The field of a request's ``cells`` that sets its ON cutoff; ``""`` for a value with no such thing.
    cut_by: str
    #: The one the page tests it with.
    cutoff: float

    @property
    def words(self) -> str:
        """What a cell has of it: ``gfp``, ``gfp (Median Intensity)``."""
        plain = self.metric in ("mean_intensity", "calculated")
        return self.channel if plain else f"{self.channel} ({METRIC_KEY_TO_LABEL[self.metric]})"


@dataclass(frozen=True)
class Chosen:
    """What the page's settings came to."""

    value: Value
    control: str = ""
    var_a: str = ""
    var_b: str = ""
    in_force: list[dict] = field(default_factory=list)


class _Quiet:
    """The page's store, writing its state without telling the page: the other plots would be drawn again for it."""

    def __init__(self, ctx) -> None:
        self._store, self.ctx = _Store(ctx), ctx

    def write(self, path: str, value) -> None:
        if path == "stats.property":
            self.ctx.state.channel.active_metric = METRIC_LABEL_TO_KEY[value]
        else:
            setattr(self._store.st, path.split(".", 1)[1], value)

    def __getattr__(self, name: str):
        return getattr(self._store, name)


def channel_entries(ctx) -> dict[str, str]:
    """``{name in a request: entry in the page's Channel list}`` of everything that can be tested."""
    channel = ctx.state.channel
    return {**{ch: ch.upper() for ch in channel.fluor_channels},
            **{r.key(): ratio_label_for(ctx, r) for r in channel.ratio_metrics or ()},
            **{c: shape_column_label(c) for c in channel.shape_features or ()}}


def shown_channel(ctx) -> str:
    """The channel the page opens on, as a request names it."""
    return next(name for name, entry in channel_entries(ctx).items() if entry == _selected_channel(ctx))


@contextmanager
def page(ctx, *, channel: str, test: str, groups: Iterable) -> Iterator[Settings]:
    """The page's settings with *channel*, *test* and *groups* chosen, until the block ends. The property is the one the
    page then shows: the dataset's own, where *channel* has it."""
    stats, chan = ctx.state.feature_slice("stats"), ctx.state.channel
    kept = {f.name: copy.copy(getattr(stats, f.name)) for f in fields(stats)}
    metric = chan.active_metric
    try:
        stats.channel, stats.test, stats.groups = channel_entries(ctx)[channel], test, list(groups)
        store = _Quiet(ctx)
        yield Settings(PAGE, lambda: [Source(lambda: import_module(_CONTROLS).SPECS, store, why_hidden=_which_test_needs)], FIELDS,
                       where="for this test")
    finally:
        chan.active_metric = metric
        for name, value in kept.items():
            setattr(stats, name, value)


def _which_test_needs(spec) -> str:
    of = [t["label"] for t in import_module(_CONTROLLER).TESTS if spec.id in {NEEDS[n] for n in t["needs"]}]
    return f"{_WHY[spec.id]}, which only {', '.join(of)} needs." if of else ""


def choose(ctx, params, groups: Iterable) -> Chosen:
    """*params*' settings on the page, or :class:`Refused` for one it does not have, or that its test needs and was not given."""
    if params.channel not in (entries := channel_entries(ctx)):
        need(params.channel, entries, "channel")
    needed = list(dict.fromkeys(NEEDS[n] for n in _test_spec(params.test)["needs"]))
    with page(ctx, channel=params.channel, test=params.test, groups=groups) as settings:
        before = settings.values()
        for name in needed:
            if name not in params.settings:
                raise _missing(settings, params.test, name)
        settings.apply(params.settings)
        said = settings.not_default(params.settings, {**defaults(before), **dict.fromkeys(needed)}, before)
        store = settings.offered()["property"].store
        held = {name: store.read(f"stats.{name}") for name in needed}
        metric = METRIC_LABEL_TO_KEY.get(store.read("stats.property"), "mean_intensity")
        return Chosen(value_of(ctx, params.channel, metric), in_force=said, **held)


def defaults(before: dict) -> dict:
    """*before*, the page's settings on the open dataset, with the property All-Well starts at where a channel has a choice of it."""
    start = METRIC_KEY_TO_LABEL["mean_intensity"]
    return {**before, "property": start} if before.get("property") in METRIC_LABEL_TO_KEY else before


def _missing(settings: Settings, test: str, name: str) -> Refused:
    setting = settings.offered()[name]
    names = [o.label for o in setting.spec.options_for(setting.store)]
    if not names:
        return Refused(f"{test} needs a sample variable, and this dataset has none.")
    return Refused(f"{test} needs {name} in settings: {_WHY[name]}. Available: {', '.join(names)}.", names)


def value_of(ctx, channel: str, metric: str) -> Value:
    """*channel*'s *metric*, or the one value a ratio or a shape has, with the ON cutoff the page tests it with. A shape is ON
    by none."""
    if channel not in ctx.state.channel.fluor_channels:
        return Value(channel, "calculated", channel, "on_cutoffs" if is_ratio_key(channel) else "", _pages_cutoff(ctx, channel))
    column, by = f"{channel}_{metric}", "on_cutoffs"
    if cutoff_kind_for_column(column) == CUTOFF_COUNT:
        by = "spot_cutoffs_3d" if count_bank_for_metric(metric).metric_key == "smfish_spots3d" else "spot_cutoffs"
    return Value(channel, metric, column, by, _pages_cutoff(ctx, column))


def tests_listed() -> list[dict]:
    """Every test of the page and the settings it needs, for ``list_settings``."""
    return [{"test": t["label"], "needs_settings": list(dict.fromkeys(NEEDS[n] for n in t["needs"]))} for t in import_module(_CONTROLLER).TESTS]
