"""The Distribution window's controller: the drag that draws it, the controls that edit it, and what it shows.

A press on the Distribution figure starts either a click (select one nanowell, as it always did) or a window; the
release tells them apart by how far the pointer moved (``controller.CLICK_SLOP_PX``). A drag with **Shift** held, at
the press or at the release, adds its box to the window rather than replacing it — or, with a window already in the
Subset, carries that window's nanowells into the new one — so separate regions can be gathered into one Subset
(:func:`extends`). A window is kept per metric
and axis on ``NanowellState.windows`` and read against the model the figure was last drawn from
(``NanowellState.window_model``), so its members are the model's, not the drawing's (``window_compute``).

Reaches ``controller`` the way ``_qc_controller`` does, through :func:`_nwc`, because the controller imports this
module.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import replace

from review.features.nanowell import array_hover_compute as ahc
from review.features.nanowell import composite_compute as cc
from review.features.nanowell import gate_compute as gc
from review.features.nanowell import size_class_compute as scc
from review.features.nanowell import controller as _controller
from review.features.nanowell import subset_compute as ss
from review.features.nanowell import window_compute as wc
from review.features.nanowell._composite_render import corner_text, render_composite
from review.features.nanowell._window_render import DRAG_GID, draw_drag, draw_window
from review.features.nanowell.distribution_compute import (
    METRICS, PER_NANOWELL, available_metrics, is_volume, metric_column, metric_name, volume_of,
)
from review.features.nanowell.crop_grid_compute import shown_timepoints
from review.features.nanowell.distribution_style_compute import density_above
from review.features.nanowell.renderer import MAX_PANELS, render_message, render_site_rows
from review.features.nanowell.state import POPOUT_LAYOUTS, POPOUT_SOURCES
from review.features.nanowell.views_compute import numeric_values
from review.features.nanowell.zoom_compute import notches, pan_limits, wheel_limits

def _nwc():
    return _controller


def _state(ctx):
    return ctx.state.feature_slice("nanowell")


def current(st):
    """``(window, result)`` for what the figure draws now — the window kept for its metric and axis and its members
    on the model — or ``(None, None)``."""
    model = st.window_model
    if model is None:
        return None, None
    window = st.windows.get(wc.window_key(model.column, model.axis))
    return (window, wc.members(model, window)) if window is not None else (None, None)


def after_draw(ctx, st, model) -> None:
    """Called by ``controller.redraw`` after a view is drawn; on the Distribution view, keep the model the figure was
    drawn from and draw the window on it. (The check is here, not in ``redraw``, which is at the complexity cap.)"""
    _nwc()._call(ctx, "_nw_details_refresh")            # the footer the figure no longer writes
    if st.view != "distribution":
        _nwc()._call(ctx, "_nw_status_refresh")         # the chips under the figure: Cell Gating's comes with a draw
        return
    st.window_model = model
    window, result = current(st)
    if window is not None and st.hits is not None:
        draw_window(st.hits, window, result)
    _nwc()._call(ctx, "_nw_window_refresh")
    _nwc()._call(ctx, "_nw_status_refresh")
    _nwc()._call(ctx, "_nw_popout_window_refresh")


def extends(event) -> bool:
    """Whether *event* was made with Shift held: matplotlib's ``modifiers`` on a mouse event (``key`` is the fallback,
    for a backend that reports a held modifier there instead)."""
    modifiers = getattr(event, "modifiers", None) or ()
    return "shift" in modifiers or "shift" in str(getattr(event, "key", None) or "")


def on_press(ctx, st, event) -> None:
    """A press on a Distribution panel: remember where, and whether Shift was held, until the release says whether it
    was a click or a drag."""
    if event.inaxes is None or event.button != 1:
        return
    st.window_press = (event.inaxes, float(event.x), float(event.y), extends(event))


def on_motion(ctx, st, event) -> None:
    """A drag in progress: the rectangle follows the pointer, drawn on the axes the press began on."""
    press = st.window_press
    if press is None or event.x is None:
        return
    ax, x, y = press[:3]
    if abs(event.x - x) + abs(event.y - y) <= _nwc().CLICK_SLOP_PX:
        return
    _remove_drag(ax)
    inverse = ax.transData.inverted()
    (dx0, dy0), (dx1, dy1) = inverse.transform((x, y)), inverse.transform((event.x, event.y))
    draw_drag(ax, dx0, dy0, dx1, dy1)
    canvas = ctx.widgets.get_or_none("_nw_canvas")
    if canvas is not None:
        canvas.draw_idle()


def on_release(ctx, st, event) -> None:
    """The end of a press: within the slop it is a click and selects the nanowell under it (or clears the selection on
    empty space); beyond it the drag is a window, its columns snapped to the ones it overlaps.

    Without Shift the box replaces the window drawn for this metric and axis, and takes a window gate out of the
    Subset first so it selects from every nanowell. With Shift held (:func:`extends`) the box is *added*: to the
    window drawn, as another of its boxes, and — when a window gate is in the Subset — that gate's nanowells are
    carried into the window before the gate is taken out, so *Use as subset* then keeps both regions."""
    press, st.window_press = st.window_press, None
    if press is None:
        return
    ax, x, y = press[:3]
    extend = (len(press) > 3 and bool(press[3])) or extends(event)
    _remove_drag(ax)
    ex, ey = (x, y) if event.x is None else (float(event.x), float(event.y))
    nwc = _nwc()
    if abs(ex - x) + abs(ey - y) <= nwc.CLICK_SLOP_PX:
        site = st.hits.nearest(ax, x, y, nwc.CLICK_RADIUS_PX) if st.hits is not None else None
        nwc._select(ctx, site)
        return
    model = st.window_model
    index = dict(st.hits.panels).get(ax) if st.hits is not None else None
    if model is None or index is None:
        return
    inverse = ax.transData.inverted()
    (x0, y0), (x1, y1) = inverse.transform((x, y)), inverse.transform((ex, ey))
    slots = wc.snap_slots(model, index, x0, x1)
    keys = tuple(dict.fromkeys(key for key, _well in slots))
    if not keys:
        ctx.notify.set_status("The window covers no column: drag across the dots you want.")
        nwc.redraw(ctx)
        return
    panel = model.panels[index].title
    previous = current(st)[0] if extend else None
    gate_sites = _window_gate_sites(st.subset) if extend else ()
    if _drop_window_gate(ctx, st):
        # One window gate at a time: the new box selects from every nanowell, not from what the last one kept.
        # Dropping the gate redraws, so the members are read off the model drawn without it. With Shift the gate's
        # nanowells are carried into the window, so they are kept as well as the new box's.
        ctx.notify.set_status(
            "The earlier window's nanowells were carried into this one: Use as subset keeps both." if gate_sites else
            "The earlier window was taken out of the Subset: this one selects from every nanowell. Hold Shift while "
            "dragging to add to it instead.")
        model = st.window_model
    draft = wc.DistributionWindow(model.column, model.axis, keys, float(min(y0, y1)), float(max(y0, y1)),
                                  panel=panel, drawn_under=wc.settings_key(st),
                                  slots=wc.partial_slots(model, index, slots))
    if previous is not None:
        draft = previous.added(draft)
    if gate_sites:
        draft = replace(draft, carried=tuple(dict.fromkeys(draft.carried + gate_sites)))
    _store(ctx, st, replace(draft, n_at_drawing=len(wc.members(model, draft).rows)))


def _remove_drag(ax) -> None:
    for patch in [p for p in ax.patches if p.get_gid() == DRAG_GID]:
        patch.remove()


def _store(ctx, st, window) -> None:
    """Keep *window* for the metric and axis drawn (``None`` removes it), start the pop-out's pages over, save, and
    draw again."""
    model = st.window_model
    if model is None:
        return
    key = wc.window_key(model.column, model.axis)
    if window is None:
        st.windows.pop(key, None)
    else:
        st.windows[key] = window
    st.window_page, st.composite_view = 0, None
    nwc = _nwc()
    nwc._save_soon(ctx)
    nwc.redraw(ctx)
    nwc.draw_popout(ctx)


def clear_window(ctx) -> None:
    """**✕**: remove the window drawn for this metric and axis."""
    st = _state(ctx)
    if st is not None and current(st)[0] is not None:
        _store(ctx, st, None)


def set_window_range(ctx, lo: float, hi: float) -> None:
    """The Low and High fields: the window's range, swapped if given the wrong way round; keys, rule and panel stay."""
    st = _state(ctx)
    window = current(st)[0] if st is not None else None
    if window is None or not (math.isfinite(lo) and math.isfinite(hi)):
        return
    lo, hi = min(lo, hi), max(lo, hi)
    if (lo, hi) != (window.lo, window.hi):               # the same range again: nothing to save or start over
        _store(ctx, st, replace(window, lo=lo, hi=hi))


