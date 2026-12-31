"""The Image Table outlines the plane or the projection its Plane chip names on a whole-volume dataset, with the saved mask
corrections, as Segmentation does.

No app is built: the label stack is a real TIFF read through the real loaders (``image_compose._load_mask_array``), the Plane
chip is the table's own state, and the saved corrections are a stand-in mask source registered through
``review.data.mask_source`` (the seam the Tracking feature registers its own through). The cells: cell 1 is on acquisition planes
0-2 and cell 2 on planes 2-4, so no two planes hold the same ids and page 0 (what the table read for every plane) holds cell 1 only.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from pipeline.zstack import write_stack
from review.core.dataset_state import DatasetState
from review.data import image_discovery as D
from review.data import mask_source, volume_mask
from review.features.image_browser.image_table import image_compose as IC
from review.features.image_browser.image_table.state import ImageTableState
from review.core.image_view_state import ImageViewState  # noqa: E402

H, W = 24, 30
EDIT = (slice(2, 5), slice(2, 5))                    # where the stand-in corrections draw cell 9 (its outer outline is in rows 1 and 5, columns 1-5)


def _disc(row, col, radius=4):
    yy, xx = np.indices((H, W))
    return (yy - row) ** 2 + (xx - col) ** 2 <= radius**2


def _labels(kept):
    stack = np.zeros((len(kept), H, W), np.int32)
    for page, plane in enumerate(kept):
        if plane <= 2:
            stack[page][_disc(8, 8)] = 1
        if plane >= 2:
            stack[page][_disc(14, 20)] = 2
    return stack


def _ids(array):
    return sorted(int(v) for v in np.unique(array) if v)


def _world(tmp_path, *, plane=None, kept=(0, 1, 2, 3, 4), volume=True, cut=False, raw_depth=None):
    """``(ctx, cache)``: one field's label stack of acquisition planes *kept*, and a table whose Plane chip holds *plane*. The
    field's raw DAPI member holds *raw_depth* pages (default: one per kept plane, the file the converter cut)."""
    D.invalidate_decode_cache()
    volume_mask.clear_edited()
    path = tmp_path / "A01_DAPI_F001_0_labels.tif"
    write_stack(path, _labels(kept), z_step_um=None, plane_indices=list(kept))
    raw = tmp_path / "A01_DAPI_F001_0.tif"
    write_stack(raw, np.zeros((len(kept) if raw_depth is None else raw_depth, H, W), np.uint16), z_step_um=None)
    cache = {("A01", "__mask__", "raw"): {("F001", "0"): D.ImgRef(disk_path=path)},
             ("A01", "dapi", "raw"): {("F001", "0"): D.ImgRef(disk_path=raw)}}
    ds = DatasetState()
    ds.pipeline_info = {"fluor_tokens": ["DAPI"], "z": {"handling": "volume" if volume else "plane", "planes_total": 5, "plane_indices": list(kept),
                              "plane_index": 1, "page0_wells": []}}
    ds.acquisition_record = ({"timepoints": {"0": {"z_planes": 5, "z_plane_indices_kept": list(kept)}}} if cut else None)
    ds.data_dir = tmp_path
    table = ImageTableState()
    table.fixed_vals = {"plane": plane} if plane else {}
    return SimpleNamespace(state=SimpleNamespace(dataset=ds, image_table=table, image_view=ImageViewState())), cache


@pytest.fixture(autouse=True)
def _no_curation_and_no_source(monkeypatch):
    """Nothing excluded, and no mask source left registered by (or for) another test."""
    from review.data import inclusion

    monkeypatch.setattr(inclusion, "excluded_nids_for_frame", lambda *a, **k: frozenset())
    saved = mask_source._SOURCE
    mask_source._SOURCE = None
    yield
    mask_source._SOURCE = saved
    volume_mask.clear_edited()


def _register_plane_edit(plane: int):
    """A stand-in for the saved corrections: cell 9 drawn on acquisition plane *plane* only. Asked a whole stack (with the planes'
    indices) it draws on that plane's page; asked a single label image (what a page-0 read passes) it draws nothing."""
    def edit(ctx, well, fov, tp, original, plane_indices=None):
        if plane_indices is None:
            return original
        out = np.array(original)
        out[tuple(plane_indices).index(plane)][EDIT] = 9
        return out

    mask_source.register_mask_source(edit, lambda ctx, well: "edited")


