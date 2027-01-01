"""Response Curves orchestration — fill the X combo, redraw, export.

Every rule about what a curve contains is in ``collect``; every rule about the
axes is in ``response_compute`` and ``renderer``. This is the wiring, and it is
kept thin on purpose: a rule that lives in a signal handler is a rule nothing
tests.
"""

from __future__ import annotations

from review.core.multi_pickers import refresh_face as _face
from review.domain.fold_change_scopes import plots_held
import logging

import shiboken6

from review.core.channel_state_controller import col_for_scatter_axis
from review.core.csv_export import write_csv_rows
from review.core.threshold_note import cut_applies
from review.domain.baseline_reliability import REASON as WEAK_BASELINE
from review.domain.numeric import is_number
from core.safe import swallow
from review.domain.sample_variables import NAME_JOIN, NUMBER
from review.features.response.collect import (
    Y_EVENTS, Y_FRACTION, Y_MEAN, ResponseData, collect_response, empty_reason,
    fit_curves, y_metric_for_key,
)
from review.features.response.renderer import draw_response
from review.features.response.response_compute import (
    FIT_LABELS, FIT_MODELS, FIT_NONE, ec50_shifts, ec50_text, shift_text,
    spans_enough_decades,
)

_logger = logging.getLogger("review")

#: What the X combo says when the plate has no Number variable to offer. Names
#: the fix rather than the lack: a user here has no way to guess that the answer
#: lives on a sub-tab of a different pane.
NO_VARIABLE_HINT = "No Number variable — define one on Home → Variables"


def _widget(ctx, name):
    """The widget registered under *name*, or ``None`` when there is none or it is gone: the Curves and Fit pages are
    built for the inspector when they open and deleted when they leave, so a control on them is live only while its
    page is on show."""
    widget = ctx.widgets.get_or_none(name)
    return widget if widget is not None and shiboken6.isValid(widget) else None


def numeric_variables(ctx) -> list:
    """The plate's Number variables, which are the only ones with an axis.

    A Text variable groups and colours perfectly well; it just has nowhere to
    sit on a numeric x, and offering it here would produce a plot whose x order
    was the order someone happened to type the values in.
    """
    vset = getattr(ctx.state.selection, "variables", None)
    return [v for v in (getattr(vset, "variables", ()) or ())
            if v.kind == NUMBER]


def selected_variable_id(ctx) -> str:
    """The variable on the x axis: the slice's, kept in step with what the plate offers by
    :func:`reconcile_x_variable`. State, not the X control, so a headless path (an export, a restore) reads it too."""
    slice_ = ctx.state.feature_slice("response")
    return str(getattr(slice_, "x_variable_id", "") or "") if slice_ is not None else ""


def x_variable_label(variable) -> str:
    """How the X list names a Number variable: ``Dose (µM)``, or the bare name without a unit."""
    return f"{variable.name} ({variable.unit})" if variable.unit else variable.name


def selected_x_text(ctx) -> str:
    """What the X control reads now: the chosen variable's label, or the hint when the plate has none to offer."""
    chosen = selected_variable_id(ctx)
    for variable in numeric_variables(ctx):
        if variable.id == chosen:
            return x_variable_label(variable)
    return NO_VARIABLE_HINT if not numeric_variables(ctx) else ""


#: What the Series combo says when no split is wanted. Kept first in the list so
#: the tab opens on the behaviour it has always had, and what the menu's
#: clear-everything action is called.
NO_SERIES_LABEL = "None"


def series_variables(ctx) -> list:
    """Every variable that could split the curves — Text *and* Number.

    Text and Number both, unlike the X combo: a plate varying dose against
    *seeding density* has two numeric variables and either could reasonably be
    the axis while the other names the curves. The X variable itself is
    excluded by :func:`refresh_series_control`, since a series on the axis
    variable draws one curve per dose with a single point on each.
    """
    vset = getattr(ctx.state.selection, "variables", None)
    return list(getattr(vset, "variables", ()) or ())


def selected_series_ids(ctx) -> list[str]:
    """The chosen series variables, in the order the user picked them.

    Read from the slice rather than from the control, because the control is a
    menu that is rebuilt every time it opens and the order is the user's: a
    figure split by cell line and then by RNA labels its curves
    ``HeLa · shGFP``, and reversing that pair would relabel every curve on a
    redraw.
    """
    slice_ = ctx.state.feature_slice("response")
    ids = list(getattr(slice_, "series_variable_ids", ()) or []) if slice_ else []
    on_x = selected_variable_id(ctx)
    offered = {v.id for v in series_variables(ctx)}
    return [vid for vid in ids if vid in offered and vid != on_x]


def toggle_series_variable(ctx, variable_id: str, on: bool) -> None:
    """Add or remove one series variable, keeping the rest in their order.

    Appended rather than inserted, so the order is the order they were chosen —
    which is the order the curve labels read in, and the order the legend sorts
    by. Removing and re-adding one moves it to the end, which is the only
    reordering control this needs to be worth building.
    """
    slice_ = ctx.state.feature_slice("response")
    if slice_ is None or not variable_id:
        return
    ids = [vid for vid in (slice_.series_variable_ids or []) if vid != variable_id]
    if on:
        ids.append(variable_id)
    slice_.series_variable_ids = ids


def series_button_text(ctx) -> str:
    """What the Series button says: the variables it is splitting by.

    Their names rather than a count, because the reader needs to know *which*
    two a figure of four curves is crossing, and the button is the only place
    on screen that says so once the menu is closed.
    """
    chosen = set(selected_series_ids(ctx))
    names = [v.name for v in series_variables(ctx) if v.id in chosen]
    # In the user's own pick order, not the variable list's.
    order = {vid: i for i, vid in enumerate(selected_series_ids(ctx))}
    by_id = {v.id: v.name for v in series_variables(ctx)}
    names = [by_id[vid] for vid in sorted(order, key=order.get) if vid in by_id]
    return f"Series: {NAME_JOIN.join(names)}" if names else f"Series: {NO_SERIES_LABEL.lower()}"


