"""``edit_image``, ``save_image`` and ``list_files`` on image files, with no dataset and no app, and the size of the pictures sent.

The nanowell montage's half is in ``test_agent_anchors.py`` and a dataset field's in ``test_agent_field_image.py``.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile

import numpy as np
import pytest
import tifffile
from PIL import Image

import allwell_agent
from agent import protocol
from agent.picture_size import MOST_CHARS, fit_pictures

#: Uneven sides and a value that differs at every pixel, so that a crop turned or shifted by one is another crop.
VALUES = (np.arange(60 * 90, dtype=np.uint16).reshape(60, 90) * 3 + 100)


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "raw" / "cells.tif"
    path.parent.mkdir()
    tifffile.imwrite(path, np.stack([VALUES, VALUES[::-1]]))
    return path


def ask(method, **params) -> dict:
    """Through the worker's own request line, with a builder that fails: none of this may need the app."""
    worker = allwell_agent.Worker(lambda: pytest.fail("the app was built"))
    return json.loads(allwell_agent.answer(worker, allwell_agent.available_methods(), protocol.encode_request(1, method, params)))


def done(**params) -> dict:
    reply = ask("edit_image", **params)
    assert reply["ok"], reply
    return reply["result"]


def kept(**params) -> dict:
    reply = ask("save_image", **params)
    assert reply["ok"], reply
    return reply["result"]


def refused(method="edit_image", **params) -> str:
    reply = ask(method, **params)
    assert reply["error"]["kind"] == protocol.REFUSED, reply
    return reply["error"]["message"]


def pixels(answer) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(answer["png"]))).convert("RGB")).astype(int)


def test_a_region_is_shown_in_its_place_and_brightness_and_the_file_stays(image):
    before = hashlib.sha256(image.read_bytes()).hexdigest()
    low, high = float(VALUES[10, 20]), float(VALUES[29, 59])
    got = done(panels=[{"file": str(image), "region": [20, 10, 60, 30], "window_low": low, "window_high": high}], max_px=400)
    (panel,) = got["drawn"]["panels"]
    assert (panel["shows_px"], panel["picture_px_per_image_px"]) == ({"left": 20, "top": 10, "right": 60, "bottom": 30}, 10.0)
    assert panel["image_size_px"] == [90, 60] and panel["pages"] == 2 and pixels(got).shape == (200, 400, 3)
    want = 255 * (VALUES[10:30, 20:60] - low) / (high - low)
    np.testing.assert_allclose(pixels(got)[5::10, 5::10, 0][1:-1, 1:-1], want[1:-1, 1:-1], atol=3)
    assert hashlib.sha256(image.read_bytes()).hexdigest() == before


def test_the_second_page_gamma_inversion_and_color_change_what_is_drawn(image):
    plain = {"file": str(image), "window_low": 0.0, "window_high": 20000.0}
    first = pixels(done(panels=[plain], max_px=900))[5::10, 5::10, 0]
    assert abs(pixels(done(panels=[{**plain, "page": 2}], max_px=900))[5::10, 5::10, 0] - first[::-1]).max() <= 2
    assert abs(pixels(done(panels=[{**plain, "invert": True}], max_px=900))[5::10, 5::10, 0] - (255 - first)).max() <= 2
    dim = pixels(done(panels=[{**plain, "gamma": 2.0}], max_px=900))[5::10, 5::10, 0]
    assert abs(dim - 255 * (first / 255) ** 2).max() <= 3
    red = pixels(done(panels=[{**plain, "color": "red"}], max_px=900))
    assert red[..., 0].max() > 150 and red[..., 1:].max() == 0