def _at(ctx, cache):
    return IC._load_mask_array(ctx, cache, "A01", "0", "F001")


def test_the_plane_chip_picks_the_plane_the_outlines_are_read_from(tmp_path):
    shown = {}
    for plane in range(5):
        ctx, cache = _world(tmp_path, plane=f"plane:{plane}")
        shown[plane] = _ids(_at(ctx, cache))
    assert shown == {0: [1], 1: [1], 2: [1, 2], 3: [2], 4: [2]}


def test_a_cell_on_planes_two_to_four_is_there_at_plane_two_and_not_at_plane_zero(tmp_path):
    ctx, cache = _world(tmp_path, plane="plane:2")
    assert np.array_equal(_at(ctx, cache) == 2, _disc(14, 20))
    ctx, cache = _world(tmp_path, plane="plane:0")
    assert not (_at(ctx, cache) == 2).any()


def test_a_cut_stack_is_read_by_the_acquisition_plane_of_the_page_the_chip_names(tmp_path):
    shown = {}
    for page in range(3):
        ctx, cache = _world(tmp_path, plane=f"plane:{page}", kept=(0, 2, 4), cut=True)
        shown[page] = _ids(_at(ctx, cache))
    assert shown == {0: [1], 1: [1, 2], 2: [2]}          # pages 0, 1, 2 are acquisition planes 0, 2, 4


def test_a_member_the_record_does_not_describe_is_paged_by_its_own_order(tmp_path):
    """The record says the cut kept planes 0, 2, 4, but this field's raw member holds all five pages: page 2 is acquisition plane
    2 (cells 1 and 2), not plane 4 as numbering by the record alone (``len(kept)`` pages assumed) would read."""
    ctx, cache = _world(tmp_path, plane="plane:2", kept=(0, 2, 4), cut=True, raw_depth=5)
    assert _ids(_at(ctx, cache)) == [1, 2]
    ctx, cache = _world(tmp_path, plane="plane:2", kept=(0, 2, 4), cut=True)
    assert _ids(_at(ctx, cache)) == [2]                  # a cut member: page 2 is plane 4


def test_a_plane_the_run_did_not_measure_has_no_label_image(tmp_path):
    ctx, cache = _world(tmp_path, plane="plane:3", kept=(0, 2, 4))        # no record of the cut: the page is plane 3, which is not held
    assert _at(ctx, cache) is None


def test_a_plane_edit_is_drawn_at_its_plane_only(tmp_path):
    _register_plane_edit(3)
    ctx, cache = _world(tmp_path, plane="plane:3")
    edited = _at(ctx, cache)
    assert np.array_equal(edited == 9, np.isin(np.indices((H, W))[0], range(2, 5)) & np.isin(np.indices((H, W))[1], range(2, 5)))
    assert _ids(edited) == [2, 9]
    for other in (0, 1, 2, 4):
        ctx, cache = _world(tmp_path, plane=f"plane:{other}")
        assert 9 not in _ids(_at(ctx, cache)), other


def _with_a_deeper_gfp(tmp_path):
    """The reviewer's measured case: the record cut DAPI to acquisition planes 0, 2, 4 (3 pages), a GFP member the run did not cut holds
    all 5 pages, the label stack holds all 5 planes, and the table is on the chip ``plane:2``."""
    ctx, cache = _world(tmp_path, plane="plane:2", kept=(0, 2, 4), cut=True)
    write_stack(tmp_path / "A01_DAPI_F001_0_labels.tif", _labels((0, 1, 2, 3, 4)), z_step_um=None, plane_indices=[0, 1, 2, 3, 4])
    gfp = tmp_path / "A01_GFP_F001_0.tif"
    write_stack(gfp, np.zeros((5, H, W), np.uint16), z_step_um=None)
    D.invalidate_decode_cache()
    cache[("A01", "gfp", "raw")] = {("F001", "0"): D.ImgRef(disk_path=gfp)}
    ctx.state.dataset.pipeline_info["fluor_tokens"] = ["DAPI", "GFP"]
    return ctx, cache


