"""Cut a tall figure into the parts its slides show, so its text stays readable.

A slide is wider than it is high, and the Nanowells page's Rare responders figure is two or three times as high as it is
wide: fitted whole to one slide it is a strip nobody can read. The cuts are the PDF report's (``_pages.plan``): only where
the saved picture is empty from edge to edge, between two sections or between two rows of panels, so no text and no plot
is sliced. Read off the picture and applied to the vector capture, whose shapes stay shapes.

Qt-free.
"""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path

import numpy as np

from review.features.saved_plots._pages import Picture, plan, read_picture
from review.features.saved_plots._svg_shapes import (
    Drawing, ImageShape, PathShape, TextShape, clip_subpaths, subpath_bounds, transform_subpaths,
)

#: A figure continues over slides only when that prints it at least this much larger: under it, one slide that shows the
#: whole figure is worth more than the size.
MIN_GAIN = 1.5
#: How far the picture's shape may stand from the capture's before the two are taken for different pictures.
_SAME_SHAPE = 0.02


def picture_of(image, svg) -> Picture | None:
    """The saved picture to look for cuts in, or ``None`` when there is none to read."""
    return read_picture(Path(image), Path(svg) if isinstance(svg, (str, Path)) else None)[0] if isinstance(
        image, (str, Path)) else None


def part_rows(picture: Picture, width: float, height: float) -> list[tuple[int, int]]:
    """The picture's pixel rows each slide shows in *width* × *height* points; ``[]`` when one slide shows it all."""
    layout = plan(picture, lambda _landscape: (width, height, height))
    whole = min(width / picture.width, height / picture.height)
    if len(layout.rows) < 2 or layout.scale < MIN_GAIN * whole:
        return []
    return list(layout.rows)


def png_parts(picture: Picture, rows) -> list[bytes]:
    """The picture's own pixels, one PNG a part."""
    from PIL import Image

    out = []
    for top, bottom in rows:
        held = io.BytesIO()
        Image.fromarray(np.ascontiguousarray(picture.pixels[top:bottom])).save(held, format="PNG")
        out.append(held.getvalue())
    return out


def drawing_parts(drawing: Drawing, picture: Picture, rows) -> list[Drawing]:
    """*drawing* cut at the same heights as *picture*, one drawing a part; ``[]`` when the two are not the same picture."""
    if abs(drawing.width_pt * picture.height / (drawing.height_pt * picture.width) - 1) > _SAME_SHAPE:
        return []
    per_row = drawing.height_pt / picture.pixels.shape[0]
    return [_slab(drawing, top * per_row, bottom * per_row) for top, bottom in rows]


def _slab(drawing: Drawing, top: float, bottom: float) -> Drawing:
    up = (1.0, 0.0, 0.0, 1.0, 0.0, -top)
    shapes = []
    for shape in drawing.shapes:
        if isinstance(shape, TextShape):
            # Inside the line's own ink, above its baseline: a cut never runs through ink. Sideways text starts at its
            # anchor, which is ink too.
            at = shape.y - (0.3 * shape.size_pt if abs(shape.rotation_deg) < 45 else 0.0)
            if top <= at < bottom:
                shapes.append(replace(shape, y=shape.y - top))
        elif isinstance(shape, ImageShape):
            if top <= shape.y + shape.height / 2 < bottom:
                shapes.append(replace(shape, y=shape.y - top))
        elif isinstance(shape, PathShape) and (cut := _cut(shape, (0.0, top, drawing.width_pt, bottom))) is not None:
            moved = None if cut.stroke_subpaths is None else transform_subpaths(cut.stroke_subpaths, up)
            shapes.append(replace(cut, subpaths=transform_subpaths(cut.subpaths, up), stroke_subpaths=moved))
    return Drawing(drawing.width_pt, bottom - top, shapes, list(drawing.unsupported))


def _cut(shape: PathShape, slab: tuple) -> PathShape | None:
    """*shape* inside *slab*, ``None`` when none of it is. Only a section's frame, its tint and the page's own ground reach
    across a cut; their outline ends there, and is not closed along it."""
    bounds = subpath_bounds(shape.every_subpath())
    if bounds is None or bounds[3] < slab[1] or bounds[1] >= slab[3]:
        return None
    if bounds[1] >= slab[1] and bounds[3] <= slab[3]:
        return shape
    wide = (min(bounds[0], slab[0]), slab[1], max(bounds[2], slab[2]), slab[3])
    lines = clip_subpaths(shape.stroked(), wide, filled=False)
    if shape.fill is None:
        return replace(shape, subpaths=lines, stroke_subpaths=None) if lines else None
    filled = clip_subpaths(shape.subpaths, wide, filled=True)
    if not filled:
        return replace(shape, subpaths=lines, fill=None, stroke_subpaths=None) if lines else None
    return replace(shape, subpaths=filled, stroke_subpaths=lines if shape.stroke is not None else None)
