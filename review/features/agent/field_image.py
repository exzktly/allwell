"""``agent.field_image``: one field in one channel, with the outlines of the cells the run measured.

The Segmentation page without the page. The image, the label map, the Z view and which cells count are read by the
functions that page draws with, into a cache of this request's own, so nothing the app shows is moved. The brightness
window is the one the page opens an image on: the image's own lowest and highest value.

**A picture without outlines is never passed off as a field without cells.** Outlines that were asked for and cannot be
drawn are refused, and the refusal says how to ask for the image alone. A plane the run did not measure has none in the
app either: it is answered, with the reason where the counts would be.

**The table and the label map are compared both ways.** A measured cell with no outline and an outline with no measured
cell are counted and named, and the second is drawn in its own color, because a run writes neither.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace

import numpy as np

from agent.protocol import FieldImage, Refused, in_any_case, need
from domain.image_identity import normalize_fov, normalize_tp
from domain.tp_match import tp_close, tp_close_mask
from pipeline.zstack import plane_number
from review.core.frame_render import boundary_mask, lut_to_u8
from review.core.lazy import lazy, lazy_names
from review.data import frame_load, volume_mask
from review.data.data_loading import get_rows, get_timepoints_with_rows
from review.data.dataset_dims import dataset_scale, measured_page, source_planes
from review.data.image_repository import ImageRepository
from review.data.mask_source import edit_notice_line
from review.domain.qc_params import is_nanowell_run
from review.domain.time_rescale import describe as rescale_words
from review.domain.time_rescale import is_active, rescale_for, scaled
from review.domain.z_view import (
    NO_FOCUS_RECORD, STAGE_LOOK_ONLY_TIP, ZRead, ZView, is_look_only, is_measured_plane, measured_read,
    volume_default_plane)
from ui import theme
from util.timepoint import hours_label

from ._field_picture import compose, fitted, png_base64
from .describe import _gates, _notices, _quality_filters

_SEGMENTATION = "review.features.image_browser.review_image"
_decode_frame, _why_undecodable, _zframe = lazy_names(
    f"{_SEGMENTATION}.display_view", "_decode_frame", "_why_undecodable", "ZFrame")
_decode_mask = lazy(f"{_SEGMENTATION}.volume_view", "decode_mask")
_reasons, _frame_rows = lazy_names(f"{_SEGMENTATION}.collect", "review_build_exclusion_reasons", "_frame_rows")

#: Below the first a cell is a dot; above the second the answer is megabytes of what a model shrinks again.
MAX_PX_RANGE = (100, 2000)
#: How many nanowells of a field are named.
MAX_NANOWELLS_LISTED = 150
#: How many cells a list names. The count beside it is of all of them.
MAX_LISTED = 40
NEEDS_INPUT = "The planes of a Z stack are in the dataset's input images, and this field has none here."
NO_PLANES = "This dataset's images are single planes, so there is no plane or projection to choose. Leave both out."
UNMEASURED = "The run did not measure this plane, so no cell has an outline on it."
NANOWELL_POINTS = ("This nanowell run records its cells as points, not outlines: each measured cell is a dot, and each "
                   "nanowell a ring. The picture is one tile of the well.")


@dataclass(frozen=True)
class _Place:
    """The field asked for, in the tokens the files and the table use."""

    well: str
    fov: str
    tp: str
    hours: float
    channel: str

    def __str__(self) -> str:
        return f"well {self.well}, field {self.fov}, {hours_label(self.hours)}"


@dataclass(frozen=True)
class _Look:
    """Which plane, or reduction of planes, of a stack is shown. *view* is ``None`` where images are single planes."""

    view: ZView | None = None
    read: ZRead | None = None
    unmeasured: bool = False
    #: Something other than what the run measured: the app draws its outlines dashed.
    look_only: bool = False
    #: The app's words for it, and the numbers of the planes the file holds.
    words: str = ""
    planes: tuple[int, ...] = ()

    @property
    def plane(self) -> int | None:
        """The acquisition plane shown, for a whole-volume run, whose label map is a stack too."""
        return volume_mask.shown_plane(self.read)


def field_image(ctx, params: FieldImage) -> dict:
    """The picture *params* asks for and what it shows, or :class:`Refused`."""
    if ctx.features.get("Segmentation") is None:
        raise Refused("This build of All-Well cannot show a field: it has no Segmentation page.")
    _check_shape(params)
    images = _Images(ctx)
    place = images.place(params)
    ref, raw, look, notes = _choose(ctx, images, place, params)
    values = _pixels(ctx, ref, look, place)
    window = _window(values, params, notes)
    size, scale = fitted(values.shape, params.max_px)
    drawn = _outlines(ctx, images, place, look, values.shape, scale, notes) if params.outlines else _Outlines()
    picture = compose(lut_to_u8(values, window["low"], window["high"]), size, drawn.layers, dashed=look.look_only,
                      rings=drawn.rings, points=drawn.points)
    pixel_um = dataset_scale(ctx)[0]
    return {"png": png_base64(picture), "drawn": {
        "well": place.well, "fov": place.fov, "timepoint_h": place.hours, "channel": place.channel,
        "corrected_time": _corrected_time(ctx, place.hours),
        "image": {**_source(ref), "stage": "raw" if _same(ref, raw) else "corrected",
                  "size_px": [values.shape[1], values.shape[0]], "pixel_size_um": pixel_um},
        "z": None if look.view is None else {"shown": look.words, "planes_in_the_file": list(look.planes)},
        "window": window,
        "picture": {"size_px": [size[1], size[0]], "picture_px_per_image_px": round(scale, 4),
                    "um_per_picture_px": None if pixel_um is None else round(pixel_um / scale, 5)},
        "outlines": drawn.stated, "nanowells_shown": _nanowells_shown(ctx, place, scale),
        "gates": _gates(ctx), "quality_filters": _quality_filters(ctx),
        "notes": [*notes, *images.shortfalls(), *_notices(ctx.state.dataset)],
    }}


def _check_shape(params: FieldImage) -> None:
    """Refuse a request that no dataset could answer."""
    low, high = MAX_PX_RANGE
    if not low <= params.max_px <= high:
        raise Refused(f"max_px must be from {low} to {high}, not {params.max_px}.")
    if params.plane is not None and params.projection is not None:
        raise Refused("Ask for one plane or for a projection of the planes, not both.")


# ── which files ──────────────────────────────────────────────────────────────
class _Images:
    """The open dataset's image files as this request finds them."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.cache: dict = {}
        self.partial: set = set()

    def of(self, well: str, channel: str, *, corrected: bool = False) -> dict:
        """``(field, timepoint) -> file``. Reading it also finds the well's label maps."""
        return frame_load.load_well_channel(self.ctx, self.cache, well, channel, use_tophat=corrected,
                                            partial_scans=self.partial) or {}

    def find(self, place: _Place, *, corrected: bool):
        return frame_load.resolve_member_ref(self.ctx, self.cache, place.well, place.channel, place.fov, place.tp,
                                             use_tophat=corrected, partial_scans=self.partial)[0]

    def label_map(self, place: _Place):
        return frame_load.mask_ref(self.cache, place.well, place.tp, place.fov)

    def shortfalls(self) -> list[str]:
        return [f"The list of image files of {well} is incomplete: {reason}."
                for (well, _channel, _kind), reason in sorted(self.partial)]

    def searched(self) -> str:
        dataset = self.ctx.state.dataset
        folders = [str(f) for f in (dataset.in_dir, dataset.data_dir) if f]
        return " ".join([f"Searched {' and '.join(folders)}.", *self.shortfalls()])

    def place(self, params: FieldImage) -> _Place:
        """The request in the dataset's own names. A field or timepoint in which no cell was found has no row in the table
        and may be the one somebody wants to look at, so what has an image counts as well."""
        dataset = self.ctx.state.dataset
        need(params.well, sorted(dataset.well_paths), "well")
        params = replace(params, channel=self._channel(params.channel))
        held = {(frame_load.norm_token(f), frame_load.norm_token(t))
                for corrected in (True, False) for f, t in self.of(params.well, params.channel, corrected=corrected)}
        fields = sorted({*dataset.summaries[params.well].fovs, *(f for f, _t in held)}, key=_by_number)
        fov = frame_load.norm_token(params.fov)
        need(fov if fov in fields else params.fov, fields, f"field of {params.well}")
        hours, token = self._timepoint(params, {t for _f, t in held})
        return _Place(params.well, fov, token, hours, params.channel)

    def _channel(self, name: str) -> str:
        """The channel as the dataset's files are looked up by it. Any letter case is taken: the app writes GFP for gfp."""
        channel, info = self.ctx.state.channel, self.ctx.state.dataset.pipeline_info
        names = list(dict.fromkeys(c for c in (*channel.fluor_channels, *channel.smfish_channels,
                                               frame_load.phase_channel(info)) if c))
        if (hit := in_any_case(name, names)) is not None:
            return hit
        if in_any_case(name, [*(r.key() for r in channel.ratio_metrics), *channel.shape_features]):
            raise Refused(f"{name!r} is calculated from the measurements and has no image of its own. "
                          f"Available: {', '.join(names)}.", names)
        return need(name, names, "channel")

    def _timepoint(self, params: FieldImage, imaged: set[str]) -> tuple[float, str]:
        """``(hours, the token the files and rows carry)``. The table says which token has which hours."""
        rows, known = get_rows(self.ctx, params.well), get_timepoints_with_rows(self.ctx)
        tokens: dict[str, float] = {}
        if rows is not None and {"timepoint", "timepoint_hours"} <= set(rows.columns):
            for hours in known:
                here = rows.loc[tp_close_mask(rows["timepoint_hours"], hours), "timepoint"]
                tokens.update({frame_load.norm_token(t): hours for t in here.unique()})
        for token in imaged - set(tokens):
            hours = frame_load.numeric_token(token)
            if hours is not None and not any(tp_close(hours, h) for h in tokens.values()):
                tokens[token] = hours
        hit = next(((h, t) for t, h in tokens.items() if tp_close(h, params.timepoint_h)), None)
        if hit is None:
            need(params.timepoint_h, sorted(tokens.values()), f"timepoint of {params.well}")
        return hit


