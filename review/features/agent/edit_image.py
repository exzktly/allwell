"""``agent.edit_image`` and ``agent.save_image``: crop, brighten, mark and lay side by side any images, to see or to keep.

They are two so that a client can let the first, which writes nothing, run without asking the person each time.

A panel is an image file, a field of the open dataset or a well's stitched image. Its values are read, never written: the
one file this makes is ``destination``, which must not exist and may not stand among raw images (``_new_file``). Every
change is of the copy in memory, and the answer lists what was done to it.

Positions are pixels of the image as it is in its file, or with ``unit`` ``"um"`` the micrometres of the stitched image, in
which the nanowell tables and ``nanowell_anchor_view`` count. A mark can stand on a nanowell by name instead (``at``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from agent.protocol import EditImage, FieldImage, ImageMark, ImagePanel, Refused, SaveImage, jsonable, need
from review.core.frame_render import lut_to_u8

from . import image_files
from ._field_picture import png_base64
from ._new_file import destination, write_whole

MOST_PANELS, MOST_MARKS = 6, 200
#: The longest side of a saved panel. A larger region is saved smaller, and the answer's scale says so.
LONGEST_SAVED = 6000
_GAP = 10


@dataclass
class _Read:
    """One panel's image and how to get from the unit of the request to its pixels."""

    values: np.ndarray
    source: dict
    um_per_px: float | None = None
    origin_um: tuple[float, float] = (0.0, 0.0)
    #: Named places in um, and the radius a mark on one gets when none is given.
    places: dict[str, tuple[float, float]] = field(default_factory=dict)
    place_radius_um: float | None = None
    missing: dict[str, str] = field(default_factory=dict)

    def to_px(self, x: float, y: float, unit: str) -> tuple[float, float]:
        if not (math.isfinite(x) and math.isfinite(y)):
            raise Refused("Positions must be numbers.")
        if unit == "px":
            return x, y
        per = self.need_scale()
        # A position in um is of the image's edge; pixel 0 has its middle half a pixel in.
        return (x - self.origin_um[0]) / per - 0.5, (y - self.origin_um[1]) / per - 0.5

    def length(self, value: float, unit: str) -> float:
        return value if unit == "px" else value / self.need_scale()

    def need_scale(self) -> float:
        if not self.um_per_px:
            raise Refused('The size of a pixel of this image is not known, so give positions with unit "px".')
        return self.um_per_px


def edit_image(ctx, params: EditImage) -> dict:
    """The picture *params* asks for. Writes nothing."""
    if not 200 <= params.max_px <= 2000:
        raise Refused("max_px is from 200 to 2000.")
    panels, columns = _panels(ctx, params)
    side = params.max_px // max(min(columns, len(panels)), math.ceil(len(panels) / columns))
    return _shown([p.drawn(max(60, side)) for p in panels], panels, columns)


def save_image(ctx, params: SaveImage) -> dict:
    """The same picture, or one panel's own values, as the new file ``destination``."""
    dest = destination(params.destination, [".png", ".tif", ".tiff"], "A .png is the picture; a .tif holds one panel's own values.", "image")
    if dest.exists():
        raise Refused(f"{dest} is already there, and nothing is written over. Choose another name.")
    values_only = dest.suffix.lower() != ".png"
    if values_only:
        _need_plain(params.panels)
    panels, columns = _panels(ctx, params)
    for p in panels:
        p.drawn(200)                                # what is said of each panel, and any refusal, before a file is made
    return jsonable({**_save(dest, panels, columns, values_only), "panels": [p.stated for p in panels], "original_files": "unchanged"})


def _panels(ctx, params: EditImage | SaveImage) -> tuple[list[_Panel], int]:
    if not 1 <= len(params.panels) <= MOST_PANELS:
        raise Refused(f"Give 1 to {MOST_PANELS} panels.")
    columns = min(len(params.panels), 3) if params.columns is None else params.columns
    if columns < 1:
        raise Refused("columns is at least 1.")
    return [_Panel(_read(ctx, p), p) for p in params.panels], columns


