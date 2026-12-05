"""The Statistics row of a plot page's band reads the statistic the figures draw.

Properties → Statistics offers four error bars (none, SEM, SD, 95% CI) and ``PlotState.use_sem`` records only two of
them. A row reading the boolean alone said "SEM" over a bar chart drawing 1.96 × SEM, or drawing no error bar at
all — the silent substitution ``plot_state.error_bar_settings`` exists to prevent.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from review.core.plot_state import PlotState
from review.core.statistics_panel import statistics_summary


def _ctx(err_kind: str, use_sem: bool, per_fov: bool = False):
    plot = PlotState()
    plot.bar_err_kind = err_kind
    plot.use_sem = use_sem
    plot.use_fov_replicates = per_fov
    return SimpleNamespace(state=SimpleNamespace(plot=plot))


@pytest.mark.parametrize(
    ("err_kind", "use_sem", "expected"),
    [
        ("sem", True, "SEM · per well"),
        ("sd", False, "SD · per well"),
        ("ci95", True, "95% CI · per well"),
        ("none", True, "No error bar · per well"),
    ],
)
def test_the_row_reads_the_error_bar_properties_chose(err_kind, use_sem, expected):
    assert statistics_summary(_ctx(err_kind, use_sem)) == expected


def test_the_unit_follows_the_replicate_choice_and_can_be_left_out():
    assert statistics_summary(_ctx("ci95", True, per_fov=True)) == "95% CI · per FOV"
    assert statistics_summary(_ctx("none", True), with_fov=False) == "No error bar"
