"""``agent.image_grid``: many images as one picture, the Image Table's saved figure.

The layout, the brightness and the drawing are the page's own (``_image_page``), so the picture is the one *Save figure*
writes, fitted to a size that a client takes. What the request leaves out is as the page was saved in the dataset. The answer says of each row and column what it shows, and names every cell
without an image and every one that shows less than was asked for: the page says those things in its status bar.
"""

from __future__ import annotations

import base64
import io
import math
from typing import Any

from PIL import Image

from agent.protocol import ImageGrid, Refused
from review.core.lazy import lazy, lazy_names
from review.data.mask_source import edit_notice_line
from review.domain.selections_model import well_display_label
from review.domain.time_rescale import describe as rescale_words
from review.domain.time_rescale import is_active, rescale_for, scaled
from review.domain.z_view import STAGE_LOOK_ONLY_TIP
from review.data import volume_mask

from widgets.rc_lock import rc_overrides

from . import _image_page as ip
from .describe import _gates, _notices, _quality_filters
from .field_image import MAX_LISTED, MAX_PX_RANGE

_COMPOSE = f"{ip._PACKAGE}.image_compose"
_build_figure = lazy(f"{ip._PACKAGE}.export", "_build_export_figure")
_is_raw, _bar_refused, _partial, _nanowell_notes, _bar_plan, _pinned = lazy_names(
    _COMPOSE, "is_raw_fallback", "scale_bar_refusal_clause", "partial_scan_clause", "nanowell_frame_clause", "resolve_chrome_plan",
    "pinned_z_view")
_z_words = lazy(_COMPOSE, "cell_z_token")
#: How tall a letter is at least, in pixels of the picture, to be read.
LEGIBLE_PX = 9.0
RAW_PLANES = f"These are the raw images. {STAGE_LOOK_ONLY_TIP}"
RAW_VOLUME = ("These are the raw images: the Image Table shows no corrected image of a run measured as a whole volume. field_image "
              "shows the corrected image of one field's plane.")


def image_grid(ctx, params: ImageGrid) -> dict:
    """The picture *params* asks for and what it shows, or :class:`Refused`."""
    page, names, force = open_page(ctx, params)
    force.put(params.settings)
    missing = Missing(page, names)
    windows = ip.set_brightness(page, ip.read_images(page, look=missing.look))
    if len(missing.no_image) == sum(all(c.values()) for row in page.cells for c in row):
        raise Refused(f"None of these cells has an image. {missing.no_image[0]['why']}")
    began = page.took_s
    png, size, figure = _picture(page, params.max_px)
    scale, bar = _scale(page, figure), scale_bar(page)
    _find_idle(page, params, force, png, page.took_s - began)
    return {"png": base64.b64encode(png).decode("ascii"), "drawn": {
        **what_is_shown(page, names),
        "windows": windows,
        "picture": {"size_px": list(size), **scale},
        "from_the_saved_page": from_saved(page),
        "scale_bar": bar,
        **missing.listed(),
        "gates": _gates(ctx), "quality_filters": _quality_filters(ctx),
        "settings_in_force": force.said(),
        "notes": [*notes_of(page), *_small_labels(page, figure), *_notices(ctx.state.dataset)],
    }}


def open_page(ctx, params: ImageGrid, *, over_time: bool = False) -> tuple[ip.AskedTable, ip.Names, ip.InForce]:
    """The page with the grid laid out on it, no image read yet. *over_time*: a movie's, whose timepoints are its frames."""
    if ctx.features.get("Image Table") is None:
        raise Refused("This build of All-Well has no Image Table, so it cannot lay images out.")
    low, high = MAX_PX_RANGE
    if not low <= params.max_px <= high:
        raise Refused(f"max_px must be from {low} to {high}, not {params.max_px}.")
    page = ip.AskedTable(ctx)
    force = ip.InForce.of(page, movie=over_time)
    page.put_saved()
    if params.crop is not None:
        if params.crop and (len(params.crop) != 4 or not (0 <= params.crop[0] < params.crop[2] and 0 <= params.crop[1] < params.crop[3])):
            raise Refused(f"crop is [left, top, right, bottom] in image pixels, each side after the one before it, not {params.crop}.")
        left, top, right, bottom = params.crop or [None] * 4
        page.set_crop((top, left, bottom, right) if params.crop else None)
    params = ip.over_saved(page, params, over_time)
    names = ip.names_of(page, params)
    ip.lay_out(page, params, names, over_time=over_time)
    return page, names, force


def from_saved(page: ip.AskedTable) -> list[str] | None:
    """What the picture has as the page was saved in the dataset, ``None`` when it was not saved."""
    return None if not page.was_saved else list(dict.fromkeys(page.from_saved))


