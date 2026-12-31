"""What ``agent.list_tracks`` and ``agent.track_images`` answer (``review/features/tracking/_agent_table.py``, ``_agent_film.py``)."""

from __future__ import annotations

import base64
import io

import pytest

pytest.importorskip("tifffile")
pytest.importorskip("PySide6")

from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402
from tests.test_tracking_agent_draw import _the_figures_rc_the_app_pins, answer, opened, refused  # noqa: E402, F401

A01 = [{"name": "a", "wells": ["A01"]}]


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_tracked_dataset(tmp_path_factory.mktemp("tracks") / "ds", wells=("A01", "B01"), fovs=("001",), gap_fov=None,
                                 pixel_size_um=0.5, with_images=True)


@pytest.fixture
def ctx(qtbot, plate):
    ctx = opened(qtbot, plate.out_dir)
    ctx.state.dataset.in_dir = plate.in_dir
    return ctx


def table(ctx, **asked) -> dict:
    return answer(ctx, "list_tracks", **{"groups": A01, **asked})["table"]


def column(got: dict, name: str) -> list[str]:
    return [row[got["columns"].index(name)] for row in got["rows"]]


# ── the table ────────────────────────────────────────────────────────────────
def test_the_table_is_the_pages_with_empty_for_what_was_not_computed(ctx):
    from review.features.tracking import controller
    from review.features.tracking._table_page import plan_table

    got = table(ctx)
    assert got["columns"][:3] == ["Well", "Field", "Track"] and (got["rows_in_all"], got["tracks_before_the_filters"]) == (9, 9)
    speed = dict(zip(column(got, "Track"), column(got, "Speed (µm/h)")))
    assert (speed["1"], speed["3"], speed["5"]) == ("2.00", "7.00", ""), "one frame has no speed, which is not 0"
    assert column(got, "Fate")[1] == "divided" and column(got, "Cell cycle (h)")[5] == "2.0"
    st = ctx.state.feature_slice("tracking")
    ctx.state.selection.selected_wells = {"A01"}
    st.data = controller.collect.collect_wells(ctx, ["A01"], None)
    assert plan_table(ctx, st).rows == got["rows"]


def test_the_table_is_filtered_sorted_and_read_in_parts(ctx):
    born = table(ctx, settings={"table_start": "born"})
    assert column(born, "Track") == ["6", "7", "8", "9"] and (born["rows_in_all"], born["tracks_before_the_filters"]) == (4, 9)
    fast = table(ctx, sort_by="Speed (µm/h)", descending=True)
    assert column(fast, "Track")[:2] == ["3", "1"] and column(fast, "Track")[-1] == "5", "the one without a speed is last"
    slow = table(ctx, sort_by="Speed (µm/h)")
    assert column(slow, "Track")[-3:] == ["1", "3", "5"]
    # As numbers: 7 px a frame for 5 steps is 17.5 µm, more than 11.0 µm and less in text than 9.
    path = column(table(ctx, sort_by="Frames"), "Frames")
    assert path == sorted(path, key=int) and path != sorted(path)
    first = table(ctx, rows=4)
    assert (column(first, "Track"), first["next_first_row"]) == (["1", "2", "3", "4"], 5)
    last = table(ctx, rows=4, first_row=9)
    assert column(last, "Track") == ["9"] and "next_first_row" not in last
    assert column(table(ctx, sort_by="Fate"), "Fate") == sorted(column(got := table(ctx), "Fate")) and got


