"""Row R25: Segmentation outlines a cell created in the track editor, in a real ``ReviewApp``.

Full-app (the ``viewer_app`` fixture, auto-marked ``slow``): run it alone,
``scripts/test.sh tests/test_review_image_outlines_a_created_cell.py -m ""``.

The app loads the tracked dataset of ``tests/fixtures/tracked_dataset.py`` (``A01``, field ``001``, with its raw images), Segmentation
draws it, and a person draws one cell with the track editor's *Draw* tool (a 8 x 4 rectangle at rows 50 to 53, columns 50 to 57, that
the editor labels 9) and closes the editor. The picture Segmentation then paints (``ctx.runtime.review_image.base_rgb``) carries the
rectangle's perimeter in the boundary colour, written out by hand: 32 pixels less the 12 inside it, 20.
"""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import Qt

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from domain.image_identity import normalize_tp  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402
from tests.test_tracking_editor import _press_correct, _shown  # noqa: E402
from tests.test_tracking_editor_tools import _rect  # noqa: E402
from tests.test_tracking_viewer import write_recoverable_settings  # noqa: E402
from tests.test_zstack_tracking_film import _Driver  # noqa: E402

TP = "00h00m"


def _perimeter() -> np.ndarray:
    """The drawn rectangle's outline by hand: rows 50 to 53 by columns 50 to 57 (32 pixels) less the 2 x 6 inside it."""
    expected = np.zeros((64, 64), dtype=bool)
    expected[50:54, 50:58] = True
    expected[51:53, 51:57] = False
    return expected


@pytest.fixture(autouse=True)
def _clean():
    from review.data import mask_source, track_store

    track_store.clear_memo()
    yield
    mask_source.clear_mask_source()
    track_store.clear_memo()


def _outlined(ctx) -> np.ndarray:
    """The pixels of the picture Segmentation painted for A01 field 001 at ``00h00m`` that carry the boundary colour."""
    from review.features.image_browser.review_image import display_view as rr

    ctx.state.channel.active_image_channel = "DAPI"
    ctx.state.preview.selected_well = "A01"
    rr.update_preview_ctx(ctx, "A01")
    ctx.widgets.get("_review_image_fov_menu").setCurrentText("1")
    rr.update_preview_ctx(ctx, "A01")
    ctx.widgets.get("_review_image_tp_menu").setCurrentText(normalize_tp(TP))
    rr.refresh_review_image_ctx(ctx)
    rgb = ctx.runtime.review_image.base_rgb
    assert rgb is not None and rgb.shape[:2] == (64, 64), ctx.widgets.get("_review_image_status").text()
    return np.all(rgb == np.asarray(ctx.state.review_image.boundary_color, dtype=np.uint8), axis=-1)


def test_segmentation_outlines_a_cell_created_in_the_track_editor(viewer_app, qtbot, tmp_path):
    from review.data import mask_source
    from review.data.metric_labels import METRIC_KEY_TO_LABEL

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=True)
    write_recoverable_settings(ds.out_dir)
    viewer_app._load_path(ds.out_dir)
    ctx = viewer_app._ctx
    ctx.state.dataset.in_dir = ds.in_dir
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    ctx.state.selection.selected_wells = {"A01"}
    viewer_app.show()
    qtbot.waitExposed(viewer_app)
    assert viewer_app._notebook.setCurrentByName("Image Browser")
    from review.features.image_browser.controller import on_image_browser_subtab_changed

    pages = ctx.runtime.image_browser.subtabs
    for index in range(pages.count()):
        pages.setCurrentIndex(index)
        on_image_browser_subtab_changed(ctx, index)
    assert viewer_app._notebook.setCurrentByName("Tracking")
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)

    before = _outlined(ctx)                      # drawn once, so the include map of this field is cached
    assert not before[48:56, 48:60].any()

    editor = _press_correct(ctx)
    _shown(qtbot, editor, TP)
    driver = _Driver(qtbot, editor)
    driver.tool("Draw")
    for x, y in _rect(50, 50, 58, 54):
        driver.click(x, y)
    qtbot.keyClick(editor.canvas(), Qt.Key_Return)
    assert editor.message_text() == "Added cell 9."
    qtbot.waitUntil(lambda: mask_source.edit_notice(ctx) != "", timeout=20000)
    editor.close()

    after = _outlined(ctx)
    assert np.array_equal(after & ~before, _perimeter())
    assert np.array_equal(after & before, before)
