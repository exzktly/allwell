"""A nanowell run under *Whole volume*: the cells are 3-D objects, counted once, measured over every plane.

Small arrays, no rendering and no Cellpose: the segmenter is a threshold stand-in that takes a ``(Z, Y, X)`` stack
(``is_volume``). What is asserted is the measure's contract: a cell spanning planes is one cell, assigned to a nanowell
by its voxel-mean XY centroid; confluence, focus, the area estimate and the kept crop are read on the locating plane;
integrated fluorescence is summed over every plane less each plane's own floor; the volume columns are the shared
``zstack_quantify`` ones; Cellpose in 3-D is called through ``pipeline.cellpose.segment_volume`` with the plan's
anisotropy and method, checked against the real function's parameters where it exists.
"""

from __future__ import annotations

import numpy as np
import pytest

from pipeline import nanowell_measure as nm
from pipeline import nanowell_outlines as no
from pipeline import nanowell_run as nr
from pipeline import nanowell_task as nt
from pipeline.nanowell_detect import FITTED, SiteGeometry
from pipeline.zstack_cells import cell_footprints
from pipeline.zstack_volume import VolumePlan, VolumeScale
from tests._nanowell_stack import threshold_volume_segmenter

SCALE = VolumeScale(z_um=2.0, y_um=1.0, x_um=1.0)


def _sites(centres, radius=10.0):
    return [SiteGeometry(i, c, radius, FITTED, 0.2, 64) for i, c in enumerate(centres)]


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
    labels = nm.segment_tile(stack, threshold_volume_segmenter(0.5))
    counts = nm.count_cells(labels, 1.0, geoms)
    assert counts[0].n_cells == 1


def test_two_cells_stacked_in_z_count_as_two():
    geoms = _sites([(30.5, 30.5)])
    stack = np.zeros((7, 60, 60))
    _box(stack, (0, 2), 30, 30)
    _box(stack, (4, 6), 30, 30)                                         # the same XY, a gap of planes between
    labels = nm.segment_tile(stack, threshold_volume_segmenter(0.5))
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


def test_the_segmenter_stack_is_scaled_by_the_locating_plane_s_range():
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


def _one_cell_in_two_planes():
    geoms = _sites([(30.5, 30.5)])
    labels = np.zeros((3, 60, 60), dtype=np.int64)
    labels[1:3, 28:33, 28:33] = 1                                       # planes at positions 1 and 2
    return geoms, labels, nm.count_cells(labels, 1.0, geoms)


def test_cell_rows_carry_the_volume_columns():
    """Stride 2 from index 3: acquisition indices 3, 5, 7, so a cell's Z index and its position among the planes differ."""
    geoms, labels, counts = _one_cell_in_two_planes()
    measure = nm.VolumeMeasure(SCALE, (3, 5, 7), 1.0, 1)
    table = nm.cell_table(labels, 1.0, geoms, counts, {0: None}, volume=measure)
    assert set(nm.volume_cell_columns(measure)) <= set(table)
    assert table["volume_um3"] == [pytest.approx(25 * 2 * 2.0)]
    assert table["centroid_z_um"] == [pytest.approx(6.0 * 1.0)]         # voxel mean of indices 5 and 7, times the step
    assert table["z_extent_planes"] == [2]
    assert table["area_um2"] == [25.0]                                  # the footprint, not 50 voxels
    assert table["qc_touches_z_end"] == [1]
    with pytest.raises(ValueError):
        nm.cell_table(labels, 1.0, geoms, counts, {0: None})            # a volume with no VolumeMeasure


def test_with_no_z_step_the_z_position_is_the_acquisition_index_mean():
    geoms, labels, counts = _one_cell_in_two_planes()
    table = nm.cell_table(labels, 1.0, geoms, counts, {0: None}, volume=nm.VolumeMeasure(SCALE, (3, 5, 7), None, 1))
    assert table["centroid_z_index"] == [pytest.approx(6.0)] and "centroid_z_um" not in table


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
        nm.segment_sites(np.zeros((60, 60)), 1.0, geoms, threshold_volume_segmenter(0.5))
    with pytest.raises(ValueError, match="plane segmenter"):
        nm.segment_sites(np.zeros((3, 60, 60)), 1.0, geoms, _plane_segmenter())
    with pytest.raises(ValueError, match="plane segmenter"):
        nm.segment_tile(np.zeros((3, 60, 60)), _plane_segmenter())