def _by_number(token: str):
    number = frame_load.numeric_token(token)
    return (number is None, number or 0.0, token)


def _same(ref, other) -> bool:
    return other is not None and ref.full_path_str == other.full_path_str


def _source(ref) -> dict:
    return {"file": str(ref.zip_path or ref.disk_path), "member": ref.zip_member}


# ── which image, and which of its planes ─────────────────────────────────────
def _choose(ctx, images: _Images, place: _Place, params: FieldImage) -> tuple:
    """``(file, its raw file, look, notes)``."""
    raw = images.find(place, corrected=False)
    ref = images.find(place, corrected=params.stage == "corrected")
    if ref is None:
        _refuse_missing(images, place)
    look, notes = _look(ctx, place, params, ref, raw), []
    phase = place.channel == frame_load.phase_channel(ctx.state.dataset.pipeline_info)
    if look.view is not None and (look.unmeasured or look.look_only and not volume_mask.is_volume(ctx)):
        if params.stage == "corrected" and not phase:
            notes.append(f"This is the raw image. {STAGE_LOOK_ONLY_TIP}")
        ref = raw
    elif params.stage == "corrected" and _same(ref, raw) and not phase:
        notes.append("This is the raw image: the run saved no corrected one for this field.")
    return ref, raw, look, notes


