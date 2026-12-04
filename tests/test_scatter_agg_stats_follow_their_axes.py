"""The aggregate scatter's two statistics come from their own axes, in order.

The strings the aggregation and the exporter read (``"Mean Fluorescence GFP"``) were parked in two hidden combo
boxes that a sync function rewrote from the Axes page's state before each read. They are composed from that state
directly now (``controller.scatter_agg_stats``). Swapping the two axes left every other scatter test green, because
their figures put the same Property on both.
"""

from __future__ import annotations

import types

from review.features.scatter import _axes, controller


def test_each_axis_s_statistic_is_its_own_channel_and_property_in_x_then_y_order(monkeypatch):
    channels = {"x": "GFP", "y": "MCHERRY"}
    properties = {"x": "Mean Fluorescence", "y": "Fraction On"}
    monkeypatch.setattr(_axes, "axis_channel", lambda _ctx, axis, agg=False: channels[axis] if agg else "")
    monkeypatch.setattr(_axes, "axis_metric_label", lambda _ctx, axis, agg=False: properties[axis] if agg else "")
    monkeypatch.setattr(controller, "compose_scatter_agg_stat",
                        lambda _ctx, channel, metric: f"{metric} {channel}")
    assert controller.scatter_agg_stats(types.SimpleNamespace()) == ("Mean Fluorescence GFP", "Fraction On MCHERRY")