def _shown(drawn: list[np.ndarray], panels: list[_Panel], columns: int) -> dict:
    picture = _side_by_side(drawn, columns)
    return jsonable({"png": png_base64(picture), "drawn": {
        "panels": [p.stated for p in panels], "size_px": [picture.shape[1], picture.shape[0]], "original_files": "unchanged"}})


def _need_plain(panels: list[ImagePanel]) -> None:
    p = panels[0]
    if len(panels) > 1 or p.marks or p.title or p.color or p.invert or p.gamma != 1 or (p.window_low, p.window_high) != (None, None):
        raise Refused("A .tif keeps one panel's own values, so it goes with a region and smooth_px only. Save a .png for marks, titles, "
                      "brightness and several panels.")


def _save(dest: Path, panels: list, columns: int, values_only: bool) -> dict:
    if values_only:
        import tifffile

        values = panels[0].crop
        write_whole(dest, lambda part: tifffile.imwrite(part, values))
        return {"path": str(dest), "size_px": [values.shape[1], values.shape[0]], "type": str(values.dtype),
                "is": "The region's own values" + (", smoothed." if panels[0].asked.smooth_px else ", as in the file.")}
    from PIL import Image

    longest = max(max(p.crop.shape[:2]) for p in panels)
    picture = _side_by_side([p.drawn(min(LONGEST_SAVED, max(longest, 800)), stated=False) for p in panels], columns)
    write_whole(dest, lambda part: Image.fromarray(picture).save(part, "PNG"))
    return {"path": str(dest), "size_px": [picture.shape[1], picture.shape[0]], "is": "The picture, at the images' own resolution or finer."
            if longest <= LONGEST_SAVED else f"The picture, each panel made smaller to {LONGEST_SAVED} pixels."}


# ── reading ──────────────────────────────────────────────────────────────────
def _read(ctx, p: ImagePanel) -> _Read:
    named = [p.fov, p.timepoint_h, p.well]
    if p.file is not None:
        if any(v is not None for v in named) or p.montage:
            raise Refused("A panel is a file, or an image of the open dataset, not both.")
        values, pages = image_files.read_page(Path(p.file), p.member, p.page)
        return _Read(values, {"file": p.file, "member": p.member, "page": p.page, "pages": pages})
    if p.member is not None:
        raise Refused("member names an image inside the archive given as file.")
    if p.well is None or p.timepoint_h is None:
        raise Refused("Give a panel's file, or its well and timepoint_h.")
    if p.montage:
        return _montage(ctx, p)
    if p.fov is None or p.channel is None:
        raise Refused("Give fov and channel for a field's image, or montage for the well's stitched one.")
    return _field(ctx, p)


def _field(ctx, p: ImagePanel) -> _Read:
    # heavy: would load tifffile
    from review.data.dataset_dims import dataset_scale

    # heavy: would load pandas, tifffile
    from . import field_image as fi

    asked = FieldImage(p.well, p.fov, p.timepoint_h, p.channel, stage=p.stage, plane=p.plane)
    images = fi._Images(ctx)
    place = images.place(asked)
    ref, _raw, look, notes = fi._choose(ctx, images, place, asked)
    return _Read(fi._pixels(ctx, ref, look, place), {**fi._source(ref), "well": place.well, "fov": place.fov, "timepoint_h": place.hours,
                                                     "channel": place.channel, "notes": notes}, dataset_scale(ctx)[0])


def _montage(ctx, p: ImagePanel) -> _Read:
    held = ctx.features.query("agent.nanowell_montage", ctx, p.well, p.timepoint_h, default=None)
    if held is None:
        raise Refused("Only a nanowell dataset has stitched images.")
    return _Read(**held)