def test_a_row_reads_the_mask_at_the_plane_its_own_channels_page_is(tmp_path):
    ctx, cache = _with_a_deeper_gfp(tmp_path)
    read = {chan: _ids(IC._load_mask_array(ctx, cache, "A01", "0", "F001", chan)) for chan in ("GFP", "DAPI", "gfp (mask)", None)}
    # Page 2 of the 5-page GFP member is acquisition plane 2 (cells 1 and 2); page 2 of the cut DAPI member is plane 4 (cell 2)
    assert read == {"GFP": [1, 2], "DAPI": [2], "gfp (mask)": [1, 2], None: [2]}


def test_a_thumbnail_outlines_the_mask_of_the_plane_its_own_channels_page_is(tmp_path):
    ctx, cache = _with_a_deeper_gfp(tmp_path)
    drawn = {}
    for chan in ("GFP", "DAPI"):
        ctx.state.image_table.channel_opts[chan] = {"render": "raw", "boundary": True}
        rgb = IC.cell_display_rgb(ctx, cache, {"well": "A01", "chan": chan, "tp": "0", "fov": "F001"}, 0, None, np.full((H, W), 5.0, np.float32))
        drawn[chan] = np.all(rgb == 255, axis=-1)
    assert drawn["GFP"][_disc(8, 8)].any() and not drawn["DAPI"][_disc(8, 8)].any()          # cell 1 is on plane 2, not on plane 4


def test_dropping_the_excluded_cells_leaves_the_kept_edited_stack_alone(tmp_path, monkeypatch):
    from review.data import inclusion

    _register_plane_edit(2)
    ctx, cache = _world(tmp_path, plane="plane:2")
    monkeypatch.setattr(inclusion, "excluded_nids_for_frame", lambda *a, **k: frozenset({2}))
    assert _ids(_at(ctx, cache)) == [1, 9]
    stack, planes = volume_mask.edited_stack(ctx, cache[("A01", "__mask__", "raw")][("F001", "0")], "A01", "F001", "0")
    assert _ids(stack[planes.index(2)]) == [1, 2, 9]


def test_a_projection_is_the_maximum_with_each_cells_own_footprint_outlined(tmp_path):
    ctx, cache = _world(tmp_path, plane="max")
    ref = cache[("A01", "__mask__", "raw")][("F001", "0")]
    segmentation_labels, segmentation_outline = volume_mask.projection(ctx, ref, "A01", "F001", "0")        # what Segmentation draws on a projection (no corrections are registered here)
    assert np.array_equal(_at(ctx, cache), segmentation_labels) and _ids(segmentation_labels) == [1, 2]
    outline = IC._load_mask_outline(ctx, cache, "A01", "0", "F001")
    assert outline.dtype == bool and np.array_equal(outline, segmentation_outline) and outline.any()
    rgb = IC._compose_image_table_rgb(np.full((H, W), 5.0, np.float32), _at(ctx, cache), lo=0.0, hi=10.0, cmap_name="Greys",
                                      is_overlay=False, show_boundaries=True, outline=outline)
    assert np.array_equal(np.all(rgb == 255, axis=-1), outline)


def test_a_projection_outlines_the_footprint_of_a_cell_another_lies_over(tmp_path):
    ctx, cache = _world(tmp_path, plane="max")
    ref = cache[("A01", "__mask__", "raw")][("F001", "0")]
    stack = _labels((0, 1, 2, 3, 4))
    stack[4][_disc(8, 8)] = 3                                  # cell 3 lies over cell 1's footprint on the last plane
    write_stack(ref.disk_path, stack, z_step_um=None, plane_indices=[0, 1, 2, 3, 4])
    D.invalidate_decode_cache()
    from pipeline.zstack_cells import footprint_outlines

    assert np.array_equal(IC._load_mask_outline(ctx, cache, "A01", "0", "F001"), footprint_outlines(stack))
    assert not np.array_equal(IC._load_mask_outline(ctx, cache, "A01", "0", "F001"), np.zeros((H, W), bool))


