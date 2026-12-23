"""What ``agent.nanowell_image`` draws, states and refuses (``review/features/nanowell/_agent_crop.py``).

The plate is painted (``tests/fixtures/nanowell_address_dataset.py``): each nanowell has its own brightness in each channel,
well, tile and timepoint, so the pixels say which one a panel is of. Where a panel's image starts in its tile is written
out here, in :data:`CUT`. The real worker process is ``tests/test_agent_nanowells_app.py``.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import zipfile

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("PySide6")

from agent.protocol import NanowellImage, Refused, encode_result, read_params  # noqa: E402
from tests.fixtures import nanowell_address_dataset as painted  # noqa: E402
from tests.fixtures.nanowell_address_dataset import (  # noqa: E402
    CORNER, FAR, INSIDE, OTHER_TILE, SEAM, SITES, TIMES, WHY, cell_pixels, tile_image)
from tests.test_agent_field_image import opened  # noqa: E402

RED, TURQUOISE, BLUE, WHITE = (255, 64, 64), (0, 255, 221), (107, 138, 253), (255, 255, 255)
#: A crop is 1.4 radii (11.2 pixels) about the nanowell's middle, in whole pixels: 24 each way. The column and row of its
#: tile it starts at, which for one at an edge is outside the tile.
CUT = {INSIDE: (18, 18), SEAM: (58, 18), OTHER_TILE: (38, 18), CORNER: (-4, -2), FAR: (53, 33)}
SIDE, TIMES_LARGER = 24, 5
#: The address of each in a request.
AT = {site: {"q": site.q, "r": site.r} for site in SITES}


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return painted.build(tmp_path_factory.mktemp("addresses"))


@pytest.fixture
def copy(plate, tmp_path):
    return shutil.copytree(plate, tmp_path / "copy")


@pytest.fixture
def ctx(qtbot, plate):
    return opened(qtbot, plate)


def ask(ctx, *sites, well="A01", **asked) -> tuple[np.ndarray, dict]:
    """The picture and what was drawn, through the registry and the wire format."""
    params = {"nanowells": [{"well": well, **AT[s]} for s in sites], "channel": "phase", "panel_px": SIDE * TIMES_LARGER, **asked}
    answer = json.loads(encode_result(1, ctx.features.query("agent.nanowell_image", ctx, read_params(NanowellImage, params))))
    assert set(answer["result"]) == {"png", "drawn"}
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(answer["result"]["png"])))), answer["result"]["drawn"]


def refused(ctx, *sites, **asked) -> str:
    with pytest.raises(Refused) as caught:
        ask(ctx, *sites, **asked)
    return str(caught.value)


def panel(rgb, timepoint: dict) -> np.ndarray:
    x, y, wide = timepoint["panel"]["x"], timepoint["panel"]["y"], SIDE * TIMES_LARGER
    return rgb[y:y + wide, x:x + wide]


def cut(site, tp, channel="PHASE", well="A01") -> tuple[np.ndarray, np.ndarray]:
    """The square of the painted tile around *site*, and which of its pixels the tile has."""
    left, top = CUT[site]
    tile = np.pad(tile_image(channel, well, site.tile, tp).astype(float), SIDE, constant_values=np.nan)
    square = tile[top + SIDE:top + 2 * SIDE, left + SIDE:left + 2 * SIDE]
    return square, np.isfinite(square)


def gray(square: np.ndarray, imaged: np.ndarray, low: float, high: float) -> np.ndarray:
    one = (np.clip((np.nan_to_num(square) - low) / (high - low), 0, 1).astype(np.float32) * 255).astype(np.uint8)
    rgb = np.where(imaged[..., None], np.stack([one] * 3, axis=-1), 255)
    return rgb.repeat(TIMES_LARGER, axis=0).repeat(TIMES_LARGER, axis=1)


def times_of(drawn: dict) -> list[dict]:
    (one,) = drawn["nanowells"]
    return one["timepoints"]


# ── which nanowell, when, and in what ────────────────────────────────────────
@pytest.mark.parametrize("well", ["A01", "A02"])
@pytest.mark.parametrize("channel", ["phase", "gfp"])
@pytest.mark.parametrize("site", [INSIDE, SEAM, OTHER_TILE, CORNER, FAR], ids=["inside", "seam", "other tile", "corner", "far"])
def test_a_panel_is_the_nanowell_asked_for_and_no_other(ctx, site, channel, well):
    rgb, drawn = ask(ctx, site, well=well, channel=channel, timepoints_h=[0], marks=False, window_low=0, window_high=10_000)
    (at,) = times_of(drawn)
    want = gray(*cut(site, "0h", channel.upper(), well), 0, 10_000)
    np.testing.assert_allclose(panel(rgb, at).astype(int), want, atol=1)
    assert (drawn["nanowells"][0]["name"], drawn["image_of"]) == (f"{well} · nanowell {site.q},{site.r}",
                                                                  {"phase": "phase", "gfp": "GFP"}[channel])
    assert at["picture"]["cut_off_at"] == {SEAM: ["right"], CORNER: ["left", "top"]}.get(site, [])
    assert (at["tile"], at["on_a_seam"], "seam" in at) == (site.tile, site.fused, site.fused)


def test_a_strip_is_every_timepoint_in_order_in_one_window(ctx):
    rgb, drawn = ask(ctx, INSIDE, marks=False)
    squares = {tp: cut(INSIDE, tp) for tp in TIMES[:2]}
    low, high = np.percentile(np.concatenate([s.ravel() for s, _in in squares.values()]), [1, 99])
    assert (drawn["window"]["low"], drawn["window"]["high"]) == pytest.approx((low, high))
    shown = times_of(drawn)
    assert [(t["h"], t["panel"]["row"], t["panel"]["column"]) for t in shown] == [(0, 1, 1), (24, 1, 2), (48, 1, 3)]
    for at, square in zip(shown, squares.values()):
        np.testing.assert_allclose(panel(rgb, at).astype(int), gray(*square, low, high), atol=1)
    # The third is of a timepoint at which no nanowell could be told from another: named, and nothing drawn in its place.
    assert shown[2]["picture"] is None and WHY in shown[2]["why_no_picture"] and shown[2]["state"] == "unaddressed"
    assert (panel(rgb, shown[2])[30:] == 255).all()


def test_timepoints_asked_for_are_shown_in_the_order_asked(ctx):
    rgb, drawn = ask(ctx, INSIDE, timepoints_h=[24, 0], marks=False, window_low=0, window_high=5000)
    assert [t["name"] for t in times_of(drawn)] == ["24h", "0h"]
    for at in times_of(drawn):
        np.testing.assert_allclose(panel(rgb, at).astype(int), gray(*cut(INSIDE, at["name"]), 0, 5000), atol=1)


def test_several_nanowells_share_one_window_and_each_starts_a_row(ctx):
    rgb, drawn = ask(ctx, OTHER_TILE, INSIDE, marks=False)
    squares = {(s, tp): cut(s, tp) for s in (OTHER_TILE, INSIDE) for tp in TIMES[:2]}
    low, high = np.percentile(np.concatenate([s.ravel() for s, _in in squares.values()]), [1, 99])
    assert (drawn["window"]["low"], drawn["window"]["high"]) == pytest.approx((low, high))
    for row, (site, said) in enumerate(zip((OTHER_TILE, INSIDE), drawn["nanowells"]), start=1):
        assert (said["q"], said["r"]) == (site.q, site.r) and {t["panel"]["row"] for t in said["timepoints"]} == {row}
        for at in said["timepoints"][:2]:
            np.testing.assert_allclose(panel(rgb, at).astype(int), gray(*squares[site, at["name"]], low, high), atol=1)


def test_at_one_timepoint_nanowells_stand_beside_each_other(ctx):
    _rgb, drawn = ask(ctx, INSIDE, SEAM, FAR, timepoints_h=[0])
    assert [n["timepoints"][0]["panel"]["column"] for n in drawn["nanowells"]] == [1, 2, 3]
    assert drawn["picture"]["panels"] == 3


def test_the_scale_is_that_of_the_panel_drawn(ctx, monkeypatch):
    from review.features.nanowell import _agent_crop

    (at,) = times_of(ask(ctx, INSIDE, timepoints_h=[0], panel_px=599)[1])
    assert at["picture"]["um_per_picture_px"] == pytest.approx(2.0 / 24), "24 pixels, each made 24"
    assert (at["picture"]["rim_diameter_um"], at["picture"]["um_per_image_px"]) == (32, 2)
    monkeypatch.setattr(_agent_crop, "PANEL_PX_RANGE", (10, 600))
    rgb, drawn = ask(ctx, SEAM, timepoints_h=[0], panel_px=12, marks=False, window_low=0, window_high=10_000)
    (at,) = times_of(drawn)
    assert at["picture"]["um_per_picture_px"] == pytest.approx(4)
    square, _imaged = cut(SEAM, "0h")
    half = square[:, :22].reshape(12, 2, 11, 2).mean(axis=(1, 3)) / 10_000 * 255        # its last two columns are beyond the tile
    x, y = at["panel"]["x"], at["panel"]["y"]
    np.testing.assert_allclose(rgb[y:y + 12, x:x + 11, 0].astype(float), half, atol=1.5)
    assert (rgb[y:y + 12, x + 11] == 255).all()


# ── the marks ────────────────────────────────────────────────────────────────
def middle(site, column, row) -> tuple[int, int]:
    """The picture's row and column of the middle of a tile's pixel, in the panel."""
    left, top = CUT[site]
    return (row - top) * TIMES_LARGER + TIMES_LARGER // 2, (column - left) * TIMES_LARGER + TIMES_LARGER // 2


@pytest.mark.parametrize("site", [SEAM, CORNER, FAR], ids=["seam", "corner", "far"])
def test_each_counted_cell_is_marked_on_its_own_pixel_and_the_rim_where_it_was_placed(ctx, site):
    rgb, drawn = ask(ctx, site, timepoints_h=[0])
    (at,) = times_of(drawn)
    picture = panel(rgb, at)
    dots = np.zeros(picture.shape[:2], dtype=bool)
    for column, row in cell_pixels(site, site.tile, site.cells[0]):
        y, x = middle(site, column, row)
        dots[y - 2:y + 3, x - 2:x + 3] = True
    np.testing.assert_array_equal((picture == RED).all(axis=-1), dots)
    ys, xs = np.nonzero((picture == BLUE).all(axis=-1))
    # The rim's middle is on the corner between pixels 12 and 13 of a whole crop, and its radius is 8 pixels.
    x0, y0 = [(at_um - start * 2 - offset) / 2 * TIMES_LARGER for at_um, start, offset in
              ((site.x, CUT[site][0], painted.TILES[site.tile]), (site.y, CUT[site][1], 0))]
    away = np.hypot(xs + 0.5 - x0, ys + 0.5 - y0)
    assert away.min() > 39 and away.max() < 42.5 and (xs.min(), ys.min()) < (x0, y0) < (xs.max(), ys.max())
    assert at["cells_counted"] == site.cells[0]
    assert at["picture"]["cells_in_the_picture"] == {"counted": site.cells[0], "excluded": 0, "excluded_by": {}, "outlined": 0}


def test_a_cell_with_an_outline_is_outlined(ctx):
    rgb, drawn = ask(ctx, INSIDE, timepoints_h=[0])
    (at,) = times_of(drawn)
    assert at["picture"]["cells_in_the_picture"]["outlined"] == 6
    column, row = cell_pixels(INSIDE, "F0", 6)[0]
    y, x = middle(INSIDE, column, row)
    red = (panel(rgb, at) == RED).all(axis=-1)
    # The first cell's square is three pixels across, so its sides are a pixel and a half from its middle.
    assert not red[y, x] and red[y, x - 9:x - 5].any() and red[y - 9:y - 5, x].any()
    assert not red[y, x - 5:x + 3].any()


def test_cells_a_gate_leaves_out_are_marked_as_such_and_not_counted(qtbot, plate):
    ctx = opened(qtbot, plate, gfp=25.0)       # the first two cells of every nanowell have 10 and 20
    rgb, drawn = ask(ctx, SEAM, timepoints_h=[24])
    (at,) = times_of(drawn)
    assert at["cells_counted"] == 6 and drawn["nanowells"][0]["starting_cells"] == 5
    assert at["picture"]["cells_in_the_picture"] == {
        "counted": 6, "excluded": 2, "excluded_by": {"the dataset's cell gates and filters": 2}, "outlined": 0}
    inks = [tuple(panel(rgb, at)[middle(SEAM, *cell)]) for cell in cell_pixels(SEAM, "F0", 8)]
    assert inks == [TURQUOISE] * 2 + [RED] * 6
    assert drawn["nanowells"][0]["rules"]["base"] == {"passes": False, "fails": ["Starting cells ≥6"], "no_value_for": []}
    assert drawn["gates"] == [{"kind": "fluorescence", "channel": "gfp", "keeps_above": 25.0}]


def test_a_nanowell_out_of_focus_has_no_counted_cell(ctx):
    rgb, drawn = ask(ctx, OTHER_TILE)
    sharp, soft = times_of(drawn)[:2]
    assert (sharp["rim_in_focus"], sharp["cells_counted"]) == (True, 6) and "in focus" in sharp["rim_focus"]
    assert (soft["rim_in_focus"], soft["cells_counted"], soft["state"]) == (False, None, "rim out of focus")
    assert "30% of the well's sharp rims" in soft["rim_focus"]
    assert soft["picture"]["cells_in_the_picture"] == {
        "counted": 0, "excluded": 12, "excluded_by": {"the nanowell's state here: rim out of focus": 12}, "outlined": 0}
    picture = panel(rgb, soft)
    assert not (picture == RED).all(axis=-1).any() and (picture == TURQUOISE).all(axis=-1).sum() == 12 * 25


def test_without_marks_nothing_is_drawn_over_the_image(ctx):
    rgb, drawn = ask(ctx, SEAM, timepoints_h=[0], marks=False)
    assert drawn["marks"] is None and (np.ptp(panel(rgb, times_of(drawn)[0]).astype(int), axis=-1) == 0).all()
    assert times_of(drawn)[0]["picture"]["cells_in_the_picture"]["counted"] == 7


# ── the rules ────────────────────────────────────────────────────────────────
def test_a_nanowell_the_rules_leave_out_is_shown_with_what_it_fails(ctx):
    _rgb, drawn = ask(ctx, INSIDE, CORNER, FAR, timepoints_h=[0])
    assert [(n["starting_cells"], n["ring"], n["rules"]["passes_every_rule"], n["rules"]["base"]["fails"])
            for n in drawn["nanowells"]] == [(6, 0, True, []), (5, 1, False, ["Starting cells ≥6"]),
                                             (8, 22, False, ["Ring (steps from the centre) ≤21"])]
    assert [n["label"] for n in drawn["nanowells"]] == ["nanowell 0,0 · ring 0.0", "nanowell 0,-1 · ring 1.4",
                                                        "nanowell 22,0 · ring 22.0"]


def test_rules_added_and_lifted_are_judged_each_on_its_own(ctx):
    rules = {"conditions": [{"field": "n", "op": "ge", "a": 9, "at_timepoint_h": 24}]}
    _rgb, drawn = ask(ctx, INSIDE, SEAM, FAR, timepoints_h=[0], rules=rules)
    assert [(n["rules"]["passes_every_rule"], n["rules"]["base"]["passes"], n["rules"]["request"]["passes"])
            for n in drawn["nanowells"]] == [(True, True, True), (False, True, False), (False, False, False)]
    assert drawn["nanowells"][1]["rules"]["request"]["fails"] == ["Cell count at 24h ≥9"]
    _rgb, drawn = ask(ctx, FAR, timepoints_h=[0], rules={"lift_base_rules": True})
    assert drawn["nanowells"][0]["rules"]["passes_every_rule"] is True
    assert drawn["nanowells"][0]["rules"]["base"]["passes"] is False and drawn["rules"]["base"]["applied"] is False


def test_a_nanowell_not_found_at_the_first_timepoint_has_no_starting_count(ctx):
    _rgb, drawn = ask(ctx, CORNER, timepoints_h=[0], first_timepoint_h=24)
    (one,) = drawn["nanowells"]
    assert one["starting_cells"] is None and one["rules"]["passes_every_rule"] is None
    assert one["rules"]["base"] == {"passes": None, "fails": [], "no_value_for": ["Starting cells ≥6"]}


# ── refusals ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(("nanowell", "asked", "says"), [
    ({"q": 40, "r": 2}, {}, "There is no A01 · nanowell 40,2. A01 has 14 nanowells with an address, q from 0 to 22"),
    ({"q": 0, "r": 1}, {}, "There is no A01 · nanowell 0,1."),
    ({"well": "B01", "q": 0, "r": 0}, {}, f"could not tell which nanowell is which ({WHY})"),
    ({"well": "H12", "q": 0, "r": 0}, {}, "Unknown well 'H12'. Available: A01, A02, B01."),
    (AT[INSIDE], {"timepoints_h": [48]}, "phase picture of A01 · nanowell 0,0 at 48 h: the run could not tell which"),
    (AT[INSIDE], {"timepoints_h": [0, 48]}, f"({WHY})"),
    (AT[CORNER], {"timepoints_h": [24]}, "0,-1 at 24 h: the run did not find this nanowell"),
    (AT[INSIDE], {"timepoints_h": [30]}, "Unknown timepoint in hours 30.0. Available: 0.0, 24.0, 48.0."),
    (AT[INSIDE], {"timepoints_h": [0, 0]}, "named more than once"),
    (AT[INSIDE], {"channel": "dapi"}, "Unknown image channel 'dapi'. Available: phase, GFP."),
    (AT[INSIDE], {"window_low": 9000}, "must rise"),
    (AT[INSIDE], {"panel_px": 601}, "from 120 to 600"),
], ids=str)
def test_what_cannot_be_shown_is_refused_in_words(ctx, nanowell, asked, says):
    assert says in refused(ctx, nanowells=[{"well": "A01", **nanowell}], **asked)


def test_a_corrected_hour_is_said_and_not_taken_for_one_of_a_file_name(ctx):
    assert ask(ctx, INSIDE, timepoints_h=[24])[1]["time_correction"] is None
    ctx.state.plot.time_scale, ctx.state.plot.time_offset = 4.0, 2.0
    assert {"timepoint_h": 24.0, "corrected_h": 98.0} in ask(ctx, INSIDE, timepoints_h=[24])[1]["time_correction"]["timepoints"]
    assert refused(ctx, INSIDE, timepoints_h=[98]).startswith("98 h is the corrected hour of 24 h (filename value × 4 + 2).")


def test_how_many_can_be_asked_for_is_bounded(ctx, monkeypatch):
    from review.features.nanowell import _agent_crop

    assert "Name at least one" in refused(ctx)
    assert "more than once: A01 · nanowell 0,0." in refused(ctx, INSIDE, SEAM, INSIDE)
    nine = [{"well": "A01", "q": q, "r": 0} for q in range(9)]
    assert "holds 8 nanowells, not 9" in refused(ctx, nanowells=nine)
    monkeypatch.setattr(_agent_crop, "MAX_PANELS", 5)
    assert "That is 6 panels and a picture holds 5." in refused(ctx, INSIDE, SEAM)
    assert ask(ctx, INSIDE, SEAM, timepoints_h=[0, 24])[1]["picture"]["panels"] == 4


def test_a_dataset_without_nanowells_is_refused(qtbot, tmp_path):
    from tests.fixtures.field_image_dataset import build_field_image_dataset

    ctx = opened(qtbot, build_field_image_dataset(tmp_path / "p"))
    said = refused(ctx, INSIDE)
    assert "This dataset has no nanowells" in said and "Use field_image" in said


# ── images that are missing ──────────────────────────────────────────────────
def without(root, *names: str) -> None:
    """Take *names* out of A01's input archive."""
    path = root / "in" / "A01.zip"
    with zipfile.ZipFile(path) as held:
        kept = {n: held.read(n) for n in held.namelist() if n not in names}
    with zipfile.ZipFile(path, "w") as held:
        for name, data in kept.items():
            held.writestr(name, data)