def set_window_rule(ctx, rule: str) -> None:
    """*every* or *any* timepoint (``window_compute.RULES``); anything else is ignored."""
    st = _state(ctx)
    window = current(st)[0] if st is not None else None
    if window is not None and rule in wc.RULES and rule != window.rule:
        _store(ctx, st, replace(window, rule=rule))


def set_window_panel_only(ctx, on: bool) -> None:
    """**This panel only**: cover the panel the window was drawn in, or every panel."""
    st = _state(ctx)
    window = current(st)[0] if st is not None else None
    if window is not None and bool(on) != window.panel_only:
        _store(ctx, st, replace(window, panel_only=bool(on)))


def strip_text(st) -> str:
    """The sentence the strip and the pop-out write about the window — range, counts, members with no dot on the
    figure and why, and what changed since it was drawn; ``""`` with no window."""
    window, result = current(st)
    if window is None:
        return ""
    model = st.window_model
    hidden = (wc.not_drawn(result, model, st.hits, max_panels=MAX_PANELS, density_above=density_above(st.dist_style))
              if st.hits is not None else {})
    said = wc.label_text(window, result, hidden, model.axis)
    changed = wc.changed_sentence(window, wc.settings_key(st), len(result.rows))
    return f"{said} {changed}".strip()


# ── Use as Subset ────────────────────────────────────────────────────────────
def _without_window_gate(subset):
    """*subset* with its window conditions taken out: the Subset holds one window gate at a time."""
    return ss.Subset(tuple(c for c in subset.conditions if not ss.is_window(c.field)), subset.match)


def _window_gate_sites(subset) -> tuple:
    """The nanowells the window conditions of *subset* keep, ``(well, q, r)`` each, in order and without repeats."""
    return tuple(dict.fromkeys(tuple(site) for c in subset.conditions if ss.is_window(c.field) and c.op == "in"
                               for site in c.sites))


