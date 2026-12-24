"""What ``agent.image_grid`` draws, states and refuses (``review/features/agent/image_grid.py`` and ``_image_page.py``).

The dataset is ``tests/fixtures/field_image_dataset.py``'s: every well, field, timepoint and channel is another image, so a
wrong one anywhere shows. The expected pixels are computed here from those arrays. That the picture is the one the Image
Table saves, in the app and through the worker, is ``tests/test_agent_image_grid_app.py``.
"""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pytest
from PIL import Image

from agent.protocol import ImageGrid, ListSettings, Refused, encode_result, read_params
from review.features.agent import _image_page, image_grid
from tests.fixtures.field_image_dataset import (
    BOXES,
    GATE,
    HOURS,
    SHAPE,
    WELLS,
    build_field_image_dataset,
    corrected_of,
    edit_archive,
    labels_of,
    name_of,
    raw_of,
)
from tests.test_agent_field_image import opened

BOTH = {"wells": ["A01", "B02"], "channels": [{"channel": "gfp"}]}
ONE = {"wells": ["A01"], "channels": [{"channel": "gfp"}], "timepoints_h": [24]}
MASK = {"channel": "gfp", "show": "mask"}


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_field_image_dataset(tmp_path_factory.mktemp("image-grid") / "plate")


@pytest.fixture
def ctx(qtbot, plate):
    return opened(qtbot, plate)


@pytest.fixture
def figures(monkeypatch) -> list:
    """Each figure drawn, so that a cell's own pixels can be read before the figure is fitted to a size."""
    held, build = [], image_grid._build_figure

    def spied(*args, **kwargs):
        made = build(*args, **kwargs)
        held.append(made[0])
        return made
    monkeypatch.setattr(image_grid, "_build_figure", spied)
    return held


def ask(ctx, **asked) -> tuple[np.ndarray, dict]:
    answer = json.loads(encode_result(1, ctx.features.query("agent.image_grid", ctx, read_params(ImageGrid, asked))))["result"]
    assert set(answer) == {"png", "drawn"}
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(answer["png"]))).convert("RGB")), answer["drawn"]


def refused(ctx, **asked) -> str:
    with pytest.raises(Refused) as caught:
        ask(ctx, **asked)
    return str(caught.value)


def cells(fig) -> list[np.ndarray]:
    return [np.asarray(ax.images[0].get_array())[..., :3] for ax in fig.axes if ax.images]


def tinted(image, low, high, tint=(0, 1, 0)) -> np.ndarray:
    gray = (np.clip(image.astype(np.float32), low, high) - low) / (high - low)
    return gray[..., None] * np.array(tint) * 255


def assert_same(drawn, expected):
    assert drawn.shape == expected.shape
    np.testing.assert_allclose(drawn.astype(float), expected, atol=2.0)       # the page rounds down twice


NO_BAR = {"scale_bar_show": False}


# ── which image is where, and how bright ─────────────────────────────────────
def test_every_cell_is_its_own_well_and_time_in_one_window(ctx, figures):
    _png, drawn = ask(ctx, **BOTH, settings=NO_BAR)
    images = [corrected_of(w, "GFP", "1", h) for w in WELLS for h in HOURS]
    low, high = min(i.min() for i in images), max(i.max() for i in images)
    assert drawn["windows"] == {"GFP": {
        "low": low, "high": high, "set_by": "the lowest and highest value of the images shown", "images_lowest": low,
        "images_highest": high, "log": False, "colors": "Greens"}}
    for got, image in zip(cells(figures[0]), images, strict=True):
        assert_same(got, tinted(image, low, high))
    assert drawn["rows"] == [{"well": "A01"}, {"well": "B02"}]
    assert drawn["columns"] == [{"timepoint_h": 24.0}, {"timepoint_h": 48.0}]
    assert drawn["in_every_cell"] == {"field": "1", "channel": "GFP"} and drawn["size"] == {"rows": 2, "columns": 2}
    assert drawn["notes"] == ["Of the 2 fields of each well this shows field 1, because none was asked for."]
    assert drawn["cells_without_an_image"] == drawn["cells_showing_less"] == {"count": 0, "listed": []}


@pytest.mark.parametrize("asked, low, high, by", [
    ({"window_low": 100.0, "window_high": 500.0}, 100.0, 500.0, "the request"),
    ({"window_low": 100.0}, 100.0, None, "the request (low) and the images"),
    ({"window_high": 500.0}, None, 500.0, "the request (high) and the images")])
