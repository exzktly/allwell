"""Row C2: a mask edit made in the track editor of a real ``ReviewApp`` reaches the other pages.

Full-app (the ``viewer_app`` fixture, auto-marked ``slow``): run it alone,
``scripts/test.sh tests/test_tracking_editor_app.py -m ""``.

The app loads the tracked dataset of ``tests/fixtures/tracked_dataset.py`` (``A01``, field ``001``, with its raw images), a person
chooses the Tracking page, opens the editor through the *Correct A01 · field 001 in All-Well…* action of its *Correct tracks* menu,
draws one cell with the editor's own *Draw* tool and its canvas at timepoint ``00h00m`` (a 8 x 4 rectangle at rows 50 to 53,
columns 50 to 57, clear of every cell the fixture draws there, that the editor labels 9), and closes the editor. What is asserted is
what the other pages hand their painters and say: Segmentation's label image and status line, the label image the Image Table draws
(and the outline pixels it paints from it) and its Generate status line, the Cell Browser's tile and count label, and the Tracking
page's Table. The 20 outline pixels are the perimeter of the rectangle, written out by hand (32 pixels less the 12 inside it).

The volume case is the same dataset written as five planes (acquisition planes ``CUT``), drawn on the first page, which is what the
Image Table's label image is (it ignores a saved plane edit and its Plane chip: ``test_the_image_table_outlines_follow_its_plane_chip_on_a_volume``).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import Qt

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from domain.image_identity import normalize_tp  # noqa: E402
from review.domain.z_view import ZView  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402
from tests.test_tracking_editor import _press_correct, _shown  # noqa: E402
from tests.test_tracking_editor_tools import _rect  # noqa: E402
from tests.test_tracking_viewer import write_recoverable_settings  # noqa: E402
from tests.test_zstack_tracking_film import _Driver, _mask_ref, _until  # noqa: E402

CUT = (1, 3, 5, 7, 9)
TP = "00h00m"
NOTICE = "Includes cells edited in the track editor (1 created; well A01)."
NEW = 9                                                   # the label the editor gives the drawn cell


def _rectangle() -> np.ndarray:
    """The pixels the drawn cell takes: rows 50 to 53, columns 50 to 57."""
    expected = np.zeros((64, 64), dtype=bool)
    expected[50:54, 50:58] = True
    return expected


def _perimeter() -> np.ndarray:
    """The rectangle's outline by hand: the 32 pixels less the 2 x 6 inside it."""
    expected = _rectangle()
    expected[51:53, 51:57] = False
    return expected


@pytest.fixture(autouse=True)
def _clean():
    from review.data import mask_source, track_store

    track_store.clear_memo()
    yield
    mask_source.clear_mask_source()
    track_store.clear_memo()


def _open_app(viewer_app, qtbot, tmp_path, volume: bool):
    """``(ctx, ds)``: the app with the dataset loaded, the Tracking page chosen and A01 collected."""
    from review.data.metric_labels import METRIC_KEY_TO_LABEL

    extra = {"pixel_size_um": 0.75, "depth": len(CUT), "z_step_um": 1.0, "plane_indices": CUT} if volume else {}
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, copies={}, with_images=True, **extra)
    if volume:
        path = ds.out_dir / "pipeline_info.json"
        info = json.loads(path.read_text())
        info["z"] = {"handling": "volume", "planes_total": len(CUT), "plane_indices": list(CUT)}
        path.write_text(json.dumps(info))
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
    for index in range(pages.count()):                                   # every sub-tab is built, as a person opening each would
        pages.setCurrentIndex(index)
        on_image_browser_subtab_changed(ctx, index)
    assert [pages.tabText(i) for i in range(pages.count())] == ["Image Table", "Segmentation", "Cell Browser", "Playground"]
    assert viewer_app._notebook.setCurrentByName("Tracking")
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    return ctx, ds


def _tracking_table(ctx) -> tuple[list[str], list[list[str]]]:
    from review.features.tracking import controller

    controller.set_view(ctx, "table")
    table = ctx.widgets.get("_tr_table")
    return ([table.horizontalHeaderItem(c).text() for c in range(table.columnCount())],
            [[table.item(r, c).text() for c in range(table.columnCount())] for r in range(table.rowCount())])


