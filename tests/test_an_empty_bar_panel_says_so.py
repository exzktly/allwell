"""A bar panel in which no well has a value says so, rather than drawing an axis that reads as measured zero.

Each undefined bar is a dashed outline of no height. On a panel where every bar is undefined, the axis autoscaled to a
hair either side of zero and the outlines sat on its 0.00 tick, which a reader takes for a row of zeros (a nanowell
dataset with no cell above the ON threshold drew exactly that). Zero is a measurement; nothing computed is not.
"""
from __future__ import annotations

import math

import pytest

pytest.importorskip("matplotlib")
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from review.features.barplot.collect import BarItem  # noqa: E402
from review.features.barplot._bar_panels import render_bar_items  # noqa: E402


def _item(key, mean, frac, n_above):
    return BarItem(key=key, display=key, color="#888888",
                   mean=mean, spread=0.0, has_mean=not math.isnan(mean),
                   frac=frac, frac_spread=0.0, has_frac=not math.isnan(frac),
                   n_above=n_above, n_above_spread=0.0)


def _render(items):
    fig, (axm, axf, axn) = plt.subplots(1, 3)
    render_bar_items(ax_mean=axm, ax_frac=axf, use_groups=False, items=items, threshold=50.0,
                     warn_color="#ffaa00", border_color="#888888", placeholder_color="#444444",
                     disabled_well_color="#666666", err_bar_color="#ff0000", ax_n=axn)
    out = {name: ([t.get_text() for t in ax.texts if t.get_transform() == ax.transAxes], list(ax.get_yticks()))
           for name, ax in (("mean", axm), ("frac", axf), ("n", axn))}
    plt.close(fig)
    return out


def test_no_cell_above_the_threshold_names_the_threshold_in_the_mean_panel():
    nan = float("nan")
    out = _render([_item("A01", nan, 0.0, 0), _item("A02", nan, 0.0, 0)])
    notes, ticks = out["mean"]
    assert notes == ["No cell is above the ON threshold (50) in any well,\nso there is no mean intensity to draw."]
    assert ticks == []                                   # no 0.00 tick for the outlines to sit on
    assert out["frac"] == ([], out["frac"][1]) and out["frac"][1]    # a measured 0 fraction keeps its axis
    assert out["n"][0] == []


def test_a_mean_missing_for_another_reason_does_not_blame_the_threshold():
    nan = float("nan")
    out = _render([_item("A01", nan, nan, None), _item("A02", nan, nan, None)])
    assert out["mean"][0] == ["No well has a mean intensity to draw."]
    assert out["frac"][0] == ["No well has a fraction to draw."]
    assert out["n"][0] == ["No well has a count to draw."]


def test_a_panel_with_one_value_keeps_its_axis_and_says_nothing():
    nan = float("nan")
    out = _render([_item("A01", 120.0, 0.4, 3), _item("A02", nan, 0.0, 0)])
    assert out["mean"][0] == [] and out["mean"][1]
