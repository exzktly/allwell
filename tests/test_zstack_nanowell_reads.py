"""The Nanowells page reads its raw tiles through Review's decode door, at the plane each image is of.

Phase crops and the phase montage show the plane each tile's wells were **located** on (the grid block's per-tile
``geometry_plane_index``); a fluorescence crop shows the channel **as measured** (the run's handling). The fixtures are
five-plane stacks whose planes hold different constants, so a crop's value says which plane it was cut from; the two
tiles are located on different planes (1 and 3), so a reader that applied one plane to every tile reads one of them
wrong. The last test drives the real page (Full resolution, the Distribution view) for the sentences.
"""

from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import tifffile

from review.domain.z_view import ZView
from review.domain.z_view import nanowell_z_sentence as _nanowell_z_sentence
from review.features.nanowell import full_montage_compute as fmc
from review.features.nanowell import image_compute as ic

SIDE, PX = 64, 0.5
SCHEMA, SEP, PHASE = "experiment:channel:well:fov:timepoint", "-", "PHASE"
#: Phase plane k of tile F0 holds 100 * (k + 1); of tile F1, 1000 * (k + 1). So plane 1 of F0 is 200 and plane 3 of
#: F1 is 4000, and page 0 is 100 and 1000.
PHASE_PLANES = {"F0": [100, 200, 300, 400, 500], "F1": [1000, 2000, 3000, 4000, 5000]}
#: GFP planes of F0: the maximum over planes 0-2 is 50, over all five 90.
GFP_PLANES = {"F0": [10, 50, 30, 90, 70], "F1": [11, 51, 31, 91, 71]}
LOCATED = {"F0": 1, "F1": 3}
Z_MAX = {"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2], "plane_index": None}


def _stack(values) -> bytes:
    buffer = io.BytesIO()
    tifffile.imwrite(buffer, np.stack([np.full((SIDE, SIDE), v, np.uint16) for v in values]), photometric="minisblack")
    return buffer.getvalue()


def _write(path, *, located=LOCATED) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(".DS_Store", b"junk")
        for tile in PHASE_PLANES:
            zf.writestr(f"exp-{PHASE}-A01-{tile}-t0.tif", _stack(PHASE_PLANES[tile]))
            zf.writestr(f"exp-GFP-A01-{tile}-t0.tif", _stack(GFP_PLANES[tile]))


def _data(tmp_path, *, z_block=Z_MAX, located=LOCATED):
    (tmp_path / "in").mkdir(exist_ok=True)
    _write(tmp_path / "in" / "A01.zip")
    tiles = []
    for tile, (left, top) in {"F0": (0.0, 0.0), "F1": (40.0, 0.0)}.items():
        row = {"tile": tile, "left_um": left, "top_um": top, "source": "registered"}
        if tile in located:
            row["geometry_plane_index"] = located[tile]
        tiles.append(row)
    acq = {"pixel_size_um": {"x": PX, "y": PX}, "tile_size_px": {"x": SIDE, "y": SIDE}}
    return SimpleNamespace(grids={"A01": {"t0": {"status": "ok", "tiles": tiles}}}, acquisition={"t0": acq},
                           in_dir=tmp_path / "in", schema=SCHEMA, separator=SEP, phase_token=PHASE,
                           z_block=z_block)


def _metrics() -> pd.DataFrame:
    """One nanowell owned by each tile, at the middle of its tile."""
    rows = [{"well": "A01", "nw_q": q, "nw_r": 0, "timepoint": "t0", "tp_order": 0, "owner": tile,
             "well_x_um": x, "well_y_um": 8.0, "radius_um": 3.0, "state": "measured"}
            for q, (tile, x) in enumerate({"F0": 8.0, "F1": 48.0}.items())]
    return pd.DataFrame(rows)


def _crop_values(crops, site) -> list:
    image = crops[site]["t0"].image
    assert image is not None, crops[site]["t0"].note
    return np.unique(image).tolist()


def test_the_owner_tile_reads_the_located_plane(tmp_path):
    data = _data(tmp_path)
    crops = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0), ("A01", 1, 0)])
    assert _crop_values(crops, ("A01", 0, 0)) == [200]       # tile F0, located on plane 1
    assert _crop_values(crops, ("A01", 1, 0)) == [4000]      # tile F1, located on plane 3, not page 0 (1000)