def test_marks_stand_on_the_pixels_they_name(image):
    black = {"file": str(image), "window_low": 60000.0, "window_high": 60001.0}
    got = done(panels=[{**black, "region": [20, 10, 60, 30], "marks": [
        {"kind": "circle", "x": 40, "y": 20, "radius": 5, "color": "#00ff00"},
        {"kind": "box", "x": 22, "y": 12, "x2": 30, "y2": 18, "color": "#ff0000"},
        {"kind": "cross", "x": 5, "y": 5, "color": "#0000ff"}]}], max_px=400)
    seen = pixels(got)
    ys, xs = np.nonzero(seen[..., 1] > 200)
    # Pixel 40, 20 of the image has its middle at (40 - 20 + 0.5) * 10 of the picture, and the ring is 5 image pixels round it.
    assert (abs((xs.min() + xs.max()) / 2 - 205), abs((ys.min() + ys.max()) / 2 - 105)) < (1.5, 1.5)
    assert abs((xs.max() - xs.min()) / 2 - 50) < 2
    ys, xs = np.nonzero(seen[..., 0] > 200)
    assert [xs.min(), ys.min(), xs.max(), ys.max()] == pytest.approx([25, 25, 105, 85], abs=2)
    assert [m["in_the_picture"] for m in got["drawn"]["panels"][0]["marks"]] == [True, True, False]


def test_words_are_written_and_an_arrow_points_at_its_end(image):
    black = {"file": str(image), "window_low": 60000.0, "window_high": 60001.0}
    lit = pixels(done(panels=[{**black, "marks": [{"kind": "text", "x": 45, "y": 30, "label": "here", "color": "white"}]}], max_px=900))
    ys, xs = np.nonzero(lit[..., 0] > 200)
    assert abs((xs.min() + xs.max()) / 2 - 455) < 6 and abs((ys.min() + ys.max()) / 2 - 305) < 6
    lit = pixels(done(panels=[{**black, "marks": [{"kind": "arrow", "x": 10, "y": 30, "x2": 70, "y2": 30, "color": "white"}]}], max_px=900))
    ys, xs = np.nonzero(lit[..., 0] > 200)
    assert xs.max() == pytest.approx(705, abs=2) and np.ptp(ys[xs > 690]) > np.ptp(ys[(xs > 300) & (xs < 400)])


def test_panels_stand_beside_each_other_under_their_titles(image):
    one = {"file": str(image)}
    beside = done(panels=[{**one, "title": "Before"}, one], max_px=800)["drawn"]["size_px"]
    stacked = done(panels=[one, one], columns=1, max_px=800)["drawn"]["size_px"]
    assert beside[0] == 2 * 400 + 10 and beside[1] > 267 and stacked == [400, 2 * 267 + 10]