def _drop_window_gate(ctx, st) -> bool:
    """Take the window condition out of the page's Subset (and redraw); whether there was one. A new box is being
    drawn, so the old one is not drawn again."""
    kept = _without_window_gate(st.subset)
    if len(kept.conditions) == len(st.subset.conditions):
        return False
    return bool(_nwc().set_subset(ctx, kept, release_boxes=False))


def release_gate_boxes(st) -> list[str]:
    """Draw again the box of each window the Subset no longer holds, however it left — the Subset editor's ×, *All
    nanowells*, a saved subset or a preset chosen in its place — as **Remove from subset** does (design review D9);
    the names whose box came back. A box goes back only to a slot with none in it (a box drawn there since stays),
    and every window the Subset no longer holds is forgotten from ``gate_windows`` either way."""
    held = {c.values[0] for c in st.subset.conditions if ss.is_window(c.field) and c.values}
    released = []
    for name, window in list(st.gate_windows.items()):
        if name in held:
            continue
        del st.gate_windows[name]
        key = wc.window_key(window.column, window.axis)
        if st.windows.get(key) is None:
            st.windows[key] = window
            st.window_page = 0
            released.append(name)
    return released


def _window_name(subset) -> str:
    """``Window k`` for the smallest k not already the name of a window condition in *subset*."""
    taken = {c.values[0] for c in subset.conditions if ss.is_window(c.field) and c.values}
    return next(f"Window {k}" for k in itertools.count(1) if f"Window {k}" not in taken)


def use_window_as_subset(ctx) -> None:
    """**Use as subset**: freeze the nanowells inside the window into the page's Subset as its window condition
    (``subset_compute.WINDOW``), applied at once, so the Distribution — and every view the Subset governs — loses the
    nanowells outside it. The Subset holds **one window gate at a time**: a window condition already in it is
    replaced, not narrowed further (a box drawn while one is applied has already taken it out, ``on_release``). The
    window is then cleared. It refuses, and says why, when the Subset's other conditions keep nanowells that meet
    *any* of several (a window could not narrow it), when they already hold the most conditions, when the window
    holds none or too many nanowells."""
    st = _state(ctx)
    window, result = current(st) if st is not None else (None, None)
    if window is None:
        return
    nwc = _nwc()
    before = st.subset
    subset = _without_window_gate(before)
    had_gate = len(subset.conditions) != len(before.conditions)
    if had_gate:
        # The window's members are read off the figure drawn without the old gate, or replacing it would keep only
        # what both hold — stacking by another name. (A window kept for another metric can come back under a gate.)
        nwc.set_subset(ctx, subset, release_boxes=False)
        window, result = current(st)
        if window is None:
            nwc.set_subset(ctx, before, release_boxes=False)
            return
    sites = tuple(result.sites())
    if not sites:
        refusal = "No nanowell is inside the window, so there is nothing to keep."
    elif subset.match == "any" and len(subset.conditions) > 1:
        refusal = ("The subset keeps nanowells that meet any condition, so a window could not narrow it: set Match to "
                   "All conditions first.")
    elif len(subset.conditions) >= ss.MAX_CONDITIONS:
        refusal = f"A subset holds at most {ss.MAX_CONDITIONS} conditions."
    elif len(sites) > ss.MAX_WINDOW_SITES:
        refusal = (f"The window holds {len(sites):,} nanowells; a subset keeps at most {ss.MAX_WINDOW_SITES:,} in "
                   "one window.")
    else:
        refusal = ""
    if refusal:
        if had_gate:
            nwc.set_subset(ctx, before, release_boxes=False)  # refused: the Subset is put back as it was
        ctx.notify.set_status(refusal)
        return
    name = _window_name(subset)
    condition = ss.Condition(ss.WINDOW, "in", values=(name,), sites=sites)
    key = wc.window_key(st.window_model.column, st.window_model.axis)
    st.windows.pop(key, None)
    st.window_page = 0
    # The box is kept beside the Subset, so Remove from subset draws it again as it was (``gate_compute``); only the
    # names the Subset still holds are kept.
    st.gate_windows = {n: w for n, w in st.gate_windows.items()
                       if any(ss.is_window(c.field) and c.values and c.values[0] == n for c in subset.conditions)}
    st.gate_windows[name] = window
    if nwc.set_subset(ctx, ss.Subset(subset.conditions + (condition,), "all"), release_boxes=False):
        ctx.notify.set_status(f"“{name}” is now part of the Subset: {len(sites):,} nanowells kept."
                              + (" It replaces the earlier window." if had_gate else ""))
        # The undo offered where the action happened (design review D5), for a moment; its page in Detail keeps it.
        ctx.notify.toast(f"“{name}” is now the Subset", kind="success", msec=UNDO_TOAST_MSEC,
                         action=(UNDO_TEXT, lambda: remove_window_gate(ctx, name)))
    else:
        st.windows[key] = window                         # not a subset after all: the window stays as it was
        st.gate_windows.pop(name, None)
    nwc._call(ctx, "_nw_window_refresh")
    nwc._call(ctx, "_nw_status_refresh")
    nwc._call(ctx, "_nw_popout_window_refresh")
    nwc.draw_popout(ctx)
    if not st.windows.get(key):
        # The box and its Window page have gone; the window's page in Detail is where it is now, and where it is
        # removed from (``gate_view``) — opened, as the Window page was when the box was drawn.
        reveal = ctx.widgets.get_or_none("_nw_reveal_gate")
        if callable(reveal):
            reveal()


