"""Rendered nanowell tiles made into stacks whose answers are known: the plane each tile is sharp on, and what a
fluorescence stack reads on each plane.

A tile's phase stack is its rendered image on its focus plane and that image blurred by ``BLUR_ABOVE`` or ``BLUR_BELOW`` pixels for
every plane away from it (unequal, so no two planes of a tile are the same image), so the sharpest plane of every tile is the one it was given and page 0 is defocused. A
fluorescence stack is a constant ``FLUOR_STEP * (z + 1)`` on plane *z*, except on ``TEXTURED_PLANE``, which also holds
zero-mean texture: that plane is the only one with any gradient, so it is the fluorescence stack's own sharpest plane
under any sharpness measure, and a read that chose its own plane would land on it.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
from scipy import ndimage
from tifffile import imwrite

from pipeline.zstack import best_focus_index, write_stack

BLUR_ABOVE, BLUR_BELOW = 3.0, 4.5        # pixels of blur per plane past the focus plane, on its two sides
FLUOR_STEP = 10.0
TEXTURED_PLANE = 4
TEXTURE_AMPLITUDE = 0.5


def phase_stack(image, focus: int, depth: int = 5, drift_px_per_plane=(0.0, 0.0), *,
                sigma_px_per_plane: float | None = None, contrast_per_plane: float = 0.0,
                invert_beyond: int | None = None, noise: float = 0.0, seed=0,
                drift_origin: int | None = None) -> np.ndarray:
    """``ZYX`` float32: *image* sharp on plane *focus*, blurred in proportion to the distance from it elsewhere.

    The blur is ``BLUR_ABOVE`` / ``BLUR_BELOW`` pixels a plane on the two sides of *focus*, or, when
    *sigma_px_per_plane* is given, that sigma a plane on both sides (the measurement model: tile pairs of a stack disagree plane to plane). Away
    from *focus* the contrast about the plane's mean is scaled by ``max(0, 1 - contrast_per_plane * |z - focus|)``,
    and its sign is flipped more than *invert_beyond* planes away (phase contrast's halo inversion). *noise* adds
    Gaussian noise of that sigma to every plane, drawn from ``default_rng(seed)`` (per plane, so two planes do not
    share it); the focus plane included.

    ``drift_px_per_plane`` is the sub-pixel lateral drift between planes, ``(dx, dy)`` pixels per plane: plane *z* is
    shifted by ``(z - origin) * drift`` after blurring, with *origin* the tile's own *focus* when *drift_origin* is
    ``None`` (the focus plane is then never shifted) or the given plane for every tile (``0``: the stage's drift from
    the first plane, the same for every tile, which is the stage's ``z * drift``). The default shifts nothing.

    With every option at its default, plane *focus* is *image* exactly.
    """
    image = np.asarray(image, dtype=np.float32)
    origin = focus if drift_origin is None else drift_origin
    rng = np.random.default_rng(seed) if noise else None

    def blur(z):
        if sigma_px_per_plane is not None:
            return sigma_px_per_plane * abs(z - focus)
        return BLUR_ABOVE * (z - focus) if z > focus else BLUR_BELOW * (focus - z)

    def plane(z):
        out = image
        away = abs(z - focus)
        if away and blur(z) > 0:
            out = ndimage.gaussian_filter(out, blur(z))
        if away and (contrast_per_plane or (invert_beyond is not None and away > invert_beyond)):
            gain = max(0.0, 1.0 - contrast_per_plane * away)
            if invert_beyond is not None and away > invert_beyond:
                gain = -gain
            mean = float(out.mean())
            out = (mean + gain * (out - mean)).astype(np.float32)
        if any(drift_px_per_plane) and z != origin:
            out = ndimage.shift(out, ((z - origin) * drift_px_per_plane[1], (z - origin) * drift_px_per_plane[0]),
                                order=3, mode="nearest")
        if rng is not None:
            out = out + rng.normal(0.0, noise, out.shape).astype(np.float32)
        return out

    return np.stack([plane(z) for z in range(depth)]).astype(np.float32)


def stack_tiles(rendered, focus=None, depth: int = 5, drift_px_per_plane=(0.0, 0.0), *, planes: int | None = None,
                focus_plane=None, seed: int = 0, **model) -> dict:
    """``tile id -> ZYX`` phase stack of every rendered tile, each sharp on its focus plane: *focus* (or
    *focus_plane*) is one plane for every tile or a ``tile id -> plane`` dict; *depth* (or *planes*) is the plane
    count. *model* is :func:`phase_stack`'s keywords (``sigma_px_per_plane``, ``contrast_per_plane``,
    ``invert_beyond``, ``noise``, ``drift_origin``); each tile's noise is seeded from ``(seed, its index)``, so tiles do
    not share it and the same *seed* gives the same stacks."""
    if (focus is None) == (focus_plane is None):
        raise TypeError("give the focus plane once, as focus or as focus_plane")
    focus = focus if focus_plane is None else focus_plane
    depth = depth if planes is None else planes
    return {name: phase_stack(image, focus[name] if isinstance(focus, dict) else int(focus), depth,
                              drift_px_per_plane, seed=(seed, n), **model)
            for n, (name, image) in enumerate(rendered.images.items())}


def paint_cell_planes(rendered, stacks: dict, site_um, planes: slice, *, dx_um=0.0, dy_um=0.0, radius_px=4.0, amount=3.0) -> None:
    """Add a bright disc to *planes* (a slice of plane indices) of every tile of *stacks* (``tile id -> ZYX``, from
    :func:`stack_tiles`) that sees ``site_um + (dx, dy)``: one 3-D object that exists on those planes only, where
    :func:`tests._nanowell_run_fixture.paint_cell` on the rendered tile would be on every plane the blur carries it to."""
    from types import SimpleNamespace

    from tests._nanowell_run_fixture import paint_cell

    paint_cell(SimpleNamespace(images=stacks, true_left_top_um=rendered.true_left_top_um), site_um, dx_um=dx_um, dy_um=dy_um,
               radius_px=radius_px, amount=amount, planes=planes)


def paint_cell_3d(rendered, stacks: dict, site_um, *, z_centre: float, z_radius_planes: float, dx_um=0.0, dy_um=0.0,
                  radius_px=4.0, amount=0.35, fluor: dict | None = None, fluor_amount=5.0) -> dict:
    """Add a bright ellipsoid to the tiles of *stacks* (``tile id -> ZYX``, from :func:`stack_tiles`) that see
    ``site_um + (dx, dy)``, and return ``tile id -> the voxels it painted there`` (0 for a tile that does not see it).

    The ellipsoid is centred on plane position *z_centre* (a float: ``1.5`` is between planes 1 and 2) with XY radius
    *radius_px* pixels and Z radius *z_radius_planes* planes; a voxel is in it when ``(x/r)² + (y/r)² + (z/rz)² <= 1``,
    measured from the voxel's centre, and is painted whole or not at all (the painter has no anti-aliasing, so the
    voxels it counts are the voxels a threshold on *amount* finds). *amount* is added to every such voxel of *stacks*,
    and, when *fluor* (the same tiles' fluorescence stacks, the same shape) is given, *fluor_amount* to the same voxels
    of it: a known per-voxel excess, so a fluorescence read of the cell has an answer.

    Only the bounding box of the ellipsoid in each tile it touches is tested, as :func:`paint_cell_planes`' 2-D
    counterpart does, so painting costs the cell and not the tile (``tests/test_nanowell_test_helpers_stay_cheap.py``
    holds it to an oracle that tests every voxel of every stack, and to a time bound).
    """
    from tests._nanowell_run_fixture import PX

    cx, cy = site_um[0] + dx_um, site_um[1] + dy_um
    reach = radius_px * PX
    counts = {}
    for name, stack in stacks.items():
        counts[name] = 0
        left, top = rendered.true_left_top_um[name]
        depth = stack.shape[0]
        z0 = max(int(np.ceil(z_centre - z_radius_planes)), 0)
        z1 = min(int(np.floor(z_centre + z_radius_planes)) + 1, depth)
        x0 = max(int(np.floor((cx - reach - left) / PX - 0.5)) - 1, 0)
        x1 = min(int(np.ceil((cx + reach - left) / PX - 0.5)) + 2, stack.shape[-1])
        y0 = max(int(np.floor((cy - reach - top) / PX - 0.5)) - 1, 0)
        y1 = min(int(np.ceil((cy + reach - top) / PX - 0.5)) + 2, stack.shape[-2])
        if x0 >= x1 or y0 >= y1 or z0 >= z1:
            continue
        zz, yy, xx = np.ogrid[z0:z1, y0:y1, x0:x1]
        inside = (((xx + 0.5) * PX + left - cx) ** 2 + ((yy + 0.5) * PX + top - cy) ** 2) / reach ** 2 \
            + ((zz - z_centre) / z_radius_planes) ** 2 <= 1.0
        stack[z0:z1, y0:y1, x0:x1][inside] += amount
        if fluor is not None:
            fluor[name][z0:z1, y0:y1, x0:x1][inside] += fluor_amount
        counts[name] = int(inside.sum())
    return counts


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


def threshold_volume_segmenter(level: float):
    """A stand-in for Cellpose's 3-D segmenter that tests share: the stack's connected voxels above *level* are cells,
    planes joined (3-D connectivity), and it advertises what the real one does (``is_volume``, ``accepts_range``)."""
    def segment(stack, lowhigh=None):
        return ndimage.label(np.asarray(stack) > level)[0]
    segment.is_volume = True
    segment.accepts_range = True
    return segment


def stand_in_segment_volume(level: float, calls: list | None = None):
    """A stand-in for ``pipeline.cellpose.segment_volume``, the one call both Cellpose volume methods go through, that
    answers differently for the two as the real one does: ``native_3d=True`` labels the voxels above *level* as 3-D
    objects (voxels joined across planes), and ``native_3d=False`` labels each plane in 2-D and then joins a plane's object
    to the previous plane's whose overlap is at least ``STITCH_THRESHOLD`` of their union (Cellpose's stitching), so two
    discs that touch on neighbouring planes but overlap by less than that stay two cells. *calls*, when given, collects
    ``(native_3d, anisotropy)`` for each call."""
    from pipeline.zstack_volume import STITCH_THRESHOLD

    def segment_volume(stack, *, anisotropy, native_3d=True, **_ignored):
        if calls is not None:
            calls.append((bool(native_3d), anisotropy))
        mask = np.asarray(stack) > level
        if native_3d:
            return ndimage.label(mask)[0].astype(np.int32)
        out = np.zeros(mask.shape, dtype=np.int32)
        next_id = 1
        for z in range(mask.shape[0]):
            labels, n = ndimage.label(mask[z])
            for k in range(1, n + 1):
                here = labels == k
                joined = 0
                if z:
                    for other in np.unique(out[z - 1][here]):
                        if other == 0:
                            continue
                        before = out[z - 1] == other
                        if (here & before).sum() / (here | before).sum() >= STITCH_THRESHOLD:
                            joined = int(other)
                            break
                if not joined:
                    joined, next_id = next_id, next_id + 1
                out[z][here] = joined
        return out
    return segment_volume


def record_z_block(out_dir, z_block: dict, located) -> None:
    """Record a run's Z handling on disk as the pipeline writes it, so a real load reads it back: the ``z`` block of
    ``pipeline_info.json`` and, in every timepoint of every well's grid, each tile's ``geometry_plane_index`` (the plane its
    wells were located on). *located* is one plane for every tile, or ``{tile: plane}`` (a tile it omits records none)."""
    out_dir = Path(out_dir)
    info_path = out_dir / "pipeline_info.json"
    info = json.loads(info_path.read_text())
    info["z"] = dict(z_block)
    info_path.write_text(json.dumps(info))
    for path in sorted((out_dir / "nanowells").glob("*_grid.json")):
        grid = json.loads(path.read_text())
        for block in (grid.get("timepoints") or {}).values():
            for tile in block.get("tiles") or []:
                plane = located.get(tile["tile"]) if isinstance(located, dict) else located
                if plane is not None:
                    tile["geometry_plane_index"] = int(plane)
        path.write_text(json.dumps(grid))
