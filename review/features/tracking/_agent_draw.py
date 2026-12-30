"""``agent.draw_tracks``: a figure of the Tracking page, drawn by the page's own code, with the numbers it was drawn from.

The request is a page of its own (``_agent_page``): the wells are collected and the view is drawn by the functions the page
calls. What the renderer was given is then read back (``state.Drawn``), held against the request, and a figure that is not the one
asked for is refused.
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass, replace

from agent.protocol import DrawTracks, Refused, jsonable
from review.core.lazy import lazy, lazy_names
from review.domain.time_rescale import is_active, rescale_for
from widgets.rc_lock import rc_overrides

from . import _agent_page as ap
from . import _agent_values as av
from . import caption_compute, collect, traces_compute
from . import controller as trc
from ._page_reads import TrackingReads, chosen
from .state import VIEW_LABELS

#: The Agent feature is removable, so it is reached when called.
_keep = lazy("review.features.agent._figures", "keep")
_figure = lazy("review.features.agent.state", "DrawnFigure")
_check_dpi, _check_groups = lazy_names("review.features.agent._draw_params", "check_dpi", "_check_groups")
_gates, _notices, _quality_filters = lazy_names("review.features.agent.describe", "_gates", "_notices", "_quality_filters")
_rules_said = lazy("review.features.agent._cell_rules", "said")

_SAVED_DPI = 300
_NO_TRACK = "The Divisions view marks no single track, so track changes nothing in it. Leave it out."
_PLURAL = {"one_frame": "it is one frame long", "short": "it is shorter than the shortest track drawn ({shortest}), which min_steps sets",
           "no_birth": "it was not born in the movie", "not_whole_movie": "it does not last the whole movie",
           "excluded": "none of its cells counts"}


@dataclass
class _Made:
    page: ap.AskedPage
    force: ap.InForce
    png: bytes


def draw_tracks(ctx, params: DrawTracks) -> dict:
    """The figure *params* asks for as ``png`` (base64), ``drawn`` and ``figure_id``, or :class:`Refused`."""
    if params.view is None:
        left_on = ctx.state.feature_slice("tracking").view
        params = replace(params, view="traces" if left_on in ("table", "cells") else left_on)   # neither is a figure
    _check_dpi(params.dpi)
    _check_groups(params.groups)
    if params.view == "divisions" and params.track is not None:
        raise Refused(_NO_TRACK)
    kept: dict = {}
    with ap.page_of(ctx, params.view, groups=params.groups, cells=params.cells) as page:
        made = _make(page, params, kept)

        def without(settings: dict) -> bytes:
            with ap.page_of(ctx, params.view, groups=params.groups) as other:       # the rules of cells are in force already
                return _make(other, replace(params, settings=settings), kept).png

        made.force.find_idle(without, made.png)
        drawn = _said(ctx, made, params)
        return jsonable({"png": base64.b64encode(made.png).decode("ascii"), "drawn": drawn,
                         "figure_id": _keep_figure(ctx, page.figure, drawn)})


def _make(page: ap.AskedPage, params: DrawTracks, kept: dict) -> _Made:
    page.measure(params.channel, params.metric)
    page.collect(kept)
    page.need_something(named=bool(params.groups))
    if params.track is not None:
        page.follow(params.track)
    page.draw()
    if page.st.drawn is None:
        raise Refused(f"There is nothing to draw in the {VIEW_LABELS[params.view]} view: no track of these wells has a cell that counts.")
    force = ap.InForce.put(page, params.settings)
    _compare(page, params)
    return _Made(page, force, _picture(page.figure, "png", params.dpi))


def _picture(figure, kind: str, dpi: int) -> bytes:
    out = io.BytesIO()
    with rc_overrides():        # a font setting another figure's save has changed would reach this one
        figure.savefig(out, format=kind, dpi=dpi, bbox_inches="tight", facecolor=figure.get_facecolor())     # as the page's Save does
    return out.getvalue()


# ── the figure against the request ───────────────────────────────────────────
def _compare(page: ap.AskedPage, params: DrawTracks) -> None:
    """Refuse a figure that is not the one asked for."""
    drawn, wells = page.st.drawn, av.usable(page)
    pairs = [("view", params.view, drawn.view), ("measurement", {chosen(page).column}, {d.column for d in wells.values()})]
    if drawn.view != "lineage":
        # The groups named, else the page's own.
        wanted = [(g.name, list(g.wells)) for g in params.groups or collect.selection_groups(page)]
        pairs.append(("groups", wanted, [(name, list(members)) for name, members in drawn.groups]))
        want = {name: [w for w in members if w in wells] for name, members in wanted}
        pairs.append(("wells", {n: w for n, w in want.items() if w}, {n: list(w) for n, w in drawn.data.group_wells.items()}))
    for what, wanted, got in pairs:
        if wanted != got:
            raise Refused(f"The app drew other {what} than asked: wanted {wanted!r}, drew {got!r}.")
    if params.track is not None:
        _need_the_track(page, (params.track.well, params.track.track_id))


def _need_the_track(page: ap.AskedPage, track: tuple[str, int]) -> None:
    drawn, st = page.st.drawn, page.st
    name = f"Track {track[1]} of {track[0]}"
    if drawn.view == "lineage":
        if track[0] != drawn.data.entry.well or track[1] not in drawn.data.layout.branches:
            if drawn.data.field is not None:
                raise Refused(f"{name} is not among the lineages drawn, those of field {drawn.data.fov} of {drawn.data.entry.well}. A "
                              "lineage that never divides is drawn with lineage_dividing off.")
            raise Refused(f"{name} is not in the lineage drawn, lineage {drawn.data.entry.root} of {drawn.data.entry.well}. "
                          "Leave the lineage setting out to draw the family of the track. A family none of whose cells counts "
                          "cannot be drawn.")
        return
    held = drawn.data.tracks if drawn.view == "traces" else {
        (w, int(t)): v for w, series in drawn.data.speed.items() for t, v in series.items()}
    if track in held:
        return
    store, table = TrackingReads(page), st.data[track[0]].table
    row = next(table[table["track_id"].astype("int64") == track[1]].itertuples(index=False))
    traces = drawn.view == "traces"
    why = traces_compute._kind(row, x_mode=st.x_mode if traces else "time", tracks=st.tracks if traces else "all", min_steps=store.min_steps)
    shortest = caption_compute.length_text(store.min_steps, store.interval_hours)
    raise Refused(f"{name} is not drawn: {_PLURAL.get(why, 'too few of its cells count').format(shortest=shortest)}.")


# ── the answer ───────────────────────────────────────────────────────────────
def _said(ctx, made: _Made, params: DrawTracks) -> dict:
    page, st = made.page, made.page.st
    drawn, wells, what = st.drawn, av.usable(page), chosen(page)
    by_value = params.view in ("traces", "lineage")
    units = av.units_said(wells)
    return {
        "kind": f"Tracking, {VIEW_LABELS[params.view]}", "view": params.view,
        **({"channel": what.channel, "metric": what.metric} if by_value else {}),
        **axes(params.view, units, st, drawn), "unit": unit_said(drawn),
        "groups_are": "the request's" if params.groups else "the page's own: the dataset's groups, or the wells selected",
        "groups_named": [{"name": g.name, "wells": list(g.wells)} for g in collect.selection_groups(page)],
        **av.values_of(drawn, st),
        **left_out(page, drawn), "cells": av.cells_said(page, wells), "units": units,
        "caption_on_the_figure": list(drawn.caption), "page_says": page_says(page),
        **rules_in_force(ctx), "settings_in_force": made.force.said(), "warnings": warnings(ctx, page, drawn),
    }


def unit_said(drawn) -> str:
    """What one value stands for: a well, or for the Lineage view the family or the field drawn."""
    if drawn.view != "lineage":
        return av.UNIT
    return av.ONE_FAMILY if drawn.data.field is None else av.ONE_FIELD


def axes(view: str, units: dict, st, drawn) -> dict:
    """What the numbers are of, in words with their unit."""
    time, length = ("h", units["length"]) if units["time"] == "h" else ("frames", units["length"])
    if view == "traces":
        x = "since the division that made the track" if st.x_mode == "since_birth" else "of the movie"
        return {"x_is": f"time {x} ({time})", "value_is": drawn.measured}
    if view == "lineage":
        return {"value_is": f"{drawn.data.labels.colour or 'nothing'}, each branch's mean over its cells; from and to are times ({time})"}
    if view == "divisions":
        return {"value_is": f"cell cycle: from one division to the next ({time}), a well's value being the median of its cycles. "
                            f"divisions_so_far: divisions up to that time ({time}) for each cell the movie started with"}
    per = "h" if time == "h" else "frame"
    return {"value_is": f"speed ({length}/{per}) and straightness (net distance over path, 0 to 1), a well's value being the median "
                        f"of its tracks; mean squared displacement ({length}\u00b2) by lag ({time})"}


def rules_in_force(ctx) -> dict:
    """The gates, floors and filters that say which cells count."""
    return {"gates": _gates(ctx), "quality_filters": _quality_filters(ctx), "cell_rules_of_this_request": _rules_said(ctx)}


def wells_left_out(page: ap.AskedPage) -> dict:
    """The wells and fields with no tracks to show, each with the reason the page gives."""
    cover = trc.page_coverage(page)
    return {} if cover is None else {
        "wells_not_drawn": [{"well": w, "why": why} for w, why in cover.left_out],
        "fields_not_tracked": [{"well": w, "field": f, "why": why} for w, f, why in cover.fields_left_out[:av.MAX_ROWS]]}


def left_out(page: ap.AskedPage, drawn) -> dict:
    """What is not in the figure: wells, fields and tracks."""
    out = wells_left_out(page)
    if drawn.view == "traces":
        store = TrackingReads(page)
        words = {"one_frame": "one frame long", "no_birth": "not born in the movie", "not_whole_movie": "not lasting the whole movie",
                 "short": f"shorter than {caption_compute.length_text(store.min_steps, store.interval_hours)}",
                 "excluded": "with no cell that counts"}
        out["tracks_not_drawn"] = [{"tracks": drawn.data.counts[key], "why": why} for key, why in words.items() if drawn.data.counts[key]]
    return out


def page_says(page: ap.AskedPage) -> list[str]:
    """The page's notice and status line, as a person reads them."""
    cover, said = trc.page_coverage(page), []
    if cover is not None and cover.has_notice:
        said.append(f"{caption_compute.notice_lead(cover)} {caption_compute.notice_text(cover)}")
    status = [*page.st.summary.split(" · "), *trc._volume_notes(page, page.st)]
    said.append(" · ".join(t for t in status if not t.startswith("Click ")))        # what a click does is for a person
    # What the app writes on any figure: wells a sample variable leaves out, cells whose outlines were edited.
    said += [t.get_text() for t in page.figure.texts if getattr(t, "_aw_grouping_notice", False)]
    return [t for t in said if t]


