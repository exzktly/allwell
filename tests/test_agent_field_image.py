"""What ``agent.field_image`` draws, states and refuses (``review/features/agent/field_image.py``).

The reference is worked out here from the arrays the fixture wrote: at one picture pixel per image pixel the picture is the
image in its window, with a one-pixel frame inside each cell's box. The real worker process, and the Segmentation page beside
it, are ``tests/test_agent_field_image_app.py``.
"""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pytest
from PIL import Image

from agent.protocol import FieldImage, Refused, encode_result, read_params
from review.features.agent import field_image as F
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.field_image_dataset import (
    BOXES, GATE, SHAPE, build_field_image_dataset, corrected_of, edit_archive, labels_of, name_of, raw_of, tif)

RED, TURQUOISE, YELLOW = (255, 64, 64), (0, 255, 221), (255, 230, 64)
PLAIN = {"well": "A01", "fov": "1", "timepoint_h": 24, "channel": "gfp"}
#: One picture pixel for each image pixel.
AS_IS = {**PLAIN, "max_px": SHAPE[1]}


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_field_image_dataset(tmp_path_factory.mktemp("field-image") / "plate")


def opened(qtbot, root, **gates):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, root / "out")
    ctx.state.dataset.in_dir = root / "in"
    if gates:       # what the app's gating pass leaves behind it: the gates in force, and the pass each well read then gets
        ctx.state.cell_gating.fluor_gates.update(gates)
        ctx.state.cell_gating.applied_gating = {"fluor_gates": gates, "use_scatter": False, "gating_gates": [],
                                                "use_thresh": False, "thresh_gates": [], "ratios": {}}
    for well, table in list(ctx.state.dataset.well_paths.items()):
        ctx.state.repo.open_well(well, table, load_rows=True)       # as the app's loader does: it leaves the well's summary
    return ctx


@pytest.fixture
def ctx(qtbot, plate):
    return opened(qtbot, plate, gfp=GATE)


def ask(ctx, **asked) -> tuple[np.ndarray, dict]:
    """The picture and what was drawn, through the registry and the wire format."""
    answer = json.loads(encode_result(1, ctx.features.query("agent.field_image", ctx, read_params(FieldImage, asked))))["result"]
    assert set(answer) == {"png", "drawn"}
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(answer["png"])))), answer["drawn"]


def refusal(ctx, **asked) -> Refused:
    with pytest.raises(Refused) as caught:
        ask(ctx, **asked)
    return caught.value


def gray(image, low=None, high=None) -> np.ndarray:
    image = image.astype(np.float32)
    low, high = image.min() if low is None else low, image.max() if high is None else high
    one = ((np.clip(image, low, high) - low) / (high - low) * 255).astype(np.uint8)
    return np.stack([one] * 3, axis=-1)


def framed(rgb, field: str, inks: dict[int, tuple]) -> np.ndarray:
    """*rgb* with a one-pixel frame inside each cell's box. An image's edge is no cell's edge, so none is drawn there."""
    out = rgb.copy()
    for cell, ink in inks.items():
        y0, y1, x0, x1 = BOXES[field][cell]
        out[y0, x0:x1] = out[y0:y1, x0] = out[y0:y1, x1 - 1] = ink
        if y1 < SHAPE[0]:
            out[y1 - 1, x0:x1] = ink
    return out


def test_the_picture_is_the_corrected_image_with_the_cells_the_dataset_keeps_told_apart(ctx, plate):
    rgb, drawn = ask(ctx, **AS_IS)
    # Which edge of the image a cut cell is framed on is the page's own rule: tests/test_agent_field_image_app.py.
    want = framed(gray(corrected_of("A01", "GFP", "1", 24.0)), "1", {1: RED, 2: RED, 3: TURQUOISE, 4: TURQUOISE})
    inside = slice(0, SHAPE[0] - 1)
    np.testing.assert_array_equal(rgb[inside], want[inside])
    assert drawn["image"] == {"file": str(plate / "out" / "A01_out.zip"), "member": f"{name_of('A01', 'GFP', '1', 24)}_tophat.tif",
                              "stage": "corrected", "size_px": [144, 96], "pixel_size_um": 0.65}
    assert drawn["picture"] == {"size_px": [144, 96], "picture_px_per_image_px": 1.0, "um_per_picture_px": 0.65}
    cells = drawn["outlines"]
    assert cells["drawn"] == {"cells": 4, "included": 2, "excluded": 2, "not_in_the_table": 0}
    assert cells["table"] == {"cells": 4, "included": 2, "excluded": 2,
                              "excluded_by": {"below the intensity gate": 1, "touches the image border": 1}}
    assert cells["excluded_cells"] == [{"cell": 3, "x": 103, "y": 60, "excluded_by": ["below the intensity gate"]},
                                       {"cell": 4, "x": 40, "y": 88, "excluded_by": ["touches the image border"]}]
    assert cells["colors"] == {"included": "#ff4040", "excluded": "#00ffdd", "not_in_the_table": "#ffe640"}
    assert cells["label_map"]["member"] == f"{name_of('A01', 'DAPI', '1', 24)}_labels.tif"
    assert drawn["gates"] == [{"kind": "fluorescence", "channel": "gfp", "keeps_above": GATE}]
    assert drawn["quality_filters"] == ["Cells cut by the edge of the image are left out."]
    assert (drawn["z"], drawn["corrected_time"], drawn["notes"]) == (None, None, [])