def test_a_fluorescence_crop_is_as_measured(tmp_path):
    data = _data(tmp_path)
    crops = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0)], channel="GFP")
    assert _crop_values(crops, ("A01", 0, 0)) == [50]        # max over planes 0-2, not 90 over all five


def test_a_best_focus_fluorescence_crop_follows_the_plane_the_tile_was_located_on(tmp_path):
    data = _data(tmp_path, z_block={"handling": "best_focus", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]})
    crops = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0), ("A01", 1, 0)], channel="GFP")
    assert _crop_values(crops, ("A01", 0, 0)) == [50]        # F0 located on plane 1
    assert _crop_values(crops, ("A01", 1, 0)) == [91]        # F1 located on plane 3


def test_a_chosen_view_overrides_what_was_measured(tmp_path):
    data = _data(tmp_path)
    assert ic.tile_read(data, "A01", "t0", "F1", "", ZView("plane", 4)).plane_index == 4
    assert ic.tile_read(data, "A01", "t0", "F1", "GFP", ZView("mean")).kind == "mean"


def test_a_two_d_dataset_reads_page_zero(tmp_path):
    data = _data(tmp_path, z_block={})
    assert ic.tile_read(data, "A01", "t0", "F1", "", ZView.MEASURED).plane_index == 0
    crops = ic.crops_for_sites(data, _metrics(), [("A01", 1, 0)])
    assert _crop_values(crops, ("A01", 1, 0)) == [1000]


def test_the_tile_store_reads_through_the_door_without_caching(tmp_path):
    from review.data import image_discovery

    data = _data(tmp_path)
    source, why = fmc.montage_source(data, "A01", "t0")
    assert source is not None, why
    before = len(image_discovery._DECODE_CACHE._store)
    store = fmc.TileStore(source, data=data)
    store.load(["F0", "F1"])
    assert len(image_discovery._DECODE_CACHE._store) == before
    for tile, plane in LOCATED.items():
        levels = store._coarse[tile]
        assert np.unique(levels[max(levels)]).tolist() == [float(PHASE_PLANES[tile][plane])]


def test_an_unrecorded_located_plane_says_so(tmp_path):
    data = _data(tmp_path, located={"F0": 1})                  # F1 has no geometry_plane_index
    sentence = ic.no_plane_sentence("F1")
    assert sentence == "the plane the wells were located on is not recorded for tile F1"
    crops = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0), ("A01", 1, 0)])
    assert _crop_values(crops, ("A01", 0, 0)) == [200]
    assert crops[("A01", 1, 0)]["t0"].image is None          # never page 0 (1000) under another plane's name
    gfp = ic.crops_for_sites(_data(tmp_path, located={"F0": 1}, z_block={"handling": "best_focus", "planes_total": 5}),
                             _metrics(), [("A01", 1, 0)], channel="GFP")
    assert gfp[("A01", 1, 0)]["t0"].note == f"No GFP crop: {sentence}."
    source, _why = fmc.montage_source(data, "A01", "t0")
    store = fmc.TileStore(source, data=data)
    store.load(["F0", "F1"])
    assert store.failed == {"F1": f"ValueError: {sentence}"}
    assert np.unique(store._coarse["F0"][max(store._coarse["F0"])]).tolist() == [200.0]