def _refuse_missing(images: _Images, place: _Place) -> None:
    held = sorted({(frame_load.norm_token(f), frame_load.norm_token(t)) for corrected in (True, False)
                   for f, t in images.of(place.well, place.channel, corrected=corrected)})
    has = [f"field {f} at timepoint {t}" for f, t in held]
    told = f"{place.channel} images of {place.well}: {', '.join(has[:MAX_LISTED])}" if has else \
        f"There is no {place.channel} image of {place.well} at all"
    raise Refused(f"There is no {place.channel} image of {place}. {told}. {images.searched()}", has)


def _look(ctx, place: _Place, params: FieldImage, ref, raw) -> _Look:
    asked = params.plane is not None or params.projection is not None
    if not frame_load.dataset_has_z(ctx):
        if asked:
            raise Refused(NO_PLANES)
        return _Look()
    volume = volume_mask.is_volume(ctx)
    if raw is None and (asked or volume):
        raise Refused(NEEDS_INPUT)
    block = (ctx.state.dataset.pipeline_info or {}).get("z") or {}
    depth = ImageRepository.page_count(raw) if raw is not None else 0
    try:
        frame = frame_load.resolve_frame(ctx, well=place.well, fov=place.fov, tp=place.tp, chan_lower=place.channel,
                                         depth=depth)
        view = _view(params, frame, block, volume)
        read = frame_load.read_for_field(ctx, view, place.well, place.channel, place.tp, place.fov)
    except (ValueError, NotImplementedError) as exc:
        raise Refused(f"How this run handled its Z stacks is not recorded in a way All-Well can read: {exc}") from exc
    if read is False:
        if ImageRepository.page_count(ref) > 1:
            raise Refused(f"{NO_FOCUS_RECORD} Name a plane to see it: this file has {depth}.")
        read = None
    if volume and view.kind == "plane":
        # By its number in the acquisition: the raw, corrected and label stacks hold different pages of the same planes.
        read = measured_read(ZRead("plane", frame_load.acquisition_plane(view.plane_index, frame.numbers)),
                             source_planes(ctx)[0])
    unmeasured = view.kind == "plane" and not is_measured_plane(
        view.plane_index, block, field_record=frame.record, well=place.well, numbers=frame.numbers)
    return _Look(view, read, unmeasured, is_look_only(view, volume=volume), frame_load.field_chip(
        ctx, view, well=place.well, fov=place.fov, tp=place.tp, channel=place.channel, depth=depth, frame=frame), _numbers(frame))


