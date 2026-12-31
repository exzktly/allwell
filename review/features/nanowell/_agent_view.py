"""``agent.nanowell_view``: the Nanowells page's own pictures of an array and of many nanowells at once.

Four of them. ``array`` is the Array view, one well at one timepoint: the stitched image, or the raw tiles, under the
layers the page can put on it. ``extremes`` is the Extremes view, a well's largest and smallest fold changes as rows of
crops. ``gallery`` is the pop-out's window of the Distribution view: every nanowell whose value lies in a range, as rows of
crops or put together as one hexagon. ``identity`` is the Identity view's Blink of a well, zoomed onto one nanowell, which
is what **Go to nanowell** shows: two pictures, the reference timepoint and the compared one mapped into its pixels.

Each is composed by the function the page calls, on the request's own page (``_agent_page``), whose pictures are read at
once. What the answer states of the nanowells is read back from what was drawn and held against the request's own table.
"""

from __future__ import annotations

import base64
import io
import math
from dataclasses import fields, replace


from agent.protocol import Group, NanowellView, Refused, jsonable, need
from review.domain.time_rescale import rescale_for

from . import _agent_data as nd
from . import _agent_look as look
from . import _agent_page as ap
from . import _identity_controller as idc
from . import _identity_zoom as izoom
from . import _window_controller as wnc
from . import controller as nwc
from . import window_compute as wc
from ._agent_draw import nine
from ._agent_keep import keep_figure
from ._array_key import state_word
from .crop_grid_compute import shown_timepoints
from .distribution_compute import metric_column
from .renderer import crop_scale, site_name

_SIZE_IN = {"array": (10.0, 9.0), "extremes": (12.0, 9.0), "gallery": (12.0, 9.0)}
#: The most crops one picture is made of: each is cut from a full-size tile.
MAX_CROPS = 400
PHASE = look.PHASE
#: Which fields of the request each picture has a use for, beyond those they share.
_OWN = {"array": {"well", "center_on"}, "extremes": {"well", "timepoints_h"},
        "gallery": {"groups", "timepoints_h", "value_low", "value_high", "page"}, "identity": {"well", "center_on"}}
_IS = {"array": "The nanowells of one well where the run found them, over its image.",
       "extremes": "The nanowells of one well whose fold change is largest and smallest, one row each.",
       "gallery": "Every nanowell whose value lies in the range asked for.",
       "identity": "The Identity view's Blink of one well, zoomed onto one nanowell: the reference timepoint, then the "
                   "compared one mapped into the reference's pixels. Labels that stay put name the same nanowells."}
#: The fields the Identity view has a use for. Its picture draws no nanowell's value, over the montages the run saved.
_IDENTITY_FIELDS = {"view", "well", "center_on", "timepoint_h", "dpi"}


def nanowell_view(ctx, params: NanowellView) -> dict:
    """The picture *params* asks for as ``png``, ``drawn`` and ``figure_id``, or :class:`Refused`."""
    nd.need_nanowell_run(ctx, "field_image")
    tables = nd.Tables()
    params = _checked(ctx, params, tables)
    if params.view == "identity":
        return _identity(ctx, params)
    plate, fig, png, said = _made(ctx, params, tables)
    plate.force.find_idle(lambda settings: _made(ctx, replace(params, settings=settings), tables)[2], png)
    st, params = plate.asked, plate.params
    drawn = {"kind": f"Nanowells, {params.view.capitalize()}", "view": params.view, "is": _IS[params.view],
             "metric": params.metric, "metric_is": nwc._label(params.metric, said["channel"], plate.data, plate.sizes),
             **said, "image_of": st.image_channel or PHASE, **nd.common(ctx, plate)}
    return jsonable({"png": base64.b64encode(png).decode("ascii"), "drawn": drawn, "figure_id": keep_figure(ctx, fig, drawn)})