# ── one panel ────────────────────────────────────────────────────────────────
class _Panel:
    def __init__(self, read: _Read, asked: ImagePanel) -> None:
        self.read, self.asked = read, asked
        self.box = self._box()
        x0, y0, x1, y1 = self.box
        self.crop = read.values[y0:y1, x0:x1]
        if asked.smooth_px:
            self.crop = _smoothed(self.crop, asked.smooth_px)
        self.stated: dict = {}

    def _box(self) -> tuple[int, int, int, int]:
        high, wide = self.read.values.shape[:2]
        if self.asked.region is None:
            return 0, 0, wide, high
        if len(self.asked.region) != 4:
            raise Refused("region is left, top, right, bottom.")
        left, top, right, bottom = self.asked.region
        half = 0.5 if self.asked.unit == "um" else 0.0
        (x0, y0), (x1, y1) = (self.read.to_px(x, y, self.asked.unit) for x, y in ((left, top), (right, bottom)))
        box = (max(0, math.floor(x0 + half)), max(0, math.floor(y0 + half)), min(wide, math.ceil(x1 + half)), min(high, math.ceil(y1 + half)))
        if box[0] >= box[2] or box[1] >= box[3]:
            raise Refused(f"That region holds none of the image, which is {wide} x {high} pixels.")
        return box

    def drawn(self, longest: int, *, stated: bool = True) -> np.ndarray:
        """The panel with its longest side *longest* pixels, marks and title on it."""
        from PIL import Image

        asked, (high, wide) = self.asked, self.crop.shape[:2]
        scale = longest / max(high, wide)
        rgb, window = self._bright()
        size = (max(1, round(wide * scale)), max(1, round(high * scale)))
        image = Image.fromarray(rgb).resize(size, Image.Resampling.LANCZOS if scale < 1 else Image.Resampling.BICUBIC)
        marks = _Marks(self.read, asked, self.box, scale, image).draw()
        if stated:
            x0, y0, x1, y1 = self.box
            self.stated = {**self.read.source, "title": asked.title, "image_size_px": list(self.read.values.shape[1::-1]),
                           "um_per_px": self.read.um_per_px, "shows_px": {"left": x0, "top": y0, "right": x1, "bottom": y1},
                           "picture_px_per_image_px": round(scale, 4), "window": window, "marks": marks,
                           "changed": [w for w, on in (("smoothed", asked.smooth_px), ("gamma", asked.gamma != 1), ("inverted", asked.invert),
                                                       ("colored", asked.color)) if on]}
        return _titled(np.asarray(image), asked.title)

    def _bright(self) -> tuple[np.ndarray, dict]:
        asked, values = self.asked, np.nan_to_num(self.crop.astype(np.float32))
        if not 0.1 <= asked.gamma <= 10:
            raise Refused("gamma is from 0.1 to 10.")
        colored = values.ndim == 3
        eight_bit = colored or self.read.values.dtype == np.uint8
        auto = (0.0, 255.0) if eight_bit else tuple(float(v) for v in np.percentile(values, [0.5, 99.8]))
        low = auto[0] if asked.window_low is None else float(asked.window_low)
        high = auto[1] if asked.window_high is None else float(asked.window_high)
        if high <= low:
            if (asked.window_low, asked.window_high) != (None, None):
                raise Refused(f"The brightness window must rise, and {low:g} to {high:g} does not. The values shown run from "
                              f"{values.min():g} to {values.max():g}.")
            high = low + 1.0
        grey = lut_to_u8(values, low, high)
        if asked.gamma != 1:
            grey = np.round(255 * (grey / 255.0) ** asked.gamma).astype(np.uint8)
        if asked.invert:
            grey = 255 - grey
        rgb = grey if colored else np.repeat(grey[..., None], 3, axis=2)
        if asked.color:
            rgb = np.round(rgb * (np.array(_ink(asked.color)) / 255.0)).astype(np.uint8)
        return rgb, {"low": low, "high": high, "lowest_shown": float(values.min()), "highest_shown": float(values.max()),
                     "chosen_by": "the request" if (asked.window_low, asked.window_high) != (None, None) else
                     "the file's own 8 bits" if eight_bit else "the 0.5 and 99.8 percentiles of the region"}


def _smoothed(values: np.ndarray, px: float) -> np.ndarray:
    if not 0 < px <= 100:
        raise Refused("smooth_px is above 0 and at most 100.")
    from scipy.ndimage import gaussian_filter

    sigma = (px, px, 0) if values.ndim == 3 else px
    out = gaussian_filter(values.astype(np.float32), sigma)
    return np.round(out).astype(values.dtype) if np.issubdtype(values.dtype, np.integer) else out


