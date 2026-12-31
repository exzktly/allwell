"""What a drawn figure's numbers are, in words, from the settings its renderer read.

A number an agent quotes without knowing it is an SD, a fold change or a share of cells is a wrong number, so each answer
says which. Nothing here is asked of the request: a setting that turned the values into something else is seen in the
state the figure was drawn from.
"""

from __future__ import annotations

from review.core.channel_state_controller import on_cut_not_set
from review.core.lazy import lazy
from review.core.plot_state import error_bar_settings, spread_kind_label
from review.data.metric_labels import split_metric_col
from review.domain.fold_change import fold_change_suffix_for
from review.domain.heatmap_metrics import METRIC_COUNT, METRIC_EVENTS, METRIC_FRACTION, METRIC_MEAN_ALL
from review.domain.metric_registry import CUTOFF_NONE, cutoff_kind_for_column

_relative_suffix = lazy("review.features.barplot._baseline_ratio", "relative_suffix")

#: The figures whose error bars have a 95% CI and none among their choices; the others read SEM or SD alone.
_ALL_ERROR_KINDS = ("Bar Plots", "Heat Map")


def channel_and_metric(col: str) -> tuple[str, str]:
    """The channel and the metric a value column holds; a column of no channel is its own channel."""
    parts = split_metric_col(col) if isinstance(col, str) else None
    return (parts[0], parts[1]) if parts else (str(col), str(col))


def unit(ctx) -> str:
    return "field" if ctx.state.plot.use_fov_replicates else "well"


def spread(ctx, kind: str) -> tuple[str | None, float]:
    """``(what the error bars are, what an SEM or SD is multiplied by to be them)``; ``(None, 0)`` when none is drawn."""
    err, scale, draws = error_bar_settings(ctx)
    if kind not in _ALL_ERROR_KINDS:
        return spread_kind_label("", ctx.state.plot.use_sem), 1.0
    return (spread_kind_label(err, ctx.state.plot.use_sem), scale) if draws else (None, 0.0)


def times(value: float | None, scale: float) -> float | None:
    """A spread as it is drawn: ``None`` where there is none to draw."""
    return None if value is None or not scale else value * scale


def normalization(ctx, scope: str, fallback: tuple[int, int] | None = None) -> str | None:
    """What the values were divided by or had taken off, in the words the figure's title carries, or ``None``."""
    said = [text.strip() for text in (fold_change_suffix_for(ctx, scope, fallback=fallback),
                                      _relative_suffix(ctx) if scope == "bar" else "") if text.strip()]
    return " ".join(said).strip("()") or None


def _cells(ctx, col: str) -> str:
    return "every included cell" if cutoff_kind_for_column(col) == CUTOFF_NONE or on_cut_not_set(ctx, col) else "the ON cells"


def value_is(ctx, kind: str, col: str, *, of: str = "the group's", what: str = "") -> str:
    """The sentence for a figure of replicates. *what* is Heat Map's aggregation or Response Curves' property, when it is
    one that is not the mean of the cells that are ON."""
    per = unit(ctx)
    if what == METRIC_COUNT:
        return f"how many included cells there are in all of {of} wells; a total has no spread"
    each = {METRIC_FRACTION: "share of included cells that are ON", METRIC_EVENTS: "number of ON cells",
            METRIC_MEAN_ALL: "mean of every included cell"}.get(what, f"mean of {_cells(ctx, col)}")
    label, _scale = spread(ctx, kind)
    err = f"spread is the {label} of those {per} values" if label else "no error bar is drawn"
    return f"the mean, over {of} {per}s, of each {per}'s {each}; {err}"
