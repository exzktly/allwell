"""``agent.cell_images``: single cells cut out of their images, side by side, each with its values.

The Cell Browser's gallery without its page: which cells, in which order, and each tile are what that page's own functions
make of the request, on a page of the request's own (``_image_page.AskedTable``). One cell at every timepoint of its track is
the same picture of other cells; which those are is asked of the Tracking feature, so a corrected track is followed as corrected.

**With nothing else asked, the tiles are the page's own**: every channel, the raw image, the outline, each tile stretched by
itself, and also the cells that the dataset's gates and filters leave out of its results. The answer says which those are.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from importlib import import_module

import numpy as np

from agent.protocol import CellAddress, CellChannel, CellImages, Refused, in_any_case, need
from domain.image_identity import CellKey
from domain.tp_match import tp_close
from review.core.app_runtime import AppRuntime
from review.core.lazy import lazy_names
from review.data import dataset_dims, frame_load
from review.data.data_loading import df_included_mask, get_rows, resolve_value_series
from review.data.mask_source import edit_notice_line
from review.data.volume_mask import is_volume
from review.domain.qc_params import is_nanowell_run
from review.domain.selections_model import well_display_label
from startup.app_fonts import fonts_dir
from ui import theme
from util.timepoint import hours_label

from . import _image_page as ip
from ._field_picture import png_base64
from .describe import _gates, _notices, _quality_filters
from .field_image import _rgb, _reasons
from .image_grid import _is_raw

_BROWSER = "review.features.image_browser.cell_browser"
_collect, _Criterion, _SortKey, _properties, _sort_fields, _all_channels = lazy_names(
    f"{_BROWSER}.collect", "collect_cells", "Criterion", "SortKey", "enumerate_properties", "sort_field_options", "cell_browser_channels")
_BrowserState, = lazy_names(f"{_BROWSER}.state", "CellBrowserState")
_strip, _side = lazy_names(f"{_BROWSER}._tiles_load", "compose_cell_strip", "compose_cell_side")
_tile, _page_cells, _centre_plane = lazy_names(f"{_BROWSER}.worker", "compose_cell_rgb", "page_cells_of", "centre_plane_token")

MAX_CELLS, MAX_PX_RANGE = 100, (300, 2000)
_GAP, _TEXT_LINE, _LEAST_TILE = 10, 14, 90
#: The edge a crop is taken to have when the page chooses how far to stretch a side view.
_SIDE_FITS_FROM = 110
OUTLINE = "The yellow line is the cell's own outline."
#: The name the request's own cells have on its page. No saved list is touched or read under it.
_ASKED = "the cells asked for"


@dataclass
class _Cell:
    """One cell of the picture."""

    at: object
    counted: bool
    values: dict[str, float | None]
    left_out_by: list[str] = field(default_factory=list)
    rgb: np.ndarray | None = None
    why: str = ""
    less: str = ""
    plane: str = ""
    #: The plane numbers of a strip, and what the page prints under a side view.
    planes: list[int] = field(default_factory=list)
    depth: list[str] = field(default_factory=list)


class _Browser(ip.AskedTable):
    """The Cell Browser's page over the wells of one request."""

    def __init__(self, ctx, wells: list[str]) -> None:
        super().__init__(ctx)
        chosen = type(ctx.state.selection)()
        chosen.selected_wells = set(wells)
        self.state.selection, self.state.plot = chosen, type(ctx.state.plot)()
        self.runtime.cell_browser = _browser_runtime(_BrowserState())
        # Only whether a cell's image is there is asked of the table; a cell's own planes are the Cell Browser's.
        self.table.fixed_vals = {"plane": ip.opening_plane(self)}


def _browser_runtime(state):
    """The Cell Browser's live namespace for one request: the real kind, so every field the page has not set reads ``None``."""
    own = AppRuntime(store={}).cell_browser
    own.state = state
    return own