def test_segment_sites_crops_a_stack_in_xy_only():
    geoms = _sites([(30.5, 30.5), (90.5, 30.5)])
    seen = []
    inner = threshold_volume_segmenter(0.5)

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


def _fake_engine(record):
    """A stand-in for ``pipeline.cellpose.segment_volume`` with the real one's keyword-only parameters."""
    def segment_volume(stack, *, anisotropy, native_3d=True, model_type="cpsam", diameter=0.0, flow_threshold=0.4,
                       cellprob_threshold=0.0, nucleus_stack=None, lowhigh=None, max_size_fraction=None):
        from scipy import ndimage
        record.append({"stack": np.array(stack), "anisotropy": anisotropy, "native_3d": native_3d, "lowhigh": lowhigh,
                       "max_size_fraction": max_size_fraction, "diameter": diameter})
        smoothed = ndimage.gaussian_filter(np.asarray(stack, dtype=float), (0, 1.5, 1.5))
        labels, n = ndimage.label(smoothed > 1.2)
        for k in range(1, n + 1):
            if (labels == k).sum() < 12:
                labels[labels == k] = 0
        return labels.astype(np.int32)
    return segment_volume


def test_every_keyword_the_wrapper_passes_is_a_parameter_of_the_real_engine(monkeypatch):
    """What the wrapper actually sends, recorded by a ``**kwargs`` spy rather than listed by hand, must be accepted by the
    real ``segment_volume``; and the fake the other tests use must have exactly the real one's keyword-only parameters.
    A subset check in either direction passes against an engine that lacks a keyword the wrapper sends."""
    import inspect
    from pipeline import cellpose

    real = getattr(cellpose, "segment_volume", None)
    if real is None:
        pytest.skip("pipeline.cellpose.segment_volume is not on this branch")
    sent = []

    def spy(stack, **kwargs):
        sent.append(set(kwargs))
        return np.zeros(np.shape(stack), np.int32)

    monkeypatch.setattr(cellpose, "segment_volume", spy)
    monkeypatch.setattr(nm, "cellpose_segmenter", lambda d, **o: type("S", (), {"cache_identity": staticmethod(lambda: "2d")}))
    for method in ("3d", "linked"):
        segmenter = nm.cellpose_volume_segmenter(10.0, VolumePlan(method, None, SCALE, z_index_um=1.0), model_type="cpsam")
        segmenter(np.zeros((3, 20, 20)), lowhigh=(0.0, 1.0), max_size_fraction=1.0)
    real_params = inspect.signature(real).parameters
    for keys in sent:
        assert keys <= set(real_params), sorted(keys - set(real_params))
    keyword_only = {n for n, p in real_params.items() if p.kind is inspect.Parameter.KEYWORD_ONLY}
    fake_params = inspect.signature(_fake_engine([])).parameters
    assert {n for n, p in fake_params.items() if p.kind is inspect.Parameter.KEYWORD_ONLY} == keyword_only
    assert set(fake_params) == set(real_params)


@pytest.mark.parametrize("method, native", [("3d", True), ("linked", False)])
def test_the_cellpose_volume_segmenter_calls_the_engine_with_the_plan(monkeypatch, method, native):
    from pipeline import cellpose

    record = []
    monkeypatch.setattr(cellpose, "segment_volume", _fake_engine(record), raising=False)
    monkeypatch.setattr(nm, "cellpose_segmenter", lambda d, **o: type("S", (), {"cache_identity": staticmethod(lambda: "2d")}))
    plan = VolumePlan(method, None, SCALE, z_index_um=1.0)
    segmenter = nm.cellpose_volume_segmenter(10.0, plan)
    assert segmenter.is_volume and segmenter.accepts_range and segmenter.accepts_size_cap
    segmenter(np.zeros((3, 20, 20)), lowhigh=(0.0, 1.0), max_size_fraction=1.0)
    got = record[0]
    assert (got["anisotropy"], got["native_3d"], got["lowhigh"], got["max_size_fraction"], got["diameter"]) == (
        2.0, native, (0.0, 1.0), 1.0, 10.0)
    other = nm.cellpose_volume_segmenter(10.0, VolumePlan("3d" if not native else "linked", None, SCALE, z_index_um=1.0))
    assert other.cache_identity() != segmenter.cache_identity()          # native and stitched labels are not interchangeable