def warnings(ctx, page: ap.AskedPage, drawn) -> list[str]:
    out = []
    if drawn.view != "lineage":
        alone = [name for name, wells in drawn.data.group_wells.items() if len(wells) == 1]
        if alone:
            out.append(f"{', '.join(alone[:12])}{f' and {len(alone) - 12} more groups' if len(alone) > 12 else ''}: one well, so there "
                       "is no spread between wells, and a difference from another group cannot be tested.")
    if is_active(rescale_for(page.state.plot)):
        out.append("The time correction set on this dataset's plots is not applied on the Tracking page: its times are the recorded ones.")
    return out + _notices(ctx.state.dataset)


# ── keeping it for save_plot ─────────────────────────────────────────────────
def _keep_figure(ctx, figure, drawn: dict) -> str:
    with rc_overrides({"svg.fonttype": "none"}):          # text stays text, so the report can read its size
        png, svg = _picture(figure, "png", _SAVED_DPI), _picture(figure, "svg", 100)
    return _keep(ctx, _figure(tab="Tracking", png=png, svg=svg, caption=caption(drawn)), drawn)


def caption(drawn: dict) -> str:
    """What the figure shows, a line a fact, from the answer and never from the request."""
    lines = [f"{drawn['kind']}: {drawn['value_is']}"]
    if "lineage" in drawn:
        of = drawn["lineage"]
        lines.append(f"Lineage {of['root_track_id']} of well {of['well']}, field {of['field']}: {of['tracks']} tracks, {of['divisions']} divisions")
    elif "field_of_lineages" in drawn:
        of = drawn["field_of_lineages"]
        lines.append(f"Well {of['well']}, field {of['field']}: {of['lineages_drawn']} of {of['lineages_in_field']} lineages, "
                     f"{of['tracks']} tracks, {of['divisions']} divisions")
    else:
        lines.append(f"Groups ({len(drawn['groups_named'])}): " + "; ".join(f"{g['name']} ({', '.join(g['wells'])})" for g in drawn["groups_named"]))
    lines += drawn["caption_on_the_figure"]
    if used := [f"{row['label']} {row.get('reads', row['value'])}" for row in drawn["settings_in_force"]]:
        lines.append("Settings: " + "; ".join(used))
    lines += drawn["units"]["notes"] + drawn["quality_filters"] + [c["in_words"] for c in drawn["cell_rules_of_this_request"]]
    return "\n".join(line for line in lines if line)