@pytest.mark.parametrize("asked", [{"well": "B02"}, {"fov": "2"}, {"timepoint_h": 48}, {"channel": "dapi"}], ids=str)
def test_each_name_picks_its_own_image(ctx, asked):
    rgb, drawn = ask(ctx, **{**AS_IS, **asked}, outlines=False)
    at = {**PLAIN, **asked}
    want = corrected_of(at["well"], at["channel"].upper(), at["fov"], float(at["timepoint_h"]))
    np.testing.assert_array_equal(rgb, gray(want))
    assert (drawn["window"]["low"], drawn["window"]["high"]) == (want.min(), want.max())
    assert drawn["outlines"] is None


@pytest.mark.parametrize("name", ["GFP", "Gfp", " gfp "])
def test_a_channel_is_found_whatever_its_case(ctx, name):
    rgb, drawn = ask(ctx, **{**AS_IS, "channel": name})
    want, plain = ask(ctx, **AS_IS)
    np.testing.assert_array_equal(rgb, want)
    assert drawn == plain and drawn["channel"] == "gfp"


def test_a_field_is_drawn_with_its_own_cells(ctx):
    rgb, drawn = ask(ctx, **{**AS_IS, "fov": "2"})
    np.testing.assert_array_equal(rgb, framed(gray(corrected_of("A01", "GFP", "2", 24.0)), "2", {1: RED, 2: RED}))
    assert drawn["outlines"]["table"]["cells"] == 2


def test_the_gates_are_the_datasets_own_and_none_is_none(qtbot, plate):
    _rgb, drawn = ask(opened(qtbot, plate), **AS_IS)
    assert drawn["gates"] == [] and drawn["outlines"]["drawn"]["included"] == 3


def test_the_raw_image_when_it_is_asked_for(ctx):
    rgb, drawn = ask(ctx, **AS_IS, stage="raw", outlines=False)
    np.testing.assert_array_equal(rgb, gray(raw_of("A01", "GFP", "1", 24.0)))
    assert drawn["image"]["stage"] == "raw" and drawn["image"]["file"].endswith("/in/A01.zip") and drawn["notes"] == []


def test_edit_image_shows_the_same_raw_field_and_crops_it(ctx):
    from agent.protocol import EditImage
    from review.features.agent.edit_image import edit_image

    image = raw_of("A01", "GFP", "1", 24.0)
    high, wide = image.shape
    panel = {"well": "A01", "fov": "1", "timepoint_h": 24.0, "channel": "gfp", "region": [2, 4, wide, high],
             "window_low": float(image.min()), "window_high": float(image.max())}
    got = edit_image(ctx, read_params(EditImage, {"panels": [panel], "max_px": 800}))
    shown, scale = got["drawn"]["panels"][0], got["drawn"]["panels"][0]["picture_px_per_image_px"]
    assert shown["file"].endswith("/in/A01.zip") and shown["image_size_px"] == [wide, high] and shown["channel"] == "gfp"
    seen = np.asarray(Image.open(io.BytesIO(base64.b64decode(got["png"]))).convert("L").resize((wide - 2, high - 4), Image.Resampling.BOX))
    assert scale > 1 and np.corrcoef(seen.ravel(), image[4:, 2:].ravel())[0, 1] > 0.95


def test_a_missing_corrected_image_is_the_raw_one_and_says_so(qtbot, tmp_path):
    root = build_field_image_dataset(tmp_path / "p")
    edit_archive(root / "out" / "A01_out.zip", {f"{name_of('A01', 'GFP', '1', 24)}_tophat.tif": None})
    rgb, drawn = ask(opened(qtbot, root), **AS_IS, outlines=False)
    np.testing.assert_array_equal(rgb, gray(raw_of("A01", "GFP", "1", 24.0)))
    assert drawn["image"]["stage"] == "raw"
    assert drawn["notes"] == ["This is the raw image: the run saved no corrected one for this field."]


# ── size and brightness ──────────────────────────────────────────────────────
@pytest.mark.parametrize(("max_px", "size", "scale"), [(100, [100, 67], 0.6944), (143, [143, 95], 0.9931),
                                                       (800, [720, 480], 5.0)])
def test_the_picture_fits_max_px_and_keeps_every_outline(ctx, max_px, size, scale):
    rgb, drawn = ask(ctx, **PLAIN, max_px=max_px)
    assert [rgb.shape[1], rgb.shape[0]] == size == drawn["picture"]["size_px"]
    assert drawn["picture"]["picture_px_per_image_px"] == scale
    assert drawn["picture"]["um_per_picture_px"] == pytest.approx(0.65 / scale, rel=1e-3)
    (cell3, cell4) = drawn["outlines"]["excluded_cells"]
    assert (cell3["x"], cell3["y"]) == (round(103 * size[0] / 144), round(60 * size[0] / 144))
    top = round(50 * size[0] / 144) + (2 if max_px == 800 else 0)
    # The whole top edge of cell 3, one image pixel high, is still there after shrinking.
    row = max((rgb[r, :] == TURQUOISE).all(axis=-1).sum() for r in range(top - 2, top + 3))
    assert row >= int(26 * size[0] / 144)


def test_a_cell_smaller_than_a_picture_pixel_is_still_marked(qtbot, tmp_path):
    root = build_field_image_dataset(tmp_path / "p")
    big = np.zeros((960, 1440), np.int32)
    big[501:503, 701:703], big[100:300, 100:300] = 2, 1
    edit_archive(root / "out" / "A01_out.zip", {f"{name_of('A01', 'DAPI', '1', 24)}_labels.tif": tif(big),
                                                f"{name_of('A01', 'GFP', '1', 24)}_tophat.tif": tif(np.arange(960 * 1440, dtype=np.float32).reshape(960, 1440))})
    rgb, _drawn = ask(opened(qtbot, root), **PLAIN, max_px=100)
    assert (rgb[33:37, 47:51] == RED).all(axis=-1).any()


