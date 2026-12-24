"""``agent.draw_plot``: one of six plots, drawn as asked and answered with what was actually drawn.

The figure is the one a person gets who opens the dataset, goes to the plot's page and sets there what the request names:
the page takes up what the dataset has saved for it, and the rest is as All-Well starts it. It is drawn as a saved plot's
replay (``saved_plots.render``) of the page's own record. The order is fixed: hold the app's state, open the page, set the
named fields, draw, read back what the renderer had, compare, take the picture, put everything back.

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
from typing import NoReturn

from agent.protocol import DrawPlot, Refused, jsonable
from domain.selections_format import make_selection
from domain.tp_match import tp_close
from review.core.channel_state_controller import channel_key_for_label, plot_channel_options, set_active_channel
from review.core.lazy import lazy, lazy_names
from review.core.timepoint_sync import plottable_timepoints
from review.core.ui_helpers import OWN_CHANNEL_LEAVES
from review.domain.column_histogram import counts_drawn
from review.domain.gating_state import COUNT_BANK, SPOTS3D_BANK
from review.domain.plot_members import plot_replicate_sets
from review.domain.time_rescale import figure_timepoints_label, rescale_for, stated, why_not_a_filename_hour
from util.timepoint import hours_label

from ._cell_rules import for_this_request
from ._draw_filters import in_force
from ._draw_params import KINDS, PLATE_LAYOUT, Offered, check_names, check_shape
from ._draw_state import held_view, make_neutral, open_page
from ._draw_values import READERS, Shown
from ._figures import caption, keep
from ._settings import InForce
from ._settings_pages import Page, page_for
from .state import DrawnFigure

_capture = lazy("review.features.saved_plots.collect", "capture_params")
_store, _record = lazy_names("review.features.saved_plots.state", "get_store", "SavedPlot")
_numeric_variables, _response_channel = lazy_names("review.features.response.controller", "numeric_variables", "response_channel_key")
_axis_channel, _scatter_channels = lazy_names("review.features.scatter._axes", "axis_channel", "channel_options")
_heat_timepoints = lazy("review.features.heatmap.tab_view", "refresh_heatmap_timepoints")
_dist_timepoints = lazy("review.features.distribution.controller", "refresh_timepoints")
_bar_timepoints = lazy("review.features.barplot.controller", "update_bar_tp_menu")
_scatter_card = lazy("review.features.scatter.view_state_io", "card_for_view")

#: Rows of values in one answer. A full plate over twenty timepoints is 1,920; past this the rest are counted, not sent.
MAX_ROWS = 400
RECORD_ID = "agent-request"


@dataclass(frozen=True)
class _Plan:
    """The request with every name settled. ``None`` and empty are what it does not name, which stay the page's own."""

    params: DrawPlot
    timepoints: list[float] | None
    groups: list[tuple[str, list[str]]]
    variable_id: str = ""
    #: ``channel`` and ``channel_y`` as the page's own lists word them.
    labels: tuple[str, str] = ("", "")


@dataclass
class Drawing:
    """A figure drawn as its named fields ask, with the app's state held so its settings can be read and set."""

    ctx: object
    plan: _Plan
    #: The picture before any setting.
    plain: object
    record: object
    page: Page

    def record_as_set(self):
        """A record of the page as its settings now are."""
        return _record_of(self.ctx, self.plan.params.kind)

    def render(self, record):
        return _render(self.ctx, record)


@contextmanager
def drawing(ctx, params: DrawPlot) -> Iterator[Drawing]:
    """*params*' figure without its ``settings``, on the app until the block ends: the plot's page as the dataset has it
    saved, with the fields the request names set on it."""
    spec = check_shape(params)
    _need_kind(ctx, params.kind)
    with held_view(ctx, params.kind):
        open_page(ctx, params.kind)
        plan = _settled(ctx, params)
        _put(ctx, plan)
        if not spec.no_groups:
            _need_a_member(ctx, params.kind)
        with for_this_request(ctx, params.cells, channels_shown(ctx, params.kind)):
            record = _record_of(ctx, params.kind)
            defaults = _all_wells_own(ctx, plan, record)
            plain = _render(ctx, record)
            page = page_for(ctx, params.kind, own_groups=bool(params.groups))
            page.known_defaults = defaults | page.known_defaults
            yield Drawing(ctx, plan, plain, record, page)


