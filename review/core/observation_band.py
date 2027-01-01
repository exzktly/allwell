"""The Plotting band's **Observations: Cells | Nanowells** toggle — what a plot's points are.

Shown first in the band, because it changes what every other control lists. When it is offered is decided, never
written down tab by tab (CLAUDE.md §3):

* a **standard plate** shows nothing — there is nothing else to choose;
* a **nanowell dataset in a build with the Nanowells feature**, on a leaf whose registry descriptor declares
  ``observations`` holding ``"nanowells"``, shows the live toggle;
* the same dataset on a leaf that declares cells only shows the static text "Observations: cells — no nanowell view
  for this plot", so a control that cannot apply is not offered and its absence is explained;
* a nanowell dataset in a build **without** the Nanowells feature shows nothing; its cell plots say in their footer
  that the nanowell views are not in this build (``observation.pooled_cells_line``).

The choice is ``ctx.state.plot.observations``; :func:`effective_observations` is what a leaf draws — cells on a leaf
that cannot draw nanowells, whatever the toggle last said on another leaf. Core: imports no feature.
"""

from __future__ import annotations

from widgets.plot_card import follows_theme

from review.domain.observation import CELLS, NANOWELLS, OBSERVATION_LABELS
from ui import theme

#: Leaves whose axes choose their own nanowell metrics (Scatter's X / Y pickers), so the band's Metric is not shown.
OWN_AXES_LEAVES = frozenset({"Scatter Plot"})
#: The static text on a nanowell dataset's leaf that draws cells only.
CELLS_ONLY_TEXT = "Observations: cells — no nanowell view for this plot"


def leaf_observations(ctx, title: str) -> tuple[str, ...]:
    """What the Plotting leaf *title* declares it can draw (its registry descriptor), cells when undeclared."""
    # getattr: written for a caller that passes no context, or a partial one.
    features = getattr(ctx, "features", None)
    descriptor = features.get(title) if features is not None else None
    return tuple(getattr(descriptor, "observations", (CELLS,)) or (CELLS,))


def effective_observations(ctx, title: str) -> str:
    """What the leaf *title* draws now: the toggle's choice when this dataset, build and leaf all allow it."""
    from review.data.observations import available_observations

    chosen = ctx.state.plot.observations
    if chosen == NANOWELLS and NANOWELLS in available_observations(ctx) and NANOWELLS in leaf_observations(ctx, title):
        return NANOWELLS
    return CELLS


def band_mode(ctx, title: str) -> str:
    """``"hidden"``, ``"toggle"`` or ``"cells_only"`` — what the band shows for the leaf *title*."""
    from review.data.observations import available_observations

    if NANOWELLS not in available_observations(ctx):
        return "hidden"
    return "toggle" if NANOWELLS in leaf_observations(ctx, title) else "cells_only"


def build_observation_controls(ctx, band) -> None:
    """Add the toggle and its static stand-in to *band*'s scope zone, hidden until :func:`refresh` shows one.

    Called first when the band is built, so the group sits at the start of the row."""
    from PySide6.QtWidgets import QLabel

    # A Data row, "Observations: Cells ›", whose page holds the switch (a spec on the band's binder, built for the
    # inspector when the row opens), rather than a band item: the band keeps Channel, Property, Timepoints and the
    # plot's own choices on one row (#1375).
    from review.core.plotting_band import OBSERVATIONS, make_mode_row

    row = make_mode_row(
        ctx, band, OBSERVATIONS, tooltip="What a point or a bar is drawn from: cells, or nanowells",
        summary=lambda: OBSERVATION_LABELS[ctx.state.plot.observations])
    ctx.widgets.register("_plotting_observations_btn", row)
    # Its home is a slot first on the band; at the desk it shows at the right end of the Plotting tab row instead,
    # being a mode of every Plotting page rather than one page's choice — which is what lets a page with nanowells
    # fit its band on one row (the user's decision, #1375). On a phone and in Split View, where the
    # tab row is hidden or blank, it stays here.
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    slot = QWidget()
    slot.setObjectName("ControlBandGroup")        # a bare container: transparent, or it paints over a row's hairline
    slot_lay = QHBoxLayout(slot)
    slot_lay.setContentsMargins(0, 0, 0, 0)
    slot_lay.addWidget(row)
    group = band.add_scope("", slot)
    # getattr: written for a caller that passes no context, or a partial one.
    window = getattr(ctx, "window", None)
    if window is not None and hasattr(window, "_page_tabs_host"):
        from review.core.app_shell_view import register_page_tab_trailing

        register_page_tab_trailing(window, "Plotting", row, slot)
    group.setVisible(False)
    ctx.widgets.register("_plotting_observations_grp", group)
    # A sentence, so a help line under the band (``_plotting_notes``) rather than a band item, where a page has one.
    static = QLabel(CELLS_ONLY_TEXT)
    static.setProperty("textRole", "help")
    static.setWordWrap(True)
    notes = ctx.widgets.get_or_none("_plotting_notes")
    if notes is not None and notes.layout() is not None:
        notes.layout().addWidget(static)
        static_group = static
    else:
        static_group = band.add_scope("", static)
    static_group.setVisible(False)
    ctx.widgets.register("_plotting_observations_static", static_group)
    # Under Nanowells, one Metric picker stands in for Channel / Property / ON threshold (they describe a cell).
    from widgets.labeled_combo import unlabelled

    metric = ctx.widgets.register("_plotting_nw_metric_cb", unlabelled("Metric"))

    def _on_metric(_idx: int) -> None:
        key = metric.currentData()
        if key and key != ctx.state.plot.nanowell_metric:
            ctx.state.plot.nanowell_metric = key
            from review.core.plot_orchestrator import redraw_every_scope

            redraw_every_scope(ctx)

    metric.currentIndexChanged.connect(_on_metric)
    metric_group = band.add_scope("Metric", metric)
    metric_group.setVisible(False)
    ctx.widgets.register("_plotting_nw_metric_grp", metric_group)


