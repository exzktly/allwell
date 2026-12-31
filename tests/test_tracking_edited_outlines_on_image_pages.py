"""Row E4: the image pages draw the edited outlines while the Tracking feature is in the build (decision D14).

The mask corrections a user saves in the track editor are operations in ``out/tracks/<WELL>_mask_corrections.json``;
the label images in ``out/<WELL>_out.zip`` never change. A page that outlines, counts or crops a cell reads the image
through ``review.data.mask_source``, whose source the feature registry registers only when Tracking is in the build.

Every test goes through the page's own path with the real frame loader on the tracked dataset of
``tests/fixtures/tracked_dataset.py`` (``A01`` field ``001``, nucleus 2 a 5 x 5 square at ``(24, 12)`` until
``01h30m``) and asserts at the boundary: the label array Segmentation hands its painter, the array the Image Table
draws from and the pixels it paints, the crop the Cell Browser and the cell crops cut. Each is asserted twice, edited
with the feature registered and the run's own image with it absent.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("tifffile")

from pipeline import track_tables as tt  # noqa: E402
from review.data import mask_source  # noqa: E402
from review.persistence import mask_edits as mask_file  # noqa: E402
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset  # noqa: E402

LAST = "01h30m"
FIELD = "001"


@pytest.fixture
def ds(tmp_path):
    return build_tracked_dataset(tmp_path / "ds", wells=("A01",), gap_fov=None, with_images=True)


@pytest.fixture(autouse=True)
def _no_source_left_behind():
    mask_source.clear_mask_source()
    yield
    mask_source.clear_mask_source()


def _with_tracking() -> None:
    """What app construction does for a build that has the feature."""
    from review.features.registry import build_feature_registry

    assert build_feature_registry().get("Tracking") is not None
    assert mask_source.has_mask_source()


def _without_tracking() -> None:
    """What app construction does for a build without it: the registry builds with no Tracking descriptor."""
    from review.features import registry

    registry._register_mask_source(SimpleNamespace(get=lambda name: None))
    assert not mask_source.has_mask_source()


def _delete_nucleus_2(ds) -> None:
    sums = tt.frame_checksums(ds.out_dir / "A01_out.zip", schema=SCHEMA, sep=SEPARATOR)
    mask_file.append_ops(ds.out_dir, "A01", [{
        "op": "delete", "fov": FIELD, "timepoint": LAST, "label": 2, "frames": {LAST: sums[(FIELD, LAST)]},
        "source": "all-well", "batch": "b1"}])


def _data_ctx(ds):
    """A context with the real frame loader's inputs: the folder, the sidecar and the filename resolver."""
    from review.core.load_controller import _resolve_fov_tp_extractor

    info = json.loads((ds.out_dir / "pipeline_info.json").read_text(encoding="utf-8"))
    dataset = SimpleNamespace(
        data_dir=ds.out_dir, in_dir=ds.in_dir, pipeline_info=info, cache={}, well_paths={}, fov_integrity={},
        fov_tp_extractor=_resolve_fov_tp_extractor(None, info))
    return SimpleNamespace(state=SimpleNamespace(dataset=dataset, feature_slice=lambda name: None))


def _label_counts(mask) -> tuple[int, int]:
    """(pixels of nucleus 2, pixels of every other cell)."""
    return int((mask == 2).sum()), int(((mask != 0) & (mask != 2)).sum())


# --- Segmentation -------------------------------------------------------------------------------------------


@pytest.fixture
def seg_ctx(qtbot, ds):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.preview.panel_view import build_review_image_panel
    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, ds.out_dir)
    ctx.state.dataset.data_dir = ds.out_dir
    ctx.state.dataset.in_dir = ds.in_dir
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    build_review_image_panel(ctx, frame)
    ctx.state.channel.active_image_channel = "DAPI"
    ctx.state.preview.selected_well = "A01"
    return ctx


