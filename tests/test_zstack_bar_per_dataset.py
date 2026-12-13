"""H12 (Q91): the Z bar is offered per dataset by all three single-frame viewers, and the shown field only sets its state.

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
def _smfish(qtbot, tmp_path, block, *, stack=True, member=True):
    from tests.test_zstack_smfish import _page

    if not member:
        (tmp_path / "in").mkdir(parents=True, exist_ok=True)
        (tmp_path / "in" / "A01.zip").unlink(missing_ok=True)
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


def _playground(tmp_path, monkeypatch, *, z, pages, member=True):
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
                                runtime=types.SimpleNamespace(playground=types.SimpleNamespace()))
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