def _numbers(frame) -> tuple[int, ...]:
    """The acquisition's number of each plane of the field's file, from 1; a converted file can hold only some of them."""
    return tuple(frame.numbers or range(1, frame.depth + 1))


def _view(params: FieldImage, frame, block: dict, volume: bool) -> ZView:
    if params.projection is not None:
        return ZView(params.projection)
    numbers = _numbers(frame)
    number = params.plane
    if number is None:
        if not volume:
            return ZView.MEASURED
        # A whole volume has no one measured image; the app opens it on the middle measured plane.
        middle = volume_default_plane(block)
        number = plane_number(middle) if middle is not None and plane_number(middle) in numbers else numbers[0]
    need(number, numbers, "plane")
    return ZView("plane", measured_page(number - 1, frame.depth, numbers))


def _pixels(ctx, ref, look: _Look, place: _Place) -> np.ndarray:
    values, why = _decode_frame(ctx, ref, look.read)
    if values is None:
        raise Refused(f"The {place.channel} image of {place} could not be read: {why}. File: {ref.full_path_str}")
    values = np.asarray(values, dtype=np.float32)
    if values.ndim != 2 or not np.isfinite(values).any():
        raise Refused(f"The {place.channel} image of {place} holds no picture. File: {ref.full_path_str}")
    return values


