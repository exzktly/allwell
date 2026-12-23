"""``agent.nanowell_image``: nanowells by their addresses, each as the Nanowells page's crop view cuts it.

A picture of its own rather than an address given to ``agent.field_image``: that one is asked for a field, which a person
who has a nanowell's address does not know, and shows one image at one time; this one follows a nanowell through its
timepoints, and what it states (the starting count, the rules, the rim) belongs to the nanowell and not to a field.

The page's own function cuts the crops (``image_compute.crops_for_sites``), so a nanowell is found in its tile by the same
arithmetic, and the cells marked in it are those of its own count. A panel is always the whole square the page cuts, with
what lies beyond the edge of the image left blank, so that a nanowell is in the middle of its panel wherever its tile ends.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from agent.protocol import NanowellImage, Refused, jsonable, need
from review.core.frame_render import lut_to_u8
from review.core.lazy import lazy_names
from review.domain.size_classes import SizeClassRule, classify_rows
from review.domain.z_view import is_look_only
from startup.app_fonts import fonts_dir
from ui import theme
from util.timepoint import hours_label

from . import _agent_data as nd
from . import _agent_look as look
from . import cell_gate_compute as cg
from . import controller as nwc
from ._array_key import state_word
from .array_compute import field_sites
from .array_hover_compute import focus_line
from .distribution_compute import match_channel
from .identity_focus_compute import address_text
from .image_compute import CROP_PAD, Crop, crops_for_sites
from .renderer import crop_scale, site_name
from .series_compute import crop_metric_lines, site_series
from .views_compute import lattice_kind

_compose, _fit_gray, _fitted, _png_base64 = lazy_names("review.features.agent._field_picture", "compose", "fit_gray", "fitted",
                                                      "png_base64")
_rgb, _hex = lazy_names("review.features.agent.field_image", "_rgb", "_hex")
_gates, _notices, _quality_filters = lazy_names("review.features.agent.describe", "_gates", "_notices", "_quality_filters")

#: The most nanowells and panels one picture holds, and the widths a panel can have.
MAX_NANOWELLS, MAX_PANELS, PANEL_PX_RANGE = 8, 48, (120, 600)
#: In pixels of the finished picture, which no widget holds: the widest it may be before a nanowell's timepoints go on in
#: the next row, the space around a panel, and the size of its text.
_WIDEST, _GAP, _TEXT_SIZE = 1500, 8, 13
PHASE = look.PHASE

SEAM = ("No single tile holds the whole nanowell with room around it: it lies at the edge of a tile or where tiles overlap, so "
        "the count was made on the tiles joined together or close to an edge. The picture is from the one tile that holds most "
        "of it.")


@dataclass
class _Panel:
    """One nanowell at one timepoint."""

    site: tuple[str, int, int]
    timepoint: str
    row: dict
    crop: Crop
    #: For each cell of the crop, whether it is left out of the count, and how many are for each reason.
    hidden: np.ndarray
    excluded_by: dict[str, int]
    #: ``""`` for the phase image.
    channel: str = ""
    #: For each cell of the crop its size class's place in the rule, -1 for neither; ``None`` when not asked for.
    classes: np.ndarray | None = None
    #: Its other measurements as written under it, when asked for.
    values: list[str] = field(default_factory=list)


def nanowell_image(ctx, params: NanowellImage) -> dict:
    """The picture *params* asks for as ``png`` (base64) and what is in it as ``drawn``, or :class:`Refused`."""
    nd.need_nanowell_run(ctx, "field_image")
    sites = _sites(ctx, params)
    plate = nd.judged(ctx, params, {"asked": list(dict.fromkeys(well for well, _q, _r in sites))}, "crops")
    channels = _channels(plate.data, params)
    classes = _size_classes(plate, params)
    rows = {site: _rows(plate, site) for site in sites}
    times = _times(plate, params, rows)
    if (n := len(channels) * sum(map(len, times.values()))) > MAX_PANELS:
        raise Refused(f"That is {n} panels and a picture holds {MAX_PANELS}. Name fewer nanowells, or timepoints_h.")
    if params.columns is not None and not 1 <= params.columns <= MAX_PANELS:
        raise Refused(f"columns must be from 1 to {MAX_PANELS}, not {params.columns}.")
    st = plate.asked
    st.metrics = plate.metrics
    st.z_view = look.plane_view(plate.data, params, sites[0][0], times[sites[0]][0], channels[0])
    # Each timepoint is read on its own rows, so a nanowell is never shown at another's.
    crops = {channel: crops_for_sites(plate.data, plate.metrics, sites, channel=channel, view=st.z_view,
                                      timepoints={tp for of in times.values() for tp in of}) for channel in channels}
    panels = [_panel(plate, site, tp, rows[site], crops[channel][site], channel, classes)
              for site in sites for channel in channels for tp in times[site]]
    if params.values:
        for p in panels:
            p.values = _values(plate, p)
    scales = {}
    for channel in channels:
        mine = [p for p in panels if p.channel == channel]
        _need_pictures(plate, mine, params, channel)
        scales[channel] = _scale(ctx, plate, mine, params, channel)
    rgb, placed = _drawn(ctx, plate, panels, {channel: scale for channel, (scale, _is) in scales.items()}, params)
    windows = [{"image_of": channel or PHASE, "low": scale.lo, "high": scale.hi, "is": _window_said(scale, said)}
               for channel, (scale, said) in scales.items()]
    drawn = {
        "image_of": channels[0] or PHASE if len(channels) == 1 else [channel or PHASE for channel in channels],
        "time_correction": nd.time_correction(plate),
        "nanowells": [_nanowell(plate, site, rows[site], [(p, at) for p, at in placed if p.site == site]) for site in sites],
        "window": {k: v for k, v in windows[0].items() if k != "image_of"} if len(windows) == 1 else windows,
        "marks": _marks_said(ctx, panels, classes) if params.marks else None,
        "picture": {"size_px": [rgb.shape[1], rgb.shape[0]], "panels": len(panels),
                    "is": "A panel is a square of the image around the nanowell's middle, captioned with its address, timepoint "
                          "and cell count. Blank beside a panel is margin, except on the sides cut_off_at names: there the image ends."},
        "z": " ".join(dict.fromkeys(filter(None, (nwc.crop_z_sentence(st, c, crops[c]) for c in channels)))) or None,
        "rules": nd.rules_said(plate), "gates": _gates(ctx), "quality_filters": _quality_filters(ctx),
        "saved_page_settings_not_applied": [text for on, text in (
            (is_look_only(ctx.state.feature_slice("nanowell").z_view), "The plane or projection chosen on the page's Z bar"),) if on]
        + [text for channel, (scale, _is) in scales.items() for text in look.saved_not_used(ctx, plate.data, channel, (scale.lo, scale.hi))],
        "notes": _notices(ctx.state.dataset),
    }
    return jsonable({"png": _png_base64(rgb), "drawn": drawn})


# ── what is asked for ────────────────────────────────────────────────────────
def _sites(ctx, params: NanowellImage) -> list[tuple[str, int, int]]:
    low, high = PANEL_PX_RANGE
    if not low <= params.panel_px <= high:
        raise Refused(f"panel_px must be from {low} to {high}, not {params.panel_px}.")
    if not params.nanowells:
        raise Refused("Name at least one nanowell by its well, q and r. test_nanowells lists those past the cutoff.")
    sites = [(n.well, n.q, n.r) for n in params.nanowells]
    for well, _q, _r in sites:
        need(well, sorted(ctx.state.dataset.well_paths), "well")
    if twice := [site_name(s) for s in dict.fromkeys(sites) if sites.count(s) > 1]:
        raise Refused(f"Named more than once: {', '.join(twice)}.")
    if len(sites) > MAX_NANOWELLS:
        raise Refused(f"A picture holds {MAX_NANOWELLS} nanowells, not {len(sites)}. Ask for them in turns.")
    return sites


def _channels(data, params: NanowellImage) -> list[str]:
    """The image channels as ``crops_for_sites`` takes them, the first first."""
    channels = [look.image_channel(data, asked) for asked in (params.channel, *params.more_channels)]
    if twice := [c or PHASE for c in dict.fromkeys(channels) if channels.count(c) > 1]:
        raise Refused(f"An image channel is named more than once: {', '.join(twice)}.")
    if len(channels) > 1 and (params.window_low, params.window_high) != (None, None):
        raise Refused("window_low and window_high are of one image channel, and this picture has several, each with its own. "
                      "Ask for one channel at a time, or use saved_window.")
    return channels


def _size_classes(plate, params: NanowellImage):
    """The dataset's size-class rule when its cells are to be drawn by it, or ``None``."""
    if not params.size_classes:
        return None
    if not params.marks:
        raise Refused("size_classes colors the cells' marks, and marks is off.")
    if not isinstance(plate.sizes, SizeClassRule) or not plate.sizes.active():
        raise Refused("No size classes are set on this dataset, so cells cannot be drawn by them. They are set on the app's Cell "
                      "Gating page.")
    return plate.sizes