def cell_images(ctx, params: CellImages) -> dict:
    """The picture of the cells *params* asks for and what is known of each, or :class:`Refused`."""
    if ctx.features.get("Cell Browser") is None or ctx.features.get("Image Table") is None:
        raise Refused("This build of All-Well has no Cell Browser, so it cannot cut cells out of their images.")
    if is_nanowell_run(ctx.state.dataset.pipeline_info):
        raise Refused("A nanowell run keeps its cells as points, with no shape to cut out. nanowell_image shows a nanowell with its cells.")
    _check(params)
    if params.tile_shows != "centre plane" and not is_volume(ctx):
        raise Refused(f"tile_shows {params.tile_shows!r} is for cells measured through their whole depth. This dataset's cells are flat.")
    channels = _channels(ctx, params.channels or [CellChannel(name) for name in _all_channels(ctx)])
    track, notes = None, []
    if params.follow is not None:
        track = _track(ctx, params.follow)
        wanted = [CellAddress(params.follow.well, fov, hours, cell) for fov, hours, cell in track["cells"] if cell is not None]
    elif params.saved_list is not None:
        wanted, said = _saved(ctx, params.saved_list)
        notes += said
    else:
        wanted = params.cells
    wells = sorted({c.well for c in wanted}) if wanted else params.wells or dataset_dims.well_options(ctx)
    for well in wells:
        need(well, dataset_dims.well_options(ctx), "well")
    page = _Browser(ctx, wells)
    names = _Properties(page)
    found, matched, uncounted = _found(page, params, names, wanted)
    if not found:
        raise Refused(_none(params, matched))
    if params.saved_list is not None and len(found) < matched:
        notes.append(f"{matched - len(found)} cells of {params.saved_list} are not measured any more, so they are not here.")
    shown = found[params.skip:params.skip + (params.count or page.runtime.cell_browser.state.page_size)]
    if not shown:
        raise Refused(f"There are {len(found)} such cells, and skip passes over {params.skip}.")
    cells = [_measured(page, at, names) for at in shown]
    windows = _draw(page, cells, channels, params)
    if all(c.rgb is None for c in cells):
        raise Refused(f"None of these cells has a picture. {cells[0].why}")
    while (sheet := _sheet(page, cells, names, params)) is None:
        if params.count is not None or len(cells) == 1:
            raise Refused(f"{len(cells)} cells do not fit a picture of {params.max_px} pixels large enough to see. Ask for fewer with "
                          "count, or for fewer values, or raise max_px.")
        cells = cells[:len(cells) * 4 // 5]
    if len(cells) < len(shown):
        notes.append(f"The Cell Browser shows {len(shown)} cells at once. {len(cells)} fit this picture. skip {params.skip + len(cells)} shows the next.")
    picture, places, scale = sheet
    um = page.um
    edited = edit_notice_line(ctx, sorted({c.at.well for c in cells}))
    return {"png": png_base64(picture), "drawn": {
        "cells": [_said(page, k + 1 + params.skip, c, place) for k, (c, place) in enumerate(zip(cells, places, strict=True))],
        "cells_found": len(found), "cells_not_shown": len(found) - len(cells),
        "cells_outside_the_datasets_gates_and_filters": {"count": uncounted, "are_among_these": not params.counted_only},
        "order": _order(params, names), "properties": {c: names.label(c) for c in names.used},
        **({"track": {k: v for k, v in track.items() if k != "cells"}} if track else {}),
        "windows": windows,
        "picture": {"size_px": [picture.shape[1], picture.shape[0]], "picture_px_per_image_px": round(scale, 4),
                    "um_per_image_px": um, "um_per_picture_px": None if um is None else round(um / scale, 5)},
        "outlines": OUTLINE if params.outlines else None,
        "gates": _gates(ctx), "quality_filters": _quality_filters(ctx),
        "notes": [n for n in (*notes, edited, *_notices(ctx.state.dataset)) if n],
    }}


# ── the request ──────────────────────────────────────────────────────────────
def _check(params: CellImages) -> None:
    ways = {"cells": params.cells, "saved_list": params.saved_list, "follow": params.follow}
    given = [name for name, value in ways.items() if value]
    if len(given) > 1:
        raise Refused(f"{' and '.join(given)} each say which cells to show. Give one.")
    if given:
        beside = [name for name in ("wells", "timepoints_h", "fovs", "where", "sort_by", "counted_only") if getattr(params, name)]
        if given == ["saved_list"]:
            beside = [name for name in beside if name not in ("sort_by",)]
        if beside:
            raise Refused(f"{given[0]} says which cells to show, so {', '.join(beside)} would have no effect. Leave "
                          f"{'it' if len(beside) == 1 else 'them'} out.")
    if params.sort_by is None and not params.highest_first:
        raise Refused("highest_first says how sort_by orders the cells, and there is no sort_by.")
    low, high = MAX_PX_RANGE
    if not low <= params.max_px <= high:
        raise Refused(f"max_px must be from {low} to {high}, not {params.max_px}.")
    if params.count is not None and not 1 <= params.count <= MAX_CELLS:
        raise Refused(f"count must be from 1 to {MAX_CELLS}, not {params.count}. skip shows the ones after.")
    if params.skip < 0:
        raise Refused("skip cannot be negative.")
    for asked in params.where:
        if asked.low is None and asked.high is None:
            raise Refused(f"where names {asked.property} without a low or a high, so it would choose nothing.")


def _channels(ctx, asked: list[CellChannel]) -> list[CellChannel]:
    names = list(ctx.state.channel.fluor_channels)
    phase = frame_load.phase_channel(ctx.state.dataset.pipeline_info)
    names += [phase] if phase and phase not in names else []
    out = []
    for one in asked:
        name = in_any_case(one.channel, names) or need(one.channel, names, "channel")
        colors = {k: v for k, v in import_module(f"{ip._PACKAGE}.image_compose").LUT_COLORS.items() if v or k == "Greys"}
        if one.colors is not None:
            need(one.colors, list(colors), "color of a blend")
        window = (one.window_low, one.window_high)
        if window != (None, None) and (None in window or window[0] >= window[1]):
            raise Refused(f"The brightness window of {name} needs a low and a higher high. Leave both out for each cell's own.")
        out.append(replace(one, channel=name))
    if len({c.channel for c in out}) < len(out) or len({c.show for c in out}) > 1:
        raise Refused("Name each channel once, and show all of them corrected or all of them raw.")
    return out


class _Properties:
    """What of a cell can be asked for: by the page's label or the table's column, in any case."""

    def __init__(self, page) -> None:
        self._labels = dict(_sort_fields(page)) | dict(_properties(page))
        self._measured = dict(_properties(page))
        self.used: list[str] = []

    def find(self, asked: str, *, order: bool = False) -> str:
        offered = self._labels if order else self._measured
        by_name = {**{label: column for column, label in offered.items()}, **{column: column for column in offered}}
        hit = in_any_case(asked, list(by_name)) or need(asked, list(offered.values()), "property of a cell")
        column = by_name[hit]
        if column in self._measured and column not in self.used:
            self.used.append(column)
        return column

    def label(self, column: str) -> str:
        return self._labels[column]


def _saved(ctx, name: str) -> tuple[list[CellAddress], list[str]]:
    from review.core import cell_sets

    held = cell_sets.sets(ctx)
    need(name, [s.name for s in held], "saved list of cells")
    asked = cell_sets.find(ctx, name)
    stale = cell_sets.stale_summary(ctx, asked)
    hours = ip.hours_of(ctx, {c[0] for c in asked.cells})
    cells = [CellAddress(w, f, hours.get(frame_load.norm_token(t), frame_load.numeric_token(t)), int(n))
             for w, f, t, n in sorted(cell_sets.usable_cells(ctx, asked))]
    if not cells:
        raise Refused(f"{name} has no cell to show. {stale}")
    return cells, [f"{name} is {stale}."] if stale else []


def _track(ctx, cell: CellAddress) -> dict:
    """The cells of the track that holds *cell*: ``(field, hours, cell or None)`` a timepoint, and what is said of it."""
    if ctx.features.service("tracking.track_of") is None:
        raise Refused("This build of All-Well has no Tracking page, so a cell cannot be followed.")
    token, hours = _token(ctx, cell)
    track = ctx.features.query("tracking.track_of", ctx, cell.well, cell.fov, token, cell.cell, default=None)
    got = None if track is None else ctx.features.query("tracking.track_frames", ctx, cell.well, track, default=None)
    if not got or not got[0]:
        rows = get_rows(ctx, cell.well)
        why = (f"the cells of {cell.well} were not followed over time" if rows is None or "track_id" not in rows.columns or rows.track_id.isna().all()
               else "it is in no track, or is not in the table")
        raise Refused(f"Cell {cell.cell} of {cell.well}, field {cell.fov}, {hours_label(cell.timepoint_h)} cannot be followed: {why}.")
    frames = [(fov, hours[frame_load.norm_token(tp)], nid) for fov, tp, nid in got[0]]
    seen = [h for _f, h, nid in frames if nid is not None]
    return {"cells": frames, "id": track, "from_h": seen[0], "to_h": seen[-1], "the_images_run_to_h": max(hours.values()),
            "ends_before_the_images_do": bool(got[1]), "timepoints_without_the_cell_h": [h for _f, h, nid in frames if nid is None]}


def _token(ctx, cell: CellAddress) -> tuple[str, dict[str, float]]:
    need(cell.well, dataset_dims.well_options(ctx), "well")
    hours = ip.hours_of(ctx, [cell.well])
    token = next((t for t, h in hours.items() if tp_close(h, cell.timepoint_h)), None)
    if token is None:
        need(cell.timepoint_h, list(hours.values()), "timepoint")
    return token, hours


# ── which cells ──────────────────────────────────────────────────────────────
def _found(page, params: CellImages, names: _Properties, wanted: list[CellAddress]) -> tuple[list, int, int]:
    """The cells in the order they are shown, how many the request matched, and how many of those do not count."""
    criteria = [_Criterion(names.find(w.property), w.low, w.high) for w in params.where]
    order = [] if params.sort_by is None else [_SortKey(names.find(params.sort_by, order=True), not params.highest_first)]
    for asked in params.values:
        names.find(asked)
    if wanted:
        cells = _named(page, wanted, order, all_there=params.saved_list is None)
        return cells, len(wanted), len(cells) - len(_counted(page, cells))
    times = None
    if params.timepoints_h:
        held = list(ip.hours_of(page, page.state.selection.selected_wells).values())
        for asked in params.timepoints_h:
            if not any(tp_close(asked, h) for h in held):
                need(asked, held, "timepoint")
        times = list(params.timepoints_h)
    fields = [frame_load.norm_token(f) for f in params.fovs] or None
    for asked in fields or ():
        need(asked, dataset_dims.fov_options(page), "field")
    cells = _collect(page, criteria, times, fields, order)
    counted = _counted(page, cells)
    return counted if params.counted_only else cells, len(cells), len(cells) - len(counted)


def _counted(page, cells: list) -> list:
    """Those of *cells* that the dataset's gates and filters keep in its results."""
    kept = {}
    for well in {c.well for c in cells}:
        keeps = df_included_mask(get_rows(page, well)).astype(bool)
        kept[well] = set(keeps.index[keeps])
    return [c for c in cells if c.row_idx in kept[c.well]]


def _named(page, wanted: list[CellAddress], order: list, all_there: bool) -> list:
    """The rows of *wanted*, in its order unless another was asked for. One that is not measured is refused if *all_there*."""
    from review.domain.cell_set import CellSet

    keys, tokens = {}, {}
    for cell in wanted:
        at = (cell.well, cell.timepoint_h)
        if at not in tokens:
            tokens[at] = _token(page, cell)[0]
        token = tokens[at]
        key = CellKey.from_row({"fov": cell.fov, "timepoint": token, "nucleus_id": cell.cell}, well=cell.well).as_tuple()
        if key in keys:
            raise Refused(f"Cell {cell.cell} of {cell.well}, field {cell.fov}, {hours_label(cell.timepoint_h)} is named twice.")
        keys[key] = cell
    lists = type(page.state.cell_sets)()
    lists.sets.append(CellSet(name=_ASKED, cells=frozenset(keys), created="", source="", note="", fingerprints={}))
    page.state.cell_sets, page.runtime.cell_browser.state.saved_cells = lists, _ASKED
    found = _collect(page, [], None, None, order)
    at = {CellKey.from_row({"fov": c.fov, "timepoint": c.tp_token, "nucleus_id": c.nucleus_id}, well=c.well).as_tuple(): c for c in found}
    if all_there and (gone := [cell for key, cell in keys.items() if key not in at]):
        first = gone[0]
        raise Refused(f"{len(gone)} of these cells {'is' if len(gone) == 1 else 'are'} not in the table: cell {first.cell} of "
                      f"{first.well}, field {first.fov}, {hours_label(first.timepoint_h)}" + (" and others." if len(gone) > 1 else "."))
    return found if order else [at[key] for key in keys if key in at]


def _none(params: CellImages, matched: int) -> str:
    if matched and params.counted_only:
        return f"All {matched} cells that fit are left out by the dataset's own gates and filters. Without counted_only they are shown."
    return "No measured cell fits." + (" The ranges in where leave none." if params.where else "")


def _measured(page, at, names: _Properties) -> _Cell:
    row = get_rows(page, at.well).loc[[at.row_idx]]
    ratios = page.state.channel.ratio_index
    values = {c: float(v) if math.isfinite(v := resolve_value_series(row, c, ratios).iloc[0]) else None for c in names.used}
    made = _Cell(at, bool(df_included_mask(row).iloc[0]), values)
    if not made.counted:
        key = CellKey.from_row({"fov": at.fov, "timepoint": at.tp_token, "nucleus_id": at.nucleus_id}, well=at.well)
        nid = int(float(at.nucleus_id))
        made.left_out_by = list(_reasons(page, np.array([nid], dtype=np.int64), at.well, key.fov, key.tp).get(nid, ()))
    return made


# ── the picture ──────────────────────────────────────────────────────────────
def _draw(page, cells: list[_Cell], channels: list[CellChannel], params: CellImages) -> dict:
    """Cut every cell out of its images as the page does, and say how bright each channel is."""
    names, corrected = [c.channel for c in channels], channels[0].show == "corrected"
    cache, misses, notes = page.table.image_cache, set(), {}
    page.table.channel_opts = {c.channel.upper(): ip._Channel(channel=c.channel, render=c.show).to_dict() for c in channels}
    ip._reset(page)
    tints = {c.channel.strip().lower(): tuple(int(255 * v) for v in (_tint(c.colors) or (1, 1, 1))) for c in channels if c.colors}
    together = _page_cells([c.at for c in cells])

    def compose(cell: _Cell, luts: dict, extents: dict):
        if params.tile_shows != "centre plane":
            how = {"use_tophat": corrected, "scan_misses": misses, "extents": extents, "frame_notes": notes}
            if params.tile_shows == "planes":
                return _one_strip(_strip(page, cell.at, names, params.outlines, cache, luts, tints, **how), cell)
            return _one_side(_side(page, cell.at, names, params.outlines, cache, _SIDE_FITS_FROM, luts, tints, **how), cell)
        return _tile(page, cell.at, names, params.outlines, cache, luts, tints, corrected, scan_misses=misses, extents=extents,
                     frame_notes=notes, page_cells=together)
    luts = {c.channel.strip().lower(): (c.window_low, c.window_high) for c in channels if c.window_low is not None}
    extents: dict = {}
    for k, cell in enumerate(cells):
        cell.rgb = compose(cell, luts, extents)
        page.need_time(f"Cutting out {len(cells)} cells takes too long for one request: {k + 1} were cut", k + 1 == len(cells))
        _why(page, cell, channels, notes)
        cell.plane = _centre_plane(page, cell.at, names, cache) if cell.rgb is not None else ""
    said = {}
    for c in channels:
        if (key := c.channel.strip().lower()) in extents:
            said[c.channel] = {"low": c.window_low, "high": c.window_high,
                               "set_by": "the request" if key in luts else "each cell's own, from its 1st to its 99th percentile",
                               "images_lowest": extents[key][0], "images_highest": extents[key][1], "image": c.show}
    return said


def _one_strip(tile, cell: _Cell) -> np.ndarray | None:
    """The planes of a cell side by side, first to last, with a line between them."""
    if tile is None:
        return None
    cell.planes = [square.number for square in tile.squares]
    line = np.full((tile.squares[0].rgb.shape[0], 1, 3), _rgb(theme.CPub.bg), dtype=np.uint8)
    return np.hstack([part for square in tile.squares for part in (square.rgb, line)][:-1])


def _one_side(tile, cell: _Cell) -> np.ndarray | None:
    """A cell on its centre plane, over the cut through its depth."""
    if tile is None:
        return None
    cell.depth = list(tile.lines)
    line = np.full((1, tile.xy.shape[1], 3), _rgb(theme.CPub.bg), dtype=np.uint8)
    return np.vstack([tile.xy, line, tile.xz])


def _tint(name: str):
    return import_module(f"{ip._PACKAGE}.image_compose").LUT_COLORS[name]


def _why(page, cell: _Cell, channels: list[CellChannel], notes: dict) -> None:
    """Say why *cell* has no picture, or what its picture lacks."""
    at, said = cell.at, []
    token = frame_load.norm_token(at.tp_token)
    names = ip.Names((), (), (), {token: at.timepoint_h}, ())
    missing = []
    for c in channels:
        here = {"well": at.well, "chan": c.channel.upper(), "tp": token, "fov": frame_load.norm_token(at.fov)}
        if why := ip.why_missing(page, here, names):
            missing.append(why)
            continue
        if c.show == "corrected" and is_volume(page):       # the table looks for no corrected image of a volume, the tiles do
            frame_load.resolve_member_ref(page, page.table.image_cache, at.well, c.channel.strip().lower(), here["fov"], token,
                                          use_tophat=True, raw_fallbacks=page.table.raw_fallbacks)
        if _is_raw(page, here):
            said.append(f"{c.channel} is the raw image, because the run saved no corrected one: the background is still in it.")
    if cell.rgb is None:
        held = frame_load.load_mask_array(page, page.table.image_cache, at.well, at.tp_token, at.fov)
        cell.why = " ".join(missing) if len(missing) == len(channels) else notes.get((at.well, str(at.tp_token), str(at.fov))) or (
            f"The run saved no label map for {at.well}, field {at.fov}, {hours_label(at.timepoint_h)}, so the cell has no shape to cut out."
            if held is None else "The label map holds no such cell.")
        return
    cell.less = " ".join(missing + said)


def _sheet(page, cells: list[_Cell], names: _Properties, params: CellImages) -> tuple[np.ndarray, list[dict], float] | None:
    """The tiles in reading order at one scale, each in a place large enough for the largest, with its number and values over it;
    ``None`` when they would be too small to see."""
    from PIL import Image, ImageDraw, ImageFont

    tall, wide = (max(c.rgb.shape[axis] for c in cells if c.rgb is not None) for axis in (0, 1))
    font = ImageFont.truetype(str(fonts_dir() / "Inter-SemiBold.ttf"), _TEXT_LINE)
    captions = [_caption(page, k + 1 + params.skip, c, names) for k, c in enumerate(cells)]
    ruler = ImageDraw.Draw(Image.new("L", (1, 1)))
    text_w = max(math.ceil(ruler.textlength(line, font=font)) for said in captions for line in said)
    text_h = max(map(len, captions)) * (_TEXT_LINE + 4)
    best = None
    for columns in range(1, len(cells) + 1):
        rows = math.ceil(len(cells) / columns)
        room = min(((params.max_px - _GAP) / columns - _GAP) / wide, ((params.max_px - _GAP) / rows - _GAP - text_h) / tall)
        if text_w > (params.max_px - _GAP) / columns - _GAP:
            break
        if best is None or room > best[0]:
            best = (room, columns, rows)
    if best is None or best[0] * max(tall, wide) < _LEAST_TILE:
        return None
    room, columns, rows = best
    scale = math.floor(room) if room >= 1 else room
    step, pitch = max(round(wide * scale), text_w) + _GAP, max(1, round(tall * scale)) + text_h + _GAP
    canvas = Image.new("RGB", (columns * step + _GAP, rows * pitch + _GAP), _rgb(theme.CPub.bg))
    draw, places = ImageDraw.Draw(canvas), []
    for k, (cell, said) in enumerate(zip(cells, captions, strict=True)):
        x, y = _GAP + (k % columns) * step, _GAP + (k // columns) * pitch
        draw.multiline_text((x, y), "\n".join(said), fill=_rgb(theme.CPub.text), font=font, spacing=4)
        if cell.rgb is not None:
            height, width = (max(1, round(n * scale)) for n in cell.rgb.shape[:2])
            how = Image.NEAREST if scale >= 1 else Image.BOX
            canvas.paste(Image.fromarray(cell.rgb).resize((width, height), how), (x, y + text_h))
        places.append({"row": k // columns + 1, "column": k % columns + 1, "x": x, "y": y + text_h})
    return np.asarray(canvas), places, scale


def _caption(page, number: int, cell: _Cell, names: _Properties) -> list[str]:
    at = cell.at
    lines = [f"{number}. {well_display_label(page, at.well)} · {hours_label(at.timepoint_h)}"]
    lines += [f"{names.label(c)}: {'none' if v is None else f'{v:.4g}'}" for c, v in list(cell.values.items())[:2]]
    return lines if cell.rgb is not None else [*lines, "No picture"]


# ── the answer ───────────────────────────────────────────────────────────────
def _said(page, number: int, cell: _Cell, place: dict) -> dict:
    at = cell.at
    return {"number": number, "well": at.well, "label": well_display_label(page, at.well), "fov": frame_load.norm_token(at.fov),
            "timepoint_h": at.timepoint_h, "cell": int(float(at.nucleus_id)), "values": cell.values, "counted": cell.counted,
            **({"left_out_by": cell.left_out_by} if not cell.counted else {}),
            **({"plane": cell.plane} if cell.plane else {}), **({"planes": cell.planes} if cell.planes else {}),
            **({"depth": cell.depth} if cell.depth else {}),
            "picture": place if cell.rgb is not None else None,
            **({"why_no_picture": cell.why} if cell.rgb is None else {}), **({"shows_less": cell.less} if cell.less else {})}


def _order(params: CellImages, names: _Properties) -> str:
    if params.sort_by is not None:
        by = names.label(names.find(params.sort_by, order=True))
        return f"{by}, {'highest' if params.highest_first else 'lowest'} first; a cell without a value comes last"
    if params.follow is not None:
        return "over time"
    return "as asked" if params.cells else "as the table holds them, by well"