def _ink(name: str) -> tuple[int, int, int]:
    from matplotlib.colors import to_rgb

    try:
        return tuple(round(255 * v) for v in to_rgb(name))
    except ValueError:
        raise Refused(f"{name!r} is not a color. Use a name such as yellow, or #RRGGBB.") from None


def _font(px: int):
    from PIL import ImageFont

    # start-up: importing it has side effects
    from startup.app_fonts import fonts_dir

    return ImageFont.truetype(str(fonts_dir() / "Inter-SemiBold.ttf"), max(9, px))


class _Marks:
    """The marks of one panel, drawn on its picture, which is *scale* times the pixels of *box*."""

    def __init__(self, read: _Read, asked: ImagePanel, box, scale: float, image) -> None:
        from PIL import ImageDraw

        if len(asked.marks) > MOST_MARKS:
            raise Refused(f"At most {MOST_MARKS} marks a panel.")
        self.read, self.asked, self.box, self.scale, self.image = read, asked, box, scale, image
        self.pen = ImageDraw.Draw(image)
        self.line = max(2, round(max(image.size) / 350))
        self.font = _font(round(max(image.size) / 45))

    def draw(self) -> list[dict]:
        return [self._one(mark) for mark in self.asked.marks]

    def _on_picture(self, px: tuple[float, float]) -> tuple[float, float]:
        return tuple((v - start + 0.5) * self.scale for v, start in zip(px, self.box[:2], strict=True))

    def _one(self, mark: ImageMark) -> dict:
        unit = self.asked.unit
        at, radius = self._where(mark)
        if at is None:
            # A panel without its x would look like one where it was forgotten.
            wide = self.image.size[0]
            self._words(self.read.missing[mark.at], (0, self.font.size, wide, self.font.size), _ink(mark.color), centred=True)
            return {"kind": mark.kind, "at": mark.at, "drawn": False, "because": self.read.missing[mark.at]}
        ink, (x, y) = _ink(mark.color), self._on_picture(at)
        if radius is None and mark.radius is not None:
            radius = self.read.length(float(mark.radius), unit)
        r = max(3.0, (max(self.image.size) / 30) if radius is None else radius * self.scale)
        end = None
        if mark.kind in ("line", "arrow", "box") and (mark.x2 is not None or mark.y2 is not None or mark.kind != "box"):
            if mark.x2 is None or mark.y2 is None:
                raise Refused(f"A {mark.kind} needs x2 and y2, its other end.")
            end = self.read.to_px(float(mark.x2), float(mark.y2), unit)
        if mark.kind == "text" and not mark.label:
            raise Refused("A text mark needs a label.")
        corners = self._shape(mark.kind, (x, y), r, None if end is None else self._on_picture(end), ink)
        # A ring round a nanowell says which one; the x says that this one is meant, on a before and an after alike.
        if mark.at is not None and mark.kind == "circle":
            self._shape("cross", (x, y), r * 0.35, None, ink)
        if mark.label:
            self._words(mark.label, corners, ink, centred=mark.kind == "text")
        reach = [at] if end is None else [at, end]
        x0, y0, x1, y1 = self.box
        return {"kind": mark.kind, "at": mark.at, "label": mark.label, "color": mark.color, "drawn": True,
                "px": [round(v, 1) for v in at], "in_the_picture": any(x0 <= p[0] < x1 and y0 <= p[1] < y1 for p in reach)}

    def _where(self, mark: ImageMark) -> tuple[tuple[float, float] | None, float | None]:
        """The pixel a mark stands on and the radius its place gives it. No pixel: the place is known not to be there."""
        if mark.at is None:
            if mark.x is None or mark.y is None:
                raise Refused("A mark needs x and y, or at.")
            return self.read.to_px(float(mark.x), float(mark.y), self.asked.unit), None
        if mark.x is not None or mark.y is not None:
            raise Refused("Give a mark at, or x and y, not both.")
        if mark.at in self.read.missing:
            return None, None
        if not self.read.places:
            raise Refused("at names a nanowell, and only a stitched image (montage) of a nanowell dataset has their names.")
        need(mark.at, list(self.read.places), "place")
        size = self.read.place_radius_um if mark.radius is None else None
        return self.read.to_px(*self.read.places[mark.at], "um"), None if size is None else self.read.length(size, "um")

    def _shape(self, kind: str, at, r: float, end, ink) -> tuple[float, float, float, float]:
        """Draw it and answer with the box it fills."""
        (x, y), around = at, (at[0] - r, at[1] - r, at[0] + r, at[1] + r)
        if kind == "circle":
            self.pen.ellipse(around, outline=ink, width=self.line)
        elif kind == "cross":
            # Over cells and debris alike, so with a dark rim.
            for color, width in (("black", self.line + 2), (ink, self.line)):
                self.pen.line((x - r, y - r, x + r, y + r), fill=color, width=width)
                self.pen.line((x - r, y + r, x + r, y - r), fill=color, width=width)
        elif kind == "text":
            return x, y, x, y
        else:
            if end is not None:
                around = (min(x, end[0]), min(y, end[1]), max(x, end[0]), max(y, end[1]))
            if kind == "box":
                self.pen.rectangle(around, outline=ink, width=self.line)
            else:
                self.pen.line((x, y, *end), fill=ink, width=self.line)
                if kind == "arrow":
                    self._head(at, end, ink)
        return around

    def _head(self, start, tip, ink) -> None:
        turn, size = math.atan2(tip[1] - start[1], tip[0] - start[0]), 5 * self.line
        wings = [(tip[0] - size * math.cos(turn + a), tip[1] - size * math.sin(turn + a)) for a in (0.45, -0.45)]
        self.pen.polygon([tip, *wings], fill=ink)

    def _words(self, text: str, around, ink, *, centred: bool) -> None:
        wide, high = self.image.size
        left, top, right, bottom = self.pen.textbbox((0, 0), text, font=self.font, stroke_width=2)
        w, h = right - left, bottom - top
        x = (around[0] + around[2]) / 2 - w / 2
        y = (around[1] - h / 2) if centred else around[3] + 4
        if not centred and y + h > high:
            y = around[1] - h - 6
        x, y = min(max(2, x), max(2, wide - w - 2)), min(max(2, y), max(2, high - h - 2))
        self.pen.text((x - left, y - top), text, font=self.font, fill=ink, stroke_width=2, stroke_fill="black")