def draw_plot(ctx, params: DrawPlot) -> dict:
    """The figure *params* asks for as ``png`` (base64), ``drawn`` and the ``figure_id`` it can be saved by, or :class:`Refused`."""
    with drawing(ctx, params) as d:
        record, saved, force = d.record, d.plain, None
        if params.settings:
            force = InForce.on(d.page, params.settings)
            record, saved = force.draw(d.plain.png, d.record_as_set, d.render)
        shown = READERS[params.kind](ctx)
        _need_the_cutoff_of(params, shown)
        _compare(d.plan, shown, params.settings, pooled=bool(ctx.state.plot.bar_pool_replicates))
        _refuse_empty(ctx, params.kind, shown)
        png = _picture(ctx, params)
        drawn = _drawn(ctx, params.kind, shown, record.thresholds)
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

def _settled(ctx, params: DrawPlot) -> _Plan:
    """*params* with each name looked up in what the open page offers, or :class:`Refused`."""
    channels = {channel_key_for_label(ctx, label): label for label in _offered_channels(ctx, params.kind)}
    variables = {v.name: v.id for v in _numeric_variables(ctx)} if KINDS[params.kind].takes_variable else {}
    offered = plottable_timepoints(ctx)
    timepoints = check_names(params, Offered(
        channels=list(channels), wells=sorted(ctx.state.dataset.well_paths or {}), timepoints=offered,
        variables=sorted(variables), known_hour=lambda h: why_not_a_filename_hour(h, offered, rescale_for(ctx.state.plot))))
    return _Plan(params, timepoints, [(g.name, list(g.wells)) for g in params.groups], variables.get(params.variable, ""),
                 (channels.get(params.channel, ""), channels.get(params.channel_y, "")))


def _offered_channels(ctx, kind: str) -> list[str]:
    options = _scatter_channels(ctx, ctx.state.scatter.mode == "aggregate") if kind == "Scatter Plot" else plot_channel_options(ctx)
    # A cell's own nanowell's metrics are on the same list, and an agent draws those with draw_nanowells.
    return [o.value for o in options if o.enabled and o.value in ctx.state.channel.label_to_channel_key]


def _put(ctx, plan: _Plan) -> None:
    """Set the named fields on the open page, as a person would."""
    params, kind, plot = plan.params, plan.params.kind, ctx.state.plot
    if params.channel is not None and kind not in OWN_CHANNEL_LEAVES:
        set_active_channel(ctx, params.channel)
    if params.replicate_unit is not None:
        plot.use_fov_replicates = params.replicate_unit == "field"
    if plan.groups:
        put_groups(ctx, plan.groups)
    if plan.timepoints and KINDS[kind].one_timepoint:
        plot.focus_timepoint = plan.timepoints[0]
    if refresh := {"Bar Plots": _bar_timepoints, "Distribution": _dist_timepoints}.get(kind):
        refresh(ctx)
    elif kind == "Heat Map":
        _heat_timepoints(ctx, redraw=False)
    if io := ctx.features.get(kind).view_state_io:
        read, write = io()
        write(ctx, _tab_block(plan, read(ctx)))


def put_groups(ctx, groups: list[tuple[str, list[str]]]) -> None:
    """Show *groups* and no other. One the dataset has, by name and wells, is that one, with its color; the dataset's others are
    hidden, as on the Groups list, so a control among them still is one."""
    sel, plot = ctx.state.selection, ctx.state.plot
    held = {s.get("name"): s for s in sel.selections}
    ids, colors = {str(s.get("id")) for s in sel.selections}, {str(s.get("color")) for s in sel.selections}
    shown, names = [], set()
    for i, (name, wells) in enumerate(groups):
        own = held.get(name)
        if own is not None and sorted(own.get("wells") or ()) == sorted(wells):
            names.add(name)
            shown.append({**copy.deepcopy(own), "hidden": False, "name_is_verbatim": True})
        else:
            shown.append(make_selection(name=name, wells=wells, name_is_verbatim=True, used_names=names, used_ids=ids,
                                        used_colors=colors, fallback_color_idx=i))
    asked = {name for name, _wells in groups}
    sel.selections = [*shown, *({**copy.deepcopy(s), "hidden": True} for s in sel.selections if s.get("name") not in asked)]
    sel.active_solo_wells, sel.current_selection_id = set(), None
    # The figure's footers count over the selected wells, so they are the wells drawn.
    sel.selected_wells = {w for _name, wells in groups for w in wells}
    ctx.runtime.view_state.absent_wells = ctx.runtime.view_state.absent_solo = set()
    # What stands in a group's place, and the order a person dragged the dataset's own groups into.
    plot.group_by_variable, plot.bar_order, plot.line_order_rsets, plot.line_order_wells = "", None, [], []


