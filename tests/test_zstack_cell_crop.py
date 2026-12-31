"""A cell tile of a whole-volume dataset is the cell's own centre plane, on both tile surfaces.

No app is built. A whole-volume field is served through the real decode door: an 11-plane raw stack whose plane *k* holds the
value ``10 * k`` inside the cells, and the run's label stack of the measured planes, tagged with the acquisition plane each
page is. Cell 7 is centred on plane 6 (it lies on planes 4 to 8, with a disc that shrinks away from plane 6, so each plane has
its own outline), where the stack's middle plane is 5: a tile read from the middle, from page 0 or from a projection cannot
give 60 and plane 6's outline.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from pipeline.zstack import write_stack
from review.core.dataset_state import DatasetState
from review.core.image_view_state import ImageViewState
from review.data import cell_crop, frame_load, mask_source, volume_mask
from review.data import image_discovery as D
from review.data.cell_crop import bbox_for, load_cell, outline, volume_plane_for
from review.domain.z_view import VOLUME_TILES_NOTE, tiles_note
from review.features.image_browser.cell_browser import worker
from review.features.image_browser.cell_browser.collect import CellDescriptor
from tests._real_state import app_state, viewer_ctx

H, W, DEPTH = 64, 270, 11
SHAPED = 7           # centred on plane 6, a different disc on each of planes 4 to 8
LOW = 3              # centred on plane 5 (planes 4 to 6): its number is 6, the token's own example
MANY = list(range(1, 11))


def _disc(row, col, radius):
    yy, xx = np.indices((H, W))
    return (yy - row) ** 2 + (xx - col) ** 2 <= radius**2


def _centre(cell):
    return 15 + 25 * (cell - 1)


def _labels(kept):
    """The label stack of the measured planes *kept*: ten cells, each on planes 4 to 8 with a disc of radius 3 (the shaped one
    shrinks away from plane 6: radius 6, 5, 4 on planes 6, 5/7, 4/8), except cell 3, which is on planes 4 to 6."""
    stack = np.zeros((len(kept), H, W), np.int32)
    for page, plane in enumerate(kept):
        for cell in MANY:
            if cell == SHAPED and 4 <= plane <= 8:
                stack[page][_disc(32, _centre(cell), 6 - abs(plane - 6))] = cell
            elif cell == LOW and 4 <= plane <= 6:
                stack[page][_disc(32, _centre(cell), 3)] = cell
            elif cell not in (SHAPED, LOW) and 4 <= plane <= 8:
                stack[page][_disc(32, _centre(cell), 3)] = cell
    return stack


class _World:
    """A one-field whole-volume dataset on disk, its scan served to ``frame_load`` and the decode door counted."""

    def __init__(self, tmp_path, monkeypatch, kept=tuple(range(DEPTH))):
        D.invalidate_decode_cache()
        volume_mask.clear_edited()
        self.kept = tuple(kept)
        self.labels = _labels(self.kept)
        raw = np.zeros((DEPTH, H, W), np.uint16)
        for plane in range(DEPTH):
            raw[plane][self.labels.max(axis=0) > 0] = 10 * plane
        corrected = np.zeros((len(self.kept), H, W), np.uint16)
        for page, plane in enumerate(self.kept):
            corrected[page][self.labels.max(axis=0) > 0] = 10 * plane + 1
        write_stack(tmp_path / "A01_GFP_F001_0.tif", raw, z_step_um=None)
        write_stack(tmp_path / "A01_GFP_F001_0_tophat.tif", corrected, z_step_um=None, plane_indices=list(self.kept))
        write_stack(tmp_path / "A01_DAPI_F001_0_labels.tif", self.labels, z_step_um=None, plane_indices=list(self.kept))
        self.raw = D.ImgRef(disk_path=tmp_path / "A01_GFP_F001_0.tif")
        self.tophat = D.ImgRef(disk_path=tmp_path / "A01_GFP_F001_0_tophat.tif")
        self.mask = D.ImgRef(disk_path=tmp_path / "A01_DAPI_F001_0_labels.tif")

        def scan(ctx, cache, well, chan_lower, *, use_tophat=False, **_kw):
            cache.setdefault((well, "__mask__", "raw"), {("F001", "0"): self.mask})
            return {("F001", "0"): self.tophat if use_tophat else self.raw}

        monkeypatch.setattr(frame_load, "load_well_channel", scan)
        dataset = DatasetState()
        dataset.data_dir = tmp_path
        dataset.pipeline_info = {"nuclear_token": "dapi", "z": {
            "handling": "volume", "planes_total": DEPTH, "plane_indices": list(self.kept), "page0_wells": []}}
        self.ctx = viewer_ctx(state=app_state(dataset=dataset, image_view=ImageViewState()),
                                   features=SimpleNamespace(service=lambda *_a, **_k: None,
                                                            query=lambda *_a, default=None, **_k: default))
        self.stack_reads = 0
        real = volume_mask.stack_of

        def counted(*args, **kwargs):
            self.stack_reads += 1
            return real(*args, **kwargs)

        monkeypatch.setattr(volume_mask, "stack_of", counted)

    def crops(self, nucleus_id, **kw):
        return load_cell(self.ctx, well="A01", fov="F001", tp="0", nucleus_id=nucleus_id, channels=["gfp"], **kw)

    def descriptor(self, nucleus_id):
        return CellDescriptor(well="A01", fov="F001", tp_token="0", timepoint_h=0.0, filename="f",
                              nucleus_id=str(nucleus_id), row_idx=0, centroid_row=32.0, centroid_col=float(_centre(nucleus_id)))

    def tile(self, nucleus_id, cache=None, **kw):
        return worker.compose_cell_rgb(self.ctx, self.descriptor(nucleus_id), ["gfp"], True, {} if cache is None else cache,
                                       lut_by_channel={"gfp": (0.0, 255.0)}, **kw)


@pytest.fixture(autouse=True)
def _leave_the_process_wide_caches_empty():
    """Every test here builds a world that fills the decode cache, the edited-stack store and the mask source, and several build it
    by hand rather than through ``world``, so no per-test cleanup reaches them all. Whatever one leaves is read, in the same process,
    by a test that counts what a release freed (``test_idle_memory``)."""
    yield
    D.invalidate_decode_cache()
    volume_mask.clear_edited()
    mask_source.clear_mask_source()


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = _World(tmp_path, monkeypatch)
    yield w
    D.invalidate_decode_cache()
    volume_mask.clear_edited()
    mask_source.clear_mask_source()


def test_the_crop_and_its_outline_come_from_the_cells_centre_plane(world):
    crops = world.crops(SHAPED)
    crop = crops.crops["gfp"]
    assert crop.max() == 60.0, "plane 6 holds 60; the stack's middle plane (5) would read 50, page 0 would read 0"
    page = world.labels[6]
    r0, c0, r1, c1 = bbox_for(page, SHAPED, cell_crop.CELL_PAD_PX)
    assert crop.shape == (r1 - r0, c1 - c0), "the crop box is the cell's slice on plane 6"
    expected = outline(page[r0:r1, c0:c1], SHAPED)
    assert expected.sum() > 0
    assert np.array_equal(crops.outline, expected)
    assert not np.array_equal(outline(world.labels[5][r0:r1, c0:c1], SHAPED), expected), "the fixture's planes differ in shape"


def test_the_corrected_image_is_read_at_the_same_plane(world):
    crop = world.crops(SHAPED, use_tophat=True).crops["gfp"]
    assert crop.max() == 61.0


def test_the_centre_plane_rounds_half_up_and_maps_through_the_indices(tmp_path, monkeypatch):
    # The run kept acquisition planes 0, 2, 4, 6, 8, 10; cell 1 is on measured planes 2 and 3 (acquisition 4 and 6), whose
    # voxel-mean Z on the measured axis is 2.5: half up is measured plane 3, acquisition plane 6, not the even 2 (acquisition 4).
    w = _World(tmp_path, monkeypatch, kept=(0, 2, 4, 6, 8, 10))
    stack = np.zeros((6, H, W), np.int32)
    stack[2][_disc(32, 15, 3)] = 1
    stack[3][_disc(32, 15, 3)] = 1
    write_stack(tmp_path / "A01_DAPI_F001_0_labels.tif", stack, z_step_um=None, plane_indices=list(w.kept))
    D.invalidate_decode_cache()
    volume_mask.clear_edited()
    assert volume_plane_for(w.ctx, "A01", "F001", "0", 1) == 6
    assert w.crops(1).crops["gfp"].max() == 60.0, "read at acquisition plane 6 (page 3 of the labels, page 6 of the raw member)"
    assert w.crops(1, use_tophat=True).crops["gfp"].max() == 61.0, "the corrected stack holds six pages: plane 6 is its page 3"


def test_the_cell_browser_and_the_popup_agree(world):
    cache: dict = {}
    popup = world.crops(SHAPED)
    tile = world.tile(SHAPED, cache)
    assert volume_plane_for(world.ctx, "A01", "F001", "0", SHAPED, cache=cache) == 6
    yellow = (tile[..., 0] == 255) & (tile[..., 1] == 255) & (tile[..., 2] == 0)
    assert int(tile[~yellow].max()) == 60, "the tile's pixels are plane 6's"
    assert yellow.sum() > 0
    assert yellow.shape == popup.outline.shape and np.array_equal(yellow, popup.outline), "one outline on both surfaces"


def test_the_field_stack_is_decoded_once_for_many_tiles(world, monkeypatch):
    import pipeline.zstack_cells as cells

    solved = []
    real = cells.cell_centre_planes
    monkeypatch.setattr(cells, "cell_centre_planes", lambda *a, **k: solved.append(1) or real(*a, **k))
    cache: dict = {}
    for cell in MANY:
        assert world.tile(cell, cache) is not None
    assert world.stack_reads == 1, "ten tiles of one field read its label stack once"
    assert len(solved) == 1, "and work out every cell's centre plane once"
    world.stack_reads = 0
    shared: dict = {}
    for cell in MANY:
        assert world.crops(cell, cache=shared).problem == ""
    assert world.stack_reads == 0, "the popup's loads share the Cell Browser's decode of the stack"


def test_the_tile_token_reads_center(world):
    cache: dict = {}
    assert worker.centre_plane_token(world.ctx, world.descriptor(LOW), ["gfp"], cache) == "Z:center 6/11"
    assert worker.centre_plane_token(world.ctx, world.descriptor(SHAPED), ["gfp"], cache) == "Z:center 7/11"


def test_the_token_of_a_strided_run_names_the_acquisition_plane(tmp_path, monkeypatch):
    w = _World(tmp_path, monkeypatch, kept=(0, 2, 4, 6, 8, 10))
    assert worker.centre_plane_token(w.ctx, w.descriptor(SHAPED), ["gfp"], {}) == "Z:center 7/11"


def test_the_loader_hands_the_token_to_the_tile(world, qtbot):
    descs = [world.descriptor(LOW)]
    loader = worker.CellImageLoader(world.ctx)
    got = []
    loader.cell_ready.connect(got.append)
    with qtbot.waitSignal(loader.page_finished, timeout=20000):
        loader.load_page(descs, 0, ["gfp"], True, 1)
    assert [p["z_token"] for p in got] == ["Z:center 6/11"]
    from review.features.image_browser.cell_browser.controller import make_cell_thumb

    thumb = make_cell_thumb(world.ctx, got[0]["rgb"], got[0]["desc"], got[0]["z_token"])
    assert thumb.toolTip().endswith("\nZ:center 6/11")


def test_the_popup_chip_names_the_centre_plane(world):
    pytest.importorskip("PySide6")
    from review.core.cell_viewer_view import CellAddress, measured_chips

    chips = measured_chips(world.ctx, CellAddress("A01", "F001", "0", SHAPED), ["gfp"])
    assert chips == {"gfp": "Centre plane 7 of 11 · measured as a whole volume"}


def test_the_tiles_note_says_the_tile_is_the_centre_plane():
    assert tiles_note({"handling": "volume", "planes_total": 11}, wells={}) == "Tiles show each cell's centre plane."
    assert VOLUME_TILES_NOTE == "Tiles show each cell's centre plane."


def test_a_saved_correction_moves_the_cells_centre_plane(world):
    """Where the cell sits is where the corrections put it: this one removes the shaped cell from planes 7 and 8, so it is
    centred on plane 5 (a tile of the uncorrected labels would show plane 6)."""
    def edit(ctx, well, fov, tp, original, plane_indices=None):
        out = np.array(original)
        for page, plane in enumerate(plane_indices):
            if plane >= 7:
                out[page][out[page] == SHAPED] = 0
        return out

    mask_source.register_mask_source(edit, lambda ctx, well: "one correction")
    volume_mask.clear_edited()
    assert volume_plane_for(world.ctx, "A01", "F001", "0", SHAPED) == 5
    assert world.crops(SHAPED).crops["gfp"].max() == 50.0


def test_a_cell_the_stack_does_not_hold_is_named(world):
    crops = world.crops(99)
    assert crops.problem == "Nucleus 99 is not in the segmentation mask of A01, field F001, timepoint 0."
    assert world.tile(99) is None


def test_a_cell_with_a_gap_still_gets_a_box_and_an_empty_outline(tmp_path, monkeypatch):
    """Planes 3 and 7 only: the mean is plane 5, which the cell does not occupy. The tile is still cut where the cell is."""
    w = _World(tmp_path, monkeypatch)
    stack = np.zeros((DEPTH, H, W), np.int32)
    stack[3][_disc(32, 15, 3)] = 1
    stack[7][_disc(32, 15, 3)] = 1
    write_stack(tmp_path / "A01_DAPI_F001_0_labels.tif", stack, z_step_um=None, plane_indices=list(range(DEPTH)))
    D.invalidate_decode_cache()
    volume_mask.clear_edited()
    crops = w.crops(1)
    assert crops.problem == ""
    assert not crops.outline.any(), "the centre plane holds none of the cell, so there is no slice to outline"
    assert crops.crops["gfp"].shape[0] > 0 and crops.crops["gfp"].shape[1] > 0


def test_a_2d_dataset_is_cut_as_before(tmp_path, monkeypatch):
    w = _World(tmp_path, monkeypatch)
    w.ctx.state.dataset.pipeline_info = {"z": {"handling": "max", "planes_total": DEPTH, "plane_indices": list(range(DEPTH))}}
    assert volume_plane_for(w.ctx, "A01", "F001", "0", SHAPED) is None


def test_one_cells_centre_plane_is_found_in_a_stack_of_many_cells():
    """The per-cell rule on a stack that holds other cells (it counted their voxels into the wrong row before), and a label the
    stack does not hold is refused, not placed on plane 0."""
    from pipeline.zstack_cells import cell_centre_plane, cell_centre_planes

    stack = np.zeros((6, 8, 8), np.int32)
    stack[1:4, 0:2, 0:2] = 1        # centred on measured plane 2
    stack[3:6, 4:6, 4:6] = 5        # centred on measured plane 4
    assert cell_centre_plane(stack, 1, [0, 2, 4, 6, 8, 10]) == 4
    assert cell_centre_plane(stack, 5, [0, 2, 4, 6, 8, 10]) == 8
    assert cell_centre_planes(stack, [0, 2, 4, 6, 8, 10]) == {1: 4, 5: 8}
    with pytest.raises(ValueError, match="Label 3 is not in this stack"):
        cell_centre_plane(stack, 3, [0, 2, 4, 6, 8, 10])


# ── the gap note: a cell with no pixels on its centre plane ──────────────────────

GAP_NOTE = "This cell has no pixels on its centre plane; outline not drawn."


def _gap_world(tmp_path, monkeypatch):
    """Cell 1 on planes 3 and 7 only: its mean is plane 5, which it does not occupy."""
    w = _World(tmp_path, monkeypatch)
    stack = np.zeros((DEPTH, H, W), np.int32)
    stack[3][_disc(32, 15, 3)] = 1
    stack[7][_disc(32, 15, 3)] = 1
    write_stack(tmp_path / "A01_DAPI_F001_0_labels.tif", stack, z_step_um=None, plane_indices=list(range(DEPTH)))
    D.invalidate_decode_cache()
    volume_mask.clear_edited()
    return w


def _popup(ctx, nucleus_id, qtbot, monkeypatch):
    from core import worker_bridge
    from review.core import cell_viewer_view as cv

    monkeypatch.setattr(worker_bridge, "run_off_thread", lambda fn, on_done, on_failed=None, **_k: on_done(fn()))
    monkeypatch.setattr(cv, "popup_channels", lambda _ctx: ["gfp"])
    viewer = cv.CellViewer(None, ctx, is_current=lambda _v: True)
    qtbot.addWidget(viewer)
    viewer.address = cv.CellAddress("A01", "F001", "0", nucleus_id)
    viewer.reload()
    return viewer


def test_a_cell_with_a_gap_says_so_on_the_tile_tooltip_and_in_the_popup(tmp_path, monkeypatch, qtbot):
    from review.features.image_browser.cell_browser.controller import make_cell_thumb

    w = _gap_world(tmp_path, monkeypatch)
    cache: dict = {}
    tile = w.tile(1, cache)
    assert tile is not None, "the footprint crop is kept: the tile is still cut where the cell is"
    note = worker.centre_plane_note(w.ctx, w.descriptor(1), cache)
    assert note == GAP_NOTE
    thumb = make_cell_thumb(w.ctx, tile, w.descriptor(1), worker.centre_plane_token(w.ctx, w.descriptor(1), ["gfp"], cache), note)
    assert thumb.toolTip().endswith("\nZ:center 6/11\n" + GAP_NOTE)
    assert worker.centre_plane_note(w.ctx, w.descriptor(SHAPED), {}) == "", "a cell on its centre plane says nothing"
    viewer = _popup(w.ctx, 1, qtbot, monkeypatch)
    lines = viewer._brightness.sentence().split("\n")
    assert GAP_NOTE in lines
    assert viewer._crops.crops["gfp"].shape[0] > 0, "and the popup still shows the footprint crop"


def test_the_popups_first_line_names_the_centre_plane(world, qtbot, monkeypatch):
    viewer = _popup(world.ctx, SHAPED, qtbot, monkeypatch)
    lines = viewer._brightness.sentence().split("\n")
    assert lines[0] == "Centre plane 7 of 11 · measured as a whole volume"
    assert GAP_NOTE not in lines


def _fields(world, monkeypatch, count):
    """The one field's files served as *count* fields, F001 to F00n, so a page can interleave more fields than the store holds."""
    fovs = [f"F{n:03d}" for n in range(1, count + 1)]

    def scan(ctx, cache, well, chan_lower, *, use_tophat=False, **_kw):
        cache.setdefault((well, "__mask__", "raw"), {(f, "0"): world.mask for f in fovs})
        return {(f, "0"): world.tophat if use_tophat else world.raw for f in fovs}

    monkeypatch.setattr(frame_load, "load_well_channel", scan)
    return fovs


