"""``agent.draw_plot``: one of six plots, drawn as asked and answered with what was actually drawn.

The figure is a saved plot's replay (``saved_plots.render``) of a record made up for the request, so an agent's plot is
drawn by the same code as a person's. The order is fixed: check every name, hold the app's state, describe the request
in it, draw, read back what the renderer had, compare, take the picture, put everything back.

The answer never repeats the request. ``drawn`` is read from the app after the draw, and a figure that differs from what
was asked, or that has nothing on it, is refused rather than returned.
"""

from __future__ import annotations

import base64
import copy
import io
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial

from agent.protocol import DrawPlot, Refused, jsonable
from domain.selections_format import make_selection
from domain.tp_match import tp_close
from review.core.lazy import lazy, lazy_names
from review.core.timepoint_sync import plottable_timepoints
from review.domain.column_histogram import counts_drawn
from review.domain.gating_state import COUNT_BANK, SPOTS3D_BANK
from review.domain.plot_members import plot_replicate_sets
from review.domain.time_rescale import figure_timepoints_label, rescale_for, stated, why_not_a_filename_hour
from util.timepoint import hours_label

from ._cell_rules import for_this_request
from ._cutoffs import leave_out_starting_cutoffs, with_given_cutoffs
from ._draw_filters import in_force
from ._draw_params import KINDS, PLATE_LAYOUT, Offered, check_names, check_shape
from ._draw_state import held_view, make_neutral
from ._draw_values import METRIC, READERS, Shown
from ._figures import caption, keep
from ._settings import InForce
from ._settings_pages import Page, page_for
from .state import DrawnFigure

_saved_gates = lazy("review.features.saved_plots.collect", "_capture_gating_block")
_store, _record = lazy_names("review.features.saved_plots.state", "get_store", "SavedPlot")
_numeric_variables = lazy("review.features.response.controller", "numeric_variables")
_heat_layout = lazy("review.features.heatmap.controller", "active_layout")
_heat_timepoints = lazy("review.features.heatmap.tab_view", "refresh_heatmap_timepoints")
_dist_timepoints = lazy("review.features.distribution.controller", "refresh_timepoints")
_bar_timepoints = lazy("review.features.barplot.controller", "update_bar_tp_menu")
_scatter_card = lazy("review.features.scatter.view_state_io", "card_for_view")

#: Rows of values in one answer. A full plate over twenty timepoints is 1,920; past this the rest are counted, not sent.
MAX_ROWS = 400
RECORD_ID = "agent-request"


@dataclass(frozen=True)
class _Plan:
    """The request with every name settled."""

    params: DrawPlot
    timepoints: list[float]
    groups: list[tuple[str, list[str]]]
    variable_id: str = ""


@dataclass
class Drawing:
    """A figure drawn as its named fields ask, with the app's state held so its settings can be read and set."""

    ctx: object
    plan: _Plan
    #: What of the person's saved view was taken off the figure, and the picture before any setting.
    taken_off: list[str]
    plain: object
    record: object
    page: Page

    def record_as_set(self):
        """A record of the page as its settings now are."""
        block = _saved_gates(self.ctx)
        # The block leaves out a cutoff that is the app's starting one, which here is one the request gave.
        if cutoffs := dict(self.ctx.state.cell_gating.thresh_frac_on):
            block["thresh_frac_on"] = cutoffs
        return _made_up_record(self.ctx, self.plan, block, self.page)

    def render(self, record):
        return _render(self.ctx, record)


@contextmanager
def drawing(ctx, params: DrawPlot) -> Iterator[Drawing]:
    """*params*' figure without its ``settings``, on the app until the block ends."""
    spec = check_shape(params)
    _need_kind(ctx, params.kind)
    variables = {v.name: v.id for v in _numeric_variables(ctx)} if spec.needs_variable else {}
    timepoints = check_names(params, Offered(
        channels=list(ctx.state.channel.fluor_channels), wells=sorted(ctx.state.dataset.well_paths or {}),
        timepoints=plottable_timepoints(ctx), variables=sorted(variables),
        known_hour=lambda h: why_not_a_filename_hour(h, plottable_timepoints(ctx), rescale_for(ctx.state.plot))))
    # The rules go on first and come off last, so the held view is of a dataset that has them.
    with for_this_request(ctx, params.cells, [c for c in (params.channel, params.channel_y) if c]), held_view(ctx, params.kind):
        groups = [] if spec.no_groups else groups_of(ctx, params.groups, params.kind)
        plan = _Plan(params, timepoints, groups, variables.get(params.variable, ""))
        block = with_given_cutoffs(ctx, _saved_gates(ctx))
        taken_off = make_neutral(ctx)
        _describe(ctx, plan)
        record = _made_up_record(ctx, plan, block)
        plain = _render(ctx, record)
        yield Drawing(ctx, plan, taken_off, plain, record, page_for(ctx, params.kind, own_groups=bool(params.groups)))


