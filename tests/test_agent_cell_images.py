"""What ``agent.cell_images`` shows, states and refuses (``review/features/agent/cell_images.py``).

The plate is ``tests/fixtures/field_image_dataset.py``'s with a brightness of its own for every cell at every timepoint, so
that an order has one answer. Pixels are computed here from its arrays. Tracks are ``tests/fixtures/tracked_dataset.py``'s.
"""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from agent.protocol import CellImages, Refused, encode_result, read_params
from review.core import cell_sets
from review.features.agent import _image_page, cell_images
from tests.fixtures.field_image_dataset import BOXES, SHAPE, build_field_image_dataset, corrected_of, edit_archive, name_of, raw_of
from tests.fixtures.tracked_dataset import build_tracked_dataset
from tests.test_agent_field_image import opened

GFP = [{"channel": "gfp", "show": "corrected"}]
MEAN = "GFP Mean Intensity"
#: How much of the image the page shows around a cell.
PAD = 18
YELLOW = (255, 255, 0)
BORDER = {"well": "B02", "fov": "1", "timepoint_h": 48.0, "cell": 4}
DIM = {"well": "A01", "fov": "1", "timepoint_h": 24.0, "cell": 3}


def brightness(well: str, fov: str, hours: float, cell: int) -> float:
    return {1: 960.0, 2: 760.0, 3: 180.0, 4: 860.0}[cell] + 5 * (well == "B02") + 2 * (fov == "2") - hours / 48


def _write(root) -> None:
    build_field_image_dataset(root)
    for table in (root / "out").glob("measurements_*.csv"):
        rows = pd.read_csv(table, dtype={"fov": str})
        rows["gfp_mean_intensity"] = [brightness(*key) for key in zip(rows.well, rows.fov, rows.timepoint_hours, rows.nucleus_id)]
        rows.loc[(rows.nucleus_id == 3) & (rows.timepoint_hours == 48), "gfp_mean_intensity"] = np.nan
        rows.to_csv(table, index=False)


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    root = tmp_path_factory.mktemp("cell-images") / "plate"
    _write(root)
    return root


@pytest.fixture
def ctx(qtbot, plate):
    return opened(qtbot, plate)


@pytest.fixture
def tiles(monkeypatch) -> list:
    """The cells as they are handed to the sheet, each with its own pixels."""
    held, sheet = [], cell_images._sheet

    def spied(page, cells, *more):
        held[:] = cells
        return sheet(page, cells, *more)
    monkeypatch.setattr(cell_images, "_sheet", spied)
    return held


def ask(ctx, **asked) -> tuple[np.ndarray, dict]:
    answer = json.loads(encode_result(1, ctx.features.query("agent.cell_images", ctx, read_params(CellImages, asked))))["result"]
    assert set(answer) == {"png", "drawn"}
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(answer["png"]))).convert("RGB")), answer["drawn"]


def refused(ctx, **asked) -> str:
    with pytest.raises(Refused) as caught:
        ask(ctx, **asked)
    return str(caught.value)


def which(drawn) -> list[tuple]:
    return [(c["well"], c["fov"], c["timepoint_h"], c["cell"]) for c in drawn["cells"]]


def cut(image: np.ndarray, fov: str, cell: int) -> np.ndarray:
    y0, y1, x0, x1 = BOXES[fov][cell]
    return image[max(0, y0 - PAD):min(SHAPE[0], y1 + PAD), max(0, x0 - PAD):min(SHAPE[1], x1 + PAD)]


def tinted(crop, low, high, tint=(0, 1, 0)) -> np.ndarray:
    gray = (np.clip(crop.astype(np.float32), low, high) - low) / (high - low)
    return gray[..., None] * np.array(tint) * 255


def same(got, expected) -> None:
    assert got.shape == expected.shape
    np.testing.assert_allclose(got.astype(float), expected, atol=2.0)       # the page rounds down for each channel


def stretched(crop, tint=(0, 1, 0)) -> np.ndarray:
    """A tile as the page draws one without a window: from its own 1st to its own 99th percentile."""
    return tinted(crop, *np.percentile(crop.astype(np.float32), [1, 99]), tint)