def test_what_the_table_cannot_do_is_refused(ctx):
    assert refused(ctx, "list_tracks", groups=A01, first_row=10) == "first_row is 10, and the table has 9 rows."
    assert refused(ctx, "list_tracks", groups=A01, first_row=0) == "first_row must be 1 or more, not 0."
    for rows in (0, 201):
        assert refused(ctx, "list_tracks", groups=A01, rows=rows) == f"rows must be from 1 to 200, not {rows}."
    assert "column in sort_by" in refused(ctx, "list_tracks", groups=A01, sort_by="Speed")
    assert "measures none" in refused(ctx, "list_tracks", groups=A01, channel="gfp")
    one = {"well": "A01", "track_id": 1}
    for given in ({"settings": {"table_fate": "lost"}}, {"sort_by": "Fate"}):
        assert "Leave them out for one track" in refused(ctx, "list_tracks", track=one, **given)
    assert refused(ctx, "list_tracks", groups=A01, descending=True) == "descending needs sort_by: the column to order the table by."
    assert refused(ctx, "list_tracks", track=one, first_row=13) == "first_row is 13, and the track has 12 rows."
    assert "it is a setting of the Divisions view" in refused(ctx, "list_tracks", groups=A01, settings={"min_cycle_steps": 1})


def test_a_filter_that_keeps_no_track_gives_an_empty_table_and_says_of_how_many(ctx):
    got = answer(ctx, "list_tracks", groups=A01, settings={"table_search": "zz"})
    assert (got["table"]["rows"], got["table"]["tracks_before_the_filters"]) == ([], 9)
    assert got["page_says"] == ["0 of 9 tracks shown · 1 is one frame long"]


# ── one track ────────────────────────────────────────────────────────────────
def test_one_track_is_given_timepoint_by_timepoint(ctx):
    got = answer(ctx, "list_tracks", track={"well": "A01", "track_id": 2}, channel="gfp", metric="mean_intensity")
    track = got["track"]
    assert (track["parent_track_id"], track["daughter_track_ids"], track["lineage"]) == (None, [6, 7], 2)
    assert (track["channel"], track["metric"]) == ("GFP", "Mean Intensity")
    assert [(t["hours"], t["cell"], t["value"], t["counts"], t["moved_in_x_and_y"]) for t in track["timepoints"]] == [
        (0.0, 2, 102.0, True, None), (0.5, 2, 112.0, True, 0.0), (1.0, 2, 122.0, True, 0.0), (1.5, 2, 132.0, True, 0.0)]
    assert "divided" in track["in_words"].lower() and "4 frames (2" in track["in_words"]
    fast = answer(ctx, "list_tracks", track={"well": "A01", "track_id": 3})["track"]
    assert [t["moved_in_x_and_y"] for t in fast["timepoints"]] == [None] + [3.5] * 5, "7 px at 0.5 µm"
    assert (fast["timepoints"][1]["row_px"], fast["timepoints"][1]["column_px"]) == (33.0, 40.0)
    part = answer(ctx, "list_tracks", track={"well": "A01", "track_id": 3}, first_row=2, rows=2)["track"]
    assert part["timepoints"] == fast["timepoints"][1:3], "a part of the track is measured as in the whole"
    assert (part["rows_in_all"], part["next_first_row"], "next_first_row" in fast) == (6, 4, False)
    assert got["units"]["pixel_size_um"] == 0.5 and got["wells_not_drawn"] == []


@pytest.fixture
def holed(monkeypatch):
    """Track 2 of A01 with no cell at its second timepoint, and one that does not count at its third."""
    from dataclasses import replace

    from review.features.tracking import collect

    real = collect.collect_wells

    def collected(*args):
        out = real(*args)
        cells = out["A01"].cells
        gone = (cells["track_id"] == 2) & (cells["index"] == 1)
        cells = cells[~gone].copy()
        cells.loc[(cells["track_id"] == 2) & (cells["index"] == 2), "included"] = False
        return {**out, "A01": replace(out["A01"], cells=cells)}

    monkeypatch.setattr(collect, "collect_wells", collected)


def test_a_cell_that_does_not_count_and_a_timepoint_without_a_cell_are_said(ctx, holed):
    points = answer(ctx, "list_tracks", track={"well": "A01", "track_id": 2})["track"]["timepoints"]
    assert points[1] == {"timepoint": "00h30m", "hours": 0.5, "cell": None, "why": "the track has no cell here"}
    assert [p.get("counts") for p in points] == [True, None, False, True]


