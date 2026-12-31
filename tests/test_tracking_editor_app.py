"""Row C2: a mask edit made in the track editor of a real ``ReviewApp`` reaches the other pages, as those pages draw it.

Full-app (the ``viewer_app`` fixture, auto-marked ``slow``): run it alone,
``scripts/test.sh tests/test_tracking_editor_app.py -m ""``.

The app loads the tracked dataset of ``tests/fixtures/tracked_dataset.py`` (``A01``, field ``001``, with its raw images). Before the
edit a person opens each Image Browser page through its own control: Segmentation by choosing its sub-tab, the Image Table by laying
out its table and pressing *Generate*, the Cell Browser by ticking every timepoint and field and pressing *Generate*. A person then
chooses the Tracking page's Table, picks track 1's row, steps its viewer two frames on and presses the viewer's *Correct this track…*
(the editor must open at that frame, ``01h00m``, not at the field's first), steps the editor back to ``00h00m``, draws one cell with
the editor's own *Draw* tool (a 8 x 4 rectangle at rows 50 to 53, columns 50 to 57, clear of every cell the fixture draws there,
that the editor labels 9) and closes the editor. Nothing after that calls a page's refresh or render: each page is activated by its
sub-tab and what it drew is read. The perimeter of the rectangle is written out by hand (32 pixels less the 12 inside it, 20), and so
is where it lands in the Cell Browser's tile (the cell's box padded by 18 pixels and cut at the image's edge starts at row and column
32, so the perimeter is at rows 18 to 21 and columns 18 to 25 of the 32 x 32 tile). Choosing track 1 also makes its cell the app's
focused cell, so Segmentation rings that cell in the focused colour and names it in its status line.

The volume case is the same dataset written as five planes (acquisition planes ``CUT``), drawn on page 1: not the first page, and not the
centre plane (page 2) that a page shown with no Z choice is on.
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from review.domain.z_view import ZView  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402
from tests.test_tracking_editor import _shown  # noqa: E402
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


def _track_one_outline() -> np.ndarray:
    """The outline of track 1's nucleus at ``00h00m`` by hand: the fixture's 5 x 5 square at rows and columns 6 to 10, less its inside."""
    expected = np.zeros((64, 64), dtype=bool)
    expected[6:11, 6:11] = True
    expected[7:10, 7:10] = False
    return expected


@pytest.fixture(autouse=True)
def _clean():
    from review.data import mask_source, track_store

    track_store.clear_memo()
    yield
    mask_source.clear_mask_source()
    track_store.clear_memo()


def _open_app(viewer_app, qtbot, tmp_path, volume: bool):
    """``(ctx, ds)``: the app with the dataset loaded, every Image Browser sub-tab built by choosing it, the Tracking page chosen and
    A01 collected."""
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
    for name in ("Image Table", "Segmentation", "Cell Browser", "Playground"):        # each page built, as a person opening each would
        _page(ctx, name)
    assert viewer_app._notebook.setCurrentByName("Tracking")
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    return ctx, ds


def _page(ctx, name: str) -> None:
    """Choose the Image Browser page and its sub-tab *name*, as a person does: the sub-tab's own handler draws what it draws."""
    assert ctx.window._notebook.setCurrentByName("Image Browser")
    pages = ctx.runtime.image_browser.subtabs
    pages.setCurrentIndex([pages.tabText(i) for i in range(pages.count())].index(name))
    assert ctx.runtime.image_browser.built.get(name)


def _tracking_table(ctx) -> tuple[list[str], list[list[str]]]:
    """The header and the rows of the Tracking page's Table, after choosing *Table* in the page's own view bar."""
    from review.features.tracking.state import VIEWS

    ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index("table"))
    table = ctx.widgets.get("_tr_table")
    return ([table.horizontalHeaderItem(c).text() for c in range(table.columnCount())],
            [[table.item(r, c).text() for c in range(table.columnCount())] for r in range(table.rowCount())])