def _rows(plate, site):
    """Every timepoint's row of the nanowell at *site*, or :class:`Refused` where the run gave none that address."""
    rows = site_series(plate.metrics, *site)
    if len(rows):
        return rows
    well = site[0]
    of_well = plate.metrics[plate.metrics["well"] == well]
    if not len(of_well):
        why = "; ".join(dict.fromkeys(str(block.get("reason") or block.get("status") or "no reason recorded")
                                      for block in (plate.data.grids.get(well) or {}).values()))
        raise Refused(f"No nanowell of {well} has an address at any timepoint, so none can be named: the run could not tell "
                      f"which nanowell is which ({why or 'no reason recorded'}). Use field_image to see its tiles.")
    q, r, ring = of_well["nw_q"], of_well["nw_r"], of_well["nw_ring"]
    raise Refused(f"There is no {site_name(site)}. {well} has {len(of_well.drop_duplicates(['nw_q', 'nw_r']))} nanowells with an "
                  f"address, q from {q.min():g} to {q.max():g} and r from {r.min():g} to {r.max():g}, out to ring {ring.max():g}.")


def _times(plate, params: NanowellImage, rows: dict) -> dict:
    """The timepoints shown of each nanowell: those asked for, or every one of its well."""
    held = {site: list(mine["timepoint"]) for site, mine in rows.items()}
    if not params.timepoints_h:
        return held
    asked = [nd.timepoint_named(plate.data, h, plate.rescale) for h in params.timepoints_h]
    if len(set(asked)) < len(asked):
        raise Refused("A timepoint is named more than once in timepoints_h.")
    for site, own in held.items():
        if lacking := [tp for tp in asked if tp not in own]:
            raise Refused(f"{site[0]} was not imaged at {', '.join(_time(plate.data, tp) for tp in lacking)}.")
    return {site: asked for site in held}


