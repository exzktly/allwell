"""K8: the film and the mask editor on a whole-volume run: a plane by default, projections look-only.

The dataset is ``tests/fixtures/tracked_dataset.py``'s volume variant (K11) written with its raw stacks (``with_images``) and the
``z`` block a whole-volume run puts in ``pipeline_info.json`` (the fixture writes none). Its raw and corrected images hold
``100 + 10 * page`` on the background and ``1000 + 100 * i + 10 * page`` on a cell (``i`` the timepoint index, ``page`` the stack
position), so the page a frame was read from is the number in its pixels. ``UNEVEN`` holds acquisition planes 0, 1, 2, 5 and 9 of
ten: the middle of the planes *measured* is acquisition plane 2 (page 2), where the middle of the ten acquired planes (5) is a
different, held page 3, so a default that took ``depth // 2`` of the acquisition would read page 3 and be seen.

Every test enters through the page's real builder (``build_page``), and what is asserted is what reached the picture: the pixels the
film read, the ``dashed`` flag and ink of the painted frame, the saved operation and the effective stack.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("tifffile")

from PySide6.QtCore import QPointF, Qt  # noqa: E402

from review.data import effective_mask, track_store, volume_mask  # noqa: E402
from review.domain.z_view import ZView  # noqa: E402
from review.features.tracking import controller, viewer_view  # noqa: E402
from review.features.tracking.z_note_compute import PROJECTION_EDIT  # noqa: E402
from tests._repo_scan import python_sources  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset, timepoint_token  # noqa: E402
from tests.test_tracking_editor import _press_correct, _shown  # noqa: E402
from tests.test_tracking_viewer import _focus, write_recoverable_settings  # noqa: E402
from tests.test_tracking_editor_tools import _draw, _rect  # noqa: E402

UNEVEN = (0, 1, 2, 5, 9)        # page 2 (acquisition plane 2) is the middle of the planes measured; 5 is the middle of the ten
CUT = (1, 3, 5, 7, 9)           # a Subset-cut run: acquisition plane 5 is page 2
THE_REMOVED_SENTENCE = "Tracked runs measure a projection."


@pytest.fixture(autouse=True)
def clean_memo():
    track_store.clear_memo()
    yield
    track_store.clear_memo()


@pytest.fixture(autouse=True)
def desk():
    from PySide6.QtCore import QRect

    from core import phone_layout
    from tests._screens import FakeScreen

    phone_layout.set_on(False)
    with FakeScreen(QRect(0, 0, 1440, 900)):
        yield
    phone_layout.set_on(False)


def _drop_label_page(archive: Path, page: int) -> None:
    """Rewrite every label stack of *archive* without its page *page* (the run measured one plane fewer than the raw stack holds)."""
    from pipeline.zstack import write_stack

    with zipfile.ZipFile(archive) as zf:
        members = {name: zf.read(name) for name in zf.namelist()}
    for name in [n for n in members if n.endswith("_labels.tif")]:
        stack, planes = effective_mask.read_label_stack(archive, name)
        keep = [i for i in range(stack.shape[0]) if i != page]
        buffer = io.BytesIO()
        write_stack(buffer, stack[keep], z_step_um=1.0, plane_indices=[planes[i] for i in keep])
        members[name] = buffer.getvalue()
    with zipfile.ZipFile(archive, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)


def _open_volume(qtbot, tmp_path, plane_indices=UNEVEN, drop_label_page=None):
    """``(ctx, dataset)``: the Tracking page built on a whole-volume dataset holding *plane_indices* of ten acquired planes."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from tests._minimal_shell import build_page

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=True,
                               pixel_size_um=0.75, depth=len(plane_indices), z_step_um=1.0, plane_indices=plane_indices)
    path = ds.out_dir / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["z"] = {"handling": "volume", "planes_total": 10, "plane_indices": list(plane_indices)}
    path.write_text(json.dumps(info))
    if drop_label_page is not None:
        _drop_label_page(ds.out_dir / "A01_out.zip", drop_label_page)
    write_recoverable_settings(ds.out_dir)
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    ctx.state.dataset.in_dir = ds.in_dir
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric, st.min_steps = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"], 0
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    return ctx, ds


def _cell_values(viewer) -> dict[int, float]:
    """``{timepoint index: the brightest pixel of the crop the film read}`` for every frame loaded."""
    return {viewer._frames[i].index: float(v.crop.max()) for i, v in viewer._loaded.items() if v.crop is not None}


def test_the_film_opens_on_the_middle_measured_plane(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    values = _cell_values(viewer)
    assert values == {i: 1000.0 + 100 * i + 10 * 2 for i in (4, 5, 6, 7)}      # page 2: the middle of (0, 1, 2, 5, 9), not page 3
    assert ctx.state.image_view.z_view == ZView("plane", 2)
    assert viewer.z_bar().view() == ZView("plane", 2) and viewer.z_bar().isVisibleTo(viewer)


def test_an_unmeasured_plane_shows_its_image_with_no_outlines(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path, drop_label_page=3)                # the labels lack acquisition plane 5, the raw holds it
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert all(v.mask_crop is not None and v.mask_crop.any() for v in viewer._loaded.values())      # plane 2: measured, outlined
    viewer.z_bar().set_view(ZView("plane", 3))                                  # page 3 of the raw: acquisition plane 5
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4 and set(_cell_values(viewer).values()) == {1000.0 + 100 * i + 30 for i in (4, 5, 6, 7)},
                    timeout=10000)
    assert all(v.mask_crop is not None and not v.mask_crop.any() for v in viewer._loaded.values())   # an image, no outline at all
    assert not any(v.dashed for v in viewer._loaded.values())