def test_the_sentence_is_the_plot_lines_and_pipeline_infos_words():
    """The measured clause is ``measured_on_sentence``'s, so a subset reads ``planes 3, 5, 7, 9 of 11`` here as on the plot."""
    located = "Wells located on each tile's best-focus phase plane"
    cut = {"timepoints": {"0h": {"z_planes": 11, "z_plane_indices_kept": list(range(2, 9))}}}
    assert nanowell_z_sentence({"handling": "max", "planes_total": 11}, "GFP") == f"{located}; GFP measured on max projection (11 planes)."
    assert nanowell_z_sentence({"handling": "mean", "planes_total": 11, "plane_indices": [2, 4, 6, 8]}, "GFP") == (
        f"{located}; GFP measured on mean projection (planes 3, 5, 7, 9 of 11).")
    assert nanowell_z_sentence({"handling": "best_focus", "planes_total": 11}, "GFP") == (
        f"{located}; GFP measured on best-focus plane of each field (11 planes).")
    assert nanowell_z_sentence({"handling": "plane", "plane_index": 5, "planes_total": 11}, "GFP") == (
        f"{located}; GFP measured on plane 6 of 11.")
    assert nanowell_z_sentence({"handling": "volume", "planes_total": 11}, "GFP") == (
        f"{located}; GFP measured on whole volume (3-D).")
    # On a cut dataset the planes read against the planes acquired, and every plane the file holds is 7 of 11, not 11.
    assert nanowell_z_sentence({"handling": "plane", "plane_index": 4, "planes_total": 7}, "GFP", cut) == (
        f"{located}; GFP measured on plane 5 of 11.")
    assert nanowell_z_sentence({"handling": "max", "planes_total": 7, "plane_indices": list(range(2, 9))}, "GFP", cut) == (
        f"{located}; GFP measured on max projection (7 of 11 planes).")
    assert nanowell_z_sentence({"handling": "max", "planes_total": 11}, "") == f"{located}."
    assert nanowell_z_sentence({"handling": None}, "GFP") == "" == nanowell_z_sentence(None, "GFP")


def nanowell_z_sentence(block, channel, acquisition=None):
    return _nanowell_z_sentence(block, channel, acquisition, wells=["A01", "B01"])


def test_wells_an_earlier_version_kept_at_page_zero_are_said():
    located = "Wells located on each tile's best-focus phase plane"
    block = {"handling": "max", "planes_total": 11, "page0_wells": ["A01", "B01"]}
    assert nanowell_z_sentence(block, "GFP") == f"{located}; GFP measured on max projection (11 planes); 2 wells on plane 1 (earlier version)."
    assert nanowell_z_sentence({**block, "page0_wells": ["A01"]}, "") == f"{located}; 1 well on plane 1 (earlier version)."
    assert nanowell_z_sentence({"handling": None, "page0_wells": ["A01"]}, "GFP") == (
        "Wells shown on plane 1 of each stack (measured by an earlier version).")


# ── a dataset a converter cut: the run's indices are the acquisition's ────────────
KEPT = tuple(range(2, 9))                  # acquisition planes 3 to 9 of 11: seven pages


def _cut_stack(base: int) -> bytes:
    """Page p holds acquisition plane KEPT[p], with the value base * (acquisition index + 1)."""
    return _stack([base * (k + 1) for k in KEPT])


def _cut_data(tmp_path, z_block, located):
    data = _data(tmp_path, z_block=z_block, located=located)
    with zipfile.ZipFile(tmp_path / "in" / "A01.zip", "w") as zf:          # the cut stacks replace _data's
        for tile in ("F0", "F1"):
            zf.writestr(f"exp-{PHASE}-A01-{tile}-t0.tif", _cut_stack(1000))
            zf.writestr(f"exp-GFP-A01-{tile}-t0.tif", _cut_stack(10))
    data.z_kept = KEPT                     # the record's list: these members carry no plane list of their own
    return data


