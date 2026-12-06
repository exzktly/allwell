"""Response Curves tab — one figure, and the controls that scope it.

A leaf of its own rather than a mode on Line Graphs. That tab's fourth panel is
a CDF whose x is intensity, so a tab-wide x-source control would already be
wrong for a quarter of the figure, and a mode toggle would change what the
timepoint and fold-change controls beside it mean. A separate leaf also keeps
the one-line-removable property ``tests/test_feature_removal.py`` enforces.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFrame, QScrollArea, QWidget,
)

from review.core.fold_change_controls_view import make_fold_change_panel
from review.core import inspector_panels as _panels
from review.core.inspector_panels import make_spec_panel
from review.core.ui_helpers import (
    build_plot_save_menu, install_canvas_wheel_scroll, make_plot_area, make_style_button,
    plotting_band_slot,
)
# Module scope, not function-local: nothing in ``controller`` imports this
# module, so there is no cycle to work around — and a deferred feature import
# that is not breaking a cycle is one the budget guard counts for nothing.
from review.features.export.service import export_cell_data_from
from review.features.response.cell_scope_compute import cell_scope
from review.features.response.controller import (
    series_button_text, timepoint_button_text,
    export_response_csv,
    open_series_selector, open_timepoint_selector,
    redraw_response, reconcile_x_variable, selected_x_text,
    update_timepoint_button,
)
from review.features.response import controls
from ui.controls.build import ColumnRows, render_band, render_rows

#: The figure. One axes, wide rather than tall — a dose–response is read across.
_FIG_W, _FIG_H, _DPI = 7.2, 4.6, 100


def _curves_summary(ctx) -> str:
    """What the Curves row reads: the X variable and the series split ("Dose · none")."""
    x_text = selected_x_text(ctx) or "—"
    series = series_button_text(ctx).split(": ", 1)[-1]
    # Nothing splitting the curves is the usual case and says nothing worth the band's room; a split is named.
    if series.strip().lower() in ("none", "—", ""):
        return _panels.short(x_text, 10)
    return f"{_panels.short(x_text, 8)} · {_panels.short(series, 8)}"


def build_response_tab(ctx, parent: QWidget) -> None:
    from widgets.plot_card import PlotCard

    from review.core.ui_helpers import (
        apply_plot_card_decorators, no_selection_reason, wrap_with_empty_state,
    )
    reg = ctx.widgets
    plot_area, layout = make_plot_area(parent)
    parent = plot_area
    layout.setContentsMargins(0, 0, 0, 0)

    band = plotting_band_slot(ctx, "Response Curves")

    # The x source is **scope**, not an action: it says what the figure is of,
    # like Channel and Property beside it, rather than doing something to it.
    # X and Series — what the curves run along and what splits them — are one Data row, "Curves: Dose · none ›",
    # whose page holds both, rather than two band items (the user's decision, #1375): the band
    # keeps Channel, Property, Timepoints and Fold change on one row.
    binder = controls.binder_for(ctx)

    # X and Series are both on the page's binder — X a spec the binder fills, Series a picker it adopts — so the
    # Curves page is made of specs only: it is built for the inspector each time it opens and deleted when it leaves
    # (``inspector_panels.make_spec_panel``), and the Curves row's summary follows the state after every refresh.
    # Series is a checkbox menu rather than a combo: the number of variables a figure can be split by is the number
    # the plate has. One curve per combination of the chosen variables' values per timepoint, so a plate of two cell
    # lines across a dose series is two curves rather than one line doubling back at every dose.
    # The page's rows are inspector rows (``ColumnRows``): each caption on the left and its control taking the rest of
    # the row and never more, so a long variable name in X cannot hold a phone's sheet wider than the screen.
    def build_curves(panel, lay):
        rows = ColumnRows(panel, lay)
        render_rows(rows, controls.placed("data", "Curves"), binder, registry=reg)
        series_btn = _picker(ctx, binder, "series", panel, lambda: series_button_text(ctx),
                             lambda: open_series_selector(ctx))
        rows.add_row("Series", series_btn)
        binder.refresh()

    curves_btn = make_spec_panel("Curves", band, build_curves, ctx=ctx, tab="data",
                                 summary=lambda: _curves_summary(ctx))
    curves_btn.setToolTip("What the curves run along (X) and what splits them into series")
    reg.register("_response_curves_btn", curves_btn)
    binder.after_refresh(lambda: _panels.refresh(curves_btn))

    # This tab's **own** Channel and Property, as the aggregate Scatter tab has
    # its own: only a tab that owns the pair can offer `Fraction above
    # threshold` and `Events above threshold`, which are not columns and which
    # the shared band's consumers would resolve to `f"{channel}_{metric}"` and
    # fail to read. They fall back to the shared choice until the user touches
    # them, so a tab nobody has configured still follows the plate they picked
    # on the band.
    # Channel and Property are specs (``controls.SPECS``) like X: their lists are the shared plot-tab entries, the
    # selection is this tab's own (``ResponseState.channel`` / ``metric_label``).
    render_band(band, controls.placed("band"), binder, registry=reg)

    band.add_scope("", curves_btn)

    # The Bar tab's picker, over this tab's own selection. Self-describing —
    # the button's own text carries the count, so it needs no caption beside it.
    tp_button = _picker(ctx, binder, "timepoints", None, lambda: timepoint_button_text(ctx),
                        lambda: open_timepoint_selector(ctx))
    band.add_scope("", tp_button)

    # Error bars (SEM/SD) and their replicate unit are the Data tab's Statistics row, as on the Bar and Line
    # tabs (``review/core/statistics_panel.py``); the page has no display options of its own.
    from review.core.statistics_panel import make_statistics_panel
    band.add_action(make_statistics_panel(ctx, band, binder))

    band.add_action(_build_fit_popover(ctx, band))

    # The same control set the Bar and Line tabs carry, over the same shared
    # state — a control picked here is picked there. Its own scope, so a redraw
    # requested while this leaf is on screen reaches this figure rather than
    # being deferred as though the tab were hidden.
    # Specs only, so the page is built for the inspector each time the row opens and deleted when it leaves.
    fc_btn = reg.register("_response_fc_btn", make_fold_change_panel(
        ctx, band, scope="response", binder=binder,
        tooltip="Fold-change normalization (vs a control well/set or a baseline "
                "timepoint). vs t0 needs more than one timepoint drawn."))
    band.add_action(fc_btn)

    # ``cells_cb`` is required rather than optional, deliberately: a tab cannot
    # acquire this menu without offering the cells its plot was drawn from. It
    # was missing here, and because it is keyword-only the omission was a
    # TypeError at build time rather than a menu with a gap — which is how the
    # whole tab came to raise on every real app construction.
    export_btn, _menu, _act = build_plot_save_menu(
        ctx, band, card_key="_response_card", data_label="Save plot data…",
        data_cb=lambda: _export_response_data(ctx),
        cells_cb=lambda: export_cell_data_from(ctx, cell_scope),
    )
    band.add_action(export_btn)
    band.add_action(make_style_button(ctx, band, "response"))
    # The row ends in the tab group Data · Appearance · Detail · Share on every page; a slot this page
    # does not use is a disabled button, never a gap.
    from review.core.band_fixed_actions import finish_band
    finish_band(band)

    card = PlotCard(parent, figsize=(_FIG_W, _FIG_H), constrained=False,
                    header=False)
    apply_plot_card_decorators(ctx, card, "Response Curves")
    card.setFigureTitle("")
    reg.register("_response_card", card)
    fig = reg.register("_response_fig", card.figure)
    reg.register("_response_ax", fig.add_subplot(1, 1, 1))
    fig.subplots_adjust(top=0.94, bottom=0.28, left=0.13, right=0.97)
    canvas = reg.register("_response_canvas", card.canvas)
    canvas.setMinimumHeight(int(_FIG_H * _DPI))
    card.pinFigureHeight(int(_FIG_H * _DPI))

    scroll = reg.register("_response_scroll", QScrollArea(parent))
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidget(card)
    install_canvas_wheel_scroll(canvas, scroll)

    # The hint names what the page needs *and where to get it*, because a user
    # arriving here without a Number variable has no way to guess that the
    # answer is on a different pane's sub-tab.
    layout.addWidget(wrap_with_empty_state(
        ctx.window, scroll,
        reason=no_selection_reason(
            hint="Plots a measurement against a number you varied — dose, "
                 "density, temperature. Define it on Home → Variables as a "
                 "Number, fill it onto the plate, then pick it under Curves › X.",
        ),
    ), 1)

    update_timepoint_button(ctx)
    # Shown even when the redraw below is held by a load in flight: the controls read the state, not the figure.
    reconcile_x_variable(ctx)
    binder.refresh()
    redraw_response(ctx)


def _picker(ctx, binder, spec_id: str, parent, face, opener):
    """One of the two multi-select pickers (``review.core.multi_pickers.plain_picker``)."""
    from review.core.multi_pickers import plain_picker

    return plain_picker(ctx, binder, next(s for s in controls.SPECS if s.id == spec_id), parent, face, opener)


def _build_fit_popover(ctx, band):
    """Model, and the two plateaus that can be pinned. One set for the figure.

    Shared across the curves rather than offered per curve: two timepoints
    fitted with independently floating tops give two EC50s that cannot be
    compared, and comparing them is the only reason to overlay them.

    An action rather than scope: it does not change what the figure is *of*.
    Every control on it is a spec on the page's binder, so the page is built for
    the inspector each time it opens and deleted when it leaves
    (``inspector_panels.make_spec_panel``).
    """
    binder = controls.binder_for(ctx)
    by_id = {s.id: s for s in controls.placed("data", "Fit")}

    def build_fit(panel, layout):
        from PySide6.QtWidgets import QLabel

        rows = ColumnRows(panel, layout)
        render_rows(rows, [by_id["fit_model"]], binder, registry=ctx.widgets)
        hint = QLabel(controls.PLATEAU_HINT, panel)
        hint.setProperty("textRole", "help")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        render_rows(rows, [by_id["fit_top"], by_id["fit_bottom"]], binder, registry=ctx.widgets)
        # Which series every other curve's EC50 is compared with. Offered from the curves actually drawn
        # (``controller.remember_compare_choices``), on each redraw.
        render_rows(rows, [by_id["compare"]], binder, registry=ctx.widgets)
        binder.refresh()

    button = make_spec_panel("Fit", band, build_fit, ctx=ctx, tab="data")
    button.setToolTip("Fit a response curve and report its half-maximal value")
    ctx.widgets.register("_response_fit_btn", button)
    return button


def _export_response_data(ctx) -> None:
    export_response_csv(ctx)