def _segmentation(ctx, plane: int | None) -> tuple[np.ndarray, str]:
    """The label image Segmentation hands its painter for field 001 at ``00h00m`` (at page *plane* of a volume), and its status line."""
    from review.features.image_browser.review_image import renderer as rr

    if plane is not None:
        ctx.state.image_view.z_view = ZView("plane", plane)
    ctx.state.channel.active_image_channel = "DAPI"
    ctx.state.preview.selected_well = "A01"
    rr.update_preview_ctx(ctx, "A01")
    ctx.widgets.get("_review_image_fov_menu").setCurrentText("1")
    rr.update_preview_ctx(ctx, "A01")
    ctx.widgets.get("_review_image_tp_menu").setCurrentText(normalize_tp(TP))
    rr.refresh_review_image_ctx(ctx)
    label = ctx.runtime.review_image.label
    status = ctx.widgets.get("_review_image_status").text()
    assert label is not None and getattr(label, "_mask_arr", None) is not None, status
    return np.array(label._mask_arr), status


def _image_table(ctx, monkeypatch, plane: int | None) -> tuple[np.ndarray, np.ndarray, str]:
    """``(label image, outline pixels, status)``: what Generate gives the Image Table's painter for the cell, the pixels it paints
    from it (white where it outlines), and its Generate status line."""
    from review.features.image_browser.image_table import controller as table_controller
    from review.features.image_browser.image_table import image_compose

    seen: list[np.ndarray] = []
    real = image_compose._load_mask_array
    monkeypatch.setattr(image_compose, "_load_mask_array", lambda *a, **k: (seen.append(real(*a, **k)), seen[-1])[1])
    said: list[str] = []
    monkeypatch.setattr(ctx.notify, "set_status", said.append)
    if plane is not None:
        ctx.state.image_table.fixed_vals["plane"] = f"plane:{plane}"
    ctx.state.image_table.channel_opts["DAPI"] = {"render": "raw", "boundary": True}
    ctx.runtime.image_table.cells = [[{"well": "A01", "chan": "DAPI", "tp": TP, "fov": "001"}]]
    table_controller.image_table_generate(ctx)
    generated = [line for line in said if line.startswith("Image Table: generated")]
    assert seen and generated, said
    mask = np.array(seen[-1])
    rgb = image_compose._compose_image_table_rgb(np.zeros(mask.shape, dtype=np.float32), mask, lo=0, hi=1, cmap_name="",
                                                 is_overlay=False, show_boundaries=True)
    return mask, np.all(rgb == [255, 255, 255], axis=-1), generated[-1]


def _cell_browser(ctx) -> tuple[np.ndarray | None, str]:
    """``(the tile the Cell Browser's worker composes for the drawn cell, its count label)``."""
    from review.features.image_browser.cell_browser import controller, worker

    desc = SimpleNamespace(well="A01", fov="001", tp_token=TP, nucleus_id=str(NEW), timepoint_h=0.0)
    state = ctx.runtime.cell_browser.state
    state.cells, state.n_matched, state.loaded = [desc], 1, 1
    controller._update_count(ctx)
    return worker.compose_cell_rgb(ctx, desc, ["DAPI"], True, {}), ctx.widgets.get("_cell_browser_count_label").text()


def _draw_and_close(qtbot, ctx, plane_page: int | None) -> None:
    """Open the editor from the Tracking page's *Correct tracks* menu, draw the rectangle with *Draw* and Enter, close the editor."""
    from review.data import mask_source

    editor = _press_correct(ctx)
    _shown(qtbot, editor, TP)
    if plane_page is not None:
        from review.data import volume_mask

        stack, _planes = volume_mask.edited_stack(ctx, _mask_ref(ctx, TP), "A01", "001", TP)
        editor.z_bar().set_view(ZView("plane", plane_page))
        _until(qtbot, lambda: editor.z().plane == CUT[plane_page] and editor.mask() is not None and np.array_equal(editor.mask(), stack[plane_page]),
               f"the editor does not show page {plane_page} (acquisition plane {CUT[plane_page]}) of the saved stack")
    driver = _Driver(qtbot, editor)
    driver.tool("Draw")
    for x, y in _rect(50, 50, 58, 54):
        driver.click(x, y)
    qtbot.keyClick(editor.canvas(), Qt.Key_Return)
    assert editor.message_text() == f"Added cell {NEW}."
    qtbot.waitUntil(lambda: mask_source.edit_notice(ctx) != "", timeout=20000)      # the projector's plan is built
    editor.close()
    assert not editor.isVisible()
    _until(qtbot, lambda: len(_tracking_table(ctx)[1]) == 10, "the Tracking page's Table still has no row for the drawn cell", timeout=20000)