def test_a_window_that_is_asked_for_is_every_cells_and_a_side_left_out_is_the_grids(ctx, figures, asked, low, high, by):
    _png, drawn = ask(ctx, **{**BOTH, "channels": [{"channel": "GFP", **asked}]}, settings=NO_BAR)
    images = [corrected_of(w, "GFP", "1", h) for w in WELLS for h in HOURS]
    low = min(i.min() for i in images) if low is None else low
    high = max(i.max() for i in images) if high is None else high
    window = drawn["windows"]["GFP"]
    assert (window["low"], window["high"], window["set_by"]) == (low, high, by)
    for got, image in zip(cells(figures[0]), images, strict=True):
        assert_same(got, tinted(image, low, high))


def test_a_window_for_each_cell_is_said_and_drawn(ctx, figures):
    _png, drawn = ask(ctx, **{**BOTH, "channels": [{"channel": "gfp", "window_per_cell": True}]}, settings=NO_BAR)
    assert drawn["windows"]["GFP"]["low"] is None and drawn["windows"]["GFP"]["set_by"] == "each cell's own lowest and highest value"
    for got, image in zip(cells(figures[0]), [corrected_of(w, "GFP", "1", h) for w in WELLS for h in HOURS], strict=True):
        assert_same(got, tinted(image, image.min(), image.max()))


def test_raw_images_a_color_and_fields_as_columns(ctx, figures):
    _png, drawn = ask(ctx, wells=["B02"], channels=[{"channel": "dapi", "show": "raw", "colors": "Magenta"}], fovs=["2", "1"],
                      timepoints_h=[48.0], settings=NO_BAR)
    images = [raw_of("B02", "DAPI", f, 48.0) for f in ("1", "2")]
    low, high = min(i.min() for i in images), max(i.max() for i in images)
    assert drawn["columns"] == [{"field": "1"}, {"field": "2"}] and list(drawn["windows"]) == ["DAPI (raw)"]
    assert drawn["channels"] == {"DAPI (raw)": {"show": "raw", "outlines": False}} and drawn["notes"] == []
    for got, image in zip(cells(figures[0]), images, strict=True):
        assert_same(got, tinted(image, low, high, (1, 0, 1)))


def test_rows_and_columns_as_asked_with_channels_inside(ctx, figures):
    _png, drawn = ask(ctx, wells=["A01", "B02"], channels=[{"channel": "DAPI"}, {"channel": "GFP"}], rows=["timepoint"],
                      columns=["well", "channel"], settings=NO_BAR)
    assert drawn["rows"] == [{"timepoint_h": 24.0}, {"timepoint_h": 48.0}]
    assert drawn["columns"] == [{"well": w, "channel": c} for w in WELLS for c in ("DAPI", "GFP")]
    # The last of the second row.
    window = drawn["windows"]["GFP"]
    assert_same(cells(figures[0])[7], tinted(corrected_of("B02", "GFP", "1", 48.0), window["low"], window["high"]))


@pytest.mark.parametrize("asked, rows, columns", [
    ({"wells": ["A01"]}, [{}], [{"timepoint_h": h} for h in HOURS]),
    ({"timepoints_h": [48]}, [{}], [{"well": w} for w in WELLS]),
    ({"timepoints_h": [48], "channels": [{"channel": "gfp"}, {"channel": "dapi"}]}, [{"well": w} for w in WELLS],
     [{"channel": c} for c in ("GFP", "DAPI")]),
    ({"channels": [{"channel": "gfp"}, {"channel": "dapi"}]}, [{"well": w, "channel": c} for w in WELLS for c in ("GFP", "DAPI")],
     [{"timepoint_h": h} for h in HOURS])])
def test_a_layout_that_was_not_asked_for_fits_what_was(ctx, asked, rows, columns):
    drawn = ask(ctx, **{**BOTH, **asked})[1]
    assert (drawn["rows"], drawn["columns"]) == (rows, columns)