def test_a_cut_dataset_is_read_at_the_page_that_holds_the_recorded_acquisition_plane(tmp_path):
    data = _cut_data(tmp_path, {"handling": "max", "planes_total": 7, "plane_indices": [2, 3, 4]}, {"F0": 4, "F1": 6})
    crops = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0), ("A01", 1, 0)])
    assert _crop_values(crops, ("A01", 0, 0)) == [5000]      # acquisition plane 4 is page 2; reading page 4 gives 7000
    assert _crop_values(crops, ("A01", 1, 0)) == [7000]      # plane 6 is page 4; page 6 gives 9000
    gfp = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0)], channel="GFP")
    assert _crop_values(gfp, ("A01", 0, 0)) == [50]          # max over acquisition planes 2-4 (pages 0-2); pages 2-4 give 70
    source, why = fmc.montage_source(data, "A01", "t0")
    store = fmc.TileStore(source, data=data)
    store.load(["F0", "F1"])
    assert np.unique(store._coarse["F1"][max(store._coarse["F1"])]).tolist() == [7000.0]


def test_a_located_plane_zero_of_a_cut_dataset_is_not_page_zero(tmp_path):
    data = _cut_data(tmp_path, {"handling": "best_focus", "planes_total": 7}, {"F0": 3, "F1": 0})
    crops = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0), ("A01", 1, 0)])
    assert _crop_values(crops, ("A01", 0, 0)) == [4000]      # plane 3 is page 1 (the value 1000 * 4)
    assert crops[("A01", 1, 0)]["t0"].image is None          # plane 0 is not held by a file of planes 3-9: said, not page 0


def test_a_whole_volume_run_reads_the_plane_chosen_and_needs_no_located_plane(tmp_path):
    """A whole-volume run is only ever shown a plane or a projection (the bar has no *As measured* there), which
    ``z_view.resolve`` reads without the tile's ``geometry_plane_index``: a tile with no record is drawn at the plane
    chosen, phase and GFP alike, where the same tile at *As measured* of another handling is refused (``no_plane_sentence``)."""
    data = _data(tmp_path, z_block={"handling": "volume", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4]},
                 located={"F0": 1})                                  # F1 has no geometry_plane_index
    for channel, planes in (("", PHASE_PLANES), ("GFP", GFP_PLANES)):
        crops = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0), ("A01", 1, 0)], channel=channel, view=ZView("plane", 2))
        assert _crop_values(crops, ("A01", 0, 0)) == [planes["F0"][2]], channel
        assert _crop_values(crops, ("A01", 1, 0)) == [planes["F1"][2]], channel
    assert ic.tile_read(data, "A01", "t0", "F1", "GFP", ZView("max")).kind == "max"
    source, _why = fmc.montage_source(data, "A01", "t0", "GFP")
    store = fmc.TileStore(source, ZView("plane", 3), data=data)
    store.load(["F0", "F1"])
    assert not store.failed and np.unique(store._coarse["F1"][max(store._coarse["F1"])]).tolist() == [91.0]


def test_a_whole_volume_run_and_a_malformed_block_are_refused_in_words_not_raised(tmp_path):
    refusals = {"volume": "Review does not yet show a whole-volume run's frame",
                "max": "The dataset's z block says max but records no plane_indices."}
    for handling, said in refusals.items():
        data = _data(tmp_path, z_block={"handling": handling, "planes_total": 5})
        crop = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0)], channel="GFP")[("A01", 0, 0)]["t0"]
        assert crop.image is None and crop.note.startswith(f"No GFP crop: {said}")
        source, _why = fmc.montage_source(data, "A01", "t0", "GFP")
        store = fmc.TileStore(source, data=data)
        store.load(["F0"])                                       # does not raise
        assert list(store.failed) == ["F0"] and store.failed["F0"].startswith(f"ValueError: {said}")


def test_a_tile_store_needs_its_dataset(tmp_path):
    source, _why = fmc.montage_source(_data(tmp_path), "A01", "t0")
    with pytest.raises(TypeError):
        fmc.TileStore(source)                                    # a store without one would read page 0 in silence