def _time(data, timepoint: str) -> str:
    """A timepoint's hours, or its own name when it states none."""
    h = nd.hours_of(data, timepoint)
    return timepoint if h is None else hours_label(h)


# ── the panels ───────────────────────────────────────────────────────────────
def _panel(plate, site, timepoint: str, rows, crops: dict, channel: str, rule) -> _Panel:
    crop = crops.get(timepoint) or Crop(None, "", "It has no row at this timepoint.")
    here = plate.metrics[(plate.metrics["well"] == site[0]) & (plate.metrics["timepoint"] == timepoint)]
    hidden, gated, in_fields = cg.hidden_cells(crop.cell_rows, plate.gate, site[0], timepoint, field_sites(here))
    row = rows[rows["timepoint"] == timepoint].iloc[0].to_dict()
    by = {"the dataset's cell gates and filters": gated, "a field left out whole": in_fields}
    if len(hidden) and not _known(row["n"]):       # a nanowell with no count here has no counted cell
        by, hidden = {f"the nanowell's state here: {state_word(str(row['state']))}": len(hidden)}, np.ones(len(hidden), dtype=bool)
    classes = None
    if rule is not None and crop.cell_rows is not None and len(crop.cell_rows):
        classes = classify_rows(crop.cell_rows, rule)
        if classes is None:
            raise Refused("The size classes of this dataset are in another unit than its cells' areas, so no cell has a class.")
    return _Panel(site, timepoint, row, crop, hidden, {why: n for why, n in by.items() if n}, channel, classes)