def test_a_window_that_is_asked_for_is_the_one_drawn(ctx):
    rgb, drawn = ask(ctx, **AS_IS, outlines=False, window_low=50.5, window_high=200)
    np.testing.assert_array_equal(rgb, gray(corrected_of("A01", "GFP", "1", 24.0), 50.5, 200))
    window = drawn["window"]
    assert (window["low"], window["high"], window["chosen_by"]) == (50.5, 200.0, "the request")
    _rgb, half = ask(ctx, **AS_IS, window_high=200)
    assert (half["window"]["low"], half["window"]["high"]) == (corrected_of("A01", "GFP", "1", 24.0).min(), 200.0)


def test_a_window_a_few_pixels_set_says_which_would_show_the_rest(qtbot, tmp_path):
    root, image = build_field_image_dataset(tmp_path / "p"), corrected_of("A01", "GFP", "1", 24.0)
    image[0, 0] = 60000
    edit_archive(root / "out" / "A01_out.zip", {f"{name_of('A01', 'GFP', '1', 24)}_tophat.tif": tif(image)})
    ctx = opened(qtbot, root)
    _rgb, drawn = ask(ctx, **AS_IS)
    bright = float(np.percentile(image, 99.5))
    assert drawn["window"]["image_99.5_percentile"] == pytest.approx(bright)
    assert len(drawn["notes"]) == 1 and f"below {bright:.6g}. Ask again with window_high near that" in drawn["notes"][0]
    assert ask(ctx, **AS_IS, window_high=bright)[1]["notes"] == []
    assert ask(ctx, **AS_IS, window_high=60000)[1]["notes"] == [], "chosen, so not a few pixels' doing"
    assert ask(ctx, **AS_IS, window_low=10)[1]["notes"] == drawn["notes"], "the pixels still set the high end"


def test_an_image_of_one_value_is_black_and_says_so(qtbot, tmp_path):
    root = build_field_image_dataset(tmp_path / "p")
    edit_archive(root / "out" / "A01_out.zip", {f"{name_of('A01', 'GFP', '1', 24)}_tophat.tif": tif(np.full(SHAPE, 7, np.uint16))})
    rgb, drawn = ask(opened(qtbot, root), **AS_IS, outlines=False)
    assert not rgb.any() and drawn["notes"] == ["Every pixel of this image is 7, so the picture is black."]


def test_an_image_with_no_number_in_it_is_refused(qtbot, tmp_path):
    root = build_field_image_dataset(tmp_path / "p")
    edit_archive(root / "out" / "A01_out.zip",
                 {f"{name_of('A01', 'GFP', '1', 24)}_tophat.tif": tif(np.full(SHAPE, np.nan, np.float32))})
    assert "holds no picture. File: " in str(refusal(opened(qtbot, root), **AS_IS))


def test_a_shrunk_image_is_averaged_and_a_ring_past_the_edge_does_not_come_back_on_the_other_side():
    from review.features.agent._field_picture import compose

    stripes = np.zeros((40, 40), np.uint8)
    stripes[:, ::2] = 200
    assert (compose(stripes, (20, 20)) == 100).all()
    ringed = compose(np.zeros((40, 40), np.uint8), (40, 40), rings=[(0, 20, 8, RED)])
    assert (ringed == RED).all(axis=-1)[:, :12].any() and not ringed[:, 12:].any()


# ── the table against the label map ──────────────────────────────────────────
def test_a_cell_in_only_one_of_the_table_and_the_label_map_is_named(qtbot, tmp_path):
    root, labels = build_field_image_dataset(tmp_path / "p"), labels_of("1")
    labels[labels == 1] = 0
    labels[40:50, 5:15] = 77
    edit_archive(root / "out" / "A01_out.zip", {f"{name_of('A01', 'DAPI', '1', 24)}_labels.tif": tif(labels)})
    rgb, drawn = ask(opened(qtbot, root), **AS_IS)
    cells = drawn["outlines"]
    assert cells["measured_but_not_in_the_label_map"] == {"cells": 1, "ids": [1]}
    assert cells["in_the_label_map_but_not_measured"] == {"cells": 1, "ids": [77]}
    assert cells["drawn"] == {"cells": 4, "included": 2, "excluded": 1, "not_in_the_table": 1}
    assert tuple(rgb[40, 10]) == YELLOW and tuple(rgb[45, 5]) == YELLOW
    assert not (rgb[10:30, 20:39] == RED).all(axis=-1).any()


@pytest.mark.parametrize("outlines", [True, False])
def test_a_missing_label_map_is_never_a_picture_without_outlines(qtbot, tmp_path, outlines):
    root = build_field_image_dataset(tmp_path / "p")
    edit_archive(root / "out" / "A01_out.zip", {f"{name_of('A01', 'DAPI', '1', 24)}_labels.tif": None})
    ctx = opened(qtbot, root)
    if outlines:
        said = str(refusal(ctx, **AS_IS))
        assert said.startswith("There is no label map of well A01, field 1, 24 h, so its cells cannot be outlined (4 are in the table).")
        assert str(root / "out") in said and "outlines=false" in said
        assert ask(ctx, **{**AS_IS, "fov": "2"})[1]["outlines"]["drawn"]["cells"] == 2
    else:
        assert ask(ctx, **AS_IS, outlines=False)[1]["outlines"] is None