def _segmentation_mask(ctx) -> np.ndarray:
    """The label array Segmentation's painter receives for field 001 at the last frame of nucleus 2."""
    from review.features.image_browser.review_image import display_view as rr

    from domain.image_identity import normalize_tp

    # The page's combos hold the normalised tokens ("1", "1.5"), not the archive's ("001", "01h30m").
    rr.update_preview_ctx(ctx, "A01")
    ctx.widgets.get("_review_image_fov_menu").setCurrentText("1")
    rr.update_preview_ctx(ctx, "A01")
    ctx.widgets.get("_review_image_tp_menu").setCurrentText(normalize_tp(LAST))
    rr.refresh_review_image_ctx(ctx)
    label = ctx.runtime.review_image.label
    assert label is not None and getattr(label, "_mask_arr", None) is not None, (
        ctx.widgets.get("_review_image_status").text())
    return label._mask_arr


def test_segmentation_outlines_the_edited_mask_and_redraws_when_a_correction_is_saved(seg_ctx, ds):
    _with_tracking()
    original = _segmentation_mask(seg_ctx)
    assert _label_counts(original)[0] == 25 and _label_counts(original)[1] > 0
    _delete_nucleus_2(ds)
    edited = _segmentation_mask(seg_ctx)       # the same page, the same files: the cached frame is not served stale
    assert _label_counts(edited) == (0, _label_counts(original)[1])


def test_segmentation_draws_the_runs_own_mask_when_tracking_is_not_in_the_build(seg_ctx, ds):
    _without_tracking()
    _delete_nucleus_2(ds)
    assert _label_counts(_segmentation_mask(seg_ctx))[0] == 25


# --- Image Table --------------------------------------------------------------------------------------------


def _image_table_mask(ds):
    """What ``_compose_image_table_rgb`` is handed: the Image Table's loader on the real archive."""
    from review.data import frame_load
    from review.features.image_browser.image_table import image_compose

    ctx, cache = _data_ctx(ds), {}
    frame_load.load_frame_array(ctx, cache, "A01", "DAPI", LAST, FIELD)     # fills the well's mask inventory
    return image_compose._load_mask_array(ctx, cache, "A01", LAST, FIELD)


def _outline_pixels(mask) -> np.ndarray:
    from review.features.image_browser.image_table import image_compose

    rgb = image_compose._compose_image_table_rgb(
        np.zeros(mask.shape, dtype=np.float32), mask, lo=0, hi=1, cmap_name="", is_overlay=False,
        show_boundaries=True)
    return np.all(rgb == [255, 255, 255], axis=-1)


def test_the_image_table_draws_the_edited_outline(ds):
    _with_tracking()
    before = _image_table_mask(ds)
    assert _label_counts(before)[0] == 25
    nucleus_2 = before == 2
    assert _outline_pixels(before)[nucleus_2].any()
    _delete_nucleus_2(ds)
    after = _image_table_mask(ds)
    assert _label_counts(after) == (0, _label_counts(before)[1])
    outline = _outline_pixels(after)
    assert not outline[nucleus_2].any() and outline.any()      # the deleted cell has no outline, the others do


def test_the_image_table_draws_the_runs_own_outline_when_tracking_is_not_in_the_build(ds):
    _without_tracking()
    _delete_nucleus_2(ds)
    mask = _image_table_mask(ds)
    assert _label_counts(mask)[0] == 25 and _outline_pixels(mask)[mask == 2].any()


# --- Cell crops and the Cell Browser ------------------------------------------------------------------------


def test_the_cell_crop_cannot_locate_a_deleted_cell_and_says_so(ds):
    from review.data import cell_crop

    def crop():
        return cell_crop.load_cell(_data_ctx(ds), well="A01", fov=FIELD, tp=LAST, nucleus_id=2, channels=["DAPI"])

    _with_tracking()
    assert not crop().problem
    _delete_nucleus_2(ds)
    assert "Nucleus 2 is not in the segmentation mask" in (crop().problem or "")
    _without_tracking()
    assert not crop().problem


def test_the_cell_browser_cannot_cut_a_deleted_cell_and_cuts_it_without_the_feature(ds):
    from review.features.image_browser.cell_browser import worker

    desc = SimpleNamespace(well="A01", fov=FIELD, tp_token=LAST, nucleus_id="2")

    def cut():
        return worker.compose_cell_rgb(_data_ctx(ds), desc, ["DAPI"], True, {})

    _with_tracking()
    assert cut() is not None
    _delete_nucleus_2(ds)
    assert cut() is None
    _without_tracking()
    assert cut() is not None