def test_bands_and_a_plate_name_each_cell(ctx):
    banded = ask(ctx, **{**BOTH, "wells": ["A01"]}, columns_per_band=1)[1]
    assert banded["size"] == {"rows": 2, "columns": 1}
    assert banded.get("cells", [[r | banded["in_every_cell"]] for r in banded.get("rows", [])]) and "24" in json.dumps(banded)
    plate = ask(ctx, **{**BOTH, "timepoints_h": [24]}, plate="upright")[1]
    assert plate["cells"] == [[{"well": "A01"}, None], [None, {"well": "B02"}]]
    assert plate["notes"][-1] == "A place on the plate that reads (no image) and is null here is a well that was not asked for."
    assert plate["cells_without_an_image"]["count"] == 0
    turned = ask(ctx, wells=["A01", "B02"], channels=[{"channel": "gfp"}], timepoints_h=[24], plate="turned")[1]
    assert turned["cells"] == plate["cells"], "a diagonal is the same turned"


def test_an_overlay_blends_and_says_its_channels(ctx, figures):
    _png, drawn = ask(ctx, **{**ONE, "channels": [{"channel": "gfp"}, {"channel": "dapi"}]}, overlay=True, settings=NO_BAR)
    assert drawn["in_every_cell"]["channel"] == "GFP+DAPI" and set(drawn["windows"]) == {"GFP", "DAPI"}
    green, blue = (corrected_of("A01", c, "1", 24.0) for c in ("GFP", "DAPI"))
    assert_same(cells(figures[0])[0], tinted(green, green.min(), green.max()) + tinted(blue, blue.min(), blue.max(), (0, 0, 1)))


def test_a_crop_is_the_same_part_of_every_image(ctx, figures):
    _png, drawn = ask(ctx, **BOTH, crop=[20, 10, 60, 40], settings=NO_BAR)
    part = np.s_[10:40, 20:60]
    images = [corrected_of(w, "GFP", "1", h)[part] for w in WELLS for h in HOURS]
    assert drawn["windows"]["GFP"]["high"] == max(i.max() for i in images) and drawn["picture"]["image_px"] == [40, 30]
    assert_same(cells(figures[0])[3], tinted(images[3], min(i.min() for i in images), max(i.max() for i in images)))
    outside = ask(ctx, **ONE, crop=[500, 500, 600, 600])[1]
    assert "The crop lies outside at least one image, which is shown whole." in outside["notes"]
    assert outside["picture"]["image_px"] == [144, 96]


# ── cells: outlines, masks, cutoffs ──────────────────────────────────────────
def test_outlines_masks_and_cells_above_the_cutoff(ctx, figures):
    # A setting is drawn without once more, to see whether it did anything: the first figure is the one answered with.
    counted = np.where(labels_of("1") == 4, 0, labels_of("1"))       # 4 is cut by the edge, which this dataset leaves out
    figures.clear()
    ask(ctx, **{**ONE, "channels": [MASK]}, settings=NO_BAR)
    np.testing.assert_array_equal(cells(figures[0])[0][..., 0] > 0, counted > 0)
    figures.clear()
    ask(ctx, **{**ONE, "channels": [{**MASK, "color_each_cell": True}]}, settings=NO_BAR)
    colored = cells(figures[0])[0]
    assert len({tuple(colored[y0 + 5, x0 + 5]) for c, (y0, _y1, x0, _x1) in BOXES["1"].items() if c != 4}) == 3
    ctx.state.cell_gating.thresh_frac_on["gfp"] = GATE
    on = {**ONE, "channels": [{"channel": "gfp", "show": "threshold"}]}
    figures.clear()
    drawn = ask(ctx, **on, settings=NO_BAR)[1]
    assert drawn["channels"] == {"GFP (binary)": {"show": "threshold", "outlines": False, "on_above": GATE}} and drawn["windows"] == {}
    np.testing.assert_array_equal(cells(figures[0])[0][..., 0] > 0, np.isin(counted, [1, 2]))
    figures.clear()
    ask(ctx, **{**ONE, "channels": [{"channel": "gfp", "outlines": True}]}, settings=NO_BAR)
    white = (cells(figures[0])[0] == 255).all(axis=-1)
    assert white[10, 25] and white[50, 100] and not white[85, 30:50].any() and not white[60, 100]