#: The toast after *Use as subset*: its one action, and how long it offers it.
UNDO_TEXT = "Undo"
UNDO_TOAST_MSEC = 6000


def remove_window_gate(ctx, only: str | None = None) -> None:
    """**Remove from subset**: take the window condition out of the Subset and draw its box again as it was drawn,
    when the box was kept (``NanowellState.gate_windows``) — the undo of *Use as subset*. The Subset's other
    conditions stay. *only*: the window's name, from the toast's Undo — a Subset that no longer holds that window
    (edited, or another window used since) is left alone, since undoing an action already undone or replaced would
    take out something the user did not press Undo on."""
    st = _state(ctx)
    condition = gc.window_condition(st.subset) if st is not None else None
    if condition is None or (only is not None and gc.condition_name(condition) != only):
        if only is not None:
            ctx.notify.set_status(f"“{only}” is no longer in the Subset, so there is nothing to undo.")
        return
    name = gc.condition_name(condition)
    window = st.gate_windows.pop(name, None)
    if window is not None:
        st.windows[wc.window_key(window.column, window.axis)] = window
        st.window_page = 0
    kept = ss.Subset(tuple(c for c in st.subset.conditions if c is not condition), st.subset.match)
    if not _nwc().set_subset(ctx, kept, release_boxes=False):
        if window is not None:                           # not removed after all: put the box back in the Subset
            st.gate_windows[name] = window
            st.windows.pop(wc.window_key(window.column, window.axis), None)
        return
    ctx.notify.set_status(f"“{name}” was taken out of the Subset"
                          + (": its box is drawn again." if window is not None else "."))
    _nwc()._call(ctx, "_nw_status_refresh")


# ── the pop-out ──────────────────────────────────────────────────────────────
def page_size(st) -> int:
    """How many of the window's nanowells a page holds: a page of rows, or a page of the composite's tiles."""
    return cc.COMPOSITE_PAGE if st.popout_layout == "hex" else st.popout_rows


