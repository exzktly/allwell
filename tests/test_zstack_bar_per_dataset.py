"""The Z bar is offered per dataset by all three single-frame viewers, and the shown field only sets its state.

Segmentation decided per dataset (``dataset_dims.dataset_has_stacks``); smFISH and the Playground decided per field
(``handling or depth > 1``), so a dataset of stacks showed the bar on one field and hid it on the next. Each viewer is driven
here through its real builder (``build_review_image_panel``, ``build_page(..., "smFISH")``, ``build_playground_tab``) on a
dataset the run recorded as 5-plane stacks: a field of one plane and a field whose member is missing both show a greyed bar
with its reason, and a dataset of 2-D images shows none.

The z block carries no ``handling`` on purpose: the old smFISH and Playground tests read ``handling`` or the field's own depth,
so a dataset recorded with a plane count but no handling hid the bar on a one-plane field and on a missing member, where the
per-dataset rule greys it.
"""

from __future__ import annotations

import io
import types
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

pytest.importorskip("PySide6")

from review.core.z_bar_view import NEEDS_IN_FOLDER, ONE_PLANE  # noqa: E402
from review.core.app_runtime import AppRuntime  # noqa: E402

STACKED = {"planes_total": 5}            # the dataset holds 5-plane stacks; the run recorded no handling


# ── Segmentation ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _segmentation(qtbot, tmp_path, *, block, depth=5, with_raw=True):
    from tests.test_zstack_segmentation import _World

    return _World(qtbot, tmp_path, block=block, depth=depth, with_raw=with_raw)


def test_segmentation_greys_the_bar_of_a_one_plane_field_of_a_stacked_dataset(qtbot, tmp_path):
    w = _segmentation(qtbot, tmp_path, block=STACKED, depth=1)
    assert w.bar.isVisible() and not w.bar.isEnabled() and w.bar.unavailable_reason() == ONE_PLANE


def test_segmentation_greys_the_bar_of_a_missing_member_of_a_stacked_dataset(qtbot, tmp_path):
    w = _segmentation(qtbot, tmp_path, block=STACKED, with_raw=False)
    assert w.bar.isVisible() and not w.bar.isEnabled() and w.bar.unavailable_reason() == NEEDS_IN_FOLDER


def test_segmentation_shows_no_bar_for_two_d_images(qtbot, tmp_path):
    assert _segmentation(qtbot, tmp_path, block=None, depth=1).bar.isHidden()


# ── smFISH ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _smfish(qtbot, tmp_path, block, *, stack=True):
    from tests.test_zstack_smfish import _page

    ctx = _page(qtbot, tmp_path, block, stack=stack)
    return ctx, ctx.widgets.get("_smfish_z_bar")


def test_smfish_greys_the_bar_of_a_one_plane_field_of_a_stacked_dataset(qtbot, tmp_path):
    _ctx, bar = _smfish(qtbot, tmp_path, STACKED, stack=False)
    assert bar.isVisible() and not bar.isEnabled() and bar.unavailable_reason() == ONE_PLANE


def test_smfish_greys_the_bar_of_a_missing_member_of_a_stacked_dataset(qtbot, tmp_path):
    from tests.test_zstack_smfish import _dataset

    out = _dataset(tmp_path, STACKED)
    (tmp_path / "in" / "A01.zip").unlink()
    from review.core.ui_helpers import refresh_empty_state_pages
    from review.features.smfish import tab_view
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "smFISH", out)
    ctx.state.dataset.in_dir = tmp_path / "in"
    ctx.state.selection.selected_wells = {"A01"}
    tab_view.smfish_sync_from_app(ctx)
    refresh_empty_state_pages(ctx.window)
    bar = ctx.widgets.get("_smfish_z_bar")
    assert bar.isVisible() and not bar.isEnabled() and bar.unavailable_reason() == NEEDS_IN_FOLDER


def test_smfish_shows_no_bar_for_two_d_images(qtbot, tmp_path):
    _ctx, bar = _smfish(qtbot, tmp_path, None, stack=False)
    assert bar.isHidden()


# ── the Playground ───────────────────────────────────────────────────────────────────────────────────────────────────────
H, W = 32, 32


def _playground_member(root: Path, pages: int) -> "object":
    from review.data import image_discovery as D

    data = np.arange(pages * H * W, dtype=np.uint16).reshape(pages, H, W) if pages > 1 else np.ones((H, W), np.uint16)
    buf = io.BytesIO()
    tifffile.imwrite(buf, data, photometric="minisblack")
    zp = root / "A01.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("A01_GFP_F001_0.tif", buf.getvalue())
    return D.ImgRef(zip_path=zp, zip_member="A01_GFP_F001_0.tif")