def test_a_page_of_more_fields_than_the_store_holds_decodes_each_stack_once(world, monkeypatch):
    """A metric-sorted page interleaves its fields: tiles of field 1 come back after five other fields have gone through the
    four-stack store. Each cell's box and centre-plane labels are kept when the field's table is built, so no tile goes back."""
    assert volume_mask._EDITED_MAX == 4
    fovs = _fields(world, monkeypatch, 6)
    cache: dict = {}
    descs = {(cell, fov): CellDescriptor(well="A01", fov=fov, tp_token="0", timepoint_h=0.0, filename="f", nucleus_id=str(cell),
                                         row_idx=0, centroid_row=32.0, centroid_col=float(_centre(cell)))
             for cell in (1, 2, 3) for fov in fovs}
    page_cells = worker.page_cells_of(list(descs.values()))
    for cell in (1, 2, 3):
        for fov in fovs:
            desc = descs[(cell, fov)]
            assert worker.compose_cell_rgb(world.ctx, desc, ["gfp"], True, cache, lut_by_channel={"gfp": (0.0, 255.0)},
                                           page_cells=page_cells) is not None
            assert worker.centre_plane_token(world.ctx, desc, ["gfp"], cache) == ("Z:center 6/11" if cell == LOW else "Z:center 7/11")
    assert world.stack_reads == 6, "one decode per field, however the tiles are ordered"


