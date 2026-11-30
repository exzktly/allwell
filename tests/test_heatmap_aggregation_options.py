"""Which heat-map aggregations each Property may ask for.

"Mean above threshold" and "Fraction above threshold" need a cutoff the active
Property is actually measured against. The gate used to be an equality against
mean intensity, on the premise that the only per-channel cutoff was a
brightness — so picking smFISH Count greyed both out and silently swapped the
combo to "Mean (all cells)".

That premise stopped being true when count metrics got ThreshCountOn. The heat
map's own arithmetic already resolved the right cutoff through
``on_cutoff_for_column``; only the dropdown refused, which left the correct
computation sitting behind a control the user could not reach, while Bar, Line
and Scatter answered the same question happily.

Total / Max / Min / Std must still be refused: ThreshFracOn is a *mean*
intensity, and cutting a total (area × mean, orders of magnitude larger) with it
is the same units error relocated. So this pins both directions.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from review.core.channel_state_controller import refresh_heatmap_aggregation_options
from review.features.heatmap.controller import (
    METRIC_COUNT, METRIC_FRACTION, METRIC_MEAN, METRIC_MEAN_ALL,
)
from review.features.heatmap.controls import HeatmapStore, _aggregation_options
from review.features.heatmap.state import HeatmapState


def _ctx(selected: str, metric: str):
    """A context whose Heat Map slice holds *selected* and whose active Property is *metric*; the page's binder is
    a recorder, so what the function asks of the controls is visible."""
    hm = HeatmapState()
    hm.aggregation = selected
    refreshed: list[bool] = []
    binder = SimpleNamespace(refresh=lambda: refreshed.append(True))
    slices = {"heatmap": hm}
    return SimpleNamespace(
        state=SimpleNamespace(channel=SimpleNamespace(active_metric=metric), heatmap=hm,
                              feature_slice=slices.get),
        widgets=SimpleNamespace(get_or_none=lambda name: binder if name == "_heatmap_binder" else None),
        refreshed=refreshed,
    )


def _enabled(ctx, label: str) -> bool:
    """Whether the Aggregation spec offers *label* now (its options follow the active Property)."""
    return {o.value: o.enabled for o in _aggregation_options(HeatmapStore(ctx))}[label]


def test_smfish_counts_may_be_thresholded():
    """The reported gap: counts have ThreshCountOn, so both are available."""
    ctx = _ctx(METRIC_FRACTION, "smfish_count")
    refresh_heatmap_aggregation_options(ctx)
    assert _enabled(ctx, METRIC_MEAN) is True
    assert _enabled(ctx, METRIC_FRACTION) is True
    assert ctx.state.heatmap.aggregation == METRIC_FRACTION, (
        "a selected fraction aggregation was swapped away from a Property that "
        "does have a cutoff"
    )


def test_mean_intensity_may_be_thresholded():
    ctx = _ctx(METRIC_MEAN, "mean_intensity")
    refresh_heatmap_aggregation_options(ctx)
    assert _enabled(ctx, METRIC_MEAN) is True
    assert _enabled(ctx, METRIC_FRACTION) is True
    assert ctx.state.heatmap.aggregation == METRIC_MEAN


@pytest.mark.parametrize("metric", [
    "total_intensity", "max_intensity", "min_intensity", "std_intensity",
])
def test_the_other_intensity_flavours_are_still_refused(metric):
    """The counter-test. ThreshFracOn is a mean; these are not measured on it."""
    ctx = _ctx(METRIC_FRACTION, metric)
    refresh_heatmap_aggregation_options(ctx)
    assert _enabled(ctx, METRIC_MEAN) is False
    assert _enabled(ctx, METRIC_FRACTION) is False
    assert ctx.state.heatmap.aggregation == METRIC_MEAN_ALL, (
        "a now-unavailable aggregation stayed selected, so the heat map would "
        "draw a threshold it cannot apply"
    )
    assert ctx.refreshed, "the page's controls were not re-read, so they still show the refused choice"


def test_a_refused_aggregation_says_why():
    ctx = _ctx(METRIC_MEAN_ALL, "total_intensity")
    refused = [o for o in _aggregation_options(HeatmapStore(ctx)) if not o.enabled]
    assert [o.value for o in refused] == [METRIC_MEAN, METRIC_FRACTION, "Events above threshold"]
    assert all("no cutoff of its own" in o.tip for o in refused)


def test_the_untouched_options_stay_enabled():
    """Only the threshold aggregations are ever gated."""
    ctx = _ctx(METRIC_MEAN_ALL, "total_intensity")
    refresh_heatmap_aggregation_options(ctx)
    assert _enabled(ctx, METRIC_MEAN_ALL) is True
    assert _enabled(ctx, METRIC_COUNT) is True
    assert ctx.state.heatmap.aggregation == METRIC_MEAN_ALL
