"""What ``agent.smfish_image`` shows, counts and refuses (``review/features/smfish/_agent_image.py``).

The plate is ``tests/fixtures/smfish_dataset.py``'s: every frame of every channel holds another number of spots, at known places.
The figure is held against the one the page's own builder draws. The real worker is ``tests/test_agent_smfish_app.py``.
"""

from __future__ import annotations

from pathlib import Path

import base64
import io
import json

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("PySide6")

from agent.protocol import METHODS, Refused, encode_result, read_params  # noqa: E402
from tests._minimal_shell import build_page, load_dataset, minimal_shell  # noqa: E402
from tests.fixtures import smfish_dataset as plate  # noqa: E402
from tests.fixtures.smfish_dataset import build_smfish_dataset, extra_of  # noqa: E402

FRAME = {"well": "B02", "fov": "2", "timepoint_h": 48, "channel": "cy5"}
EXTRA = extra_of("B02", "2", 48)


def opened(qtbot, root):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, root / "out")
    ctx.state.dataset.in_dir = root / "in"
    for well, table in list(ctx.state.dataset.well_paths.items()):
        ctx.state.repo.open_well(well, table, load_rows=True)       # as the app's loader does: it leaves the well's summary
    from review.persistence import smfish

    smfish.load_from_pipeline_info(ctx)
    return ctx


@pytest.fixture
def ctx(qtbot, tmp_path):
    return opened(qtbot, build_smfish_dataset(tmp_path / "plate"))


def ask(ctx, **asked) -> tuple[np.ndarray, dict]:
    got = json.loads(encode_result(1, ctx.features.query(
        "agent.smfish_image", ctx, read_params(METHODS["smfish_image"], asked))))["result"]
    assert set(got) == {"png", "drawn"}
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(got["png"]))).convert("RGB")), got["drawn"]


def refused(ctx, **asked) -> str:
    with pytest.raises(Refused) as caught:
        ask(ctx, **{"well": "A01", **asked})
    return str(caught.value)


def each(drawn, name="spots") -> dict:
    return {row["cell"]: row[name] for row in drawn["spots"]["each_cell"]}


# ── what is counted ──────────────────────────────────────────────────────────
@pytest.mark.parametrize(("threshold", "first"), [(5, 3), (20, 2), (29.5, 2)])
def test_the_spots_of_the_frame_asked_for_are_counted_in_each_cell(ctx, threshold, first):
    _png, drawn = ask(ctx, **FRAME, threshold=threshold)
    assert {k: drawn[k] for k in ("well", "fov", "timepoint_h", "channel")} == FRAME
    assert drawn["spots"]["on_the_image_shown"] == first + EXTRA and drawn["title"] == f"Spots above threshold: {first + EXTRA}"
    assert each(drawn) == {1: first, 2: EXTRA, 3: 0} and drawn["spots"]["cells"] == 3
    assert drawn["spots"]["per_cell"] == {"spots": {"total": first + EXTRA, "cells_with_none": 1, "median": first, "highest": EXTRA}}
    assert drawn["threshold"] == {"value": threshold, "from": "the request", "saved": None}
    assert "number of its pixels above" in drawn["spots"]["note"] and "Gates" in drawn["spots"]["note"]


def test_with_nothing_but_a_well_it_is_the_page_as_it_opens(qtbot, tmp_path):
    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", smfish=("cy5",), thresholds={"cy5": 20.0}))
    _png, drawn = ask(ctx, well="B02")
    assert (drawn["well"], drawn["channel"], drawn["fov"], drawn["timepoint_h"]) == ("B02", "cy5", "1", 24)
    assert drawn["threshold"]["value"] == 20
    assert drawn["threshold"]["from"] == "saved with the dataset: its tables hold no spot counts of this channel"
    assert drawn["spots"]["on_the_image_shown"] == 2 + extra_of("B02", "1", 24)


def test_a_saved_threshold_says_it_counted_when_any_table_has_the_channel_s_counts(qtbot, tmp_path):
    """The well asked for has no count column, as after it was run again; another well's table still has one."""
    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", smfish=("cy5",), thresholds={"cy5": 20.0}))
    table = Path(ctx.state.dataset.well_paths["B02"])
    rows = table.read_text().splitlines()
    table.write_text("\n".join([rows[0] + ",Cy5_smfish_count", *(row + "," for row in rows[1:])]) + "\n")
    _png, drawn = ask(ctx, well="A01")
    assert drawn["threshold"]["from"] == "saved with the dataset: Apply global threshold last counted with it"