def set_series_variables(ctx, chosen) -> None:
    """The Series list's ticks, as the order the user picked in.

    The list hands back the ticked variables in *its* order, which is the variable list's; the curve labels read in
    the order of the picks (a figure split by cell line and then by RNA labels its curves ``HeLa · shGFP``), and
    reversing that pair would relabel every curve on a redraw. So a variable still ticked keeps its place, one newly
    ticked goes to the end (in the list's order when several arrive at once, as All does), and one unticked leaves.
    """
    wanted, have = set(chosen), set(selected_series_ids(ctx))
    on_x = selected_variable_id(ctx)
    for variable in [v for v in series_variables(ctx) if v.id != on_x]:
        if (variable.id in wanted) != (variable.id in have):
            toggle_series_variable(ctx, variable.id, variable.id in wanted)


def apply_series_choice(ctx, chosen) -> None:
    """A change in the Series list: the order rule, then the controls and the figure follow."""
    set_series_variables(ctx, chosen)
    refresh_series_control(ctx)
    redraw_response(ctx)


def refresh_series_control(ctx) -> None:
    """Drop any series variable that is no longer offered, and repaint the button.

    Rebuilt on every redraw because the X combo can move under it: picking
    ``Dose`` as the axis while ``Dose`` was a series has to drop it rather than
    draw one curve per dose. A pick survives whenever it still makes sense, the
    same rule ``refresh_x_combo`` follows.
    """
    slice_ = ctx.state.feature_slice("response")
    if slice_ is not None:
        kept = selected_series_ids(ctx)
        if kept != list(slice_.series_variable_ids or []):
            slice_.series_variable_ids = kept
    button = _widget(ctx, "_response_series_btn")
    if button is not None:
        _face(button, series_button_text(ctx))
    curves = _widget(ctx, "_response_curves_btn")      # the Data row that reads X and the series
    if curves is not None:
        from review.core import inspector_panels

        inspector_panels.refresh(curves)


def open_series_selector(ctx) -> None:
    """The checkbox menu behind the Series button.

    A menu rather than a second combo: the number of variables a plate can be
    split by is the number of variables it has, and a control that offers two
    of them is the single-select combo this replaced wearing a wider coat.
    """
    from review.core.inspector_pages import open_multi_select

    button = _widget(ctx, "_response_series_btn")
    if button is None:
        return
    on_x = selected_variable_id(ctx)
    offered = [v for v in series_variables(ctx) if v.id != on_x]
    items = [(v.id, f"{v.name} ({v.unit})" if v.unit else v.name) for v in offered]

    def _apply(chosen: list) -> None:
        apply_series_choice(ctx, chosen)

    open_multi_select(ctx, button, key="response/series", title="Series", items=items,
                      checked=list(selected_series_ids(ctx)), on_change=_apply,
                      empty_text="No other variable to split by.")


#: The Property label that is not a column, re-exported from the shared metric
#: vocabulary. It used to be defined here, and the aggregate Scatter tab and its
#: batch export each spelled the same literal for themselves — three copies of a
#: string all three compare against, which is how one of them silently stops
#: matching. It lives in ``data.metric_labels`` now, with the key it resolves to
#: beside it; the name stays importable from here because this tab's readers use
#: it under that name.
from review.data.metric_labels import FRACTION_LABEL  # noqa: E402
from review.data.metric_labels import SYNTHETIC_METRIC_LABEL_TO_KEY  # noqa: E402


def response_channel_label(ctx) -> str:
    """The channel this tab measures, as the combo's **label**.

    Its own, falling back to the shared channel's label — ``active_channel_label``
    rather than the raw ``active_channel``, because the two differ for every
    entry kind: a real channel's token is ``gfp`` where the combo says ``GFP``,
    and a ratio's is ``ratio:GFP/MCHERRY`` where the combo says ``GFP/MCHERRY``.
    Comparing the token against the combo with a case-sensitive ``findText``
    left the box reading ``GFP`` while the tab drew ``MCHERRY``.

    A pinned channel the current dataset does not offer is dropped rather than
    kept: it names a column no frame has, and the combo would show the fallback
    while the figure asked for the pin.
    """
    from review.core.channel_state_controller import active_channel_label

    slice_ = ctx.state.feature_slice("response")
    own = str(getattr(slice_, "channel", "") or "") if slice_ else ""
    if own and own in _offered_channel_labels(ctx):
        return own
    with swallow("read the shared channel's label for the response tab"):
        return str(active_channel_label(ctx) or "")
    return ""


def _offered_channel_labels(ctx) -> set[str]:
    """The labels the Channel list offers (every plot tab's: ``channel_state_controller.plot_channel_options``)."""
    from review.core.channel_state_controller import plot_channel_options

    return {o.value for o in plot_channel_options(ctx) if o.enabled}


#: Back-compat alias. ``response_channel`` returned a label and is still read
#: by the tab builder and the tests under that name.
def response_channel(ctx) -> str:
    return response_channel_label(ctx)