def test_a_damaged_file_is_refused_by_name(qtbot, tmp_path):
    root = build_field_image_dataset(tmp_path / "p")
    image, labels = f"{name_of('A01', 'GFP', '1', 24)}_tophat.tif", f"{name_of('A01', 'DAPI', '2', 24)}_labels.tif"
    edit_archive(root / "out" / "A01_out.zip", {image: b"II*\0 not a picture", labels: tif(labels_of("2"))[:200]})
    ctx = opened(qtbot, root)
    said = str(refusal(ctx, **AS_IS))
    assert said.startswith("The gfp image of well A01, field 1, 24 h could not be read: ") and image in said
    said = str(refusal(ctx, **{**AS_IS, "fov": "2"}))
    assert said.startswith("The label map of well A01, field 2, 24 h could not be read") and labels in said
    assert ask(ctx, **{**AS_IS, "fov": "2"}, outlines=False)[1]["outlines"] is None


def test_a_label_map_of_another_size_is_not_drawn_in_the_wrong_place(qtbot, tmp_path):
    root = build_field_image_dataset(tmp_path / "p")
    edit_archive(root / "out" / "A01_out.zip", {f"{name_of('A01', 'DAPI', '1', 24)}_labels.tif": tif(labels_of("1")[:90, :140])})
    assert "is 140 x 90 pixels and its image 144 x 96" in str(refusal(opened(qtbot, root), **AS_IS))


# ── what does not exist ──────────────────────────────────────────────────────
@pytest.mark.parametrize(("asked", "said", "available"), [
    ({"well": "C03"}, "Unknown well 'C03'. Available: A01, B02.", ["A01", "B02"]),
    ({"fov": "7"}, "Unknown field of A01 '7'. Available: 1, 2.", ["1", "2"]),
    ({"timepoint_h": 30}, "Unknown timepoint of A01 30.0. Available: 24.0, 48.0.", [24.0, 48.0]),
    ({"channel": "rfp"}, "Unknown channel 'rfp'. Available: dapi, gfp.", ["dapi", "gfp"]),
    ({"max_px": 99}, "max_px must be from 100 to 2000, not 99.", None),
    ({"max_px": 2001}, "max_px must be from 100 to 2000, not 2001.", None),
    ({"plane": 2}, F.NO_PLANES, None),
    ({"projection": "max"}, F.NO_PLANES, None),
    ({"plane": 1, "projection": "max"}, "Ask for one plane or for a projection of the planes, not both.", None),
    ({"window_low": 300, "window_high": 200}, "The brightness window must rise, and 300 to 200 does not. This image's values "
                                              "run from 47 to 974.", None),
], ids=str)
def test_what_cannot_be_drawn_is_refused_with_what_can(ctx, asked, said, available):
    refused = refusal(ctx, **{**PLAIN, **asked})
    assert (str(refused), refused.available) == (said, available)


def test_a_ratio_has_no_image(ctx):
    from review.domain.ratio_models import RatioMetric

    ratio = RatioMetric("GFP/DAPI", "gfp", "mean_intensity", "dapi", "mean_intensity")
    ctx.state.channel.ratio_metrics.append(ratio)
    assert "is calculated from the measurements and has no image of its own. Available: dapi, gfp." in str(
        refusal(ctx, **{**PLAIN, "channel": ratio.key()}))
    assert "has no image of its own" in str(refusal(ctx, **{**PLAIN, "channel": ratio.key().upper()}))


def test_a_field_with_no_image_in_this_channel_names_the_ones_there_are(qtbot, tmp_path):
    root, name = build_field_image_dataset(tmp_path / "p"), name_of("A01", "GFP", "1", 24)
    edit_archive(root / "out" / "A01_out.zip", {f"{name}_tophat.tif": None})
    edit_archive(root / "in" / "A01.zip", {f"{name}.tif": None})
    refused = refusal(opened(qtbot, root), **PLAIN)
    assert str(refused).startswith("There is no gfp image of well A01, field 1, 24 h. gfp images of A01: field 1 at timepoint 48h,")
    assert f"Searched {root / 'in'} and {root / 'out'}." in str(refused)
    assert refused.available == ["field 1 at timepoint 48h", "field 2 at timepoint 24h", "field 2 at timepoint 48h"]


def test_a_field_in_which_no_cell_was_found_can_be_looked_at(qtbot, tmp_path):
    import pandas as pd

    root, table = build_field_image_dataset(tmp_path / "p"), tmp_path / "p" / "out" / "measurements_A01.csv"
    rows = pd.read_csv(table)
    rows[(rows["fov"] != 2) & (rows["timepoint_hours"] != 48)].to_csv(table, index=False)
    edit_archive(root / "out" / "A01_out.zip", {f"{name_of('A01', 'DAPI', '2', 48)}_labels.tif": tif(np.zeros(SHAPE, np.int32))})
    _rgb, drawn = ask(opened(qtbot, root), **{**PLAIN, "fov": "2", "timepoint_h": 48})
    assert drawn["outlines"]["drawn"]["cells"] == drawn["outlines"]["table"]["cells"] == 0


def test_an_image_list_cut_short_is_said(ctx, monkeypatch):
    from review.data import frame_load

    real = frame_load.load_well_channel

    def short(*args, partial_scans=None, **kwargs):
        partial_scans.add(((args[2], args[3], "raw"), "the archive ends early"))
        return real(*args, partial_scans=partial_scans, **kwargs)
    monkeypatch.setattr(frame_load, "load_well_channel", short)
    assert ask(ctx, **PLAIN)[1]["notes"] == ["The list of image files of A01 is incomplete: the archive ends early."]