def page_count(st) -> int:
    """How many pages the window's nanowells — or the rare-responder tests' flagged ones — make in the layout shown
    (1 with none)."""
    if st.popout_source == "responders":
        return _nwc().rc.page_count(st)
    result = current(st)[1]
    return max(1, -(-len(result.rows) // page_size(st))) if result is not None else 1


def open_window_popout(ctx) -> None:
    """**Open in pop-out**: show the window's nanowells there, from the first page, and bring the window forward."""
    st = _state(ctx)
    if st is None:
        return
    st.popout_source, st.window_page = "window", 0
    nwc = _nwc()
    nwc._save_soon(ctx)
    nwc._call(ctx, "_nw_popout_refresh")
    nwc._call(ctx, "_nw_popout_window_refresh")
    nwc._call(ctx, "_nw_open_popout")
    nwc.draw_popout(ctx)


def set_popout_source(ctx, source: str) -> None:
    """**Show**: the selected nanowell, or the window's (``state.POPOUT_SOURCES``)."""
    if source in POPOUT_SOURCES:
        _nwc()._set_popout(ctx, popout_source=source)


#: **Colour**'s two choices that are not a variable: each tile's source well, and no stripe.
BY_WELL, NO_COLOUR = "", "none"


def composite_colour_choices(ctx) -> list:
    """``(label, key)`` for **Colour**: *Source well*, each of the plate's sample variables, then *None*."""
    vset = getattr(getattr(ctx.state, "selection", None), "variables", None)
    variables = list(getattr(vset, "variables", ()) or ())
    return [("Source well", BY_WELL)] + [(v.name, v.id) for v in variables] + [("None", NO_COLOUR)]


def composite_colour_key(ctx, st) -> str:
    """The choice in force: the one kept, or *Source well* when it names a variable that no longer exists."""
    keys = {key for _label, key in composite_colour_choices(ctx)}
    return st.composite_colour if st.composite_colour in keys else BY_WELL


def set_composite_colour(ctx, key) -> None:
    """**Colour**: what the hex composite's stripes are coloured by (:func:`composite_colour_choices`)."""
    if isinstance(key, str):
        _nwc()._set_popout(ctx, composite_colour=key)


def composite_colouring(ctx, st, wells, every=()) -> tuple[dict, tuple, str]:
    """``(well -> colour, ((label, colour), …), title)`` for the composite's stripes and their key, over *wells*.

    By well, each well its own colour (``ui.theme.WELL_COLORS_TUPLE``, by its place among *every* — the whole
    window's wells in rank order — then *wells*), the same on every page and under every Sort; by a sample variable,
    each well's value of it in the ink that value has on every plot (``variable_series.member_inks`` — a well left
    unfilled, or a set whose wells disagree, gets the inks and names those have there), the key listing only the
    values drawn; *None*, nothing. A variable deleted since it was chosen colours by well and says so."""
    from ui.theme import WELL_COLORS_TUPLE

    key = composite_colour_key(ctx, st)
    if key == NO_COLOUR:
        return {}, (), ""
    if key != BY_WELL:
        from review.domain.variable_series import legend_entries, member_bands, member_inks

        members = {well: [well] for well in wells}
        inks = member_inks(ctx, "nanowell", key, members)
        if inks:
            bands = member_bands(ctx, "nanowell", key, members)
            name = next((label for label, k in composite_colour_choices(ctx) if k == key), "")
            return inks, tuple(legend_entries(ctx, key, set(bands.values()))), name
    # A well's colour is its place among the whole window's wells (*every*, in the window's rank order), so it is
    # the same on every page and under every Sort; the key names only the wells on this page.
    order = {well: i for i, well in enumerate(dict.fromkeys([*every, *wells]))}
    inks = {well: WELL_COLORS_TUPLE[order[well] % len(WELL_COLORS_TUPLE)] for well in wells}
    return inks, tuple((well, inks[well]) for well in wells), "Source well"


#: **Sort**'s first choice: the window's own rank, the order its members already have.
BY_RANK = ""


def composite_sort_choices(data=None) -> list:
    """``(label, key)`` for **Sort**: the window's rank, then every metric the page's Metric menu offers for *data*
    (``distribution_compute.available_metrics``)."""
    return [("Window rank", BY_RANK)] + [(metric_name(key, volume_of(data)), key) for key in available_metrics(data)]


def set_composite_sort(ctx, key) -> None:
    """**Sort**: what the hex composite's tiles are placed by (:func:`composite_sort_choices`); the zoom starts over,
    the tiles having moved."""
    if isinstance(key, str):
        _nwc()._set_popout(ctx, composite_sort=key, composite_view=None)


def set_composite_desc(ctx, descending) -> None:
    """**Sort**'s order: largest first, or smallest first."""
    _nwc()._set_popout(ctx, composite_desc=bool(descending), composite_view=None)


def metric_values(ctx, st, key: str, sites, timepoint) -> tuple[dict | None, str, str]:
    """``(site -> value, label, why_not)`` of the page metric *key* for each nanowell in *sites* at *timepoint* (its
    one value for a per-nanowell metric), read from the page's metrics. *label* names the metric as the page does
    (with its channel); ``None`` values and a sentence *why_not* when it cannot be read — no such metric, no metrics,
    a fluorescence metric with no channel, a column the tables lack. Shared by **Sort** and **Corner**."""
    if key not in METRICS or st.metrics is None or st.data is None:
        return None, "", ""
    nwc = _nwc()
    metric, channel, note = nwc.resolve_metric("distribution", key, nwc.page_channel_name(ctx), st.data.channels,
                                              is_volume(st.data))
    if metric != key:
        return None, "", note.rstrip(".")
    column = metric_column(metric, channel)
    frame = st.metrics
    if column not in frame.columns:
        return None, "", f"{METRICS[key][0]} is not in the nanowell tables"
    wanted = {tuple(s) for s in sites}
    if metric in PER_NANOWELL:
        rows = frame[frame["tp_order"] == 0]
    else:
        rows = frame[frame["timepoint"].astype(str) == str(timepoint)]
    values = {}
    # As numbers: the occupancy class is stored as "0" / "1" / "2" / "3+" (its lower bound, 3+ as 3), and a value
    # that is not a number — NA, a class nobody could count — is no value rather than a raise.
    numbers = numeric_values(rows, column)
    for well, q, r, v in zip(rows["well"], rows["nw_q"], rows["nw_r"], numbers):
        if not (math.isfinite(q) and math.isfinite(r)):
            continue                                     # placed but never addressed: not a window member
        site = (str(well), int(q), int(r))
        if site in wanted and math.isfinite(v):
            values[site] = float(v)
    return values, nwc._label(metric, channel, st.data, getattr(getattr(st, "gate", None), "sizes", None)), ""


def composite_order(ctx, st, sites, timepoint) -> tuple[dict | None, str]:
    """``(site -> value, sentence)`` the composite's tiles are placed by: ``(None, "rank")`` by the window's rank;
    else the chosen metric's value of each nanowell at *timepoint* (:func:`metric_values`) and the sentence naming it
    and the order. A metric that cannot be read falls back to rank and the sentence says why."""
    key = st.composite_sort
    values, label, why = metric_values(ctx, st, key, sites, timepoint)
    if values is None:
        return None, f"rank ({why})" if why else "rank"
    at = "" if key in PER_NANOWELL else f" at {timepoint}"
    return values, f"{label}{at}, {'largest' if st.composite_desc else 'smallest'} first"


def composite_page(ctx, st, rows, timepoint) -> tuple[list, dict | None, str]:
    """``(members, values, sentence)`` for the composite page on screen: the window's *rows* put in the order
    **Sort** chose (:func:`composite_order`, read at *timepoint*) over the **whole** window, then page
    ``st.window_page`` of that order — so "largest first" puts the window's largest on the first page, not the
    largest of the window's first ranks. Placed by rank, the order is the window's own."""
    values, placed_by = composite_order(ctx, st, [row.site for row in rows], timepoint)
    return cc.page(cc.ordered(rows, values, st.composite_desc), st.window_page), values, placed_by


#: **Corner**'s first choice: no number in the tiles' corners.
NO_LABEL = ""


def composite_label_choices(data=None) -> list:
    """``(label, key)`` for **Corner**: none, then every metric the page's Metric menu offers for *data*
    (``distribution_compute.available_metrics``)."""
    return [("No label", NO_LABEL)] + [(metric_name(key, volume_of(data)), key) for key in available_metrics(data)]


def set_composite_label(ctx, key) -> None:
    """**Corner**: the metric written in each tile's corner (:func:`composite_label_choices`)."""
    if isinstance(key, str):
        _nwc()._set_popout(ctx, composite_label=key)


def composite_labels(ctx, st, sites, timepoints) -> tuple[dict, str]:
    """``({timepoint: {site: value}}, sentence)`` for **Corner**: the chosen metric at each panel's own timepoint, and
    the caption's sentence naming it — or why it could not be read. ``({}, "")`` with no label chosen.

    The cell count, with size classes set on Cell Gating, is written with its split — ``"6 (4/1)"``, the first class
    then the second, the rest in neither — and the sentence names the classes; a nanowell whose classes are undefined
    keeps its bare count."""
    key = st.composite_label
    if key not in METRICS:
        return {}, ""
    sizes = getattr(getattr(st, "gate", None), "sizes", None)
    split = key == "n" and sizes is not None and sizes.active()
    out, label, why = {}, "", ""
    for tp in timepoints:
        values, label, why = metric_values(ctx, st, key, sites, tp)
        if values is None:
            return {}, f"No corner labels: {why}." if why else ""
        if split:
            splits = scc.site_splits(st.metrics, values, tp, sizes)
            values = {site: (f"{corner_text(v)} ({splits[site][0]:g}/{splits[site][1]:g})" if site in splits else v)
                      for site, v in values.items()}
        out[str(tp)] = values
    at = "" if key in PER_NANOWELL else " at its panel's timepoint"
    classes = f", then in brackets {sizes.labels[0]} / {sizes.labels[1]} (the rest in neither)" if split else ""
    return out, f"Corner: each tile's {label}{at}{classes}."


def set_popout_layout(ctx, layout: str) -> None:
    """**Layout** of the window's nanowells (``state.POPOUT_LAYOUTS``); the pages start over."""
    if layout in POPOUT_LAYOUTS:
        _nwc()._set_popout(ctx, popout_layout=layout, window_page=0, composite_view=None)


def step_window_page(ctx, delta: int) -> None:
    """◀ ▶: move *delta* pages, kept within the pages there are."""
    st = _state(ctx)
    if st is None:
        return
    page = min(max(st.window_page + delta, 0), page_count(st) - 1)
    if page != st.window_page:
        st.window_page, st.composite_view = page, None   # another page is another composite: drawn unzoomed
    _nwc()._call(ctx, "_nw_popout_window_refresh")
    _nwc().draw_popout(ctx)


def draw_window_popout(ctx, st, fig) -> None:
    """The pop-out in Window mode: the nanowells inside the window, ranked as ``window_compute.members`` ranks them,
    as rows of crops over time (a page of ``NanowellState.popout_rows``, the **Grid** control's choice) or as the hex composite (a page of
    ``composite_compute.COMPOSITE_PAGE`` tiles, drawn once per timepoint the **Timepoints** menu shows, side by side in
    one row, at the zoom the wheel left, ``NanowellState.composite_view``). With **Timepoints: None** it says that instead of drawing. The crops of the page are cut on
    a worker, all in one pass, and each row or tile says so until its crops arrive."""
    st.popout_hits, st.popout_tiles = {}, []
    window, result = current(st)
    if window is None:
        render_message(fig, "Draw a window on the Distribution view to see its nanowells here.",
                       gid="nw-popout-window-empty")
        return
    rows = result.rows
    if not rows:
        render_message(fig, strip_text(st) + " No nanowell is inside it.", gid="nw-popout-window-empty")
        return
    nwc = _nwc()
    if st.popout_tps_none:
        render_message(fig, nwc.NO_TIMEPOINTS_SAID, gid="nw-popout-no-timepoints")
        return
    st.window_page = min(max(st.window_page, 0), page_count(st) - 1)
    if st.popout_layout == "hex":
        shown_tps = shown_timepoints(st.data.timepoints(), st.popout_tps)
        # Sorted at the *latest* timepoint shown, over every member before the page is cut. At the first one -- the
        # baseline, when every timepoint is shown -- every fold change is 1 (n(t) / n(baseline) with t the baseline),
        # so a sort by count fold change tied everywhere, fell back to the window's rank, and read the same ascending
        # and descending; and a sort within one page of ranks left the pages in rank order.
        members, values, placed_by = composite_page(ctx, st, rows, shown_tps[-1])
        corner, corner_said = composite_labels(ctx, st, [row.site for row in members], shown_tps)
        comp = cc.composite(members, values=values, descending=st.composite_desc, placed_by=placed_by)
        sites = [t.source for t in comp.tiles]
        _want_crops(ctx, st, sites, shown_tps)
        inks, key, key_title = composite_colouring(ctx, st, [well for well, _x, _y in comp.patches],
                                                   every=[row.site[0] for row in rows])
        page = _page_crops(st, sites, shown_tps)
        st.popout_tiles = render_composite(
            fig, comp, page, shown_tps, n_total=len(rows),
            inks=inks, key=key, key_title=key_title, corner=corner, corner_said=corner_said,
            display_range=nwc.display_range(ctx),
            note=" ".join(filter(None, [strip_text(st), nwc.crop_z_sentence(st, nwc.page_image_channel(st), page)])),
            cells=st.crop_cells, view=st.composite_view,
            labels=st.popout_labels)
        _nwc()._call(ctx, "_nw_popout_zoom_refresh")
        return
    first = st.window_page * st.popout_rows
    shown = rows[first:first + st.popout_rows]
    sites = [row.site for row in shown]
    timepoints = [str(tp) for tp in st.data.timepoints()]
    columns = nwc.extremes_columns(timepoints, result.rank_key, st.popout_tps)
    # The ranking column first: it orders the rows, so it is the one to fill in first.
    _want_crops(ctx, st, sites, sorted(columns, key=lambda tp: tp != result.rank_key))
    image_channel = nwc.page_image_channel(st)
    metric, channel, _note = nwc.resolve_metric("distribution", st.metric, nwc.page_channel_name(ctx),
                                                st.data.channels, is_volume(st.data))
    label = nwc._label(metric, channel, st.data, getattr(getattr(st, "gate", None), "sizes", None))
    model = wc.WindowRows(result.rank_key, st.window_model.column, timepoints)
    page = _page_crops(st, sites, columns)
    st.popout_hits = render_site_rows(
        fig, model, [(f"Rows {first + 1}–{first + len(shown)} of {len(rows):,}", shown)],
        page,
        label=label, empty=strip_text(st),
        head=" ".join(filter(None, [strip_text(st), nwc.crop_z_sentence(st, image_channel, page)])),
        # The window ranks the Distribution's values, which are moving averages while that is on: the title says so.
        title=" · ".join(filter(None, [f"Distribution window · {label}", nwc.moving_tag(
            "distribution", metric=metric, channel=channel, moving=st.moving, baseline_moving=st.baseline_moving,
            moving_centred=st.moving_centred, baseline=st.baseline)])),
        cells=st.crop_cells, numbers=st.crop_metrics, image_channel=image_channel,
        display_range=nwc.display_range(ctx),
        timepoints=columns,
        metrics=nwc.crop_metrics(st, sites, channel) if st.crop_metrics else None, with_well=True,
        tp_names=nwc.timepoint_names(st))


#: What a page's tile or row says at a timepoint whose crops are still being cut.
NOT_CUT_YET = "not cut yet"


def _cut(st, site, timepoint) -> bool:
    """Whether *site*'s crop at *timepoint* has been cut, here or as part of the nanowell's every timepoint."""
    return site in st.crops or st.window_crops.has(site, timepoint)


def _page_crops(st, sites, timepoints) -> dict:
    """``site -> {timepoint: Crop}`` for the page, each nanowell's crops from whichever store holds them, with a
    "not cut yet" placeholder at a timepoint still being cut — so a crop on its way never reads as "no image"."""
    nwc = _nwc()
    out = {}
    for site in sites:
        held = st.crops.get(site) if site in st.crops else st.window_crops.get(site)
        crops = dict(nwc.gated_crops(st, site, held) or {}) if held is not None else {}
        for tp in timepoints:
            if not _cut(st, site, tp):
                crops[tp] = nwc.Crop(None, "", NOT_CUT_YET)
        out[site] = crops
    return out


def _want_crops(ctx, st, sites, timepoints) -> None:
    """Keep the crops of *sites* (the page on screen) and cut the ones it lacks on a worker, **one timepoint at a
    time** in the order of *timepoints*: each pass reads every page nanowell at that timepoint (each tile decoded
    once), is drawn as soon as it arrives, and the next starts from that redraw. Cutting the whole page over every
    timepoint in one pass showed nothing until all of it was done — a page of the hex composite is 91 nanowells."""
    nwc = _nwc()
    st.crops.protected = st.window_crops.protected = set(sites) | {tuple(s) for s in st.selected_sites}
    data, metrics, image_channel, view = st.data, st.metrics, nwc.page_image_channel(st), st.z_view

    def cut(tp, missing) -> None:
        nwc._fetch(ctx, "window_crops", (tp, missing),
                   lambda: nwc.crops_for_sites(data, metrics, missing, channel=image_channel, timepoints=[tp], view=view),
                   failed=lambda message: {s: {tp: nwc.Crop(None, "", f"The crops could not be cut: {message}")}
                                           for s in missing},
                   deliver=lambda found: st.window_crops.add({**{s: {} for s in missing}, **found}, [tp]))

    for tp in timepoints:
        missing = tuple(sorted(s for s in sites if not _cut(st, s, tp)))
        if missing:
            cut(tp, missing)
            if st.given_groups is None:                  # an asked-for page reads at once, and is drawn only once
                return


def _tile_at(st, event) -> tuple | None:
    """The composite's ``(x, y, site, rank)`` under the pointer (within half a tile pitch of its centre), or ``None``."""
    if not st.popout_tiles or event.inaxes is None or event.xdata is None or event.ydata is None:
        return None
    best = min(st.popout_tiles, key=lambda t: math.hypot(t[0] - event.xdata, t[1] - event.ydata))
    return best if math.hypot(best[0] - event.xdata, best[1] - event.ydata) <= 0.5 else None


def on_popout_press(ctx, event) -> None:
    """A press on the pop-out: remember where, until the release says whether it was a click or — on the hex
    composite — a drag that panned it (``controller.CLICK_SLOP_PX``, the Distribution figure's rule)."""
    st = _state(ctx)
    if st is None or event.button != 1 or event.inaxes is None:
        return
    ax = event.inaxes
    st.popout_press = (ax, float(event.x), float(event.y), tuple(ax.get_xlim()), tuple(ax.get_ylim()), False)


def on_popout_release(ctx, event) -> None:
    """The end of a press: a click (it never moved past the slop) on a crop of the window's rows, or on a tile of the
    composite, selects that real nanowell (the site detail follows); a drag has already panned."""
    st = _state(ctx)
    if st is None:
        return
    press, st.popout_press = st.popout_press, None
    if press is None or press[5] or event.button != 1:
        return
    tile = _tile_at(st, event)
    if tile is not None:
        _nwc()._select(ctx, tile[2], in_popout=True)
    elif event.inaxes in st.popout_hits:
        _nwc()._select(ctx, st.popout_hits[event.inaxes], in_popout=True)


def _pan(ctx, st, event) -> bool:
    """While a press on the hex composite is held and has moved past the slop, pan every panel alike so the picture
    follows the pointer, and keep the view on ``NanowellState.composite_view``; whether this move panned."""
    press = st.popout_press
    if press is None or event.x is None:
        return False
    ax, x, y, xlim0, ylim0, moved = press
    if getattr(ax, "_aw_composite_home", None) is None:
        return False
    if not moved and abs(event.x - x) + abs(event.y - y) <= _nwc().CLICK_SLOP_PX:
        return False
    st.popout_press = (ax, x, y, xlim0, ylim0, True)
    box = ax.bbox
    # Data units per pixel of the limits the press began on: the picture moves with the pointer, so the limits move
    # the other way (``zoom_compute.pan_limits``).
    dx = (event.x - x) * (xlim0[1] - xlim0[0]) / max(box.width, 1.0)
    dy = (event.y - y) * (ylim0[1] - ylim0[0]) / max(box.height, 1.0)
    xlim, ylim = pan_limits(xlim0, ylim0, dx, dy)
    _set_composite_view(ctx, st, ax.figure, xlim, ylim)
    return True


def reset_composite_zoom(ctx) -> None:
    """**Reset zoom**: the hex composite back to the whole of it, as it opens — the wheel's zoom and a drag's pan
    forgotten. Does nothing when the view is already whole."""
    st = _state(ctx)
    if st is None or st.composite_view is None:
        return
    st.composite_view = None
    _nwc().draw_popout(ctx)
    _nwc()._call(ctx, "_nw_popout_zoom_refresh")


def _set_composite_view(ctx, st, fig, xlim, ylim) -> None:
    """Put every composite panel of *fig* on *xlim*, *ylim*, keep it for the redraws to come, and draw."""
    st.composite_view = (tuple(xlim), tuple(ylim))
    _nwc()._call(ctx, "_nw_popout_zoom_refresh")
    for other in fig.axes:
        if getattr(other, "_aw_composite_home", None) is not None:
            other.set_xlim(*xlim)
            other.set_ylim(*ylim)
    canvas = ctx.widgets.get_or_none("_nw_popout_canvas")
    if canvas is not None:
        canvas.draw_idle()


def on_popout_motion(ctx, event) -> None:
    """Pointing at a composite tile names its real nanowell in the status bar and shows the Array view's card for it
    at the timepoint of the panel under the pointer (``array_hover_compute.hover_text``), once the pointer has rested
    on the tile for a second (``_nw_popout_hover_tip``); off a tile, or while dragging, the card goes."""
    st = _state(ctx)
    tip = ctx.widgets.get_or_none("_nw_popout_hover_tip")
    if st is not None and _pan(ctx, st, event):
        if tip is not None:
            tip.clear()                                  # dragging: no card under a moving picture
        return
    tile = _tile_at(st, event) if st is not None else None
    if tile is None:
        if tip is not None:
            tip.clear()
        return
    well, q, r = tile[2]
    ctx.notify.set_status(f"Tile {tile[3]} · {well} {q},{r}")
    timepoint = getattr(event.inaxes, "_aw_composite_tp", None)
    text = tile_card(st, tile[2], timepoint)
    if tip is not None and text:
        tip.point((timepoint, tuple(tile[2])), f"Tile {tile[3]} of the composite\n{text}")


def tile_card(st, site, timepoint) -> str:
    """The Array view's hover card for the real nanowell *site* at *timepoint* (``""`` without one): its address,
    state, counts (split by size class when Cell Gating sets classes), fluorescence, fold changes, rim focus and place,
    read from its row of the nanowell table."""
    if timepoint is None or st.metrics is None or st.data is None:
        return ""
    well, q, r = site
    rows = ahc.rows_by_address(st.metrics, well, str(timepoint))
    return ahc.hover_text(ahc.row_for(rows, site, None, None), site, timepoint=str(timepoint),
                          channels=list(st.data.channels), rule=st.rim_focus_rule(),
                          sizes=getattr(getattr(st, "gate", None), "sizes", None))


def on_popout_scroll(ctx, event) -> None:
    """The wheel over the hex composite zooms every panel alike about the pointer, as the Array view's wheel does
    (``zoom_compute.wheel_limits`` by ``zoom_compute.notches`` — a trackpad's pixels are not notches — held within its
    zoom limits of the unzoomed view); the zoom is kept on ``NanowellState.composite_view`` so the crops arriving on a
    worker redraw it where it was."""
    st = _state(ctx)
    ax = event.inaxes
    home = getattr(ax, "_aw_composite_home", None)
    steps = notches(event)
    if st is None or home is None or not steps or event.xdata is None:
        return
    xlim, ylim = wheel_limits(ax.get_xlim(), ax.get_ylim(), (event.xdata, event.ydata), steps, home_xlim=home[0])
    _set_composite_view(ctx, st, ax.figure, xlim, ylim)
