"""Segmentation's maximum and mean projection of a whole volume carry the saved mask corrections, plane by plane (Z-stack row R27).

The page is the real Segmentation panel (``tests.test_zstack_segmentation._World``) on a whole-volume dataset whose label member is
a stack of five planes; a stand-in mask source (the seam the Tracking feature registers its own through,
``review.data.mask_source``) holds one correction, cell 9 drawn on acquisition plane 3 only. At ``max`` the page must show that
cell, labelled and outlined by its own footprint, as the Image Table (row R24) does through the same reader
(``review.data.volume_mask.projection``); on plane 3 it is the plane's own page of the edited stack, as before, and on another
plane it is absent.
"""

from __future__ import annotations

import numpy as np
import pytest

from pipeline.zstack import write_stack
from review.data import image_discovery as D
from review.data import mask_source, volume_mask
from review.domain.z_view import ZView
from tests.test_zstack_segmentation import DISC5, H5, W5, _World

VOLUME = {"handling": "volume", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "page0_wells": []}
DRAWN = (slice(2, 6), slice(3, 9))                   # cell 9, on acquisition plane 3 only (rows 2-5, columns 3-8)


def _edit(ctx, well, fov, tp, original, plane_indices=None):
    """The saved correction: cell 9 drawn on plane 3. Asked a whole stack it draws on that plane's page; asked one image it
    draws nothing (it cannot know the plane), which is what an edit applied to a 2-D projection would do."""
    if plane_indices is None:
        return original
    out = np.array(original)
    out[tuple(plane_indices).index(3)][DRAWN] = 9
    return out


@pytest.fixture
def volume_world(qtbot, tmp_path):
    import tifffile

    world = _World(qtbot, tmp_path, block=VOLUME)
    mask_source.register_mask_source(_edit, lambda ctx, well: "edited")          # after the panel: building it resets the seam
    volume_mask.clear_edited()
    stack = np.zeros((5, H5, W5), np.uint16)
    stack[:, DISC5[0], DISC5[1]] = 1                  # cell 1 through every plane
    write_stack(world.mask_path, stack, z_step_um=None, plane_indices=[0, 1, 2, 3, 4])
    D.invalidate_decode_cache()
    assert tifffile is not None
    yield world
    mask_source.clear_mask_source()
    volume_mask.clear_edited()
    D.invalidate_decode_cache()


def _shown(world, view):
    """``(labels, outline)`` of the frame Segmentation drew at *view*."""
    world.ctx.state.image_view.set_z_view(view)
    world.refresh()
    cached = world.ctx.state.review_image.frame_cache
    assert cached is not None, world.status
    return np.asarray(cached["center"]), np.asarray(cached["boundary"])


def _perimeter() -> np.ndarray:
    """The ring just outside cell 9's footprint (rows 2-5, columns 3-8), written out by hand: where a footprint is outlined."""
    expected = np.zeros((H5, W5), bool)
    expected[1, 3:9] = expected[6, 3:9] = True
    expected[2:6, 2] = expected[2:6, 9] = True
    return expected


@pytest.mark.parametrize("kind", ["max", "mean"])
def test_a_projection_shows_a_cell_drawn_on_one_plane_with_its_own_footprint_outline(volume_world, kind):
    labels, outline = _shown(volume_world, ZView(kind))
    assert np.array_equal(labels == 9, np.isin(np.arange(H5)[:, None], range(2, 6)) & np.isin(np.arange(W5)[None, :], range(3, 9)))
    assert np.array_equal(outline[:12, :14], _perimeter()[:12, :14])       # cell 9's ring (cell 1's own lies further down and right)
    assert outline[DISC5[0].start - 1, DISC5[1].start + 5]                 # and cell 1's, still outlined


def test_the_plane_views_are_unchanged(volume_world):
    labels, _outline = _shown(volume_world, ZView("plane", 3))
    assert (labels == 9).sum() == 24 and (labels == 1).any()
    labels, _outline = _shown(volume_world, ZView("plane", 1))
    assert not (labels == 9).any() and (labels == 1).any()