def test_a_projection_draws_dashed_footprints_and_the_editor_disables_its_mask_tools(qtbot, tmp_path, monkeypatch):
    ctx, _ds = _open_volume(qtbot, tmp_path)
    painted: list[tuple[bool, np.ndarray]] = []
    real = viewer_view._paint

    def spy(frame, crop, mask_crop, window, *state, **kw):
        image = real(frame, crop, mask_crop, window, *state, **kw)
        dashed = kw.get("dashed", state[2] if len(state) > 2 else False)
        painted.append((bool(dashed), image))
        return image

    monkeypatch.setattr(viewer_view, "_paint", spy)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)

    def ink_pixels(image) -> int:
        arr = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())[:, : image.width() * 3]
        rgb = arr.reshape(image.height(), image.width(), 3).astype(int)
        return int((np.abs(rgb[..., 0] - rgb[..., 1]) + np.abs(rgb[..., 1] - rgb[..., 2]) > 30).sum())

    solid = max(ink_pixels(image) for dashed, image in painted if not dashed)
    painted.clear()
    viewer.z_bar().set_view(ZView("max"))
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4 and all(v.dashed for v in viewer._loaded.values()), timeout=10000)
    qtbot.waitUntil(lambda: any(d for d, _i in painted), timeout=10000)
    dashed_ink = max(ink_pixels(image) for dashed, image in painted if dashed)
    assert 0 < dashed_ink < solid                                              # drawn, and on fewer pixels than the solid outline
    editor = _press_correct(ctx)
    _shown(qtbot, editor, timepoint_token(0))
    qtbot.waitUntil(lambda: editor.projection() and editor.tools().mask_reason == PROJECTION_EDIT, timeout=10000)
    assert editor.tools().mask_reason == "Edit masks on a plane, in Image Browser \u25b8 Segmentation."
    assert not editor.tools().button("Draw").isEnabled() and editor.tools().button("Draw").toolTip() == PROJECTION_EDIT
    assert editor.tools().button("Cut").isEnabled()                            # the link tools stay: a track is not a plane's


def test_an_edit_on_plane_5_changes_plane_5_of_the_effective_stack_only(qtbot, tmp_path):
    ctx, ds = _open_volume(qtbot, tmp_path, plane_indices=CUT)
    editor = _press_correct(ctx)
    tp = timepoint_token(5)
    _shown(qtbot, editor, timepoint_token(0))
    editor.z_bar().set_view(ZView("plane", 2))                                  # acquisition plane 5 of (1, 3, 5, 7, 9)
    qtbot.waitUntil(lambda: editor.z().plane == 5, timeout=10000)
    editor.set_position(5)
    _shown(qtbot, editor, tp)
    ref = _mask_ref(ctx, tp)
    before, planes = volume_mask.edited_stack(ctx, ref, "A01", "001", tp)
    assert planes == CUT and before[:, 50:58, 50:58].max() == 0
    page = _Driver(qtbot, editor)
    _draw(page, _rect(50, 50, 58, 54))
    qtbot.keyClick(editor.canvas(), Qt.Key_Return)
    ops = json.loads((ds.out_dir / "tracks" / "A01_mask_corrections.json").read_text())["ops"]
    (op,) = ops
    assert (op["op"], op["timepoint"], op["plane_index"]) == ("add", tp, 5)
    after, _ = volume_mask.edited_stack(ctx, ref, "A01", "001", tp)
    changed = [p for p in range(after.shape[0]) if not np.array_equal(after[p], before[p])]
    assert changed == [CUT.index(5)]
    assert (after[CUT.index(5)] == op["label"]).sum() == 8 * 4


def _mask_ref(ctx, tp):
    from review.data import frame_load

    cache: dict = {}
    frame_load.load_well_channel(ctx, cache, "A01", "gfp")
    return frame_load.mask_ref(cache, "A01", tp, "001")


class _Driver:
    """The editor, driven the way ``tests/test_tracking_editor_tools.py``'s ``Page`` drives it (``_draw`` wants these three)."""

    def __init__(self, qtbot, editor) -> None:
        self.qtbot, self.editor, self.canvas = qtbot, editor, editor.canvas()
        self.tools = editor.tools()

    def at(self, x, y):
        return self.canvas.mapFromScene(QPointF(x, y))

    def click(self, x, y) -> None:
        self.qtbot.mouseClick(self.canvas.viewport(), Qt.LeftButton, pos=self.at(x, y))

    def tool(self, name: str) -> None:
        self.qtbot.mouseClick(self.tools.button(name), Qt.LeftButton)


def test_the_z_bars_real_control_changes_the_frame_the_film_draws(qtbot, tmp_path):
    ctx, _ds = _open_volume(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    before = _cell_values(viewer)
    bar = viewer.z_bar()
    qtbot.keyClick(viewer, Qt.Key_Period)                                      # the bar's own key: one plane on (page 3)
    qtbot.waitUntil(lambda: bar.view() == ZView("plane", 3), timeout=5000)
    bar.flush()
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4 and _cell_values(viewer) != before, timeout=10000)
    assert _cell_values(viewer) == {i: 1000.0 + 100 * i + 30 for i in (4, 5, 6, 7)}      # page 3's pixels
    assert ctx.state.image_view.z_view == ZView("plane", 3)


# ── the removed sentence ────────────────────────────────────────────────────────────────────────────────────


def files_saying(sentence: str, files) -> list[str]:
    """The files of *files* whose text holds *sentence*, by name."""
    return [Path(f).name for f in files if sentence in Path(f).read_text(encoding="utf-8")]


def test_the_sentence_that_tracked_runs_measure_a_projection_is_in_no_source_file():
    """A run of the tracker no longer measures a projection (K7), so no page says it does."""
    assert files_saying(THE_REMOVED_SENTENCE, python_sources()) == []
