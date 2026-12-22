"""*Tiles show*: Centre plane (the default), Planes strip and Side view, through the real loader and the real Cell Browser page.

A whole-volume field on disk (``tests/test_zstack_cell_crop._World``): 11 planes, plane *k* of the raw stack holds ``10 * k`` inside
every cell, so a square that repeats another plane, or reads page 0, or numbers its pages 1..n, cannot give the value or the number
asserted. Cell 7 is on planes 4 to 8, cell 3 on planes 4 to 6, cell 1 (the gap world) on planes 3 and 7 only; a strided world keeps
planes 0, 2, 4 .. 10 so a square's number is the acquisition's and not its page's.
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tifffile")

from review.data import frame_load  # noqa: E402
from review.features.image_browser.cell_browser import _tiles_load as tl  # noqa: E402
from review.features.image_browser.cell_browser import controller as C  # noqa: E402
from review.features.image_browser.cell_browser import tiles_compute as tc  # noqa: E402
from review.features.image_browser.cell_browser import worker  # noqa: E402
from review.features.image_browser.cell_browser.collect import CellDescriptor  # noqa: E402
from tests.test_zstack_cell_crop import (  # noqa: E402,F401  (the fixtures are this file's too)
    LOW, SHAPED, _fields, _gap_world, _leave_the_process_wide_caches_empty, _World, world,
)

LUT = {"gfp": (0.0, 255.0)}


def _strip(w, nid, **kw):
    return tl.compose_cell_strip(w.ctx, w.descriptor(nid), ["gfp"], False, {}, lut_by_channel=LUT, **kw)


def _green(sq) -> int:
    """The brightest green of a square, outline pixels (yellow) set aside."""
    rgb = sq.rgb
    yellow = (rgb[..., 0] == 255) & (rgb[..., 1] == 255) & (rgb[..., 2] == 0)
    return int(rgb[~yellow][..., 1].max())


def test_a_strip_square_is_its_own_plane_not_the_centre_repeated(world):
    tile = _strip(world, SHAPED)
    # Planes 3 to 9 (cell 7 is on 4 to 8): numbers 4 to 10, one value each. Rules out a strip of the centre plane repeated (60 in
    # every square) and one that reads page 0 (0).
    assert [sq.number for sq in tile.squares] == [4, 5, 6, 7, 8, 9, 10]
    assert [_green(sq) for sq in tile.squares] == [30, 40, 50, 60, 70, 80, 90]
    assert [sq.kind for sq in tile.squares] == [tc.FLANK] + [tc.OCCUPIED] * 5 + [tc.FLANK]
    assert [sq.centre for sq in tile.squares] == [False, False, False, True, False, False, False]
    assert tile.header == "A01 · f1 · cell 7 · planes 4–10"


def test_every_square_has_the_same_box_the_cell_in_frame_on_all_of_them(world):
    tile = _strip(world, SHAPED)
    assert len({sq.rgb.shape for sq in tile.squares}) == 1
    assert world.ctx.state.dataset.pipeline_info["z"]["handling"] == "volume"


def test_two_cells_of_one_field_each_get_their_own_planes(world):
    cache: dict = {}
    seven = tl.compose_cell_strip(world.ctx, world.descriptor(SHAPED), ["gfp"], False, cache, lut_by_channel=LUT)
    three = tl.compose_cell_strip(world.ctx, world.descriptor(LOW), ["gfp"], False, cache, lut_by_channel=LUT)
    assert [sq.number for sq in three.squares] == [4, 5, 6, 7, 8]       # planes 3 to 7: cell 3 is on 4 to 6
    assert [sq.number for sq in seven.squares] == [4, 5, 6, 7, 8, 9, 10]


def test_a_plane_the_cell_skips_is_in_the_strip_and_marked(tmp_path, monkeypatch):
    w = _gap_world(tmp_path, monkeypatch)          # cell 1 on planes 3 and 7 only (numbers 4 and 8)
    tile = _strip(w, 1)
    assert [(sq.number, sq.kind) for sq in tile.squares] == [
        (3, tc.FLANK), (4, tc.OCCUPIED), (5, tc.SKIPPED), (6, tc.SKIPPED), (7, tc.SKIPPED), (8, tc.OCCUPIED), (9, tc.FLANK)]
    assert [_green(sq) for sq in tile.squares] == [20, 30, 40, 50, 60, 70, 80], "the skipped planes still show their pixels"


def test_a_cut_volume_numbers_its_squares_by_the_acquisition(tmp_path, monkeypatch):
    # The run kept planes 0, 2, 4, 6, 8, 10: cell 7 is on kept planes 4, 6, 8. Pages 1..5 are acquisition planes 2..10, numbers
    # 3, 5, 7, 9, 11 (page numbers 2..6 or 1..5 would read wrong), and the raw member holds all 11 planes.
    w = _World(tmp_path, monkeypatch, kept=(0, 2, 4, 6, 8, 10))
    tile = _strip(w, SHAPED)
    assert [sq.number for sq in tile.squares] == [3, 5, 7, 9, 11]
    assert [_green(sq) for sq in tile.squares] == [20, 40, 60, 80, 100]
    from review.data.dataset_dims import source_planes

    assert [sq.total for sq in tile.squares] == [source_planes(w.ctx)[1]] * 5


def test_the_corrected_image_is_read_per_square(world):
    tile = _strip(world, SHAPED, use_tophat=True)
    assert [_green(sq) for sq in tile.squares] == [31, 41, 51, 61, 71, 81, 91]


def test_the_outline_is_on_the_occupied_squares_only(world):
    tile = tl.compose_cell_strip(world.ctx, world.descriptor(SHAPED), ["gfp"], True, {}, lut_by_channel=LUT)
    yellow = [bool(((sq.rgb[..., 0] == 255) & (sq.rgb[..., 1] == 255) & (sq.rgb[..., 2] == 0)).any()) for sq in tile.squares]
    assert yellow == [False, True, True, True, True, True, False]


def test_a_cell_the_mask_does_not_hold_is_none_with_the_sentence(world):
    notes: dict = {}
    assert tl.compose_cell_strip(world.ctx, world.descriptor(99), ["gfp"], False, {}, frame_notes=notes) is None
    assert notes == {("A01", "0", "F001"): "Nucleus 99 is not in the segmentation mask of A01, field F001, timepoint 0."}


def test_a_two_dimensional_dataset_has_no_strip(world):
    world.ctx.state.dataset.pipeline_info = {"z": {"handling": "max"}}
    assert _strip(world, SHAPED) is None


def test_a_side_view_tile_is_the_xy_crop_over_the_xz_cut(world):
    world.ctx.state.dataset.pipeline_info["z"]["z_step_um"] = 3.0
    world.ctx.state.dataset.pipeline_info["z"]["pixel_size_um"] = 1.0
    tile = tl.compose_cell_side(world.ctx, world.descriptor(SHAPED), ["gfp"], False, {}, 110, lut_by_channel=LUT)
    assert tile is not None and tile.xy.shape[2] == 3
    assert int(tile.xy[..., 1].max()) == 60, "the crop is the centre plane's"
    assert tile.xz.shape[1] == tile.xy.shape[1]
    assert sorted({int(v) for v in np.unique(tile.xz[..., 1])} - {0}) == [10, 20, 30, 40, 50, 60, 70, 80, 90, 100], (
        "the cut runs through every plane of the field, plane 2 (10) to plane 11 (100)")


# ── the real page ────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def page(qtbot, world, monkeypatch):
    """The real Cell Browser page over the whole-volume world, its loader real, collect stubbed (the page's pickers start empty)."""
    from PySide6.QtWidgets import QCheckBox

    from tests._minimal_shell import build_page

    ctx = build_page(qtbot, "Cell Browser")[0]
    ds = ctx.state.dataset
    ds.pipeline_info, ds.data_dir = world.ctx.state.dataset.pipeline_info, world.ctx.state.dataset.data_dir
    ctx.state.image_view.set_lut("gfp", 0.0, 255.0)
    chip = QCheckBox("GFP")
    chip.setChecked(True)
    ctx.runtime.cell_browser.channel_chips = {"gfp": chip}
    cells = [world.descriptor(SHAPED), world.descriptor(LOW)]
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: list(cells))
    # The gallery's source wells are the plate selection's, which this fixture does not set: a mask edit's redraw asks them
    # whether the edited well is one the gallery draws from.
    monkeypatch.setattr(C, "gallery_source_wells", lambda *_a, **_k: sorted({c.well for c in cells}))
    ctx.widgets.get("_cell_browser_binder").refresh()
    return ctx, world


def _combo(ctx):
    from PySide6.QtWidgets import QComboBox

    widget = ctx.widgets.get("_cell_browser_tiles_show")
    return widget if isinstance(widget, QComboBox) else widget.findChild(QComboBox)