def _need_a_member(ctx, kind: str) -> None:
    """Refuse a page with nothing to plot: no group that is shown, and no well."""
    there, sel = ctx.state.dataset.well_paths or {}, ctx.state.selection
    if any(w in there for rs in plot_replicate_sets(ctx) for w in rs.wells) or any(
            w in there for w in {*sel.selected_wells, *sel.active_solo_wells}):
        return
    _no_member(ctx, kind)


def _no_member(ctx, kind: str) -> NoReturn:
    raise Refused(f"{_placeholder(ctx, kind) or 'Nothing is selected.'} The dataset has no group or selected well; name groups.")


def groups_of(ctx, given: list, kind: str) -> list[tuple[str, list[str]]]:
    """The groups asked for, or with none asked for the ones the app plots: its groups, else one for each lit well."""
    if given:
        return [(g.name, list(g.wells)) for g in given]
    there = ctx.state.dataset.well_paths or {}
    shown = [(rs.name, wells) for rs in plot_replicate_sets(ctx) if (wells := [w for w in rs.wells if w in there])]
    return shown or [(w, [w]) for w in sorted(ctx.state.selection.selected_wells) if w in there] or _no_member(ctx, kind)


def channels_shown(ctx, kind: str) -> list[str]:
    """The channels the page is of, as a request names them."""
    if kind == "Scatter Plot":
        agg = ctx.state.scatter.mode == "aggregate"
        return [channel_key_for_label(ctx, _axis_channel(ctx, axis, agg)) for axis in "xy"]
    if kind == "Response Curves":
        return [_response_channel(ctx)]
    channel = ctx.state.channel
    return [channel.active_channel if channel.active_channel in channel.fluor_channels else channel.active_val_col]


def _tab_block(plan: _Plan, have: dict) -> dict:
    """The plot's own view-state block: *have*, the page's block now, with what the request names laid over it."""
    kind, tps, (x, y) = plan.params.kind, plan.timepoints, plan.labels
    asked: dict = {}
    if kind == "Bar Plots" and tps:
        asked["timepoint_selections"] = _picked(have.get("timepoint_selections"), tps, "{:.4g}")
    elif kind == "Distribution" and tps:
        asked["timepoint"] = f"{tps[0]:g}"
    elif kind == "Heat Map" and tps:
        # The block's own timepoint is applied after the shared one, and by value before by index.
        asked["tp_value"] = tps[0]
    elif kind == "Scatter Plot":
        # Its other page is described too, so a setting that turns to it finds the same request there.
        for page in ("", "agg_"):
            asked |= {f"{page}ch_{axis}": label for axis, label in (("x", x), ("y", y)) if label}
            if tps:
                asked[f"{page}tp_selections"] = _picked(have.get(f"{page}tp_selections"), tps, "{:.1f}")
    elif kind == "Response Curves":
        asked = {**({"channel": x} if x else {}), **({"x_variable_id": plan.variable_id} if plan.variable_id else {}),
                 **({"tp_selections": _picked(have.get("tp_selections"), tps, "{:g}")} if tps else {})}
    return {**have, **asked}


def _picked(offered, tps: list[float], spelling: str) -> dict[str, bool]:
    """Each timepoint the page offers, on when it is asked for. Pages spell timepoints differently."""
    wanted = {spelling.format(t) for t in tps}
    return {key: key in wanted for key in {*(offered or {}), *wanted}}