def test_an_image_missing_at_one_timepoint_leaves_its_place_empty_and_named(qtbot, copy):
    without(copy, "exp_GFP_A01_F0_24h.tif")
    ctx = opened(qtbot, copy)
    rgb, drawn = ask(ctx, INSIDE, channel="gfp", marks=False)
    first, second, _third = times_of(drawn)
    assert first["picture"] and second["picture"] is None and "no GFP image of the owner tile" in second["why_no_picture"]
    assert second["cells_counted"] == 9 and (panel(rgb, second)[30:] == 255).all()
    assert "no GFP image of the owner tile" in refused(ctx, INSIDE, channel="gfp", timepoints_h=[24])
    assert ask(ctx, OTHER_TILE, channel="gfp", timepoints_h=[24])[1]["picture"]["panels"] == 1, "the other tile has its image"


def test_with_no_input_images_fluorescence_is_refused_and_phase_is_the_runs_own_small_picture(qtbot, copy):
    (copy / "in" / "A01.zip").unlink()
    ctx = opened(qtbot, copy)
    said = refused(ctx, INSIDE, channel="gfp")
    assert "There is no GFP picture of A01 · nanowell 0,0 at 0 h" in said and "input archive is not beside this dataset" in said
    rgb, drawn = ask(ctx, SEAM, timepoints_h=[24], marks=False, window_low=0, window_high=255)
    (at,) = times_of(drawn)
    assert at["picture"]["from"] == "montage" and at["picture"]["um_per_image_px"] == 4
    assert "input archive is not beside this dataset" in at["picture"]["note"] and at["picture"]["cut_off_at"] == []
    # 13 pixels of the small picture, from its pixel 29,9 (140 µm is pixel 35, 5.6 pixels each way).
    want = painted.montage("A01", "24h")[9:21, 29:41]
    small = panel(rgb, at)[::10, ::10, 0][:12, :12]
    lo, hi = np.percentile(want, [1, 99])
    np.testing.assert_allclose(small.astype(int), np.clip((want - lo) / (hi - lo), 0, 1) * 255, atol=1)