def test_a_cell_the_stack_does_not_hold_reaches_the_pages_unshown_note(world, qtbot):
    sentence = "Nucleus 99 is not in the segmentation mask of A01, field F001, timepoint 0."
    notes: dict = {}
    assert worker.compose_cell_rgb(world.ctx, world.descriptor(99), ["gfp"], True, {}, frame_notes=notes) is None
    assert notes == {("A01", "0", "F001"): sentence}
    loader = worker.CellImageLoader(world.ctx)
    done = []
    loader.page_finished.connect(done.append)
    with qtbot.waitSignal(loader.page_finished, timeout=20000):
        loader.load_page([world.descriptor(99)], 0, ["gfp"], True, 1)
    assert done[0]["unshown"] == {sentence: 1}


def test_a_plane_the_run_did_not_measure_is_a_sentence_without_the_reads_repr(tmp_path, monkeypatch):
    w = _World(tmp_path, monkeypatch, kept=(0, 2, 4, 6, 8, 10))
    cache: dict = {(("A01"), "__mask__", "raw"): {("F001", "0"): w.mask}}
    notes: dict = {}
    assert frame_load.load_frame_array(w.ctx, cache, "A01", "GFP", "0", "F001", use_tophat=True, frame_notes=notes, plane=3) is None
    frame_note = notes[("A01", "0", "F001")]
    notes.clear()
    assert frame_load.load_mask_array(w.ctx, cache, "A01", "0", "F001", plane=3, frame_notes=notes) is None
    mask_note = notes[("A01", "0", "F001")]
    for note in (frame_note, mask_note):
        assert note == "Plane 4 is not held by this file (it holds planes 1, 3, 5, 7, 9, 11)."