def test_the_volume_segmenter_hands_the_runs_options_to_the_plane_segmenter_it_builds_on(monkeypatch):
    """Its cache identity is the plane segmenter's, so the options (the model, the thresholds) must reach that builder:
    a volume run that dropped them would keep masks made at Cellpose's defaults under the run's own settings."""
    seen = []

    def fake_plane(diameter, **options):
        seen.append((diameter, options))
        return type("S", (), {"cache_identity": staticmethod(lambda: "2d")})

    monkeypatch.setattr(nm, "cellpose_segmenter", fake_plane)
    plan = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    nm.cellpose_volume_segmenter(10.0, plan, model_type="cpsam", flow_threshold=0.7, cellprob_threshold=-1.0)
    assert seen == [(10.0, {"model_type": "cpsam", "flow_threshold": 0.7, "cellprob_threshold": -1.0})]


def test_the_masks_store_keeps_volume_masks_apart(tmp_path):
    """One store, one identity, the same pixels asked as a plane and as a one-plane stack: two entries, two calls."""
    from pipeline import nanowell_masks as masks

    calls = []

    def labeller(image, lowhigh=None):
        calls.append(np.shape(image))
        return (np.asarray(image) > 0.5).astype(np.int32)
    labeller.cache_identity = lambda: "same"
    labeller.accepts_range = True
    store = masks.MaskStore(None, tmp_path / "masks.npz")
    wrapped = store.wrap(labeller, "0h")
    pixels = np.zeros((20, 20))
    pixels[5:9, 5:9] = 1.0
    as_plane = wrapped(pixels, lowhigh=(0.0, 1.0))
    as_stack = wrapped(pixels[None], lowhigh=(0.0, 1.0))
    assert as_plane.shape == (20, 20) and as_stack.shape == (1, 20, 20)
    assert calls == [(20, 20), (1, 20, 20)]
    wrapped(pixels[None], lowhigh=(0.0, 1.0))
    assert len(calls) == 2                                                # the stack's own entry answers the second ask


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


@pytest.mark.parametrize("changed", [{"z_um": 3.0}, {"y_um": 1.5}, {"x_um": 0.5}, {"z_index_um": 2.0}])
def test_each_thing_a_volume_measures_at_changes_the_reuse_key(changed):
    from dataclasses import replace

    scale_fields = {k: v for k, v in changed.items() if k != "z_index_um"}
    base = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    other = replace(base, scale=replace(SCALE, **scale_fields), **({"z_index_um": changed["z_index_um"]}
                                                               if "z_index_um" in changed else {}))
    assert nt.settings_from_kwargs(_kwargs("volume", base)).key() != nt.settings_from_kwargs(_kwargs("volume", other)).key()


def test_the_rim_is_not_applied_on_a_volume_and_the_run_says_so():
    assert "stack as imaged" in nr.RIM_NOT_APPLIED_NOTE


# ── through run_well: the caller's sequence ──────────────────────────────────────────────────────────────────────
def _stacks(rendered, planes=(0, 1, 2), locating=1, blank_others=False):
    out = {}
    for tile, image in rendered.images.items():
        stack = np.stack([image * (1.0 + 0.01 * z) for z in planes])
        if blank_others:
            blank = np.full_like(stack, float(np.median(image)))
            blank[locating] = stack[locating]
            stack = blank
        out[tile] = stack
    return out


def _volume_run(rendered, record, settings, segmenter, *, planes=(0, 1, 2), locating=1, blank_others=False, note=None,
                channels=None, stacks=None):
    from pipeline.nanowell_tiles import VolumeSource

    stacks = stacks if stacks is not None else _stacks(rendered, planes, locating, blank_others)
    source = VolumeSource(lambda tp, tile: stacks.get(tile), lambda tp, tile: (list(planes), locating))
    load = lambda tp, tile: None if stacks.get(tile) is None else stacks[tile][locating]      # noqa: E731
    return nr.run_well("A01", record, ["T0"], load, settings, segmenter=segmenter, volume=source, note=note,
                       channels=channels), stacks