# ── the time ─────────────────────────────────────────────────────────────────
def test_a_corrected_time_is_stated_and_the_files_own_is_asked_for(ctx):
    ctx.state.plot.time_scale, ctx.state.plot.time_offset = 0.5, 6.0
    rgb, drawn = ask(ctx, **AS_IS, outlines=False)
    np.testing.assert_array_equal(rgb, gray(corrected_of("A01", "GFP", "1", 24.0)))
    assert drawn["timepoint_h"] == 24.0 and drawn["corrected_time"] == {"hours": 18.0, "is": "filename value × 0.5 + 6"}
    assert refusal(ctx, **{**PLAIN, "timepoint_h": 18}).available == [24.0, 48.0]


def test_a_timepoint_whose_name_is_not_its_hours(qtbot, tmp_path):
    """The table says that ``24h`` in a file's name is hour 5."""
    import pandas as pd

    root = build_field_image_dataset(tmp_path / "p")
    for table in (root / "out").glob("measurements_*.csv"):
        rows = pd.read_csv(table)
        rows["timepoint_hours"] = rows["timepoint_hours"].map({24.0: 5.0, 48.0: 24.0})
        rows.to_csv(table, index=False)
    ctx = opened(qtbot, root)
    rgb, drawn = ask(ctx, **{**AS_IS, "timepoint_h": 5}, outlines=False)
    np.testing.assert_array_equal(rgb, gray(corrected_of("A01", "GFP", "1", 24.0)))
    assert refusal(ctx, **{**PLAIN, "timepoint_h": 48}).available == [5.0, 24.0]
    assert ask(ctx, **{**AS_IS, "timepoint_h": 24})[1]["image"]["member"].endswith("48h_tophat.tif")


def test_two_files_that_would_share_an_hour_are_one_timepoint_the_tables(qtbot, tmp_path):
    """``48h`` is hour 24 in the table, and ``24h``, whose field held no cell, is in no row."""
    import pandas as pd

    root = build_field_image_dataset(tmp_path / "p")
    for table in (root / "out").glob("measurements_*.csv"):
        rows = pd.read_csv(table)
        rows = rows[rows["timepoint_hours"] == 48.0].assign(timepoint_hours=24.0)
        rows.to_csv(table, index=False)
    ctx = opened(qtbot, root)
    assert ask(ctx, **PLAIN)[1]["image"]["member"].endswith("48h_tophat.tif")
    assert refusal(ctx, **{**PLAIN, "timepoint_h": 48}).available == [24.0]


# ── kinds of dataset ─────────────────────────────────────────────────────────
def test_a_label_free_run_is_drawn_on_its_own_phase_channel(qtbot, tmp_path):
    ctx = opened(qtbot, build_field_image_dataset(tmp_path / "p", phase="GFP"))
    rgb, drawn = ask(ctx, **AS_IS)
    assert tuple(rgb[15, 20]) == RED
    outside = ~(rgb == RED).all(axis=-1) & ~(rgb == TURQUOISE).all(axis=-1)
    np.testing.assert_array_equal(rgb[outside], gray(raw_of("A01", "GFP", "1", 24.0))[outside])
    # Never corrected, so the raw image is not a stand-in for a missing one.
    assert (drawn["image"]["stage"], drawn["notes"]) == ("raw", [])


@pytest.mark.parametrize(("handling", "shown", "peak"), [
    ("max", "As measured · max of 5 planes", 50), ("mean", "As measured · mean of 5 planes", 30),
    ("plane", "As measured · plane 3 of 5", 30), ("best_focus", "As measured · best-focus plane 5 of 5", 50)])
def test_a_stack_is_shown_as_it_was_measured(qtbot, tmp_path, handling, shown, peak):
    from tests._page_datasets import image_plate

    ctx = opened(qtbot, image_plate(tmp_path / "p", planes=5, handling=handling))
    asked = {"well": "A01", "fov": "F001", "timepoint_h": 0, "channel": "gfp"}
    _rgb, drawn = ask(ctx, **asked)
    assert drawn["z"] == {"shown": shown, "planes_in_the_file": [1, 2, 3, 4, 5]}
    assert (drawn["window"]["high"], drawn["image"]["stage"]) == (peak, "corrected")
    assert drawn["outlines"]["drawn"]["cells"] == 2 and "dashed_because" not in drawn["outlines"]
    # The same from the raw file, whose first page is another plane.
    _rgb, raw = ask(ctx, **asked, stage="raw")
    assert (raw["window"]["high"], raw["image"]["stage"]) == (peak, "raw")


def test_a_plane_or_projection_that_was_not_measured_is_looked_at_in_the_raw_stack(qtbot, tmp_path):
    from tests._page_datasets import image_plate

    ctx = opened(qtbot, image_plate(tmp_path / "p", planes=5, handling="max"))
    asked = {"well": "A01", "fov": "F001", "timepoint_h": 0, "channel": "gfp"}
    solid = (ask(ctx, **asked)[0] == RED).all(axis=-1).sum()
    rgb, drawn = ask(ctx, **asked, plane=2)
    assert (drawn["window"]["high"], drawn["z"]["shown"]) == (20, "Plane 2 of 5 · measured on max projection")
    assert drawn["image"]["stage"] == "raw" and drawn["notes"] == ["This is the raw image. Corrected images exist only as measured."]
    assert 0.3 * solid < (rgb == RED).all(axis=-1).sum() < 0.7 * solid, "dashed, as the app draws them"
    assert drawn["outlines"]["dashed_because"].startswith("This is not the image as measured")
    assert ask(ctx, **asked, projection="mean")[1]["window"]["high"] == 30
    assert ask(ctx, **asked, projection="max", stage="raw")[1]["notes"] == []
    assert refusal(ctx, **asked, plane=6).available == [1, 2, 3, 4, 5]