def _why_none(panel: _Panel) -> str:
    """Why *panel* has no picture."""
    state, reason = str(panel.row.get("state")), panel.row.get("reason")
    because = f" ({reason})" if isinstance(reason, str) and reason else ""
    return {"unaddressed": f"the run could not tell which nanowell is which at this timepoint{because}.",
            "not_located": f"the run did not find the well's nanowells at this timepoint{because}.",
            "absent": "the run did not find this nanowell in any image of this timepoint.",
            }.get(state, panel.crop.note)


def _need_pictures(plate, panels: list[_Panel], params: NanowellImage, channel: str) -> None:
    """Refuse a named timepoint without a picture, and a nanowell with none at all: a blank panel is no answer to either."""
    without = [p for p in panels if p.crop.image is None]
    if not params.timepoints_h:
        seen = {p.site for p in panels if p.crop.image is not None}
        without = [p for p in without if p.site not in seen]
    if without:
        said = [f"{site_name(p.site)} at {_time(plate.data, p.timepoint)}: {_why_none(p)}" for p in without[:4]]
        more = f" And {len(without) - 4} more." if len(without) > 4 else ""
        raise Refused(f"There is no {channel or PHASE} picture of {' '.join(said)}{more}")


def _scale(ctx, plate, panels: list[_Panel], params: NanowellImage, channel: str) -> tuple:
    """``(one brightness window over every panel of *channel*, so that they compare; what it is)``."""
    crops = [p.crop for p in panels]
    own = crop_scale(crops)
    if not params.saved_window and (params.window_low is None) != (params.window_high is None):      # the other end is the images'
        params = replace(params, window_low=own.lo if params.window_low is None else params.window_low,
                         window_high=own.hi if params.window_high is None else params.window_high)
    try:
        chosen, said = look.window(ctx, plate.data, params, channel)
    except Refused as exc:
        raise Refused(f"{exc} The window over these images would be {own.lo:g} to {own.hi:g}.") from exc
    return crop_scale(crops, chosen), said


# ── the picture ──────────────────────────────────────────────────────────────
@dataclass
class _Square:
    """Where a crop lies in the whole square the page would cut were the image endless, in the crop's pixels."""

    left: int
    top: int
    width: int
    height: int
    cut_off: list[str]


def _square(crop: Crop) -> _Square:
    rows, columns = crop.image.shape
    if crop.rim is None:
        return _Square(0, 0, columns, rows, [])
    x, y, radius = crop.rim
    half = CROP_PAD * radius
    # ``image_compute._cut_at``'s corners. The hair's breadth is what the way back from micrometers can lose of a whole number.
    left, right = math.floor(x + 0.5 - half + 1e-6), math.ceil(x + 0.5 + half - 1e-6)
    top, bottom = math.floor(y + 0.5 - half + 1e-6), math.ceil(y + 0.5 + half - 1e-6)
    left, top = min(left, 0), min(top, 0)
    right, bottom = max(right, columns), max(bottom, rows)
    sides = {"left": left < 0, "right": right > columns, "top": top < 0, "bottom": bottom > rows}
    return _Square(-left, -top, right - left, bottom - top, [side for side, cut in sides.items() if cut])