def test_confluence_and_focus_are_measured_on_the_locating_plane():
    """Every plane but the locating one is flat: a run that read plane 0 for confluence or focus would see nothing."""
    from tests._nanowell_run_fixture import build_well, threshold_segmenter

    rendered, record = build_well(rows=1, cols=1, tile=(900, 900), cells=6)
    plan = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    flat = nr.NanowellSettings("100um")
    plane = nr.run_well("A01", record, ["T0"], lambda tp, tile: rendered.images.get(tile), flat,
                        segmenter=threshold_segmenter())
    got, _stacks_used = _volume_run(rendered, record, nr.NanowellSettings("100um", volume_plan=plan), threshold_volume_segmenter(0.5),
                                    blank_others=True)
    by_site = {(r["nw_q"], r["nw_r"]): r for r in got.sites}
    compared = 0
    for r in plane.sites:
        v = by_site[(r["nw_q"], r["nw_r"])]
        if r["confluence"] is not None:
            compared += 1
            assert v["confluence"] == pytest.approx(r["confluence"]) and v["focus"] == pytest.approx(r["focus"])
    assert compared > 10


def test_a_volume_run_segments_the_stack_as_imaged_scaled_by_the_locating_plane_and_says_the_rim_was_not_applied(
        monkeypatch):
    """Through the real wrapper: the engine is given crops of the stack as imaged (a rim-divided input would not
    equal them), every plane scaled by the locating plane's range, and the run log says so once."""
    from pipeline import cellpose
    from tests._nanowell_run_fixture import build_well

    rendered, record = build_well(rows=1, cols=1, tile=(900, 900), cells=6)
    seen = []
    monkeypatch.setattr(cellpose, "segment_volume", _fake_engine(seen), raising=False)
    monkeypatch.setattr(nm, "cellpose_segmenter", lambda d, **o: type("S", (), {"cache_identity": staticmethod(lambda: "2d")}))
    plan = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    settings = nr.NanowellSettings("100um", segment_on="rim", segment_scale="tile", volume_plan=plan)
    log = []
    out, stacks = _volume_run(rendered, record, settings, nm.cellpose_volume_segmenter(10.0, plan), note=log.append)
    raw = next(iter(stacks.values())).astype(np.float32)
    assert seen and all(call["stack"].shape[0] == 3 for call in seen)
    expected = tuple(np.percentile(raw[1], nm.SEGMENTER_PERCENTILES))
    for call in seen:
        assert call["lowhigh"] == pytest.approx(expected)
        crop = call["stack"]
        y0, x0 = np.argwhere(raw[0] == crop[0, 0, 0])[0]                  # where in the tile this crop was cut
        assert np.array_equal(raw[:, y0:y0 + crop.shape[1], x0:x0 + crop.shape[2]], crop)
    assert log.count(nr.RIM_NOT_APPLIED_NOTE) == 1
    assert nr.RIM_NOT_APPLIED_NOTE in out.timepoints["T0"]["notes"]


def test_a_volume_run_on_the_tile_scope_segments_the_whole_tile_stack():
    from tests._nanowell_run_fixture import build_well

    rendered, record = build_well(rows=1, cols=1, tile=(900, 900), cells=6)
    shapes = []
    inner = threshold_volume_segmenter(1.2)

    def recording(stack, lowhigh=None):
        shapes.append(np.shape(stack))
        return inner(stack)
    recording.is_volume = True
    recording.accepts_range = True
    plan = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    out, _ = _volume_run(rendered, record, nr.NanowellSettings("100um", segment_scope="tile", volume_plan=plan), recording)
    assert shapes == [(3, *rendered.images[next(iter(rendered.images))].shape)]
    assert out.cells and "volume_um3" in out.cells


def _the_seam_site(rendered, diameter=100.0):
    """The one site no tile holds whole in ``build_well(overlap=0.03)``, found from the rendering's true tile rectangles."""
    reach, extent = diameter / 2, rendered.plan.extent_um
    held = lambda s: any(l <= s[0] - reach and s[0] + reach <= l + extent[0] and t <= s[1] - reach     # noqa: E731
                         and s[1] + reach <= t + extent[1] for l, t in rendered.true_left_top_um.values())
    found = [s for s in rendered.sites_um if not held(s)]
    assert len(found) == 1, "one site lies across the seams between the four tiles"
    return found[0]