class _Pages:
    """What each Image Browser page drew, kept from the moment it was drawn: the pictures the Image Table composed for its cell
    (``cell_display_rgb``'s own return), the tiles the Cell Browser's worker handed it (``make_cell_thumb``'s ``rgb``), and the
    status lines the app wrote. Nothing here draws; it only keeps what the app's own drawing produced."""

    def __init__(self, monkeypatch, ctx) -> None:
        from review.features.image_browser.cell_browser import controller as cell_browser
        from review.features.image_browser.image_table import controller as image_table

        self.ctx = ctx
        self.table_pictures: list[np.ndarray] = []
        self.tiles: list[tuple] = []
        self.said: list[str] = []
        compose, thumb = image_table.cell_display_rgb, cell_browser.make_cell_thumb

        def composed(*args):
            rgb = compose(*args)
            self.table_pictures.append(None if rgb is None else np.array(rgb))
            return rgb

        def tile(ctx_, rgb, desc, *rest):
            self.tiles.append((desc, None if rgb is None else np.array(rgb)))
            return thumb(ctx_, rgb, desc, *rest)

        real_status = ctx.notify.set_status

        def status(text, *a, **k):
            self.said.append(text)
            return real_status(text, *a, **k)

        monkeypatch.setattr(image_table, "cell_display_rgb", composed)
        monkeypatch.setattr(cell_browser, "make_cell_thumb", tile)
        monkeypatch.setattr(ctx.notify, "set_status", status)

    def table_grid_png(self) -> bytes:
        """The bytes of the first picture in the Image Table's grid, as the grid paints it."""
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtWidgets import QLabel

        labels = self.ctx.runtime.image_table.render_grid.parentWidget().findChildren(QLabel)
        pixmaps = [lb.pixmap() for lb in labels if lb is not None and lb.pixmap() is not None and not lb.pixmap().isNull()]
        assert pixmaps, "the grid holds no picture"
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        pixmaps[0].toImage().save(buf, "PNG")
        return bytes(data)


def _segmentation(qtbot, ctx, page: int | None) -> tuple[np.ndarray, str]:
    """Choose Segmentation. A volume's Z bar is stepped with its own buttons to *page*. ``(the boundary-coloured pixels of the picture
    it painted, its status line)``."""
    _page(ctx, "Segmentation")
    if page is not None:
        bar = ctx.widgets.get("_review_image_z_bar")
        for _ in range(len(CUT)):
            if bar.view() == ZView("plane", page):
                break
            button = bar.scrubber.forward_button if bar.view().kind != "plane" or bar.view().plane_index < page else bar.scrubber.back_button
            QTest.mouseClick(button, Qt.LeftButton)
        assert bar.view() == ZView("plane", page)
        bar.flush()                                                           # the bar's own debounce: the step is committed now
        _until(qtbot, lambda: not ctx.state.review_image.z_bridges, "the plane Segmentation steps to was not drawn")      # a step draws when its plane lands
    rgb = ctx.runtime.review_image.base_rgb
    status = ctx.widgets.get("_review_image_status").text()
    assert rgb is not None and rgb.shape[:2] == (64, 64), status
    return np.all(rgb == np.asarray(ctx.state.review_image.boundary_color, dtype=np.uint8), axis=-1), status


def _image_table(ctx, pages: _Pages, page: int | None, *, generate: bool) -> tuple[np.ndarray, str]:
    """Choose the Image Table; with *generate* lay its table out (DAPI raw with boundaries, one column per timepoint, ``00h00m`` only,
    the Plane chip at *page* of a volume) and press its *Generate*. ``(the white pixels of the picture it composed last, the status
    line Generate wrote last)``."""
    from review.features.image_browser.image_table.build_layout import image_table_apply_spec
    from review.features.image_browser.image_table.state import Axis, ChannelSpec, TableSpec

    _page(ctx, "Image Table")
    if generate:
        ctx.state.image_table.active_wells = {"A01"}
        image_table_apply_spec(ctx, TableSpec(rows=Axis(None, [ChannelSpec(channel="DAPI", render="raw", boundary=True)]),
                                              cols=Axis("timepoint"), filters={"timepoint": {TP}},
                                              fixed={"plane": f"plane:{page}"} if page is not None else {}), render=False)
        QTest.mouseClick(ctx.widgets.get("_image_table_generate_btn"), Qt.LeftButton)
    assert pages.table_pictures and pages.table_pictures[-1] is not None
    generated = [line for line in pages.said if line.startswith("Image Table: generated")]
    assert generated, pages.said
    return np.all(pages.table_pictures[-1] == [255, 255, 255], axis=-1), generated[-1]


def _cell_browser_generate(qtbot, ctx, shown: int) -> None:
    """Press the Cell Browser's *Generate* and wait until *shown* tiles of the new gallery are in its grid."""
    st = ctx.runtime.cell_browser.state
    QTest.mouseClick(ctx.widgets.get("_cell_browser_generate_btn"), Qt.LeftButton)
    _until(qtbot, lambda: ctx.runtime.cell_browser.grid.count() == shown and not st.loading_page,
           f"the Cell Browser's grid did not fill with {shown} tiles", timeout=20000)