def _record_of(ctx, kind: str):
    """The saved plot of the page as it is, which *Save plot* on it would keep."""
    params, gating = _capture(ctx, kind)
    return _record(id=RECORD_ID, created_at="", tab=kind, title="", png_filename="", params=params, thresholds=gating,
                   panel_only=False)


def _all_wells_own(ctx, plan: _Plan, record) -> dict:
    """What each setting reads on the same figure with nothing of the dataset's saved view, so the answer can name what the
    dataset has saved. Empty where the figure is that one."""
    kind = plan.params.kind
    with held_view(ctx, kind):
        make_neutral(ctx)
        _put(ctx, plan)
        plain = _record_of(ctx, kind)
        if plain.params == record.params:
            return {}
        _render(ctx, plain)
        page = page_for(ctx, kind, own_groups=bool(plan.groups))
        page.ready()
        return page.settings.values()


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

def _compare(plan: _Plan, shown: Shown, settings: dict | None = None, *, pooled: bool = True) -> None:
    """Refuse a figure that is not the one asked for, naming both. A setting can say how the groups are drawn: in what
    order, each well on its own (as the dataset can have it saved: not *pooled*), or by a sample variable in their place,
    whose wells need not be all of theirs."""
    params = plan.params
    pairs = [] if params.channel is None else [("channel", params.channel, shown.channel)]
    if params.channel_y is not None:
        pairs.append(("channel_y", params.channel_y, shown.channel_y))
    if params.variable is not None:
        pairs.append(("variable", params.variable, shown.variable))
    if params.replicate_unit is not None:
        pairs.append(("replicate_unit", params.replicate_unit, shown.replicate_unit))
    if shown.groups is not None and plan.groups:
        # The app keeps a group's wells in its own order; which wells they are is what has to agree.
        asked, got = ([(name, sorted(wells)) for name, wells in gs] for gs in (plan.groups, shown.groups))
        settings = settings or {}
        loose = bool(settings) or not pooled
        if loose:
            asked, got = sorted(asked), sorted(got)
        wells = [{w for _name, ws in gs for w in ws} for gs in (asked, got)]
        if not (loose and (wells[0] == wells[1] or settings.get("group_by"))):
            pairs.append(("groups", asked, got))
    for what, asked, got in pairs:
        if asked != got:
            raise Refused(f"The app drew {'other' if what == 'groups' else 'another'} {what}: asked for {asked!r}, drew {got!r}.")
    tps = shown.timepoints
    if plan.timepoints is None:
        return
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
        more = ""
        if kind == "Heat Map" and shown.extra.get("layout") != PLATE_LAYOUT:
            more = f' The setting hm_layout chooses another layout: "{PLATE_LAYOUT}" shows every well at its place on the plate.'
        elif kind in ("Bar Plots", "Distribution", "Heat Map"):         # which open on one timepoint
            if others := [t for t in plottable_timepoints(ctx) if not any(tp_close(t, on) for on in shown.timepoints)]:
                more = f" It is of {_hours(shown.timepoints)}; timepoints_h can also name {_hours(others)}."
        raise Refused(f"{kind} has nothing on it. {shown.empty or _nothing_shown(ctx, kind)}{more}")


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


def _time_correction(ctx, timepoints: list[float]) -> dict | None:
    """The correction in force on the figure, both hours of each timepoint, and which of them the figure prints."""
    rescale = rescale_for(ctx.state.plot)
    said = stated(timepoints, rescale)
    if said is None:
        return None
    return {**said, "words_for_a_person": figure_timepoints_label(timepoints, rescale),
            "figure_prints": "corrected_h"}


def _drawn(ctx, kind: str, shown: Shown, block: dict) -> dict:
    rows = shown.values
    drawn = {
        "kind": kind, "channel": shown.channel, "metric": shown.metric, "observation": "cell", "nanowell_subset": None,
        "timepoints_h": shown.timepoints, "time_correction": _time_correction(ctx, shown.timepoints),
        "groups": None if shown.groups is None else [{"name": n, "wells": w} for n, w in shown.groups],
        "replicate_unit": shown.replicate_unit,
        "spread": shown.spread, "normalization": shown.normalization,
        "cells_counted": in_force(ctx, block, shown.channel, shown.metric),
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