def response_metric_label(ctx) -> str:
    """The Property label this tab draws, falling back to the shared metric."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL

    slice_ = ctx.state.feature_slice("response")
    own = str(getattr(slice_, "metric_label", "") or "") if slice_ else ""
    if own:
        return own
    shared = str(getattr(ctx.state.channel, "active_metric", "") or "")
    return METRIC_KEY_TO_LABEL.get(shared, "Mean Intensity")


def response_draws_fraction(ctx) -> bool:
    return response_metric_label(ctx) == FRACTION_LABEL


def response_val_col(ctx) -> str:
    """The column the stats producers should read for this tab.

    **Through the aggregate Scatter tab's own resolver, not a second one.**
    Composing ``f"{channel}_{metric}"`` here was wrong for three of the entry
    kinds the Channel combo offers, and wrong on the *untouched* path where the
    tab simply follows the band: a ratio's active channel is ``GFP/MCHERRY``
    and its column is ``ratio:GFP/MCHERRY``, a shape feature's are both
    ``shape_area``, and pasting a metric onto either produced a column no frame
    has — so ``resolve_value_series`` returned a NaN Series and the figure drew
    nothing, with the empty state naming a cause that was not the cause.

    ``col_for_scatter_axis`` already branches on ``is_ratio_key`` and
    ``is_shape_column`` through ``label_to_channel_key``, lowercases the token,
    and maps ``fraction_above_threshold`` to the channel's mean-intensity
    column — which is exactly this tab's rule, because the fraction is the
    share of cells whose mean intensity clears the ON cutoff. One definition,
    reached from both tabs.
    """
    channel = response_channel_label(ctx)
    if not channel:
        return str(getattr(ctx.state.channel, "active_val_col", "") or "")
    return col_for_scatter_axis(ctx, channel, response_metric_key(ctx))


def response_metric_key(ctx) -> str:
    """The tab's Property as a **key** — what the column resolvers take.

    The combo holds display labels, and the fraction and the events count are
    the entries with no metric of their own: each counts cells whose *mean
    intensity* clears the ON cutoff, so each carries its own key and the column
    resolver maps it back to the mean-intensity column. Named here because two callers want it —
    the column and the title's threshold qualifier — and a second inline
    ``METRIC_LABEL_TO_KEY.get`` beside the first is how the two come to disagree
    about what the tab is drawing.
    """
    from review.data.metric_labels import METRIC_LABEL_TO_KEY

    label = response_metric_label(ctx)
    if label in SYNTHETIC_METRIC_LABEL_TO_KEY:
        return SYNTHETIC_METRIC_LABEL_TO_KEY[label]
    return METRIC_LABEL_TO_KEY.get(label, "mean_intensity")


def response_channel_key(ctx) -> str:
    """The tab's channel as a **key** — the lowercase token or ``ratio:…``.

    The combo holds display labels; every other channel consumer stores the
    key, converting through ``channel_key_for_label`` at the point of choice.
    This tab stored the raw label and composed a column from it, which survived
    for real channels only on ``resolve_value_series``'s case-fold fallback —
    a shim its own comment describes as legacy — and not at all for ratios.
    """
    from review.core.channel_state_controller import channel_key_for_label

    label = response_channel_label(ctx)
    return channel_key_for_label(ctx, label) if label else ""


def on_response_channel_changed(ctx, label: str) -> None:
    """Store the tab's own channel (the label the Channel control chose); its Property list is reshaped for it on the
    redraw.

    Its own, and deliberately **not** written back to
    ``ctx.state.channel.active_channel``: this control moving Bar and Line is
    the surprise a tab-local control exists to avoid, and it is how the
    aggregate Scatter tab's pair already behaves.
    """
    slice_ = ctx.state.feature_slice("response")
    if slice_ is None:
        return
    slice_.channel = str(label or "")
    redraw_response(ctx)


def on_response_metric_changed(ctx, label: str) -> None:
    slice_ = ctx.state.feature_slice("response")
    if slice_ is None:
        return
    slice_.metric_label = str(label or "")
    redraw_response(ctx)


def refresh_response_metric_combo(ctx) -> None:
    """Reshape the Property list for the chosen channel, fraction included: the Property control's options follow
    the channel (``controls.ResponseStore.metric_options``, through the shared ``metric_options`` with
    ``include_fraction=True`` — the same rules the aggregate Scatter tab's lists follow), so this is a re-read."""
    refresh_controls(ctx)


def reconcile_x_variable(ctx) -> None:
    """Keep the user's pick of X where it survives, else the first Number variable, else none.

    ``domain/plot_members`` needs the axis variable — under a *Group by* this tab pools into the cross of the axis
    with what splits its curves — and reads it off the slice. The slice is where the choice lives (the X control is
    a spec bound to it), and this is the one place that decides it falls back: it runs on every redraw and after a
    restore, because the plate's variables can change under a stored pick.
    """
    slice_ = ctx.state.feature_slice("response")
    if slice_ is None:
        return
    offered = [v.id for v in numeric_variables(ctx)]
    keep = str(slice_.x_variable_id or "")
    slice_.x_variable_id = keep if keep in offered else (offered[0] if offered else "")


def refresh_controls(ctx) -> None:
    """Re-read every spec-built control of the page from the state (``ui.controls.binding.Binder``)."""
    binder = _widget(ctx, "_response_binder")
    if binder is not None:
        binder.refresh()


def refresh_x_combo(ctx) -> None:
    """List the Number variables, keeping the user's pick where it survives: reconcile the slice, show it."""
    reconcile_x_variable(ctx)
    refresh_controls(ctx)


def _tp_state(ctx) -> dict:
    slice_ = ctx.state.feature_slice("response")
    return slice_.tp_selections if slice_ is not None else {}


def available_timepoints(ctx) -> list[float]:
    """Every timepoint the open dataset holds, ascending.

    Through ``timepoint_sync.plottable_timepoints`` — the same answer the Bar
    tab's picker takes. This asked ``data_loading.get_all_timepoints`` instead,
    which reads only the numeric ``timepoint_hours`` column: on a plate whose
    filename schema has no timepoint slot that column is NaN in every row, so
    the picker offered nothing, the button read "Timepoints: none" and the
    figure was empty — while every other tab listed the plate's timepoints and
    drew it. The aggregator files those rows at 0.0, which is what the shared
    helper returns, so asking for it draws them.

    It is also read on every redraw, and the old route walked every loaded
    well's rows to answer — a gate mask and a numeric coercion per well, per
    repaint, to recompute something the dataset already caches.
    """
    with swallow("read the dataset's timepoints for the response curve"):
        from review.core.timepoint_sync import plottable_timepoints
        return [float(t) for t in plottable_timepoints(ctx)]
    return []


def sync_timepoint_menu(ctx) -> None:
    """Seed the picker from the dataset, keeping what the user already chose.

    **Seeded from the shared ``focus_timepoint``, and never writing it.** That
    field is cross-tab; writing it here would move Heat Map and Distribution to
    whatever this tab happened to open on. Seeding with *one* timepoint and not
    all of them is the other half: a twelve-timepoint plate opened as twelve
    overlapping curves per condition is not a plot anyone can read, and a user
    who wants that can ask for it.

    An already-populated selection with everything off is left alone — that is
    a state the user chose, and re-seeding it would override them every redraw.

    **Reconciled in both directions.** This used to drop the timepoints the
    dataset lacks and stop, which meant a stored selection could only ever
    shrink: a tab whose selection was saved while the picker offered one
    timepoint went on offering that one after the dataset gained the rest,
    because the saved dict was non-empty and was taken as the whole answer. It
    is a real state and not a hypothetical — the release before this one could
    not see a plate's timepoints at all, so every selection saved under it says
    ``{"0": True}`` — and it is invisible from the tab, which reports what it
    holds rather than what the plate has. The user's on/off answers are kept
    for the timepoints they were made about; timepoints they have never been
    asked about are added **off**, so a plate that gains a timepoint offers it
    without silently drawing it.
    """
    slice_ = ctx.state.feature_slice("response")
    if slice_ is None:
        return
    available = [f"{t:g}" for t in available_timepoints(ctx)]
    existing = dict(slice_.tp_selections)
    if existing and any(tp in existing for tp in available):
        # The stored selection is about *this* plate: keep every answer the
        # user gave, including all-off, and offer the timepoints they were
        # never asked about — off, so a plate that gains one does not silently
        # start drawing it.
        slice_.tp_selections = {tp: bool(existing.get(tp, False))
                                for tp in available}
        return
    # Either nothing is stored, or what is stored names a plate this is not —
    # a different dataset opened into the same session. Seed afresh rather than
    # leaving a picker whose entries belong to something else.
    if not available:
        slice_.tp_selections = {}
        return
    available = set(available)
    focus = getattr(ctx.state.plot, "focus_timepoint", None)
    seed = f"{float(focus):g}" if focus is not None else sorted(available, key=float)[0]
    if seed not in available:
        seed = sorted(available, key=float)[0]
    slice_.tp_selections = {tp: (tp == seed) for tp in sorted(available, key=float)}


def timepoints_for(ctx) -> list[float]:
    """The timepoints to draw, ascending. Empty means the user turned them off."""
    return sorted(float(tp) for tp, on in _tp_state(ctx).items() if on)


def apply_timepoint_choice(ctx, chosen) -> None:
    """A change in the Timepoints list. One repaint per change, from the state the user asked for: All and None arrive
    here once, not once per timepoint."""
    picked = set(chosen)
    for tp in list(_tp_state(ctx)):
        _tp_state(ctx)[tp] = tp in picked
    update_timepoint_button(ctx)
    redraw_response(ctx)


def open_timepoint_selector(ctx) -> None:
    """The Bar tab's checkbox menu, over this tab's own selection.

    With its All / None pair too. A twelve-timepoint plate is twelve clicks to
    see the whole series and twelve more to get back, and the tab a click away
    offers both — a picker that is the same control minus two actions reads as
    the one that is broken.
    """
    from review.core.inspector_pages import open_multi_select

    button = _widget(ctx, "_response_tp_button")
    if button is None:
        return
    sync_timepoint_menu(ctx)
    order = sorted(_tp_state(ctx).keys(), key=float)

    def _apply(chosen: list) -> None:
        apply_timepoint_choice(ctx, chosen)

    open_multi_select(ctx, button, key="response/timepoints", title="Timepoints", items=order,
                      checked=[tp for tp in order if _tp_state(ctx).get(tp)], on_change=_apply,
                      empty_text="No timepoints in this dataset.")


def update_timepoint_button(ctx) -> None:
    """The button carries its own readout, as the Bar tab's does.

    Through the shared ``multiselect_button_text``, so it reads "2 of 5"
    rather than "2 selected". The count alone cannot say whether the other
    three are unticked or simply not there, and this tab's failure mode was
    exactly that: a picker with nothing in it, reading "0 selected", which is
    also what a user who unticked everything sees.
    """
    button = _widget(ctx, "_response_tp_button")
    if button is None:
        return
    _face(button, timepoint_button_text(ctx))


def timepoint_button_text(ctx) -> str:
    """What the Timepoints button says: ``Timepoints: 2 of 5`` (``ui_helpers.multiselect_button_text``)."""
    from review.core.ui_helpers import multiselect_button_text

    return multiselect_button_text("Timepoints", _tp_state(ctx))


def response_data(ctx):
    """The curves for the current X and timepoints.

    Seeds the timepoint selection itself rather than relying on a redraw having
    run first: the CSV export goes through here too, and an export that produced
    no rows because the figure happened not to have been drawn yet would be an
    empty file with no explanation.
    """
    sync_timepoint_menu(ctx)
    variable_id = selected_variable_id(ctx)
    if not variable_id:
        return ResponseData()
    # Both layers, from the seam that owns which is which: *Group by* splits
    # the curves outermost and the tab's own *Series* inside it. Passing the
    # Series combo alone here is what made the plate-wide grouping do nothing
    # on this tab but empty it — the members were pooled across the axis and
    # every one of them rolled up to "wells disagree".
    from review.domain.plot_members import response_split_variables

    return collect_response(
        ctx, variable_id, timepoints_for(ctx), response_split_variables(ctx),
        y_metric_for_key(response_metric_key(ctx)),
        val_col=response_val_col(ctx))


def redraw_response(ctx) -> None:
    """Repaint the figure. Safe before the tab is built.

    **The shortfall is not pushed to the status line.** ``notify.set_status``
    writes the *persistent* status bar, and a redraw that succeeds has no reason
    to write anything — so the sentence outlived its condition: fill in the
    missing dose and the figure's caption clears while the bar goes on saying
    the dose is missing, contradicting the plot above it with no redraw able to
    correct it. It is the same defect the bar tab's significance note was moved
    off the status line for. The caption and the empty state carry it instead,
    and they cannot go stale: the redraw that resolves the condition is the
    redraw that clears them. The status line is still used for the two things
    it is right for — reporting an action the user just took, where there is no
    figure to write on.
    """
    if plots_held(ctx):  # a load draws the visible tab once, at its end (core/plot_hold.py)
        return
    ax = _widget(ctx, "_response_ax")
    canvas = _widget(ctx, "_response_canvas")
    if ax is None or canvas is None:
        return
    reconcile_x_variable(ctx)
    refresh_series_control(ctx)
    data = response_data(ctx)
    update_timepoint_button(ctx)
    log_x = resolved_log_x(ctx, ax.figure, data)
    if log_x and not _log_x_was_asked_for(ctx, ax.figure):
        data.scale_notice = (
            f"{data.variable_name or 'x'} drawn logarithmic from the values "
            f"in use — set it in Properties to override")

    fits = response_fits(ctx, data)
    # The controls follow what is about to be drawn: the series on offer to compare against, the X the plate still has.
    remember_compare_choices(ctx, data)
    refresh_controls(ctx)
    draw_response(ctx, ax, data,
                  log_x=log_x,
                  log_base=resolved_log_base(ctx, ax.figure),
                  title=_figure_title(ctx, data),
                  ylabel=_y_label(ctx, data),
                  variable_chosen=bool(selected_variable_id(ctx)),
                  timepoints_chosen=bool(timepoints_for(ctx)),
                  fits=fits,
                  shifts=response_shifts(ctx, data, fits))

    from review.core.observation_band import stamp_cells_footer
    from review.core.plot_style import apply_export_style_to_current
    stamp_cells_footer(ctx, ax.figure)        # a nanowell plate's cells: say they are pooled from its nanowells
    apply_export_style_to_current(ctx, ax.figure, canvas)
    canvas.draw_idle()


def on_x_variable_changed(ctx) -> None:
    reconcile_x_variable(ctx)
    redraw_response(ctx)


def _empty_reason(ctx, data) -> str:
    """This tab's empty-state sentence for *data*, with the controls' state."""
    return empty_reason(data,
                        variable_chosen=bool(selected_variable_id(ctx)),
                        timepoints_chosen=bool(timepoints_for(ctx)))


def blank_if_undefined(value) -> str:
    """A number, or an empty cell for one that was never computed.

    ``err`` is deliberately NaN for a spread that could not be defined — one
    replicate has no spread, and §7's rule is that undefined must not be written
    as zero. ``f"{nan:g}"`` renders the literal ``nan``, which is a third token
    for the same idea: the rest of the app's exports blank the cell
    (``features/export/service._num`` / ``spread_cell``), and two guards
    already pin that — ``test_events_csv_columns`` and
    ``test_fov_label_integrity``. One exporter with its own spelling is how a
    reader ends up believing the two mean different things.

    The test is ``domain.numeric.is_number``, the same predicate those
    exporters use, rather than a hand-rolled ``value != value``: that catches a
    NaN and passes an **infinity** straight through as the literal ``inf``,
    which is no more a measured spread than a NaN is and which a division by a
    vanishing denominator can produce.
    """
    return f"{float(value):g}" if is_number(value) else ""


def export_response_csv(ctx) -> None:
    """Write the drawn points, **and a row per member that was left out**.

    The omitted rows carry an empty x and a reason, because a CSV of eight
    groups that lists five is the same silent substitution as a figure of eight
    groups that draws five — and a spreadsheet is exactly where someone counts
    rows and believes the total.
    """
    data = response_data(ctx)
    if not data.has_points() and not data.omitted and not data.non_numeric:
        # Refused rather than written empty. A CSV with a header and no rows is
        # indistinguishable from a plate that genuinely had nothing to say, so
        # the refusal carries the figure's own reason — the same sentence, which
        # names the fix rather than the lack.
        with swallow("report that there is nothing to export"):
            ctx.notify.set_status(
                f"Nothing to export. {_empty_reason(ctx, data)}".strip())
        return
    # A ``series`` column even when no series is chosen, where it is simply
    # blank. A column that appears and disappears with a control makes two
    # exports of the same plate un-diffable and breaks any script reading it by
    # position, and a blank cell already means "this figure had no series".
    # ``spread_unit`` beside ``n`` because they count different things once
    # Spread: FOV is on: ``n`` is the member's loaded wells, and the error is
    # taken across pooled FOVs. Without the unit stated, a reader reconstructing
    # SD as ``SEM x sqrt(n)`` gets a number from two columns that do not belong
    # to the same denominator — a wrong value produced from a correct file.
    header = ["member", "series", "timepoint", "x", "x_label", "y", "err", "n",
              "spread_unit", "reason", "unreliable"]
    unit = data.replicate_unit
    rows = [
        [p.member, c.series_label, f"{c.timepoint:g}", f"{p.x:g}", p.label,
         f"{p.y:g}", blank_if_undefined(p.err), str(p.n), unit, "",
         WEAK_BASELINE if p.weak else ""]
        for c in data.curves for p in c.points
    ]
    rows += [[member, "", "", "", "", "", "", "", "", reason]
             for member, reason in data.omitted]
    rows += [[member, "", "", "", "", "", "", "", "", "value is not a number"]
             for member in data.non_numeric]
    rows += _fit_rows(ctx, data)
    write_csv_rows(ctx, "response_curve", header, [row + [""] * (len(header) - len(row)) for row in rows])


def _fit_rows(ctx, data) -> list[list[str]]:
    """This tab's fit rows and EC50-shift rows, from its own popover's settings."""
    fits = response_fits(ctx, data)
    return (response_fit_rows(data, fits)
            + response_shift_rows(data, response_shifts(ctx, data, fits)))


def response_shift_rows(data, shifts: dict) -> list[list[str]]:
    """One row per compared curve: the EC50 ratio against the reference series.

    The ratio goes in ``y`` — it is a derived value, not a dose, so it does not
    belong among the doses in ``x`` the way an EC50 does — and the readable
    form with its interval in ``x_label``. A comparison that could not be made
    still gets its row, carrying the reason. The reference curve's own row
    reads ``reference`` with a ratio of 1, so a reader can see which curve
    every other ratio is over.
    """
    labels = {c.key: c.series_label for c in data.curves}
    rows = []
    for key, shift in sorted((shifts or {}).items()):
        timepoint, _series_id = key
        ratio = f"{shift.ratio:g}" if shift.ok and shift.ratio is not None else ""
        rows.append(["ec50 shift", labels.get(key) or "", f"{timepoint:g}", "",
                     shift_text(shift), ratio, "", "", "",
                     "" if shift.ok else shift.reason])
    return rows


# ── comparing curves ─────────────────────────────────────────────────────────

def compare_series_id(ctx) -> str:
    """The reference series id from this tab's slice, or ``""``."""
    slice_ = ctx.state.feature_slice("response")
    return str(getattr(slice_, "compare_series_id", "") or "") if slice_ else ""


def response_shifts(ctx, data, fits: dict) -> dict:
    """``{curve key: EC50Shift}`` against the chosen reference, or ``{}``.

    Empty when the reference series is not among the curves drawn: a saved
    reference whose value has since been hidden or unassigned compares nothing,
    and the control then reads ``None`` (``controls.ResponseStore``) so the
    control and the figure agree.
    """
    reference = compare_series_id(ctx)
    if not reference or reference not in {c.series_id for c in data.curves}:
        return {}
    return ec50_shifts(fits, reference)


def compare_choices(data) -> list[tuple[str, str]]:
    """``(label, series id)`` for every series drawn, in legend order."""
    seen: dict[str, str] = {}
    for curve in data.curves:
        if curve.series_id and curve.series_id not in seen:
            seen[curve.series_id] = curve.series_label or curve.series_id
    return [(label, sid) for sid, label in seen.items()]


def set_compare_series(ctx, series_id: str) -> None:
    slice_ = ctx.state.feature_slice("response")
    if slice_ is None:
        return
    slice_.compare_series_id = str(series_id or "")
    redraw_response(ctx)


def remember_compare_choices(ctx, data) -> None:
    """Record the series being drawn as the ones the Compare EC50 to control offers.

    The control (``controls.py``) is disabled — and says why — without a fit model and at least two series, because
    an EC50 shift needs two fitted curves. The stored choice is left alone when it is not on offer (the series may
    come back on the next redraw); the control shows ``None`` meanwhile, which is what :func:`response_shifts` draws.
    """
    slice_ = ctx.state.feature_slice("response")
    if slice_ is not None:
        slice_.compare_offered = compare_choices(data)


def response_fit_rows(data, fits: dict) -> list[list[str]]:
    """One row per fitted curve, in the columns the point rows already use.

    The EC50 goes in ``x`` because that is what it is — a dose on the same
    axis — and its interval and the model go in ``x_label``, so a reader
    sorting the file by x finds the EC50 among the doses it sits between.

    A refused fit still gets a row, carrying its reason. Dropping it would
    leave a spreadsheet whose fits are all successful, which is the same silent
    substitution as a figure that draws five of eight groups.

    *fits* is passed rather than derived so Batch Export, whose fit model and
    pinned plateaus are its own panel's rather than this tab's popover's, writes
    the same rows in the same columns — one CSV shape for one kind of figure.
    """
    labels = {c.key: c.series_label for c in data.curves}
    rows = []
    for key, fit in sorted(fits.items()):
        timepoint, series_id = key
        ec50 = f"{fit.ec50:g}" if fit.ok and fit.ec50 is not None else ""
        # The series goes in its own column, the same one the point rows use,
        # because a file whose fit rows all read ``fit (4pl)`` cannot say which
        # curve each EC50 came from — and with two series that is two numbers a
        # reader has no way to tell apart.
        series = labels.get(key) or ""
        rows.append([f"fit ({fit.model})", series, f"{timepoint:g}", ec50,
                     ec50_text(fit, data.unit), "", "", "", "",
                     fit.reason])
    return rows


# ── the fit ─────────────────────────────────────────────────────────────────

def fit_settings(ctx) -> tuple[str, float | None, float | None]:
    """``(model, fixed_top, fixed_bottom)`` from this tab's slice."""
    slice_ = ctx.state.feature_slice("response")
    if slice_ is None:
        return FIT_NONE, None, None
    model = str(getattr(slice_, "fit_model", FIT_NONE) or FIT_NONE)
    if model not in FIT_MODELS:
        model = FIT_NONE
    return model, getattr(slice_, "fit_top", None), getattr(slice_, "fit_bottom", None)


def response_fits(ctx, data) -> dict:
    """``{timepoint: FitResult}`` for the figure as the popover has it set."""
    model, top, bottom = fit_settings(ctx)
    return fit_curves(data, model, fixed_top=top, fixed_bottom=bottom)


def set_fit_model(ctx, model: str) -> None:
    slice_ = ctx.state.feature_slice("response")
    if slice_ is None:
        return
    slice_.fit_model = model if model in FIT_MODELS else FIT_NONE
    redraw_response(ctx)


def set_fit_bound(ctx, which: str, text: str) -> None:
    """Pin ``top`` or ``bottom`` to *text*, or free it when *text* is blank.

    A field that cannot be parsed frees the parameter and says so, rather than
    keeping the last good value: a user who typed ``1OO`` and got a curve fitted
    to a top of 100 would have no way to tell that the figure was not answering
    the question they asked.
    """
    slice_ = ctx.state.feature_slice("response")
    if slice_ is None:
        return
    attribute = "fit_top" if which == "top" else "fit_bottom"
    text = (text or "").strip()
    if not text:
        setattr(slice_, attribute, None)
    else:
        try:
            setattr(slice_, attribute, float(text))
        except ValueError:
            setattr(slice_, attribute, None)
            with swallow("report an unreadable fit bound"):
                ctx.notify.set_status(
                    f"{which.title()} is not a number — left free.")
    redraw_response(ctx)


def fit_model_labels() -> list[tuple[str, str]]:
    """``(label, model_id)`` in offer order, for the popover's combo."""
    return [(FIT_LABELS[model], model) for model in FIT_MODELS]


def response_y_label(data=None, *, channel: str, metric_label: str) -> str:
    """The measurement axis, and the normalisation applied to it.

    The suffix is not decoration. A normalised value on an axis labelled with
    the raw measurement is a number that does not mean what the axis says it
    means, which is the one thing a figure must never do — and this tab shares
    its fold-change state with the Bar and Line tabs, so the axis can become
    normalised without anything on this page being touched.

    *channel* and *metric_label* are arguments rather than reads of this tab's
    combos, because Batch Export draws the same curves from its own controls and
    an axis label it spelled for itself would be a second vocabulary for one
    measurement. :func:`_y_label` is the tab's own call, which supplies them
    from the combos.
    """
    channel = (channel or "").upper()
    if getattr(data, "y_metric", Y_MEAN) == Y_FRACTION:
        # Not the channel's Property. The fraction is a different quantity from
        # whatever the Property names, computed against the ON cutoff, and an
        # axis reading "GFP mean intensity" over a curve of fractions is the one
        # thing a figure must never do.
        label = " ".join(part for part in (channel, "fraction above threshold")
                         if part)
    elif getattr(data, "y_metric", Y_MEAN) == Y_EVENTS:
        # A count of cells over the ON cutoff, for the same reason: not the
        # Property the combo would otherwise name.
        label = " ".join(part for part in (channel, "events above threshold (N)")
                         if part)
    else:
        label = " ".join(part for part in (channel, (metric_label or "").lower())
                         if part)
    suffix = getattr(data, "normalised_label", None)
    if suffix is None:
        suffix = getattr(data, "normalised", "") if data is not None else ""
    return f"{label} {suffix}".strip() if suffix else label


def _y_label(ctx, data=None) -> str:
    """This tab's y axis label, from its own Channel and Property combos."""
    return response_y_label(data, channel=response_channel(ctx),
                            metric_label=response_metric_label(ctx))


def _measurement_title(ctx, data) -> str:
    """What is plotted, in the words the Bar and Line titles use.

    ``GFP Mean Intensity (above threshold) ± SEM ÷ control`` — the channel, the
    Property, the threshold qualifier, the spread the error bars are, and the
    normalisation. Assembled from the same helpers those tabs assemble it from
    (``metric_labels.threshold_qualifier`` / ``spread_label``,
    ``fold_change``'s suffix, carried here on ``data.normalised``) rather than
    spelled again, because three tabs describing one measurement in two
    vocabularies is how a reader ends up believing they are two measurements.

    The **fraction** is its own quantity rather than the channel's Property, so
    it takes neither the Property's name nor the threshold qualifier: it is
    already defined against the ON cutoff, and "Fraction above threshold (above
    threshold)" says the same thing twice.
    """
    return response_measurement_title(
        data,
        channel=response_channel(ctx),
        metric_label=response_metric_label(ctx),
        draws_fraction=response_draws_fraction(ctx),
        use_sem=bool(getattr(ctx.state.plot, "use_sem", False)),
        above_threshold=cut_applies(ctx, response_val_col(ctx)),
    )


def response_measurement_title(data, *, channel: str, metric_label: str,
                               draws_fraction: bool,
                               use_sem: bool, above_threshold: bool) -> str:
    """:func:`_measurement_title` with the tab's combos passed in. *above_threshold* says whether a cutoff chooses
    the cells the mean is of (``core.threshold_note.cut_applies`` for the column drawn).

    Batch Export renders these curves from its own Channel and Property
    controls and has no combos to read, so it calls this. One function rather
    than two spellings: three tabs already describe one measurement in one
    vocabulary, and a batch figure titled differently from the tab figure of the
    same plate is how a reader comes to believe they are two measurements.
    """
    from review.data.metric_labels import spread_label, threshold_qualifier

    channel = (channel or "").upper()
    if draws_fraction or metric_label in SYNTHETIC_METRIC_LABEL_TO_KEY:
        # The fraction and the events count are both defined against the ON
        # cutoff already, so neither takes the "(above threshold)" qualifier.
        measure = " ".join(part for part in (
            channel, metric_label if metric_label in SYNTHETIC_METRIC_LABEL_TO_KEY
            else FRACTION_LABEL) if part)
    else:
        qualifier = threshold_qualifier(above_threshold)
        measure = " ".join(
            part for part in (channel, metric_label) if part
        ) + qualifier
    band = spread_label(bool(use_sem))
    # Appended verbatim, because ``data.normalised`` **is**
    # ``fold_change_suffix_for(ctx, "response")`` — the same string the Bar and
    # Line titles append, already carrying the two spaces that separate it. Any
    # separator added here would be a third space and a second spelling of a
    # clause the app already has one spelling of.
    suffix = getattr(data, "normalised", "") or ""
    return f"{measure} ± {band}{suffix}"


def _figure_title(ctx, data) -> str:
    """The figure's own title: what is plotted, when, against what.

    **The same three things the Bar and Line titles carry**, in the same order
    and the same words — the measurement with its spread, then the timepoints —
    because a reader moving between the plotting tabs should not have to work
    out that ``Response vs Dose`` and ``GFP Mean Intensity ± SEM — t = 24 h``
    are describing the same plate. This tab said only what its x axis was, so
    the two facts a reader needs to compare one saved figure with another (which
    measurement, and which moment) were on the page but not in the artifact.

    Then the x variable, which is this tab's own addition and belongs last: it
    is already the x axis label, so it is the part a reader can recover from the
    figure without the title.

    **And the Group-by shortfall, because a title survives Save.** That was
    reaching only ``set_status``, a transient line the figure does not carry, so
    a reader opening the saved PNG a month later had no way to learn that eight
    wells were left out of it. §7's rule is that the shortfall must reach the
    *artifact*.
    """
    from review.core.group_by_controller import group_by_shortfall
    from review.domain.time_rescale import (
        figure_timepoints_label as _tp_label,
        rescale_for as _rescale_for,
    )

    drawn = timepoints_for(ctx)
    parts = [_measurement_title(ctx, data)]
    # The corrected hours, and the correction stated once. This figure draws a
    # curve per timepoint and has no time axis to hang the marker on — its x is
    # dose — so the title is the only place either can appear. The legend
    # entries beside it are corrected by the renderer from the same read, so
    # the title and the key cannot name one curve two different ways.
    when = _tp_label(drawn, _rescale_for(ctx.state.plot))
    if when:
        parts.append(when)
    if data.variable_name:
        parts.append(f"vs {data.variable_name}")
    for shortfall in (group_by_shortfall(ctx), _uncrossed_grouping(ctx)):
        if shortfall:
            parts.append(shortfall)
    return " — ".join(parts)


def _uncrossed_grouping(ctx) -> str:
    """Said when a grouping is chosen and this tab could not use it.

    Under *Group by* this tab pools into the cross of the grouping with the
    axis variable, and a cross can come out empty — the two are filled on
    disjoint parts of the plate, so no well holds both. The members then fall
    back to the user's own groups rather than the figure emptying, which is the
    right answer and a **substitution**: the band reads "Group by: Cell line"
    over curves that are not grouped by cell line at all, and nothing else on
    the page would say so. ``group_by_shortfall`` cannot: it asks whether the
    grouping matched any wells, and here it did — it is the *crossing* that
    found none.
    """
    from review.domain.plot_members import crossed_response_sets

    variable_id = str(getattr(ctx.state.plot, "group_by_variable", "") or "")
    if not variable_id or not selected_variable_id(ctx):
        return ""
    if crossed_response_sets(ctx):
        return ""
    vset = getattr(ctx.state.selection, "variables", None)
    variable = vset.by_id(variable_id) if vset is not None else None
    if variable is None:
        return ""
    axis = vset.by_id(selected_variable_id(ctx))
    axis_name = axis.name if axis is not None else "the x variable"
    return (f"No well holds both {variable.name} and {axis_name}, so these "
            f"curves are your own groups rather than {variable.name}")


def _log_x_was_asked_for(ctx, fig) -> bool:
    """Whether the user has an ``x_log`` answer of their own for this figure."""
    from review.core.plot_style import figure_pref_is_set

    with swallow("read whether this figure's x_log preference is set"):
        return figure_pref_is_set(ctx, fig, "x_log")
    return False


def resolved_log_x(ctx, fig, data) -> bool:
    """Whether to draw x logarithmically: the user's choice, else the data's.

    ``x_log`` is the existing Properties toggle, stored per figure — so a
    reader can tell "the user turned it off" from "the user never touched it",
    and only the second is the tab's to decide. **Unset asks the data**: on once
    the positive doses span two decades, which is the point at which a linear
    axis puts three quarters of the points in its leftmost tenth. Defaulting to
    linear instead would mean every dose series opens unreadable and every user
    fixes it by hand before they can see anything.

    Set either way, the user's answer stands. A tab that overrode a toggle from
    the data on every redraw would be a control that does not stay where it is
    put.
    """
    from review.core.plot_style import figure_pref_is_set, figure_prefs

    with swallow("read this figure's x_log preference"):
        if figure_pref_is_set(ctx, fig, "x_log"):
            return bool(figure_prefs(ctx, fig).get("x_log"))
    return spans_enough_decades(
        [p.x for c in data.curves for p in c.points if p.x > 0])


def resolved_log_base(ctx, fig) -> float:
    """The base this figure's log x axis is drawn in — the Properties value.

    Unlike ``x_log`` there is nothing to derive from the data: a base is a way
    of reading an axis, not a property of the doses, so an unset preference is
    simply base 10. The renderer needs it in hand because it positions the
    zero-dose column one step of this base below the lowest real dose, and
    because setting the scale itself is what records the base on the axis for
    the restyle that follows.
    """
    from review.core.plot_style import (
        DEFAULT_LOG_BASE, figure_prefs, log_base_value,
    )

    with swallow("read this figure's x log base"):
        return log_base_value(figure_prefs(ctx, fig).get("x_log_base", "10"))
    return DEFAULT_LOG_BASE