def _choose(ctx, value):
    combo = _combo(ctx)
    combo.setCurrentIndex(combo.findData(value))


def _generate(qtbot, ctx):
    st = ctx.runtime.cell_browser.state
    ctx.widgets.get("_cell_browser_generate_btn").click()
    qtbot.waitUntil(lambda: not st.loading_page and st.loaded > 0 and ctx.runtime.cell_browser.grid.count() == st.loaded, timeout=20000)
    return [ctx.runtime.cell_browser.grid.itemAt(i).widget() for i in range(ctx.runtime.cell_browser.grid.count())]


def test_the_default_is_the_centre_plane_tile_unchanged(qtbot, page):
    ctx, w = page
    assert ctx.runtime.cell_browser.state.want_tile_mode == "centre"
    assert _combo(ctx).currentData() == "centre"
    assert [_combo(ctx).itemText(i) for i in range(_combo(ctx).count())] == ["Centre plane", "Planes strip", "Side view"]
    tiles = _generate(qtbot, ctx)
    assert all(type(t).__name__ == "_CellThumb" for t in tiles)
    reference = worker_rgb(w, SHAPED)
    assert reference is not None and int(reference[..., 1].max()) == 255 and int(reference[reference[..., 0] != 255][..., 1].max()) == 60
    # The tile the page drew is that picture, pixel for pixel (the base's compose, scaled as the base scaled it).
    from PySide6.QtCore import Qt

    from review.features.image_browser.cell_browser.state import THUMB_PX
    from review.features.image_browser.cell_browser.tiles_view import rgb_to_pixmap

    want = rgb_to_pixmap(reference).scaled(THUMB_PX - 2, THUMB_PX - 2, Qt.KeepAspectRatio, Qt.SmoothTransformation).toImage()
    assert tiles[0].pixmap().toImage() == want
    assert "Tiles show each cell's centre plane." in ctx.widgets.get("_cell_browser_count_label").text(), "true of these tiles"


def worker_rgb(w, nid):
    from review.features.image_browser.cell_browser import worker

    return worker.compose_cell_rgb(w.ctx, w.descriptor(nid), ["gfp"], True, {}, lut_by_channel=LUT)


def test_choosing_planes_strip_changes_nothing_until_generate(qtbot, page):
    ctx, _w = page
    st = ctx.runtime.cell_browser.state
    before = _generate(qtbot, ctx)
    _choose(ctx, "planes")
    assert st.want_tile_mode == "planes" and st.tile_mode == "centre"
    assert [t for t in (ctx.runtime.cell_browser.grid.itemAt(i).widget() for i in range(2))] == before
    strips = _generate(qtbot, ctx)
    assert st.tile_mode == "planes"
    assert [type(t).__name__ for t in strips] == ["StripTileWidget"] * 2


def test_the_strip_the_page_draws_holds_the_fixtures_planes_and_names_them(qtbot, page):
    ctx, _w = page
    _choose(ctx, "planes")
    first, second = _generate(qtbot, ctx)
    assert [_green(sq) for sq in first.tile.squares] == [30, 40, 50, 60, 70, 80, 90]
    assert [_green(sq) for sq in second.tile.squares] == [30, 40, 50, 60, 70]
    assert [first.square_labels(i) for i in range(2)] == [[("4", False)], [("5", False)]]
    first.show()
    qtbot.wait(50)
    shot = first.grab().toImage()
    for k, rect in enumerate(first.square_rects()[1:6], start=1):         # the occupied squares: the painted centre pixel is the plane's
        centre = shot.pixelColor(rect.center())
        assert centre.green() == _green(first.tile.squares[k]) or abs(centre.green() - _green(first.tile.squares[k])) <= 6
    label = ctx.widgets.get("_cell_browser_count_label").text()
    # The note rides the count's line, and the Centre plane note ("Tiles show each cell's centre plane.") is not said under a
    # gallery of strips, which it would contradict.
    assert label == "Showing 2 / 2 cells  ·  each tile shows the planes the cell occupies, plus one either side."


def test_a_skipped_square_says_no_mask_and_its_tooltip_says_why(qtbot, tmp_path, monkeypatch, page):
    ctx, _w = page
    gap = _gap_world(tmp_path, monkeypatch)
    ctx.state.dataset.pipeline_info = gap.ctx.state.dataset.pipeline_info
    cells = [gap.descriptor(1)]
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: list(cells))
    _choose(ctx, "planes")
    (tile,) = _generate(qtbot, ctx)
    kinds = [sq.kind for sq in tile.tile.squares]
    skipped = kinds.index(tc.SKIPPED)
    assert tile.square_labels(skipped) == [("no mask", True), ("5", False)]
    identity = tile.toolTip()          # which cell: a strip's header names no timepoint, so the tooltip does (§ the Centre tile's)
    assert identity.startswith(C.cell_tooltip(gap.descriptor(1))) and "\nZ:center " in identity
    assert tile.square_tip(skipped) == identity + "\nPlane 5 · this cell has no mask here"
    assert tile.square_tip(kinds.index(tc.OCCUPIED)) == identity + "\nPlane 4"


def test_a_two_dimensional_dataset_does_not_offer_the_choice(qtbot, page):
    ctx, _w = page
    st = ctx.runtime.cell_browser.state
    assert ctx.widgets.get("_cell_browser_tiles_show").isVisibleTo(ctx.window), "a whole-volume dataset offers it"
    _choose(ctx, "planes")
    ctx.state.dataset.pipeline_info = {"z": {"handling": "max"}}
    ctx.widgets.get("_cell_browser_binder").refresh()
    assert not ctx.widgets.get("_cell_browser_tiles_show").isVisibleTo(ctx.window), "a dataset of 2-D images has one meaning for a tile: no choice"
    ctx.widgets.get("_cell_browser_generate_btn").click()
    assert st.tile_mode == "centre", "a staged strip does not apply to a dataset with no planes"
    # The page this Generate started is let finish, so its loader does not land on the next test's torn-down page.
    qtbot.waitUntil(lambda: not st.loading_page, timeout=20000)


def test_a_strip_wraps_to_the_phones_width_and_nothing_overflows(qtbot, page):
    ctx, _w = page
    _choose(ctx, "planes")
    first, _second = _generate(qtbot, ctx)
    host = ctx.runtime.cell_browser.grid_host
    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    shown = host
    while shown is not None:                          # the page is a hidden stack page until a tab shows it
        shown.show()
        shown = shown.parentWidget()
    qtbot.waitUntil(host.isVisible, timeout=5000)
    host.setFixedWidth(900)
    qtbot.wait(100)
    one_row = first.height()
    host.setFixedWidth(300)                           # narrower than seven 56 px squares
    host.show()
    qtbot.wait(100)
    margins = ctx.runtime.cell_browser.grid.contentsMargins()
    assert first.width() <= 300 - margins.left() - margins.right()
    assert first.height() > one_row, "the squares wrapped onto a second row"
    assert max(r.right() for r in first.square_rects()) < first.width()
    for tile in (first, _second):
        assert tile.geometry().right() <= host.width(), "no tile runs past the viewport: the page never scrolls sideways"


def test_a_strip_that_lands_in_a_narrow_gallery_is_fitted_where_it_lands(qtbot, page, monkeypatch):
    # The gallery is already a phone's width when the strips land, and nothing resizes it afterwards: each tile is fitted as it
    # is placed. The gallery growing taller as rows land is no reason to refit every tile, and does not.
    ctx, _w = page
    host = ctx.runtime.cell_browser.grid_host
    ctx.window.show()
    shown = host
    while shown is not None:
        shown.show()
        shown = shown.parentWidget()
    qtbot.waitUntil(host.isVisible, timeout=5000)
    host.setFixedWidth(300)
    qtbot.wait(50)
    refits: list = []
    real = C.fit_tiles
    monkeypatch.setattr(C, "fit_tiles", lambda c: refits.append(1) or real(c))
    _choose(ctx, "planes")
    first, _second = _generate(qtbot, ctx)
    qtbot.wait(50)
    margins = ctx.runtime.cell_browser.grid.contentsMargins()
    assert first.width() <= 300 - margins.left() - margins.right() < first.natural_width()
    assert refits == [], "the gallery's width did not change, so no tile was refitted"