def test_the_edited_stack_store_keeps_at_most_four_stacks_and_drops_the_oldest(world, monkeypatch):
    fovs = _fields(world, monkeypatch, 6)
    for fov in fovs:
        assert volume_mask.edited_stack(world.ctx, world.mask, "A01", fov, "0") is not None
    assert len(volume_mask._EDITED) == 4
    kept = [key[3] for key in volume_mask._EDITED]
    assert kept == fovs[2:], "the two oldest fields were dropped, the four newest kept in order"


# ── the same note through the real loader and controller ─────────────────────────

def test_the_gap_note_reaches_the_built_tile_through_the_loader_and_the_controller(tmp_path, monkeypatch, qtbot):
    """The path the app takes: the loader's ``cell_ready`` payload is handed to ``on_cell_ready``, which builds the tile."""
    from review.features.image_browser.cell_browser import controller

    w = _gap_world(tmp_path, monkeypatch)
    loader = worker.CellImageLoader(w.ctx)
    payloads: list = []
    loader.cell_ready.connect(payloads.append)
    with qtbot.waitSignal(loader.page_finished, timeout=20000):
        loader.load_page([w.descriptor(1)], 0, ["gfp"], True, 1)
    assert len(payloads) == 1 and payloads[0]["rgb"] is not None
    tiles: list = []
    grid = SimpleNamespace(count=lambda: len(tiles), insertWidget=lambda at, widget: tiles.insert(at, widget),
                           itemAt=lambda i: SimpleNamespace(widget=lambda: tiles[i]))
    w.ctx.runtime = SimpleNamespace(cell_browser=SimpleNamespace(gen=1, grid=grid, grid_host=None, extent_by_channel={}))
    for payload in payloads:
        controller.on_cell_ready(w.ctx, payload)
    assert len(tiles) == 1
    assert GAP_NOTE in tiles[0].toolTip().split("\n"), "the tile the controller built carries the sentence the loader sent"


