"""What ``agent.image_movie`` writes, states and refuses (``review/features/agent/image_movie.py``).

A ``.tif`` movie holds the frames exactly, so the pixels are read back from the file. The dataset is
``tests/fixtures/field_image_dataset.py``'s.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from agent.protocol import ImageMovie, ListSettings, Refused, encode_result, read_params
from review.features.agent import _image_page, image_movie
from tests.fixtures.field_image_dataset import HOURS, WELLS, build_field_image_dataset, corrected_of, edit_archive, name_of
from tests.test_agent_field_image import opened
from tests.test_agent_image_grid import assert_same, tinted

GRID = {"wells": ["A01", "B02"], "channels": [{"channel": "gfp"}]}
PLAIN = {"scale_bar_show": False, "image_table_movie_time": False, "cell_gap": 0}


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_field_image_dataset(tmp_path_factory.mktemp("image-movie") / "plate")


@pytest.fixture
def ctx(qtbot, plate):
    return opened(qtbot, plate)


def ask(ctx, dest, settings=PLAIN, **grid) -> dict:
    asked = {**GRID, **grid, "destination": str(dest), "settings": settings}
    return json.loads(encode_result(1, ctx.features.query("agent.image_movie", ctx, read_params(ImageMovie, asked))))["result"]


def refused(ctx, dest, settings=PLAIN, **grid) -> str:
    with pytest.raises(Refused) as caught:
        ask(ctx, dest, settings, **grid)
    return str(caught.value)


def frames(path) -> np.ndarray:
    import tifffile

    return tifffile.imread(path)


def test_each_frame_is_its_timepoint_and_all_share_one_window(ctx, tmp_path):
    said = ask(ctx, tmp_path / "m.tif")
    images = {(w, h): corrected_of(w, "GFP", "1", h) for w in WELLS for h in HOURS}
    low, high = min(i.min() for i in images.values()), max(i.max() for i in images.values())
    assert (said["windows"]["GFP"]["low"], said["windows"]["GFP"]["high"]) == (low, high)
    film = frames(tmp_path / "m.tif")
    assert film.shape == (2, 96, 288, 3)
    for f, hours in enumerate(HOURS):
        for c, well in enumerate(WELLS):
            assert_same(film[f, :, 144 * c:144 * (c + 1)], tinted(images[well, hours], low, high))
    assert said["path"] == str(tmp_path / "m.tif") and said["bytes"] == (tmp_path / "m.tif").stat().st_size
    assert (said["frames"], said["timepoints_h"], said["frames_per_second"]) == (2, [24.0, 48.0], 4)
    assert said["columns"] == [{"well": "A01"}, {"well": "B02"}] and said["in_every_cell"] == {"field": "1", "channel": "GFP"}
    assert [p.name for p in tmp_path.iterdir()] == ["m.tif"], "nothing half-written is left"
    assert not ctx.state.image_table.channel_opts and ctx.state.image_table.output == "table"


def test_the_settings_of_a_movie_act_and_are_said(ctx, tmp_path):
    said = ask(ctx, tmp_path / "m.tif", {**PLAIN, "image_table_movie_fps": 9, "cell_gap": 10, "image_table_movie_time": True})
    assert said["frames_per_second"] == 9
    height, width = frames(tmp_path / "m.tif").shape[1:3]
    assert width == 298 and height > 96, "the gap, and the time above"
    in_force = {r["name"]: r["value"] for r in said["settings_in_force"]}
    assert (in_force["image_table_movie_fps"], in_force["cell_gap"]) == (9, 10)


def test_a_missing_image_is_a_gray_box_and_is_named_with_its_time(qtbot, tmp_path):
    root = build_field_image_dataset(tmp_path / "holed")
    gone = name_of("B02", "GFP", "1", 48.0)
    edit_archive(root / "out" / "B02_out.zip", {f"{gone}_tophat.tif": None})
    edit_archive(root / "in" / "B02.zip", {f"{gone}.tif": None})
    holed = opened(qtbot, root)
    [missing] = ask(holed, tmp_path / "m.tif")["cells_without_an_image"]["listed"]
    assert missing == {"row": 1, "column": 2, "well": "B02", "timepoint_h": 48.0, "field": "1", "channel": "GFP",
                       "why": "There is no image of GFP of B02, field 1, 48 h."}
    assert tuple(frames(tmp_path / "m.tif")[1, 5, 150]) == (48, 48, 48)


@pytest.mark.parametrize("ending", ["gif", "mp4", "avi", "tiff"])
def test_the_ending_says_the_kind(ctx, tmp_path, ending):
    from review.features.image_browser.image_table.movie_compute import find_ffmpeg

    if ending in ("mp4", "avi") and not find_ffmpeg():
        pytest.skip("no ffmpeg on this computer")
    ask(ctx, tmp_path / f"m.{ending}")
    head = (tmp_path / f"m.{ending}").read_bytes()[:12]
    assert {"gif": head[:4] == b"GIF8", "mp4": head[4:8] == b"ftyp", "avi": head[:4] == b"RIFF", "tiff": head[:2] in (b"II", b"MM")}[ending]


@pytest.mark.parametrize("name, settings, grid, words", [
    ("m.mov", PLAIN, {}, "The ending says which kind of movie it is."),
    ("no/m.gif", PLAIN, {}, "does not exist"),
    ("m.gif", PLAIN, {"timepoints_h": [24]}, "at least two timepoints"),
    ("m.gif", PLAIN, {"columns": ["timepoint"]}, "A movie plays over time"),
    ("m.gif", PLAIN, {"max_px": 900}, "image_table_movie_size"),
    ("m.gif", {"cell_pad": 3}, {}, "no margins, titles or names"),
    ("m.gif", {"image_table_movie_fmt": "mp4"}, {}, "the ending of destination says it."),
    ("m.gif", {"image_table_output": "table"}, {}, "it is a movie"),
    ("m.gif", {"dpi": 100}, {}, "dpi")])
def test_a_movie_that_cannot_be_is_refused_and_nothing_is_written(ctx, tmp_path, name, settings, grid, words):
    assert words in refused(ctx, tmp_path / name, settings, **grid)
    assert list(tmp_path.iterdir()) == []


def test_no_file_is_written_over_and_no_raw_image_has_company(ctx, tmp_path, plate, monkeypatch):
    (tmp_path / "m.gif").write_bytes(b"mine")
    assert "never written over" in refused(ctx, tmp_path / "m.gif")
    assert "holds raw images" in refused(ctx, plate / "in" / "m.gif") and not (plate / "in" / "m.gif").exists()
    draw = image_movie._render

    def and_someone_else(page, path, *args, **kwargs):
        (tmp_path / "late.gif").write_bytes(b"theirs")
        return draw(page, path, *args, **kwargs)
    monkeypatch.setattr(image_movie, "_render", and_someone_else)
    assert "appeared while it was being written" in refused(ctx, tmp_path / "late.gif")
    assert (tmp_path / "late.gif").read_bytes() == b"theirs" and (tmp_path / "m.gif").read_bytes() == b"mine"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["late.gif", "m.gif"]


def test_no_ffmpeg_and_no_time_are_refusals_that_leave_nothing(ctx, tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(image_movie, "_find_ffmpeg", lambda: None)
        assert "needs ffmpeg" in refused(ctx, tmp_path / "m.mp4")
    read = _image_page.read_images
    monkeypatch.setattr(image_movie.ip, "read_images",
                        lambda page, grids, look: (read(page, grids, look=look), setattr(page, "_began", -1e9))[0])
    assert "Drawing a movie of 2 frames takes too long for one request: 1 were drawn" in refused(ctx, tmp_path / "m.gif")
    assert list(tmp_path.iterdir()) == []


def test_the_settings_of_a_movie_are_the_pages_own(ctx):
    from review.features.image_browser.image_table import _output_controls, controls

    listed = json.dumps(ctx.features.query("agent.list_settings", ctx, read_params(ListSettings, {"kind": "Image Table movie"})))
    have = {s.id for s in (*controls.SPECS, *_output_controls.output_specs(True)) if s.valued}
    assert {i for i in have if f'"{i}"' in listed} == have - set(_image_page.WITHHELD) - set(_image_page.MOVIE_WITHHELD)