def test_a_table_that_cannot_be_read_leaves_nothing_claimed_about_the_tables(qtbot, tmp_path):
    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", smfish=("cy5",), thresholds={"cy5": 20.0}))
    Path(ctx.state.dataset.well_paths["B02"]).write_bytes(b"\xff\xfe not text")
    _png, drawn = ask(ctx, well="A01")
    assert drawn["threshold"]["from"] == "saved with the dataset: Apply global threshold last counted with it"


def test_each_smfish_channel_is_counted_on_its_own_images(qtbot, tmp_path):
    """Both channels have a filtered image of every frame, with other spots, and cy5's is the first in the archive."""
    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", stacks=True, thresholds={"cy3": 20.0}))
    opens = ask(ctx, well="A01")[1]                 # it opens on the channel that has a threshold saved
    assert (opens["channel"], opens["spots"]["on_the_image_shown"]) == ("cy3", 2 + extra_of("A01", "1", 24, "cy3"))
    for channel in ("cy5", "cy3"):
        extra = extra_of("B02", "2", 48, channel)
        assert each(ask(ctx, **{**FRAME, "channel": channel}, threshold=20)[1]) == {1: 2, 2: extra, 3: 0}
    _png, drawn = ask(ctx, **{**FRAME, "channel": "CY5"})
    assert drawn["channel"] == "cy5" and drawn["threshold"] == {"value": 20, "saved": None, "from": (
        "another channel's, which the page leaves in its box: none has been saved for this one")}
    _png, raw = ask(ctx, **{**FRAME, "channel": "cy3"}, plane=2)
    assert raw["window"]["image_lowest"] == 200 + extra_of("B02", "2", 48, "cy3"), "the raw input is found by its channel"


def test_a_channel_nobody_gave_a_threshold_starts_at_the_page_s_number_and_says_so(ctx):
    _png, drawn = ask(ctx, well="A01")
    assert drawn["threshold"] == {"value": 1500, "saved": None, "from": (
        "the number the page starts with: no threshold has been saved for this channel")}
    assert each(drawn) == {1: 0, 2: 0, 3: 0}


def test_the_list_of_cells_says_how_many_it_leaves_out(ctx, monkeypatch):
    from review.features.smfish import _agent_image

    monkeypatch.setattr(_agent_image, "MAX_CELLS", 2)
    _png, drawn = ask(ctx, **FRAME, threshold=5)
    assert list(each(drawn)) == [1, 2] and drawn["spots"]["cells_not_listed"] == 1
    assert drawn["spots"]["per_cell"]["spots"]["cells_with_none"] == 1


@pytest.mark.parametrize(("channel", "threshold"), [("cy5", "7"), ("cy3", "20")])
def test_a_channel_brings_its_own_saved_threshold(qtbot, tmp_path, channel, threshold):
    from review.features.smfish._agent_page import AskedPage

    page = AskedPage(opened(qtbot, build_smfish_dataset(tmp_path / "plate", thresholds={"cy5": 7.0, "cy3": 20.0})))
    page.choose_channel(channel)
    assert float(page.state.smfish.threshold) == float(threshold)


@pytest.mark.parametrize(("name", "at", "wrong"), [
    ("cy3_cy5_A01_1_24h", 1, True), ("cy5_cy3_A01_1_24h", 1, False), ("cy5_cy3_A01_1_24h", -1, False), ("e_cy5_A01_1_24h", -1, True)])
def test_the_channel_of_an_image_is_read_where_the_file_names_have_it(ctx, monkeypatch, name, at, wrong):
    """An experiment may be named for a dye as well. Without a schema, any part of the name may be the channel."""
    from types import SimpleNamespace

    from review.features.smfish import tab_view
    from review.features.smfish._agent_page import AskedPage

    page = AskedPage(ctx)
    page.choose_channel("cy3")
    ctx.state.dataset.pipeline_info["channel_index"] = at
    monkeypatch.setattr(tab_view, "_smfish_scan_selected_zip",
                        lambda _page: ({("1", "24h"): SimpleNamespace(zip_member=f"{name}_smfish.tif")}, {}))
    if wrong:
        with pytest.raises(Refused, match="finds the filtered images of cy5"):
            page.refuse_another_channels_image()
    else:
        page.refuse_another_channels_image()