def _checked(ctx, params: NanowellView, tables) -> NanowellView:
    """*params* with the wells it draws as its groups, once every field it gives has a use in its view. A view of one well
    that names none is of the page's own."""
    own = _OWN[params.view]
    blank = NanowellView(view=params.view)
    if params.view == "identity":
        given = [f.name for f in fields(NanowellView) if f.name not in _IDENTITY_FIELDS
                 and getattr(params, f.name) != getattr(blank, f.name)]
        if given:
            raise Refused(f'{", ".join(given)} would change nothing: the view identity draws the run\'s identity check '
                          "and montages, and takes only well, center_on, timepoint_h and dpi.")
        if params.center_on is None:
            raise Refused("Give center_on, the nanowell to zoom onto: the view identity is what Go to nanowell shows.")
    for name in sorted(set().union(*_OWN.values()) - own):
        if getattr(params, name) != getattr(blank, name):
            of = " and ".join(view for view, names in _OWN.items() if name in names)
            raise Refused(f'{name} is of the view {of}, and "{params.view}" has no use for it.')
    if "well" in own:
        if not params.well:
            page = ap.AskedPage(ctx, ap.saved_state(ctx, None, nd.pages_groups(ctx, params.view, tables), params.view), params.view)
            params, tables.data, tables.without = replace(params, well=nwc.page_well(page)), None, []
        return replace(params, groups=[Group(params.well, [params.well])])
    if params.value_low is None and params.value_high is None:
        raise Refused("Give value_low, value_high or both: the gallery shows the nanowells whose value lies in that range.")
    low, high = _range(params)
    if not low <= high:
        raise Refused(f"value_low must not be above value_high, and {low:g} is above {high:g}.")
    if params.page < 1:
        raise Refused(f"page counts from 1, so it cannot be {params.page}.")
    return params


def _identity(ctx, params: NanowellView) -> dict:
    """The Identity view's Blink of ``params.well`` zoomed onto ``params.center_on``, both frames: the page's own
    composition (``_identity_controller.draw_identity``) from the page's own inputs, then its own zoom onto the nanowell."""
    nd._check_dpi(params.dpi)
    well = params.well
    need(well, sorted(ctx.state.dataset.well_paths), "well")
    data = nd.read_tables(ctx, [well])
    page = ap.AskedPage(ctx, ap.saved_state(ctx, data, {well: [well]}, "identity"), "identity")
    st = page.st
    if params.timepoint_h is not None:
        named = nd.timepoint_named(data, params.timepoint_h, rescale_for(ctx.state.plot))
        st.timepoint = need(named, data.timepoints(well), f"timepoint of {well}")
    site = (well, params.center_on.q, params.center_on.r)
    nwc.blink_on(st, site)
    timepoint = idc.page_timepoint(st, well)
    idc.page_inputs(page, st, well, timepoint, nwc._fetch)          # reads the montages, and is asked again for them
    fig = page.takes(nd.page_figure(10, 9))
    drawn = idc.draw_identity(fig, data, well=well, timepoint=timepoint,
                              **idc.page_inputs(page, st, well, timepoint, nwc._fetch))
    if drawn is None:
        raise Refused(f"The Identity view cannot blink {well} there. {nd.said_instead(fig)}")
    if not drawn.focus.found:
        raise Refused(drawn.focus.text)
    izoom.restore(st, drawn)
    page.style(fig)
    pictures, names = [], []
    for frame, artists in enumerate(drawn.frames):
        idc.ir.show_frame(drawn, frame)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=params.dpi, facecolor=fig.get_facecolor())
        pictures.append(base64.b64encode(buf.getvalue()).decode("ascii"))
        names += [a.get_text() for a in artists if a.get_gid() == "nw-identity-frame"]
    return jsonable({"png": pictures[0], "more_png": pictures[1:], "drawn": {
        "kind": "Nanowells, Identity", "view": "identity", "is": _IS["identity"], "well": well,
        "nanowell": site_name(site), "zoomed": bool(st.identity_zoom), "says": drawn.focus.text, "pictures": names,
        "timepoint": nd.timepoint_said(data, timepoint), "reference": nd.timepoint_said(data, drawn.pair.reference),
        "verdict": data.identity[well][timepoint][0], "notes": list(nd._notices(ctx.state.dataset))}})