# ── which cells ──────────────────────────────────────────────────────────────
def test_with_nothing_asked_the_cells_are_the_pages_own(ctx, tiles):
    """Every channel, the raw image, each tile stretched on its own, and the cells that no result counts, which are named."""
    _png, drawn = ask(ctx, outlines=False)
    everyone = [(w, f, h, c) for w in ("A01", "B02") for h in (24.0, 48.0) for f in BOXES for c in BOXES[f]]
    assert sorted(which(drawn)) == sorted(everyone) and drawn["cells_found"] == 24 and drawn["cells_not_shown"] == 0
    assert drawn["cells_outside_the_datasets_gates_and_filters"] == {"count": 4, "are_among_these": True}
    assert [c["cell"] for c in drawn["cells"] if not c["counted"]] == [4] * 4 and ctx.state.channel.fluor_channels == list(drawn["windows"])
    assert {w["image"] for w in drawn["windows"].values()} == {"raw"} and {w["low"] for w in drawn["windows"].values()} == {None}
    at = which(drawn).index(("B02", "1", 48.0, 2))
    ask(ctx, channels=[{"channel": name} for name in drawn["windows"]], cells=[{**BORDER, "cell": 2}], outlines=False)
    alone = tiles[0].rgb
    ask(ctx, outlines=False)
    np.testing.assert_array_equal(tiles[at].rgb, alone)
    ask(ctx, channels=[{"channel": "gfp", "colors": "Greens"}], cells=[{**BORDER, "cell": 2}], outlines=False)
    same(tiles[0].rgb, stretched(cut(raw_of("B02", "GFP", "1", 48.0), "1", 2)))


def test_the_brightest_cells_come_first_with_their_values(ctx, tiles):
    _png, drawn = ask(ctx, channels=GFP, sort_by=MEAN, count=5, outlines=False, counted_only=True)
    counted = [(w, f, h, c) for w in ("A01", "B02") for h in (24.0, 48.0) for f in BOXES for c in BOXES[f] if c != 4]
    order = sorted((k for k in counted if k[3] != 3 or k[2] == 24), key=lambda k: -brightness(*k))
    assert which(drawn) == order[:5]
    assert [c["values"] for c in drawn["cells"]] == [{"gfp_mean_intensity": brightness(*k)} for k in order[:5]]
    assert [c["number"] for c in drawn["cells"]] == [1, 2, 3, 4, 5] and all(c["counted"] for c in drawn["cells"])
    assert drawn["cells_found"] == len(counted) == 20 and drawn["cells_not_shown"] == 15
    assert drawn["cells_outside_the_datasets_gates_and_filters"] == {"count": 4, "are_among_these": False}
    assert drawn["order"] == f"{MEAN}, highest first; a cell without a value comes last"
    assert drawn["properties"] == {"gfp_mean_intensity": MEAN}
    crops = [cut(corrected_of(w, "GFP", f, h), f, c) for w, f, h, c in order[:5]]
    low, high = min(c.min() for c in crops), max(c.max() for c in crops)
    assert drawn["windows"] == {"gfp": {"low": None, "high": None, "set_by": "each cell's own, from its 1st to its 99th percentile",
                                        "images_lowest": low, "images_highest": high, "image": "corrected"}}
    for cell, crop in zip(tiles, crops, strict=True):
        same(cell.rgb, stretched(crop))


def test_the_dimmest_cells_and_the_ones_after_them(ctx):
    _png, first = ask(ctx, channels=GFP, counted_only=True, sort_by=MEAN, highest_first=False, count=2)
    assert which(first) == [("A01", "1", 24.0, 3), ("B02", "1", 24.0, 3)]
    _png, after = ask(ctx, channels=GFP, counted_only=True, sort_by=MEAN, highest_first=False, count=2, skip=1)
    assert which(after) == [("B02", "1", 24.0, 3), ("A01", "1", 48.0, 2)]
    assert [c["number"] for c in after["cells"]] == [2, 3] and after["cells_not_shown"] == 18
    _png, last = ask(ctx, channels=GFP, counted_only=True, sort_by=MEAN, highest_first=False, skip=18)
    assert [c["values"]["gfp_mean_intensity"] for c in last["cells"]] == [None, None], "a cell without a value is last"


