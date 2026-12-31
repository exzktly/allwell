"""The GL lane's test bodies, run one at a time by ``tests/test_view_3d_gl.py`` in a child pytest on a real X display.

Not a ``test_*.py`` file on purpose: the fast lane never collects it (it would find no OpenGL under the offscreen platform and
vispy is not in the test stack), and the GL lane collects only the parent, which names each body here by node id and runs it
with ``QT_QPA_PLATFORM=xcb`` and the ``DISPLAY`` of an Xvfb it started. A body is a real pytest test so it gets the suite's
fixtures (``qtbot``, ``tmp_path``, the side views' whole-volume world) and its conftest; the parent asserts the child exited 0
having passed exactly one test, so a crash at exit, which is what the open-and-close body exists to catch, fails the parent.
"""

from __future__ import annotations

import os
import sys

import numpy as np
import pytest

from PySide6.QtCore import QPoint, Qt

from tests.test_side_views_page import _join_reads, _until, volume_world  # noqa: F401  (the fixture)
from tests.test_zstack_segmentation import H5, W5

BUTTON = "_review_image_3d_btn"


@pytest.fixture(autouse=True)
def _only_in_the_child():
    """Run only as the parent's child, on its display: named directly under the offscreen platform there is no context."""
    if os.environ.get("ALLWELL_GL_CHILD") != "1":
        pytest.skip("run by tests/test_view_3d_gl.py in a child process on a real display")


def _open(w, override=None):
    """Press *3-D view* as a person does (the real graphics check runs first) and wait for the field to be drawn."""
    st = w.ctx.state.view_3d
    st.max_3d_override = override
    w.ctx.widgets.get(BUTTON).click()
    _until(w, lambda: st.verdict is not None, "the graphics check answered", timeout=60000)
    assert st.verdict.ok, st.verdict.details
    win = st.window
    _until(w, lambda: win.prepared is not None and win.canvas is not None, "the field was read, prepared and uploaded",
           timeout=30000)
    _until(w, lambda: win.frame_ms is not None, "a frame was drawn", timeout=30000)
    return win


def _lit(img) -> float:
    """The share of pixels that are not the black background."""
    return float((np.asarray(img)[..., :3].max(axis=-1) > 8).mean())


def _red(img) -> float:
    """The share of pixels drawn in a red (the outline ink, shaded): red well above green and blue."""
    a = np.asarray(img)[..., :3].astype(int)
    return float(((a[..., 0] - np.maximum(a[..., 1], a[..., 2])) > 30).mean())


def _rgba(name):
    from PySide6.QtGui import QColor

    from ui import theme

    c = QColor(getattr(theme.Colors, name))
    return np.array([c.redF(), c.greenF(), c.blueF(), 1.0], np.float32)


def test_the_check_passes_on_a_software_renderer_with_its_own_limit():
    from review.features.view_3d import probe_compute as pc
    from review.features.view_3d.controller import run_probe

    verdict = run_probe()
    assert verdict.ok and verdict.reason == pc.OK, verdict.details
    assert verdict.max_3d >= 2048
    assert verdict.software                               # Xvfb's Mesa draws on the CPU (llvmpipe)
    assert verdict.report["draw"] == "ok"


def test_an_old_opengl_is_refused_with_the_reason_and_vispy_is_never_imported(volume_world):
    from review.features.view_3d import probe_compute as pc

    w = volume_world
    w.ctx.widgets.get(BUTTON).click()
    st = w.ctx.state.view_3d
    _until(w, lambda: st.verdict is not None, "the graphics check answered", timeout=60000)
    assert st.verdict.reason == pc.TOO_OLD and st.verdict.version.startswith("1.4"), st.verdict.details
    win = st.window
    _until(w, lambda: win.pages.currentIndex() == 1, "the fallback page is shown")
    assert win.fallback_label.text().startswith("3-D view is not available on this computer: ")
    assert "vispy" not in sys.modules and win.canvas is None


