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

The two controls are specs (``review.core.statistics_specs``) rendered on the host page's own binder; the row reads
what is in force, ``Statistics: SEM · per well ›``, and re-reads it whenever either setting changes, from whichever
page it was pressed on, because the binder is one of those ``statistics_specs.follow`` refreshes.

A page whose Statistics page holds nothing else is built for the inspector each time it opens and deleted when it
leaves (:func:`make_statistics_panel`). A page that adds its own rows above the shared ones — the Bar tab's pooling,
the Heat Map's aggregation and replicate-set average — keeps those rows' widgets in the panel's content for as long as
the page lives, because other code reaches them by their registered names, so its panel is the kept one
(:func:`make_kept_statistics_panel`).
"""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from review.core import inspector_panels, statistics_specs
from review.data.metric_labels import spread_label
from ui.controls.binding import Binder
from ui.controls.build import ColumnRows, render_rows

TITLE = "Statistics"


def statistics_summary(ctx, *, with_fov: bool = True) -> str:
    """``SEM · per FOV`` — what the row's button reads."""
    plot = ctx.state.plot
    stat = spread_label(bool(plot.use_sem))
    if not with_fov:
        return stat
    unit = "per FOV" if bool(plot.use_fov_replicates) else "per well"
    return f"{stat} · {unit}"


def _tooltip(with_fov: bool, tooltip: str) -> str:
    return tooltip or (
        "How the plotted numbers are computed across replicates: the error band's "
        "statistic (SEM or SD)" + (" and whether its spread is taken per well or per field of view"
                                   if with_fov else ""))


def make_statistics_panel(ctx, band: QWidget, binder: Binder | None = None, *, with_fov: bool = True,
                          tooltip: str = "", lead=None) -> QWidget:
    """The Statistics row of *band*, whose page holds the shared controls and nothing else; returns its button (the
    caller adds it to the band).

    The page is built for the inspector each time the row is pressed and deleted when it leaves
    (``inspector_panels.make_spec_panel``). *binder* is the host page's, whose store resolves the ``stat.*`` paths
    (``statistics_specs.read`` / ``write``); a page without one (Line Graphs) gets a binder of just these. *lead*,
    when given, is the host's own rows above the shared ones, ``lead(panel, layout)``, rendered on the same binder
    (the Bar tab's pooling)."""
    if binder is None:
        binder = Binder(statistics_specs.StatisticsStore(ctx))
    specs = statistics_specs.specs(with_fov=with_fov)

    def build(panel, layout) -> None:
        if lead is not None:
            lead(panel, layout)
        render_rows(ColumnRows(panel, layout), specs, binder)
        binder.refresh()

    button = inspector_panels.make_spec_panel(
        TITLE, band, build, ctx=ctx, tab="data", summary=lambda: statistics_summary(ctx, with_fov=with_fov))
    button.setToolTip(_tooltip(with_fov, tooltip))
    _keep_row_current(ctx, binder, button)
    return button


def make_kept_statistics_panel(ctx, band: QWidget, binder: Binder, *, with_fov: bool = True,
                               tooltip: str = "") -> tuple[QWidget, QWidget, QVBoxLayout]:
    """The Statistics row of a page that adds its own rows to it; returns ``(button, content, layout)``.

    *layout* already ends in the shared controls, rendered on the host's *binder*; the page inserts its own rows above
    them with ``layout.insertWidget(i, w)``. The content is built once and lent to the inspector, not built for it,
    because the page's own rows are registered widgets other code reads. The caller adds *button* to the band."""
    button, content, layout = inspector_panels.make_popover_button(
        TITLE, band, ctx=ctx, tab="data",
        summary=lambda: statistics_summary(ctx, with_fov=with_fov))
    button.setToolTip(_tooltip(with_fov, tooltip))
    render_rows(ColumnRows(content, layout), statistics_specs.specs(with_fov=with_fov), binder)
    _keep_row_current(ctx, binder, button)
    binder.refresh()
    return button, content, layout


def _keep_row_current(ctx, binder: Binder, button: QWidget) -> None:
    """Re-read the row's summary whenever the binder refreshes, and have the binder refreshed whenever either setting
    changes from any page."""
    statistics_specs.follow(ctx, binder)
    binder.after_refresh(lambda: inspector_panels.refresh(button))