# ── how bright ───────────────────────────────────────────────────────────────
def _window(values: np.ndarray, params: FieldImage, notes: list[str]) -> dict:
    """The window drawn, with what the image holds, so that another can be chosen without guessing."""
    finite = values[np.isfinite(values)]
    lowest, highest = float(finite.min()), float(finite.max())
    low = lowest if params.window_low is None else float(params.window_low)
    high = highest if params.window_high is None else float(params.window_high)
    set_by_hand = params.window_low is not None or params.window_high is not None
    if high <= low:
        if set_by_hand:
            raise Refused(f"The brightness window must rise, and {low:g} to {high:g} does not. This image's values run from "
                          f"{lowest:g} to {highest:g}.")
        high = low + 1.0
        notes.append(f"Every pixel of this image is {lowest:g}, so the picture is black.")
    middle, bright = (float(v) for v in np.percentile(finite, [50, 99.5]))
    if params.window_high is None and highest > lowest and bright - low < 0.5 * (high - low):
        notes.append(f"A few very bright pixels set this window, so most of the picture is dark: 99.5% of pixels are below "
                     f"{bright:.6g}. Ask again with window_high near that to see the rest.")
    return {"low": low, "high": high,
            "chosen_by": "the request" if set_by_hand else "the image's own lowest and highest value",
            "image_lowest": lowest, "image_median": middle, "image_99.5_percentile": bright, "image_highest": highest}


# ── which cells ──────────────────────────────────────────────────────────────
@dataclass
class _Outlines:
    """What is drawn over the image, and the answer's account of it (``None``: outlines were not asked for)."""

    layers: tuple = ()
    rings: tuple = ()
    points: tuple = ()
    stated: dict | None = None


def _rgb(ink) -> tuple[int, int, int]:
    return tuple(ink) if not isinstance(ink, str) else tuple(bytes.fromhex(ink.lstrip("#")))


def _hex(ink) -> str:
    return "#" + bytes(_rgb(ink)).hex()


class _Cells:
    """The table's cells of the field, and which of them the dataset's own choices keep."""

    def __init__(self, ctx, place: _Place) -> None:
        field, time = normalize_fov(place.fov), normalize_tp(place.tp)
        _rows, keys = _frame_rows(ctx, place.well, field, time, ())
        ids = {int(float(key[2])) for key in keys} if keys is not None else set()
        self.reasons = _reasons(ctx, np.array(sorted(ids), dtype=np.int64), place.well, field, time)
        self.inks = {"included": ctx.state.review_image.boundary_color, "excluded": theme.Colors.exclusion_population,
                     "not in the table": theme.Colors.focused_cell}

    def kind(self, cell: int) -> str:
        why = self.reasons.get(cell)
        return "not in the table" if why is None else "excluded" if why else "included"

    def split(self, ids) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {name: [] for name in self.inks}
        for cell in ids:
            out[self.kind(cell)].append(cell)
        return out

    def stated(self, drawn: set[int], anywhere: set[int]) -> dict:
        """*drawn* are the cells in the picture; *anywhere* those the label map holds on any plane."""
        split, out = self.split(drawn), [c for c, why in self.reasons.items() if why]
        return {
            "drawn": {"cells": len(drawn), **{k.replace(" ", "_"): len(v) for k, v in split.items()}},
            "colors": {k.replace(" ", "_"): _hex(v) for k, v in self.inks.items()},
            "table": {"cells": len(self.reasons), "included": len(self.reasons) - len(out), "excluded": len(out),
                      "excluded_by": dict(Counter(why for c in out for why in self.reasons[c]))},
            "measured_but_not_in_the_label_map": _named(set(self.reasons) - anywhere),
            "in_the_label_map_but_not_measured": _named(anywhere - set(self.reasons)),
        }

    def excluded(self, at: dict[int, tuple[float, float]]) -> list[dict]:
        """The excluded cells of the picture, each with where it is in it and every rule that left it out."""
        return [{"cell": c, "x": round(x), "y": round(y), "excluded_by": list(self.reasons[c])}
                for c, (x, y) in sorted(at.items()) if self.reasons.get(c)][:MAX_LISTED]


def _named(cells: set[int]) -> dict:
    return {"cells": len(cells), "ids": sorted(cells)[:MAX_LISTED]}