def draw_plot(ctx, params: DrawPlot) -> dict:
    """The figure *params* asks for as ``png`` (base64), ``drawn`` and the ``figure_id`` it can be saved by, or :class:`Refused`."""
    with drawing(ctx, params) as d:
        record, saved, force = d.record, d.plain, None
        if params.settings:
            force = InForce.on(d.page, params.settings)
            record, saved = force.draw(d.plain.png, d.record_as_set, d.render)
        shown = READERS[params.kind](ctx)
        _need_the_cutoff_of(params, shown)
        _compare(d.plan, shown, params.settings)
        _refuse_empty(ctx, params.kind, shown)
        png = _picture(ctx, params)
        drawn = _drawn(ctx, params.kind, shown, record.thresholds, d.taken_off)
        # Last, because reading the settings of a plain figure readies its page to have them set.
        force = force or InForce.on(d.page, {})
        drawn["settings_in_force"] = force.said()
        if d.page.grid is not None:
            drawn["layout"] = d.page.grid.name()
    figure = DrawnFigure(tab=params.kind, png=saved.png, svg=saved.svg, caption=caption(drawn), params=record.params,
                         thresholds=record.thresholds, draws_the_same=partial(_draws_the_same, saved.png, shown))
    return jsonable({"png": base64.b64encode(png).decode("ascii"), "drawn": drawn, "figure_id": keep(ctx, figure, drawn)})


def _draws_the_same(png: bytes, shown: Shown, ctx, record) -> str:
    """``""`` when *record* replayed on the dataset as it is now is the figure that read as *shown*, else what differs."""
    try:
        again = _render(ctx, record)
    except RuntimeError as exc:
        return f"All-Well could not redraw it from its settings ({exc})."
    if jsonable(READERS[record.tab](ctx)) != jsonable(shown):
        return "Redrawn from its settings it shows other values."
    return "" if again.png == png else "Redrawn from its settings it shows the same values and looks different."


def _need_kind(ctx, kind: str) -> None:
    here = [k for k in KINDS if ctx.features.get(k) is not None]
    if kind not in here:
        raise Refused(f"This build of All-Well has no {kind}. Available: {', '.join(here) or 'none'}.", here)
    if ctx.features.service("saved_plots.render") is None:
        raise Refused("This build of All-Well cannot draw a plot on request: it has no Saved Plots.")


# ── describing the request to the app ──────────────────────────────────────

def groups_of(ctx, given: list, kind: str) -> list[tuple[str, list[str]]]:
    """The groups asked for, or with none asked for the ones the app would plot now."""
    if given:
        return [(g.name, list(g.wells)) for g in given]
    shown = [(rs.name, [w for w in rs.wells if w in ctx.state.dataset.well_paths]) for rs in plot_replicate_sets(ctx)]
    shown = [(name, wells) for name, wells in shown if wells]
    if not shown:
        # The app draws one member per lit well when there is no group.
        shown = [(w, [w]) for w in sorted(ctx.state.selection.selected_wells) if w in ctx.state.dataset.well_paths]
    if not shown:
        raise Refused(f"{_placeholder(ctx, kind) or 'Nothing is selected.'} The dataset has no group or selected well; name groups.")
    return shown


def put_groups(ctx, groups: list[tuple[str, list[str]]], *, keep_own: bool = False) -> None:
    """Make *groups* the app's. *keep_own*: the plate takes none from a request, and can average the dataset's own."""
    sel = ctx.state.selection
    names: set[str] = set()
    ids: set[str] = set()
    colors: set[str] = set()
    if not keep_own:
        sel.selections = [make_selection(name=name, wells=wells, name_is_verbatim=True, used_names=names, used_ids=ids,
                                         used_colors=colors, fallback_color_idx=i)
                          for i, (name, wells) in enumerate(groups)]
    sel.active_solo_wells, sel.current_selection_id = set(), None
    # The figure's footers count over the selected wells, so they are the wells drawn.
    sel.selected_wells = {w for _name, wells in groups for w in wells}
    ctx.runtime.view_state.absent_wells = ctx.runtime.view_state.absent_solo = set()


