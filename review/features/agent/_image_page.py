"""The Image Table as one request would have it: its layout, its settings, its images and what they came short of.

:class:`AskedTable` stands in for the app's ``ctx`` with an Image Table state, a brightness state and a crop of its own. The
page's own functions lay the grid out, choose the brightness, draw it and write its settings on that, exactly as they do for
a person, and the person's page is never touched: nothing has to be put back. It has no widget and saves nothing.

**What a request leaves out is as the page was saved** (:meth:`AskedTable.put_saved`, :func:`over_saved`): its wells, channels,
windows, colors, layout, crop, plane, labels and scale bar. An agent and a person who open one dataset see one picture.

**The page's limits are refusals here.** The page cuts a grid that is too long and says so in its status bar. An agent would
not see that, so a grid that lost a cell is refused with the counts (:func:`lay_out`).
"""

from __future__ import annotations

import copy
import math
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from functools import partial
from importlib import import_module
from typing import Any

import numpy as np

from agent.protocol import GridChannel, ImageGrid, Refused, in_any_case, need
from agent.settings import Settings, Source
from domain.tp_match import tp_close
from review.core.lazy import lazy, lazy_names
from review.data import dataset_dims, frame_load
from review.data.crop_tool import CropTool
from review.data.data_loading import get_rows
from review.data.nanowell_images import is_nanowell_frame
from review.data.observations import fold_change_scale, nanowell_metric_for_token
from review.data.volume_mask import is_volume
from review.domain.z_view import volume_default_plane
from util.timepoint import hours_label

from ._cutoffs import own_cutoff

PAGE, MOVIE = "Image Table", "Image Table movie"
_PACKAGE = "review.features.image_browser.image_table"
MOST_COLUMNS, MOST_ROWS = 12, 60
#: How long a request may take. A client gives up on one at 180 s, and the last step is not interrupted.
LONGEST_S = 130.0

_apply_spec = lazy(f"{_PACKAGE}.build_layout", "image_table_apply_spec")
_Table, _Channel, _Axis, _Spec, _plane_token, _spec_from = lazy_names(
    f"{_PACKAGE}.state", "ImageTableState", "ChannelSpec", "Axis", "TableSpec", "plane_token", "spec_from_state")
_prefetch = lazy(f"{_PACKAGE}._prefetch", "_prefetch_cell_arrays")
_pool = lazy(f"{_PACKAGE}._auto_lut", "_compute_auto_luts")
_new_channel, _start = lazy_names(f"{_PACKAGE}.builder_view", "new_channel_spec", "_default_spec")
_gate_columns = lazy("review.features.image_browser.review_image.collect", "_binary_gate_columns")
_last_time = lazy(f"{_PACKAGE}.build_layout", "_last_timepoint_set")
_load_cell, _axis_values = lazy(f"{_PACKAGE}.export", "_load_cell_array"), lazy(f"{_PACKAGE}.grid_layout", "_axis_dim_values")
_page_base, _window_of, _snapshot_plane, _reset, _show_of, _mask = lazy_names(
    f"{_PACKAGE}.image_compose", "_binary_base", "_parse_lut", "snapshot_drawn_plane", "reset_scan_misses", "_row_display_opts", "_load_mask_array")

_AXIS_NAMES = {"well": "wells", "timepoint": "timepoints", "field": "fields", "channel": "channels"}
#: The page's word for each name an agent gives a dimension.
_DIM = {"well": "well", "timepoint": "timepoint", "field": "fov", "channel": "channel"}
WITHHELD = {
    "dpi": "max_px sets how large the picture is.",
    "gallery_quality": "it is of a grid saved in Saved Plots, and this one is not saved.",
}
MOVIE_WITHHELD = {
    "image_table_output": "the request says that it is a movie.",
    "image_table_movie_fmt": "the ending of destination says it.",
}
NOT_IN_A_MOVIE = "a movie's frames have no margins, titles or names beside the images. label_mode writes in each image."
_ONLY_LIVE = {"cell_gap": "it spaces the images on the page's own screen and in a movie. In this picture cell_pad does."}


# ── the stand-in for ctx ─────────────────────────────────────────────────────
class _Runtime:
    """What the page keeps of its widgets, all absent but the cells and the crop."""

    def __init__(self, crop) -> None:
        self.cells: list = []
        self.crop_tool = crop

    def __getattr__(self, _name: str) -> None:
        return None


class _Runtimes:
    def __init__(self, runtime, table: _Runtime) -> None:
        self._runtime, self.image_table = runtime, table

    def __getattr__(self, name: str) -> Any:
        return getattr(self._runtime, name)


class _State:
    def __init__(self, state, table) -> None:
        # The brightness and colors a person chose in Segmentation are theirs; a request names its own.
        self._state, self.image_table, self.image_view = state, table, type(state.image_view)()

    def feature_slice(self, name: str) -> Any:
        return self.image_table if name == "image_table" else self._state.feature_slice(name)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._state, name)