def test_a_plane_the_run_did_not_measure_has_no_outlines_and_says_why(qtbot, tmp_path):
    from tests._page_datasets import image_plate

    root = image_plate(tmp_path / "p", planes=5, handling="best_focus")
    ctx, asked = opened(qtbot, root), {"well": "A01", "fov": "F001", "timepoint_h": 0, "channel": "gfp"}
    rgb, drawn = ask(ctx, **asked, plane=2)
    cells = drawn["outlines"]
    assert not (rgb == RED).all(axis=-1).any() and F.UNMEASURED in drawn["notes"]
    assert (cells["drawn"]["cells"], cells["table"]["cells"]) == (0, 2)
    assert cells["measured_but_not_in_the_label_map"] is None and cells["in_the_label_map_but_not_measured"] is None
    assert ask(ctx, **asked, plane=5)[1]["outlines"]["drawn"]["cells"] == 2


def test_planes_need_the_input_images_and_the_measured_image_does_not(qtbot, tmp_path):
    from tests._page_datasets import image_plate

    root = image_plate(tmp_path / "p", planes=5, handling="max")
    for archive in (root / "in").iterdir():
        archive.unlink()
    ctx, asked = opened(qtbot, root), {"well": "A01", "fov": "F001", "timepoint_h": 0, "channel": "gfp"}
    assert str(refusal(ctx, **asked, plane=2)) == F.NEEDS_INPUT
    assert ask(ctx, **asked)[1]["window"]["high"] == 50


def test_a_best_focus_field_whose_plane_was_not_recorded_is_not_guessed(qtbot, tmp_path):
    from tests._page_datasets import image_plate

    root = image_plate(tmp_path / "p", planes=5, handling="best_focus")
    info = json.loads((root / "out" / "pipeline_info.json").read_text())
    del info["field_quality"]
    (root / "out" / "pipeline_info.json").write_text(json.dumps(info))
    ctx, asked = opened(qtbot, root), {"well": "A01", "fov": "F001", "timepoint_h": 0, "channel": "gfp"}
    assert "Name a plane to see it: this file has 5." in str(refusal(ctx, **asked, stage="raw"))
    assert ask(ctx, **asked)[1]["window"]["high"] == 50, "the saved image is the measured one"


@pytest.fixture(scope="module")
def volume(tmp_path_factory):
    """A whole-volume run whose files hold planes 1, 3, 4, 6 and 9 of 9 (an uneven cut)."""
    from tests.fixtures.tracked_dataset import build_tracked_dataset

    return build_tracked_dataset(tmp_path_factory.mktemp("volume") / "v", wells=("A01",), n_timepoints=3, with_images=True,
                                 pixel_size_um=0.5, z_step_um=1.0, depth=5, plane_indices=(0, 2, 3, 5, 8)).root


VOLUME = {"well": "A01", "fov": "1", "timepoint_h": 0.5, "channel": "gfp"}


def test_a_whole_volume_opens_on_its_middle_plane_and_moves_nothing_on_the_page(qtbot, volume):
    ctx = opened(qtbot, volume)
    before = ctx.state.image_view.z_view
    _rgb, drawn = ask(ctx, **VOLUME)
    assert drawn["z"] == {"shown": "Plane 4 of 9 · measured as a whole volume", "planes_in_the_file": [1, 3, 4, 6, 9]}
    assert drawn["image"]["stage"] == "corrected" and drawn["outlines"]["drawn"]["cells"] == 4
    assert "on_other_planes_only" not in drawn["outlines"] and ctx.state.image_view.z_view == before


def test_a_plane_of_a_volume_is_found_by_its_number_and_has_its_own_cells(qtbot, volume):
    ctx = opened(qtbot, volume)
    by_plane = {p: ask(ctx, **VOLUME, plane=p)[1] for p in (1, 3, 4, 6, 9)}
    # Each stored plane is 10 brighter than the one before it.
    assert np.diff([d["window"]["low"] for d in by_plane.values()]).tolist() == [10, 10, 10, 10]
    cells = {p: (d["outlines"]["drawn"]["cells"], d["outlines"].get("on_other_planes_only", 0)) for p, d in by_plane.items()}
    # At the second timepoint cell 1 is on stored planes 1 to 3, cell 2 on 2 to 4, and 7 and 8 on 3 to 5.
    assert cells == {1: (1, 3), 3: (2, 2), 4: (4, 0), 6: (3, 1), 9: (2, 2)}
    assert all(d["outlines"]["measured_but_not_in_the_label_map"]["cells"] == 0 for d in by_plane.values())
    assert refusal(ctx, **VOLUME, plane=2).available == [1, 3, 4, 6, 9]


def test_a_projection_of_a_volume_outlines_each_cells_whole_extent_in_its_own_color(qtbot, volume):
    ctx = opened(qtbot, volume, gfp=112.0)      # cells 1 and 2 are at 111 and 112, 7 and 8 above
    rgb, drawn = ask(ctx, **VOLUME, projection="max", max_px=100)
    cells = drawn["outlines"]
    assert cells["drawn"]["cells"] == 4 and cells["drawn"]["excluded"] == cells["table"]["excluded"] > 0
    assert cells["dashed_because"].startswith("This is a projection")
    assert (rgb == RED).all(axis=-1).any() and (rgb == TURQUOISE).all(axis=-1).any()
    assert drawn["image"]["stage"] == "corrected"