def set_observations(ctx, observations: str) -> None:
    """Record the choice and redraw every plot, so each leaf draws what it now means."""
    if observations not in (CELLS, NANOWELLS) or ctx.state.plot.observations == observations:
        return
    ctx.state.plot.observations = observations
    refresh_current(ctx)                      # the band's controls follow the choice before anything redraws
    from review.core.plot_orchestrator import redraw_every_scope

    redraw_every_scope(ctx)


def refresh(ctx, title: str) -> None:
    """Show the toggle, its static text, or neither, for the Plotting leaf *title*; mirror the recorded choice.

    Never raises: the band is chrome, and a failure here must not stop a tab switch or a load (it is logged)."""
    from core.safe import swallow

    with swallow("show the Observations toggle for this plot"):
        _refresh(ctx, title)


def _refresh(ctx, title: str) -> None:
    mode = band_mode(ctx, title)
    group = ctx.widgets.get_or_none("_plotting_observations_grp")
    static = ctx.widgets.get_or_none("_plotting_observations_static")
    row = ctx.widgets.get_or_none("_plotting_observations_btn")
    if row is not None:
        row.setVisible(mode == "toggle")
    if group is not None:
        # The band's slot shows only while the row is in it (``app_shell_view.place_page_tab_trailing``).
        group.setVisible(mode == "toggle" and (row is None or row.parentWidget() is group))
    if static is not None:
        static.setVisible(mode == "cells_only")
    # The switch and the Points switch follow the state (a restored view, another page's choice) through the band's
    # binder, which also re-reads the row's summary.
    binder = ctx.widgets.get_or_none("_plotting_binder")
    if binder is not None:
        binder.refresh()
    from review.core.plotting_band import refresh_z_line

    refresh_z_line(ctx, title)
    # A leaf drawing nanowells with the band's scope (not Scatter, whose axes pick their own) swaps the cell
    # controls for the Metric picker; the cell controls come back on any other leaf or under Cells.
    band_metric = effective_observations(ctx, title) == NANOWELLS and title not in OWN_AXES_LEAVES
    metric_group = ctx.widgets.get_or_none("_plotting_nw_metric_grp")
    if metric_group is not None:
        metric_group.setVisible(band_metric)
    # The cell controls show exactly when the band's own scope drives this leaf's cells: not under the Metric
    # picker, and not on a leaf that picks its own channels (OWN_CHANNEL_LEAVES). Both directions are set here,
    # so a toggle, a dataset load or a leaf switch can never leave the wrong set on screen.
    from review.core.ui_helpers import OWN_CHANNEL_LEAVES

    cells_scope = not band_metric and title not in OWN_CHANNEL_LEAVES
    for name in ("_plotting_channel_grp", "_plotting_metric_grp", "_plotting_thresh_frac_grp"):
        grp = ctx.widgets.get_or_none(name)
        if grp is not None:
            grp.setVisible(cells_scope)
    if band_metric:
        populate_metric_picker(ctx)
    # The Population picker follows the same moments (a leaf switch, a load, this toggle): it is offered on a leaf
    # that draws cells.
    from review.core.population_band import refresh as refresh_population

    refresh_population(ctx, title)


def refresh_current(ctx) -> None:
    """:func:`refresh` for whichever Plotting leaf is current — a dataset load changes what may be offered."""
    stack = ctx.widgets.get_or_none("_plotting_notebook")
    title = stack.currentName() if stack is not None else ""
    if title:
        refresh(ctx, title)


#: The gid of the footer line a plot carries about its observations.
FOOTER_GID = "observations_footer"


def write_footer(fig, text: str, muted) -> None:
    """Write *text* as *fig*'s observations footer, bottom-left, wrapped to the figure's width.

    Every observations footer goes through here. The wrap is what keeps a long footer inside the figure: unwrapped,
    a note wider than the figure ran off the canvas's right edge on screen, where it was merely clipped, and a
    ``bbox_inches="tight"`` capture — Copy, Save to Saved Plots, an export — then widened to take the whole line in,
    leaving the plot squeezed against the left edge of an image as wide as its longest footer line. Existing line
    breaks are kept; only a line wider than the figure is broken further. The panels are then moved clear of it
    (``plot_style.keep_panels_clear_of_footer``), so the footer is never drawn across the x-axis label.
    """
    from review.core.plot_style import keep_panels_clear_of_footer

    follows_theme(fig.text(0.01, 0.002, text, ha="left", va="bottom", fontsize=theme.PlotType.caption, color=muted, gid=FOOTER_GID,
                           wrap=True), muted=True)
    keep_panels_clear_of_footer(fig)


