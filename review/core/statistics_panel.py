"""The **Statistics** row of a plot page's band: how the plotted numbers are
computed across replicates.

The error band's statistic (SEM or SD) and the replicate unit its spread is
taken over (per well, or per field of view) change the numbers a figure draws,
so they belong on the inspector's **Data** tab with the page's other choices of
what is plotted — not on Display, which says how computed values are shown.
Every plot page that draws an error band builds this one row, so the controls
read and sit the same everywhere; a page adds its own statistical choices
(the Bar tab's pooling and significance, the Heat Map's replicate-set average)
to the returned layout, above the shared toggles.

The row reads what is in force, ``Statistics: SEM · per well ›``, and re-reads
it whenever either shared toggle changes, from whichever page it was pressed on.
"""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from review.core import inspector_panels
from review.core.ui_helpers import make_band_controls
from review.data.metric_labels import spread_label

TITLE = "Statistics"


def statistics_summary(ctx, *, with_fov: bool = True) -> str:
    """``SEM · per FOV`` — what the row's button reads."""
    plot = ctx.state.plot
    stat = spread_label(bool(plot.use_sem))
    if not with_fov:
        return stat
    unit = "per FOV" if bool(plot.use_fov_replicates) else "per well"
    return f"{stat} · {unit}"


def make_statistics_panel(ctx, band: QWidget, *, with_fov: bool = True,
                          tooltip: str = "") -> tuple[QWidget, QWidget, QVBoxLayout]:
    """Build the Statistics row; return ``(button, content, layout)``.

    *layout* already ends in the shared Error band (and, with *with_fov*,
    Spread) toggles; a page inserts its own controls above them with
    ``layout.insertWidget(i, w)``. The caller adds *button* to the band."""
    button, content, layout = inspector_panels.make_popover_button(
        TITLE, band, ctx=ctx, tab="data",
        summary=lambda: statistics_summary(ctx, with_fov=with_fov))
    button.setToolTip(tooltip or (
        "How the plotted numbers are computed across replicates: the error band's "
        "statistic (SEM or SD)" + (" and whether its spread is taken per well or per field of view"
                                   if with_fov else "")))
    layout.addWidget(make_band_controls(ctx, content, with_fov=with_fov))
    # Either toggle can be pressed on another page's panel: re-read the value
    # here then, not only when this page's inspector page changes.
    refresh = lambda _value, b=button: inspector_panels.refresh(b)  # noqa: E731
    for bank in (ctx.runtime.sem, ctx.runtime.fov):
        if bank.observers is None:
            bank.observers = []
        bank.observers.append(refresh)
    return button, content, layout