def test_a_search_is_narrowed_by_well_time_field_and_range(ctx):
    _png, drawn = ask(ctx, channels=GFP, counted_only=True, wells=["B02"], timepoints_h=[48], fovs=["1"], where=[{"property": MEAN, "low": 500}])
    assert which(drawn) == [("B02", "1", 48.0, 1), ("B02", "1", 48.0, 2)]
    assert drawn["order"] == "as the table holds them, by well"
    _png, drawn = ask(ctx, channels=GFP, counted_only=True, where=[{"property": "gfp_mean_intensity", "high": 500}])
    assert which(drawn) == [("A01", "1", 24.0, 3), ("B02", "1", 24.0, 3)]


def test_a_cell_the_dataset_leaves_out_is_marked_and_can_be_left_out(ctx):
    asked = {"channels": GFP, "wells": ["B02"], "timepoints_h": [48], "sort_by": MEAN, "count": 2, "fovs": ["1"]}
    _png, drawn = ask(ctx, **asked)
    assert which(drawn) == [("B02", "1", 48.0, 1), ("B02", "1", 48.0, 4)]
    assert [c["counted"] for c in drawn["cells"]] == [True, False]
    assert drawn["cells"][1]["left_out_by"] == ["touches the image border"] and "left_out_by" not in drawn["cells"][0]
    assert which(ask(ctx, **asked, counted_only=True)[1]) == [("B02", "1", 48.0, 1), ("B02", "1", 48.0, 2)]
    only = {**asked, "where": [{"property": MEAN, "low": 860, "high": 870}], "counted_only": True}
    assert refused(ctx, **only) == ("All 1 cells that fit are left out by the dataset's own gates and filters. Without counted_only they are shown.")


def test_named_cells_are_shown_in_their_order_whether_or_not_they_count(ctx, tiles):
    _png, drawn = ask(ctx, channels=[{"channel": "DAPI"}], cells=[BORDER, DIM], values=[MEAN], outlines=False)
    assert which(drawn) == [("B02", "1", 48.0, 4), ("A01", "1", 24.0, 3)] and drawn["order"] == "as asked"
    assert [c["counted"] for c in drawn["cells"]] == [False, True]
    assert [c["values"]["gfp_mean_intensity"] for c in drawn["cells"]] == [864.0, 179.5]
    assert drawn["cells_outside_the_datasets_gates_and_filters"] == {"count": 1, "are_among_these": True}
    same(tiles[0].rgb, stretched(cut(raw_of("B02", "DAPI", "1", 48.0), "1", 4), tiles_tint(tiles[0].rgb)))
    assert which(ask(ctx, channels=GFP, cells=[BORDER, DIM], sort_by=None)[1])[0][0] == "B02"


def tiles_tint(rgb) -> tuple:
    """The page's own color of a channel, read off its brightest pixel."""
    return tuple(rgb.reshape(-1, 3).max(axis=0) / 255)


# ── how they are shown ───────────────────────────────────────────────────────
def test_a_window_that_is_asked_for_is_every_cells(ctx, tiles):
    _png, drawn = ask(ctx, channels=[{**GFP[0], "window_low": 100.0, "window_high": 500.0}], cells=[BORDER, DIM], outlines=False)
    window = drawn["windows"]["gfp"]
    assert (window["low"], window["high"], window["set_by"]) == (100.0, 500.0, "the request")
    for cell, c in zip(tiles, (BORDER, DIM), strict=True):
        same(cell.rgb, tinted(cut(corrected_of(c["well"], "GFP", "1", c["timepoint_h"]), "1", c["cell"]), 100, 500))


def test_the_raw_image_two_channels_and_a_color(ctx, tiles):
    _png, drawn = ask(ctx, cells=[DIM], outlines=False, channels=[
        {"channel": "gfp", "colors": "Magenta"}, {"channel": "dapi", "show": "raw", "colors": "Greens"}])
    want = 0
    for name, tint in (("GFP", (1, 0, 1)), ("DAPI", (0, 1, 0))):
        crop = cut(raw_of("A01", name, "1", 24.0), "1", 3)
        assert drawn["windows"][name.lower()]["images_lowest"] == crop.min() and drawn["windows"][name.lower()]["image"] == "raw"
        want = want + stretched(crop, tint)
    same(tiles[0].rgb, np.clip(want, 0, 255))