def stamp_cells_footer(ctx, fig, wells=None) -> str:
    """Write the cell plot's footer onto *fig* (and return it) when it has something to say; ``""`` otherwise.

    Two lines can be said. While the analysis is restricted to one Cell Gating size class, on any dataset, the
    population it is drawn from (``population_band.population_line``) — so a plot of T cells alone never reads as a
    plot of every cell. On a nanowell dataset, "Observations: cells · pooled from N occupied nanowells per well",
    plus "· nanowell views are not in this build" when the build has no Nanowells feature — so a cell plot of a
    nanowell plate never reads as an ordinary one, in any build, on screen or exported. The previous footer is
    removed first; a redraw writes it once.
    """
    from review.data.observations import is_nanowell_dataset, nanowell_views_available, occupied_nanowells_by_well
    from review.domain.observation import pooled_cells_line

    from review.core.population_band import population_line

    for text in [t for t in getattr(fig, "texts", []) if t.get_gid() == FOOTER_GID]:
        text.remove()
    population = population_line(ctx) if fig is not None else ""
    if fig is None or (not is_nanowell_dataset(ctx) and not population):
        if fig is not None:
            from review.core.plot_style import keep_panels_clear_of_footer

            keep_panels_clear_of_footer(fig)   # the footer just removed gives its room back
        return ""
    lines = [population] if population else []
    if is_nanowell_dataset(ctx):
        if wells is None:
            wells = ctx.state.selection.selected_wells or ()
        lines.append(pooled_cells_line(occupied_nanowells_by_well(ctx, wells),
                                       nanowell_views=nanowell_views_available(ctx)))
    line = "\n".join(lines)
    from review.core.plot_style import tokens_for

    axes = getattr(fig, "axes", [])
    muted = tokens_for(axes[0])[2] if axes else None
    write_footer(fig, line, muted)
    return line


#: What a nanowell figure says when the band's Fold change menu is on: it normalises cell plots, not these.
FOLD_CHANGE_NOT_APPLIED = ("The Fold change menu normalises cell plots; for nanowells pick a fold-change metric "
                           "(against the Nanowells page's Baseline).")


def nanowell_table_for(ctx, wells):
    """The nanowell observations of *wells*, or ``None`` (``review/data/observations``)."""
    from review.data.observations import nanowell_observations

    return nanowell_observations(ctx, wells) if wells else None


def chosen_metric(ctx, table) -> str:
    """The band's nanowell metric, defaulting to the cell count when unset or not in *table*."""
    keys = [m.key for m in table.metrics] if table is not None else []
    key = ctx.state.plot.nanowell_metric or ""
    if key in keys:
        return key
    return "n" if "n" in keys else (keys[0] if keys else "")


def drawn_metric(ctx):
    """The nanowell metric the band's leaves draw now (its key and label), ``None`` where there are no nanowells."""
    from review.data.observations import observation_groups

    table = nanowell_table_for(ctx, [w for _label, ws, _c in observation_groups(ctx) for w in ws])
    key = chosen_metric(ctx, table)
    return next((m for m in table.metrics if m.key == key), None) if table is not None else None


def populate_metric_picker(ctx) -> None:
    """Fill the band's Metric picker from the selected wells' nanowell metrics, keeping the choice."""
    from review.data.observations import observation_groups

    combo = ctx.widgets.get_or_none("_plotting_nw_metric_cb")
    if combo is None:
        return
    wells = [w for _label, ws, _c in observation_groups(ctx) for w in ws]
    table = nanowell_table_for(ctx, wells)
    if table is None:
        return
    keys = [m.key for m in table.metrics]
    blocked = combo.blockSignals(True)
    try:
        if [combo.itemData(i) for i in range(combo.count())] != keys:
            combo.clear()
            for m in table.metrics:
                combo.addItem(m.label, m.key)
        key = chosen_metric(ctx, table)
        combo.setCurrentIndex(keys.index(key) if key in keys else 0)
    finally:
        combo.blockSignals(blocked)


def finish_cell_figure(ctx, fig, ax_frac, ax_n, val_col: str, wells) -> None:
    """What every cell figure with Fraction / Events panels ends with, wherever it is drawn: the unset-cutoff
    sentence in place of those panels (``threshold_note``), and on a nanowell plate the cells footer.

    For the figures drawn outside the Plotting tabs — Batch Export's Bar and Line exports — so an exported figure
    says what the tab it mirrors says."""
    from review.core.channel_state_controller import on_cut_not_set
    from review.core.threshold_note import blank_for_unset_cut
    from review.core.weak_baseline_mark import note_weak_baselines

    if on_cut_not_set(ctx, val_col):
        blank_for_unset_cut(ax_frac, ax_n)
    stamp_cells_footer(ctx, fig, list(wells or ()))
    note_weak_baselines(fig)