def test_a_projection_carries_the_saved_corrections_and_the_exclusions(tmp_path, monkeypatch):
    from review.data import inclusion

    _register_plane_edit(1)
    ctx, cache = _world(tmp_path, plane="mean")
    assert _ids(_at(ctx, cache)) == [1, 2, 9]
    assert IC._load_mask_outline(ctx, cache, "A01", "0", "F001")[1:4, 1:6].any()
    monkeypatch.setattr(inclusion, "excluded_nids_for_frame", lambda *a, **k: frozenset({9}))
    assert _ids(_at(ctx, cache)) == [1, 2]
    assert not IC._load_mask_outline(ctx, cache, "A01", "0", "F001")[1:4, 1:6].any()


def test_a_projection_is_dashed_only_as_a_look_only_view(tmp_path):
    from review.data.volume_mask import is_volume
    from review.domain.z_view import is_look_only

    for chip, dashed in (("plane:2", False), ("max", True), ("mean", True)):
        ctx, _cache = _world(tmp_path, plane=chip)
        assert is_look_only(IC.pinned_z_view(ctx), volume=is_volume(ctx)) is dashed, chip


def test_a_dataset_of_2d_images_reads_the_mask_exactly_as_before(tmp_path):
    from review.data.frame_load import load_mask_array

    for chip in (None, "plane:2", "max"):
        ctx, cache = _world(tmp_path, plane=chip, volume=False)
        got = _at(ctx, cache)
        assert np.array_equal(got, load_mask_array(ctx, cache, "A01", "0", "F001")) and got.dtype == np.int32
        assert _ids(got) == [1]                                              # page 0, whatever the chip says
        assert IC._load_mask_outline(ctx, cache, "A01", "0", "F001") is None


def _white(ctx, cache):
    """The pixels the cell's thumbnail paints white (its outlines), composed through the table's own ``cell_display_rgb``."""
    ctx.state.image_table.channel_opts["DAPI"] = {"render": "raw", "boundary": True}
    cell = {"well": "A01", "chan": "DAPI", "tp": "0", "fov": "F001"}
    rgb = IC.cell_display_rgb(ctx, cache, cell, 0, None, np.full((H, W), 5.0, np.float32))
    return np.all(rgb == 255, axis=-1)


def test_the_thumbnail_outlines_a_plane_solid_and_a_projection_by_footprint_dashed(tmp_path):
    ctx, cache = _world(tmp_path, plane="plane:0")
    labels = _at(ctx, cache)
    padded = np.pad(labels, 1)
    boundary = (labels > 0) & ((labels != padded[:-2, 1:-1]) | (labels != padded[2:, 1:-1])
                               | (labels != padded[1:-1, :-2]) | (labels != padded[1:-1, 2:]))
    assert np.array_equal(_white(ctx, cache), boundary) and boundary.any()          # a plane of a volume is measured data: solid

    ctx, cache = _world(tmp_path, plane="max")
    outline = volume_mask.projection(ctx, cache[("A01", "__mask__", "raw")][("F001", "0")], "A01", "F001", "0")[1]
    drawn = _white(ctx, cache)
    assert drawn.any() and not (drawn & ~outline).any() and drawn.sum() < outline.sum()   # the footprint outline, dashed


def test_the_hover_leads_with_measured_only_where_the_outline_is_dashed(tmp_path):
    """The hover's ``measured:`` and the dashed outline are one rule (``is_look_only(view, volume=)``): on a volume a plane is the
    measured data, so its hover is unprefixed; a projection is led; a dataset of 2-D images leads on any pinned view."""
    suffix = "  MFI:12.0"
    for chip, volume, expected in (("plane:2", True, suffix), ("max", True, "  measured: MFI:12.0"),
                                   ("mean", True, "  measured: MFI:12.0"), (None, True, suffix),
                                   ("plane:2", False, "  measured: MFI:12.0"), ("max", False, "  measured: MFI:12.0"),
                                   (None, False, suffix)):
        ctx, _cache = _world(tmp_path, plane=chip, volume=volume)
        if not volume:
            ctx.state.dataset.pipeline_info["z"]["handling"] = "plane"
        assert IC.measured_mfi_suffix(ctx, suffix) == expected, (chip, volume)
    assert IC.measured_mfi_suffix(ctx, "") == ""