def test_the_outline_is_the_cells_own_and_can_be_left_out(ctx, tiles):
    _png, drawn = ask(ctx, channels=GFP, cells=[DIM])
    on = (tiles[0].rgb == YELLOW).all(axis=-1)
    ys, xs = np.nonzero(on)
    y0, y1, x0, x1 = BOXES["1"][3]
    assert (ys.min(), ys.max() + 1, xs.min(), xs.max() + 1) == (PAD, PAD + y1 - y0, PAD, PAD + x1 - x0) and not on[PAD + 3, PAD + 3]
    assert drawn["outlines"] == "The yellow line is the cell's own outline."
    _png, plain = ask(ctx, channels=GFP, cells=[DIM], outlines=False)
    assert plain["outlines"] is None and not (tiles[0].rgb == YELLOW).all(axis=-1).any()


def test_each_cell_is_where_the_answer_says_at_the_scale_it_says(ctx, tiles):
    png, drawn = ask(ctx, channels=GFP, sort_by=MEAN, count=7, outlines=False)
    said = drawn["picture"]
    scale = said["picture_px_per_image_px"]
    assert said["size_px"] == [png.shape[1], png.shape[0]] and max(said["size_px"]) <= 1200 and scale == int(scale) > 1
    assert said["um_per_image_px"] == 0.65 and said["um_per_picture_px"] == pytest.approx(0.65 / scale, abs=1e-5)
    for cell, row in zip(tiles, drawn["cells"], strict=True):
        (y, x), want = (row["picture"]["y"], row["picture"]["x"]), np.kron(cell.rgb, np.ones((int(scale), int(scale), 1), np.uint8))
        np.testing.assert_array_equal(png[y:y + want.shape[0], x:x + want.shape[1]], want)
    places = [(r["picture"]["row"], r["picture"]["column"]) for r in drawn["cells"]]
    assert places == sorted(set(places)) and places[0] == (1, 1)
    small, reduced = ask(ctx, channels=GFP, sort_by=MEAN, count=1, max_px=300)
    assert max(small.shape) <= 300 and reduced["picture"]["picture_px_per_image_px"] >= 1
    assert refused(ctx, channels=GFP, sort_by=MEAN, count=24, max_px=300).startswith("24 cells do not fit a picture of 300 pixels large enough to see.")


def test_without_a_count_as_many_cells_as_fit_are_shown_and_the_rest_are_said(ctx):
    _png, drawn = ask(ctx, channels=GFP, sort_by=MEAN, max_px=600)
    n = len(drawn["cells"])
    assert 1 < n < 24 and drawn["cells_not_shown"] == 24 - n
    assert drawn["notes"] == [f"The Cell Browser shows 24 cells at once. {n} fit this picture. skip {n} shows the next."]
    _png, after = ask(ctx, channels=GFP, sort_by=MEAN, max_px=600, skip=n)
    assert after["cells"][0]["number"] == n + 1 and after["cells_not_shown"] == 24 - len(after["cells"])


# ── what is missing ──────────────────────────────────────────────────────────
@pytest.fixture
def holed(qtbot, tmp_path):
    root = tmp_path / "holed"
    _write(root)
    edit_archive(root / "out" / "A01_out.zip", {f"{name_of('A01', 'GFP', '1', 24.0)}_tophat.tif": None,
                                                f"{name_of('A01', 'DAPI', '1', 48.0)}_labels.tif": None})
    edit_archive(root / "in" / "A01.zip", {f"{name_of('A01', 'GFP', '1', 24.0)}.tif": None})
    edit_archive(root / "out" / "B02_out.zip", {f"{name_of('B02', 'GFP', '1', 48.0)}_tophat.tif": None})
    return opened(qtbot, root)