def test_the_loader_reads_each_fields_channel_stack_once(world, monkeypatch, qtbot):
    fovs = _fields(world, monkeypatch, 3)
    reads: list[str] = []
    real = frame_load.field_stack

    def spy(ref, **kw):
        reads.append(ref.disk_path.name)
        return real(ref, **kw)

    monkeypatch.setattr(frame_load, "field_stack", spy)
    descs = [CellDescriptor(well="A01", fov=fovs[i % 3], tp_token="0", timepoint_h=0.0, filename="f", nucleus_id=str(c),
                            row_idx=0, centroid_row=32.0, centroid_col=0.0)
             for i, c in enumerate([SHAPED, LOW, 2, 4, 5, 6, 8, 9] * 6 + [SHAPED, LOW])][:50]
    loader = tl.worker.CellImageLoader(world.ctx) if hasattr(tl, "worker") else None
    from review.features.image_browser.cell_browser import worker

    loader = worker.CellImageLoader(world.ctx)
    got: list = []
    loader.cell_ready.connect(got.append)
    with qtbot.waitSignal(loader.page_finished, timeout=60000):
        loader.load_page(descs, 0, ["gfp"], False, 1, tile_mode="planes")
    assert len(got) == 50 and all(p["tile"] is not None for p in got)
    assert sorted(p["index"] for p in got) == list(range(50)), "every tile keeps its own gallery index"
    assert reads.count("A01_GFP_F001_0.tif") == 3, "the three fields' raw members were each read once (they are one file here)"
    assert [p["index"] for p in got] != list(range(50)), "the page was composed field by field, not in gallery order"


def test_no_channel_stack_is_read_on_the_ui_thread(world, monkeypatch, qtbot):
    import threading

    seen: list[str] = []
    real = frame_load.field_stack
    monkeypatch.setattr(frame_load, "field_stack", lambda ref, **kw: seen.append(threading.current_thread().name) or real(ref, **kw))
    from review.features.image_browser.cell_browser import worker

    loader = worker.CellImageLoader(world.ctx)
    with qtbot.waitSignal(loader.page_finished, timeout=20000):
        loader.load_page([world.descriptor(SHAPED)], 0, ["gfp"], False, 1, tile_mode="planes")
    assert seen and set(seen) == {"cell-browser-loader"}


# ── what a tile inherits from the page's other controls, and what a click does ───────────────────────────────────────

def test_the_image_choice_and_the_colour_apply_to_every_square(world):
    tile = tl.compose_cell_strip(world.ctx, world.descriptor(SHAPED), ["gfp"], False, {}, lut_by_channel=LUT,
                                 tint_by_channel={"gfp": (255, 0, 0)}, use_tophat=True)
    assert [int(sq.rgb[..., 0].max()) for sq in tile.squares] == [31, 41, 51, 61, 71, 81, 91]
    assert all(int(sq.rgb[..., 1].max()) == 0 for sq in tile.squares), "the page's colour override, not the default green"


def test_the_loader_carries_the_image_choice_to_a_strip(world, qtbot):
    from review.features.image_browser.cell_browser import worker

    world.ctx.state.image_view.set_lut("gfp", 0.0, 255.0)
    loader = worker.CellImageLoader(world.ctx)
    got: list = []
    loader.cell_ready.connect(got.append)
    with qtbot.waitSignal(loader.page_finished, timeout=20000):
        loader.load_page([world.descriptor(SHAPED)], 0, ["gfp"], False, 1, use_tophat=True, tile_mode="planes")
    assert [_green(sq) for sq in got[0]["tile"].squares] == [31, 41, 51, 61, 71, 81, 91]
    assert got[0]["rgb"] is None and got[0]["z_token"] == "Z:center 7/11"


def test_a_click_on_a_square_focuses_the_cell_and_does_not_move_the_plane(qtbot, page, monkeypatch):
    from PySide6.QtCore import Qt

    ctx, w = page
    _choose(ctx, "planes")
    first, _second = _generate(qtbot, ctx)
    focused: list = []
    monkeypatch.setattr(C, "on_cell_clicked", lambda _ctx, desc: focused.append(desc.nucleus_id))
    view_before = ctx.state.image_view.z_view
    qtbot.mouseClick(first, Qt.LeftButton, pos=first.square_rects()[4].center())
    assert focused == [str(SHAPED)]
    assert ctx.state.image_view.z_view == view_before, "a square does not set the Z bar's plane (Q170)"


def test_a_spot_count_is_one_caption_under_the_tile_not_one_per_square(qtbot, page, monkeypatch):
    import dataclasses

    ctx, w = page
    _choose(ctx, "planes")
    cells = [dataclasses.replace(w.descriptor(SHAPED), spot_count=3)]
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: list(cells))
    first, = _generate(qtbot, ctx)
    assert first._caption.isVisibleTo(first) and first._caption.text() == "3 spots"
    assert first.findChildren(type(first._caption)).count(first._caption) == 1


def test_load_next_and_redraw_keep_the_mode_the_gallery_was_drawn_with(qtbot, page):
    ctx, _w = page
    st = ctx.runtime.cell_browser.state
    st.want_page_size = 1
    _choose(ctx, "planes")
    tiles = _generate(qtbot, ctx)
    assert len(tiles) == 1 and st.remaining == 1
    _choose(ctx, "side")                                   # staged, not applied
    C.load_next_page(ctx)
    qtbot.waitUntil(lambda: not st.loading_page and ctx.runtime.cell_browser.grid.count() == 2, timeout=20000)
    assert [type(ctx.runtime.cell_browser.grid.itemAt(i).widget()).__name__ for i in range(2)] == ["StripTileWidget"] * 2
    C.redraw_outlines(ctx, "A01")
    qtbot.waitUntil(lambda: not st.loading_page and ctx.runtime.cell_browser.grid.count() == 2, timeout=20000)
    assert [type(ctx.runtime.cell_browser.grid.itemAt(i).widget()).__name__ for i in range(2)] == ["StripTileWidget"] * 2


def test_tiles_land_in_gallery_order_whatever_order_they_were_composed_in(qtbot, page):
    from PySide6.QtWidgets import QWidget

    ctx, _w = page
    grid = ctx.runtime.cell_browser.grid
    for index in (2, 0, 1, 3, 4, 7, 5, 6):
        C.place_tile(ctx, grid, QWidget(), index)
    assert [grid.itemAt(i).widget().property(C.INDEX_PROP) for i in range(8)] == list(range(8))


def test_placing_a_tile_does_not_walk_the_gallery(qtbot, page, monkeypatch):
    # A gallery of a few thousand tiles: a tile that comes last (every Centre plane tile) reads one index, any other a bisection's
    # worth; a walk of the gallery per tile was 81 s of the UI thread over 5,000 tiles.
    from PySide6.QtWidgets import QWidget

    ctx, _w = page
    grid = ctx.runtime.cell_browser.grid
    reads: list = []
    real = C._tile_index
    monkeypatch.setattr(C, "_tile_index", lambda g, position: reads.append(position) or real(g, position))
    for index in range(0, 512, 2):
        C.place_tile(ctx, grid, QWidget(), index)
    assert len(reads) == 255, "an appended tile reads the last tile's index and nothing else"
    reads.clear()
    C.place_tile(ctx, grid, QWidget(), 255)
    assert len(reads) <= 1 + 9 and grid.itemAt(128).widget().property(C.INDEX_PROP) == 255


def _side_page(qtbot, page):
    ctx, w = page
    ctx.state.dataset.pipeline_info["z"]["z_step_um"] = 3.0
    ctx.state.dataset.pipeline_info["z"]["pixel_size_um"] = 1.0
    _choose(ctx, "side")
    return ctx, _generate(qtbot, ctx)


def test_a_side_view_gallery_prints_the_shared_stretch_under_the_count_and_each_tiles_factor(qtbot, page):
    ctx, tiles = _side_page(qtbot, page)
    assert [type(t).__name__ for t in tiles] == ["SideTileWidget"] * 2
    lines = ctx.runtime.cell_browser.state.side_lines
    assert len(lines) == 2 and lines[0] == lines[1], "the two cells' boxes are the same size, so they share one stretch"
    text = ctx.widgets.get("_cell_browser_count_label").text()
    assert text.splitlines()[0] == "Showing 2 / 2 cells  ·  " + " · ".join(lines[0]) and "Z stretched ×" in text.splitlines()[0]
    assert [t.corner_text() for t in tiles] == [f"×{t.tile.plan.factor}" for t in tiles]
    assert tiles[0].toolTip() == C.cell_tooltip(tiles[0]._desc, "Z:center 7/11") + "\n" + "\n".join(lines[0])
    # Z is stretched for the screen scale the tile's crop is drawn at (110 px over the crop's longer edge), not for the image's
    # own pixels: the fixture is one where the two answers differ.
    from review.domain import side_views as sv
    from review.features.image_browser.cell_browser.state import THUMB_PX

    edge = max(tiles[0].tile.xy.shape[:2])
    aspect = sv.plane_aspect(1.0, 3.0)
    drawn = sv.plan_stretch(11, aspect, THUMB_PX / edge, 3.0).factor
    assert tiles[0].tile.plan.factor == drawn != sv.plan_stretch(11, aspect, 1.0, 3.0).factor