def test_a_filtered_image_of_another_size_than_the_label_map_is_refused(qtbot, tmp_path):
    from tests.fixtures.field_image_dataset import edit_archive

    root = build_smfish_dataset(tmp_path / "plate")
    edit_archive(root / "out" / "A01_out.zip", {f"{plate.name_of('A01', '1', 24, 'cy5')}_smfish.tif": plate.tif(np.ones((20, 60), np.float32))})
    assert "(20, 60)" in refused(opened(qtbot, root))


# ── the picture ──────────────────────────────────────────────────────────────
def page_figure(qtbot, root, *, cdf=False, **state) -> np.ndarray:
    """The figure of the page the app builds, on :data:`FRAME`, saved as the request saves its own."""
    from review.features.smfish import _agent_image, tab_view

    page, _window, _frame, _bands = build_page(qtbot, "smFISH", root / "out")
    page.state.dataset.in_dir = root / "in"
    page.state.selection.selected_wells = {FRAME["well"]}
    tab_view.smfish_sync_from_app(page)
    store = page.widgets.get("_smfish_binder").store
    store.write("smfish.channel", FRAME["channel"])
    store.write("smfish.fov", "2")
    store.write("smfish.timepoint", "48h")
    for name, value in state.items():
        store.write(f"smfish.{name}", value)
    own = page.runtime.smfish
    if cdf:
        tab_view._smfish_open_cdf_popup(page)
    figure = own.cdf_fig if cdf else own.fig_img
    figure.set_size_inches(*((7.2, 3.4) if cdf else (6, 5)))
    figure.set_dpi(100)
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(_agent_image._png(figure, 120)))).convert("RGB"))


@pytest.mark.parametrize(("asked", "state"), [
    ({}, {}), ({"overlays": False}, {"show_overlays": False}),
    ({"window_low": 2, "window_high": 12.5}, {"lut_min": "2", "lut_max": "12.5"}), ({"show": "cdf"}, {"cdf": True})])
def test_the_figure_is_the_page_s_own(qtbot, tmp_path, asked, state):
    root = build_smfish_dataset(tmp_path / "plate")
    shown, _drawn = ask(opened(qtbot, root), **FRAME, threshold=5, **asked)
    expected = page_figure(qtbot, root, threshold="5", **state)
    assert np.array_equal(shown, expected)
    assert len(np.unique(shown.reshape(-1, 3), axis=0)) > 3, "a figure, not a sentence on an empty one"


def test_a_crop_shows_a_part_and_counts_the_whole_field(ctx):
    whole, drawn = ask(ctx, **FRAME, threshold=5)
    part, cropped = ask(ctx, **FRAME, threshold=5, crop=[25, 0, 60, 40])
    assert whole.shape != part.shape and cropped["spots"] == drawn["spots"]
    for crop in ([25, 0, 61, 40], [30, 0, 30, 40], [1, 2, 3]):
        assert "which is 60 by 40 pixels" in refused(ctx, crop=crop)


def test_nothing_is_left_behind_and_no_file_changes(ctx, tmp_path):
    before = {p: p.read_bytes() for p in (tmp_path / "plate").rglob("*") if p.is_file()}
    ctx.state.selection.selected_wells = {"B02"}
    ask(ctx, **FRAME, threshold=5, window_low=2, overlays=False)
    _png, again = ask(ctx, well="A01")
    assert again["threshold"]["value"] == 1500 and again["channel"] == "cy5" and again["outlines_and_circles"] is True
    assert ctx.state.selection.selected_wells == {"B02"} and ctx.state.smfish.threshold == "1500"
    assert ctx.runtime.smfish.current_log_img is None
    assert before == {p: p.read_bytes() for p in (tmp_path / "plate").rglob("*") if p.is_file()}


# ── stacks ───────────────────────────────────────────────────────────────────
def test_a_plane_or_projection_shows_the_raw_input_and_counts_nothing(qtbot, tmp_path):
    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", stacks=True))
    _png, measured = ask(ctx, **FRAME, threshold=5)
    assert measured["spots"]["on_the_image_shown"] == 3 + EXTRA and "max of 7 planes" in measured["in_words"]
    for asked, lowest in (({"plane": 3}, 300), ({"projection": "max"}, 700), ({"projection": "mean"}, 400)):
        _png, drawn = ask(ctx, **FRAME, **asked)
        assert drawn["window"]["image_lowest"] == lowest + EXTRA and drawn["image"] == "the raw input"
        assert drawn["spots"] is None and drawn["threshold"] is None
        assert drawn["outlines_and_circles"] is True and drawn["in_words"] != measured["in_words"]
    assert "plane" in refused(ctx, plane=8)
    assert ctx.state.image_view.z_view.kind == "measured", "the app's own Z view was not moved"
    for more in ({"threshold": 5}, {"show": "cdf"}, {"overlays": False}):
        assert "no use there" in refused(ctx, plane=3, **more)
    assert "not both" in refused(ctx, plane=3, projection="max")