def test_a_fused_site_in_a_volume_run_is_measured_once():
    """A cell on the two lower planes at the one site no tile holds whole: counted once, for the site, with its planes as
    imaged (two, not the three a blend of plane 0 broadcast would give), and its fluorescence the blended volume's."""
    from tests._nanowell_run_fixture import build_well
    from tests._nanowell_stack import paint_cell_planes

    rendered, record = build_well(overlap=0.03)
    site = _the_seam_site(rendered)
    stacks = _stacks(rendered)
    paint_cell_planes(rendered, stacks, site, slice(0, 2), amount=3.0)
    gfp = {t: np.stack([np.full(st.shape[1:], 10.0 * (z + 1), dtype=np.float32) for z in range(3)])
           for t, st in stacks.items()}
    paint_cell_planes(rendered, gfp, site, slice(0, 2), amount=5.0)
    lone = max(float((gfp[t][z] - 10.0 * (z + 1)).sum()) for t in gfp for z in range(2))
    plan = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    out, _ = _volume_run(rendered, record, nr.NanowellSettings("100um", volume_plan=plan), threshold_volume_segmenter(1.2),
                         stacks=stacks, channels={"GFP": lambda tp, tile: gfp.get(tile)})
    counted = [r for r in out.sites if r["n_cells"]]
    assert len(counted) == 1 and counted[0]["n_cells"] == 1 and counted[0]["fused"]
    assert counted[0]["owner"] in {"F0", "F1", "F2", "F3"}, "the row names a real tile, never the seam tile"
    assert len(out.cells["label"]) == 1, "one cell in the table, not one per tile that sees it"
    assert out.cells["z_extent_planes"] == [2] and out.cells["centroid_z_um"] == [0.5]
    # The planes' own floors are 10, 20, 30 and the cell adds 5 a pixel on the first two: summed over the blended volume.
    assert counted[0]["GFP_integrated"] == pytest.approx(2 * lone, rel=0.06)
    assert counted[0]["GFP_background"] == pytest.approx(20.0)


def test_no_site_is_left_unmeasured_on_a_seam_in_a_volume_run():
    from tests._nanowell_run_fixture import build_well

    rendered, record = build_well(overlap=0.03)
    plan = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    out, _ = _volume_run(rendered, record, nr.NanowellSettings("100um", volume_plan=plan), threshold_volume_segmenter(1.2))
    fused = [r for r in out.sites if r["fused"]]
    assert fused and all(r["n_cells"] is not None and r["owner"] is not None for r in fused)
    assert not any("seam" in n for n in out.timepoints["T0"]["notes"])


def test_a_seam_tile_is_a_stack_measured_around_the_locating_plane_of_the_tile_its_sites_are_reported_under():
    from pipeline.nanowell_seams import SeamTiles

    rectangles = {"A": (0.0, 0.0, 100.0, 100.0), "B": (90.0, 0.0, 190.0, 100.0)}
    stacks = {"A": np.stack([np.full((100, 100), float(k)) for k in range(3)]),
              "B": np.stack([np.full((100, 100), 10.0 * k) for k in range(3)])}
    planes = {"A": ([0, 1, 2], 0), "B": ([0, 1, 2], 2)}
    seams = SeamTiles((), frames={"seam:0": ((95.0, 50.0), (100.0, 100.0))}, locating={"seam:0": "B"})
    phase, located = seams.volume(lambda t: stacks[t], lambda t: planes[t], rectangles, 1.0)
    assert located("seam:0") == planes["B"] and located("A") == planes["A"]
    blended = phase("seam:0")
    assert blended.shape == (3, 100, 100) and phase("B") is stacks["B"]
    assert [float(np.median(blended[k])) for k in range(3)] == pytest.approx([0.0, 5.5, 11.0], abs=0.5), (
        "plane k of the seam tile is made of plane k of both tiles")


def test_a_seam_tile_s_locating_tile_is_the_one_most_of_its_sites_are_reported_under():
    from pipeline.nanowell_seams import seam_tiles

    rectangles = {"A": (0.0, 0.0, 200.0, 200.0), "B": (150.0, 0.0, 350.0, 200.0), "C": (300.0, 0.0, 500.0, 200.0)}
    centres = np.array([[160.0, 100.0], [190.0, 60.0], [330.0, 100.0]])         # two of three straddle A | B, one B | C
    images = {t: np.zeros((200, 200), dtype=np.float32) for t in rectangles}
    report = type("R", (), {"owners": (None,) * 3, "edge_indices": (), "blend_indices": (0, 1, 2),
                            "fused_indices": (0, 1, 2)})()
    seams = seam_tiles(report, centres, rectangles, images, 40.0, 50.0, 10.0, 1.0)
    assert seams.locating and set(seams.locating) == set(seams.positions)
    for seam, tile in seams.locating.items():
        reported = [seams.reported[i] for i in range(3) if seams.owners[i] == seam]
        assert tile == max(sorted(set(reported)), key=lambda t: reported.count(t))


