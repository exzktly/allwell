"""One microscope field as a PNG: a gray image, and cell outlines or points over it (numpy and Pillow only).

The picture is made at its final size. An outline is one image pixel wide, so shrinking a finished picture would average
it away: here the gray image is averaged down, and an outline pixel is kept wherever one falls inside a picture pixel. A
cell smaller than a picture pixel therefore still leaves a mark.
"""

from __future__ import annotations

import base64
import io
import math

import numpy as np
from PIL import Image

from ui.dash_mask import look_only_dash_mask


#: How far a point reaches on each side of its middle, in picture pixels.
DOT = 2


def fitted(shape: tuple[int, int], max_px: int) -> tuple[tuple[int, int], float]:
    """``((rows, columns), scale)`` of the picture of a *shape* image. A small image is enlarged by a whole number, so its
    pixels stay square and even."""
    longest = max(shape)
    if longest <= max_px:
        times = max_px // longest
        return (shape[0] * times, shape[1] * times), float(times)
    scale = max_px / longest
    return (max(1, round(shape[0] * scale)), max(1, round(shape[1] * scale))), scale


def fit_gray(gray: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """*gray* at the picture's *size*: averaged down, or enlarged pixel by pixel."""
    how = Image.Resampling.BOX if size[0] < gray.shape[0] else Image.Resampling.NEAREST
    return np.asarray(Image.fromarray(gray, mode="L").resize((size[1], size[0]), how))


def fit_outline(outline: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """*outline* at the picture's *size*: set wherever any of the image pixels under a picture pixel is."""
    if size[0] >= outline.shape[0]:
        times = size[0] // outline.shape[0]
        return outline.repeat(times, axis=0).repeat(times, axis=1)
    for axis in (0, 1):
        starts = np.arange(size[axis]) * outline.shape[axis] // size[axis]
        outline = np.logical_or.reduceat(outline, starts, axis=axis)
    return outline


def compose(gray: np.ndarray, size: tuple[int, int], layers=(), *, dashed: bool = False, rings=(), points=()) -> np.ndarray:
    """The RGB picture. *layers* are ``(outline, ink)`` in image pixels, a later one over an earlier; *rings* are
    ``(x, y, radius, ink)`` and *points* ``(x, y, ink)``, both in picture pixels."""
    rgb = np.stack([fit_gray(gray, size)] * 3, axis=-1).copy()
    keep = look_only_dash_mask(*size) if dashed else True
    for outline, ink in layers:
        rgb[fit_outline(outline, size) & keep] = ink
    for x, y, radius, ink in rings:
        turn = np.linspace(0.0, 2 * math.pi, max(32, int(4 * math.pi * radius)), endpoint=False)
        for r in (radius, radius + 1.0):        # two pixels wide: one is lost in the grain of an image
            _put(rgb, x + r * np.cos(turn), y + r * np.sin(turn), ink)
    for x, y, ink in points:
        dx, dy = (a.ravel() for a in np.meshgrid(*[np.arange(-DOT, DOT + 1)] * 2))
        _put(rgb, round(x) + dx, round(y) + dy, ink)
    return rgb


def _put(rgb: np.ndarray, x, y, ink) -> None:
    cols, rows = np.rint(x).astype(int), np.rint(y).astype(int)
    inside = (cols >= 0) & (cols < rgb.shape[1]) & (rows >= 0) & (rows < rgb.shape[0])
    rgb[rows[inside], cols[inside]] = ink


def png_base64(rgb: np.ndarray) -> str:
    held = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(held, format="PNG")
    return base64.b64encode(held.getvalue()).decode("ascii")
