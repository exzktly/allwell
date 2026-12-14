"""A nanowell run under *Whole volume* (tracker N5): the cells are 3-D objects, counted once, measured over every plane.

Small arrays, no rendering and no Cellpose: the segmenter is a threshold stand-in that takes a ``(Z, Y, X)`` stack
(``is_volume``). What is asserted is the measure's contract: a cell spanning planes is one cell, assigned to a nanowell
by its voxel-mean XY centroid; confluence, focus, the area estimate and the kept crop are read on the locating plane;
integrated fluorescence is summed over every plane less each plane's own floor; the volume columns are the shared
``zstack_quantify`` ones; Cellpose in 3-D refuses with its existing sentence until it is built.
"""

from __future__ import annotations

import numpy as np
import pytest

from pipeline import nanowell_measure as nm
from pipeline import nanowell_outlines as no
from pipeline import nanowell_run as nr
from pipeline import nanowell_task as nt
from pipeline.cli_args import Z_VOLUME_NOT_BUILT
from pipeline.nanowell_detect import FITTED, SiteGeometry
from pipeline.zstack_cells import cell_footprints
from pipeline.zstack_volume import VolumePlan, VolumeScale

SCALE = VolumeScale(z_um=2.0, y_um=1.0, x_um=1.0)


def _sites(centres, radius=10.0):
    return [SiteGeometry(i, c, radius, FITTED, 0.2, 64) for i, c in enumerate(centres)]


def _volume_segmenter(level=0.5):
    def segment(stack, lowhigh=None):
        from scipy import ndimage
        labels, _n = ndimage.label(np.asarray(stack) > level)          # 3-D connectivity: planes join a cell
        return labels
    segment.is_volume = True
    segment.accepts_range = True
    return segment


def _plane_segmenter(level=0.5):
    def segment(image):
        from scipy import ndimage
        return ndimage.label(np.asarray(image) > level)[0]
    return segment


def _box(stack, z, y, x, half=2):
    stack[z[0]:z[1], y - half:y + half + 1, x - half:x + half + 1] = 1.0


def test_a_cell_spanning_three_planes_is_counted_once():
    geoms = _sites([(30.5, 30.5)])
    stack = np.zeros((5, 60, 60))
    _box(stack, (1, 4), 30, 30)
    labels = nm.segment_tile(stack, _volume_segmenter())
    counts = nm.count_cells(labels, 1.0, geoms)
    assert counts[0].n_cells == 1


def test_two_cells_stacked_in_z_count_as_two():
    geoms = _sites([(30.5, 30.5)])
    stack = np.zeros((7, 60, 60))
    _box(stack, (0, 2), 30, 30)
    _box(stack, (4, 6), 30, 30)                                         # the same XY, a gap of planes between
    labels = nm.segment_tile(stack, _volume_segmenter())
    assert nm.count_cells(labels, 1.0, geoms)[0].n_cells == 2


def test_a_cell_is_assigned_by_its_xy_centroid():
    """A cell tilted through the planes: its voxels on plane 0 lie in A, but its voxel mean lies in B."""
    a, b = _sites([(20.5, 30.5), (60.5, 30.5)])
    labels = np.zeros((4, 60, 90), dtype=np.int64)
    labels[0, 30, 18:22] = 1                                            # one voxel row inside A on the first plane
    labels[1:4, 28:33, 56:66] = 1                                       # most of its voxels inside B
    counts = nm.count_cells(labels, 1.0, [a, b])
    assert (counts[0].n_cells, counts[1].n_cells) == (0, 1)
    ids, centroids = nm._label_centroids(labels)
    assert centroids[0][0] > 50                                         # the voxel mean, not plane 0's centroid