# ── the planes' common drift from the focus plane is measured, stated, and does not move the wells ─────────────────
def _drifting_run(drift, depth=3, focus=1):
    """``(the run's output, the run log)`` of a two-tile well whose every tile's plane z is shifted by ``(z - focus) * drift`` px, the focus plane itself not at all."""
    from tests._nanowell_run_fixture import build_well
    from tests._nanowell_stack import stack_tiles

    rendered, record = build_well(rows=1, cols=2, tile=(900, 900), overlap=0.1, cells=6)
    stacks = stack_tiles(rendered, focus=focus, depth=depth, drift_px_per_plane=drift)
    plan = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    log = []
    out, _ = _volume_run(rendered, record, nr.NanowellSettings("100um", volume_plan=plan), threshold_volume_segmenter(9e9),
                         planes=tuple(range(depth)), locating=focus, stacks=stacks, note=log.append)
    return out, log


def test_each_planes_common_drift_from_the_focus_plane_is_recorded_and_stated():
    from tests._nanowell_run_fixture import PX as rendered_px

    out, log = _drifting_run((0.4, -0.3))
    block = out.timepoints["T0"][nr.Z_DRIFT_KEY]
    by_plane = {p["plane_index"]: p for p in block["planes"]}
    assert block["focus_plane_index"] == 1 and block["tiles"] == block["tiles_measured"] == 2
    assert by_plane[1]["shift_px"] == [0.0, 0.0]
    # Plane z was shifted by (z - 1) * (0.4, -0.3) px in every tile.
    assert by_plane[0]["shift_px"] == pytest.approx([-0.4, 0.3], abs=0.12)
    assert by_plane[2]["shift_px"] == pytest.approx([0.4, -0.3], abs=0.12)
    assert by_plane[2]["shift_um"] == pytest.approx([v * rendered_px for v in by_plane[2]["shift_px"]], abs=0.002)
    sentence = nr.drift_sentence(block)
    assert "from the focus plane (plane 2)" in sentence and "not moved for it" in sentence
    assert sentence in out.timepoints["T0"]["notes"] and log.count(sentence) == 1


def test_a_drifting_plane_does_not_move_the_wells():
    """The tiles are registered once, on the focus plane: the drift is stated, and no site's position depends on it. (The
    focus plane is the one image the drift does not touch, so a run that moved the wells for the drift, or registered each
    plane alone, would place them differently from the run with none.)"""
    still, _ = _drifting_run((0.0, 0.0))
    moving, _ = _drifting_run((0.4, -0.3))
    assert [(r["nw_q"], r["nw_r"], r["owner"]) for r in still.sites] == [(r["nw_q"], r["nw_r"], r["owner"]) for r in moving.sites]
    assert still.sites, "the fixture holds nanowells"
    assert [r["well_x_um"] for r in still.sites] == [r["well_x_um"] for r in moving.sites]
    assert [r["well_y_um"] for r in still.sites] == [r["well_y_um"] for r in moving.sites]
    assert still.timepoints["T0"][nr.Z_DRIFT_KEY]["max_shift_px"] == pytest.approx(0.0, abs=0.05)
    assert moving.timepoints["T0"][nr.Z_DRIFT_KEY]["max_shift_px"] == pytest.approx(0.5, abs=0.12)


def _textured(seed, size=600):
    from scipy import ndimage

    return ndimage.gaussian_filter(np.random.default_rng(seed).normal(size=(size, size)), 3).astype(np.float32)


def _drift_of(stacks: dict, locating: dict, indices=(0, 1, 2), px=0.5):
    """``_plane_drift`` over tiles given as ``tile id -> ZYX`` stack, each located on the plane ``locating[tile]``."""
    volume = nr.VolumeInputs(lambda tile: stacks[tile], lambda tile: (list(indices), locating[tile]))
    return nr._plane_drift({tile: stack[locating[tile]] for tile, stack in stacks.items()}, volume, px)