def test_a_side_view_gallery_with_a_pixel_size_and_no_z_step_says_only_the_spacing_is_unknown(qtbot, page):
    """Wrong implementation: the gallery leaves the pixel size out of what it hands each tile, whose line then says both sizes are
    unknown."""
    ctx, _w = page
    ctx.state.dataset.pipeline_info["z"].pop("z_step_um", None)
    ctx.state.dataset.pipeline_info["z"]["pixel_size_um"] = 1.0
    ctx.state.dataset.acquisition_record = None
    _choose(ctx, "side")
    tiles = _generate(qtbot, ctx)
    assert tiles and all(t.tile.lines[0].startswith("Z spacing unknown: planes drawn ×") for t in tiles), [t.tile.lines for t in tiles]


def test_side_views_of_different_stretch_print_no_shared_line(qtbot, page):
    ctx, _tiles = _side_page(qtbot, page)
    st = ctx.runtime.cell_browser.state
    st.side_lines[1] = ("Z stretched ×9",)
    C._update_count(ctx)
    assert "Z stretched" not in ctx.widgets.get("_cell_browser_count_label").text()


# ── the flat-field Stage, and a channel that lacks planes ────────────────────────────────────────────────────────────

def _stepped_field(world):
    """A flat-field that varies across the frame: x2 left of column 115 (cell 3 at 65), /2 right of it (cell 7 at 165)."""
    h, w = world.labels.shape[1:]
    field = np.full((h, w), 2.0, np.float32)
    field[:, :115] = 0.5
    return field


def _flat_cache(world, field, per_plane=False):
    return {tl.FLAT: {("A01", "0", "gfp"): (field, per_plane)}}


def test_a_strip_on_the_flat_field_stage_divides_the_field_out_of_every_plane(world):
    field = _stepped_field(world)
    right = tl.compose_cell_strip(world.ctx, world.descriptor(SHAPED), ["gfp"], False, _flat_cache(world, field), lut_by_channel=LUT)
    left = tl.compose_cell_strip(world.ctx, world.descriptor(LOW), ["gfp"], False, _flat_cache(world, field), lut_by_channel=LUT)
    # Planes differ (10 per plane) and so does the field (x2 on the left, /2 on the right): the raw squares are 30..90 and 30..70.
    assert [_green(sq) for sq in right.squares] == [15, 20, 25, 30, 35, 40, 45]
    assert [_green(sq) for sq in left.squares][:5] == [60, 80, 100, 120, 140]


def test_a_strip_with_no_flat_plan_or_on_corrected_planes_is_undivided(world):
    field = _stepped_field(world)
    assert [_green(sq) for sq in _strip(world, SHAPED).squares] == [30, 40, 50, 60, 70, 80, 90]
    corrected = tl.compose_cell_strip(world.ctx, world.descriptor(SHAPED), ["gfp"], False, _flat_cache(world, field),
                                      lut_by_channel=LUT, use_tophat=True)
    assert [_green(sq) for sq in corrected.squares] == [31, 41, 51, 61, 71, 81, 91], "the flat-field is the raw image's"


def test_a_side_view_on_the_flat_field_stage_divides_its_crop_and_its_cut(world):
    world.ctx.state.dataset.pipeline_info["z"]["z_step_um"] = 3.0
    world.ctx.state.dataset.pipeline_info["z"]["pixel_size_um"] = 1.0
    tile = tl.compose_cell_side(world.ctx, world.descriptor(SHAPED), ["gfp"], False, _flat_cache(world, _stepped_field(world)), 110,
                                lut_by_channel=LUT)
    assert int(tile.xy[..., 1].max()) == 30
    assert max(int(v) for v in np.unique(tile.xz[..., 1])) == 50, "plane 11 (100) over the right-hand field"


def _gappy_world(tmp_path, monkeypatch):
    """The whole-volume world whose raw GFP member holds planes 0-3, 6, 8-10 only: cell 7 (planes 4 to 8) has no image on 4, 5, 7."""
    from pipeline.zstack import write_stack

    w = _World(tmp_path, monkeypatch)
    keep = [0, 1, 2, 3, 6, 8, 9, 10]
    raw = np.zeros((len(keep), *w.labels.shape[1:]), np.uint16)
    for page, plane in enumerate(keep):
        raw[page][w.labels.max(axis=0) > 0] = 10 * plane
    write_stack(tmp_path / "A01_GFP_F001_0.tif", raw, z_step_um=None, plane_indices=keep)
    from review.data import image_discovery as D
    D.invalidate_decode_cache()
    return w


def test_a_channel_missing_planes_is_said_with_the_planes(tmp_path, monkeypatch):
    w = _gappy_world(tmp_path, monkeypatch)
    cache: dict = {}
    tile = tl.compose_cell_strip(w.ctx, w.descriptor(SHAPED), ["gfp"], False, cache, lut_by_channel=LUT)
    assert tile is not None
    assert cache[tl.GAPS] == {"gfp": {5, 6, 8}}
    assert tl.gap_sentences(cache[tl.GAPS]) == ["GFP has no image on planes 5 to 6, 8."], "named as the channel chips name it"


def test_a_channel_with_every_plane_says_nothing(world):
    cache: dict = {}
    _ = tl.compose_cell_strip(world.ctx, world.descriptor(SHAPED), ["gfp"], False, cache, lut_by_channel=LUT)
    assert not cache.get(tl.GAPS)
    assert tl.gap_sentences({"gfp": set()}) == []


def _cb_ctx(source, tile_mode=tc.PLANES, use_tophat=False):
    from types import SimpleNamespace

    from review.features.image_browser.cell_browser.state import CellBrowserState

    st = CellBrowserState()
    st.tile_mode, st.use_tophat, st.channels_on = tile_mode, use_tophat, ["gfp"]
    st.divide_flat = source == "flatfield"           # the Stage as Generate froze it
    ctx = SimpleNamespace(runtime=SimpleNamespace(cell_browser=SimpleNamespace(state=st)),
                          state=SimpleNamespace(review_image=SimpleNamespace(image_source=source, flatfield_generation=0)))
    return ctx, st


def _cells():
    return [CellDescriptor(well="A01", fov="F001", tp_token="0", timepoint_h=0.0, filename="f", nucleus_id="7", row_idx=0,
                           centroid_row=32.0, centroid_col=165.0)]


def test_flat_plans_are_made_only_for_strips_and_side_views_on_the_flat_field_stage(monkeypatch):
    field = np.ones((4, 4), np.float32)
    monkeypatch.setattr(C, "flatfield_for_strips",
                        lambda ctx, channel, tp, well, on_ready, **_kw: (("field", 1, 1), field, False, False))
    ctx, _ = _cb_ctx("flatfield")
    assert C.flat_plans(ctx, _cells(), lambda: None) == {("A01", "0", "gfp"): (field, False)}
    assert C.flat_plans(_cb_ctx("raw")[0], _cells(), lambda: None) == {}
    assert C.flat_plans(_cb_ctx("flatfield", tile_mode=tc.CENTRE)[0], _cells(), lambda: None) == {}
    assert C.flat_plans(_cb_ctx("flatfield", use_tophat=True)[0], _cells(), lambda: None) == {}


def test_a_page_waits_for_the_flat_field_it_divides_out_and_loads_when_it_lands(monkeypatch):
    landed = []
    monkeypatch.setattr(C, "flatfield_for_strips",
                        lambda ctx, channel, tp, well, on_ready, **_kw: (landed.append(on_ready) or ("field", 1, 0), None, False, True))
    ctx, st = _cb_ctx("flatfield")
    loads = []
    assert C.flat_plans(ctx, _cells(), lambda: loads.append(1)) is None
    assert loads == [] and st.flat_waiting is not None
    landed[0]()
    assert loads == [1] and st.flat_waiting is None


def test_a_flat_field_that_cannot_be_built_is_said_after_the_count(monkeypatch):
    monkeypatch.setattr(C, "flatfield_for_strips",
                        lambda ctx, channel, tp, well, on_ready, **_kw: (("field", 1, 0), None, False, False))
    ctx, st = _cb_ctx("flatfield")
    assert C.flat_plans(ctx, _cells(), lambda: None) == {} and st.flat_failed
    assert C.FLAT_FAILED in C._tile_mode_suffix(st)
    st.flat_failed = False
    assert C.FLAT_FAILED not in C._tile_mode_suffix(st)


def test_a_failure_stays_said_when_a_later_page_divides(monkeypatch):
    # Page 1's field could not be built, page 2's was: page 1's tiles are still raw on the page, so the sentence stays.
    answers = iter([(("field", 1, 0), None, False, False), (("field", 2, 0), np.ones((4, 4), np.float32), False, False)])
    monkeypatch.setattr(C, "flatfield_for_strips", lambda *a, **k: next(answers))
    ctx, st = _cb_ctx("flatfield")
    C.flat_plans(ctx, _cells(), lambda: None)
    assert C.flat_plans(ctx, _cells(), lambda: None) != {}
    assert st.flat_failed and C.FLAT_FAILED in C._tile_mode_suffix(st)