def _outlines(ctx, images: _Images, place: _Place, look: _Look, shape: tuple, scale: float, notes: list[str]) -> _Outlines:
    cells = _Cells(ctx, place)
    edits = edit_notice_line(ctx, [place.well])
    if edits:
        notes.append(edits)
    ref = images.label_map(place)
    if ref is None and is_nanowell_run(ctx.state.dataset.pipeline_info):
        return _nanowell_points(ctx, place, look, scale, cells, notes)
    if ref is None:
        raise Refused(f"There is no label map of {place}, so its cells cannot be outlined ({len(cells.reasons)} are in the "
                      f"table). {images.searched()} Ask with outlines=false to see the image alone.")
    if look.unmeasured:
        notes.append(UNMEASURED)
        # The label map belongs to other planes and is not read, so what it holds is not known here.
        return _Outlines(stated={**cells.stated(set(), set()), "label_map": _source(ref), "excluded_cells": [],
                                 "measured_but_not_in_the_label_map": None, "in_the_label_map_but_not_measured": None})
    footprints = volume_mask.is_volume(ctx) and look.look_only
    labels = _labels(ctx, ref, look, place, shape)
    anywhere = _on_any_plane(ctx, ref, place, labels)
    here = anywhere if footprints else _ids(labels)
    layers = [(_outline(ctx, ref, place, labels, anywhere, ids, footprints), _rgb(cells.inks[kind]))
              for kind, ids in cells.split(here).items() if ids]
    stated = {**cells.stated(here, anywhere), "label_map": _source(ref),
              "excluded_cells": cells.excluded(_centers(labels, scale))}
    if look.look_only:
        stated["dashed_because"] = "This is not the image as measured: the outlines are those of the measured one."
        if footprints:
            stated["dashed_because"] = "This is a projection: each outline is a cell's whole extent through the planes."
    if anywhere - here:
        stated["on_other_planes_only"] = len(anywhere - here)
    return _Outlines(layers=tuple(layers), stated=stated)


def _labels(ctx, ref, look: _Look, place: _Place, shape: tuple) -> np.ndarray:
    """The label map as the page draws it, the saved corrections applied."""
    where = (place.well, place.fov, place.tp)
    frame = _zframe(look.read, 0, None, None, False, look.view is not None)
    found, footprint, why = _decode_mask(ctx, ref, frame, np.empty(shape), no_mask=False, decode=_decode_frame,
                                         why_undecodable=_why_undecodable, field=where)
    if found is None:
        raise Refused(f"The label map of {place} could not be read, so its cells cannot be outlined: {why}. File: "
                      f"{ref.full_path_str}. Ask with outlines=false to see the image alone.")
    labels = np.rint(np.asarray(found)).astype(np.int32)
    if footprint is None:
        labels = np.asarray(volume_mask.edit_mask(ctx, ref, *where, labels,
                                                  look.plane if volume_mask.is_volume(ctx) else None))
    if labels.shape != tuple(shape):
        raise Refused(f"The label map of {place} is {labels.shape[1]} x {labels.shape[0]} pixels and its image "
                      f"{shape[1]} x {shape[0]}, so the outlines would be in the wrong place. File: {ref.full_path_str}. "
                      "Ask with outlines=false to see the image alone.")
    return labels


def _ids(labels: np.ndarray) -> set[int]:
    return {int(i) for i in np.unique(labels) if i > 0}


def _on_any_plane(ctx, ref, place: _Place, labels: np.ndarray) -> set[int]:
    if not volume_mask.is_volume(ctx):
        return _ids(labels)
    return _ids(volume_mask.label_stack(ctx, ref, place.well, place.fov, place.tp)[0])


def _outline(ctx, ref, place: _Place, labels: np.ndarray, anywhere: set[int], ids: list[int], footprints: bool) -> np.ndarray:
    """The outline pixels of the cells *ids*. Under a projection a cell can lie wholly beneath another, so each kind is
    projected on its own."""
    if footprints:
        return volume_mask.projection(ctx, ref, place.well, place.fov, place.tp, drop=sorted(anywhere - set(ids)))[1]
    return boundary_mask(labels, labels.shape) & np.isin(labels, ids)