def test_a_timepoint_from_the_small_picture_beside_full_ones_has_its_own_window(qtbot, copy):
    without(copy, "exp_PHASE_A01_F0_24h.tif")
    _rgb, drawn = ask(opened(qtbot, copy), INSIDE)
    assert [t["picture"] and t["picture"]["from"] for t in times_of(drawn)] == ["tile", "montage", None]
    assert "do not compare" in drawn["window"]["is"]
    low, high = np.percentile(cut(INSIDE, "0h")[0], [1, 99])
    assert (drawn["window"]["low"], drawn["window"]["high"]) == pytest.approx((low, high))


# ── what is left alone ───────────────────────────────────────────────────────
def test_the_pages_saved_window_is_named_and_not_applied(ctx):
    st = ctx.state.feature_slice("nanowell")
    st.display_ranges["phase"] = (50.0, 900.0)
    drawn = ask(ctx, INSIDE)[1]
    assert drawn["saved_page_settings_not_applied"] == ["Display range: 50 to 900"] and drawn["window"]["low"] == 100
    assert ask(ctx, INSIDE, window_low=50, window_high=900)[1]["saved_page_settings_not_applied"] == []
    assert ask(ctx, INSIDE, channel="gfp")[1]["saved_page_settings_not_applied"] == []


def test_it_writes_nothing(qtbot, copy):
    def held():
        return {str(p.relative_to(copy)): hashlib.sha256(p.read_bytes()).hexdigest() for p in copy.rglob("*")
                if p.is_file() and ".aw_parquet" not in p.parts}
    ctx = opened(qtbot, copy)
    before = held()
    ask(ctx, INSIDE, SEAM)
    assert held() == before