class _Said:
    """The status bar: the page says there what it left out."""

    def __init__(self) -> None:
        self.said: list[str] = []

    def set_status(self, text: str, *_more: Any, **_kw: Any) -> None:
        self.said.append(str(text))


class _NoSaves:
    def schedule_save(self, *_what: Any) -> None:
        """The page is thrown away with the request."""


class AskedTable:
    """``ctx`` for the page's own functions."""

    def __init__(self, ctx) -> None:
        self._ctx = ctx
        self.table = _Table()
        self.state = _State(ctx.state, self.table)
        self.runtime = _Runtimes(ctx.runtime, _Runtime(None))
        self.notify, self.persistence = _Said(), _NoSaves()
        #: The wells stand where they are on the plate, so a place can be empty.
        self.on_plate = False
        self._began = time.monotonic()
        #: The page's own layout and channels: as it was saved with the dataset, or as a new page starts.
        self.saved = None
        self.was_saved = False
        #: What the picture takes from the saved page, in words; whether that is all of its layout; and what to say of it.
        self.from_saved: list[str] = []
        self.as_saved = False
        self.notes: list[str] = []
        #: Who set each channel's window, by the page's token.
        self.window_by: dict[str, str] = {}
        #: The run's own pixel size. The page draws a scale bar only of one that is entered on it.
        self.um = dataset_dims.dataset_scale(ctx)[0] or None
        # A picture an agent shows is looked at on whatever is behind it, so it starts on white and not on nothing.
        import_module(f"{_PACKAGE}.export")._export_opts(self)["transparent_bg"] = False

    def __getattr__(self, name: str) -> Any:
        if name == "window":
            raise AttributeError("a request's page has no window")
        return getattr(self._ctx, name)

    def put_saved(self) -> None:
        """Put the page as the dataset's saved view has it, or as a new one starts, by the page's own restore, less what that does to its widgets.
        Where the page is open here, as it stands there."""
        table, page_io = self.table, import_module(f"{_PACKAGE}.view_state_io")
        held = copy.deepcopy((self._ctx.runtime.view_state.pending or {}).get(PAGE) or page_io.snapshot_image_table(self._ctx))
        if not held:
            table.active_timepoints = _last_time(self)
            self.saved = _start(self)
            return
        self.was_saved = True
        page_io._restore_spacing(self, held)
        page_io._restore_display(self, held)
        page_io._restore_scope(self, held)
        table.row_dims, table.col_dims = list(held.get("row_dims") or []), list(held.get("col_dims") or [])
        table.channel_opts, table.fixed_vals = held.get("channel_opts") or {}, held.get("fixed_vals") or {}
        table.composite, table.group_size = bool(held.get("composite")), int(held.get("group_size") or 0)
        page_io._clamp_restored_plane(self)
        self.set_crop(held.get("crop"))
        self.notes += self.notify.said
        self.um = table.pixel_size_um or self.um
        self.saved = _spec_from(table)

    def set_crop(self, crop) -> None:
        """*crop* as the page keeps it, ``(top, left, bottom, right)``; nothing for the whole image."""
        tool = CropTool()
        if crop:
            tool.set_crop(tuple(int(v) for v in crop), notify=False)
        self.runtime.image_table.crop_tool = tool if crop else None

    @property
    def took_s(self) -> float:
        return time.monotonic() - self._began

    def need_time(self, what: str, over: bool = False) -> None:
        """Refuse a request that has gone on too long, *what* saying how far it got; one that is *over* is let be."""
        if not over and self.took_s > LONGEST_S:
            raise Refused(f"{what} in {self.took_s:.0f} s. Ask for fewer wells, timepoints, fields or channels.")

    @property
    def cells(self) -> list[list[dict]]:
        return self.runtime.image_table.cells

    @property
    def crop(self):
        return self.runtime.image_table.crop_tool


# ── the settings ─────────────────────────────────────────────────────────────
class _Quiet:
    """A store of the page that sets without drawing: the page's setters draw the grid on screen again when there is one."""

    def __init__(self, page: AskedTable, store) -> None:
        self._page, self._store = page, store

    def write(self, path: str, value: Any) -> None:
        table = self._page.runtime.image_table
        cells, table.cells = table.cells, []
        try:
            self._store.write(path, value)
        finally:
            table.cells = cells

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)


def settings_of(page: AskedTable, *, movie: bool = False) -> Settings:
    controls = import_module(f"{_PACKAGE}.controls")
    store = _Quiet(page, controls.ImageTableStore(page))

    def sources() -> Iterator[Source]:
        idle = (lambda spec: "" if _in_a_movie(spec) else NOT_IN_A_MOVIE) if movie else lambda spec: _ONLY_LIVE.get(spec.id, "")
        yield Source(lambda: controls.SPECS, store, no_use=lambda spec: idle(spec) or _unused(page, spec))
        if movie:
            page.table.output = "movie"
            output = import_module(f"{_PACKAGE}._output_controls")
            yield Source(lambda: output.output_specs(True), output.OutputStore(page))
    if movie:
        return Settings(MOVIE, sources, {}, WITHHELD | MOVIE_WITHHELD, where="on a movie")
    return Settings(PAGE, sources, {}, WITHHELD, where="on this grid")


