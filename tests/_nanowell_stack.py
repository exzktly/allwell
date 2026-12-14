"""Rendered nanowell tiles made into stacks whose answers are known: the plane each tile is sharp on, and what a
fluorescence stack reads on each plane.

A tile's phase stack is its rendered image on its focus plane and that image blurred by ``BLUR_ABOVE`` or ``BLUR_BELOW`` pixels for
every plane away from it (unequal, so no two planes of a tile are the same image), so the sharpest plane of every tile is the one it was given and page 0 is defocused. A
fluorescence stack is a constant ``FLUOR_STEP * (z + 1)`` on plane *z*, except on ``TEXTURED_PLANE``, which also holds
zero-mean texture: that plane is the only one with any gradient, so it is the fluorescence stack's own sharpest plane
under any sharpness measure, and a read that chose its own plane would land on it.
"""
from __future__ import annotations

import zipfile

import numpy as np
from scipy import ndimage
from tifffile import imwrite

from pipeline.zstack import best_focus_index, write_stack

BLUR_ABOVE, BLUR_BELOW = 3.0, 4.5        # pixels of blur per plane past the focus plane, on its two sides
FLUOR_STEP = 10.0
TEXTURED_PLANE = 4
TEXTURE_AMPLITUDE = 0.5


def phase_stack(image, focus: int, depth: int = 5, drift_px_per_plane=(0.0, 0.0)) -> np.ndarray:
    """``ZYX`` float32: *image* sharp on plane *focus*, blurred in proportion to the distance from it elsewhere.

    ``drift_px_per_plane`` is the sub-pixel lateral drift between planes, ``(dx, dy)`` pixels per plane away from
    *focus*: plane *z* is shifted by ``(z - focus) * drift`` after blurring, so the focus plane is the rendered image
    exactly and every other plane sits where a drifting stage would have put it. The default shifts nothing.
    """
    def blur(z):
        return BLUR_ABOVE * (z - focus) if z > focus else BLUR_BELOW * (focus - z)

    def plane(z):
        if z == focus:
            return np.asarray(image, dtype=np.float32)
        out = ndimage.gaussian_filter(np.asarray(image, dtype=np.float32), blur(z))
        if any(drift_px_per_plane):
            out = ndimage.shift(out, ((z - focus) * drift_px_per_plane[1], (z - focus) * drift_px_per_plane[0]),
                                order=3, mode="nearest")
        return out

    return np.stack([plane(z) for z in range(depth)]).astype(np.float32)


def stack_tiles(rendered, focus: dict, depth: int = 5, drift_px_per_plane=(0.0, 0.0)) -> dict:
    """``tile id -> ZYX`` phase stack of every rendered tile, each sharp on ``focus[tile id]`` (drift as in
    :func:`phase_stack`)."""
    return {name: phase_stack(image, focus[name], depth, drift_px_per_plane)
            for name, image in rendered.images.items()}


def paint_cell_3d(rendered, stacks: dict, site_um, planes: slice, *, dx_um=0.0, dy_um=0.0, radius_px=4.0, amount=3.0) -> None:
    """Add a bright cell to *planes* (a slice of plane indices) of every tile of *stacks* (``tile id -> ZYX``, from
    :func:`stack_tiles`) that sees ``site_um + (dx, dy)``: one 3-D object that exists on those planes only, where
    :func:`tests._nanowell_run_fixture.paint_cell` on the rendered tile would be on every plane the blur carries it to."""
    from types import SimpleNamespace

    from tests._nanowell_run_fixture import paint_cell

    paint_cell(SimpleNamespace(images=stacks, true_left_top_um=rendered.true_left_top_um), site_um, dx_um=dx_um, dy_um=dy_um,
               radius_px=radius_px, amount=amount, planes=planes)


def fluor_stack(shape, depth: int = 5, seed: int = 0) -> np.ndarray:
    """``ZYX`` float32 fluorescence: ``FLUOR_STEP * (z + 1)`` on every plane, plus texture on ``TEXTURED_PLANE`` only."""
    stack = np.stack([np.full(shape, FLUOR_STEP * (z + 1), dtype=np.float32) for z in range(depth)])
    texture = np.random.default_rng(seed).normal(0.0, TEXTURE_AMPLITUDE, shape)
    stack[TEXTURED_PLANE] += (texture - texture.mean()).astype(np.float32)
    return stack


def focus_plane_of(stack, planes=None) -> int:
    """The plane the pipeline's own best-focus choice takes on *stack* (what a run records for the tile); every channel
    kind, phase included, is scored the same way."""
    return best_focus_index(stack, list(range(len(stack))) if planes is None else planes)


def write_stack_archive(path, phase: dict, *, well="A01", fluor: dict | None = None, timepoint="0h",
                        scratch=None) -> None:
    """The well's archive: each tile's phase stack as ``exp_PHASE_<well>_<tile>_<timepoint>.tif`` and, when given,
    its fluorescence as ``exp_GFP_...``. A 2-D array is written as one page, a 3-D one as a multi-page stack."""
    scratch = scratch or path.parent
    tif = scratch / "stack_member.tif"
    with zipfile.ZipFile(path, "w") as zf:
        for channel, source in (("PHASE", phase), ("GFP", fluor)):
            for tile, array in (source or {}).items():
                if np.asarray(array).ndim == 3:
                    write_stack(tif, array, z_step_um=None)
                else:
                    imwrite(str(tif), np.asarray(array, dtype=np.float32))
                zf.write(tif, f"exp_{channel}_{well}_{tile}_{timepoint}.tif")
