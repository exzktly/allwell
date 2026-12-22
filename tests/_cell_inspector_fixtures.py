"""A hand-built cell for the inspector's tests: anisotropic (a plane is 3.08 pixels thick), planes 2-4 and 6 occupied, plane 5 skipped."""

from __future__ import annotations

import numpy as np

from review.features.cell_inspector.inspector_compute import CellData

UM_PER_PX = 0.65
UM_PER_PLANE = 2.0                      # 2.0 / 0.65 = 3.08 pixels per plane: the real ratio, so a (1, 1, 1) spacing is visibly wrong
DEPTH = 7


def ellipsoid_mask(depth=DEPTH, size=24, planes=(1, 2, 3, 5), radius=7.0):
    """``ZYX`` bool mask with the cell on pages *planes* (0-based): pages 1, 2, 3 and 5 are planes 2, 3, 4 and 6; page 4 (plane 5) is skipped."""
    yy, xx = np.mgrid[:size, :size]
    disc = ((yy - size / 2) ** 2 + (xx - size / 2) ** 2) <= radius ** 2
    mask = np.zeros((depth, size, size), bool)
    for i, p in enumerate(planes):
        mask[p] = ((yy - size / 2) ** 2 + (xx - size / 2) ** 2) <= (radius - abs(i - 1)) ** 2
    return mask


def cell(*, planes=(1, 2, 3, 5), um_per_px=UM_PER_PX, um_per_plane=UM_PER_PLANE, row=None, nid=7, at_edge=False, others=None,
         mean_columns=(("GFP", "gfp_mean_intensity"),), **kw):
    mask = ellipsoid_mask(planes=planes)
    kw.setdefault("total_planes", mask.shape[0])
    rng = np.random.default_rng(3)
    intensity = (rng.random(mask.shape) * 50 + mask * 400).astype(np.float32)
    return CellData(
        well="C04", fov="3", tp="12", nucleus_id=nid, channel="GFP", intensity=intensity, mask=mask,
        others=np.zeros(mask.shape, np.int32) if others is None else others,
        plane_numbers=tuple(range(1, mask.shape[0] + 1)), centre_page=planes[1], depth=mask.shape[0],
        um_per_px=um_per_px, um_per_plane=um_per_plane,
        row={"volume_um3": 1234.4, "z_extent_planes": 5, "gfp_mean_intensity": 321.04} if row is None else row,
        mean_columns=mean_columns, at_edge=at_edge, window=(0.0, 450.0), **kw)