def test_the_crop_box_is_the_cells_slice_on_its_centre_plane_not_its_footprint(tmp_path, monkeypatch):
    """Cell 1 is centred on plane 5 (radius 3) and reaches radius 8 on planes 4 and 6: its footprint over every plane is wider
    than its centre-plane slice, so a box taken from the footprint is a different shape."""
    w = _World(tmp_path, monkeypatch)
    stack = np.zeros((DEPTH, H, W), np.int32)
    stack[5][_disc(32, 40, 3)] = 1
    stack[4][_disc(32, 40, 8)] = 1
    stack[6][_disc(32, 40, 8)] = 1
    write_stack(tmp_path / "A01_DAPI_F001_0_labels.tif", stack, z_step_um=None, plane_indices=list(range(DEPTH)))
    D.invalidate_decode_cache()
    volume_mask.clear_edited()
    site, why = cell_crop.volume_site(w.ctx, {}, "A01", "F001", "0", 1)
    assert why == "" and site.plane == 5 and site.centred
    expected = bbox_for(stack[5], 1, cell_crop.CELL_PAD_PX)
    assert site.box == expected
    assert site.box != bbox_for(stack.max(axis=0), 1, cell_crop.CELL_PAD_PX), "the fixture's footprint box differs"
    crops = w.crops(1)
    assert crops.crops["gfp"].shape == (expected[2] - expected[0], expected[3] - expected[1])