# ── what is missing ──────────────────────────────────────────────────────────
@pytest.fixture
def holed(qtbot, tmp_path):
    root = build_field_image_dataset(tmp_path / "holed")
    gone, broken = name_of("A01", "GFP", "1", 24.0), name_of("B02", "GFP", "1", 48.0)
    edit_archive(root / "out" / "A01_out.zip", {f"{gone}_tophat.tif": None, f"{name_of('A01', 'DAPI', '1', 48.0)}_labels.tif": None})
    edit_archive(root / "in" / "A01.zip", {f"{gone}.tif": None})
    edit_archive(root / "out" / "B02_out.zip", {f"{broken}_tophat.tif": b"not a picture",
                                                f"{name_of('B02', 'GFP', '1', 24.0)}_tophat.tif": None})
    return opened(qtbot, root)


def test_a_cell_without_an_image_is_named_with_the_reason_and_not_drawn_black(holed, figures):
    png, drawn = ask(holed, **BOTH)
    missing = drawn["cells_without_an_image"]
    assert missing["count"] == 2
    first, second = missing["listed"]
    assert first == {"row": 1, "column": 1, "well": "A01", "timepoint_h": 24.0, "field": "1", "channel": "GFP",
                     "why": "There is no image of GFP of A01, field 1, 24 h."}
    assert (second["row"], second["column"], second["well"], second["timepoint_h"]) == (2, 2, "B02", 48.0)
    assert second["why"].startswith("The image of GFP of B02, field 1, 48 h could not be read: ") and "B02_out.zip" in second["why"]
    assert len(cells(figures[0])) == 2
    words = [t.get_text() for ax in figures[0].axes if not ax.images for t in ax.texts]
    assert words.count("(no image)") == 2
    assert (png[png.shape[0] // 4, png.shape[1] // 3] > 200).all(), "white, with words on it"


def test_an_image_that_is_not_the_corrected_one_is_named_and_shares_the_window(holed):
    drawn = ask(holed, **BOTH)[1]
    [less] = drawn["cells_showing_less"]["listed"]
    assert (less["well"], less["timepoint_h"]) == ("B02", 24.0)
    assert less["why"] == "GFP is the raw image, because the run saved no corrected one: the background is still in it."
    alone = ask(holed, wells=["B02"], channels=[{"channel": "gfp"}], timepoints_h=[24])[1]["windows"]["GFP"]
    raw = raw_of("B02", "GFP", "1", 24.0)
    assert (alone["low"], alone["high"]) == (raw.min(), raw.max()), "no corrected image to take a window from"


def test_missing_outlines_and_a_missing_channel_of_an_overlay_are_named(holed):
    drawn = ask(holed, wells=["A01"], channels=[{"channel": "gfp", "outlines": True}, {"channel": "dapi"}], overlay=True)[1]
    assert drawn["cells_without_an_image"]["count"] == 0
    assert [(c["timepoint_h"], c["why"]) for c in drawn["cells_showing_less"]["listed"]] == [
        (24.0, "There is no image of GFP of A01, field 1, 24 h."),
        (48.0, "GFP has no outlines, because the run saved no label map for this field.")]
    masks = ask(holed, wells=["A01"], channels=[MASK])[1]["cells_without_an_image"]["listed"]
    assert [m["why"] for m in masks] == ["The run saved no label map for GFP of A01, field 1, 48 h, so its cells have no shape."]


def test_a_grid_with_no_image_at_all_is_refused(holed):
    assert refused(holed, **ONE) == "None of these cells has an image. There is no image of GFP of A01, field 1, 24 h."


# ── sizes ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("max_px", [300, 1600])
def test_the_picture_fits_and_its_scale_is_true(ctx, max_px):
    png, drawn = ask(ctx, **{**ONE, "channels": [MASK]}, max_px=max_px, settings=NO_BAR)
    assert max(png.shape[:2]) <= max_px and max(png.shape[:2]) >= max_px * 0.95
    assert drawn["picture"]["size_px"] == [png.shape[1], png.shape[0]] and drawn["picture"]["image_px"] == [SHAPE[1], SHAPE[0]]
    # Cell 3 is 26 pixels wide and alone in its rows: its run of white, between the image's black.
    black = np.flatnonzero((png < 40).all(axis=(1, 2)) == 0)
    row = png[:, :, 0]
    scale = drawn["picture"]["picture_px_per_image_px"]
    inside = [r for r in row if (r < 40).sum() > 100 * scale]
    runs = {int(((r > 200)[np.flatnonzero(r < 40)[0]:np.flatnonzero(r < 40)[-1]]).sum()) for r in inside}
    assert len(black) and any(abs(run - 26 * scale) <= 2 for run in runs), (runs, scale)
    assert drawn["picture"]["um_per_image_px"] == 0.65
    assert drawn["picture"]["um_per_picture_px"] == pytest.approx(0.65 / scale, rel=1e-3)


def test_a_scale_bar_says_its_length_or_why_there_is_none(ctx, qtbot, tmp_path):
    assert ask(ctx, **ONE)[1]["scale_bar"] == {"um": 50.0, "cells_with_one": 1, "why_not": None}
    none = ask(ctx, **ONE, settings={"scale_bar_um": 500})[1]["scale_bar"]
    assert none["um"] is None and none["cells_with_one"] == 0 and none["why_not"].startswith("No scale bar on 1 well (A01)")
    plain = opened(qtbot, build_field_image_dataset(tmp_path / "plain", scale_um=None))
    drawn = ask(plain, **ONE)[1]
    assert drawn["scale_bar"]["um"] is None and drawn["scale_bar"]["why_not"]
    assert drawn["picture"]["um_per_image_px"] is None and drawn["picture"]["um_per_picture_px"] is None


# ── settings ─────────────────────────────────────────────────────────────────
def test_settings_are_put_in_force_said_and_gone_with_the_request(ctx, figures):
    plain, _ = ask(ctx, **ONE)
    other, drawn = ask(ctx, **ONE, settings={"label_mode": "identity", "label_color": "Yellow", "cell_pad": 0.5})
    said = {row["name"]: row for row in drawn["settings_in_force"]}
    assert said["label_mode"]["value"] == "identity" and said["label_mode"]["from"] == "the request"
    assert not np.array_equal(plain, other)
    again, after = ask(ctx, **ONE)
    np.testing.assert_array_equal(plain, again)
    assert after["settings_in_force"] == []
    table = ctx.state.image_table
    assert table.label_mode == "none" and not table.channel_opts and not table.active_wells and not table.image_cache


def test_a_setting_that_changed_nothing_is_said_so(ctx):
    said = {row["name"]: row for row in ask(ctx, **ONE, settings={"row_group_gap": 40, "pad_inches": 1.0})[1]["settings_in_force"]}
    assert said["row_group_gap"]["changed_nothing"] is True and "changed_nothing" not in said["pad_inches"]


@pytest.mark.parametrize("settings, words", [
    ({"dpi": 600}, "max_px sets how large the picture is."),
    ({"gallery_quality": "high"}, "this one is not saved"),
    ({"cell_gap": 9}, "In this picture cell_pad does."),
    ({"scale_bar_show": False, "scale_bar_um": 20}, "scale_bar_show is false."),
    ({"label_color": "Yellow"}, "label_mode is none."),
    ({"title_fontsize": 20}, "show_titles is false."),
    ({"no_such": 1}, "no_such")])
def test_a_setting_that_cannot_act_is_refused_by_name(ctx, settings, words):
    said = refused(ctx, **ONE, settings=settings)
    assert words in said and any(name in said for name in settings)


def test_the_settings_are_listed_from_the_pages_own_controls(ctx):
    from review.features.image_browser.image_table import controls

    def listed(**asked):
        return ctx.features.query("agent.list_settings", ctx, read_params(ListSettings, {"kind": "Image Table", **asked}))
    names = listed()["groups"]
    every = [n for group in names.values() for n in (group if isinstance(group, list) else group["settings"])] if isinstance(
        names, dict) else [n for group in names for n in group["settings"]]
    have = {n if isinstance(n, str) else n["name"] for n in every}
    assert have == {s.id for s in controls.SPECS if s.valued} - set(_image_page.WITHHELD)
    with pytest.raises(Refused, match="do not depend on a channel"):
        listed(channel="gfp")


# ── what is refused ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("asked, words", [
    ({"wells": []}, "Name at least one well."),
    ({"wells": ["A01", "A01"]}, "Well 'A01' is named twice."),
    ({"wells": ["C03"]}, "C03"),
    ({"channels": []}, "Name at least one channel."),
    ({"channels": [{"channel": "xfp"}]}, "Unknown channel 'xfp'. Available: DAPI, GFP"),
    ({"timepoints_h": [30]}, "30"),
    ({"timepoints_h": [24, 24]}, "is named twice."),
    ({"fovs": ["7"]}, "7"),
    ({"channels": [{"channel": "gfp", "show": "threshold"}]}, "no ON cutoff for GFP"),
    ({"channels": [{**MASK, "outlines": True}]}, "the cells are filled shapes"),
    ({"channels": [{**MASK, "window_low": 3}]}, "it takes no window, colors or log"),
    ({"channels": [{**MASK, "log": True}]}, "it takes no window, colors or log"),
    ({"channels": [{"channel": "gfp", "color_each_cell": True}]}, "only a mask or a threshold has cells to color"),
    ({"channels": [{"channel": "gfp", "window_per_cell": True, "window_low": 3}]}, "exclude each other"),
    ({"channels": [{"channel": "gfp", "window_low": 9, "window_high": 9}]}, "must rise"),
    ({"channels": [{"channel": "gfp", "window_low": 9000}]}, "The images' values run from"),
    ({"channels": [{"channel": "gfp", "colors": "Teal"}]}, "Unknown color map 'Teal'"),
    ({"channels": [{"channel": "gfp", "centre_on_no_change": True}]}, "only a nanowell fold change"),
    ({"channels": [{"channel": "nuc+seg", "show": "raw"}]}, "it has no raw form"),
    ({"rows": ["well", "timepoint"]}, "Rows and columns each take one of"),
    ({"rows": ["channel", "well"]}, "Rows and columns each take one of"),
    ({"rows": ["well"], "columns": ["well"]}, "both the rows and the columns"),
    ({"rows": ["well"]}, "There are 2 timepoints (24 h, 48 h) and they are on neither"),
    ({"overlay": True}, "one was named"),
    ({"fovs": ["1", "2"]}, "cannot vary wells, timepoints and fields at once"),
    ({"plate": "upright"}, "There are 2 timepoints"),
    ({"plate": "upright", "timepoints_h": [24], "rows": ["well"]}, "Leave rows, columns and columns_per_band out."),
    ({"columns_per_band": 0, "columns": ["well"], "timepoints_h": [24]}, "at least 1"),
    ({"crop": [5, 5, 5, 9]}, "crop is [left, top, right, bottom]"),
    ({"crop": [1, 2, 3]}, "crop is [left, top, right, bottom]"),
    ({"plane": 1}, "single planes"),
    ({"plane": 1, "projection": "max"}, "not both"),
    ({"max_px": 99}, "from 100 to 2000"), ({"max_px": 2001}, "from 100 to 2000")])