def test_a_volume_plane_the_run_left_out_is_the_raw_one(qtbot, tmp_path):
    from tests.fixtures.tracked_dataset import build_tracked_dataset

    root = build_tracked_dataset(tmp_path / "v", wells=("A01",), n_timepoints=2, with_images=True, depth=5).root
    info = json.loads((root / "out" / "pipeline_info.json").read_text())
    info["z"]["plane_indices"] = [1, 2, 3]
    (root / "out" / "pipeline_info.json").write_text(json.dumps(info))
    ctx = opened(qtbot, root)
    _rgb, drawn = ask(ctx, **VOLUME, plane=5)
    assert drawn["image"]["stage"] == "raw" and F.UNMEASURED in drawn["notes"] and drawn["outlines"]["drawn"]["cells"] == 0
    assert ask(ctx, **VOLUME, plane=4)[1]["image"]["stage"] == "corrected"


@pytest.mark.parametrize("depth", [None, 5])
def test_the_saved_corrections_of_a_tracked_dataset_are_the_cells_that_are_drawn(qtbot, tmp_path, depth):
    from pipeline import track_tables
    mask_edits = pytest.importorskip("review.persistence.mask_edits", reason="the Tracking feature is not in this build")
    from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset

    root = build_tracked_dataset(tmp_path / "t", wells=("A01",), n_timepoints=2, with_images=True, depth=depth).root
    _rgb, plain = ask(opened(qtbot, root), **VOLUME)
    assert plain["outlines"]["drawn"]["cells"] == 4 and plain["notes"] == []
    token = "00h30m"
    made_on = track_tables.frame_checksums(root / "out" / "A01_out.zip", schema=SCHEMA, sep=SEPARATOR)[("001", token)]
    mask_edits.append_ops(root / "out", "A01", [{"op": "delete", "fov": "001", "timepoint": token, "label": 2,
                                                 "frames": {token: made_on}, "source": "all-well", "batch": "b1"}])
    ctx = opened(qtbot, root)
    _rgb, edited = ask(ctx, **VOLUME)
    assert edited["outlines"]["drawn"]["cells"] == 3 and len(edited["notes"]) == 1 and "edited" in edited["notes"][0]
    assert edited["outlines"]["in_the_label_map_but_not_measured"]["cells"] == 0
    assert ask(ctx, **{**VOLUME, "timepoint_h": 0})[1]["outlines"]["drawn"]["cells"] == 4


def test_a_correction_drawn_on_one_plane_of_a_volume_is_on_that_plane(qtbot, tmp_path):
    from pipeline import track_tables
    mask_edits = pytest.importorskip("review.persistence.mask_edits", reason="the Tracking feature is not in this build")
    from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset

    root = build_tracked_dataset(tmp_path / "t", wells=("A01",), n_timepoints=2, with_images=True, depth=5,
                                 plane_indices=(0, 2, 3, 5, 8)).root
    token = "00h30m"
    made_on = track_tables.frame_checksums(root / "out" / "A01_out.zip", schema=SCHEMA, sep=SEPARATOR)[("001", token)]
    mask_edits.append_ops(root / "out", "A01", [{
        "op": "paint", "fov": "001", "timepoint": token, "label": 30, "plane_index": 3, "rle": [4 * 64 + 4, 2],
        "frames": {token: made_on}, "source": "all-well", "batch": "b1"}])
    ctx = opened(qtbot, root)
    cells = {p: ask(ctx, **VOLUME, plane=p)[1]["outlines"]["drawn"]["cells"] for p in (3, 4, 6)}
    assert cells == {3: 2, 4: 5, 6: 3}


# ── nanowells ────────────────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def nanowells(tmp_path_factory):
    from tests.fixtures.nanowell_dataset import build_nanowell_dataset

    return build_nanowell_dataset(tmp_path_factory.mktemp("nanowells") / "n")


def test_a_nanowell_tile_has_points_and_rings_and_says_so(qtbot, nanowells):
    from tests.fixtures.nanowell_dataset import PX_UM

    ctx = opened(qtbot, nanowells, gfp=25.0)        # GFP is 10, 20, 30, 40 and 50 in the five nanowells
    asked = {"well": "A01", "fov": "F0", "timepoint_h": 24, "channel": "gfp"}
    rgb, drawn = ask(ctx, **asked, max_px=640)
    cells = drawn["outlines"]
    assert cells["drawn"] == {"cells": 14, "included": 9, "excluded": 5, "not_in_the_table": 0}
    assert cells["nanowells"] == 5 and cells["measured_without_a_position"] == {"cells": 0, "ids": []}
    assert F.NANOWELL_POINTS in drawn["notes"] and "label_map" not in cells

    def at(x_um, y_um):
        return tuple(rgb[round(y_um / PX_UM * 10), round(x_um / PX_UM * 10)])
    assert at(100, 100) == TURQUOISE and at(120, 100) == TURQUOISE and at(80, 120) == RED and at(80, 100) == RED
    ring = tuple(bytes.fromhex(cells["colors"]["nanowell"][1:]))
    assert at(100 + 8.1, 100) == ring
    assert ask(ctx, **{**asked, "channel": "phase"})[1]["outlines"]["drawn"]["cells"] == 14