def _describe(ctx, plan: _Plan) -> None:
    """Put the request where the plots read it."""
    params = plan.params
    if params.replicate_unit is not None:
        ctx.state.plot.use_fov_replicates = params.replicate_unit == "field"
    leave_out_starting_cutoffs(ctx)
    put_groups(ctx, plan.groups, keep_own=bool(KINDS[params.kind].no_groups))
    if params.kind == "Bar Plots":
        _bar_timepoints(ctx)
    elif params.kind == "Distribution":
        _dist_timepoints(ctx)
    elif params.kind == "Heat Map":
        _heat_timepoints(ctx, redraw=False)
        if not _heat_layout(ctx).cells:
            # The layout editor makes an empty layout and selects it on every dataset, so with none filled in the
            # plate itself is the layout.
            ctx.state.heatmap.active_layout_name = PLATE_LAYOUT


def _tab_block(plan: _Plan, have: dict, *, as_set: bool = False) -> dict:
    """The plot's own view-state block: *have*, the page's block now, with the request laid over it. *as_set* leaves what a
    setting can say (which of its two pages Scatter Plot shows, and the property on each axis) as the page has it."""
    kind, params, tps = plan.params.kind, plan.params, plan.timepoints
    if kind == "Bar Plots":
        return {**have, "timepoint_selections": _picked(have.get("timepoint_selections"), tps, "{:.4g}")}
    if kind == "Distribution":
        return {**have, "timepoint": f"{tps[0]:g}"}
    if kind == "Heat Map":
        # The block's own timepoint is applied after the shared one, and by value before by index.
        return {**have, "tp_value": tps[0]}
    if kind == "Scatter Plot":
        # Its other page, one point per well, is described too, so a setting that turns to it finds the same request there.
        asked = {f"{page}{name}": value for page in ("", "agg_") for name, value in (
            ("ch_x", params.channel), ("ch_y", params.channel_y),
            ("tp_selections", _picked(have.get(f"{page}tp_selections"), tps, "{:.1f}")))}
        plain = {"mode": "cells", **{f"{page}metric_{axis}": "Mean Intensity" for page in ("", "agg_") for axis in "xy"}}
        return {**have, **({} if as_set else plain), **asked}
    if kind == "Response Curves":
        return {**have, "x_variable_id": plan.variable_id,
                "tp_selections": _picked(have.get("tp_selections"), tps, "{:g}")}
    return dict(have)


def _picked(offered, tps: list[float], spelling: str) -> dict[str, bool]:
    """Each timepoint the page offers, on when it is asked for. Pages spell timepoints differently."""
    wanted = {spelling.format(t) for t in tps}
    return {key: key in wanted for key in {*(offered or {}), *wanted}}


def _made_up_record(ctx, plan: _Plan, block: dict, page: Page | None = None):
    """A saved plot of the request: as its named fields alone ask, or with *page* as the page's settings now are."""
    from review.persistence import view_state

    kind, plot = plan.params.kind, ctx.state.plot
    snap = copy.deepcopy(view_state.snapshot(ctx))
    snap.update(active_channel=plan.params.channel,
                active_metric=METRIC if page is None else ctx.state.channel.active_metric, active_centre_tab=kind,
                active_solo_wells=[], selections=copy.deepcopy(ctx.state.selection.selections),
                # Not in a view's snapshot, and read by every plot.
                observations="cells", pool_replicates=page is None or bool(plot.bar_pool_replicates),
                err_kind=str(plot.bar_err_kind or "sem"))
    if KINDS[kind].one_timepoint:
        snap["focus_timepoint"] = plan.timepoints[0]
    snap["tabs"] = {kind: _tab_block(plan, snap["tabs"].get(kind) or {}, as_set=page is not None)}
    if kind == "Heat Map":
        snap["tabs"][kind]["aggregation"] = ctx.state.heatmap.aggregation       # not in the page's own block either
    # The gates are the dataset's, and the figure leaves the app's starting ON cutoff out; its record has to say so.
    return _record(id=RECORD_ID, created_at="", tab=kind, title="", png_filename="", params=snap,
                   thresholds={**block, "starting_cutoffs": False}, panel_only=False)