def _in_a_movie(spec) -> bool:
    return spec.place.section in ("Scale bar", "Cell labels") or spec.id == "cell_gap"


def list_of(ctx, params) -> dict:
    """``list_settings`` of an image page: read off its page with nothing on it, after the settings that are tried."""
    if ctx.features.get("Image Table") is None:
        raise Refused("This build of All-Well has no Image Table, so it has no settings of one.")
    if params.channel is not None:
        raise Refused(f"The settings of {params.kind} do not depend on a channel. Leave it out.")
    page = AskedTable(ctx)
    force = InForce.of(page, movie=params.kind == MOVIE)
    page.put_saved()
    force.put(params.settings)
    return {"kind": params.kind, **force.settings.listed(params.group, force.plain), "settings_in_force": force.said()}


def _unused(page: AskedTable, spec) -> str:
    """Why a control that the page shows all the time has nothing to act on, by the setting that decides it."""
    table, section = page.table, spec.place.section
    if section == "Scale bar" and spec.id != "scale_bar_show" and not table.scale_bar_show:
        return "scale_bar_show is false."
    if section == "Scale bar" and spec.id not in ("scale_bar_show", "pixel_size_um") and not table.pixel_size_um:
        return f"the page has no pixel size, so it draws no bar. Give pixel_size_um{f': this run says {page.um:g}' if page.um else ''}."
    if section == "Cell labels" and spec.id != "label_mode" and table.label_mode == "none":
        return "label_mode is none."
    if spec.id == "title_fontsize" and not table.export_opts.get("show_titles"):
        return "show_titles is false."
    return ""


@dataclass
class InForce:
    """A request's settings on its page, and what the answer says of them."""

    settings: Settings
    #: Each on a page that is new, and as the dataset's saved page has it.
    plain: dict[str, Any]
    before: dict[str, Any] = field(default_factory=dict)
    given: Mapping[str, Any] = field(default_factory=dict)
    #: Those of *given* without which the picture is the same, and those for which there was no time to find out.
    idle: list[str] = field(default_factory=list)
    unchecked: list[str] = field(default_factory=list)

    @classmethod
    def of(cls, page: AskedTable, *, movie: bool = False) -> InForce:
        """The settings of *page*, which nothing has been put on yet."""
        settings = settings_of(page, movie=movie)
        return cls(settings, settings.values())

    def put(self, given: Mapping[str, Any]) -> None:
        self.before, self.given = self.settings.values(), given
        self.settings.need_offered(given)
        self.settings.apply(given)

    def said(self) -> list[dict]:
        rows = self.settings.not_default(self.given, self.plain, self.before)
        for row in rows:
            if row["name"] in self.idle:
                row["changed_nothing"] = True
            elif row["name"] in self.unchecked:
                row["whether_it_changed_anything"] = "not checked"
        return rows


# ── the names of a request, in the dataset's own words ───────────────────────
@dataclass(frozen=True)
class Names:
    """What the grid is of. *timepoints* and *hours* go together; the page looks images up by the first."""

    wells: tuple[str, ...]
    fields: tuple[str, ...]
    timepoints: tuple[str, ...]
    hours: Mapping[str, float]
    channels: tuple[GridChannel, ...]


def over_saved(page: AskedTable, params: ImageGrid, over_time: bool) -> ImageGrid:
    """*params* with what it leaves out as the saved page has it, and that noted in ``page.from_saved``. How each channel is
    drawn is laid over the saved one later (:func:`_spec_of`). *over_time*: a movie's, whose timepoints are on no axis."""
    saved, taken = page.saved, page.from_saved
    words = {dim: name for name, dim in _DIM.items()}
    saved_axes = [[words[d] for d in axis.dims()] for axis in (saved.rows, saved.cols)]
    playable = not (over_time and "timepoint" in sum(saved_axes, []))
    asks_axes = bool(params.rows or params.columns or params.plate)
    on_axis = {*params.rows, *params.columns} if asks_axes else set(sum(saved_axes, []))
    if params.plate or not asks_axes and saved.plate:
        on_axis.add("well")
    page.as_saved = playable and params.overlay is None and not any(
        (params.wells, params.channels, params.timepoints_h, params.fovs, asks_axes, params.columns_per_band))

    scope = partial(_scope, page, params, over_time, on_axis)
    given: dict[str, Any] = {}
    if not params.wells:
        given["wells"] = scope("wells", "well", set(page.table.active_wells), dataset_dims.well_options(page))
    if not params.fovs:
        given["fovs"] = scope("fields", "fov", saved.filters["fov"], dataset_dims.fov_options(page))
    if not params.timepoints_h:
        hours = hours_of(page, given.get("wells") or params.wells)
        given["timepoints_h"] = [hours[t] for t in scope("timepoints", "timepoint", saved.filters["timepoint"], list(hours))]
    if not params.channels:
        given["channels"] = _saved_channels(page)
        taken.append("channels")
    full = replace(params, **given)
    if params.overlay is None:
        full = replace(full, overlay=(saved.rows.overlay or saved.cols.overlay) and len(full.channels) > 1)
    if params.crop is None and page.crop is not None:
        taken.append("crop")
    if params.plane is None and params.projection is None and saved.fixed.get("plane", "measured") != "measured":
        taken.append("plane")
    if not asks_axes and playable and (layout := _page_layout(page, saved_axes, full, over_time)):
        taken.append("layout")
        full = replace(full, **layout)
    return full