def test_a_cell_without_a_picture_is_named_and_never_drawn_black(holed, tiles):
    asked = [DIM, {**DIM, "timepoint_h": 48.0}, BORDER, {**DIM, "well": "B02"}]
    png, drawn = ask(holed, channels=GFP, cells=asked)
    gone, unmapped, raw, whole = drawn["cells"]
    assert gone["picture"] is None and "GFP" in gone["why_no_picture"] and "A01" in gone["why_no_picture"]
    assert unmapped["picture"] is None
    assert unmapped["why_no_picture"] == "The run saved no label map for A01, field 1, 48 h, so the cell has no shape to cut out."
    assert raw["shows_less"] == "gfp is the raw image, because the run saved no corrected one: the background is still in it."
    assert "shows_less" not in whole and "why_no_picture" not in whole and whole["picture"] is not None
    assert (raw["picture"]["row"], whole["picture"]["row"]) == (2, 2)
    assert not (png[:raw["picture"]["y"] - 40] == 0).all(axis=-1).any(), "a place without a picture stays the paper's color"
    _png, both = ask(holed, channels=[*GFP, {"channel": "dapi", "show": "corrected"}], cells=[DIM])
    assert "GFP" in both["cells"][0]["shows_less"] and both["cells"][0]["picture"] is not None
    assert refused(holed, channels=GFP, cells=[DIM]).startswith("None of these cells has a picture. ")


# ── a saved list, a track ────────────────────────────────────────────────────
def test_a_saved_lists_cells_are_shown_and_its_stale_ones_said(ctx):
    cell_sets.add_set(ctx, [("A01", "1", "24h", 3), ("B02", "1", "48h", 4)], name="mine")
    _png, drawn = ask(ctx, channels=GFP, saved_list="mine")
    assert which(drawn) == [("A01", "1", 24.0, 3), ("B02", "1", 48.0, 4)]
    _png, drawn = ask(ctx, channels=GFP, saved_list="mine", sort_by=MEAN)
    assert which(drawn) == [("B02", "1", 48.0, 4), ("A01", "1", 24.0, 3)]
    cell_sets.add_set(ctx, [("A01", "1", "24h", 3), ("A01", "1", "24h", 77)], name="older")
    _png, drawn = ask(ctx, channels=GFP, saved_list="older")
    assert which(drawn) == [("A01", "1", 24.0, 3)]
    assert drawn["notes"] == ["1 cells of older are not measured any more, so they are not here."]
    ctx.state.cell_sets.stale = {"mine": {"B02": 1}}
    _png, drawn = ask(ctx, channels=GFP, saved_list="mine")
    assert which(drawn) == [("A01", "1", 24.0, 3)]
    assert drawn["notes"][0].startswith("mine is stale: 1 of 2 cells are in wells segmented again")
    ctx.state.cell_sets.stale = {"mine": {"B02": 1, "A01": 1}}
    assert refused(ctx, channels=GFP, saved_list="mine").startswith("mine has no cell to show. stale: 2 of 2")
    assert refused(ctx, channels=GFP, saved_list="theirs").startswith("Unknown saved list of cells 'theirs'")
    assert ctx.state.cell_sets.browsing is None and [s.name for s in ctx.state.cell_sets.sets] == ["mine", "older"]


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    root = tmp_path_factory.mktemp("cells-over-time") / "film"
    return build_tracked_dataset(root, wells=("A01", "B01"), copies={}, with_images=True, untracked=("B01",)), root


def test_a_build_without_tracking_says_so_rather_than_that_the_cells_were_not_followed(qtbot, film, monkeypatch):
    _made, root = film
    ctx = opened(qtbot, root)
    present = ctx.features.service
    monkeypatch.setattr(ctx.features, "service", lambda key: None if key.startswith("tracking.") else present(key))
    follow = {"well": "A01", "fov": "001", "timepoint_h": 0, "cell": 7}
    assert refused(ctx, channels=GFP, follow=follow) == "This build of All-Well has no Tracking page, so a cell cannot be followed."