def test_area_estimate_reads_the_locating_plane():
    geoms = _sites([(30.5, 30.5)])
    labels = np.zeros((3, 60, 60), dtype=np.int64)
    labels[0, 25:36, 25:36] = 1                                         # large on plane 0
    labels[1, 29:32, 29:32] = 1                                         # small on plane 1
    counts = nm.count_cells(labels, 1.0, geoms)
    on_one = nm.area_estimate(labels, 1.0, geoms, counts, plane=1)[0].foreground_area_um2
    on_zero = nm.area_estimate(labels, 1.0, geoms, counts, plane=0)[0].foreground_area_um2
    assert on_one == 9.0 and on_zero == 121.0
    with pytest.raises(ValueError):
        nm.area_estimate(labels, 1.0, geoms, counts)


def test_integrated_fluorescence_sums_every_plane_less_each_planes_floor():
    geoms = _sites([(30.5, 30.5)])
    stack = np.stack([np.full((60, 60), 10.0), np.full((60, 60), 30.0)])
    floors = nm.site_floor_levels(stack, 1.0, geoms)[0]
    assert list(floors) == [10.0, 30.0]
    stack[:, 30, 30] += 5.0                                             # one bright pixel on each plane
    got = nm.site_fluorescence(stack, 1.0, geoms, background=floors)[0]
    assert got.integrated == pytest.approx(10.0)                        # 5 + 5 over the floors, not 5 + 5 + 20 * n
    assert got.background == pytest.approx(20.0)
    with pytest.raises(ValueError):
        nm.site_fluorescence(stack, 1.0, geoms, background=20.0)        # one level for every plane is refused


def test_an_unusable_plane_leaves_the_site_undefined():
    geoms = _sites([(30.5, 30.5)])
    stack = np.full((3, 60, 60), 10.0)
    stack[1, 30, 30] = np.nan
    assert nm.site_floor_levels(stack, 1.0, geoms) == {}
    got = nm.site_fluorescence(stack, 1.0, geoms, background=np.array([10.0] * 3))[0]
    assert got.integrated is None and got.mean_minus_background is None


def test_confluence_and_focus_are_measured_on_the_locating_plane():
    geoms = _sites([(30.5, 30.5)])
    stack = np.zeros((3, 60, 60))
    stack[1] = np.random.default_rng(0).normal(0, 1, (60, 60))
    seen, lowhigh = nm.segmenter_scale_stack(stack, 1, 1.0, geoms, "tile")
    assert seen.shape == stack.shape and seen.dtype == np.float32
    assert lowhigh == pytest.approx(tuple(np.percentile(stack[1], nm.SEGMENTER_PERCENTILES)))


def test_the_segment_scale_range_is_the_locating_planes_for_every_plane():
    geoms = _sites([(30.5, 30.5)])
    rng = np.random.default_rng(1)
    stack = np.stack([rng.normal(100, 5, (60, 60)), rng.normal(500, 50, (60, 60))])
    _seen, from_one = nm.segmenter_scale_stack(stack, 1, 1.0, geoms, "tile")
    _seen, from_zero = nm.segmenter_scale_stack(stack, 0, 1.0, geoms, "tile")
    assert from_one[0] > 300 > from_zero[1]


def test_cell_rows_carry_the_volume_columns():
    """Stride 2: acquisition indices 0, 2, 4, so a cell's Z index and its position among the planes differ."""
    geoms = _sites([(30.5, 30.5)])
    labels = np.zeros((3, 60, 60), dtype=np.int64)
    labels[1:3, 28:33, 28:33] = 1                                       # planes at positions 1 and 2: indices 2 and 4
    counts = nm.count_cells(labels, 1.0, geoms)
    measure = nm.VolumeMeasure(SCALE, (0, 2, 4), 1.0, 1)
    table = nm.cell_table(labels, 1.0, geoms, counts, {0: None}, volume=measure)
    assert nm.volume_cell_columns(measure) == [c for c in table if c in nm.volume_cell_columns(measure)]
    assert table["volume_um3"] == [pytest.approx(25 * 2 * 2.0)]
    assert table["centroid_z_um"] == [pytest.approx(3.0 * 1.0)]         # voxel mean on the acquisition axis (index 3)
    assert table["z_extent_planes"] == [2]
    assert table["area_um2"] == [25.0]                                  # the footprint, not 50 voxels
    assert table["qc_touches_z_end"] == [1]
    with pytest.raises(ValueError):
        nm.cell_table(labels, 1.0, geoms, counts, {0: None})            # a volume with no VolumeMeasure