def _centers(labels: np.ndarray, scale: float) -> dict[int, tuple[float, float]]:
    """Each cell's middle, in picture pixels."""
    rows, cols = np.nonzero(labels > 0)
    ids = labels[rows, cols]
    count = np.bincount(ids)
    x, y = np.bincount(ids, weights=cols), np.bincount(ids, weights=rows)
    return {int(i): ((x[i] / count[i] + 0.5) * scale, (y[i] / count[i] + 0.5) * scale) for i in np.flatnonzero(count)}


def _nanowell_points(ctx, place: _Place, look: _Look, scale: float, cells: _Cells, notes: list[str]) -> _Outlines:
    """A nanowell run writes no label map; it says where each cell and nanowell is, and Segmentation draws those."""
    overlay = ctx.features.query("segmentation.nanowell_overlay", ctx, place.well, place.fov, place.tp, default=None)
    if overlay is None or overlay.note or overlay.cell_ids is None:
        why = overlay.note if overlay is not None and overlay.note else \
            "Where they are could not be read from the nanowell tables."
        raise Refused(f"The cells of {place} cannot be drawn. This nanowell run records them as points. {why} "
                      "Ask with outlines=false to see the image alone.")
    notes.append(NANOWELL_POINTS)
    at = {int(cell): ((x + 0.5) * scale, (y + 0.5) * scale)
          for cell, (x, y) in zip(overlay.cell_ids, overlay.points, strict=True)}
    order = [c for ids in cells.split(at).values() for c in ids]
    stated = cells.stated(set(at), set(at))
    placed = stated.pop("measured_but_not_in_the_label_map")
    del stated["in_the_label_map_but_not_measured"]
    ring = theme.Colors.accent
    return _Outlines(
        # Drawn by picture pixel indices, which are half a pixel less than a place measured from the picture's corner.
        rings=tuple(((x + 0.5) * scale - 0.5, (y + 0.5) * scale - 0.5, r * scale, _rgb(ring))
                    for x, y, r, _state in overlay.rims),
        points=tuple((at[c][0] - 0.5, at[c][1] - 0.5, _rgb(cells.inks[cells.kind(c)])) for c in order),
        stated={**stated, "colors": {**stated["colors"], "nanowell": _hex(ring)}, "nanowells": len(overlay.rims),
                "measured_without_a_position": placed, "excluded_cells": cells.excluded(at)})


def _nanowells_shown(ctx, place: _Place, scale: float) -> dict | None:
    """The addresses of the nanowells measured on the field, each with where its middle is in the picture; ``None`` for a
    dataset without nanowells."""
    if not is_nanowell_run(ctx.state.dataset.pipeline_info):
        return None
    overlay = ctx.features.query("segmentation.nanowell_overlay", ctx, place.well, place.fov, place.tp, default=None)
    if overlay is None or overlay.note:
        return {"nanowells": None, "is": overlay.note if overlay is not None else "The nanowell tables could not be read."}
    named = [(address, rim) for address, rim in zip(overlay.addresses, overlay.rims, strict=True) if address is not None]
    listed = [{"q": q, "r": r, "x": round((x + 0.5) * scale), "y": round((y + 0.5) * scale)}
              for (q, r), (x, y, _radius, _state) in named[:MAX_NANOWELLS_LISTED]]
    return {"is": f"Each nanowell of {place.well} measured on this field, by the q and r nanowell_image takes, and where its "
                  "middle is in the picture, in pixels. One that lies mostly on a neighboring field is listed there.",
            "nanowells": len(overlay.rims), "without_an_address": len(overlay.rims) - len(named), "listed": listed,
            "not_listed": len(named) - len(listed)}


# ── the time ─────────────────────────────────────────────────────────────────
def _corrected_time(ctx, hours: float) -> dict | None:
    """The time the app's figures print for this timepoint, where the dataset corrects it. A request names the file's own."""
    rescale = rescale_for(ctx.state.plot)
    if not is_active(rescale):
        return None
    return {"hours": scaled(hours, rescale), "is": rescale_words(rescale)}