def _render(ctx, record):
    """Replay *record*, which is in the store only for as long as that takes; the picture and vector a report keeps."""
    store = _store(ctx)
    store.ensure_loaded(ctx)
    before = list(store.records)
    store.records.append(record)
    try:
        done = ctx.features.query("saved_plots.render", ctx, record)
    finally:
        store.records[:] = before
    if done.reason:
        # Not the caller's to fix: the names were checked, so this is the app failing to draw.
        raise RuntimeError(f"{record.tab}: {done.reason}")
    return done


# ── reading back ───────────────────────────────────────────────────────────

def _compare(plan: _Plan, shown: Shown, settings: dict | None = None) -> None:
    """Refuse a figure that is not the one asked for, naming both. A setting can say how the groups are drawn: in what
    order, each well on its own, or by a sample variable in their place, whose wells need not be all of theirs."""
    params = plan.params
    pairs = [("channel", params.channel, shown.channel)]
    if params.channel_y is not None:
        pairs.append(("channel_y", params.channel_y, shown.channel_y))
    if params.variable is not None:
        pairs.append(("variable", params.variable, shown.variable))
    if params.replicate_unit is not None:
        pairs.append(("replicate_unit", params.replicate_unit, shown.replicate_unit))
    if shown.groups is not None:
        # The app keeps a group's wells in its own order; which wells they are is what has to agree.
        asked, got = ([(name, sorted(wells)) for name, wells in gs] for gs in (plan.groups, shown.groups))
        if settings:
            asked, got = sorted(asked), sorted(got)
        wells = [{w for _name, ws in gs for w in ws} for gs in (asked, got)]
        if not (settings and (wells[0] == wells[1] or settings.get("group_by"))):
            pairs.append(("groups", asked, got))
    for what, asked, got in pairs:
        if asked != got:
            raise Refused(f"The app drew {'other' if what == 'groups' else 'another'} {what}: asked for {asked!r}, drew {got!r}.")
    tps = shown.timepoints
    if len(tps) != len(plan.timepoints) or not all(map(tp_close, tps, plan.timepoints)):
        raise Refused(f"The app drew other timepoints: asked for {_hours(plan.timepoints)}, drew {_hours(tps)}.")


def _need_the_cutoff_of(params: DrawPlot, shown: Shown) -> None:
    """Refuse an ON cutoff of intensity on a figure of spot counts, and the other way round: neither says anything there. Nor is
    a cutoff given twice."""
    if params.cells is None:
        return
    cut = [name for name in ("on_cutoffs", "spot_cutoffs", "spot_cutoffs_3d") if getattr(params.cells, name)]
    if cut and "plotting_on_cutoff" in params.settings:
        raise Refused(f"plotting_on_cutoff in settings and {cut[0]} in cells both give the ON cutoff. Give one of them.")
    if params.kind == "Scatter Plot":
        return
    counted = {bank.metric_key: name for name, bank in (("spot_cutoffs", COUNT_BANK), ("spot_cutoffs_3d", SPOTS3D_BANK))}
    use = counted.get(shown.metric, "on_cutoffs")
    for name in ("on_cutoffs", *counted.values()):
        if name != use and getattr(params.cells, name):
            raise Refused(f"{name} changes nothing on a figure of {shown.metric}: whether a cell is ON is decided by {use} there.")


def _hours(tps: list[float]) -> str:
    return ", ".join(hours_label(t) for t in tps) or "none"


#: What a row's measurement is, in any kind; a figure on which none of them was computed shows nothing.
_MEASURED = ("value", "median", "x_median")


def _refuse_empty(ctx, kind: str, shown: Shown) -> None:
    if not any(row.get(key) is not None for row in shown.values for key in _MEASURED):
        raise Refused(f"{kind} has nothing on it. {shown.empty or _nothing_shown(ctx, kind)}")


def _card(ctx, kind: str):
    """The card *kind*'s figure is drawn on. Scatter Plot has two, one for each kind of point."""
    if kind == "Scatter Plot":
        return _scatter_card(ctx, {"mode": ctx.state.scatter.mode})
    return (ctx.runtime.saved_plots.cards_by_tab or {}).get(kind)


def _placeholder(ctx, kind: str) -> str:
    """What the tab says in place of its plot when it has nothing to plot, or ``""`` when it has something."""
    card = _card(ctx, kind)
    for stack in getattr(ctx.window, "_plot_empty_stacks", None) or []:
        if card is not None and stack.isAncestorOf(card):
            reason = stack._empty_reason(ctx) if callable(stack._empty_reason) else None
            if reason is not None:
                return f"{reason.title} {reason.hint}".strip()
    return ""