# ── its images ───────────────────────────────────────────────────────────────
def pictures(ctx, **asked) -> tuple:
    from PIL import Image

    got = answer(ctx, "track_images", **{"track": {"well": "A01", "track_id": 3}, **asked})
    return Image.open(io.BytesIO(base64.b64decode(got["png"]))).convert("RGB"), got["drawn"]


def test_a_track_is_shown_frame_by_frame_with_the_cell_in_the_middle(ctx):
    picture, drawn = pictures(ctx, channel="gfp", window_low=100, window_high=2100)
    assert picture.size == (3 * 246 + 6, 2 * 246 + 6)
    # The cell of frame i reads 1000 + 100 * i, on a background of 100.
    for i in range(6):
        x, y = 6 + (i % 3) * 246, 6 + (i // 3) * 246
        assert picture.getpixel((x + 120, y + 120))[0] == pytest.approx((900 + 100 * i) / 2000 * 255, abs=2)
        assert picture.getpixel((x + 60, y + 200)) == (0, 0, 0)
    assert [f["timepoint"] for f in drawn["frames"]] == ["00h00m", "00h30m", "01h00m", "01h30m", "02h00m", "02h30m"]
    assert [f["cell"] for f in drawn["frames"]] == [7] * 6 and all(f["outlined"] for f in drawn["frames"])
    assert (drawn["frames_in_the_track"], "frames_not_shown" in drawn, drawn["channel"], drawn["stage"]) == (6, False, "gfp", "raw")
    assert drawn["brightness"]["in_words"] == "Brightness: the range you set (100 to 2,100) for the whole track."


def test_the_images_are_read_in_the_channel_asked_for_and_not_the_one_the_list_opens_on(ctx, monkeypatch):
    from review.features.tracking import _film_load

    asked: list[str] = []
    real = _film_load.load_frames
    monkeypatch.setattr(_film_load, "load_frames", lambda c, cache, well, frames, channel, *a, **k: (
        asked.append(channel), real(c, cache, well, frames, channel, *a, **k))[1])
    _picture, drawn = pictures(ctx, channel="dapi", window_low=100, window_high=2100)
    assert set(asked) == {"dapi"} and drawn["channel"] == "dapi"


def test_the_brightness_is_the_viewers_over_the_whole_track_whatever_frames_are_shown(ctx):
    _picture, every = pictures(ctx, channel="gfp")
    _picture, one = pictures(ctx, channel="gfp", timepoints_h=[2.5])
    assert one["brightness"] == every["brightness"] and one["brightness"]["high"] > 1400
    assert (len(one["frames"]), one["frames"][0]["timepoint"], one["frames_not_shown"]) == (1, "02h30m", 5)


def test_the_picture_is_the_pages_own_viewers(qtbot, plate, monkeypatch):
    """Ruling R17: the frame under the page's scrubber, and the agent's, painted from the same picture."""
    from review.features.tracking import _agent_film, controller
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", plate.out_dir)
    ctx.state.dataset.in_dir = plate.in_dir
    st = ctx.state.feature_slice("tracking")
    st.channel = "GFP"
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and set(st.data or ()) == {"A01"}, timeout=10000)
    controller.set_focus(ctx, "A01", 2, timepoint="01h30m")
    viewer = ctx.widgets.get("_tr_viewer")
    qtbot.waitUntil(lambda: viewer.loaded_count() == 4, timeout=10000)
    viewer._frame.setFixedSize(300, 300)
    viewer._show_frame()
    films = []
    real = _agent_film._Film.panel
    monkeypatch.setattr(_agent_film._Film, "panel", lambda self, *a: (real(self, *a), films.append(
        (self._frame._image.copy(), self._frame._caption, self._frame._bar)))[0])
    _picture, drawn = pictures(ctx, track={"well": "A01", "track_id": 2}, timepoints_h=[1.5], panel_px=300)
    image, caption, bar = films[0]
    assert image == viewer._frame._image and (caption, bar) == (viewer._frame._caption, viewer._frame._bar)
    assert drawn["in_words"] == viewer._facts.text() and drawn["channel"] == viewer._channel_name()
    assert drawn["brightness"]["in_words"] == viewer._brightness.sentence()
    assert st.focus == ("A01", 2) and viewer.focused_track() == ("A01", 2)