def test_a_png_is_saved_at_the_image_s_own_size_and_a_tif_with_its_values(image, tmp_path):
    out = tmp_path / "figures"
    out.mkdir()
    big = tmp_path / "raw" / "big.tif"
    tifffile.imwrite(big, np.zeros((1500, 2500), np.uint8))
    got = kept(panels=[{"file": str(big), "marks": [{"x": 1250, "y": 750, "radius": 100, "color": "red"}]}], destination=str(out / "a.png"))
    assert got["size_px"] == [2500, 1500] and Image.open(out / "a.png").size == (2500, 1500)
    ys, xs = np.nonzero(np.asarray(Image.open(out / "a.png"))[..., 0] > 200)
    assert ((xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2) == pytest.approx((1250.5, 750.5), abs=1.5)
    kept(panels=[{"file": str(image), "region": [20, 10, 60, 30]}], destination=str(out / "b.tif"))
    values = tifffile.imread(out / "b.tif")
    assert values.dtype == np.uint16 and (values == VALUES[10:30, 20:60]).all()


def test_nothing_is_written_over_or_among_raw_images(image, tmp_path):
    panel = {"file": str(image)}
    (tmp_path / "there.png").write_bytes(b"theirs")
    assert "nothing is written over" in refused("save_image", panels=[panel], destination=str(tmp_path / "there.png"))
    assert (tmp_path / "there.png").read_bytes() == b"theirs"
    assert "holds raw images" in refused("save_image", panels=[panel], destination=str(image.parent / "new.png"))
    assert "keeps one panel's own values" in refused("save_image", panels=[{**panel, "title": "x"}], destination=str(tmp_path / "new.tif"))
    assert "is not a color" in refused("save_image", panels=[{**panel, "marks": [{"x": 1, "y": 1, "color": "blurple"}]}],
                                       destination=str(tmp_path / "bad.png"))
    assert sorted(p.name for p in image.parent.iterdir()) == ["cells.tif"] and not (tmp_path / "bad.png").exists()


@pytest.mark.parametrize("panel, says", [
    ({"region": [500, 500, 600, 600]}, "holds none of the image"), ({"page": 3}, "has 2 page(s)"),
    ({"marks": [{"x": 1}]}, "needs x and y, or at"), ({"marks": [{"at": "n4"}]}, "only a stitched image"),
    ({"unit": "um", "region": [0, 0, 5, 5]}, "size of a pixel"), ({"window_low": 5.0, "window_high": 5.0}, "must rise"),
    ({"marks": [{"x": 1, "y": 1, "color": "blurple"}]}, "is not a color"), ({"well": "A01"}, "not both"),
    ({"marks": [{"kind": "arrow", "x": 1, "y": 1}]}, "needs x2 and y2")])
def test_what_cannot_be_done_is_refused_in_words(image, panel, says):
    assert says in refused(panels=[{"file": str(image), **panel}])


def test_a_dataset_s_image_needs_the_dataset():
    assert refused(panels=[{"well": "A01", "timepoint_h": 0.0, "montage": True}]) == allwell_agent.NO_DATASET


def test_folders_archives_and_images_are_listed_and_a_member_is_opened(image, tmp_path):
    with zipfile.ZipFile(tmp_path / "A01.zip", "w") as held:
        held.write(image, "f1/cells.tif")
        held.writestr("f1/.DS_Store", b"x")
        held.mkdir("f1/empty") if hasattr(held, "mkdir") else None
    told = ask("list_files", path=str(tmp_path))["result"]
    assert [(f["name"], f["is"]) for f in told["files"]] == [("raw", "folder"), ("A01.zip", "archive")]
    inside = ask("list_files", path=str(tmp_path / "A01.zip"), pattern="*.TIF")["result"]["files"]
    assert [(f["name"], f["is"]) for f in inside] == [("f1/cells.tif", "image")]
    about = ask("list_files", path=str(image))["result"]["image"]
    assert (about["size_px"], about["pages"], about["type"]) == ([90, 60], 2, "uint16") and about["page_1"]["lowest"] == VALUES.min()
    assert (pixels(done(panels=[{"file": str(tmp_path / "A01.zip"), "member": "f1/cells.tif"}]))
            == pixels(done(panels=[{"file": str(image)}]))).all()
    assert "holds no 'x.tif'" in refused(panels=[{"file": str(tmp_path / "A01.zip"), "member": "x.tif"}])


def test_a_long_folder_says_how_many_it_left_out(tmp_path):
    for k in range(305):
        (tmp_path / f"{k:03}.txt").write_text("")
    told = ask("list_files", path=str(tmp_path))["result"]
    assert (len(told["files"]), told["not_listed"]) == (300, 5)


# ── what a client takes ──────────────────────────────────────────────────────
def test_a_grainy_image_is_sent_small_enough_and_recognizable(tmp_path):
    """Claude Desktop is reported to refuse 1 MB, and noise is what a PNG cannot make small."""
    grain = np.random.default_rng(1).normal(0, 12, (1400, 1400)) + np.linspace(40, 200, 1400)
    path = tmp_path / "grain.tif"
    tifffile.imwrite(path, np.clip(grain, 0, 255).astype(np.uint8))
    got = done(panels=[{"file": str(path)}], max_px=1400)
    sent = Image.open(io.BytesIO(base64.b64decode(got["png"])))
    assert len(got["png"]) <= MOST_CHARS and sent.format == "JPEG" and got["picture_sent"]["as"].startswith("JPEG")
    seen = np.asarray(sent.convert("L")).astype(float).mean(axis=0)
    assert np.corrcoef(seen, np.linspace(40, 200, len(seen)))[0, 1] > 0.99


def test_only_what_is_too_much_is_recoded_and_transparency_becomes_white():
    def png(size):
        out = io.BytesIO()
        Image.fromarray(np.random.default_rng(0).integers(0, 255, (size, size, 4), np.uint8) * np.array([1, 1, 1, 0], np.uint8)).save(out, "PNG")
        return base64.b64encode(out.getvalue()).decode()

    small = {"png": png(20), "drawn": {}}
    assert fit_pictures(small) is small
    two = fit_pictures({"png": png(600), "more_png": [png(20)], "drawn": {}}, most=100_000)
    assert len(two["png"]) + len(two["more_png"][0]) <= 100_000 and two["more_png"] == [png(20)]
    assert np.asarray(Image.open(io.BytesIO(base64.b64decode(two["png"])))).min() > 250