def test_the_stage_is_the_one_generate_froze(monkeypatch):
    # The Segmentation page's Stage moves to Raw after Generate: Load next still divides, so a gallery never mixes the two.
    monkeypatch.setattr(C, "flatfield_for_strips", lambda *a, **k: (("field", 1, 1), np.ones((4, 4), np.float32), False, False))
    ctx, st = _cb_ctx("raw")
    st.divide_flat = True
    assert C.flat_plans(ctx, _cells(), lambda: None) != {}
    ctx.state.review_image.image_source = "flatfield"
    st.divide_flat = False
    assert C.flat_plans(ctx, _cells(), lambda: None) == {}


def test_a_divided_page_says_so_and_a_centre_gallery_does_not(monkeypatch):
    _ctx, st = _cb_ctx("flatfield")
    assert C.FLAT_APPLIED not in C._tile_mode_suffix(st)
    st.flat_applied = True
    assert C._tile_mode_suffix(st) == f"  ·  {C.STRIP_NOTE}  ·  {C.FLAT_APPLIED}"
    st.tile_mode = tc.CENTRE
    assert C._tile_mode_suffix(st) == ""


def test_the_count_line_names_each_channel_with_missing_planes():
    _ctx, st = _cb_ctx("raw")
    st.gaps = {"gfp": {3, 7}, "dapi": {5}}
    assert C._tile_mode_suffix(st).endswith("  ·  DAPI has no image on plane 5.  ·  GFP has no image on planes 3, 7.")


def test_a_side_view_of_a_channel_missing_planes_is_said_too(tmp_path, monkeypatch):
    w = _gappy_world(tmp_path, monkeypatch)
    cache: dict = {}
    tile = tl.compose_cell_side(w.ctx, w.descriptor(SHAPED), ["gfp"], False, cache, 110, lut_by_channel=LUT)
    assert tile is not None
    # The cut runs over every plane of the field, so every plane the member lacks is named (acquisition planes 4, 5, 7 are numbers 5, 6, 8).
    assert cache[tl.GAPS] == {"gfp": {5, 6, 8}}


def test_the_pages_gaps_reach_the_count_line_when_the_page_finishes(qtbot, page):
    ctx, _w = page
    _choose(ctx, "planes")
    _generate(qtbot, ctx)
    C.on_page_finished(ctx, {"gen": ctx.runtime.cell_browser.gen, "count": 2, "unshown": {}, "gaps": {"gfp": [3, 7]}})
    assert "GFP has no image on planes 3, 7." in ctx.widgets.get("_cell_browser_count_label").text()


def test_the_loader_reports_the_gaps_of_the_page(tmp_path, monkeypatch, qtbot):
    w = _gappy_world(tmp_path, monkeypatch)
    w.ctx.state.image_view.set_lut("gfp", 0.0, 255.0)
    loader = worker.CellImageLoader(w.ctx)
    done: list = []
    loader.page_finished.connect(done.append)
    loader.load_page([w.descriptor(SHAPED)], 0, ["gfp"], False, 1, tile_mode=tc.PLANES)
    qtbot.waitUntil(lambda: bool(done), timeout=20000)
    assert done[0]["gaps"] == {"gfp": [5, 6, 8]}


def test_a_strip_header_is_never_clipped_in_whatever_font_the_run_has(qtbot, world):
    """Measured in the font this process draws in (Inter here, DejaVu Sans on CI, wider): at every width from one square to the
    strip's own, the header label is tall enough for its text wrapped to that width, and the squares start below it."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QFontMetrics

    from review.features.image_browser.cell_browser.tiles_view import StripTileWidget

    tile = _strip(world, SHAPED)
    widget = StripTileWidget(world.ctx, world.descriptor(SHAPED), tile)
    qtbot.addWidget(widget)
    fm = QFontMetrics(widget._header.font())
    for available in range(0, widget.natural_width() + 1, 20):
        widget.fit_width(available)
        room = widget._header.width()
        needed = fm.boundingRect(QRect(0, 0, room, 10000), int(Qt.TextWordWrap), tile.header).height()
        assert widget._header.height() >= needed, f"the header is clipped at {available} px wide: {needed} px of text in {widget._header.height()}"
        assert widget.square_rects()[0].top() >= widget._header.geometry().bottom()


# ── the flat-field a page waits for, built by the Segmentation page first ────────────────────────────────────────────

def _xy_builds_first(qtbot, page, monkeypatch, estimate):
    """The Segmentation page's XY image starts the flat-field build through the real asynchronous builder (a worker thread, the
    cache, the landing), held until the test releases it; the Cell Browser's strips then ask for the same field while it is in
    flight, and the Stage moves to Raw before it lands. *estimate* is what the worker computes once released."""
    import threading
    from types import SimpleNamespace

    from review.features.image_browser.review_image import collect

    ctx, w = page
    release = threading.Event()
    monkeypatch.setattr(collect, "_estimate_flatfield", lambda *a, **k: (release.wait(10), estimate(*a, **k))[1])
    ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": "basic"}
    ctx.state.preview = SimpleNamespace(fluor={("F001", "0"): w.raw})
    ctx.state.review_image.image_source = "flatfield"
    painted: list = []
    assert collect.flatfield_field_async(ctx, "gfp", None, "0", "A01", lambda: painted.append("xy"), "page.xy") == (None, True)
    st = ctx.runtime.cell_browser.state
    _choose(ctx, "planes")
    ctx.widgets.get("_cell_browser_generate_btn").click()
    assert st.flat_waiting is not None and ctx.runtime.cell_browser.grid.count() == 0
    assert ctx.widgets.get("_cell_browser_generate_btn").isEnabled(), "a held page leaves Generate pressable"
    ctx.state.review_image.image_source = "raw"         # the Stage moves on: the gallery keeps the one Generate froze
    release.set()
    qtbot.waitUntil(lambda: painted == ["xy"] and st.loaded == 2 and not st.loading_page
                    and ctx.runtime.cell_browser.grid.count() == 2, timeout=20000)
    return ctx, w


def test_a_page_held_for_the_segmentation_pages_build_is_divided_when_it_lands(qtbot, page, monkeypatch):
    w = page[1]
    field = _stepped_field(w)
    ctx, w = _xy_builds_first(qtbot, page, monkeypatch, lambda *a, **k: (field, ""))
    tile = ctx.runtime.cell_browser.grid.itemAt(0).widget().tile
    assert [_green(sq) for sq in tile.squares] == [15, 20, 25, 30, 35, 40, 45], "the raw planes 30..90 over the right-hand /2 field"
    label = ctx.widgets.get("_cell_browser_count_label").text()
    assert C.FLAT_APPLIED in label and C.FLAT_FAILED not in label


def test_a_page_held_for_the_real_basic_build_of_a_whole_volume_run_is_divided_by_it(qtbot, page, monkeypatch):
    # The real estimate on a whole-volume run: the Segmentation page reads the plate's frame as the run does (the mean of the
    # considered planes, ``pipeline.empty_well._load_image_source``) and builds the ``basic`` field from it; the held page is then
    # divided by that field, square for square, and says so.
    from pipeline.empty_well import _load_image_source
    from pipeline.flatfield import estimate_basic_flatfield
    from pipeline.zstack import ZSpec
    from review.features.image_browser.review_image import collect

    ctx, w = _xy_builds_first(qtbot, page, monkeypatch, collect._estimate_flatfield)
    frame = _load_image_source(w.raw.disk_path, ZSpec.from_block(ctx.state.dataset.pipeline_info["z"]), blank=False)
    field = estimate_basic_flatfield([frame])
    wanted = [_green(sq) for sq in tl.compose_cell_strip(w.ctx, w.descriptor(SHAPED), ["gfp"], False, _flat_cache(w, field),
                                                         lut_by_channel=LUT).squares]
    assert wanted != [30, 40, 50, 60, 70, 80, 90], "the fixture's field must change the picture, or the test measures nothing"
    tile = ctx.runtime.cell_browser.grid.itemAt(0).widget().tile
    assert [_green(sq) for sq in tile.squares] == wanted
    label = ctx.widgets.get("_cell_browser_count_label").text()
    assert C.FLAT_APPLIED in label and C.FLAT_FAILED not in label


def test_a_page_held_for_a_build_that_fails_loads_raw_and_says_so(qtbot, page, monkeypatch):
    ctx, _w = _xy_builds_first(qtbot, page, monkeypatch, lambda *a, **k: (None, "the frames do not give a flat-field"))
    tile = ctx.runtime.cell_browser.grid.itemAt(0).widget().tile
    assert [_green(sq) for sq in tile.squares] == [30, 40, 50, 60, 70, 80, 90]
    label = ctx.widgets.get("_cell_browser_count_label").text()
    assert C.FLAT_FAILED in label and C.FLAT_APPLIED not in label


def _held_build(page, monkeypatch):
    """A real flat-field build of the Segmentation page's, held on its worker until the returned event is set."""
    import threading
    from types import SimpleNamespace

    from review.features.image_browser.review_image import collect

    ctx, w = page
    release = threading.Event()
    field = _stepped_field(w)
    monkeypatch.setattr(collect, "_estimate_flatfield", lambda *a, **k: (release.wait(10), (field, ""))[1])
    ctx.state.dataset.pipeline_info["qc_options"] = {"flatfield": "basic"}
    ctx.state.preview = SimpleNamespace(fluor={("F001", "0"): w.raw})
    ctx.state.review_image.image_source = "flatfield"
    return ctx, w, release, collect