@pytest.mark.parametrize("volume", [False, True], ids=["2d", "volume"])
def test_a_mask_edit_made_in_the_editor_reaches_every_page(viewer_app, qtbot, tmp_path, monkeypatch, volume):
    from review.data import mask_source

    TILES_NOTE = "\nTiles show each cell's centre plane." if volume else ""

    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, volume)
    page = 0 if volume else None
    before_seg, before_status = _segmentation(ctx, page)
    before_table, before_outline, before_generated = _image_table(ctx, monkeypatch, page)
    before_tile, before_count = _cell_browser(ctx)
    header, rows = _tracking_table(ctx)
    assert (header[-1], len(rows), mask_source.edit_notice(ctx)) == ("Planes" if volume else "Straightness", 9, "")
    assert not (before_seg == NEW).any() and not (before_table == NEW).any() and not before_outline[48:56, 48:60].any()
    assert "track editor" not in before_status and "track editor" not in before_generated
    assert before_tile is None and before_count == "Showing 1 / 1 cells" + TILES_NOTE

    _draw_and_close(qtbot, ctx, page)

    assert mask_source.edit_notice(ctx) == NOTICE
    seg, status = _segmentation(ctx, page)
    assert np.array_equal(seg == NEW, _rectangle()) and np.array_equal(seg * (seg != NEW), before_seg)
    assert status == f"{before_status}  ·  {NOTICE}"
    table, outline, generated = _image_table(ctx, monkeypatch, page)
    if not volume:                       # a volume's Image Table outlines are page 0 of the unedited stack: the test below
        assert np.array_equal(table == NEW, _rectangle()) and np.array_equal(table * (table != NEW), before_table)
        assert np.array_equal(outline & _rectangle(), _perimeter()) and int(outline.sum()) == int(before_outline.sum()) + 20
    assert generated == f"{before_generated} {NOTICE}"
    tile, count = _cell_browser(ctx)
    assert tile is not None and tile.shape == (32, 32, 3)
    assert int(((tile == [255, 255, 0]).all(axis=-1)).sum()) == 20                  # the outline, 20 pixels: the perimeter
    assert count == f"Showing 1 / 1 cells  ·  {NOTICE}" + TILES_NOTE
    header, rows = _tracking_table(ctx)
    assert header[-1] == "Corrected" and len(rows) == 10
    (row,) = [r for r in rows if r[-1] == "yes"]
    # the new cell is a track of its own, one frame long, at the first timepoint
    assert row == (["A01", "001", "5", "", "5", "0", "0.0", "0.0", "1", "first frame", "left the field", "", "", "0.0", "0.0", "", "2", "yes"]
                   if volume else
                   ["A01", "001", "5", "", "5", "0", "0.0", "0.0", "1", "first frame", "left the field", "", "", "0.0", "0.0", "", "yes"])


@pytest.mark.xfail(strict=True, reason="the Image Table's label image on a whole-volume run is page 0 of the unedited stack: "
                   "frame_load.load_mask_array reads it with no plane and image_compose._load_mask_array applies the corrections "
                   "with no plane_indices, so neither its Plane chip nor a saved plane edit reaches its outlines, while its Generate "
                   "line says it includes the edited cells")
def test_the_image_table_outlines_follow_its_plane_chip_on_a_volume(viewer_app, qtbot, tmp_path, monkeypatch):
    """A cell drawn on the second page of the stack is on the second page of the stack: the Image Table's Plane chip, set to that
    page, draws it, as Segmentation's Z bar does."""
    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, True)
    _draw_and_close(qtbot, ctx, 1)
    seg, _status = _segmentation(ctx, 1)
    assert np.array_equal(seg == NEW, _rectangle())
    table, _outline, _generated = _image_table(ctx, monkeypatch, 1)
    assert np.array_equal(table == NEW, _rectangle())