def _site_table(cache):
    (table,) = [v for k, v in cache.items() if isinstance(k, tuple) and len(k) > 1 and k[1] == "__sites__"]
    return table[1]


def test_a_page_copies_label_crops_only_for_its_own_cells(world):
    page = [world.descriptor(2), world.descriptor(SHAPED)]
    page_cells = worker.page_cells_of(page)
    cache: dict = {}
    for desc in page:
        assert worker.compose_cell_rgb(world.ctx, desc, ["gfp"], True, cache, lut_by_channel={"gfp": (0.0, 255.0)},
                                       page_cells=page_cells) is not None
    sites = _site_table(cache)
    assert set(sites) == set(MANY), "a site (plane, box, centred, shape) is kept for every cell of the field"
    assert sorted(c for c, s in sites.items() if s.mask_crop is not None) == [2, SHAPED]
    assert worker.centre_plane_token(world.ctx, page[0], ["gfp"], cache) == "Z:center 7/11"
    outside = world.descriptor(5)
    assert 5 not in page_cells[("A01", "0", "F001")]
    assert worker.centre_plane_token(world.ctx, outside, ["gfp"], cache) == "Z:center 7/11"
    worker.centre_plane_note(world.ctx, outside, cache)
    assert _site_table(cache)[5].mask_crop is None, "token and note of a cell outside the page ask for no crop"
    assert sorted(c for c, s in sites.items() if s.mask_crop is not None) == [2, SHAPED]