def test_a_well_whose_other_planes_matched_nothing_says_the_drift_was_not_measured_not_zero():
    """Two tiles, planes ``[flat, image, flat]``: the focus plane matches itself, no other plane matches anything. That
    is no measurement of the drift, and used to read ``by up to 0.00 px ... the median over 2 of 2 tile(s)``."""
    flat = np.full((600, 600), 0.7, dtype=np.float32)
    stacks = {t: np.stack([flat, _textured(n), flat]) for n, t in enumerate(("t0", "t1"))}
    drift = _drift_of(stacks, {"t0": 1, "t1": 1})
    assert drift["max_shift_px"] is None and drift["max_shift_um"] is None
    assert drift["tiles_measured"] == 0 and drift["tiles"] == 2
    assert [p["shift_px"] for p in drift["planes"]] == [None, None, None]
    sentence = nr.drift_sentence(drift)
    assert "was not measured" in sentence and "0.00" not in sentence and "median over" not in sentence


def test_an_unmatched_plane_is_recorded_as_none_and_a_matched_one_as_its_shift():
    flat = np.full((600, 600), 0.7, dtype=np.float32)
    image = _textured(3)
    moved = np.roll(image, (0, 2), axis=(0, 1))                # a feature of the focus plane sits 2 px further in x
    drift = _drift_of({"t0": np.stack([flat, image, moved])}, {"t0": 1})
    by_plane = {p["plane_index"]: p for p in drift["planes"]}
    assert by_plane[0]["shift_px"] is None and by_plane[0]["shift_um"] is None and by_plane[0]["tiles"] == 0
    assert by_plane[2]["shift_px"] == pytest.approx([2.0, 0.0], abs=0.1) and by_plane[2]["tiles"] == 1
    assert by_plane[1]["shift_px"] == [0.0, 0.0]
    assert drift["max_shift_px"] == pytest.approx(2.0, abs=0.1)           # the focus plane's 0 is not part of the maximum
    assert drift["tiles_measured"] == 1
    assert "1 plane(s) could not be matched to it and are left out" in nr.drift_sentence(drift)


def test_a_tile_located_on_another_plane_is_brought_to_the_focus_plane_before_its_shifts_are_pooled():
    """Both tiles drift ``2 px`` in x a plane. Tile ``b`` was located on plane 2, tile ``a`` (and so the focus plane) on
    plane 1; ``b``'s shifts are relative to its own plane 2, so without subtracting its measured shift of plane 1 the
    median of plane 0 would be ``-3`` (the mean of ``-2`` and ``-4``), not the ``-2`` both tiles' stage drift is."""
    def tile(seed):
        image = _textured(seed)
        return np.stack([np.roll(image, (0, 2 * z), axis=(0, 1)) for z in range(3)])

    drift = _drift_of({"a": tile(5), "b": tile(6)}, {"a": 1, "b": 2})
    by_plane = {p["plane_index"]: p for p in drift["planes"]}
    assert drift["focus_plane_index"] == 1 and drift["tiles_measured"] == 2
    assert by_plane[0]["shift_px"] == pytest.approx([-2.0, 0.0], abs=0.1)
    assert by_plane[2]["shift_px"] == pytest.approx([2.0, 0.0], abs=0.1)
    assert by_plane[1]["shift_px"] == [0.0, 0.0] and by_plane[1]["tiles"] == 2


def test_the_drift_sentence_says_how_many_of_the_tiles_sampled_and_of_the_well_it_is_the_median_over():
    block = {"focus_plane_index": 1, "tiles": 9, "tiles_total": 25, "tiles_measured": 7, "max_shift_px": 0.4,
             "max_shift_um": 0.3, "planes": [{"plane_index": 0, "shift_px": [0.4, 0.0], "shift_um": [0.3, 0.0], "tiles": 7}]}
    assert "the median over 7 of the 9 tile(s) sampled (of 25 in the well)." in nr.drift_sentence(block)
    del block["tiles_total"]
    assert "the median over 7 of the 9 tile(s) sampled." in nr.drift_sentence(block)
    block["tiles_total"] = 9                                         # every tile of the well was sampled: nothing to say of the rest
    assert "the median over 7 of the 9 tile(s) sampled." in nr.drift_sentence(block)
    assert "in the well" not in nr.drift_sentence(block)