def _cell_browser_open(qtbot, ctx) -> str:
    """Choose the Cell Browser, tick every timepoint and every field in its own pickers and press *Generate*. Its count label."""
    from review.core.inspector_pages import pickers_of

    _page(ctx, "Cell Browser")
    cb = ctx.runtime.cell_browser
    for button, key in ((cb.tp_button, "cell_browser/timepoints"), (cb.fov_button, "cell_browser/fovs")):
        QTest.mouseClick(button, Qt.LeftButton)
        pickers_of(button)[key].all_button.click()
    _cell_browser_generate(qtbot, ctx, 50)
    return ctx.widgets.get("_cell_browser_count_label").text()


def _edit_in_all_well(qtbot, ctx, volume: bool, page: int | None) -> None:
    """The Tracking page's Table: pick track 1's row, step the viewer it opens two frames on and press its *Correct this track…*; the editor
    opens at that frame. Step the editor back to ``00h00m``, draw the rectangle with *Draw* and Enter on *page* of a volume, close it."""
    from review.data import mask_source
    header, rows = _tracking_table(ctx)
    table = ctx.widgets.get("_tr_table")
    row = [r[header.index("Track")] for r in rows].index("1")
    QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=table.visualItemRect(table.item(row, 0)).center())
    assert ctx.state.feature_slice("tracking").focus == ("A01", 1)
    viewer = ctx.widgets.get("_tr_viewer")
    _until(qtbot, lambda: viewer.loaded_count() == 12, "the viewer did not read track 1's twelve frames", timeout=20000)
    assert viewer.current_timepoint() == TP
    for _ in range(2):
        QTest.mouseClick(viewer._fwd_btn, Qt.LeftButton)
    assert viewer.current_timepoint() == "01h00m"
    entry = ctx.widgets.get("_tr_viewer_edit_btn")
    assert entry.text() == "Correct this track…" and entry.isEnabled()
    QTest.mouseClick(entry, Qt.LeftButton)
    editor = ctx.widgets.get("_tr_editor")
    _shown(qtbot, editor, "01h00m")
    assert (editor.well, editor.fov, editor.position(), editor.position_text()) == ("A01", "001", 2, "01h00m · 3 / 12")
    for _ in range(2):
        QTest.mouseClick(editor.frame_bar().back_button, Qt.LeftButton)
    _shown(qtbot, editor, TP)
    if page is not None:
        from review.data import volume_mask

        stack, _planes = volume_mask.edited_stack(ctx, _mask_ref(ctx, TP), "A01", "001", TP)
        editor.z_bar().set_view(ZView("plane", page))
        _until(qtbot, lambda: editor.z().plane == CUT[page] and editor.mask() is not None and np.array_equal(editor.mask(), stack[page]),
               f"the editor does not show page {page} (acquisition plane {CUT[page]}) of the saved stack")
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
    page = 1 if volume else None

    ctx, _ds = _open_app(viewer_app, qtbot, tmp_path, volume)
    pages = _Pages(monkeypatch, ctx)

    # before the edit: every page opened through its own control
    before_seg, before_status = _segmentation(qtbot, ctx, page)
    before_table, before_generated = _image_table(ctx, pages, page, generate=True)
    before_grid = pages.table_grid_png()
    before_count = _cell_browser_open(qtbot, ctx)
    header, rows = _tracking_table(ctx)
    assert (header[-1], len(rows), mask_source.edit_notice(ctx)) == ("Planes" if volume else "Straightness", 9, "")
    assert not before_seg[48:56, 48:60].any() and not before_table[48:56, 48:60].any()
    assert "track editor" not in before_status and "track editor" not in before_generated
    assert before_count == "Showing 50 / 50 cells" + TILES_NOTE
    assert not [d for d, _rgb in pages.tiles if d.nucleus_id == str(NEW) and d.tp_token == TP]

    composed_before = len(pages.tiles)
    assert ctx.window._notebook.setCurrentByName("Tracking")
    _edit_in_all_well(qtbot, ctx, volume, page)
    assert mask_source.edit_notice(ctx) == NOTICE

    # after it: each page is activated by its sub-tab, and what it drew is read; nothing refreshes or renders for it
    seg, status = _segmentation(qtbot, ctx, page)
    # The drawn cell's outline is added. The only outline that leaves the boundary colour is track 1's at this frame: choosing the
    # track made that cell the app's one focused cell, which Segmentation rings in the focused colour
    assert np.array_equal(seg & ~before_seg, _perimeter())
    assert np.array_equal(before_seg & ~seg, _track_one_outline())
    assert np.all(ctx.runtime.review_image.base_rgb[_track_one_outline()] == ctx.state.review_image.selected_color)
    assert status == f"{before_status}  ·  highlighted nucleus 1  ·  {NOTICE}"

    drawn_before = len(pages.table_pictures)
    table, generated = _image_table(ctx, pages, page, generate=False)
    assert len(pages.table_pictures) == drawn_before + 1                      # the activation drew the grid once
    assert pages.table_pictures[-1].shape == (64, 64, 3)
    assert np.array_equal(table & ~before_table, _perimeter()) and np.array_equal(table & before_table, before_table)
    assert generated == f"{before_generated} {NOTICE}"
    assert pages.table_grid_png() != before_grid                              # and the grid holds the new picture

    _page(ctx, "Cell Browser")                                                # the count says so before anything is pressed
    # The editor's save collects the open gallery again (``controller.redraw_outlines``, with the last Generate's criteria), so the created
    # cell is listed at once: 50 tiles stay loaded, of 51 cells. Nothing is pressed for it, and a Generate later changes neither number.
    _until(qtbot, lambda: len(pages.tiles) == composed_before + 50 and not ctx.runtime.cell_browser.state.loading_page,
           "the Cell Browser's 50 loaded tiles were not composed again after the save", timeout=20000)
    assert [d.nucleus_id for d, _rgb in pages.tiles[-50:]] == [d.nucleus_id for d, _rgb in pages.tiles[composed_before - 50:composed_before]]
    assert len(ctx.runtime.cell_browser.state.cells) == 51
    assert ctx.widgets.get("_cell_browser_count_label").text() == f"Showing 50 / 51 cells  ·  {NOTICE}" + TILES_NOTE
    _cell_browser_generate(qtbot, ctx, 50)                             # a Generate collects it afresh: the created cell is still the 51st
    assert ctx.widgets.get("_cell_browser_count_label").text() == f"Showing 50 / 51 cells  ·  {NOTICE}" + TILES_NOTE
    QTest.mouseClick(ctx.widgets.get("_cell_browser_load_more_btn"), Qt.LeftButton)
    _until(qtbot, lambda: ctx.runtime.cell_browser.grid.count() == 51 and not ctx.runtime.cell_browser.state.loading_page,
           "the Cell Browser's second page did not load", timeout=20000)
    assert ctx.widgets.get("_cell_browser_count_label").text() == f"Showing 51 / 51 cells  ·  {NOTICE}" + TILES_NOTE
    (created,) = [(d, rgb) for d, rgb in pages.tiles[-51:] if d.nucleus_id == str(NEW) and d.tp_token == TP]
    desc, tile = created
    assert (desc.well, desc.fov, desc.row_idx) == ("A01", "1", 50) and tile is not None and tile.shape == (32, 32, 3)
    ink = np.all(tile == [255, 255, 0], axis=-1)
    expected = np.zeros((32, 32), dtype=bool)
    expected[18:22, 18:26] = True                                            # the cell's box, 50 to 53 by 50 to 57, padded by 18 and cut at 64
    expected[19:21, 19:25] = False
    if not volume:                                                           # a neighbouring cell's own 5 x 5 pixels of the picture, solid and not an
        expected[6:11, 6:11] = True                                          # outline, are yellow where both channels are full: the volume's planes are dimmer
    assert np.array_equal(ink, expected)

    _page(ctx, "Playground")
    assert ctx.window._notebook.setCurrentByName("Tracking")
    header, rows = _tracking_table(ctx)
    assert header[-1] == "Corrected" and len(rows) == 10
    (row,) = [r for r in rows if r[-1] == "yes"]
    # the new cell is a track of its own, one frame long, at the first timepoint (on a volume, on page 1: acquisition index 3, plane 4)
    assert row == (["A01", "001", "5", "", "5", "0", "0.0", "0.0", "1", "first frame", "left the field", "", "", "0.0", "0.0", "", "4", "yes"]
                   if volume else
                   ["A01", "001", "5", "", "5", "0", "0.0", "0.0", "1", "first frame", "left the field", "", "", "0.0", "0.0", "", "yes"])