def _range(params: NanowellView) -> tuple[float, float]:
    return (-math.inf if params.value_low is None else float(params.value_low),
            math.inf if params.value_high is None else float(params.value_high))


def _made(ctx, params: NanowellView, tables) -> tuple:
    """``(plate, figure, its PNG, what is stated of it)``."""
    plate = nd.read_plate(ctx, params, params.view, tables)
    channel, timepoint = nd.check_metric(plate, params)
    params = plate.params
    st = plate.asked
    st.metrics, st.gate, st.subset = plate.metrics, plate.gate, plate.base
    st.timepoint = timepoint or ""
    fig = plate.page.takes(nd.page_figure(*_SIZE_IN[params.view]))
    said = {"array": _array, "extremes": _extremes, "gallery": _gallery}[params.view](plate, params, fig, channel, timepoint)
    if params.view != "gallery":        # the pop-out is a figure of its own
        plate.page.style(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=params.dpi, facecolor=fig.get_facecolor())
    return plate, fig, buf.getvalue(), {"channel": channel, "timepoint": nd.timepoint_said(plate.data, timepoint) if timepoint else None,
                                        **said}


def _window_said(plate, crops: dict, timepoints) -> dict:
    """The brightness of the crops drawn: the page's own scale over them all."""
    scale = crop_scale([(of or {}).get(tp) for of in crops.values() for tp in timepoints], nwc.display_range(plate.page))
    said = plate.page.window_is
    if scale.montage is not None:
        said += f" Crops from the run's montage are drawn from {scale.montage[0]:g} to {scale.montage[1]:g} and do not compare."
    return {"low": scale.lo, "high": scale.hi, "is": said}


def _array_window(plate, image) -> dict | None:
    chosen = nwc.display_range(plate.page)
    if image is None:
        return None
    if plate.asked.layers.image == "montage":
        return {"low": None, "high": None, "is": "The run's montage is an 8-bit picture, drawn as the run saved it."}
    if chosen is None:
        return {"low": None, "high": None, "is": "Taken from this well's own tiles, so brightness does not compare between wells."}
    return {"low": chosen[0], "high": chosen[1], "is": plate.page.window_is}


# ── one well's array ─────────────────────────────────────────────────────────
def _of_the_tiles_only(plate, params: NanowellView) -> None:
    """Refuse what only the raw tiles have, when the array is drawn on something else."""
    layers = plate.asked.layers
    if layers.image == "tiles":             # never under lattice positions, which the page draws with no image
        return
    has = "phase only and is drawn as the run saved it" if layers.image == "montage" and not layers.lattice() else "not drawn"
    given = {"image_channel": bool(plate.asked.image_channel), "plane": params.plane is not None,
             "projection": params.projection is not None, "window_low": params.window_low is not None,
             "saved_window": params.saved_window}
    if of := [name for name, on in given.items() if on]:
        raise Refused(f"{' and '.join(of)} would change nothing: the array's image is {has}. Set array_image to tiles for the "
                      "microscope's own images.")