def test_what_cannot_be_drawn_as_asked_is_refused(ctx, asked, words):
    assert words in refused(ctx, **{**BOTH, **asked})


def test_a_grid_over_the_pages_size_is_refused_with_the_counts(ctx, monkeypatch):
    from review.features.image_browser.image_table import build_layout

    lay_out = build_layout.image_table_apply_spec

    def cut(page, spec, render):
        lay_out(page, spec, render=render)
        page.runtime.image_table.cells = [row[:1] for row in page.runtime.image_table.cells]
    monkeypatch.setattr(build_layout, "image_table_apply_spec", cut)
    monkeypatch.setattr(_image_page, "_apply_spec", cut)
    assert refused(ctx, **BOTH).startswith("All-Well's Image Table shows 2 of the 4 images asked for")


def test_a_request_that_takes_too_long_is_refused_with_how_far_it_got(ctx, monkeypatch):
    monkeypatch.setattr(_image_page, "LONGEST_S", -1.0)
    assert refused(ctx, **BOTH).startswith("Reading 4 images takes too long for one request: 2 were read in 0 s. Ask for fewer")
    monkeypatch.setattr(image_grid.ip, "read_images", lambda page, look: _image_page.Seen())
    assert refused(ctx, **BOTH).startswith("Drawing 4 images takes too long for one request: 1 were drawn in 0 s.")