def test_a_projection_read_with_an_exclusion_leaves_the_kept_edited_stack_alone(tmp_path, monkeypatch):
    """The inclusion filter writes into what it is given; a projection hands it a copy, not the field's kept edited stack."""
    from review.data import inclusion

    _register_plane_edit(2)
    ctx, cache = _world(tmp_path, plane="max")
    ref = cache[("A01", "__mask__", "raw")][("F001", "0")]
    before = np.array(volume_mask.edited_stack(ctx, ref, "A01", "F001", "0")[0])
    assert 2 in before
    monkeypatch.setattr(inclusion, "excluded_nids_for_frame", lambda *a, **k: frozenset({2}))
    assert _ids(_at(ctx, cache)) == [1, 9]
    assert np.array_equal(volume_mask.edited_stack(ctx, ref, "A01", "F001", "0")[0], before)


def test_a_projection_follows_the_corrections_file_changing_between_two_reads(tmp_path):
    """The projection is kept for the field last asked; a saved edit changes the corrections' state, which is part of its key."""
    def draw_on(plane, value, state):
        def edit(ctx, well, fov, tp, original, plane_indices=None):
            if plane_indices is None:
                return original
            out = np.array(original)
            out[tuple(plane_indices).index(plane)][EDIT] = value
            return out
        mask_source.register_mask_source(edit, lambda ctx, well: state)

    draw_on(1, 8, "first")
    ctx, cache = _world(tmp_path, plane="max")
    assert _ids(_at(ctx, cache)) == [1, 2, 8]
    draw_on(1, 9, "second")                             # a saved edit: the same field, another state of the corrections
    assert _ids(_at(ctx, cache)) == [1, 2, 9]
    assert _ids(_at(ctx, cache)) == [1, 2, 9]


def test_a_projection_is_cropped_with_its_label_image_and_outlined_by_footprint(tmp_path):
    """Through ``cell_display_rgb`` with the table's real crop tool: the footprint outline is cropped as the labels are, and what is
    drawn is that outline dashed. Cell 3 overlaps cell 1 on the last plane, so the maximum's own boundaries (where 3 replaces 1)
    are not the footprints' outlines: a fallback to them is told apart."""
    from review.data.crop_tool import CropTool
    from ui.dash_mask import look_only_dash_mask

    ctx, cache = _world(tmp_path, plane="max")
    ref = cache[("A01", "__mask__", "raw")][("F001", "0")]
    stack = _labels((0, 1, 2, 3, 4))
    stack[4][_disc(8, 12)] = 3
    write_stack(ref.disk_path, stack, z_step_um=None, plane_indices=[0, 1, 2, 3, 4])
    D.invalidate_decode_cache()
    crop = CropTool()
    crop.set_crop((2, 3, 22, 27), notify=False)
    ctx.state.image_table.channel_opts["DAPI"] = {"render": "raw", "boundary": True}
    cell = {"well": "A01", "chan": "DAPI", "tp": "0", "fov": "F001"}
    rgb = IC.cell_display_rgb(ctx, cache, cell, 0, crop, np.full((H, W), 5.0, np.float32))
    from pipeline.zstack_cells import footprint_outlines

    footprints = footprint_outlines(stack)[2:22, 3:27]
    assert rgb.shape[:2] == footprints.shape
    assert np.array_equal(np.all(rgb == 255, axis=-1), footprints & look_only_dash_mask(*footprints.shape))


def test_the_idle_release_frees_and_counts_the_projection_the_table_keeps(tmp_path):
    """The projection of the field last drawn sits in the table's frame cache under a key that is not a pixel array; the idle-memory
    release (``review.core.idle_memory``) drops it and counts its label image and outline."""
    from review.core import idle_memory

    ctx, cache = _world(tmp_path, plane="max")
    ctx.state.image_table.image_cache = cache
    labels, outline = IC._volume_labels(ctx, cache, "A01", "0", "F001", IC.pinned_z_view(ctx))
    assert volume_mask.PROJECTION_CACHE_KEY in cache
    assert idle_memory._drop_image_table_frames(ctx) == labels.nbytes + outline.nbytes > 0
    assert volume_mask.PROJECTION_CACHE_KEY not in cache
    assert ("A01", "__mask__", "raw") in cache and ("A01", "dapi", "raw") in cache      # the file inventories stay