def test_the_cell_browser_waits_as_its_own_owner_beside_the_segmentation_pages(qtbot, page, monkeypatch):
    # The XY image starts the build; the Cell Browser's page and the page's strips wait on it too, each under its own owner, and
    # each is called once when it lands (the Cell Browser's page asking for two channels is still one waiter).
    ctx, _w, release, collect = _held_build(page, monkeypatch)
    calls: list = []
    assert collect.flatfield_field_async(ctx, "gfp", None, "0", "A01", lambda: calls.append("xy"), "page.xy") == (None, True)
    assert collect.flatfield_for_strips(ctx, "gfp", "0", "A01", lambda: calls.append("strips"), "page.strips")[3] is True
    st = ctx.runtime.cell_browser.state
    _choose(ctx, "planes")
    ctx.widgets.get("_cell_browser_generate_btn").click()
    assert st.flat_waiting is not None
    (owners,) = ctx.state.review_image.flatfield_waiters.values()
    assert list(owners) == ["page.xy", "page.strips", "cell_browser"]
    release.set()
    qtbot.waitUntil(lambda: calls == ["xy", "strips"] and st.loaded == 2 and ctx.runtime.cell_browser.grid.count() == 2,
                    timeout=20000)


def test_a_dataset_load_during_the_build_calls_back_and_drops_the_old_page(qtbot, page, monkeypatch):
    # The build a dataset load drops still ends for its callers, so no one waits for ever; nothing of the old dataset is cached,
    # and the Cell Browser's held page (the old dataset's cells) is not loaded against the new one.
    ctx, _w, release, collect = _held_build(page, monkeypatch)
    painted: list = []
    assert collect.flatfield_field_async(ctx, "gfp", None, "0", "A01", lambda: painted.append("xy"), "page.xy") == (None, True)
    st = ctx.runtime.cell_browser.state
    _choose(ctx, "planes")
    ctx.widgets.get("_cell_browser_generate_btn").click()
    assert st.flat_waiting is not None
    ctx.state.review_image.clear_caches()
    release.set()
    qtbot.waitUntil(lambda: painted == ["xy"], timeout=20000)
    qtbot.wait(100)
    assert st.flat_waiting is None and st.loaded == 0 and ctx.runtime.cell_browser.grid.count() == 0
    assert ctx.state.review_image.flatfield_field_cache == {}


# ── what the squares are drawn with ────────────────────────────────────────────────────────────────────────────────