def test_footprint_outlines_decode_to_the_footprint():
    labels = np.zeros((4, 40, 40), dtype=np.int64)
    labels[0:2, 10:20, 10:20] = 1
    labels[2:4, 14:24, 14:24] = 2                                       # overlaps cell 1 in projection
    foot = cell_footprints(labels)
    texts = no.encode_footprint_outlines(foot, [1, 2], 1.0, (0.0, 0.0))
    for label, text in zip((1, 2), texts):
        x0, y0, px, mask = no.decode_outline(text)
        assert mask.sum() == foot[label][2].sum() and (x0, y0, px) == (foot[label][1].start, foot[label][0].start, 1.0)
    assert no.encode_footprint_outlines(foot, [9], 1.0, (0.0, 0.0)) == [None]


def test_a_volume_segmenter_refuses_a_plane_and_a_plane_segmenter_refuses_a_stack():
    geoms = _sites([(30.5, 30.5)])
    with pytest.raises(ValueError, match="volume segmenter"):
        nm.segment_sites(np.zeros((60, 60)), 1.0, geoms, _volume_segmenter())
    with pytest.raises(ValueError, match="plane segmenter"):
        nm.segment_sites(np.zeros((3, 60, 60)), 1.0, geoms, _plane_segmenter())
    with pytest.raises(ValueError, match="plane segmenter"):
        nm.segment_tile(np.zeros((3, 60, 60)), _plane_segmenter())


def test_segment_sites_crops_a_stack_in_xy_only():
    geoms = _sites([(30.5, 30.5), (90.5, 30.5)])
    seen = []
    inner = _volume_segmenter()

    def recording(crop, lowhigh=None):
        seen.append(crop.shape)
        return inner(crop)
    recording.is_volume = True
    recording.accepts_range = True
    stack = np.zeros((4, 60, 120))
    _box(stack, (0, 4), 30, 30)
    _box(stack, (1, 3), 30, 90)
    labels = nm.segment_sites(stack, 1.0, geoms, recording)
    assert all(shape[0] == 4 for shape in seen) and len(seen) == 2       # every plane, a crop each
    assert labels.shape == stack.shape and set(np.unique(labels)) == {0, 1, 2}


def test_cellpose_in_3d_refuses_with_its_sentence_until_it_is_built(monkeypatch):
    from pipeline import cellpose

    monkeypatch.delattr(cellpose, "segment_volume", raising=False)
    with pytest.raises(ValueError, match=Z_VOLUME_NOT_BUILT):
        nm.cellpose_volume_segmenter(10.0, SCALE)


def test_cellpose_in_3d_passes_the_anisotropy_once_it_exists(monkeypatch):
    from pipeline import cellpose

    got = {}

    def engine(stack, **kwargs):
        got.update(kwargs, shape=stack.shape)
        return np.zeros(stack.shape, dtype=np.int32)
    monkeypatch.setattr(cellpose, "segment_volume", engine, raising=False)
    two_d = lambda: "2d"  # noqa: E731
    monkeypatch.setattr(nm, "cellpose_segmenter", lambda d, **o: type("S", (), {"cache_identity": staticmethod(two_d)}))
    segmenter = nm.cellpose_volume_segmenter(10.0, SCALE)
    assert segmenter.is_volume and segmenter.accepts_range
    segmenter(np.zeros((3, 20, 20)), lowhigh=(0.0, 1.0))
    assert got["scale"] is SCALE and got["lowhigh"] == (0.0, 1.0) and got["shape"] == (3, 20, 20)
    assert '"anisotropy": 2.0' in segmenter.cache_identity()