def test_a_setting_there_is_no_time_to_compare_is_said_so(ctx, monkeypatch):
    monkeypatch.setattr(image_grid.ip, "LONGEST_S", 0.001)
    monkeypatch.setattr(_image_page.AskedTable, "need_time", lambda *_a: None)
    [row] = ask(ctx, **ONE, settings={"pad_inches": 1.0})[1]["settings_in_force"]
    assert row["whether_it_changed_anything"] == "not checked" and "changed_nothing" not in row


def test_groups_and_labels_come_with_the_wells(ctx):
    ctx.state.selection.selections = [{"name": "Drug", "wells": ["B02"]}]
    ctx.state.dataset.well_labels["B02"] = "10 uM"
    wells = ask(ctx, **{**BOTH, "timepoints_h": [24]})[1]["wells"]
    assert wells == {"A01": {"label": "A01", "groups": []}, "B02": {"label": "10 uM", "groups": ["Drug"]}}


# ── stacks ───────────────────────────────────────────────────────────────────
def _z(ctx, **asked) -> tuple[dict, dict]:
    drawn = ask(ctx, wells=["A01"], timepoints_h=[0], channels=[{"channel": "gfp"}], **asked)[1]
    return drawn, drawn["windows"]["GFP"]


def test_a_stack_is_shown_as_measured_or_at_the_plane_or_projection_asked_for(qtbot, tmp_path):
    from tests._page_datasets import image_plate

    ctx = opened(qtbot, image_plate(tmp_path / "p", planes=5, handling="max"))       # plane n is brightest at 10 n
    drawn, window = _z(ctx, fovs=["F001"])
    assert window["images_highest"] == 50 and drawn["z"].startswith("Z:max") and image_grid.RAW_PLANES not in drawn["notes"]
    drawn, window = _z(ctx, fovs=["F001"], plane=2)
    assert window["images_highest"] == 20 and drawn["z"].startswith("Z:2") and image_grid.RAW_PLANES in drawn["notes"]
    drawn, window = _z(ctx, fovs=["F001"], projection="mean")
    assert window["images_highest"] == 30 and drawn["z"].startswith("Z:mean")
    assert refused(ctx, wells=["A01"], channels=[{"channel": "gfp"}], plane=6) == "Unknown plane 6. Available: 1, 2, 3, 4, 5."