def test_the_image_table_montage_frame_reads_the_chosen_plane(tmp_path):
    from review.features.nanowell import table_frame_compute as tfc

    data = _data(tmp_path, z_block={"handling": "plane", "plane_index": 3, "planes_total": 5})
    data.image_channels = ["GFP"]
    frame = tfc.channel_frame(data, "A01", "t0", "GFP", (0.0, 0.0, PX, SIDE, 2 * SIDE + 16))
    assert frame.values is not None, frame.note
    # Plane 3 of the GFP stacks is 90 on tile F0 (left) and 91 on F1 (40 um to its right); page 0 would be 10 and 11.
    assert frame.values[SIDE // 2, SIDE // 2] == 90.0 and frame.values[SIDE // 2, 100] == 91.0


@pytest.mark.parametrize("planes", [(1, 3), (0, 4)])
def test_a_chosen_plane_keeps_the_registered_positions(tmp_path, planes):
    """The full-resolution montage region at two planes. The tiles sit where the grid block put them (F0 at 0 um, F1 at
    40 um, 32 um wide, so a gap between them), whatever plane is read: the covered mask is identical, and each tile's value
    is that plane's. (1, 3) are the planes the two tiles were located on; (0, 4) are neither, so a reader that kept the
    located plane, or moved a tile with the plane, differs from both."""
    data = _data(tmp_path)
    source, why = fmc.montage_source(data, "A01", "t0")
    assert source is not None, why
    region, cols, rows = (0.0, 0.0, 72.0, 32.0), 144, 64         # 0.5 um a pixel: F0 is columns 0-63, F1 is 80-143
    seen = {}
    for plane in planes:
        store = fmc.TileStore(source, ZView("plane", plane), data=data)
        store.load(["F0", "F1"])
        values, out = store.values(region, cols, rows)
        seen[plane] = (values, out.covered)
    first, second = planes
    expected = np.zeros((rows, cols), dtype=bool)
    expected[:, :64] = True
    expected[:, 80:] = True
    for plane in planes:
        assert np.array_equal(seen[plane][1], expected)
        values = seen[plane][0]
        assert np.unique(values[:, :64]).tolist() == [float(PHASE_PLANES["F0"][plane])]
        assert np.unique(values[:, 80:]).tolist() == [float(PHASE_PLANES["F1"][plane])]
        assert np.isnan(values[:, 64:80]).all()


def test_crops_follow_the_page_view(tmp_path):
    """G3: ``crops_for_sites`` at plane 3 gives plane 3's value for both tiles, whatever plane each was located on (F0 on
    plane 1, F1 on plane 3) — and, unasked, still each tile's own located plane."""
    data = _data(tmp_path)
    sites = [("A01", 0, 0), ("A01", 1, 0)]
    chosen = ic.crops_for_sites(data, _metrics(), sites, view=ZView("plane", 3))
    assert _crop_values(chosen, ("A01", 0, 0)) == [400]          # F0: plane 3, not its located plane 1 (200)
    assert _crop_values(chosen, ("A01", 1, 0)) == [4000]
    each = ic.site_crops(data, _metrics(), ("A01", 0, 0), view=ZView("plane", 4))
    assert np.unique(each["t0"].image).tolist() == [500]         # the one-site form follows it too
    kept = ic.crops_for_sites(data, _metrics(), sites)
    assert _crop_values(kept, ("A01", 0, 0)) == [200] and _crop_values(kept, ("A01", 1, 0)) == [4000]
    projected = ic.crops_for_sites(data, _metrics(), [("A01", 0, 0)], channel="GFP", view=ZView("max"))
    assert _crop_values(projected, ("A01", 0, 0)) == [90]        # the max over all five, not the run's 0-2 (50)


def test_the_image_table_montage_follows_a_pinned_plane(tmp_path):
    from review.features.nanowell import table_frame_compute as tfc

    data = _data(tmp_path)                                       # measured: max over planes 0-2 (50 and 51)
    data.image_channels = ["GFP"]
    geometry = (0.0, 0.0, PX, SIDE, 2 * SIDE + 16)
    for view, left, right in ((ZView.MEASURED, 50.0, 51.0), (ZView("plane", 3), 90.0, 91.0), (ZView("plane", 0), 10.0, 11.0)):
        frame = tfc.channel_frame(data, "A01", "t0", "GFP", geometry, view)
        assert frame.values is not None, frame.note
        assert frame.values[SIDE // 2, SIDE // 2] == left and frame.values[SIDE // 2, 100] == right, view
        assert np.isnan(frame.values[SIDE // 2, SIDE + 4])       # the gap between the tiles is the same at every plane


def test_the_image_tables_frame_loader_hands_the_pinned_view_to_the_feature_and_keeps_one_frame_per_view(monkeypatch):
    """The Image Table keeps its frames across Generates, so a frame read at one plane must not answer for another, and the
    pinned plane (``image_compose.pinned_z_view``, from the snapshot Generate took) is what reaches the feature."""
    from review.data import dataset_dims
    from review.data.frame_load import nanowell_frame_of
    from review.data.nanowell_images import NanowellFrame, montage_token
    from review.features.image_browser.image_table import image_compose as compose

    asked = []

    class Features:
        def query(self, key, ctx, well, tp, token, *, view, default=None):
            asked.append(view)
            return NanowellFrame(np.full((2, 2), float(view.plane_index if view.plane_index is not None else -1), np.float32))

    table = SimpleNamespace(drawn_plane="plane:3", fixed_vals={"plane": "plane:3"}, scan_misses=set(), raw_fallbacks=set(),
                            partial_scans=set())
    ctx = SimpleNamespace(features=Features(), state=SimpleNamespace(image_table=table))
    monkeypatch.setattr(dataset_dims, "dataset_has_stacks", lambda _ctx: True)
    for name in ("_raw_fallbacks", "_scan_misses", "_partial_scans"):
        monkeypatch.setattr(compose, name, lambda _ctx: set())
    token, cache = montage_token("GFP"), {}
    assert compose._load_array(ctx, cache, "A01", token, "t0", "")[0, 0] == 3.0
    table.drawn_plane = "plane:1"                                # the next Generate, at another plane, in the same cache
    assert compose._load_array(ctx, cache, "A01", token, "t0", "")[0, 0] == 1.0
    assert asked == [ZView("plane", 3), ZView("plane", 1)]
    assert nanowell_frame_of(cache, "A01", token, "t0", ZView("plane", 3)).values[0, 0] == 3.0
    assert nanowell_frame_of(cache, "A01", token, "t0", ZView("plane", 1)).values[0, 0] == 1.0
    assert nanowell_frame_of(cache, "A01", token, "t0") is None  # nothing was read as measured


def test_the_crop_figures_say_the_plane_they_are_cut_at(tmp_path):
    """The Z bar is offered on the Array view only, but the Extremes montage and the Distribution window's pop-out are cut at
    the page's plane too: their note carries the chip's words, and a measured page's note is the run's sentence alone."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell.state import NanowellState

    data = _data(tmp_path, z_block={"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2]})
    st = NanowellState(data=data)                                # the real state
    run_says = nwc.z_sentence(data, "")
    assert run_says and nwc.crop_z_sentence(st, "", {}) == run_says
    st.z_view = ZView("plane", 3)
    said = nwc.crop_z_sentence(st, "", {})
    assert said == f"{run_says} Located on phase, best-focus plane \u00b7 showing phase, plane 4 of 5."


def test_the_loaded_dataset_carries_its_z_block_and_says_it(tmp_path):
    import json

    from review.features.nanowell.collect import load_nanowell_data
    from tests.test_nanowell_review_data import _dataset, _row
    from util.acquisition_record import read_record_file, write_record_file

    out = _dataset(tmp_path, {"A01": [_row("t_c", 0, 0, n=1, c=0.1)]})
    info = json.loads((out / "pipeline_info.json").read_text())
    info["z"] = {"handling": "mean", "planes_total": 7, "plane_indices": [2, 4, 6]}
    (out / "pipeline_info.json").write_text(json.dumps(info))
    record_path = out.parent / "in" / "acquisition.json"
    record = read_record_file(record_path)
    for tp in record["timepoints"].values():
        tp["z_planes"], tp["z_plane_indices_kept"] = 11, list(range(2, 9))
    write_record_file(record_path, record)
    data = load_nanowell_data(out)
    assert data.z_block == info["z"] and data.z_kept == tuple(range(2, 9))
    from review.features.nanowell import controller as nwc

    assert nwc.z_sentence(data, "GFP") == ("Wells located on each tile's best-focus phase plane; "
                                           "GFP measured on mean projection (planes 3, 5, 7 of 11).")


# ── the real page ────────────────────────────────────────────────────────────
pytest.importorskip("PySide6")
from tests.test_nanowell_full_montage import montage_page  # noqa: E402,F401  (the page fixture)


def test_the_status_and_details_name_the_handling(montage_page, qtbot):
    from review.features.nanowell import controller as nwc
    from tests.test_nanowell_full_montage import _footer, _full
    from tests.test_nanowell_page import _texts

    ctx, _in_dir = montage_page
    st = ctx.state.feature_slice("nanowell")
    sentence = "Wells located on each tile's best-focus phase plane."
    # A 2-D dataset says nothing of Z.
    st_footer_2d = _footer(ctx)
    nwc.set_view(ctx, "distribution")
    details_2d = _texts(ctx, "nw-footer")
    assert not any("Wells located" in line for line in [*st_footer_2d, *details_2d])
    nwc.set_view(ctx, "array")
    # The same dataset run with a handling: every tile located on page 0 of its one-page member.
    st.data.z_block = {"handling": "max", "planes_total": 5, "plane_indices": [0, 1, 2]}
    for block in st.data.grids["A01"].values():
        for tile in block.get("tiles") or []:
            tile["geometry_plane_index"] = 0
    _full(qtbot, ctx)
    assert any(line.endswith(f"from the raw tiles in A01.zip. {sentence}") for line in _footer(ctx))
    nwc.set_view(ctx, "distribution")
    drawn = f"{sentence[:-1]}; GFP measured on max projection (planes 1 to 3 of 5)."       # the Distribution measures GFP
    details = _texts(ctx, "nw-footer")
    assert [line for line in details if line != drawn] == details_2d and drawn in details


def test_the_rare_responders_details_name_the_handling(tmp_path):
    from review.features.nanowell import _rare_controller as rc
    from tests.test_nanowell_rare_moving_average import _plate, _result

    plate = _plate(tmp_path)
    _key, plain = _result(plate)
    without = list(rc.footer_of(plain).notes)
    plate[1].z_block = Z_MAX
    _key, result = _result(plate)
    located = "Wells located on each tile's best-focus phase plane."
    notes = list(rc.footer_of(result).notes)
    assert notes.count(located) == 1 and [n for n in notes if n != located] == without


def test_the_full_resolution_layer_reads_each_tiles_located_plane(montage_page, qtbot):
    """Through the real page: ``controller._array_image`` builds the ``TileStore`` with the page's dataset, so a store built
    without it (page 0 of every stack) or one that ignored the per-tile plane reads 1000..4000 here, not the located plane's."""
    from tests.test_nanowell_full_montage import PHASE as PHASE_TOKEN
    from tests.test_nanowell_full_montage import SIDE as TILE_SIDE
    from tests.test_nanowell_full_montage import VALUES, _full

    ctx, in_dir = montage_page
    st = ctx.state.feature_slice("nanowell")
    located = {"F0": 2, "F1": 1, "F2": 2, "F3": 1}
    with zipfile.ZipFile(in_dir / "A01.zip", "w") as zf:
        for tp in ("t_c", "t_a"):
            for tile, value in VALUES.items():
                buffer = io.BytesIO()
                tifffile.imwrite(buffer, np.stack([np.full((TILE_SIDE, TILE_SIDE), value + 100 * k, np.uint16)
                                                   for k in range(3)]), photometric="minisblack")
                zf.writestr(f"exp-{PHASE_TOKEN}-A01-{tile}-{tp}.tif", buffer.getvalue())
    st.data.z_block = {"handling": "best_focus", "planes_total": 3, "plane_indices": [0, 1, 2]}
    for block in st.data.grids["A01"].values():
        for tile in block.get("tiles") or []:
            tile["geometry_plane_index"] = located[tile["tile"]]
    _full(qtbot, ctx)
    held = st.tile_store._coarse
    for tile, value in VALUES.items():
        levels = held[tile]
        assert np.unique(levels[max(levels)]).tolist() == [float(value + 100 * located[tile])], tile


def test_the_controllers_sentence_counts_every_well_of_the_plate_not_the_selection():
    """The number matches the plate. The page may be reading one well (``data.wells``), and the sentence still counts the
    wells of the plate that have a table (``data.available``) and are listed on page 0."""
    import pandas as pd

    from review.features.nanowell.collect import NanowellData
    from review.features.nanowell.controller import z_sentence

    block = {"handling": "max", "planes_total": 11, "page0_wells": ["A01", "B01", "H12"]}
    data = NanowellData(sites=pd.DataFrame({"well": ["A01"], "timepoint": ["0h"]}), z_block=block,
                        available=["A01", "B01", "C01"])
    assert data.wells == ["A01"]
    assert z_sentence(data, "").endswith("; 2 wells on plane 1 (earlier version).")


def test_a_new_plane_empties_every_crop_store(montage_page):
    """Through the real page: the crop stores hold crops of one plane, so the Z bar's step empties them (the page's, the
    Distribution window's and the pop-out's extra channels') and what the reads are of is the plane held now."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell.image_compute import Crop

    ctx, _in_dir = montage_page
    st = ctx.state.feature_slice("nanowell")
    site = ("A01", 0, 0)
    st.crops[site] = {"": Crop(None, "", "cut at the old plane")}
    st.window_crops.add({site: {"": Crop(None, "", "cut at the old plane")}}, ["t0"])
    st.popout_crops[(site, "GFP")] = {"": Crop(None, "", "cut at the old plane")}
    st.fetching.add(("crops", site, ("", ZView.MEASURED)))
    # A montage read is of no plane (``_crop_identity`` is None), so a step keeps waiting on it. The page's own build may
    # still have one in flight here on a slow runner, which is why this asserts on the crop reads rather than on an
    # empty set: the montage marker is added on purpose, and must survive.
    montage = ("montages", ("A01", "t_a"), None)
    st.fetching.add(montage)
    nwc.set_z_view(ctx, ZView("plane", 1))
    assert not st.crops and not st.window_crops and not st.popout_crops
    assert {key for key in st.fetching if key[0] != "montages"} == set()
    assert montage in st.fetching
    assert nwc._crop_identity(st, "crops") == ("", ZView("plane", 1))
    assert nwc._crop_identity(st, "popout_crops") == (None, ZView("plane", 1))
    assert nwc._crop_identity(st, "montages") is None


def test_a_crop_read_that_finishes_after_the_plane_moved_is_dropped(montage_page, monkeypatch):
    """A read started at the old plane and delivered after the step must not put its crops in the stores of the new one."""
    from core import worker_bridge
    from review.features.nanowell import controller as nwc

    ctx, _in_dir = montage_page
    st = ctx.state.feature_slice("nanowell")
    site, landed, jobs = ("A01", 0, 0), [], []
    monkeypatch.setattr(worker_bridge, "run_off_thread", lambda job, on_done, on_failed: jobs.append(on_done) or object())
    nwc._fetch(ctx, "crops", site, lambda: None, failed=lambda message: message, deliver=landed.append)
    assert len(jobs) == 1
    nwc.set_z_view(ctx, ZView("plane", 1))
    jobs[0]({site: {}})                                          # the old read arrives
    assert landed == []
    nwc._fetch(ctx, "crops", site, lambda: None, failed=lambda message: message, deliver=landed.append)
    jobs[1]({site: {}})                                          # a read begun at the new plane arrives
    assert landed == [{site: {}}]