def _scope(page: AskedTable, params: ImageGrid, over_time: bool, on_axis: set[str], name: str, dim: str, chosen: set,
           held: list[str]) -> list[str]:
    """What the page shows of *dim*: all it has chosen on an axis, and the one it holds off them. *on_axis* names what the
    picture's axes hold; *name* is what the answer calls *dim*."""
    word = {token: asked for asked, token in _DIM.items()}[dim]
    kept = [value for value in held if value in chosen] or held
    if not page.was_saved and word in (*params.rows, *params.columns):
        return held             # a new page has the last time alone, and this one is asked for over time
    if over_time and dim == "timepoint":
        if len(kept) < 2:
            return held         # one timepoint is no movie
    elif word not in on_axis:
        first = kept[:1] if dim == "well" else held[:1]
        kept = [value for value in held if value == page.saved.fixed.get(dim)] or first
    page.from_saved.append(name)
    if not page.was_saved and len(kept) < len(held):
        page.notes.append(f"Of the {len(held)} {name} this shows {_said_of(page, dim, kept[0])}, as a new page does, because none was asked for.")
    return kept


def _saved_channels(page: AskedTable) -> list[GridChannel]:
    """The channels of the saved page that this dataset has. One it does not have is noted."""
    held = {name.casefold() for name in dataset_dims.channel_options(page)}
    specs = page.saved.rows.channels or page.saved.cols.channels
    if gone := [s.channel for s in specs if s.channel.casefold() not in held]:
        page.as_saved = False
        page.notes.append(f"The saved Image Table also shows {', '.join(gone)}, which this dataset does not have.")
    return [GridChannel(s.channel, s.render) for s in specs if s.channel.casefold() in held]


def _said_of(page: AskedTable, dim: str, value: str) -> str:
    return f"field {value}" if dim == "fov" else f"the last, {hours_label(hours_of(page, dataset_dims.well_options(page))[value])}"


def _page_layout(page: AskedTable, axes: list[list[str]], params: ImageGrid, over_time: bool) -> dict | None:
    """The page's rows and columns, or ``None`` where they have no place for something the request has several of."""
    saved, sizes = page.saved, {
        "well": len(params.wells), "field": len(params.fovs), "timepoint": 1 if over_time else len(params.timepoints_h),
        "channel": 1 if params.overlay else len(params.channels)}
    many = {name for name, n in sizes.items() if n > 1}
    if saved.plate:
        # A plate's place holds one image of a well.
        fits = not many - {"well"} and not params.columns_per_band
        return {"plate": "turned" if saved.plate_transposed else "upright"} if fits else None
    if not any(axes) or many - set(sum(axes, [])):
        return None
    band = params.columns_per_band or saved.wrap or None
    down, across = (math.prod(sizes[d] for d in axis) for axis in axes)
    if not page.as_saved and (down > MOST_ROWS or across > MOST_COLUMNS and not band or band and across == 1):
        return None
    return {"rows": axes[0], "columns": axes[1], "columns_per_band": band}


def names_of(ctx: AskedTable, params: ImageGrid) -> Names:
    wells = _each(params.wells, dataset_dims.well_options(ctx), "well")
    fields_held = dataset_dims.fov_options(ctx)
    fields = _each([frame_load.norm_token(f) for f in params.fovs], fields_held, "field")
    hours, tokens = hours_of(ctx, wells), []
    for asked in params.timepoints_h:
        hit = next((t for t, h in hours.items() if tp_close(h, asked)), None)
        if hit is None:
            need(asked, list(hours.values()), "timepoint")
        tokens.append(hit)
    _need_once(tokens, "timepoint")
    tokens = [t for t in hours if t in tokens]
    if not params.channels:
        raise Refused("Name at least one channel.")
    return Names(tuple(wells), tuple(fields), tuple(tokens), hours,
                 tuple(_channel(ctx, c) for c in params.channels))


def _each(asked: list[str], held: list[str], what: str) -> list[str]:
    if not asked:
        raise Refused(f"Name at least one {what}.")
    for name in asked:
        need(name, held, what)
    _need_once(asked, what)
    return [name for name in held if name in asked]