def test_a_skipped_square_is_drawn_with_a_dashed_frame_and_its_words(qtbot, tmp_path, monkeypatch):
    """Measured on the pixels the tile paints, not on a list of what it means to: a skipped square carries the hairline frame and
    the ``no mask`` chip across its middle, a flanking square neither."""
    from PySide6.QtGui import QColor

    from review.features.image_browser.cell_browser.tiles_view import StripTileWidget
    from ui import theme

    w = _gap_world(tmp_path, monkeypatch)
    tile = _strip(w, 1)
    widget = StripTileWidget(w.ctx, w.descriptor(1), tile)
    qtbot.addWidget(widget)
    shot = widget.grab().toImage()
    kinds = [sq.kind for sq in tile.squares]
    hairline, canvas = QColor(theme.Colors.hairline), QColor(theme.Colors.canvas)

    def top_edge(k):
        rect = widget.square_rects()[k]
        return {shot.pixelColor(x, rect.top()).name() for x in range(rect.left(), rect.right())}

    def chip_ground(k):
        """The painted pixel on the top row of where the ``no mask`` chip goes, and the square's own picture there."""
        rect = widget.square_rects()[k]
        chip = StripTileWidget.chip_rect(widget.label_font(), rect, "no mask", True)
        pix = widget._pixmaps[k].toImage()
        # The chip's top row (its ground, clear of every glyph's anti-aliasing), at its left end but over the square's picture: a
        # crop narrower than the square leaves a canvas margin either side, where a chip and no chip look alike.
        x, y = max(chip.left() + 1, rect.x() + (rect.width() - pix.width()) // 2 + 1), chip.top()
        picture = pix.pixelColor(x - rect.x() - (rect.width() - pix.width()) // 2, y - rect.y() - (rect.height() - pix.height()) // 2)
        return shot.pixelColor(x, y), picture

    def blended(picture):          # the chip's ground: the canvas at alpha 210 over the picture
        return [round((210 * c + (255 - 210) * p) / 255) for c, p in zip(canvas.getRgb()[:3], picture.getRgb()[:3])]

    skipped, flank = kinds.index(tc.SKIPPED), kinds.index(tc.FLANK)
    assert hairline.name() in top_edge(skipped) and hairline.name() not in top_edge(flank)
    drawn, picture = chip_ground(skipped)
    assert all(abs(a - b) <= 3 for a, b in zip(drawn.getRgb()[:3], blended(picture))), "the no-mask chip is across the skipped square"
    drawn, picture = chip_ground(flank)
    assert all(abs(a - b) <= 3 for a, b in zip(drawn.getRgb()[:3], picture.getRgb()[:3])), "and not across a flanking one"
    assert blended(picture) != list(picture.getRgb()[:3]), "the fixture is one where a chip and no chip differ"


def test_a_plane_a_member_lacks_is_not_a_measured_zero(tmp_path, monkeypatch):
    # The cropped volume holds NaN, not 0, on the planes the member lacks: with no shared window (the auto 1st to 99th percentile),
    # a zero would pull the window's floor down and every square would be drawn brighter than its own pixels make it.
    w = _gappy_world(tmp_path, monkeypatch)
    cache: dict = {}
    stacks = tl._channel_stacks(w.ctx, cache, w.descriptor(SHAPED), ["gfp"], False, None)
    planes = tuple(range(11))
    volume = tl._crop_volume(stacks[0], planes, [3, 4, 5, 6, 7], (0, 0, 8, 8), w.labels.shape[1:])
    assert np.isnan(volume[[1, 2, 4]]).all() and not np.isnan(volume[[0, 3]]).any()
    tile = tl.compose_cell_strip(w.ctx, w.descriptor(SHAPED), ["gfp"], False, {})          # no LUT: the auto window
    assert all(int(sq.rgb.max()) == 0 for sq in tile.squares if sq.number in (5, 6, 8)), "a plane with no image is black"


def test_dividing_crop_by_crop_is_dividing_the_stack(world):
    # The field is divided out of each crop, not out of a whole-stack copy: the pixels are the same, byte for byte.
    from review.domain.side_views import flatfielded

    field = _stepped_field(world)
    cache = _flat_cache(world, field)
    stacks = tl._channel_stacks(world.ctx, cache, world.descriptor(SHAPED), ["gfp"], False, None)
    stack, held, kept = stacks[0]
    assert kept is field, "the field is kept beside the stack and divided per crop"
    assert np.array_equal(stack, tl.channel_stack(world.ctx, {}, "A01", "gfp", "F001", "0", False, None)[0]), "the stack is as read"
    box = (10, 140, 50, 190)
    got = tl._crop_volume(stacks[0], tuple(range(11)), list(range(11)), box, field.shape)
    whole = flatfielded(stack, field, False)[:, box[0]:box[2], box[1]:box[3]]
    assert np.array_equal(got, whole)
    assert cache.get(tl.FLAT_DIVIDED) and not cache.get(tl.FLAT_REFUSED)


def test_a_field_of_another_shape_is_not_divided_and_is_said(world, qtbot):
    cache = _flat_cache(world, np.ones((4, 4), np.float32))
    tile = tl.compose_cell_strip(world.ctx, world.descriptor(SHAPED), ["gfp"], False, cache, lut_by_channel=LUT)
    assert [_green(sq) for sq in tile.squares] == [30, 40, 50, 60, 70, 80, 90]
    assert cache.get(tl.FLAT_REFUSED) and not cache.get(tl.FLAT_DIVIDED)
    loader = worker.CellImageLoader(world.ctx)
    done: list = []
    loader.page_finished.connect(done.append)
    loader.load_page([world.descriptor(SHAPED)], 0, ["gfp"], False, 1, tile_mode=tc.PLANES,
                     flat={("A01", "0", "gfp"): (np.ones((4, 4), np.float32), False)})
    qtbot.waitUntil(lambda: bool(done), timeout=20000)
    assert done[0]["flat_refused"] and not done[0]["flat_divided"]


@pytest.mark.parametrize("range_index", [None, [2, 8]], ids=["every plane", "planes 3 to 9"])
def test_a_gaussian_field_is_the_run_s_one_field_of_the_stack_divided_crop_by_crop(world, range_index):
    # ``gaussian`` is one field per field and channel from the mean of the planes the run considers (Q209), estimated on the
    # loader and divided out crop by crop like a built field. The oracle is the run's own estimate on its own read of the member.
    # Wrong implementations: each plane's own field (the planes differ, 30 to 90), the mean of every page under a range.
    import pipeline.flatfield as ffc
    from pipeline.zstack import ZSpec
    from pipeline.zstack_volume import _gaussian_fields, load_volume

    import tifffile

    from review.data import image_discovery as D

    block = world.ctx.state.dataset.pipeline_info["z"]
    if range_index is not None:
        block["range_index"] = range_index
    # Each plane a left-to-right gradient of its own strength, so no plane's field is another's or the mean's, and the mean of
    # planes 3 to 9 is not the mean of all eleven.
    depth, height, width = tl.channel_stack(world.ctx, {}, "A01", "gfp", "F001", "0", False, None)[0].shape
    ramp = np.linspace(-1.0, 1.0, width, dtype=np.float32)
    stack_in = np.stack([np.tile(400 + 30 * (k + 1) ** 2 * ramp, (height, 1)) for k in range(depth)]).astype(np.uint16)
    tifffile.imwrite(world.raw.disk_path, stack_in, photometric="minisblack", metadata={"axes": "ZYX"})
    D.invalidate_decode_cache()
    cache = {tl.FLAT: {("A01", "0", "gfp"): (None, True)}}
    tile = tl.compose_cell_strip(world.ctx, world.descriptor(SHAPED), ["gfp"], False, cache, lut_by_channel={"gfp": (0.0, 2.0)})
    raw = tl.channel_stack(world.ctx, {}, "A01", "gfp", "F001", "0", False, None)[0]
    nir, _s, _a, _c = load_volume(world.raw.disk_path, [], [], None, ZSpec.from_block(block))
    run = _gaussian_fields("g", [], nir, [])["g"]
    stack, _, kept = tl._channel_stacks(world.ctx, cache, world.descriptor(SHAPED), ["gfp"], False, None)[0]
    assert np.array_equal(kept, run), "the field is the run's, to the byte"
    every_page = ffc.estimate_gaussian_flatfield(raw.astype(np.float32).mean(axis=0))
    if range_index is not None:
        assert not np.array_equal(run, every_page), "the fixture tells the range's mean from every page's"
    per_plane = [ffc.apply_flatfield(raw[k].astype(np.float32), ffc.estimate_gaussian_flatfield(raw[k].astype(np.float32)))
                 for k in range(len(raw))]
    assert np.array_equal(stack, raw), "the stack is kept as read: the field is divided per crop"
    assert cache.get(tl.FLAT_DIVIDED) and not cache.get(tl.FLAT_REFUSED)
    assert len(tile.squares) == 7
    box = (10, 140, 50, 190)
    got = tl._crop_volume((stack, _, kept), tuple(range(11)), list(range(11)), box, run.shape)
    planes = np.stack([ffc.apply_flatfield(raw[k].astype(np.float32), run) for k in range(len(raw))])
    assert np.array_equal(got, planes[:, box[0]:box[2], box[1]:box[3]])
    assert not np.allclose(got, np.stack(per_plane)[:, box[0]:box[2], box[1]:box[3]], rtol=1e-4), "the fixture tells each plane's own field from the run's"
def test_finishing_a_page_after_its_buttons_are_gone_raises_nothing(qtbot, page):
    import shiboken6

    ctx, _w = page
    shiboken6.delete(ctx.runtime.cell_browser.generate_btn)
    C._set_apply_busy(ctx, False)          # a page torn down while its last page composed: nothing to re-enable, and no error


# ── what a held or estimating page says, and what a hold keeps ─────────────────────────────────────────────────────────

def test_a_held_page_says_it_is_waiting_for_the_flat_field_until_it_lands(qtbot, page, monkeypatch):
    # The Segmentation page started the build and the status line has moved on since: the count line is where the wait is said.
    ctx, _w, release, collect = _held_build(page, monkeypatch)
    assert collect.flatfield_field_async(ctx, "gfp", None, "0", "A01", lambda: None, "page.xy") == (None, True)
    st = ctx.runtime.cell_browser.state
    _choose(ctx, "planes")
    ctx.widgets.get("_cell_browser_generate_btn").click()
    label = ctx.widgets.get("_cell_browser_count_label")
    assert st.flat_waiting is not None and C.FLAT_WAITING in label.text()
    release.set()
    qtbot.waitUntil(lambda: st.loaded == 2 and not st.loading_page and ctx.runtime.cell_browser.grid.count() == 2, timeout=20000)
    assert C.FLAT_WAITING not in label.text() and C.FLAT_APPLIED in label.text()


def _stub_flat(monkeypatch, state, world):
    """``flatfield_for_strips`` answering a built field of the frame's shape, or pending while ``state["pending"]``, or a field that
    could not be built while ``state["fail"]``; ``state["ready"]`` is the callback the Cell Browser gave the build, to call when the
    test lands it."""
    field = np.ones(world.labels.shape[1:], np.float32)

    def answer(ctx, channel, tp, well, on_ready, owner=None):
        state["ready"] = on_ready
        return (("field", 1, 0), None, False, True) if state["pending"] else (("field", 1, 1), None, False, False) if state.get(
            "fail") else (("field", 1, 1), field, False, False)

    monkeypatch.setattr(C, "flatfield_for_strips", answer)


def test_a_redraw_held_for_the_flat_field_keeps_the_tiles_and_says_so_then_redraws(qtbot, page, monkeypatch):
    ctx, _w = page
    st = ctx.runtime.cell_browser.state
    ctx.state.review_image.image_source = "flatfield"
    state = {"pending": False, "fail": True}        # a field that cannot be built: the gallery says so, and a held redraw keeps it said
    _stub_flat(monkeypatch, state, _w)
    _choose(ctx, "planes")
    before = _generate(qtbot, ctx)
    qtbot.waitUntil(lambda: C.FLAT_FAILED in ctx.widgets.get("_cell_browser_count_label").text(), timeout=20000)
    gen = ctx.runtime.cell_browser.gen
    state["pending"] = True
    C.redraw_outlines(ctx, "A01")
    grid = ctx.runtime.cell_browser.grid
    assert [grid.itemAt(i).widget() for i in range(grid.count())] == before, "the tiles stay on the page while it waits"
    assert ctx.runtime.cell_browser.gen == gen, "nothing in flight was dropped for a redraw that has not started"
    label = ctx.widgets.get("_cell_browser_count_label").text()
    assert C.FLAT_WAITING in label and C.FLAT_FAILED in label, "the tiles shown are still raw, and the line still says so"
    state["pending"], state["fail"] = False, False
    state["ready"]()
    qtbot.waitUntil(lambda: not st.loading_page and grid.count() == 2 and grid.itemAt(0).widget() not in before, timeout=20000)
    qtbot.waitUntil(lambda: C.FLAT_APPLIED in ctx.widgets.get("_cell_browser_count_label").text(), timeout=20000)
    label = ctx.widgets.get("_cell_browser_count_label").text()
    assert C.FLAT_WAITING not in label and C.FLAT_FAILED not in label


def test_a_gaussian_page_says_what_estimating_costs_while_it_loads(qtbot, page, monkeypatch):
    ctx, _w = page
    st = ctx.runtime.cell_browser.state
    ctx.state.review_image.image_source = "flatfield"
    monkeypatch.setattr(C, "flatfield_for_strips", lambda *a, **k: (("gaussian",), None, True, False))
    _choose(ctx, "planes")
    ctx.widgets.get("_cell_browser_generate_btn").click()
    label = ctx.widgets.get("_cell_browser_count_label")
    # Said the moment the page starts (the loader's results arrive through the event loop, which has not run yet).
    assert C.FLAT_ESTIMATING in label.text()
    assert f"about {C.GAUSSIAN_SECONDS_PER_FIELD} s a field and channel" in C.FLAT_ESTIMATING
    qtbot.waitUntil(lambda: not st.loading_page and ctx.runtime.cell_browser.grid.count() == 2, timeout=20000)
    assert C.FLAT_ESTIMATING not in label.text() and C.FLAT_APPLIED in label.text()
    C.redraw_outlines(ctx, "A01")                        # a mask edit composes the gallery again, estimating again
    assert C.FLAT_ESTIMATING in label.text()
    qtbot.waitUntil(lambda: not st.loading_page and ctx.runtime.cell_browser.grid.count() == 2, timeout=20000)
    assert C.FLAT_ESTIMATING not in label.text()


def test_a_built_field_page_does_not_say_it_estimates(qtbot, page, monkeypatch):
    ctx, _w = page
    ctx.state.review_image.image_source = "flatfield"
    _stub_flat(monkeypatch, {"pending": False}, _w)
    _choose(ctx, "planes")
    ctx.widgets.get("_cell_browser_generate_btn").click()
    assert C.FLAT_ESTIMATING not in ctx.widgets.get("_cell_browser_count_label").text()
    qtbot.waitUntil(lambda: ctx.runtime.cell_browser.grid.count() == 2, timeout=20000)


def test_a_load_next_held_beside_a_redraw_is_not_dropped_and_runs_first(monkeypatch):
    calls = []
    monkeypatch.setattr(C, "flatfield_for_strips", lambda ctx, channel, tp, well, on_ready, **_kw: (("field", 1, 0), None, False, True))
    ctx, st = _cb_ctx("flatfield")
    assert C.flat_plans(ctx, _cells(), lambda: calls.append("redraw"), C.REDRAW) is None
    assert C.flat_plans(ctx, _cells(), lambda: calls.append("next 1"), C.LOAD_NEXT) is None
    assert C.flat_plans(ctx, _cells(), lambda: calls.append("next 2"), C.LOAD_NEXT) is None    # pressed again: the same page
    C._flat_ready(ctx)
    assert calls == ["next 2", "redraw"] and st.flat_waiting is None


def test_a_hold_from_before_a_dataset_load_is_not_carried_into_the_new_one(monkeypatch):
    calls = []
    monkeypatch.setattr(C, "flatfield_for_strips", lambda ctx, channel, tp, well, on_ready, **_kw: (("field", 1, 0), None, False, True))
    ctx, st = _cb_ctx("flatfield")
    C.flat_plans(ctx, _cells(), lambda: calls.append("old redraw"), C.REDRAW)
    ctx.state.review_image.flatfield_generation = 1
    C.flat_plans(ctx, _cells(), lambda: calls.append("new page"), C.LOAD_NEXT)
    C._flat_ready(ctx)
    assert calls == ["new page"]


# ── round 5: what a strip page holds, and a field the run's range cannot be made from ─────────────────────────────────

def test_a_gaussian_field_the_member_cannot_give_is_said_and_the_planes_are_drawn_undivided(tmp_path, monkeypatch):
    # The run considered planes 5 to 9 (range [4, 8]); this member holds no plane 5, so no field of the run's can be made from it.
    # The strip is still drawn, undivided, and the page says the flat field was not applied (FLAT_REFUSED → FLAT_FAILED). Wrong
    # implementations: the ValueError reaching the loader (a "No image" tile, said nowhere), a field from the planes it does hold.
    w = _gappy_world(tmp_path, monkeypatch)
    w.ctx.state.dataset.pipeline_info["z"]["range_index"] = [4, 8]
    cache = {tl.FLAT: {("A01", "0", "gfp"): (None, True)}}
    tile = tl.compose_cell_strip(w.ctx, w.descriptor(SHAPED), ["gfp"], False, cache, lut_by_channel=LUT)
    plain = tl.compose_cell_strip(w.ctx, w.descriptor(SHAPED), ["gfp"], False, {}, lut_by_channel=LUT)
    assert tile is not None and cache.get(tl.FLAT_REFUSED) and not cache.get(tl.FLAT_DIVIDED)
    assert all(np.array_equal(a.rgb, b.rgb) for a, b in zip(tile.squares, plain.squares)), "the planes are drawn undivided"


def test_a_page_whose_field_cannot_be_made_draws_the_strip_and_the_count_line_says_so(qtbot, tmp_path, monkeypatch, page):
    # Through the real page and loader: Generate on the flat-field Stage with the gaussian method, the run's range naming a plane
    # the member lacks. The strip lands, undivided, and the count line says the flat field could not be built.
    ctx, _w = page
    gap = _gappy_world(tmp_path, monkeypatch)
    gap.ctx.state.dataset.pipeline_info["z"]["range_index"] = [4, 8]
    ctx.state.dataset.pipeline_info = gap.ctx.state.dataset.pipeline_info
    cells = [gap.descriptor(SHAPED)]
    monkeypatch.setattr(C, "collect_cells", lambda *_a, **_k: list(cells))
    monkeypatch.setattr(C, "flatfield_for_strips", lambda *_a, **_k: (("gaussian",), None, True, False))
    ctx.state.review_image.image_source = "flatfield"
    _choose(ctx, "planes")
    (tile,) = _generate(qtbot, ctx)
    assert type(tile).__name__ == "StripTileWidget"
    label = ctx.widgets.get("_cell_browser_count_label").text()
    assert C.FLAT_FAILED in label and C.FLAT_APPLIED not in label


def _arrays_in(value, seen=None) -> list:
    """Every ndarray reachable from *value* through dicts, tuples and lists (what a page's cache keeps alive)."""
    seen = set() if seen is None else seen
    if id(value) in seen:
        return []
    seen.add(id(value))
    if isinstance(value, np.ndarray):
        return [value]
    if isinstance(value, dict):
        return [a for v in list(value.keys()) + list(value.values()) for a in _arrays_in(v, seen)]
    if isinstance(value, (tuple, list)):
        return [a for v in value for a in _arrays_in(v, seen)]
    return []


def test_a_page_holds_one_fields_channel_stacks_at_a_time(world, monkeypatch):
    # Field 1's raw stack is let go once field 2 is composed: a page that visits fifty fields must not hold fifty ~92 MB stacks.
    # Wrong implementation: a stack kept per field (each passes every pixel test, and the memory is the defect).
    fovs = _fields(world, monkeypatch, 2)
    read: list = []
    real = frame_load.field_stack
    monkeypatch.setattr(frame_load, "field_stack", lambda ref, **kw: read.append((ref, real(ref, **kw))) or read[-1][1])
    cache: dict = {}
    for fov in fovs:
        desc = CellDescriptor(well="A01", fov=fov, tp_token="0", timepoint_h=0.0, filename="f", nucleus_id=str(SHAPED), row_idx=0,
                              centroid_row=32.0, centroid_col=0.0)
        assert tl.compose_cell_strip(world.ctx, desc, ["gfp"], False, cache, lut_by_channel=LUT) is not None
    raws = [arr for ref, arr in read if "gfp" in f"{ref.disk_path} {ref.zip_member}".lower()]   # the label stacks are read too
    assert len(raws) == 2, f"one gfp member read per field: {[(r.disk_path, r.zip_member) for r, _a in read]}"
    first, second = raws
    held = {id(a) for a in _arrays_in(cache)}
    assert id(second) in held and id(first) not in held


def test_a_fields_cells_are_found_by_one_pass_over_its_label_stack(world, monkeypatch):
    # The tile's site (cell_crop.volume_site) and the strip's table (_tiles_load._field_table) share the field's StackObjects.
    # Wrong implementation: each building its own (two whole-stack find_objects passes per field).
    from review.data import cell_crop

    made: list = []

    class Counted(cell_crop.StackObjects):
        def __init__(self, stack):
            made.append(1)
            super().__init__(stack)

    monkeypatch.setattr(cell_crop, "StackObjects", Counted)
    cache: dict = {}
    for nid in (SHAPED, LOW):
        assert tl.compose_cell_strip(world.ctx, world.descriptor(nid), ["gfp"], False, cache, lut_by_channel=LUT) is not None
    assert made == [1]


def test_a_cell_the_strips_table_does_not_hold_is_said_not_left_blank(world, monkeypatch):
    real = tl._field_table

    def without(ctx, cache, desc):
        shape, planes, cells = real(ctx, cache, desc)
        return shape, planes, {k: v for k, v in cells.items() if k != SHAPED}

    monkeypatch.setattr(tl, "_field_table", without)
    notes: dict = {}
    assert tl.compose_cell_strip(world.ctx, world.descriptor(SHAPED), ["gfp"], False, {}, lut_by_channel=LUT, frame_notes=notes) is None
    assert notes == {("A01", "0", "F001"): f"Nucleus {SHAPED} is not in the segmentation mask of A01, field F001, timepoint 0."}