def test_a_cell_the_page_did_not_name_is_still_cut_with_its_own_outline(world):
    cache: dict = {}
    world.tile(2, cache, page_cells={("A01", "0", "F001"): frozenset({2})})
    assert _site_table(cache)[SHAPED].mask_crop is None
    tile = world.tile(SHAPED, cache)
    assert tile is not None and (tile == (255, 255, 0)).all(axis=-1).sum() > 0, "its outline is drawn"
    box = _site_table(cache)[SHAPED].box
    assert np.array_equal(_site_table(cache)[SHAPED].mask_crop, world.labels[6][box[0]:box[2], box[1]:box[3]])


def test_a_cell_the_page_did_not_name_is_cut_from_its_page_not_its_plane_number(tmp_path, monkeypatch):
    """The run kept planes 2 to 10, so a plane number and its page differ (plane 6 is page 4), and the plane number is still a
    page the stack has: indexing by it cuts plane 8's labels (a smaller disc), an AssertionError here and not an IndexError."""
    w = _World(tmp_path, monkeypatch, kept=tuple(range(2, DEPTH)))
    cache: dict = {}
    w.tile(2, cache, page_cells={("A01", "0", "F001"): frozenset({2})})
    assert _site_table(cache)[SHAPED].mask_crop is None
    site, why = cell_crop.volume_site(w.ctx, cache, "A01", "F001", "0", SHAPED)
    assert why == "" and site.plane == 6
    box = site.box
    assert np.array_equal(site.mask_crop, w.labels[4][box[0]:box[2], box[1]:box[3]]), "plane 6 is page 4 of the label stack"
    assert not np.array_equal(w.labels[4][box[0]:box[2], box[1]:box[3]], w.labels[6][box[0]:box[2], box[1]:box[3]]), \
        "the fixture's page 6 (plane 8) differs from page 4 (plane 6)"


def test_a_frame_the_door_answered_none_for_says_its_z_read_error_without_the_log_tail(monkeypatch):
    """``_decode_frame`` gets ``None`` from the door and asks again, uncached, why: the second read raises a ``ZReadError``
    whose message carries a ``(read: ZRead(...))`` repr tail for the log; the frame's status line shows the sentence only."""
    from review.data.image_repository import ImageRepository
    from review.data.zip_members import ZReadError
    from review.features.image_browser.review_image import display_view

    def refuse(*_a, **_k):
        raise ZReadError("Plane 7 is not in this stack of 5 planes. (read: ZRead(kind='plane', plane_index=7))")

    monkeypatch.setattr(ImageRepository, "array", staticmethod(refuse))
    ctx = viewer_ctx(state=app_state(images=SimpleNamespace(array=lambda *_a, **_k: None)))
    arr, why = display_view._decode_frame(ctx, SimpleNamespace(name="A01_GFP.tif"), None)
    assert arr is None
    assert why == "Plane 7 is not in this stack of 5 planes."
