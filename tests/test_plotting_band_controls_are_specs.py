"""The Plotting band's Channel and Property are specs on the channel state (``review/core/plotting_band.py``).

Full-app tests (``loaded_app`` / ``loaded_app_shape``): the band is built by ``build_centre``, which is what the app
calls. Each asserts what a person sees in the two boxes and what a pick does to the app's channel state.
"""

from __future__ import annotations

from review.core import channel_state_controller as csc
from ui.controls.binding import bound_of


def _items(cb):
    return [(cb.itemText(i), cb.itemData(i)) for i in range(cb.count())]


def test_the_band_s_pair_is_two_specs_registered_under_the_old_names(loaded_app):
    ctx = loaded_app._ctx
    chan, metric = ctx.widgets.get("_plotting_channel_cb"), ctx.widgets.get("_plotting_metric_cb")
    assert (bound_of(chan).spec.id, bound_of(metric).spec.id) == ("plotting_channel", "plotting_metric")
    assert ctx.widgets.get("_plotting_binder") is not None
    assert ctx.widgets.get("_plotting_channel_grp") is not None and ctx.widgets.get("_plotting_metric_grp") is not None
    assert [(o.label, o.value) for o in csc.plot_channel_options(ctx)] == _items(chan)


def test_picking_a_channel_in_the_band_makes_it_the_active_channel(loaded_app):
    ctx = loaded_app._ctx
    chan = ctx.widgets.get("_plotting_channel_cb")
    labels = [o.value for o in csc.plot_channel_options(ctx) if o.enabled]
    other = next(label for label in labels if label != csc.active_channel_label(ctx))
    chan.setCurrentIndex(chan.findData(other))
    assert csc.active_channel_label(ctx) == other and chan.currentData() == other


def test_a_channel_set_by_code_shows_in_the_band_without_a_hand_sync(loaded_app):
    ctx = loaded_app._ctx
    chan = ctx.widgets.get("_plotting_channel_cb")
    labels = [o.value for o in csc.plot_channel_options(ctx) if o.enabled]
    other = next(label for label in labels if label != csc.active_channel_label(ctx))
    csc.set_active_channel(ctx, csc.channel_key_for_label(ctx, other))
    assert chan.currentData() == other


def test_picking_a_property_in_the_band_makes_it_the_active_metric_and_a_restore_shows_in_it(loaded_app):
    ctx = loaded_app._ctx
    metric = ctx.widgets.get("_plotting_metric_cb")
    metric.setCurrentIndex(metric.findData("Total Intensity"))
    assert ctx.state.channel.active_metric == "total_intensity"
    ctx.state.channel.active_metric = "mean_intensity"                      # what a restored view does
    csc.sync_metric_combos(ctx, "mean_intensity")
    assert metric.currentData() == "Mean Intensity"
    assert metric.maximumWidth() > 0                                         # the band's ceiling is the spec's


def test_smfish_count_is_greyed_with_its_reason_for_a_channel_without_counts(loaded_app):
    ctx = loaded_app._ctx
    metric = ctx.widgets.get("_plotting_metric_cb")
    row = metric.findData("smFISH Count")
    smfish = {c.upper() for c in ctx.state.channel.smfish_channels}
    if csc.active_channel_label(ctx) not in smfish:
        assert not metric.model().item(row).isEnabled()
        assert csc.NO_SMFISH_TIP in metric.itemData(row, 3)                  # Qt.ToolTipRole


def test_a_shape_feature_leaves_one_greyed_property_with_its_reason(loaded_app_shape):
    ctx = loaded_app_shape._ctx
    chan = ctx.widgets.get("_plotting_channel_cb")
    metric = ctx.widgets.get("_plotting_metric_cb")
    shape = next(o.value for o in csc.plot_channel_options(ctx) if o.value.startswith("Ecc") or "ccentric" in o.value)
    chan.setCurrentIndex(chan.findData(shape))
    assert [metric.itemText(i) for i in range(metric.count())] == ["Calculated Val"]
    assert not metric.isEnabled() and csc.NO_PROPERTY_CHOICE in metric.toolTip()
    headers = [chan.itemText(i) for i in range(chan.count()) if not chan.model().item(i).isEnabled()]
    assert headers == ["— Shape Features —"]