# ── the picture ──────────────────────────────────────────────────────────────
def _small_labels(page: ip.AskedTable, fig) -> list[str]:
    """That the names beside the images are too small to read in this picture, which is the page's figure made smaller."""
    if page.table.label_font_pt * fig.dpi / 96 >= LEGIBLE_PX:
        return []
    return [f"The names beside the images are too small to read at this size. label_font_pt {math.ceil(LEGIBLE_PX * 96 / fig.dpi)} makes "
            "them readable, and rows and columns here say what each image is."]


def _picture(page: ip.AskedTable, max_px: int) -> tuple[bytes, tuple[int, int], Any]:
    """The page's saved figure as a PNG of at most *max_px* a side."""
    across, down = max(map(len, page.cells)), len(page.cells)
    fig, kwargs = _build_figure(page, cell_max_px=max(100, math.ceil(1.2 * max_px / max(across, down))),
                                progress=lambda done, total: page.need_time(
                                    f"Drawing {total} images takes too long for one request: {done} were drawn", done == total))
    kwargs.pop("_dpi")
    dpi = max_px / max(float(side) for side in fig.get_size_inches())
    for _again in range(4):
        held = io.BytesIO()
        with rc_overrides():
            fig.savefig(held, format="png", dpi=dpi, **kwargs)
        size = Image.open(io.BytesIO(held.getvalue())).size
        # The margin, a color key and a long label are outside the figure's own size.
        if max_px - 8 <= max(size) <= max_px:
            break
        dpi *= (max_px - 2) / max(size)
    fig.set_dpi(dpi)
    return held.getvalue(), size, fig


def _find_idle(page: ip.AskedTable, params: ImageGrid, force: ip.InForce, png: bytes, took_s: float) -> None:
    """Note each setting without which the picture is the same. One that there is no time for is noted as not checked."""
    for name in params.settings:
        setting = force.settings.offered()[name]
        if (held := setting.held()) == (before := setting.read_given(force.before[name])):
            continue
        if page.took_s + 1.5 * took_s > ip.LONGEST_S / 2:
            force.unchecked.append(name)
            continue
        setting.write(before)
        if _picture(page, params.max_px)[0] == png:
            force.idle.append(name)
        setting.write(held)


def _scale(page: ip.AskedTable, fig) -> dict:
    """How large an image pixel is in the picture, measured on the first image of the figure."""
    ax = next(ax for ax in fig.axes if ax.images)
    height, width = next(shape for row in page.cells for cell in row if (shape := _shape_of(page, cell)) is not None)
    ax.apply_aspect()
    across = ax.get_position().width * fig.get_size_inches()[0] * fig.dpi / width
    um = page.um
    return {"image_px": [width, height], "picture_px_per_image_px": round(across, 4), "um_per_image_px": um,
            "um_per_picture_px": None if um is None else round(um / across, 5)}


def _shape_of(page: ip.AskedTable, cell: dict) -> tuple[int, int] | None:
    for chan in ip.overlaid(page, cell) or [cell["chan"]]:
        values = ip.array_of(page, {**cell, "chan": chan}) if all(cell.values()) else None
        if values is not None:
            return (page.crop.apply_to_array(values) if page.crop else values).shape[:2]
    return None


# ── what the answer says ─────────────────────────────────────────────────────
def what_is_shown(page: ip.AskedTable, names: ip.Names) -> dict:
    """What each row and each column holds. A cell is its row, its column and what is the same everywhere; where that does
    not name it (a plate, bands of columns) every cell is written out instead."""
    cells = [[_words(page, names, cell) for cell in row] for row in page.cells]
    held = [w for row in cells for w in row if w]
    same = {k: v for k, v in held[0].items() if all(w[k] == v for w in held)}
    rows = [_shared(row, same) for row in cells]
    columns = [_shared([row[c] for row in cells], same) for c in range(len(cells[0]))]
    out = {"in_every_cell": same, "size": {"rows": len(rows), "columns": len(columns)}}
    # On a plate a well is where its row and its column cross, which neither says alone.
    if not page.on_plate and all({**same, **rows[r], **columns[c]} == w for r, row in enumerate(cells) for c, w in enumerate(row) if w):
        out |= {"rows": rows, "columns": columns}
    else:
        out["cells"] = [[{k: v for k, v in w.items() if k not in same} if w else None for w in row] for row in cells]
    wells = {}
    for well in names.wells:
        groups = [s.get("name") or "" for s in page.state.selection.selections if well in (s.get("wells") or [])]
        wells[well] = {"label": well_display_label(page, well), "groups": groups}
    return {**out, "wells": wells, "channels": _channels(page), "corrected_times": _corrected(page, names), "z": _z(page)}