def test_the_real_builder_draws_the_field_and_the_cells_in_the_app_s_ink(volume_world):
    from review.features.view_3d import volume_compute as vc

    w = volume_world
    win = _open(w)
    assert win.prepared.stride == 1 and set(win.prepared.meshes.drawn) == {1, 2}
    both = win.canvas.render()
    assert _lit(both) > 0.005, "the frame is blank"
    colours = win.canvas.face_colours()
    assert colours is not None and len(colours) == len(win.prepared.meshes.faces)
    np.testing.assert_allclose(colours, np.broadcast_to(_rgba("cell_outline"), colours.shape), atol=1e-3)
    win.show_combo.setCurrentIndex(win.show_combo.findData(vc.IMAGE))
    image_only = win.canvas.render()
    win.show_combo.setCurrentIndex(win.show_combo.findData(vc.MASKS))
    masks_only = win.canvas.render()
    assert _lit(image_only) > 0.005 and _lit(masks_only) > 0.005
    # The surfaces are drawn in the outline ink (a red): their pixels are red, not the grey of a surface drawn black that only
    # the specular highlight reaches (``theme.get_color`` answers black for a token it has no legacy name for).
    lit = masks_only[masks_only[..., :3].max(axis=-1) > 8][:, :3].astype(int)
    assert len(lit) and np.median(lit[:, 0] - lit[:, 1]) > 40, np.median(lit, axis=0)
    # Lit from the eye (a headlight): the faces turned to the viewer are at full brightness. A light fixed in the scene, as
    # vispy's default is, leaves the half of each cell facing away from it dim (median red 138 of 255 when measured).
    assert np.median(lit[:, 0]) >= 200, np.median(lit, axis=0)
    # In *Image and masks* the image is added over the surfaces, never painted over them: every surface pixel of *Masks* is
    # still red there (an opaque maximum projection hid 14% of them when measured).
    assert _red(both) >= 0.95 * _red(masks_only), (_red(both), _red(masks_only))
    assert not np.array_equal(image_only, masks_only)
    assert any(line.startswith("Last frame ") for line in win.lines())   # the frame time is said


def test_a_click_on_a_cell_focuses_the_one_nearest_the_eye_and_paints_it_the_accent(volume_world):
    import tifffile

    from review.core.cell_focus import focused_cell
    from review.data import image_discovery as D

    w = volume_world
    labels = np.zeros((5, H5, W5), np.uint16)
    labels[0:2, 15:25, 20:32] = 1                         # two cells on one column of the field, one above the other
    labels[3:5, 15:25, 20:32] = 2
    tifffile.imwrite(w.mask_path, labels, photometric="minisblack", metadata={"axes": "ZYX"})
    (w.mask_path.parent / "A01.csv").write_text(
        "well,fov,timepoint,timepoint_hours,channel,nucleus_id,area_px,gfp_mean_intensity\n"
        "A01,F001,0,0.0,gfp,1,120,25.0\nA01,F001,0,0.0,gfp,2,120,25.0\n")
    D.invalidate_decode_cache()
    w.ctx.state.repo.load_well("A01", w.mask_path.parent / "A01.csv")
    w.ctx.state.review_image.clear_caches()
    w.refresh()
    win = _open(w)
    canvas = win.canvas
    canvas._view.camera.elevation = 89.0                  # look down the stack, so both cells lie under one pixel
    canvas._canvas.update()
    w.qtbot.wait(100)
    tr = canvas._volume.get_transform(map_from="visual", map_to="canvas")
    depth = {}
    for nid, z in ((1, 0.5), (2, 3.5)):
        p = tr.map([25.5, 19.5, z, 1.0])
        depth[nid] = p[2] / p[3]
    front = min(depth, key=depth.get)
    x, y = canvas.project((25.5, 19.5, 2.0))
    assert canvas.pick(x, y) == front
    before = canvas.render()
    mesh_data = canvas._mesh.mesh_data
    w.qtbot.mouseClick(canvas.native, Qt.MouseButton.LeftButton, pos=QPoint(round(x), round(y)))
    _until(w, lambda: focused_cell(w.ctx) is not None, "the click focused a cell")
    assert focused_cell(w.ctx).nucleus_id == front
    colours = canvas.face_colours()
    faces = win.prepared.meshes.face_label
    np.testing.assert_allclose(colours[faces == front], np.broadcast_to(_rgba("accent"), colours[faces == front].shape),
                               atol=1e-3)
    other = 3 - front
    np.testing.assert_allclose(colours[faces == other], np.broadcast_to(_rgba("cell_outline"), colours[faces == other].shape),
                               atol=1e-3)
    assert not np.array_equal(before, canvas.render())
    # A recolour replaces the face colours of the mesh it has; ``Mesh.set_data`` would build a new ``MeshData`` (0.29 s at 250,000
    # vertices, on every focus change in the app).
    assert canvas._mesh.mesh_data is mesh_data