def test_a_whole_volume_is_shown_on_its_middle_plane_unless_another_is_named(qtbot, tmp_path):
    """Its files hold planes 1, 3, 4, 6 and 9 of 9, and each is 10 brighter than the one before it in the file."""
    from tests.fixtures.tracked_dataset import build_tracked_dataset

    root = build_tracked_dataset(tmp_path / "v", wells=("A01",), n_timepoints=2, with_images=True, pixel_size_um=0.5, z_step_um=1.0,
                                 depth=5, plane_indices=(0, 2, 3, 5, 8)).root
    ctx = opened(qtbot, root)
    lows = {plane: _z(ctx, fovs=["1"], **({} if plane is None else {"plane": plane}))[1]["images_lowest"] for plane in (None, 1, 3, 4, 6, 9)}
    assert np.diff([lows[p] for p in (1, 3, 4, 6, 9)]).tolist() == [10, 10, 10, 10] and lows[None] == lows[4]


def test_a_plane_the_run_did_not_measure_can_be_named_and_the_raw_images_of_a_volume_are_called_raw(qtbot, tmp_path):
    """The page reads the raw stack at every plane of a volume, where each plane is 10 brighter than the one before it."""
    from tests.fixtures.tracked_dataset import build_tracked_dataset

    root = build_tracked_dataset(tmp_path / "v", wells=("A01",), n_timepoints=2, with_images=True, depth=5).root
    info = json.loads((root / "out" / "pipeline_info.json").read_text())
    info["z"]["plane_indices"] = [1, 2, 3]
    (root / "out" / "pipeline_info.json").write_text(json.dumps(info))
    ctx = opened(qtbot, root)
    drawn, fourth = _z(ctx, fovs=["1"], plane=4)
    assert image_grid.RAW_VOLUME in drawn["notes"]
    assert _z(ctx, fovs=["1"], plane=5)[1]["images_lowest"] == fourth["images_lowest"] + 10
    asked = {"wells": ["A01"], "fovs": ["1"], "timepoints_h": [0], "plane": 5}
    edit_archive(root / "out" / "A01_out.zip", {"exp_DAPI_A01_001_00h00m_labels.tif": None})
    raw = ask(opened(qtbot, root), **asked, channels=[{"channel": "gfp", "show": "raw", "outlines": True}])[1]
    assert image_grid.RAW_VOLUME not in raw["notes"], "the raw image was asked for"
    assert raw["cells_showing_less"]["listed"][0]["why"] == (
        "GFP (raw) has no outlines, because the run saved no label map for this field or did not measure this plane.")