def _nothing_shown(ctx, kind: str) -> str:
    """The app's own sentence for the figure just drawn with nothing on it: its placeholder's, else what its axes say
    in the middle of a panel, which is where the app says why one is empty."""
    if said := _placeholder(ctx, kind):
        return said
    card = _card(ctx, kind)
    if card is not None:
        for ax in card.figure.axes:
            for text in ax.texts:
                centred = text.get_position() == (0.5, 0.5) and text.get_transform() == ax.transAxes
                if centred and text.get_text().strip():
                    return " ".join(text.get_text().split())
    return "No cells were measured for what was asked."


def _picture(ctx, params: DrawPlot) -> bytes:
    card = _card(ctx, params.kind)
    if card is None or not any(ax.has_data() for ax in card.figure.axes):
        raise RuntimeError(f"{params.kind}: values were collected but its figure shows none of them.")
    buf = io.BytesIO()
    with card._publication_capture():
        card.figure.savefig(buf, format="png", dpi=params.dpi, bbox_inches="tight",
                            facecolor=card.figure.get_facecolor())
    return buf.getvalue()


def _time_correction(ctx, kind: str, timepoints: list[float]) -> dict | None:
    """The correction in force on the figure, both hours of each timepoint, and which of them the figure prints."""
    rescale = rescale_for(ctx.state.plot)
    said = stated(timepoints, rescale)
    if said is None:
        return None
    return {**said, "words_for_a_person": figure_timepoints_label(timepoints, rescale),
            "figure_prints": "timepoint_h" if kind == "Scatter Plot" else "corrected_h"}


def _drawn(ctx, kind: str, shown: Shown, block: dict, taken_off: list[str]) -> dict:
    rows = shown.values
    drawn = {
        "kind": kind, "channel": shown.channel, "metric": shown.metric, "observation": "cell", "nanowell_subset": None,
        "timepoints_h": shown.timepoints, "time_correction": _time_correction(ctx, kind, shown.timepoints),
        "groups": None if shown.groups is None else [{"name": n, "wells": w} for n, w in shown.groups],
        "replicate_unit": shown.replicate_unit,
        "spread": shown.spread, "normalization": shown.normalization, "saved_view_settings_not_applied": taken_off,
        "cells_counted": in_force(ctx, block, shown.channel),
        "value_is": shown.value_is, "values": rows[:MAX_ROWS], "values_cut": max(0, len(rows) - MAX_ROWS),
    }
    if shown.channel_y is not None:
        drawn["channel_y"] = shown.channel_y
        drawn["cells_counted_y"] = in_force(ctx, block, shown.channel_y)
    if shown.variable is not None:
        drawn["variable"] = shown.variable
    if histograms := _histograms(_card(ctx, kind), shown):
        drawn["histograms"] = histograms
    return {**drawn, **shown.extra}


#: More counts than this are not sent: a figure of five thousand bins has them in its picture only.
MAX_COUNTS = 2000


def _histograms(card, shown: Shown) -> list[dict]:
    """The bars of a figure's histograms as numbers: for each panel's set of bins, how many cells each group has in each. A renderer
    of one timepoint does not say it with its bars, and it is the figure's own. A group with no bars is named: it has too few cells."""
    found = counts_drawn(card.figure) if card is not None else []
    if sum(len(h["counts"]) for h in found) > MAX_COUNTS:
        return [{"not_listed": f"The figure has {sum(len(h['counts']) for h in found)} bars; ask for fewer bins to get their counts."}]
    out: list[dict] = []
    for h in found:
        if h["timepoint"] is None:
            h = {**h, "timepoint": shown.timepoints[0]}
        # The same bins on two panels are two sets when their timepoints differ.
        same = next((o for o in out if (o["timepoint_h"], o["bin_edges"]) == (h["timepoint"], h["edges"])), None)
        if same is None:
            out.append(same := {"timepoint_h": h["timepoint"], "bin_edges": h["edges"], "cells_in_bin": {}})
        same["cells_in_bin"][h["group"]] = h["counts"]
        if h["sampled"]:
            same["counted_in_a_sample"] = True
    for o in out:
        if without := [name for name, _wells in shown.groups or () if name not in o["cells_in_bin"]]:
            o["no_bars_for"] = without
    return out