def _playground(tmp_path, monkeypatch, *, z, pages, member=True, ragged_first_image=False):
    """The real Playground tab (``build_playground_tab``) with a dataset frame addressed and refreshed through the page's own
    on-change; only the lookup of the member and the canvas painting are stubbed."""
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.core.dataset_state import DatasetState
    from review.core.image_view_state import ImageViewState
    from review.core.widget_registry import WidgetRegistry
    from review.data import frame_load
    from review.data import image_discovery as D
    from review.features.image_browser.playground import controller as C
    from review.features.image_browser.playground import tab_view as T
    from review.features.image_browser.playground import zbar_view
    from review.features.image_browser.playground.state import PlaygroundState
    from ui import theme

    D.invalidate_decode_cache()
    monkeypatch.setattr(T, "playground_repopulate_dropdowns", lambda *_a: None)
    monkeypatch.setattr(T, "render_playground_display", lambda *_a: None)
    monkeypatch.setattr(C, "render_playground_display", lambda *_a: None)
    monkeypatch.setattr(C, "_set_status", lambda *_a: None)
    monkeypatch.setattr(C, "_set_count", lambda *_a: None)
    monkeypatch.setattr(C, "show_canvas_message", lambda *_a: None)
    monkeypatch.setattr(C, "_load_mask_array", lambda *_a, **_k: None)
    state = types.SimpleNamespace(playground=PlaygroundState(), image_view=ImageViewState(), dataset=DatasetState())
    win = types.SimpleNamespace(_app_state=state)
    ctx = types.SimpleNamespace(window=win, widgets=WidgetRegistry(), state=state,
                                runtime=AppRuntime(store={}))
    win._ctx = ctx
    frame = QWidget()
    QHBoxLayout(frame)
    frame.setStyleSheet(theme.qss())
    T.build_playground_tab(ctx, frame)
    ref = _playground_member(tmp_path, pages)
    monkeypatch.setattr(frame_load, "load_well_channel",
                        lambda *_a, **_k: {("F001", "0"): ref} if member else {})
    state.dataset.data_dir = tmp_path
    state.dataset.pipeline_info = {"fluor_tokens": ["GFP"], **({"z": z} if z else {})}
    st = state.playground
    st.well, st.channel, st.timepoint, st.fov, st.source = "A01", "GFP", "0", "F001", "raw"
    if ragged_first_image:        # the dataset holds stacks because its first image (by name) does; the shown field is one page
        _ragged_archive(tmp_path / "in" / "A01.zip")
        state.dataset.in_dir = tmp_path / "in"
        state.dataset.well_paths = {"A01": tmp_path / "out"}
    C.playground_on_change(ctx)
    ctx._keep = frame
    return ctx, ctx.widgets.get(zbar_view.BAR_KEY)


def test_playground_greys_the_bar_of_a_one_plane_field_of_a_stacked_dataset(qapp, tmp_path, monkeypatch):
    ctx, bar = _playground(tmp_path, monkeypatch, z=STACKED, pages=1)
    assert ctx.state.playground.z_frame.stacks and not bar.isHidden()
    assert not bar.isEnabled() and bar.unavailable_reason() == ONE_PLANE


def test_playground_greys_the_bar_of_a_missing_member_of_a_stacked_dataset(qapp, tmp_path, monkeypatch):
    ctx, bar = _playground(tmp_path, monkeypatch, z=STACKED, pages=5, member=False)
    assert ctx.state.playground.z_frame.stacks and not bar.isHidden()
    assert not bar.isEnabled() and bar.unavailable_reason() == NEEDS_IN_FOLDER


def test_playground_shows_no_bar_for_two_d_images(qapp, tmp_path, monkeypatch):
    ctx, bar = _playground(tmp_path, monkeypatch, z=None, pages=1)
    assert not ctx.state.playground.z_frame.stacks and bar.isHidden()


def test_a_dataset_is_asked_once_and_the_answer_is_the_one_all_three_share(qtbot, tmp_path, monkeypatch):
    """The rule is one function, answered once per dataset on the state Segmentation already kept it on."""
    from review.data import dataset_dims

    ctx, _bar = _smfish(qtbot, tmp_path, STACKED)
    ctx.state.review_image.has_stacks = None
    asked = []
    real = dataset_dims.dataset_has_stacks
    monkeypatch.setattr(dataset_dims, "dataset_has_stacks", lambda c: asked.append(1) or real(c))
    assert dataset_dims.dataset_offers_z_bar(ctx) is True and dataset_dims.dataset_offers_z_bar(ctx) is True
    assert ctx.state.review_image.has_stacks is True and len(asked) == 1