def _need_once(names: list, what: str) -> None:
    if twice := next((n for n in names if names.count(n) > 1), None):
        raise Refused(f"{what.capitalize()} {twice!r} is named twice.")


def hours_of(ctx, wells) -> dict[str, float]:
    """Each timepoint's hours by the token the page has it under, first to last. The table says which token has which hours."""
    tokens = dataset_dims.timepoint_options(ctx)
    out: dict[str, float] = {}
    for well in wells:
        rows = get_rows(ctx, well)
        if rows is not None and {"timepoint", "timepoint_hours"} <= set(rows.columns):
            for token, hours in rows[["timepoint", "timepoint_hours"]].drop_duplicates().itertuples(index=False):
                out.setdefault(frame_load.norm_token(token), float(hours))
    named = {token: out.get(token, frame_load.numeric_token(token)) for token in tokens}
    return {token: hours for token, hours in named.items() if hours is not None}


def _channel(ctx: AskedTable, asked: GridChannel) -> GridChannel:
    """*asked* under the page's name for it, once everything it says has something to act on."""
    names = [c for c in dataset_dims.channel_options(ctx) if not frame_load.is_variant_token(c)]
    name = in_any_case(asked.channel, names) or need(asked.channel, names, "channel")
    if asked.show is None:
        held = _saved_channel(ctx, name, None)
        asked = replace(asked, show=held.render if held is not None else "corrected")
    if asked.show != "corrected" and (is_nanowell_frame(name) or frame_load.is_nuc_seg(name)):
        raise Refused(f"{name} is one saved picture, so it has no {asked.show} form. Leave show out.")
    shapes = asked.show in ("mask", "threshold")
    window = asked.window_low is not None or asked.window_high is not None
    for given, has_no_use, why in (
            (asked.color_each_cell, not shapes, "only a mask or a threshold has cells to color"),
            (asked.outlines, shapes, f"with show {asked.show} the cells are filled shapes"),
            (asked.outlines, is_nanowell_frame(name) or frame_load.is_nuc_seg(name), "this picture has no outlines to add"),
            (window or asked.window_per_cell or asked.colors is not None or asked.log or asked.centre_on_no_change,
             shapes or frame_load.is_nuc_seg(name), "it is drawn without brightness, so it takes no window, colors or log"),
            (asked.window_per_cell, window, "a window and window_per_cell exclude each other"),
            (asked.centre_on_no_change, not fold_change_scale(nanowell_metric_for_token(ctx, name)),
             "only a nanowell fold change has a value for no change"),
            (asked.centre_on_no_change, window or asked.window_per_cell, "it sets the window itself")):
        if given and has_no_use:
            raise Refused(f"{name} cannot be shown so: {why}.")
    if None not in (asked.window_low, asked.window_high) and asked.window_low >= asked.window_high:
        raise Refused(f"The brightness window of {name} must rise, and {asked.window_low:g} to {asked.window_high:g} does not.")
    if asked.colors is not None:
        need(asked.colors, import_module(f"{_PACKAGE}.image_compose").LUT_COLOR_NAMES, "color map")
    return replace(asked, channel=name)


def cutoff_of(page: AskedTable, channel: str) -> dict:
    """What a cell of *channel* has to be above to be drawn with ``threshold``, as the page asks it."""
    column, cutoff = _gate_columns(page, channel)
    said = {"on_above": cutoff, "of": column}
    if column.endswith("_intensity") and own_cutoff(page, channel.lower()) is None:
        said["cutoff_is"] = "All-Well's starting one, because this dataset has none saved for the channel"
    if page.state.cell_gating.use_scatter_thresh:
        said["and_in"] = "the gates chosen for the ON cutoff"
    return said


# ── the layout ───────────────────────────────────────────────────────────────
def lay_out(page: AskedTable, params: ImageGrid, names: Names, *, over_time: bool = False) -> None:
    """Put the grid on *page* by the page's own layout, or refuse one it would show only part of."""
    rows, columns, band = _axes(params, names, over_time)
    channels = [_spec_of(page, c) for c in names.channels]
    held = {dim for axis in (rows, columns) for dim in axis}

    def axis(dims: list[str]):
        root = next((_DIM[d] for d in dims if d != "channel"), None)
        return _Axis(root=root, channels=channels if "channel" in dims else [], overlay=params.overlay and "channel" in dims)
    fixed = {_DIM[d]: str(value) for d, value in (("well", names.wells[0]), ("timepoint", names.timepoints[0]),
                                                  ("field", names.fields[0])) if d not in held and not (params.plate and d == "well")}
    if plane := _plane(page, params):
        fixed["plane"] = plane
    if page.as_saved:
        played = {"timepoint": set(names.timepoints)} if over_time else {}
        spec = replace(page.saved, fixed=page.saved.fixed | {"plane": plane or "measured"}, filters=page.saved.filters | played)
        for channel in channels:
            page.from_saved.append(f"how {channel.axis_token()} is drawn")
    else:
        page.table.active_wells = set(names.wells)
        spec = _Spec(rows=axis(rows), cols=axis(columns), fixed=fixed, wrap=band or 0, plate=params.plate is not None,
                     plate_transposed=params.plate == "turned", filters={"timepoint": set(names.timepoints), "fov": set(names.fields)})
    page.on_plate = params.plate is not None
    _apply_spec(page, spec, render=False)
    _snapshot_plane(page)
    wanted = len(names.wells) * (1 if over_time else len(names.timepoints)) * len(names.fields) * (1 if params.overlay else len(channels))
    drawn = {tuple(cell.values()) for row in page.cells for cell in row if all(cell.values())}
    if len(drawn) != wanted and page.as_saved:
        page.notes.append(f"The Image Table has {wanted} images here and shows {len(drawn)} of them: it has at most 12 columns and 60 rows.")
    elif len(drawn) != wanted:
        raise Refused(f"All-Well's Image Table shows {len(drawn)} of the {wanted} images asked for: it has at most 12 columns, "
                      "and 60 rows, or 12 in bands of one dimension. Ask for fewer, or set columns_per_band."
                      + (f" It says: {page.notify.said[-1]}" if page.notify.said and not drawn else ""))