def _words(page: ip.AskedTable, names: ip.Names, cell: dict) -> dict | None:
    if not all(cell.values()):
        return None
    return {"well": cell["well"], "timepoint_h": names.hours[cell["tp"]], "field": cell["fov"],
            "channel": "+".join(ip.overlaid(page, cell)) or cell["chan"]}


def _shared(line: list[dict | None], same: dict) -> dict:
    held = [w for w in line if w]
    return {k: v for k, v in held[0].items() if k not in same and all(w[k] == v for w in held)} if held else {}


def _channels(page: ip.AskedTable) -> dict:
    return {token: {"show": spec["render"], "outlines": spec["boundary"],
                    **({"on_above": ip.own_cutoff(page, spec["channel"].lower())} if spec["render"] == "threshold" else {})}
            for token, spec in page.table.channel_opts.items()}


def _corrected(page: ip.AskedTable, names: ip.Names) -> dict | None:
    rescale = rescale_for(page.state.plot)
    if not is_active(rescale):
        return None
    return {"hours": {f"{names.hours[t]:g}": scaled(names.hours[t], rescale) for t in names.timepoints}, "is": rescale_words(rescale)}


def _z(page: ip.AskedTable) -> str | None:
    from review.data.dataset_dims import dataset_has_stacks

    if not dataset_has_stacks(page):
        return None
    cell = next(c for row in page.cells for c in row if all(c.values()))
    return _z_words(page, {**cell, "chan": (ip.overlaid(page, cell) or [cell["chan"]])[0]}) or None


class Missing:
    """What the images of a grid came short of: no picture at all, or one without a channel, its outlines or the correction."""

    def __init__(self, page: ip.AskedTable, names: ip.Names) -> None:
        self._page, self._names = page, names
        self.no_image: list[dict] = []
        self.shows_less: list[dict] = []

    def look(self, _grid: int, r: int, row: list[dict]) -> None:
        page, names = self._page, self._names
        for c, cell in enumerate(row):
            if not all(cell.values()):
                continue
            at = {"row": r + 1, "column": c + 1, **(_words(page, names, cell) or {})}
            parts = [{**cell, "chan": chan} for chan in ip.overlaid(page, cell) or [cell["chan"]]]
            why = [w for part in parts if (w := ip.why_missing(page, part, names))]
            if len(why) == len(parts):
                self.no_image.append({**at, "why": " ".join(dict.fromkeys(why))})
                continue
            why += [w for part in parts if (w := _lacks(page, part))]
            if why:
                self.shows_less.append({**at, "why": " ".join(why)})

    def listed(self) -> dict:
        """The two lists with an end to them, and beside each how many there are."""
        return {f"cells_{name}": {"count": len(rows), "listed": rows[:MAX_LISTED]} for name, rows in
                (("without_an_image", self.no_image), ("showing_less", self.shows_less))}


def _lacks(page: ip.AskedTable, cell: dict) -> str:
    """What the image of *cell* is drawn without, or ``""``."""
    chan, said = cell["chan"], []
    if _is_raw(page, cell):
        said.append(f"{chan} is the raw image, because the run saved no corrected one: the background is still in it.")
    if ip._show_of(page, 0, chan)[1] and ip._mask(page, page.table.image_cache, cell["well"], cell["tp"], cell["fov"], chan) is None:
        said.append(f"{chan} has no outlines, because the run saved no label map for this field"
                    f"{' or did not measure this plane' if volume_mask.is_volume(page) else ''}.")
    return " ".join(said)


def scale_bar(page: ip.AskedTable) -> dict:
    table = page.table
    px, on, _labels = _bar_plan(page, page.cells)
    drawn = len(on) - len(table.scale_bar_refusals) if px else 0
    return {"um": table.scale_bar_um if drawn > 0 else None, "cells_with_one": max(drawn, 0),
            "why_not": table.scale_bar_plan_note or _bar_refused(page).strip() or None}


def notes_of(page: ip.AskedTable) -> list[str]:
    said = [*page.notes, _partial(page).strip()]
    if page.on_plate and any(not all(c.values()) for row in page.cells for c in row):
        said.append("A place on the plate that reads (no image) and is null here is a well that was not asked for.")
    if _pinned(page).kind != "measured" and any(spec["render"] == "corrected" for spec in page.table.channel_opts.values()):
        said.append(RAW_VOLUME if volume_mask.is_volume(page) else RAW_PLANES)
    if page.crop is not None and page.crop._crop_missed:
        said.append("The crop lies outside at least one image, which is shown whole.")
    wells = sorted({c["well"] for row in page.cells for c in row if c["well"]})
    outlined = any(spec["boundary"] or spec["render"] in ("mask", "threshold") for spec in page.table.channel_opts.values())
    if outlined:
        said.append(edit_notice_line(page, wells))
    return [s for s in dict.fromkeys(said) if s]