def _array(plate, params: NanowellView, fig, channel, timepoint) -> dict:
    st, well = plate.asked, params.well
    need(timepoint, plate.data.timepoints(well), f"timepoint of {well}")
    if params.center_on is not None:
        st.array_goto = (well, params.center_on.q, params.center_on.r)
        if not len(plate.metrics[(plate.metrics["nw_q"] == params.center_on.q) & (plate.metrics["nw_r"] == params.center_on.r)
                                 & (plate.metrics["timepoint"] == timepoint)]):
            raise Refused(f"There is no {site_name(st.array_goto)} at that timepoint to center the picture on.")
    _of_the_tiles_only(plate, params)
    nwc._array_image(plate.page, st, well, timepoint)          # reads what it finds unread, and is asked again below
    model = image = None
    for _again in range(4):               # a closer look asks for finer tiles, which are then drawn
        fig.clear()
        image, image_note = nwc._array_image(plate.page, st, well, timepoint)
        note = " ".join([nwc.OVERLAYS_HIDDEN_NOTE] * st.overlays_hidden + plate.notes)
        model = nwc.draw_view(fig, "array", plate.added, plate.data, axis="wells", layers=nwc.drawn_layers(st),
                              image=image, image_note=image_note, region=st.region, look_only=nwc.zbc.looking(st),
                              **nd.draw_arguments(plate, channel, timepoint)
                              | {"well": well, "well_timepoint": timepoint, "note": note})[1]
        if model is None:
            raise Refused(f"Nothing could be drawn. {nd.said_instead(fig)}")
        if st.array_goto is not None and nwc._centre_array_goto(st, model):
            continue
        wants = set() if model.rendered is None else {(tile, None) for tile in model.rendered.unread} | set(model.rendered.wants)
        if not wants or image is None or set(image.failed) >= {tile for tile, _level in wants}:
            break
        nwc._want_tiles(plate.page, wants)
    if st.layers.image != "off" and not st.layers.lattice() and image is None:
        # The page draws the nanowells alone and says why; a request for the image itself is not answered by that.
        if params.image_channel or params.plane or params.projection or params.window_low is not None or params.saved_window or (
                "array_image" in params.settings):
            raise Refused(f"There is no image to draw the array on. {image_note} Set array_image to off to draw the nanowells alone.")
        image_note = f"The nanowells are drawn without an image. {image_note}"
    if model.scene.well != well or model.scene.timepoint != timepoint:
        raise Refused(f"The app drew {model.scene.well} at {model.scene.timepoint}, not {well} at {timepoint}.")
    rows = plate.metrics[plate.metrics["timepoint"] == timepoint]
    states = rows["state"].map(lambda s: state_word(str(s))).value_counts()
    return {"well": well, "nanowells_at_this_timepoint": {str(k): int(v) for k, v in states.items()},
            "image": image_note or None, "window": _array_window(plate, image), "outside_the_rules_are": "drawn dimmed, except those a rule of the "
            "request left out, which are not drawn", "center_on": None if params.center_on is None else site_name(
                (well, params.center_on.q, params.center_on.r))}


# ── one well's largest and smallest ──────────────────────────────────────────
def _columns(plate, params: NanowellView) -> list[str]:
    named = [nd.timepoint_named(plate.data, h, plate.rescale) for h in params.timepoints_h]
    if len(set(named)) < len(named):
        raise Refused("A timepoint is named more than once in timepoints_h.")
    return named


def _extremes(plate, params: NanowellView, fig, channel, timepoint) -> dict:
    st = plate.asked
    metric, _channel, _note = nwc.resolve_metric("extremes", params.metric, channel, plate.data.channels,
                                                 nwc.is_volume(plate.data))
    if metric != params.metric:
        raise Refused(f"The view extremes ranks nanowells by a fold change, and {params.metric} is none. Use {metric}.", [metric])
    st.extremes_tps = _columns(plate, params) or st.extremes_tps
    shown = nwc.extremes_columns([str(tp) for tp in plate.data.timepoints(params.well)], timepoint, st.extremes_tps)
    _few_enough(2 * st.extremes_n * len(shown))
    model = nwc.compose_extremes(plate.page, st, fig, plate.added, plate.base, nd.subset_label(plate), metric=metric,
                                 channel=channel, well=params.well, note=" ".join(plate.notes))
    if model is None or not model.sites():
        raise Refused(f"No nanowell of {params.well} has a fold change there. {nd.said_instead(fig)}")
    at = plate.kept[plate.kept["timepoint"] == timepoint]
    values = sorted(map(nine, at[metric_column(metric, channel)].dropna()))
    if (model.timepoint, [nine(r.value) for r in model.largest], [nine(r.value) for r in model.smallest]) != (
            timepoint, values[::-1][:len(model.largest)], values[:len(model.smallest)]):
        raise Refused("The app ranked other nanowells than those the rules keep. This is a defect in All-Well.")
    return {"well": params.well, "largest": [_row(r) for r in model.largest], "smallest": [_row(r) for r in model.smallest],
            "nanowells_ranked": model.ranked, "not_ranked": model.excluded,
            "window": _window_said(plate, {site: st.crops.get(site) for site in model.sites()}, shown),
            "z": _z_said(st, {site: st.crops.get(site) for site in model.sites()}),
            "columns": [nd.timepoint_said(plate.data, tp) for tp in shown]}