def test_what_the_viewer_cannot_show_is_refused(ctx, plate):
    track = {"well": "A01", "track_id": 3}
    no = lambda **asked: refused(ctx, "track_images", **{"track": track, **asked})  # noqa: E731
    assert "Unknown channel 'cy5'" in no(channel="cy5")
    assert "timepoint of this track, in hours," in no(timepoints_h=[5.5])
    assert no(timepoints_h=[0.0] * 25) == "At most 24 timepoints fit in one picture, not 25."
    assert no(window_low=5) == "Give both window_low and window_high, or neither."
    assert no(window_low=5, window_high=5) == "window_low must be below window_high, not 5 and 5."
    assert no(plane=1).startswith("This dataset's run measured one image per field") and no(projection="max") == no(plane=1)
    assert no(plane=1, projection="max") == "Ask for one plane or for a projection of the planes, not both."
    for px in (239, 481):
        assert no(panel_px=px) == f"panel_px must be from 240 to 480, not {px}."
    assert no(track={"well": "A01", "track_id": 99}).startswith("A01 has no track 99.")
    ctx.state.dataset.in_dir = None
    assert no() == ("The images for A01 were not found: this dataset was opened without its images. draw_tracks and list_tracks "
                    "need no images.")


def test_reading_that_takes_too_long_is_refused_with_what_to_ask_instead(ctx, monkeypatch):
    from review.features.tracking import _agent_film

    monkeypatch.setattr(_agent_film, "READ_SECONDS", -1.0)
    assert "Give window_low and window_high with a few timepoints_h." in refused(ctx, "track_images", track={"well": "A01", "track_id": 3})


def test_only_the_frames_shown_are_read_when_the_range_is_given(ctx, monkeypatch):
    from review.features.tracking import _film_load

    read, real = [], _film_load.load_frames
    monkeypatch.setattr(_film_load, "load_frames", lambda *a: (read.extend(f.timepoint for f in a[3]), real(*a))[1])
    pictures(ctx, timepoints_h=[1.0, 0.0], window_low=0, window_high=9)
    assert sorted(read) == ["00h00m", "01h00m"]


def test_a_timepoint_without_a_cell_has_no_picture_and_says_so(ctx, holed):
    _picture, drawn = pictures(ctx, track={"well": "A01", "track_id": 2})
    assert drawn["frames"][1] == {"timepoint": "00h30m", "time": "0.5 h", "cell": None, "why_empty": "the track has no cell here"}
    assert [f["cell"] for f in drawn["frames"]] == [2, None, 2, 2]


def test_a_timepoint_whose_image_cannot_be_read_is_named_and_none_readable_is_refused(ctx, monkeypatch):
    from dataclasses import replace

    from review.features.tracking import _film_load

    real, broken = _film_load.load_frames, {"01h00m"}
    monkeypatch.setattr(_film_load, "load_frames", lambda *a: [
        replace(v, crop=None, mask_crop=None, problem=f"No image at {v.frame.timepoint}.") if v.frame.timepoint in broken else v
        for v in real(*a)])
    _picture, drawn = pictures(ctx)
    assert [f.get("problem") for f in drawn["frames"]] == [None, None, "No image at 01h00m.", None, None, None]
    assert [f["outlined"] for f in drawn["frames"]] == [True, True, False, True, True, True]
    for window in ({}, {"window_low": 0, "window_high": 9}):
        assert refused(ctx, "track_images", track={"well": "A01", "track_id": 3}, timepoints_h=[1.0], **window) == (
            "No image of this track could be shown. No image at 01h00m.")