def _axes(params: ImageGrid, names: Names, over_time: bool) -> tuple[list[str], list[str], int | None]:
    """``(rows, columns, columns per band)``, with what the request left out chosen."""
    many = {d for d, held in (("well", names.wells), ("timepoint", names.timepoints), ("field", names.fields),
                              ("channel", names.channels)) if len(held) > 1 and not (over_time and d == "timepoint")}
    if params.overlay and "channel" not in many:
        raise Refused("overlay blends several channels, and one was named.")
    if params.plate is not None:
        if params.rows or params.columns or params.columns_per_band:
            raise Refused("With plate, the wells stand where they are on the plate. Leave rows, columns and columns_per_band out.")
        _need_one(many - {"well"} - ({"channel"} if params.overlay else set()), names)
        return ["channel"], [], None
    rows, columns = list(params.rows), list(params.columns)
    if not rows and not columns:
        rows, columns, band = _chosen_axes(params, many, over_time)
        return rows, columns, params.columns_per_band or (band(names) if band else None)
    for dims in (rows, columns):
        if len(dims) > 2 or len(dims) == 2 and (dims[1] != "channel" or dims[0] == "channel"):
            raise Refused("Rows and columns each take one of well, timepoint and field, and then channel inside it: "
                          f'for example ["well", "channel"], not {dims}.')
    if both := next((d for d in rows if d in columns), None):
        raise Refused(f"{both} is on both the rows and the columns.")
    if "channel" not in rows + columns:
        # The page keeps how a channel is shown on the axis it stands on, so one channel stands on one too.
        rows = [*rows, "channel"]
    _need_one(many - set(rows) - set(columns), names)
    if params.columns_per_band is not None and params.columns_per_band < 1:
        raise Refused("columns_per_band must be at least 1.")
    return rows, columns, params.columns_per_band


def _chosen_axes(params: ImageGrid, many: set[str], over_time: bool):
    roots = [d for d in ("well", "timepoint", "field") if d in many]
    if len(roots) > 2:
        raise Refused("A grid has two axes, so it cannot vary wells, timepoints and fields at once. Give one of them one value.")
    if len(roots) == 2:
        return [roots[0], "channel"], [roots[1]], None
    several = "channel" in many and not params.overlay
    if roots and several:
        return [roots[0]], ["channel"], None
    # The longest of the three is the one that is on the columns: a movie's timepoints are on neither.
    held = lambda names: (names.wells, names.fields, () if over_time else names.timepoints)      # noqa: E731
    return ["channel"], roots or ["well"], lambda names: _square(max(map(len, held(names))))


def _square(n: int) -> int | None:
    """The columns of a band for *n* images in reading order, near a square; ``None`` for a single line."""
    return None if n <= 4 else min(12, max(4, int(np.ceil(np.sqrt(n)))))


def _need_one(dims: set[str], names: Names) -> None:
    if not dims:
        return
    has = {"well": names.wells, "timepoint": [hours_label(names.hours[t]) for t in names.timepoints], "field": names.fields,
           "channel": [c.channel for c in names.channels]}
    dim = next(d for d in _DIM if d in dims)
    raise Refused(f"There are {len(has[dim])} {_AXIS_NAMES[dim]} ({', '.join(map(str, has[dim][:12]))}) and they are on neither "
                  f"the rows nor the columns. Put {dim} on one, or name one of them.")


def _saved_channel(page: AskedTable, name: str, show: str | None):
    """The saved page's *name*: the one drawn as *show* where it has several, else its first."""
    held = [s for s in page.saved.rows.channels or page.saved.cols.channels if s.channel.casefold() == name.casefold()]
    return next((s for s in held if s.render == show), held[0] if held else None)


