"""The Nanowells page reads its raw tiles through Review's decode door, at the plane each image is of (tracker R11).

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

from review.domain.z_view import ZView, nanowell_z_sentence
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


def test_the_sentence_names_where_the_wells_were_located_and_what_the_channel_was_measured_on():
    located = "Wells located on each tile's best-focus phase plane"
    assert nanowell_z_sentence({"handling": "max", "planes_total": 11}, "GFP") == f"{located}; GFP measured on max projection (11 planes)."
    assert nanowell_z_sentence({"handling": "mean", "planes_total": 11, "plane_indices": [2, 3, 4]}, "GFP") == (
        f"{located}; GFP measured on mean projection (3 of 11 planes).")
    assert nanowell_z_sentence({"handling": "best_focus", "planes_total": 11}, "GFP") == (
        f"{located}; GFP measured on each tile's best-focus plane.")
    assert nanowell_z_sentence({"handling": "plane", "plane_index": 5, "planes_total": 11}, "GFP") == (
        f"{located}; GFP measured on plane 6 of 11.")
    assert nanowell_z_sentence({"handling": "max", "planes_total": 11}, "") == f"{located}."
    assert nanowell_z_sentence({"handling": None}, "GFP") == "" == nanowell_z_sentence(None, "GFP")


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
    drawn = f"{sentence[:-1]}; GFP measured on max projection (3 of 5 planes)."       # the Distribution measures GFP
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
