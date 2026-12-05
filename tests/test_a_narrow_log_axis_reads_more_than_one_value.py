"""A log axis whose view lies inside one power of its base is ticked at round numbers across it (UX review U8).

The per-cell Scatter on a phone, cells at 100-135 on log(x+1) axes, drew one tick on each axis — "100" — so no point
could be read off. A log axis is ticked at the powers of its base, and this view held one. With fewer than two powers
in view, both kinds of log axis (``plot_style.Log1pLocator``, ``plot_style.NarrowLogLocator``) tick round numbers
across the view and write them plainly; a view holding two powers or more keeps the powers.

Rejects the fixed powers each axis had (one label in view), and a fallback written in scientific notation.
"""

from __future__ import annotations

import matplotlib
import pytest

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from review.core.plot_style import apply_axis_log_scale  # noqa: E402


def _labels(plus1: bool, lims) -> list[str]:
    fig = Figure(figsize=(4, 4))
    FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    ax.plot([1, 2], [1, 2])
    ax._aw_log_plus1 = plus1
    apply_axis_log_scale(ax, "x", True, 10.0)
    ax.set_xlim(*lims)
    fig.canvas.draw()
    lo, hi = ax.get_xlim()
    return [t.get_text() for t, loc in zip(ax.get_xticklabels(), ax.get_xticks()) if lo <= loc <= hi]


@pytest.mark.parametrize("plus1", [True, False], ids=["log(x+1)", "log"])
def test_a_view_inside_one_power_is_ticked_at_round_numbers(plus1):
    assert _labels(plus1, (98.5, 137.0)) == ["100", "110", "120", "130"]


def test_a_log_x_plus_1_view_holding_powers_keeps_them():
    assert _labels(True, (0.0, 5000.0)) == ["0", "1", "10", "100", "1000"]


def test_a_log_view_holding_powers_keeps_them():
    assert _labels(False, (1.0, 1e4)) == [f"$\\mathdefault{{10^{{{k}}}}}$" for k in range(5)]