def _spec_of(page: AskedTable, asked: GridChannel):
    """How a channel is drawn: as the saved page has it, or as the page adds a new one, with what the request says of it
    set as the page's own controls set it."""
    saved = _saved_channel(page, asked.channel, asked.show)
    spec = replace(saved) if saved is not None else _new_channel(page, asked.channel)
    spec.render = asked.show
    if saved is not None and not page.as_saved:
        page.from_saved.append(f"how {spec.axis_token()} is drawn, but for what was asked of it")
    for name, value in (("boundary", asked.outlines), ("log", asked.log), ("label_colors", asked.color_each_cell),
                        ("colormap", asked.colors), ("auto_per_cell", asked.window_per_cell)):
        if value is not None:
            setattr(spec, name, value)
    asks_window = asked.window_low is not None or asked.window_high is not None
    if asks_window:
        spec.lut_min = spec.lut_min if asked.window_low is None else asked.window_low
        spec.lut_max = spec.lut_max if asked.window_high is None else asked.window_high
        spec.auto_per_cell = spec.centre_on_change = False
    elif asked.window_per_cell is not None or asked.centre_on_no_change:
        spec.lut_min = spec.lut_max = None
    if asked.centre_on_no_change is not None:
        # As the page's own box does: a ratio is then on a log scale, so twice and half are equally far from the middle.
        spec.centre_on_change = asked.centre_on_no_change
        if asked.centre_on_no_change:
            spec.auto_per_cell = False
        if asked.log is None and fold_change_scale(nanowell_metric_for_token(page, asked.channel)) == "ratio":
            spec.log = asked.centre_on_no_change
    from_saved = (spec.lut_min, spec.lut_max) != (asked.window_low, asked.window_high)
    page.window_by[spec.axis_token()] = " and ".join(
        [who for who, did in (("the request", asks_window), ("the saved page", from_saved)) if did])
    return spec


def _plane(page: AskedTable, params: ImageGrid) -> str:
    if params.plane is None and params.projection in (None, "measured"):
        held = page.saved.fixed.get("plane", "measured") if params.projection is None else "measured"
        return held if held != "measured" else opening_plane(page)
    if params.plane is not None and params.projection is not None:
        raise Refused("Ask for one plane or for a projection of the planes, not both.")
    if not dataset_dims.dataset_has_stacks(page):
        raise Refused("This dataset's images are single planes, so there is no plane or projection to choose. Leave both out.")
    if params.projection is not None:
        return _plane_token(params.projection)
    # A plane that the run did not measure has words after its number.
    planes = {int(label.split()[0]): index for label, index in dataset_dims.plane_options(page)}
    return _plane_token("plane", planes[need(params.plane, list(planes), "plane")])


def opening_plane(page: AskedTable) -> str:
    """The plane of a request that names none: ``""`` for the image each field was measured on, which a run measured as a
    whole volume has none of, so there it is the plane that the app opens such a run on."""
    if not is_volume(page):
        return ""
    options = dataset_dims.plane_options(page)
    middle = volume_default_plane(page.state.dataset.pipeline_info["z"])
    return _plane_token("plane", next((i for label, i in options if middle is not None and int(label.split()[0]) == middle + 1), 0))


# ── reading, and how bright ──────────────────────────────────────────────────
def _base(token: str) -> str:
    """The name the page pools a channel's brightness under."""
    return _page_base(token).strip().lower()


@dataclass
class Seen:
    """What reading the images found: each channel's range, by the page's name for it, and what is not there."""

    #: The page's pooled window, of the corrected images alone where a channel has some.
    windows: dict[str, list[float]] = field(default_factory=dict)
    extents: dict[str, list[float]] = field(default_factory=dict)
    #: The range of a channel's images whatever they are, for one that has no corrected image.
    any_image: dict[str, list[float]] = field(default_factory=dict)


def _widen(ends: dict[str, list[float]], name: str, low: float, high: float) -> None:
    held = ends.setdefault(name, [low, high])
    held[0], held[1] = min(held[0], low), max(held[1], high)


def read_images(page: AskedTable, grids: list[list[list[dict]]] | None = None, look=None) -> Seen:
    """Read every image once, a row at a time, or refuse a grid that takes too long. *grids*: the grid at each time of a
    movie. *look* is called with each row while its images are held.

    The page pools a grid's brightness in one call that reads all of it. Here it is asked row by row and the ends are put
    together, which is the same window, so that no image is read twice and the clock is looked at between rows."""
    grids = grids or [page.cells]
    total, done, seen = sum(len(row) for grid in grids for row in grid), 0, Seen()
    _reset(page)
    for g, grid in enumerate(grids):
        for r, row in enumerate(grid):
            alone = [{**cell, "chan": chan} for cell in row for chan in overlaid(page, cell) or [cell["chan"]]]
            _prefetch(page, [alone], page.table.image_cache)
            _pool(page, [alone], page.table.image_cache, page.crop)
            for name, (low, high) in page.table.data_range_by_channel.items():
                _widen(seen.extents, name, low, high)
            if alone != row:        # a blend, whose own windows are what the page finds for it and not its channels'
                _pool(page, [row], page.table.image_cache, page.crop)
            for name, (low, high) in page.table.auto_lut_by_channel.items():
                _widen(seen.windows, name, low, high)
            for cell in alone:
                if _base(cell["chan"]) not in seen.extents and (ends := _ends(page, cell)):
                    _widen(seen.any_image, _base(cell["chan"]), *ends)
            if look is not None:
                look(g, r, row)
            done += len(row)
            page.need_time(f"Reading {total} images takes too long for one request: {done} were read", done == total)
    return seen