# ── the whole picture ────────────────────────────────────────────────────────
def _titled(rgb: np.ndarray, title: str | None) -> np.ndarray:
    if not title:
        return rgb
    from PIL import Image, ImageDraw

    wide = rgb.shape[1]
    size, words = max(12, round(max(rgb.shape) / 32)), " ".join(title.split())
    font = _font(size)
    while size > 9 and font.getlength(words) > wide - 8:
        size -= 1
        font = _font(size)
    lines = [words]
    while font.getlength(lines[-1]) > wide - 8 and " " in lines[-1]:
        head, tail = lines[-1], ""
        while font.getlength(head) > wide - 8 and " " in head:
            head, _, word = head.rpartition(" ")
            tail = f"{word} {tail}".strip()
        lines[-1:] = [head, tail]
    step = round(size * 1.35)
    bar = Image.new("RGB", (wide, step * len(lines) + 8), "white")
    for k, line in enumerate(lines):
        ImageDraw.Draw(bar).text((4, 3 + k * step), line, font=font, fill="black")
    return np.vstack([np.asarray(bar), rgb])


def _side_by_side(panels: list[np.ndarray], columns: int) -> np.ndarray:
    rows = [panels[i:i + columns] for i in range(0, len(panels), columns)]
    wide = max(sum(p.shape[1] for p in row) + _GAP * (len(row) - 1) for row in rows)
    high = sum(max(p.shape[0] for p in row) for row in rows) + _GAP * (len(rows) - 1)
    whole, y = np.full((high, wide, 3), 255, np.uint8), 0
    for row in rows:
        x, tallest = 0, max(p.shape[0] for p in row)
        for p in row:
            # Bottoms level, so that a title of two lines does not push its image out of step with the one beside it.
            whole[y + tallest - p.shape[0]:y + tallest, x:x + p.shape[1]] = p
            x += p.shape[1] + _GAP
        y += tallest + _GAP
    return whole