def test_whole_cells_are_counted_over_their_planes(qtbot, tmp_path):
    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", volume=True))
    _png, drawn = ask(ctx, **FRAME, threshold=5)
    spots = drawn["spots"]
    assert spots["on_the_image_shown"] == 2, "the first plane has cell 1's two-pixel spot alone"
    assert each(drawn, "voxels") == {1: 7, 2: EXTRA, 3: 0} and each(drawn, "spots") == {1: 2, 2: EXTRA, 3: 0}
    assert (spots["per_cell"]["voxels"]["total"], spots["per_cell"]["spots"]["total"]) == (7 + EXTRA, 2 + EXTRA)
    assert f"{7 + EXTRA} voxels, {2 + EXTRA} spots" in drawn["title"] and "spots joins" in spots["note"]


def test_a_field_too_big_to_count_in_one_request_is_refused_before_it_is_read(qtbot, tmp_path, monkeypatch):
    from review.features.smfish import _agent_image, tab_view

    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", volume=True))
    monkeypatch.setattr(_agent_image, "MAX_VOXELS", 4 * 40 * 60 - 1)
    monkeypatch.setattr(tab_view, "read_volume_frame", lambda *_a: pytest.fail("it was read"))
    assert "holds 9,600 voxels" in refused(ctx)


def test_stacks_of_two_shapes_are_shown_and_not_counted(qtbot, tmp_path):
    from tests.fixtures.field_image_dataset import edit_archive

    root = build_smfish_dataset(tmp_path / "plate", volume=True)
    labels = np.stack([plate.labels_of()] * 3)
    edit_archive(root / "out" / "B02_out.zip", {f"{plate.name_of('B02', '2', 48, 'dapi')}_labels.tif": plate.tif(labels)})
    _png, drawn = ask(opened(qtbot, root), **FRAME, threshold=5)
    assert drawn["spots"]["cells"] is None and "each_cell" not in drawn["spots"]
    assert "(4, 40, 60)" in drawn["spots"]["not_counted"] and "not counted" in drawn["title"]


# ── what is refused ──────────────────────────────────────────────────────────
def test_what_is_not_there_is_refused_with_what_is(ctx):
    assert "B02" in str(refused(ctx, well="C03"))
    for asked, there in (({"channel": "dapi"}, "cy5"), ({"fov": "7"}, "field"), ({"timepoint_h": 30}, "timepoint")):
        with pytest.raises(Refused) as caught:
            ask(ctx, **{"well": "A01", **asked})
        assert there in f"{caught.value} {caught.value.available}"
    assert "single planes" in refused(ctx, plane=1)
    for asked in ({"window_low": 5, "window_high": 5}, {"show": "cdf", "crop": [0, 0, 5, 5]}, {"dpi": 5}):
        assert refused(ctx, **asked)


def test_a_run_without_smfish_channels_is_refused_in_the_page_s_words(qtbot, tmp_path):
    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", smfish=()))
    assert refused(ctx).startswith("No smFISH data was generated during the processing pipeline.")


def test_a_frame_without_its_filtered_image_is_refused_and_a_well_without_any(qtbot, tmp_path):
    here = [("A01", f, h) for f in plate.FIELDS for h in plate.HOURS]
    ctx = opened(qtbot, build_smfish_dataset(tmp_path / "plate", skip=(("B02", "2", 24), *here)))
    assert "No smFISH/mask pair found" in refused(ctx, well="B02", fov="2", timepoint_h=24)
    assert "A01 has no saved cy5 image" in refused(ctx)


def test_every_control_of_the_page_has_a_field():
    from agent.protocol import SmfishImage
    from review.features.smfish import controls
    from review.features.smfish._agent_page import FIELDS

    assert set(FIELDS) == {spec.id for spec in controls.SPECS if spec.valued}
    assert set(FIELDS.values()) <= set(SmfishImage.__dataclass_fields__)