def _ends(page: AskedTable, cell: dict) -> tuple[float, float] | None:
    """The lowest and highest value of one image; ``None`` for one that is missing or drawn without brightness."""
    if frame_load.is_nuc_seg(cell["chan"]) or _show_of(page, 0, cell["chan"])[2] or (values := array_of(page, cell)) is None:
        return None
    values = np.asarray(page.crop.apply_to_array(values) if page.crop else values, dtype=np.float32)
    values = values[np.isfinite(values)]
    return (float(values.min()), float(values.max())) if values.size and values.ndim == 1 else None


def set_brightness(page: AskedTable, seen: Seen, *, pooled: bool = True) -> dict[str, dict]:
    """Give the page the windows it has pooled, and say what each channel's is: ``{the page's token: the window}``.

    *pooled* is false for a movie, which the page draws without pooling. Where the page leaves an end to each image, that end is
    ``None`` here: a window with one side, the channels of a blend and a channel with no corrected image."""
    page.table.auto_lut_by_channel = {name: tuple(ends) for name, ends in seen.windows.items()} if pooled else {}
    page.table.data_range_by_channel = {name: tuple(ends) for name, ends in seen.extents.items()}
    out = {}
    for token, spec in page.table.channel_opts.items():
        if spec["render"] in ("mask", "threshold") or frame_load.is_nuc_seg(token):
            continue
        extent = seen.extents.get(_base(token)) or seen.any_image.get(_base(token))
        if extent is None:
            continue
        low, high = _window_of(page, 0, token)
        by = page.window_by.get(token)
        if "the request" in (by or "") and ((extent[1] if high is None else high) <= (extent[0] if low is None else low)):
            raise Refused(f"The brightness window of {token} must rise, and {_end(low)} to {_end(high)} does not. The images' "
                          f"values run from {extent[0]:g} to {extent[1]:g}.")
        own = {(True, True): "each image's own lowest and highest value", (True, False): "each image's own lowest value",
               (False, True): "each image's own highest value"}.get((low is None, high is None))
        whole = "the images shown, with no change in the middle" if spec["centre_on_change"] else "the lowest and highest value of the images shown"
        out[token] = {"low": low, "high": high, "set_by": " and ".join(filter(None, (by, own))) or whole,
                      "images_lowest": extent[0], "images_highest": extent[1], "log": spec["log"], "colors": spec["colormap"]}
    return out


def _end(value: float | None) -> str:
    return "each image's own" if value is None else f"{value:g}"


def overlaid(page: AskedTable, cell: dict) -> list[str]:
    """The channels blended into *cell*, none for a cell of one channel."""
    blend = import_module(f"{_PACKAGE}.state").OVERLAY_CHAN
    return _axis_values(page, "channel", collapse_overlay=False) if cell["chan"] == blend else []


def array_of(page: AskedTable, cell: dict, row: int = 0) -> np.ndarray | None:
    """The values of one image of the grid, or ``None``."""
    if not (cell["well"] and cell["tp"]):
        return None
    return _load_cell(page, page.table.image_cache, cell["well"], cell["chan"], cell["tp"], cell["fov"],
                      use_tophat=_show_of(page, row, cell["chan"])[0])


def why_missing(page: AskedTable, cell: dict, names: Names) -> str:
    """Why *cell* (of one channel) has no picture, or ``""`` for one that has."""
    chan = cell["chan"]
    here = f"{frame_load.base_channel(chan)} of {cell['well']}, field {cell['fov']}, {hours_label(names.hours[cell['tp']])}"
    values = array_of(page, cell)       # first, as the page does: reading a well's image is what finds its label maps
    if _show_of(page, 0, chan)[2]:
        if _mask(page, page.table.image_cache, cell["well"], cell["tp"], cell["fov"], chan) is None:
            return f"The run saved no label map for {here}, so its cells have no shape."
        return ""
    if values is not None:
        return ""
    if is_nanowell_frame(chan):
        return f"There is no {chan} of {cell['well']} at {hours_label(names.hours[cell['tp']])}."
    ref = frame_load.resolve_member_ref(page, page.table.image_cache, cell["well"], frame_load.base_channel(chan).lower(),
                                        cell["fov"], cell["tp"], use_tophat=_show_of(page, 0, chan)[0])[0]
    return f"There is no image of {here}." if ref is None else f"The image of {here} could not be read: {ref.full_path_str}"