def test_the_masks_store_keeps_volume_masks_apart(tmp_path):
    from pipeline import nanowell_masks as masks

    calls = []
    volume = _volume_segmenter()
    volume.cache_identity = lambda: "3d"

    def counting(stack, lowhigh=None):
        calls.append(1)
        return volume(stack)
    counting.is_volume, counting.accepts_range, counting.cache_identity = True, True, lambda: "3d"
    store = masks.MaskStore(None, tmp_path / "masks.npz")
    wrapped = store.wrap(counting, "0h")
    assert wrapped.is_volume is True
    stack = np.zeros((3, 20, 20))
    stack[:, 5:9, 5:9] = 1.0
    first = wrapped(stack, lowhigh=(0.0, 1.0))
    again = wrapped(stack, lowhigh=(0.0, 1.0))
    assert first.shape == stack.shape and (first == again).all() and len(calls) == 1


def _kwargs(handling, plan=None):
    from types import SimpleNamespace

    return {"z_spec": SimpleNamespace(handling=handling), "volume_plan": plan,
            "_nanowell": {"plate_format": "100um"}}


def test_the_run_carries_the_volume_plan_into_its_settings_and_its_key():
    plan = VolumePlan("watershed", None, SCALE, z_index_um=1.0)
    volume = nt.settings_from_kwargs(_kwargs("volume", plan))
    plain = nt.settings_from_kwargs(_kwargs("one_plane"))
    assert volume.volume_plan is plan and plain.volume_plan is None
    assert volume.key() != plain.key() and "volume" in volume.key()
    with pytest.raises(nt.NanowellInputError, match="volume plan"):
        nt.settings_from_kwargs(_kwargs("volume"))


def test_the_rim_is_not_applied_on_a_volume_and_the_run_says_so():
    assert "stack as imaged" in nr.RIM_NOT_APPLIED_NOTE
    assert "Whole volume" in nr.SEAM_NOT_MEASURED_NOTE


def test_a_whole_volume_well_run_segments_the_stack_as_imaged_and_writes_the_volume_columns():
    """The caller's sequence through ``run_well``: the segmenter is given ``(Z, Y, X)`` crops of the stack as imaged
    (the rim is not applied, and the run says so), and every cell row carries the volume columns."""
    from pipeline.nanowell_tiles import VolumeSource
    from tests._nanowell_run_fixture import build_well

    rendered, record = build_well(rows=1, cols=1, tile=(900, 900), cells=6)
    planes = (0, 1, 2)
    stacks = {tile: np.stack([image * (1.0 + 0.01 * z) for z in planes]) for tile, image in rendered.images.items()}
    seen = []

    def segmenter(stack, lowhigh=None, max_size_fraction=None):
        from scipy import ndimage
        seen.append(np.shape(stack))
        smoothed = ndimage.gaussian_filter(np.asarray(stack, dtype=float), (0, 1.5, 1.5))
        labels, n = ndimage.label(smoothed > 1.2)
        for k in range(1, n + 1):
            if (labels == k).sum() < 12:
                labels[labels == k] = 0
        return labels
    segmenter.is_volume = True
    segmenter.accepts_range = True
    source = VolumeSource(lambda tp, tile: stacks.get(tile), lambda tp, tile: (list(planes), 1))
    plan = VolumePlan("watershed", None, SCALE, z_index_um=1.0)
    settings = nr.NanowellSettings("100um", segment_on="rim", volume_plan=plan)
    load = lambda tp, tile: rendered.images.get(tile)       # noqa: E731
    out = nr.run_well("A01", record, ["T0"], load, settings, segmenter=segmenter, volume=source)
    assert seen and all(len(shape) == 3 and shape[0] == 3 for shape in seen)
    assert nr.RIM_NOT_APPLIED_NOTE in out.timepoints["T0"]["notes"]
    assert out.cells and all(c in out.cells for c in ("volume_um3", "centroid_z_um", "z_extent_planes", "qc_touches_z_end"))
    assert len(set(map(len, out.cells.values()))) == 1