def test_a_click_passes_through_a_cell_that_is_not_drawn(volume_world):
    """Cell 2 is excluded (deleted by hand, as the Delete cell tool does: an inclusion override), so it has no surface; it lies
    above and below cell 1 on one column, so whichever way the camera looks it is the nearer. A click there selects cell 1, the one
    on the screen, and a click on a column where only cell 2 is selects nothing. (A cell with no CSV row is not excluded: the app
    includes it, so the exclusion has to be stated.)"""
    import tifffile

    from review.data import image_discovery as D

    w = volume_world
    labels = np.zeros((5, H5, W5), np.uint16)
    labels[2, 15:25, 20:32] = 1
    labels[0, 15:25, 20:32] = 2
    labels[4, 15:25, 20:32] = 2
    labels[0:5, 2:8, 2:8] = 2                             # a column of cell 2 alone
    tifffile.imwrite(w.mask_path, labels, photometric="minisblack", metadata={"axes": "ZYX"})
    csv = w.mask_path.parent / "A01.csv"
    csv.write_text("well,fov,timepoint,timepoint_hours,channel,nucleus_id,area_px,gfp_mean_intensity\n"
                   "A01,F001,0,0.0,gfp,1,120,25.0\nA01,F001,0,0.0,gfp,2,48,25.0\n")
    D.invalidate_decode_cache()
    w.ctx.state.repo.load_well("A01", csv)
    ri = w.ctx.state.review_image
    ri.clear_caches()
    w.ctx.runtime.review.included_overrides = {("A01", "F001", "0", "2"): 0}
    ri.override_version += 1
    w.refresh()
    win = _open(w)
    assert win.prepared.meshes.drawn == (1,)
    canvas = win.canvas
    canvas._view.camera.elevation = 89.0                  # look down the stack
    canvas._canvas.update()
    w.qtbot.wait(100)
    x, y = canvas.project((25.5, 19.5, 2.0))
    assert canvas.pick(x, y) == 1
    x, y = canvas.project((4.5, 4.5, 2.0))
    assert canvas.pick(x, y) is None


def test_a_context_limit_below_the_field_shrinks_xy_and_says_so(volume_world):
    w = volume_world
    win = _open(w, override=16)
    p = win.prepared
    assert p.stride == 4 and p.image.shape == (5, -(-H5 // 4), -(-W5 // 4))
    assert "XY shown at 1/4: this computer draws at most 16 pixels a side." in win.lines()
    assert _lit(win.canvas.render()) > 0.002


def test_the_angle_survives_a_new_read_of_the_field_and_an_open_resets_it(volume_world):
    from review.features.image_browser.review_image.display_view import set_review_image_source

    w = volume_world
    win = _open(w)
    camera = win.canvas._view.camera
    assert (camera.azimuth, camera.elevation) == (30.0, 30.0)
    camera.azimuth, camera.elevation = 100.0, 10.0
    first = win.prepared
    set_review_image_source(w.ctx, "raw")                 # the window follows the Stage: the same field, read again
    _until(w, lambda: win.prepared is not None and win.prepared is not first, "the field was read again", timeout=30000)
    assert (camera.azimuth, camera.elevation) == (100.0, 10.0)
    w.ctx.widgets.get(BUTTON).click()                     # opening the field resets the view
    _until(w, lambda: win.prepared is not None and camera.azimuth == 30.0, "the field was opened again", timeout=30000)
    assert (camera.azimuth, camera.elevation) == (30.0, 30.0)


def test_opening_and_closing_five_times_and_quitting_with_the_window_open_exits_cleanly(volume_world):
    w = volume_world
    for _ in range(5):
        win = _open(w)
        win.close()
        w.qtbot.wait(50)
        assert w.ctx.state.view_3d.window is None
    win = _open(w)
    assert win.isVisible()
    _join_reads(w)                                        # quit with it open: the parent reads this process's exit code