# ── a dataset swap, in the order the load controller runs the hooks ──────────────────────────────────────────────────────
def _swap_dataset(ctx, root: Path, block, *, stack: bool) -> None:
    """Load another dataset into *ctx* as ``load_controller`` does: the data is swapped, the frame cache is invalidated (before
    any hook), then the ``on_dataset_loaded`` hooks run in declaration order, smFISH's before Image Browser's own reset."""
    from review.features import registry
    from review.features.image_browser.review_image import display_view
    from tests._minimal_shell import load_dataset
    from tests.test_zstack_smfish import _dataset

    out = _dataset(root, block, stack=stack)
    load_dataset(ctx, out)
    ctx.state.dataset.in_dir = root / "in"
    ctx.state.selection.selected_wells = {"A01"}
    display_view.invalidate_review_image_frame_cache(ctx)
    registry._loaded_smfish(ctx)
    registry._loaded_image_browser(ctx)


def test_smfish_hides_its_bar_when_a_dataset_of_stacks_is_swapped_for_two_d_images(qtbot, tmp_path):
    ctx, bar = _smfish(qtbot, tmp_path / "stacked", STACKED)
    assert bar.isVisible()
    _swap_dataset(ctx, tmp_path / "flat", None, stack=False)
    assert bar.isHidden(), "the previous dataset's has-stacks answer outlived the swap"


def test_smfish_shows_its_bar_when_two_d_images_are_swapped_for_a_dataset_of_stacks(qtbot, tmp_path):
    ctx, bar = _smfish(qtbot, tmp_path / "flat", None, stack=False)
    assert bar.isHidden()
    _swap_dataset(ctx, tmp_path / "stacked", STACKED, stack=True)
    assert bar.isVisible()


# ── a stacked dataset the run recorded no z block for ────────────────────────────────────────────────────────────────────
def _ragged_archive(path: Path) -> None:
    """``A01.zip`` whose first image by name holds 5 pages and whose field ``_1_`` holds one: an old dataset with no ``z``
    block, which holds stacks because its first image does."""
    def tif(arr):
        buf = io.BytesIO()
        tifffile.imwrite(buf, arr, photometric="minisblack")
        return buf.getvalue()

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("exp_mcherry_A01_0_24h.tif", tif(np.ones((5, 24, 32), np.uint16)))
        zf.writestr("exp_mcherry_A01_1_24h.tif", tif(np.ones((24, 32), np.uint16)))


def test_smfish_greys_the_bar_of_a_one_plane_field_of_a_dataset_with_no_handling_recorded(qtbot, tmp_path):
    """The dataset's sidecar has no ``z`` block, but ``read_pipeline_info`` (``review/domain/viewer_state.py``) gives every
    loaded dataset ``z = {"handling": None}``, so smFISH never sees a missing block: this is "no handling recorded". A truly
    absent block is the Playground's case below, whose context takes the sidecar as given."""
    from review.core.ui_helpers import refresh_empty_state_pages
    from review.features.smfish import tab_view
    from tests._minimal_shell import build_page
    from tests.test_zstack_smfish import _dataset

    out = _dataset(tmp_path, None, stack=False)
    _ragged_archive(tmp_path / "in" / "A01.zip")
    ctx, _window, _frame, _bands = build_page(qtbot, "smFISH", out)
    assert not ((ctx.state.dataset.pipeline_info or {}).get("z") or {}).get("handling")      # no handling recorded
    ctx.state.dataset.in_dir = tmp_path / "in"
    ctx.state.selection.selected_wells = {"A01"}
    tab_view.smfish_sync_from_app(ctx)
    refresh_empty_state_pages(ctx.window)
    bar = ctx.widgets.get("_smfish_z_bar")
    assert bar.isVisible() and not bar.isEnabled() and bar.unavailable_reason() == ONE_PLANE


def test_playground_greys_the_bar_of_a_one_plane_field_of_a_dataset_with_no_z_block_at_all(qapp, tmp_path, monkeypatch):
    ctx, bar = _playground(tmp_path, monkeypatch, z=None, pages=1, ragged_first_image=True)
    assert ctx.state.playground.z_frame.stacks and not bar.isHidden()
    assert not bar.isEnabled() and bar.unavailable_reason() == ONE_PLANE


# ── a z block the frame reader refuses ───────────────────────────────────────────────────────────────────────────────────
def test_segmentation_hides_its_bar_after_a_swap_to_a_dataset_whose_z_block_is_refused(qtbot, tmp_path):
    from tests.test_zstack_segmentation import PLANE_RUN

    w = _segmentation(qtbot, tmp_path, block=PLANE_RUN)
    assert w.bar.isVisible() and w.bar.isEnabled()
    w.ctx.state.dataset.pipeline_info = {"available_timepoints": ["0"],
                                         "z": {"handling": "sideways", "planes_total": 5}}   # a handling no reader knows: refused
    w.R.invalidate_review_image_frame_cache(w.ctx)
    w.refresh()
    assert w.bar.isHidden(), "the earlier dataset's usable bar outlived a z block the frame reader refuses"