def test_the_plane_drift_holds_one_tiles_stack_at_a_time():
    """``_plane_drift`` keeps each sampled tile's shifts, not its stack: no more than one stack is alive at once."""
    import gc
    import weakref

    refs, alive = [], []

    class Stack(np.ndarray):
        pass

    def phase(tile):
        stack = np.stack([_textured(9, 520)] * 3).view(Stack)
        refs.append(weakref.ref(stack))
        return stack

    images = {f"t{k}": np.zeros((4, 4)) for k in range(4)}
    volume = nr.VolumeInputs(lambda tile: (gc.collect(), alive.append(sum(r() is not None for r in refs)), phase(tile))[2],
                             lambda tile: ([0, 1, 2], 1))
    assert nr._plane_drift(images, volume, 1.0) is not None
    assert alive == [0, 0, 0, 0], alive                       # at each read, every earlier tile's stack was already freed


def test_a_plane_no_tile_could_be_matched_to_is_unmeasured_not_zero():
    block = {"focus_plane_index": 1, "tiles": 2, "tiles_measured": 2, "max_shift_px": 0.4, "max_shift_um": 0.3,
             "planes": [{"plane_index": 0, "shift_px": None, "shift_um": None, "tiles": 0},
                        {"plane_index": 1, "shift_px": [0.0, 0.0], "shift_um": [0.0, 0.0], "tiles": 2}]}
    assert "1 plane(s) could not be matched to it and are left out" in nr.drift_sentence(block)
    none = {**block, "max_shift_px": None, "max_shift_um": None}
    assert "was not measured" in nr.drift_sentence(none)


def test_the_plane_drift_survives_a_checkpoint(tmp_path):
    block = {"focus_plane_index": 1, "tiles": 2, "tiles_measured": 2, "max_shift_px": 0.4, "max_shift_um": 0.3, "planes": []}
    store = nt.TimepointCheckpoints(tmp_path / "staging", "key")
    key = {"radius": 1.0}
    store.save("T0", key, nr.Measured("T0", [], {}, {"source": "own"}, ["n"], z_drift=block))
    assert store.load("T0", key).z_drift == block


def test_the_empty_cell_table_of_a_volume_run_has_the_volume_columns(tmp_path):
    plan = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    settings = nr.NanowellSettings("100um", volume_plan=plan)
    columns = nm.volume_cell_columns(nt._volume_measure(settings))
    path = tmp_path / "A01.csv"
    nt.write_empty_cells_csv(path, ["GFP"], volume=columns)
    header = path.read_text().splitlines()[0].split(",")
    assert header == nt.cell_columns(["GFP"], columns) and set(columns) <= set(header)
    assert nt.VOLUME_CELL_COLUMNS[-1] in columns


def test_a_prism_cell_s_volume_is_its_area_times_its_planes_at_one_pixel_size():
    """The plan states 1.0 µm pixels (as a typed ``--pixel_size_um`` would) while the record places the tiles at its own 4.3 µm:
    every cell is a prism through the three planes, so its volume is its footprint's area times its planes times the Z step, and
    a run that measured the area at 4.3 µm and the volume at 1.0 µm would be 18.5 times short."""
    from tests._nanowell_run_fixture import PX, build_well

    assert PX != SCALE.x_um, "the fixture must state two sizes for the test to tell them apart"
    rendered, record = build_well(rows=1, cols=1, tile=(900, 900), cells=6)
    prisms = {tile: np.stack([image] * 3) for tile, image in rendered.images.items()}     # every plane the same: prisms
    plan = VolumePlan("3d", None, SCALE, z_index_um=1.0)
    out, _ = _volume_run(rendered, record, nr.NanowellSettings("100um", volume_plan=plan), threshold_volume_segmenter(0.5),
                         stacks=prisms)
    cells = out.cells
    assert len(cells["volume_um3"]) >= 2 and set(cells["z_extent_planes"]) == {3}
    for area, planes, volume in zip(cells["area_um2"], cells["z_extent_planes"], cells["volume_um3"]):
        assert volume == pytest.approx(area * planes * SCALE.z_um)


def test_the_production_volume_segmenter_works_its_anisotropy_from_the_tile_s_pixel_size(monkeypatch):
    calls = []
    monkeypatch.setattr(nm, "cellpose_volume_segmenter", lambda diameter, plan, **options: calls.append(plan) or "segmenter")
    plan = VolumePlan("3d", None, VolumeScale(z_um=2.0, y_um=0.65, x_um=0.65), z_index_um=1.0)
    settings = nr.NanowellSettings("100um", volume_plan=plan)
    assert nr._production_segmenter(settings, 0.5, volume=object()) == "segmenter"
    assert calls[0].scale == VolumeScale(2.0, 0.5, 0.5) and calls[0].scale.anisotropy == 4.0