def test_the_corrected_images_are_read_when_asked_for(ctx, monkeypatch):
    from review.features.tracking import _film_load

    read, real = set(), _film_load.load_frames
    monkeypatch.setattr(_film_load, "load_frames", lambda *a: (read.add((a[4], a[5])), real(*a))[1])
    _picture, drawn = pictures(ctx, channel="gfp", stage="corrected")
    assert read == {("gfp", "Corrected")} and (drawn["stage"], drawn["channel"]) == ("corrected", "gfp")


def test_images_leave_the_app_as_it_was(ctx, plate, qtbot):
    import hashlib

    from PySide6.QtWidgets import QApplication

    files = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in plate.in_dir.rglob("*") if p.is_file()}
    st = ctx.state.feature_slice("tracking")
    qtbot.wait(50)
    windows = len(QApplication.topLevelWidgets())
    heard, view = len(ctx.state.image_view._z_view_listeners), ctx.state.image_view.z_view
    before = repr(st.to_config())
    pictures(ctx, channel="gfp")
    assert repr(st.to_config()) == before and st.data is None and st.focus is None
    assert (len(ctx.state.image_view._z_view_listeners), ctx.state.image_view.z_view) == (heard, view)
    qtbot.wait(50)
    assert len(QApplication.topLevelWidgets()) == windows
    assert {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in plate.in_dir.rglob("*") if p.is_file()} == files


def test_a_plane_or_projection_of_a_whole_volume_is_chosen_for_this_request_alone(qtbot, tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, with_images=True, depth=5,
                               z_step_um=1.0, pixel_size_um=0.5)
    ctx = opened(qtbot, ds.out_dir)
    ctx.state.dataset.in_dir = ds.in_dir
    window = {"window_low": 0, "window_high": 2000, "timepoints_h": [0.0], "channel": "gfp"}
    view = ctx.state.image_view.z_view
    seen = {}
    for name, asked in {"opened": {}, "plane 4": {"plane": 4}, "max": {"projection": "max"}}.items():
        picture, drawn = pictures(ctx, **window, **asked)
        seen[name] = (picture.getpixel((126, 126))[0], drawn["image_of_the_stack"])
    # A plane reads 1000 + 10 * its position in the cell: the middle one is 3 of 5, and the projection's highest is the fifth's.
    assert [round(v / 255 * 2000, -1) for v, _said in seen.values()] == pytest.approx([1020, 1030, 1040], abs=10)
    assert "Plane 3 of 5" in seen["opened"][1] and "Plane 4 of 5" in seen["plane 4"][1] and "max" in seen["max"][1].lower()
    assert "plane" in refused(ctx, "track_images", track={"well": "A01", "track_id": 3}, plane=6)
    assert ctx.state.image_view.z_view == view


def test_the_pictures_follow_the_figure_when_the_page_says_so_and_no_channel_is_asked_for(ctx, monkeypatch):
    from review.features.tracking import _film_load

    ctx.state.channel.fluor_channels = ["gfp", "dapi"]
    st = ctx.state.feature_slice("tracking")
    st.channel, st.viewer_match_channel = "DAPI", True
    asked: list[str] = []
    real = _film_load.load_frames
    monkeypatch.setattr(_film_load, "load_frames", lambda c, cache, well, frames, channel, *a, **k: (
        asked.append(channel), real(c, cache, well, frames, channel, *a, **k))[1])
    _picture, drawn = pictures(ctx, window_low=100, window_high=2100)
    assert set(asked) == {"dapi"} and drawn["channel"] == "dapi"
    del asked[:]
    _picture, drawn = pictures(ctx, channel="gfp", window_low=100, window_high=2100)
    assert set(asked) == {"gfp"} and drawn["channel"] == "gfp" and st.viewer_match_channel is True