def test_a_cell_is_followed_to_the_end_of_its_track(qtbot, film):
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    _made, root = film
    ctx = opened(qtbot, root)
    _png, drawn = ask(ctx, channels=GFP, follow={"well": "A01", "fov": "001", "timepoint_h": 0, "cell": 7}, values=[MEAN])
    hours = [c["timepoint_h"] for c in drawn["cells"]]
    track = drawn["track"]
    assert {c["cell"] for c in drawn["cells"]} == {7} and len(hours) == 6 and hours == sorted(hours)
    assert (track["from_h"], track["to_h"], track["ends_before_the_images_do"]) == (hours[0], hours[-1], True)
    assert track["the_images_run_to_h"] > hours[-1] and track["timepoints_without_the_cell_h"] == []
    values = [c["values"]["gfp_mean_intensity"] for c in drawn["cells"]]
    assert np.diff(values).tolist() == [10.0] * 5 and drawn["order"] == "over time"
    _png, whole = ask(ctx, channels=GFP, follow={"well": "A01", "fov": "001", "timepoint_h": 0, "cell": 1})
    assert len(whole["cells"]) == 12 and whole["track"]["ends_before_the_images_do"] is False
    nowhere = {"channels": GFP, "follow": {"well": "B01", "fov": "001", "timepoint_h": 0, "cell": 7}}
    assert refused(ctx, **nowhere) == "Cell 7 of B01, field 001, 0 h cannot be followed: the cells of B01 were not followed over time."
    nobody = {"channels": GFP, "follow": {"well": "A01", "fov": "001", "timepoint_h": 0, "cell": 99}}
    assert refused(ctx, **nobody).endswith("cannot be followed: it is in no track, or is not in the table.")


def test_a_cell_measured_through_its_depth_is_shown_on_its_planes_and_from_the_side(qtbot, tmp_path, tiles):
    build_tracked_dataset(tmp_path / "deep", wells=("A01",), copies={}, with_images=True, depth=6, z_step_um=2.0, pixel_size_um=0.5,
                          n_timepoints=2)
    ctx = opened(qtbot, tmp_path / "deep")
    cell = {"well": "A01", "fov": "001", "timepoint_h": 0, "cell": 1}
    _png, one = ask(ctx, channels=GFP, cells=[cell])
    height, width = tiles[0].rgb.shape[:2]
    assert one["cells"][0]["plane"].startswith("Z:") and "planes" not in one["cells"][0]
    _png, strip = ask(ctx, channels=GFP, cells=[cell], tile_shows="planes")
    planes = strip["cells"][0]["planes"]
    assert planes == [1, 2, 3, 4], "the three it is on and the one after: there is none before"
    assert tiles[0].rgb.shape[:2] == (height, 4 * width + 3)
    _png, side = ask(ctx, channels=GFP, cells=[cell], tile_shows="side view")
    assert tiles[0].rgb.shape[0] > height + 6 and tiles[0].rgb.shape[1] == width and side["cells"][0]["depth"]
    assert "shows_less" not in one["cells"][0]
    edit_archive(tmp_path / "deep" / "out" / "A01_out.zip", {"exp_GFP_A01_001_00h00m_tophat.tif": None})
    _png, raw = ask(opened(qtbot, tmp_path / "deep"), channels=GFP, cells=[cell])
    assert raw["cells"][0]["shows_less"].startswith("gfp is the raw image")


def test_planes_are_refused_of_flat_cells(ctx):
    assert refused(ctx, channels=GFP, tile_shows="planes") == (
        "tile_shows 'planes' is for cells measured through their whole depth. This dataset's cells are flat.")