def _z_said(st, crops: dict) -> str | None:
    return nwc.crop_z_sentence(st, nwc.page_image_channel(st), crops) or None


def _row(row) -> dict:
    well, q, r = row.site
    return {"rank": row.rank, "name": site_name(row.site), "well": well, "q": q, "r": r, "value": row.value}


def _few_enough(crops: int) -> None:
    if crops > MAX_CROPS:
        raise Refused(f"That is up to {crops} crops and a picture is made of at most {MAX_CROPS}. Name fewer timepoints_h.")


# ── every nanowell in a range of values ──────────────────────────────────────
def _gallery(plate, params: NanowellView, fig, channel, timepoint) -> dict:
    st, page = plate.asked, plate.page
    low, high = _range(params)
    if params.timepoints_h:
        st.popout_tps, st.popout_tps_none = _columns(plate, params), False
    elif st.popout_tps_none:
        raise Refused("The page's pop-out is saved with Timepoints: None, so it shows nothing. Name timepoints_h.")
    figure = nd.page_figure(8, 6)
    st.hits, model = nwc.draw_view(figure, "distribution", plate.added, plate.data, axis="wells", dist_style="beeswarm",
                                   **nd.draw_arguments(plate, channel, timepoint))
    if model is None:
        raise Refused(f"No nanowell can be shown. {nd.said_instead(figure)}")
    values = [float(v) for s in model.swarms() for v in s.values]
    if not values:
        raise Refused(f"No nanowell has a value of {model.label} there.")
    st.window_model = model
    box = (max(low, min(values)), min(high, max(values)))
    if box[0] > box[1] or not (inside := [v for v in values if low <= v <= high]):
        raise Refused(f"No nanowell has a value from {low:g} to {high:g}. The values are from {min(values):g} to {max(values):g}.")
    st.windows = {wc.window_key(model.column, model.axis): wc.DistributionWindow(
        model.column, model.axis, tuple(dict.fromkeys(wc.column_key(s, model.axis) for s in model.swarms())), *box,
        drawn_under=wc.settings_key(st), n_at_drawing=len(inside))}
    rows = wnc.current(st)[1].rows
    if sorted(nine(r.value) for r in rows) != sorted(map(nine, inside)):
        raise Refused("The app put other nanowells in the range than have a value in it. This is a defect in All-Well.")
    pages = wnc.page_count(st)
    if params.page > pages:
        raise Refused(f"There {'is one page' if pages == 1 else f'are {pages} pages'}, so there is no page {params.page}.")
    st.window_page = params.page - 1
    every = [str(tp) for tp in plate.data.timepoints()]
    if st.popout_layout == "hex":
        columns = shown_timepoints(plate.data.timepoints(), st.popout_tps)
        members = wnc.composite_page(page, st, rows, columns[-1])[0]
    else:
        columns = nwc.extremes_columns(every, timepoint or "", st.popout_tps)
        members = rows[st.window_page * st.popout_rows:][:st.popout_rows]
    _few_enough(len(members) * len(columns))
    wnc.draw_window_popout(page, st, fig)
    shown = [tuple(t[2]) for t in st.popout_tiles] if st.popout_layout == "hex" else list(dict.fromkeys(
        tuple(site) for site in st.popout_hits.values()))
    if set(shown) - {tuple(r.site) for r in members}:
        raise Refused("The app drew other nanowells than those on this page. This is a defect in All-Well.")
    crops = wnc._page_crops(st, [r.site for r in members], columns)
    group_of = {w: name for name, wells in plate.groups.items() for w in wells}
    return {"range": {"low": box[0], "high": box[1]}, "nanowells_in_range": len(rows), "page": params.page, "pages": pages,
            "shown": [{**_row(r), "group": group_of[r.site[0]]} for r in members],
            "window": _window_said(plate, crops, [str(tp) for tp in columns]), "z": _z_said(st, crops),
            "not_a_real_array": st.popout_layout == "hex" or None,
            "columns": [nd.timepoint_said(plate.data, str(tp)) for tp in columns]}