@pytest.mark.parametrize("outlines", [True, False])
def test_a_nanowell_tile_says_which_nanowells_it_shows_and_where(qtbot, tmp_path, outlines):
    from tests.fixtures import nanowell_address_dataset as painted

    ctx = opened(qtbot, painted.build(tmp_path))
    asked = {"well": "A01", "timepoint_h": 0, "channel": "gfp", "outlines": outlines, "max_px": 160}
    for tile, sites in (("F1", [painted.OTHER_TILE, painted.FAR]), ("F0", [painted.INSIDE, painted.SEAM, painted.CORNER])):
        shown = ask(ctx, **asked, fov=tile)[1]["nanowells_shown"]
        found = {(n["q"], n["r"]): (n["x"], n["y"]) for n in shown["listed"]}
        # A nanowell on both tiles is listed on the one it was measured on. A picture pixel is half an image pixel, 1 µm.
        assert {k: v for k, v in found.items() if not 3 <= k[0] <= 11} == {
            (s.q, s.r): (pytest.approx(s.x - painted.TILES[tile], abs=1), pytest.approx(s.y, abs=1)) for s in sites}
        assert (shown["nanowells"], shown["without_an_address"], shown["not_listed"]) == (len(found), 0, 0)
    late = ask(ctx, **{**asked, "timepoint_h": 48}, fov="F1")[1]["nanowells_shown"]
    assert (late["nanowells"], late["without_an_address"], late["listed"]) == (2, 2, [])


@pytest.mark.parametrize("scale", [1, 3, 5])       # at an odd one half a picture pixel moves a dot by one
def test_a_nanowells_cells_and_rim_are_drawn_on_the_pixels_they_are_on(qtbot, tmp_path, scale):
    """Each painted cell is one bright pixel of the tile, so its dot must be about that pixel's own square, and the rim about
    the painted disk. Wrong implementation: a place in micrometers over the pixel size taken for a pixel index."""
    from tests.fixtures import nanowell_address_dataset as painted

    ctx = opened(qtbot, painted.build(tmp_path))
    rgb, drawn = ask(ctx, well="A01", fov="F0", timepoint_h=0, channel="gfp", max_px=max(100, 80 * scale))
    first, last = (painted.cell_pixels(painted.INSIDE, "F0", 6)[k] for k in (0, 4))
    red = (rgb == RED).all(axis=-1)
    rows, cols = np.nonzero(red[20 * scale:(first[1] + 1) * scale, :45 * scale])       # down to the first row of its cells
    # A dot reaches two picture pixels past its middle, which is in the cell's square: at five to one, exactly its middle.
    middle = scale // 2
    assert (cols.min(), cols.max()) == (first[0] * scale + middle - 2, last[0] * scale + middle + 2)
    assert rows.min() + 20 * scale == first[1] * scale + middle - 2
    ring = tuple(bytes.fromhex(drawn["outlines"]["colors"]["nanowell"][1:]))
    rim = (rgb == ring).all(axis=-1)
    across, down = rim[29 * scale:31 * scale, :42 * scale], rim[:42 * scale, 29 * scale:31 * scale]     # through its middle alone
    # Two pixels wide outside a radius of 8, about image pixel 29.5 in both directions: its outer edge ends on half a pixel.
    edge = 30 * scale - 0.5 + 8 * scale + 1
    assert (np.nonzero(across)[1].max(), np.nonzero(down)[0].max()) == (int(edge), int(edge))


def test_a_long_list_of_nanowells_is_cut_and_says_so(qtbot, nanowells, monkeypatch):
    monkeypatch.setattr(F, "MAX_NANOWELLS_LISTED", 2)
    shown = ask(opened(qtbot, nanowells), well="A01", fov="F0", timepoint_h=24, channel="gfp")[1]["nanowells_shown"]
    assert [(n["q"], n["r"]) for n in shown["listed"]] == [(0, 0), (1, 0)] and (shown["nanowells"], shown["not_listed"]) == (5, 3)


def test_a_field_of_no_nanowell_plate_has_none(ctx):
    assert ask(ctx, **PLAIN)[1]["nanowells_shown"] is None


def test_a_nanowell_tile_named_with_leading_zeros_has_its_cells(qtbot, tmp_path):
    from tests.fixtures.nanowell_dataset import build_nanowell_dataset

    ctx = opened(qtbot, build_nanowell_dataset(tmp_path / "n", tile="001"))
    _rgb, drawn = ask(ctx, well="A01", fov="001", timepoint_h=24, channel="gfp")
    assert (drawn["fov"], drawn["outlines"]["drawn"]["cells"], drawn["outlines"]["nanowells"]) == ("1", 14, 5)


def test_a_nanowell_tile_whose_place_is_not_recorded_is_refused(qtbot, tmp_path):
    from tests.fixtures.nanowell_dataset import build_nanowell_dataset

    root = build_nanowell_dataset(tmp_path / "n")
    grid = root / "out" / "nanowells" / "A01_grid.json"
    block = json.loads(grid.read_text())
    block["timepoints"]["24h"]["tiles"] = []
    grid.write_text(json.dumps(block))
    ctx, asked = opened(qtbot, root), {"well": "A01", "fov": "F0", "timepoint_h": 24, "channel": "gfp"}
    said = str(refusal(ctx, **asked))
    assert "the grid record does not place this tile" in said and "outlines=false" in said
    drawn = ask(ctx, **asked, outlines=False)[1]
    assert drawn["outlines"] is None and drawn["nanowells_shown"]["nanowells"] is None
    assert "does not place this tile" in drawn["nanowells_shown"]["is"]


def test_a_build_without_the_segmentation_page_says_so(ctx, monkeypatch):
    real = type(ctx.features).get
    monkeypatch.setattr(type(ctx.features), "get", lambda self, name: None if name == "Segmentation" else real(self, name))
    assert "it has no Segmentation page" in str(refusal(ctx, **PLAIN))