def _drawn(ctx, plate, panels: list[_Panel], scales: dict, params: NanowellImage) -> tuple[np.ndarray, list]:
    """The whole picture, and each panel with what is stated of its place in it."""
    from PIL import Image, ImageDraw, ImageFont

    squares = [None if p.crop.image is None else _square(p.crop) for p in panels]
    # One square, and so one scale, for all panels whose pixels are of one size: a size that changes is the nanowell's own.
    sides: dict = {}
    for p, sq in zip(panels, squares):
        if sq is not None:
            sides[p.crop.um_per_px] = max(sides.get(p.crop.um_per_px, 0), sq.width, sq.height)
    # An image is enlarged a whole number of times, so a panel can be smaller than asked. A caption needs its own width.
    widest = max(_fitted((side, side), params.panel_px)[0][1] for side in sides.values())
    font = ImageFont.truetype(str(fonts_dir() / "Inter-SemiBold.ttf"), _TEXT_SIZE)
    captions = ["\n".join(_caption(plate, p, several=len(scales) > 1)) for p in panels]
    above = max(said.count("\n") + 1 for said in captions) * (_TEXT_SIZE + 4)
    step = max(widest, *(math.ceil(ImageDraw.Draw(Image.new("L", (1, 1))).multiline_textbbox((0, 0), said, font=font)[2])
                         for said in captions)) + _GAP
    pitch = widest + above + _GAP
    columns = max(1, (_WIDEST - _GAP) // step)
    if params.columns is not None:
        if params.columns > columns:
            raise Refused(f"{params.columns} columns do not fit: at this panel_px a picture holds {columns} side by side.")
        columns = params.columns
    cells, row, column = [], 0, 0
    one_each = len({p.timepoint for p in panels}) == 1
    for k, p in enumerate(panels):
        if k and (column == columns or ((p.site, p.channel) != (panels[k - 1].site, panels[k - 1].channel) and not one_each)):
            row, column = row + 1, 0
        cells.append((row, column))
        column += 1
    height = (row + 1) * pitch + _GAP
    width = max(1, max(c for _r, c in cells) + 1) * step + _GAP
    canvas = np.full((height, width, 3), _rgb(theme.CPub.bg), dtype=np.uint8)
    corners = [(_GAP + c * step, _GAP + r * pitch) for r, c in cells]
    placed = []
    for p, sq, (r, c), (x, y) in zip(panels, squares, cells, corners):
        at = {"row": r + 1, "column": c + 1, "x": x, "y": y + above, "scale": None, "cut_off": [], "outlined": 0}
        if sq is not None:
            rgb, at["scale"], at["outlined"] = _painted(ctx, p, sq, sides[p.crop.um_per_px], scales[p.channel], params)
            canvas[y + above:y + above + rgb.shape[0], x:x + rgb.shape[1]] = rgb
            at["cut_off"] = sq.cut_off
        placed.append((p, at))
    image = Image.fromarray(canvas)
    draw = ImageDraw.Draw(image)
    for (x, y), said in zip(corners, captions):
        draw.multiline_text((x, y), said, fill=_rgb(theme.CPub.text), font=font, spacing=4)
    return np.asarray(image), placed


def _caption(plate, panel: _Panel, *, several: bool) -> list[str]:
    count = panel.row.get("n")
    said = f"{count:g} cell{'' if count == 1 else 's'}" if _known(count) else state_word(str(panel.row.get("state")))
    lines = [site_name(panel.site) + (f" · {panel.channel or PHASE}" if several else ""), f"{_time(plate.data, panel.timepoint)} · {said}"]
    lines += panel.values
    return lines if panel.crop.image is not None else [*lines, "No picture"]


def _values(plate, panel: _Panel) -> list[str]:
    """The nanowell's other measurements, as the page writes them under a crop. The line above holds its count or state."""
    if not _known(panel.row.get("n")):
        return []
    return crop_metric_lines(panel.row, match_channel(panel.channel, plate.data.channels) if panel.channel else None, plate.sizes)[1:]


def _painted(ctx, panel: _Panel, sq: _Square, side: int, scale, params: NanowellImage) -> tuple[np.ndarray, float, int]:
    """One panel, how many of its pixels an image pixel is, and how many cells are outlined rather than dotted."""
    crop = panel.crop
    left, top = sq.left + (side - sq.width) // 2, sq.top + (side - sq.height) // 2
    whole = np.zeros((side, side), dtype=np.uint8)
    rows, columns = crop.image.shape
    whole[top:top + rows, left:left + columns] = lut_to_u8(crop.image, *scale.of(crop))
    size, times = _fitted((side, side), params.panel_px)
    layers, rings, points, outlined = [], [], [], 0
    if params.marks:
        inks = _inks(ctx)
        by_class = [ink for ink, _name in theme.size_class_inks()] if panel.classes is not None else []
        inks |= {f"class {k}": ink for k, ink in enumerate(by_class)}
        masks = {kind: np.zeros(size, dtype=bool) for kind in inks if kind != "nanowell"}
        for k, (x, y) in enumerate(crop.cells if crop.cells is not None else ()):
            kind = "excluded" if panel.hidden[k] else "counted"
            if by_class and kind == "counted" and (which := int(panel.classes[k])) >= 0:
                kind = f"class {which}"
            outline = crop.outlines[k] if crop.outlines is not None else None
            if outline:
                outlined += 1
                for boundary in outline:
                    _trace(masks[kind], (np.asarray(boundary, dtype=float) + (left + 0.5, top + 0.5)) * times)
            else:
                points.append(((x + left + 0.5) * times - 0.5, (y + top + 0.5) * times - 0.5, _rgb(inks[kind])))
        layers = [(mask, _rgb(inks[kind])) for kind, mask in masks.items()]
        if crop.rim is not None:
            x, y, radius = crop.rim
            rings = [((x + left + 0.5) * times - 0.5, (y + top + 0.5) * times - 0.5, radius * times, _rgb(inks["nanowell"]))]
    gray = _fit_gray(whole, size)
    imaged = np.zeros((side, side), dtype=np.uint8)
    imaged[top:top + rows, left:left + columns] = 255
    rgb = _compose(gray, size)
    rgb[_fit_gray(imaged, size) < 128] = _rgb(theme.CPub.bg)
    marked = _compose(np.zeros(size, dtype=np.uint8), size, layers, dashed=crop.footprint, rings=rings, points=points)
    drawn = marked.any(axis=-1)
    rgb[drawn] = marked[drawn]
    return rgb, times, outlined


def _trace(mask: np.ndarray, corners: np.ndarray) -> None:
    """Set the pixels of *mask* under the closed line through *corners*, ``(x, y)`` measured from the picture's corner."""
    after = np.roll(corners, -1, axis=0)
    for (x0, y0), (x1, y1) in zip(corners, after):
        n = max(2, 2 * math.ceil(max(abs(x1 - x0), abs(y1 - y0))) + 1)
        xs = np.floor(np.linspace(x0, x1, n)).astype(int)
        ys = np.floor(np.linspace(y0, y1, n)).astype(int)
        inside = (xs >= 0) & (ys >= 0) & (xs < mask.shape[1]) & (ys < mask.shape[0])
        mask[ys[inside], xs[inside]] = True


# ── the answer ───────────────────────────────────────────────────────────────
def _inks(ctx) -> dict:
    """The colors ``agent.field_image`` draws the same things in."""
    return {"counted": ctx.state.review_image.boundary_color, "excluded": theme.Colors.exclusion_population,
            "nanowell": theme.Colors.accent}


def _marks_said(ctx, panels: list[_Panel], rule) -> dict:
    footprint = any(p.crop.footprint for p in panels)
    colors = {name: _hex(ink) for name, ink in _inks(ctx).items()}
    if rule is not None:
        colors = {"counted, in neither size class": colors.pop("counted"),
                  **{label: _hex(ink) for label, (ink, _name) in zip(rule.labels, theme.size_class_inks())}, **colors}
    return {"colors": colors,
            "is": "A ring is the nanowell's rim as the run placed it. A cell is outlined where the run kept its outline, and is a "
                  "dot where it did not. Only this nanowell's own cells are marked: one in a neighbor beside it is not."
                  + (" A dashed outline is the cell's whole extent through the planes." if footprint else "")}


def _window_said(scale, said: str) -> str:
    if scale.montage is not None:
        said += f" Panels from the run's montage are drawn from {scale.montage[0]:g} to {scale.montage[1]:g} and do not compare."
    return said


def _known(value) -> bool:
    return isinstance(value, (int, float, np.integer, np.floating)) and math.isfinite(value)


def _whole(value) -> int | None:
    return int(value) if _known(value) else None


def _nanowell(plate, site, rows, panels: list) -> dict:
    well, q, r = site
    first = rows.iloc[0].to_dict()
    return {"name": site_name(site), "well": well, "q": q, "r": r,
            "label": address_text((q, r), lattice_kind(plate.data, well, first["timepoint"])),
            "ring": _whole(first["nw_ring"]),
            "starting_cells": _whole(first["n0"]), "rules": nd.judgement(plate, rows),
            "timepoints": [_timepoint(plate, panel, at) for panel, at in panels]}


def _timepoint(plate, panel: _Panel, at: dict) -> dict:
    row, crop = panel.row, panel.crop
    state = str(row.get("state"))
    reason = row.get("reason")
    said = {**nd.timepoint_said(plate.data, panel.timepoint), "panel": {k: at[k] for k in ("row", "column", "x", "y")},
            "image_of": panel.channel or PHASE, "state": state_word(state), "reason": reason if isinstance(reason, str) and reason else None,
            "cells_counted": _whole(row.get("n")),
            **({"measurements": panel.values} if panel.values else {}), "tile": nd.tile_named(row.get("owner")),
            "on_a_seam": bool(row["fused"]) if isinstance(row.get("fused"), (bool, np.bool_)) else None,
            "rim_focus": focus_line(row, plate.focus), "rim_in_focus": _in_focus(row, plate.focus)}
    if row.get("identity_ok") is False:
        said["identity"] = f"The run's check found this may be another nanowell than at the other timepoints. {row['identity_reason']}"
    if said["on_a_seam"]:
        said["seam"] = SEAM
    if crop.image is None:
        return {**said, "picture": None, "why_no_picture": _why_none(panel)}
    left_out = int(panel.hidden.sum())
    marked = len(panel.hidden) - left_out
    if crop.cells is not None and marked != (said["cells_counted"] or 0):
        said["not_every_cell_is_marked"] = f"{said['cells_counted'] or 0} cells were counted, and {marked} are in the picture."
    return {**said, "picture": {
        "from": "tile" if crop.source == "tile" else "montage", "note": crop.note,
        "um_per_image_px": crop.um_per_px, "um_per_picture_px": crop.um_per_px / at["scale"],
        "rim_diameter_um": None if crop.rim is None else 2 * crop.rim[2] * crop.um_per_px, "cut_off_at": at["cut_off"],
        "cells_in_the_picture": None if crop.cells is None else {
            "counted": marked, **_by_class(plate, panel), "excluded": left_out, "excluded_by": panel.excluded_by, "outlined": at["outlined"]}}}


def _by_class(plate, panel: _Panel) -> dict:
    if panel.classes is None:
        return {}
    counted = panel.classes[~panel.hidden]
    return {"by_size_class": {**{label: int((counted == k).sum()) for k, label in enumerate(plate.sizes.labels)},
                              "neither": int((counted < 0).sum())}}


def _in_focus(row: dict, rule) -> bool | None:
    """``None`` where the rim was not judged: no rim was fitted, too few to compare it with, or the rule is off."""
    if not rule.active() or not (_known(row.get("focus")) and row["focus"] > 0 and _known(row.get("rim_focus_ref"))):
        return None
    return row["rim_focus_ok"] is not False and row["focus"] >= rule.fraction * row["rim_focus_ref"]