# ── refusals, and nothing left behind ────────────────────────────────────────
@pytest.mark.parametrize("asked, says", [
    ({"cells": [DIM], "saved_list": "x"}, "cells and saved_list each say which cells to show. Give one."),
    ({"cells": [DIM], "wells": ["A01"]}, "cells says which cells to show, so wells would have no effect. Leave it out."),
    ({"follow": DIM, "sort_by": MEAN, "counted_only": True}, "follow says which cells to show, so sort_by, counted_only would have"),
    ({"saved_list": "x", "fovs": ["1"]}, "saved_list says which cells to show, so fovs would have no effect."),
    ({"highest_first": False}, "highest_first says how sort_by orders the cells, and there is no sort_by."),
    ({"max_px": 299}, "max_px must be from 300 to 2000, not 299."), ({"max_px": 2001}, "max_px must be from 300 to 2000, not 2001."),
    ({"count": 0}, "count must be from 1 to 100, not 0."), ({"count": 101}, "count must be from 1 to 100, not 101."),
    ({"skip": -1}, "skip cannot be negative."), ({"skip": 24}, "There are 24 such cells, and skip passes over 24."),
    ({"where": [{"property": MEAN}]}, f"where names {MEAN} without a low or a high"),
    ({"where": [{"property": MEAN, "low": 9000}]}, "No measured cell fits. The ranges in where leave none."),
    ({"where": [{"property": "length", "low": 1}]}, "Unknown property of a cell 'length'."),
    ({"sort_by": "length"}, "Unknown property of a cell 'length'."), ({"values": ["length"]}, "Unknown property of a cell 'length'."),
    ({"wells": ["H12"]}, "Unknown well 'H12'."), ({"timepoints_h": [30]}, "Unknown timepoint 30"),
    ({"fovs": ["9"]}, "Unknown field '9'."),
    ({"channels": [{"channel": "cy5"}]}, "Unknown channel 'cy5'."), ({"channels": GFP + GFP}, "Name each channel once"),
    ({"channels": [*GFP, {"channel": "dapi"}]}, "Name each channel once, and show all of them corrected or all of them raw."),
    ({"channels": [{"channel": "gfp", "colors": "mud"}]}, "Unknown color of a blend 'mud'."),
    ({"channels": [{"channel": "gfp", "window_low": 5, "window_high": 5}]}, "The brightness window of gfp needs a low and a higher high."),
    ({"channels": [{"channel": "gfp", "window_low": 5}]}, "The brightness window of gfp needs a low and a higher high."),
    ({"channels": [{"channel": "gfp", "window_high": 5}]}, "The brightness window of gfp needs a low and a higher high."),
    ({"cells": [DIM, DIM]}, "Cell 3 of A01, field 1, 24 h is named twice."),
    ({"cells": [{**DIM, "cell": 77}]}, "1 of these cells is not in the table: cell 77 of A01, field 1, 24 h."),
    ({"cells": [{**DIM, "timepoint_h": 30}]}, "Unknown timepoint 30"),
])
def test_what_cannot_be_shown_is_refused_with_the_reason(ctx, asked, says):
    assert refused(ctx, **{"channels": GFP, **asked}).startswith(says)


def test_a_request_moves_nothing_of_the_app_and_the_next_one_starts_afresh(ctx):
    ctx.state.image_view.set_lut("gfp", 1.0, 2.0)
    ctx.state.image_view.set_tint("gfp", (255, 0, 0))
    ctx.state.selection.selected_wells = {"A01"}
    browser = ctx.runtime.cell_browser
    first = ask(ctx, channels=GFP, sort_by=MEAN, count=3)[1]
    ask(ctx, channels=[{"channel": "gfp", "window_low": 5, "window_high": 9, "colors": "Magenta"}], cells=[BORDER])
    assert ask(ctx, channels=GFP, sort_by=MEAN, count=3)[1] == first
    assert ctx.state.image_view.get_lut("gfp") == (1.0, 2.0) and ctx.state.selection.selected_wells == {"A01"}
    assert ctx.runtime.cell_browser is browser and not ctx.state.cell_sets.sets


def test_a_request_that_takes_too_long_is_refused_with_how_far_it_got(ctx, monkeypatch):
    monkeypatch.setattr(_image_page, "LONGEST_S", -1.0)
    assert refused(ctx, channels=GFP, sort_by=MEAN, count=3).startswith("Cutting out 3 cells takes too long for one request: 1 were cut in ")
    assert ask(ctx, channels=GFP, sort_by=MEAN, count=1)[1]["cells_not_shown"] == 23


def test_the_points_of_a_nanowell_run_are_sent_to_the_nanowells_picture(ctx, monkeypatch):
    monkeypatch.setitem(ctx.state.dataset.pipeline_info, "nanowell", {})
    assert refused(ctx) == ("A nanowell run keeps its cells as points, with no shape to cut out. "
                            "nanowell_image shows a nanowell with its cells.")
