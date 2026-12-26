"""``agent.nanowell_view``: a well's array, its largest and smallest, and every nanowell in a range of values
(``review/features/nanowell/_agent_view.py``), and the options ``agent.nanowell_image`` shares with it.

The plate is painted (``tests/fixtures/nanowell_address_dataset.py``), so what each nanowell holds and how bright it is are
known from there. What the renderers are handed is held against what a real page hands them once its own controls are set.
"""

from __future__ import annotations

import base64
import io
import json

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("PySide6")

from review.features.nanowell import _window_controller as wnc  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell import subset_compute as ss  # noqa: E402
from review.features.nanowell import controls  # noqa: E402
from review.features.nanowell import window_compute as wc  # noqa: E402
from tests.fixtures import nanowell_address_dataset as painted  # noqa: E402
from tests.test_agent_field_image import opened  # noqa: E402
from tests.test_agent_nanowells import answer, page_state, refused  # noqa: E402
from tests.test_nanowell_page import _loaded, _page  # noqa: E402

GROUPS = [{"name": "One", "wells": ["A01"]}, {"name": "Two", "wells": ["A02"]}]
#: Counted at 24 h among those the base rules keep: 9 and 8 cells. The third is out of focus there.
NINE, EIGHT = (0, 0), (1, 0)


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return painted.build(tmp_path_factory.mktemp("views"))


@pytest.fixture
def ctx(qtbot, plate):
    return opened(qtbot, plate)


@pytest.fixture
def page(qtbot, plate, monkeypatch):
    from review.domain import plot_members
    from review.domain.batch_models import ReplicateSet

    monkeypatch.setattr(plot_members, "plot_replicate_sets", lambda _ctx: [ReplicateSet(g["name"], g["wells"]) for g in GROUPS])
    ctx = _page(qtbot, plate / "out")
    ctx.state.selection.selected_wells = {"A01", "A02"}
    _loaded(qtbot, ctx)
    return ctx


def put(qtbot, page, view: str = "", **values):
    from review.features.nanowell.tab_view import VIEWS

    if view:
        page.widgets.get("_nw_view_bar").setCurrentIndex([k for k, _l in VIEWS].index(view))
    store = controls.NanowellStore(page)
    paths = {s.id: s.bind for s in controls.SPECS}
    for name, value in values.items():
        store.write(paths[name], value)
        qtbot.waitUntil(lambda: not page_state(page).computing, timeout=20000)
    return page_state(page)


def view(ctx, kind: str, **asked) -> dict:
    first = {"array": {"well": "A01", "metric": "n"}, "extremes": {"well": "A01", "metric": "count_fc"},
             "gallery": {"groups": GROUPS, "metric": "n", "value_low": 8}}[kind]
    return answer(ctx, "nanowell_view", **{"view": kind, "timepoint_h": 24, **first, **asked})


def picture(got: dict) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(got["png"]))).convert("RGB")).astype(int)


def crops(ctx, *sites, **asked) -> dict:
    return answer(ctx, "nanowell_image", **{"nanowells": [{"well": "A01", "q": q, "r": r} for q, r in sites], "timepoints_h": [24],
                                            "channel": "phase", **asked})


def spy(monkeypatch, module, name: str) -> list:
    """The calls of ``module.name``. A request with settings is drawn again without each, to say which did nothing; not here."""
    from review.features.nanowell import _agent_page

    monkeypatch.setattr(_agent_page.InForce, "find_idle", lambda *_a: None)
    calls, real = [], getattr(module, name)

    def called(*args, **kw):
        out = real(*args, **kw)
        calls.append((args, kw))
        return out

    monkeypatch.setattr(module, name, called)
    return calls


# ── the array ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("settings", [{}, {"layer_cells": True, "layer_addresses": False, "layer_values": False},
                                      {"array_image": "off", "array_notes": False}, {"array_image": "tiles", "layer_colour": "state"}])
def test_the_array_is_drawn_with_the_layers_the_page_would_draw(qtbot, ctx, page, monkeypatch, settings):
    drawn = spy(monkeypatch, nwc, "draw_view")
    view(ctx, "array", settings=settings)
    (_args, got) = drawn[-1]
    drawn.clear()
    from review.features.nanowell._layers_controls import colour_spec, layer_spec
    from review.features.nanowell.tab_view import array_layers

    store = controls.NanowellStore(page)
    paths = {s.id: s.bind for s in [*controls.SPECS, *(layer_spec(*one) for one in array_layers()), colour_spec()]}
    put(qtbot, page, view="array", timepoint="24h", metric="n", well="A01")
    for name, value in settings.items():
        store.write(paths[name], value)
    qtbot.waitUntil(lambda: not page_state(page).fetching, timeout=20000)
    nwc.redraw(page)
    (_args, want) = drawn[-1]
    for what in ("layers", "metric", "well", "well_timepoint", "baseline", "subset"):
        assert got[what] == want[what], what
    assert (got["image"] is None) == (want["image"] is None)


def test_ideal_positions_without_a_pitch_are_refused_in_the_pages_words(ctx):
    assert "no measured pitch to place them on" in refused(view, ctx, "array", settings={"array_positions": "lattice"})


def test_the_array_says_what_it_holds_and_on_which_brightness(ctx):
    got = view(ctx, "array")["drawn"]
    assert (got["well"], got["image_of"], got["timepoint"]["h"]) == ("A01", "phase", 24.0)
    assert got["nanowells_at_this_timepoint"] == {"empty": 9, "measured": 3, "absent": 1, "rim out of focus": 1}
    assert "8-bit picture" in got["window"]["is"] and got["center_on"] is None
    assert got["nanowells"][0]["kept"] == 3


def test_the_raw_tiles_take_a_channel_and_a_window(ctx):
    tiles = {"settings": {"array_image": "tiles"}, "image_channel": "GFP"}
    own, wide = view(ctx, "array", **tiles), view(ctx, "array", **tiles, window_low=0, window_high=60000)
    assert own["drawn"]["window"]["low"] is None and "do not compare" not in own["drawn"]["window"]["is"]
    assert "does not compare between wells" in own["drawn"]["window"]["is"]
    assert (wide["drawn"]["window"]["low"], wide["drawn"]["window"]["high"]) == (0.0, 60000.0)
    assert picture(wide).mean() != picture(own).mean()
    assert wide["drawn"]["image_of"] == "GFP" and "GFP, from the raw tiles in A01.zip" in wide["drawn"]["image"]


def test_a_closer_look_is_of_the_nanowell_asked_for(ctx, monkeypatch):
    drawn = spy(monkeypatch, nwc, "draw_view")
    got = view(ctx, "array", center_on={"q": 1, "r": 0}, settings={"array_image": "tiles"})
    x, y, width, height = drawn[-1][1]["region"]
    assert got["drawn"]["center_on"] == "A01 · nanowell 1,0"
    seam = painted.SEAM
    assert (x < seam.x < x + width, y < seam.y < y + height) == (True, True) and (width, height) == (160.0, 80.0)
    assert not np.array_equal(picture(got), picture(view(ctx, "array", settings={"array_image": "tiles"})))


@pytest.mark.parametrize("asked, words", [
    ({"center_on": {"q": 9, "r": 9}}, "There is no A01 · nanowell 9,9 at that timepoint"),
    ({"image_channel": "GFP"}, "image_channel would change nothing: the array's image is phase only"),
    ({"window_low": 0, "window_high": 9}, "window_low would change nothing"),
    ({"image_channel": "GFP", "settings": {"array_image": "off"}}, "the array's image is not drawn"),
    ({"image_channel": "GFP", "settings": {"array_image": "tiles", "array_positions": "lattice"}}, "Lattice positions have no image under them"),
    ({"image_channel": "GFP", "settings": {"array_positions": "lattice"}}, "the array's image is not drawn"),
    ({"plane": 2, "settings": {"array_image": "tiles"}}, "single planes"),
    ({"well": None}, "No groups were named, and the Nanowells page of this dataset shows none."),
    ({"groups": GROUPS}, "groups is of the view gallery"),
    ({"value_low": 3}, "value_low is of the view gallery"),
    ({"timepoints_h": [0]}, "timepoints_h is of the view extremes and gallery"),
    ({"settings": {"moving": 3}}, "it is a setting of draw_nanowells"),
    ({"settings": {"display_range_value": [1, 2]}}, "window_low and window_high"),
    ({"image_channel": "CY5"}, "Unknown image channel 'CY5'"),
])
def test_what_the_array_has_no_use_for_is_refused(ctx, asked, words):
    assert words in refused(view, ctx, "array", **asked)


# ── the largest and the smallest ─────────────────────────────────────────────
def test_the_extremes_are_the_pages_own(qtbot, ctx, page, monkeypatch):
    drawn = spy(monkeypatch, nwc, "render_extremes")
    got = view(ctx, "extremes", settings={"extremes_n": 1, "crop_cells": True, "crop_metrics": False}, timepoints_h=[24, 0])["drawn"]
    (args, kw) = drawn[-1]
    drawn.clear()
    put(qtbot, page, view="extremes", metric="count_fc", timepoint="24h", well="A01", extremes_n=1, crop_cells=True, crop_metrics=False)
    page_state(page).extremes_tps = ["0h", "24h"]
    qtbot.waitUntil(lambda: not page_state(page).fetching, timeout=20000)
    nwc.redraw(page)
    (wargs, want) = drawn[-1]
    assert [r.site for r in args[1].largest] == [r.site for r in wargs[1].largest]
    assert [r.value for r in args[1].smallest] == [r.value for r in wargs[1].smallest]
    # The page's note counts those out of focus over both wells on it, and the answer over the one well it shows.
    (mine, blurred), (pages, blurred_there) = (one.pop("note").split(" Out of focus, left out: ") for one in (kw, want))
    assert mine == pages and blurred.startswith("1 nanowell-timepoint ") and blurred_there.startswith("2 nanowell-timepoints ")
    assert {k: v for k, v in kw.items() if isinstance(v, (bool, int, str, list, tuple))} == {
        k: v for k, v in want.items() if isinstance(v, (bool, int, str, list, tuple))}
    assert [(r["q"], r["r"], r["value"]) for r in got["largest"]] == [(*NINE, 1.5)]
    assert [(r["q"], r["r"], r["value"]) for r in got["smallest"]] == [(*EIGHT, pytest.approx(8 / 7))]
    assert [c["h"] for c in got["columns"]] == [0.0, 24.0] and got["nanowells_ranked"] == 2


@pytest.mark.parametrize("asked, words", [
    ({"metric": "n"}, "n is none. Use count_fc"),
    ({"timepoints_h": [0, 0]}, "named more than once"),
    ({"center_on": {"q": 0, "r": 0}}, "center_on is of the view array"),
    ({"settings": {"extremes_n": 0}}, "extremes_n must be from 1"),
    ({"well": "B01"}, "B01"),
    ({"window_low": 5}, "together, or neither"),
    ({"window_low": 5, "window_high": 5}, "must rise"),
    ({"plane": 1}, "single planes"),
])
def test_what_the_extremes_cannot_be_is_refused(ctx, asked, words):
    assert words in refused(view, ctx, "extremes", **asked)


# ── every nanowell in a range ────────────────────────────────────────────────
HEX = {"popout_layout": "hex", "popout_sort": "n", "popout_order": False, "popout_corner": "count_fc", "popout_colour": "none",
       "crop_cells": True, "popout_labels": False}


def the_pages_window(qtbot, page, **values):
    """The page's own pop-out over every nanowell with 8 cells or more at 24 h."""
    st = put(qtbot, page, metric="n", axis="wells", timepoint="24h")
    st.windows[wc.window_key("n", "wells")] = wc.DistributionWindow(
        "n", "wells", tuple(dict.fromkeys(wc.column_key(s, "wells") for s in st.window_model.swarms())), 8, 9,
        drawn_under=wc.settings_key(st))
    st.popout_source = "window"
    store = controls.NanowellStore(page)
    paths = {s.id: s.bind for s in controls.SPECS}
    for name, value in values.items():
        store.write(paths[name], value)
    return st


def drawn_popout(qtbot, page, st):
    from ui.theme import CPub
    from matplotlib.figure import Figure

    fig = Figure(figsize=(12, 9), facecolor=CPub.bg)
    wnc.draw_window_popout(page, st, fig)
    qtbot.waitUntil(lambda: not st.fetching, timeout=20000)
    wnc.draw_window_popout(page, st, fig)


def test_the_hexagon_is_the_pages_own(qtbot, ctx, page, monkeypatch):
    drawn = spy(monkeypatch, wnc, "render_composite")
    got = view(ctx, "gallery", settings=HEX, timepoints_h=[24])["drawn"]
    (args, kw) = drawn[-1]
    drawn.clear()
    st = the_pages_window(qtbot, page, **HEX)
    st.popout_tps = ["24h"]
    drawn_popout(qtbot, page, st)
    (wargs, want) = drawn[-1]
    assert [t.source for t in args[1].tiles] == [t.source for t in wargs[1].tiles]
    assert args[3] == wargs[3] == ["24h"]
    for what in ("corner", "inks", "key", "key_title", "corner_said", "display_range", "cells", "labels", "n_total"):
        assert kw[what] == want[what], what
    assert got["not_a_real_array"] is True and [c["h"] for c in got["columns"]] == [24.0]
    assert sorted(r["value"] for r in got["shown"]) == [8.0, 8.0, 9.0, 9.0]
    assert {r["group"] for r in got["shown"]} == {"One", "Two"} and got["pages"] == 1


@pytest.mark.parametrize("name, value", [("popout_sort", "n"), ("popout_corner", "n"), ("popout_colour", "none"), ("popout_labels", False),
                                         ("crop_cells", True)])
def test_each_setting_of_the_hexagon_changes_the_picture(ctx, name, value):
    plain = {"popout_layout": "hex"}
    got = view(ctx, "gallery", settings=plain | {name: value})
    assert not np.array_equal(picture(got), picture(view(ctx, "gallery", settings=plain)))
    (row,) = [r for r in got["drawn"]["settings_in_force"] if r["name"] == name]
    assert row["value"] == value and "changed_nothing" not in row


def test_the_rows_are_the_pages_own_and_come_in_pages(qtbot, ctx, page, monkeypatch):
    drawn = spy(monkeypatch, wnc, "render_site_rows")
    got = view(ctx, "gallery", timepoints_h=[0, 24])["drawn"]
    (args, kw) = drawn[-1]
    drawn.clear()
    st = the_pages_window(qtbot, page)
    st.popout_tps = ["0h", "24h"]
    drawn_popout(qtbot, page, st)
    (wargs, want) = drawn[-1]
    assert [(title, [r.site for r in rows]) for title, rows in args[2]] == [(title, [r.site for r in rows]) for title, rows in wargs[2]]
    assert {k: v for k, v in kw.items() if isinstance(v, (bool, str))} == {k: v for k, v in want.items() if isinstance(v, (bool, str))}
    assert all(args[3][r.site][tp].image is not None for _title, rows in args[2] for r in rows for tp in ("0h", "24h")), "every column"
    assert [r["value"] for r in got["shown"]] == [9.0, 9.0, 8.0, 8.0] and got["not_a_real_array"] is None
    assert got["range"] == {"low": 8.0, "high": 9.0} and got["nanowells_in_range"] == 4

    page_state(ctx).popout_rows = 3
    second = view(ctx, "gallery", page=2)["drawn"]
    assert (second["pages"], [r["value"] for r in second["shown"]]) == (2, [8.0])
    assert "2 pages, so there is no page 3" in refused(view, ctx, "gallery", page=3)


def test_the_gallery_takes_the_range_as_it_is_given(ctx):
    assert [r["value"] for r in view(ctx, "gallery", value_low=None, value_high=8)["drawn"]["shown"]] == [8.0, 8.0]
    assert [r["value"] for r in view(ctx, "gallery", value_low=8.5)["drawn"]["shown"]] == [9.0, 9.0]


@pytest.mark.parametrize("asked, words", [
    ({"groups": []}, "No groups were named, and the Nanowells page of this dataset shows none."),
    ({"value_low": None}, "Give value_low, value_high or both"),
    ({"value_low": 9, "value_high": 3}, "9 is above 3"),
    ({"value_low": 40}, "No nanowell has a value from 40"),
    ({"page": 0}, "page counts from 1"),
    ({"page": 2}, "There is one page"),
    ({"well": "A01"}, "well is of the view array and extremes"),
    ({"settings": {"popout_sort": "n"}}, "it is of the hexagon"),
    ({"settings": {"popout_layout": "hex", "popout_metrics": False}}, "it is of the rows of crops"),
    ({"settings": {"popout_channels": ["GFP"]}}, "nanowell_image shows a nanowell in several"),
])
def test_what_the_gallery_cannot_be_is_refused(ctx, asked, words):
    assert words in refused(view, ctx, "gallery", **asked)


def test_a_closer_look_waits_for_the_tiles_at_full_resolution(ctx, monkeypatch):
    """The app draws a coarse copy of a tile first and reads the full one when the view needs it; an answer is drawn once."""
    from review.features.nanowell import full_montage_compute as fmc

    asked = {"center_on": {"q": 1, "r": 0}, "settings": {"array_image": "tiles"}, "window_low": 0, "window_high": 3000}
    want = picture(view(ctx, "array", **asked))             # these tiles are too small to have a coarse copy
    monkeypatch.setattr(fmc, "MIN_LEVEL_SIDE", 8)
    assert np.array_equal(picture(view(ctx, "array", **asked)), want)


def test_a_plane_a_person_left_on_the_page_is_not_used(ctx):
    """The Z bar is not saved with a dataset: its page opens on what the run measured."""
    from review.domain.z_view import ZView

    want = crops(ctx, NINE)
    page_state(ctx).z_view = ZView("plane", 1)
    assert crops(ctx, NINE) == want


def test_an_array_whose_images_are_gone_is_drawn_without_one_or_refused_where_the_request_is_about_the_image(qtbot, plate, tmp_path):
    import shutil

    copy = shutil.copytree(plate, tmp_path / "copy")
    ctx = opened(qtbot, copy)
    for archive in [*(copy / "in").glob("*.zip"), *(copy / "out").glob("*_out.zip")]:
        archive.unlink()
    for source in ("montage", "tiles"):
        assert "Set array_image to off" in refused(view, ctx, "array", settings={"array_image": source}), source
    for about_it in ({"image_channel": "GFP"}, {"window_low": 0, "window_high": 9}):
        assert "Set array_image to off" in refused(view, ctx, "array", settings={"array_image": "tiles"}, **about_it), about_it
    alone = view(ctx, "array", settings={"array_image": "off"})
    assert alone["drawn"]["window"] is None
    # With nothing said of an image, the nanowells alone and the reason, as the page has it.
    got = view(ctx, "array")
    assert got["drawn"]["image"].startswith("The nanowells are drawn without an image. ") and len(got["drawn"]["image"]) > 60
    assert (alone["drawn"]["image"] or "").count("without an image") == 0 and got["drawn"]["window"] is None
    for name in ("nanowells", "nanowells_at_this_timepoint"):
        assert got["drawn"][name] == alone["drawn"][name]


def test_the_phase_image_is_named_in_any_case(ctx):
    assert crops(ctx, NINE, channel="PHASE")["drawn"]["image_of"] == "phase"


def test_a_picture_of_too_many_crops_is_refused(ctx, monkeypatch):
    from review.features.nanowell import _agent_view

    monkeypatch.setattr(_agent_view, "MAX_CROPS", 5)
    assert "at most 5" in refused(view, ctx, "gallery", timepoints_h=[0, 24])
    assert "at most 5" in refused(view, ctx, "extremes", settings={"extremes_n": 1})
    assert view(ctx, "gallery", timepoints_h=[24])["drawn"]["shown"]


@pytest.mark.parametrize("kind", ["array", "extremes", "gallery"])
def test_a_picture_can_be_saved_in_the_report(ctx, kind):
    got = view(ctx, kind)
    assert got["figure_id"].startswith("fig-") and got["drawn"]["kind"].startswith("Nanowells, ")


# ── the saved Display range ──────────────────────────────────────────────────
@pytest.mark.parametrize("kind", ["array", "extremes", "gallery"])
def test_the_saved_display_range_is_the_pictures_unless_the_request_has_one(ctx, kind):
    more = {"settings": {"array_image": "tiles"}} if kind == "array" else {}
    assert view(ctx, kind, **more)["drawn"]["window"]["low"] != 300.0
    assert "No Display range is saved on the Nanowells page for phase" in refused(view, ctx, kind, saved_window=True, **more)
    page_state(ctx).display_ranges[nwc.channel_display_key(page_state(ctx), "")] = (300.0, 4000.0)
    got = view(ctx, kind, saved_window=True, **more)["drawn"]
    assert (got["window"]["low"], got["window"]["high"]) == (300.0, 4000.0) and "saved on the Nanowells page" in got["window"]["is"]
    assert view(ctx, kind, **more)["drawn"]["window"] == got["window"]
    assert view(ctx, kind, window_low=1, window_high=2, **more)["drawn"]["window"]["low"] == 1.0
    assert view(ctx, kind, image_channel="GFP", **more)["drawn"]["window"]["low"] != 300.0, "another channel's"
    assert "not both" in refused(view, ctx, kind, saved_window=True, window_low=1, window_high=2, **more)


def test_crops_take_the_saved_display_range(ctx):
    st = page_state(ctx)
    assert "No Display range is saved" in refused(crops, ctx, NINE, saved_window=True)
    st.display_ranges[nwc.channel_display_key(st, "")] = (300.0, 4000.0)
    assert crops(ctx, NINE, saved_window=True)["drawn"]["window"]["low"] == 300.0 == crops(ctx, NINE)["drawn"]["window"]["low"]


# ── what is left out is the page's ───────────────────────────────────────────
@pytest.mark.parametrize("kind", ["array", "extremes", "gallery"])
def test_what_a_view_leaves_out_is_as_the_page_has_it(ctx, kind):
    from domain.selections_format import make_selection

    st = page_state(ctx)
    st.metric, st.well, st.image_channel = "count_fc", "A02", "GFP"
    st.extremes_tps, st.popout_tps, st.extremes_n = ["24h"], ["24h"], 1
    ctx.state.selection.selections = [make_selection(name=g["name"], wells=g["wells"]) for g in GROUPS]
    asked = {"array": {"settings": {"array_image": "tiles"}}, "extremes": {}, "gallery": {"value_low": 1.2}}[kind]
    drawn = answer(ctx, "nanowell_view", view=kind, timepoint_h=24, **asked)["drawn"]
    assert (drawn["metric"], drawn["image_of"]) == ("count_fc", "GFP")
    if kind != "gallery":
        assert drawn["well"] == "A02"
    if kind != "array":
        assert [c["h"] for c in drawn["columns"]] == [24.0]
        assert [c["h"] for c in answer(ctx, "nanowell_view", view=kind, timepoint_h=24, timepoints_h=[0, 24], **asked)["drawn"]["columns"]] == [0.0, 24.0]
    if kind == "extremes":
        assert len(drawn["largest"]) == 1


def test_a_pop_out_saved_with_no_timepoint_asks_for_one(ctx):
    page_state(ctx).popout_tps_none = True
    assert "The page's pop-out is saved with Timepoints: None" in refused(view, ctx, "gallery")
    assert [c["h"] for c in view(ctx, "gallery", timepoints_h=[24])["drawn"]["columns"]] == [24.0]


# ── more on a crop ───────────────────────────────────────────────────────────
def test_several_channels_are_a_row_each_on_a_window_each(ctx, monkeypatch):
    from review.features.nanowell import _agent_crop

    got = crops(ctx, NINE, EIGHT, more_channels=["GFP"])["drawn"]
    assert got["image_of"] == ["phase", "GFP"]
    assert [(w["image_of"], w["high"] > 5000) for w in got["window"]] == [("phase", False), ("GFP", True)]
    said = [[(p["image_of"], p["panel"]["row"], p["panel"]["column"]) for p in n["timepoints"]] for n in got["nanowells"]]
    assert {c for one in said for c, _r, _col in one} == {"phase", "GFP"} and len({(r, c) for one in said for _i, r, c in one}) == 4
    # Over two timepoints a new channel is a new row, also of the same nanowell.
    over_time = crops(ctx, NINE, more_channels=["GFP"], timepoints_h=[0, 24])["drawn"]["nanowells"][0]["timepoints"]
    assert {(p["image_of"], p["panel"]["row"]) for p in over_time} == {("phase", 1), ("GFP", 2)}
    lines, real = [], _agent_crop._caption
    monkeypatch.setattr(_agent_crop, "_caption", lambda *a, **kw: lines.append(real(*a, **kw)) or lines[-1])
    crops(ctx, NINE, more_channels=["GFP"])
    assert [one[0] for one in lines] == ["A01 · nanowell 0,0 · phase", "A01 · nanowell 0,0 · GFP"]
    monkeypatch.setattr(_agent_crop, "MAX_PANELS", 3)
    assert "That is 4 panels and a picture holds 3" in refused(crops, ctx, NINE, EIGHT, more_channels=["GFP"])
    assert "named more than once: GFP" in refused(crops, ctx, NINE, channel="GFP", more_channels=["gfp"])
    assert "each with its own" in refused(crops, ctx, NINE, more_channels=["GFP"], window_low=1, window_high=2)


def test_the_measurements_are_written_and_stated(ctx):
    plain, got = crops(ctx, NINE, channel="GFP"), crops(ctx, NINE, channel="GFP", values=True)
    (tp,) = got["drawn"]["nanowells"][0]["timepoints"]
    assert tp["measurements"] == ["10% conf.", "fluor. 90", "per cell 50"]
    assert "measurements" not in plain["drawn"]["nanowells"][0]["timepoints"][0]
    assert picture(got).shape[0] > picture(plain).shape[0]
    blurred = crops(ctx, (2, 0), values=True)["drawn"]["nanowells"][0]["timepoints"][0]
    assert not blurred.get("measurements"), "a nanowell with no count here has no values either"


def test_the_columns_are_those_asked_for(ctx):
    from review.features.nanowell._agent_crop import MAX_PANELS

    got = crops(ctx, NINE, EIGHT, (2, 0), columns=2)["drawn"]
    assert [(p["panel"]["row"], p["panel"]["column"]) for n in got["nanowells"] for p in n["timepoints"]] == [(1, 1), (1, 2), (2, 1)]
    assert "columns must be from 1 to" in refused(crops, ctx, NINE, columns=0)
    assert "columns must be from 1 to" in refused(crops, ctx, NINE, columns=MAX_PANELS + 1)
    assert f"{MAX_PANELS} columns do not fit: at this panel_px" in refused(crops, ctx, NINE, columns=MAX_PANELS, panel_px=600)


def test_size_classes_color_the_cells_by_the_datasets_rule(ctx):
    """Every painted cell has an area of 50 px, so which class it is in follows from the rule alone."""
    from review.domain.qc_params import QCParams
    from review.domain.size_classes import SizeClassRule

    assert "No size classes are set on this dataset" in refused(crops, ctx, NINE, size_classes=True)
    assert "marks is off" in refused(crops, ctx, NINE, size_classes=True, marks=False)
    got = {}
    for name, rows in {"first": (("Small", None, 60), ("Large", 61, None)), "second": (("Tiny", None, 40), ("Usual", 41, None)),
                       "neither": (("Tiny", None, 40), ("Huge", 90, None))}.items():
        ctx.state.qc.params = QCParams(size_classes=SizeClassRule.of(*rows))
        got[name] = crops(ctx, NINE, size_classes=True)
    counts = {name: one["drawn"]["nanowells"][0]["timepoints"][0]["picture"]["cells_in_the_picture"]["by_size_class"]
              for name, one in got.items()}
    assert counts == {"first": {"Small": 9, "Large": 0, "neither": 0}, "second": {"Tiny": 0, "Usual": 9, "neither": 0},
                      "neither": {"Tiny": 0, "Huge": 0, "neither": 9}}
    colors = got["first"]["drawn"]["marks"]["colors"]
    assert set(colors) == {"Small", "Large", "counted, in neither size class", "excluded", "nanowell"}
    assert has(got["first"], colors["Small"]) and not has(got["first"], colors["Large"])
    assert has(got["second"], colors["Large"]) and not has(got["second"], colors["Small"])
    assert has(got["neither"], colors["counted, in neither size class"]) and not has(got["neither"], colors["Small"])
    assert not has(crops(ctx, NINE), colors["Small"]), "not asked for"
    # The third nanowell is out of focus, so its cells are not counted, whatever class they would be in.
    ctx.state.qc.params = QCParams(size_classes=SizeClassRule.of(("Small", None, 60), ("Large", 61, None)),
                                   exclude_soft_nanowells=True)
    blurred = crops(ctx, (2, 0), size_classes=True)
    held = blurred["drawn"]["nanowells"][0]["timepoints"][0]["picture"]["cells_in_the_picture"]
    assert held["by_size_class"] == {"Small": 0, "Large": 0, "neither": 0} and held["excluded"] > 0
    assert has(blurred, colors["excluded"]) and not has(blurred, colors["Small"])
    ctx.state.qc.params = QCParams(size_classes=SizeClassRule.of(("Small", None, 60), ("Large", 61, None), unit="µm²"))
    assert "in another unit than its cells' areas" in refused(crops, ctx, NINE, size_classes=True)


def has(got: dict, color: str) -> bool:
    rgb = [int(color[k:k + 2], 16) for k in (1, 3, 5)]
    return bool((picture(got) == rgb).all(axis=-1).any())


# ── the rim focus filter, for one figure ─────────────────────────────────────
def test_the_rim_focus_filter_can_be_left_out_of_one_figure(ctx):
    """A nanowell out of focus at 24 h has 12 cells. Without the filter it counts; the dataset's own filter stays on."""
    def counted(**asked):
        got = answer(ctx, "draw_nanowells", groups=GROUPS, metric="n", timepoint_h=24, **asked)["drawn"]
        return got, {r["well"]: (r["nanowells"], r["max"]) for r in got["values"]}

    (plain, before), (got, after) = counted(), counted(settings={"rim_focus": False})
    assert (before, after) == ({"A01": (2, 9.0), "A02": (2, 9.0)}, {"A01": (3, 12.0), "A02": (3, 12.0)})
    assert plain["settings_in_force"] == []
    (row,) = got["settings_in_force"]
    assert (row["name"], row["value"], row["default"], row["from"]) == ("rim_focus", False, True, "the request")
    assert "changed_nothing" not in row
    assert ctx.state.qc.params.exclude_soft_nanowells is True
    ctx.state.qc.params = ctx.state.qc.params.with_updates(exclude_soft_nanowells=False)
    dataset, same = counted()
    assert same == after and dataset["settings_in_force"][0]["from"] == "the dataset"


# ── the planes of a Z stack ──────────────────────────────────────────────────
#: How much brighter each plane of the stacks is than the painted image.
PLANES = (0, 1500, 6000)


@pytest.fixture(scope="module")
def stacks(tmp_path_factory):
    """The painted plate with three planes to a tile, measured on their maximum."""
    import zipfile

    import tifffile

    root = painted.build(tmp_path_factory.mktemp("stacks"))
    for well in painted.WELLS:
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w") as archive:
            for name, image in painted.images(well).items():
                buffer = io.BytesIO()
                tifffile.imwrite(buffer, np.stack([image + more for more in PLANES]).astype(np.uint16), photometric="minisblack")
                archive.writestr(name, buffer.getvalue())
    info = root / "out" / "pipeline_info.json"
    info.write_text(json.dumps({**json.loads(info.read_text()),
                                "z": {"handling": "max", "planes_total": 3, "plane_indices": [0, 1, 2], "plane_index": None}}))
    return root


@pytest.mark.parametrize("kind", ["array", "extremes", "gallery", "crops"])
def test_a_plane_and_a_projection_are_the_ones_asked_for(qtbot, stacks, kind):
    ctx = opened(qtbot, stacks)

    def brightness(**asked) -> float:
        asked = {"window_low": 0, "window_high": 12000, **asked}
        if kind == "crops":
            return picture(crops(ctx, NINE, marks=False, **asked)).mean()
        return picture(view(ctx, kind, **({"settings": {"array_image": "tiles", "layer_nanowells": False, "layer_addresses": False}}
                                          if kind == "array" else {}), **asked)).mean()

    first, second, third = (brightness(plane=n) for n in (1, 2, 3))
    assert first < second < third
    assert second < brightness(projection="mean") < third
    assert brightness(projection="max") == pytest.approx(third, abs=0.01)
    ask = (lambda **a: crops(ctx, NINE, **a)) if kind == "crops" else (
        lambda **a: view(ctx, kind, **({"settings": {"array_image": "tiles"}} if kind == "array" else {}), **a))
    assert "Unknown plane 4. Available: 1, 2, 3." in refused(ask, plane=4)
    assert "not both" in refused(ask, plane=1, projection="max")
    assert "2" in str(ask(plane=2)["drawn"].get("z") or ask(plane=2)["drawn"].get("image"))


def test_the_planes_are_counted_in_the_file_where_the_run_did_not_record_them(qtbot, stacks, tmp_path):
    import shutil

    copy = shutil.copytree(stacks, tmp_path / "copy")
    info = copy / "out" / "pipeline_info.json"
    info.write_text(json.dumps({k: v for k, v in json.loads(info.read_text()).items() if k != "z"}))
    ctx = opened(qtbot, copy)
    first, third = (picture(crops(ctx, NINE, plane=n, marks=False, window_low=0, window_high=12000)).mean() for n in (1, 3))
    assert first < third
    assert "Unknown plane 4. Available: 1, 2, 3." in refused(crops, ctx, NINE, plane=4)


# ── the subsets saved on the page, on a crop ─────────────────────────────────
def test_a_crop_says_what_a_saved_subset_makes_of_its_nanowell(ctx):
    page_state(ctx).saved_subsets = {"Crowded": ss.Subset((ss.Condition("n", "ge", 9.0, at="tp:24h"),), "all")}
    nine, eight = (n["rules"] for n in crops(ctx, NINE, EIGHT, rules={"saved": ["Crowded"]})["drawn"]["nanowells"])
    assert (nine["saved"]["Crowded"]["passes"], eight["saved"]["Crowded"]["passes"]) == (True, False)
    assert len(eight["saved"]["Crowded"]["fails"]) == 1 and eight["base"]["passes"] is True
    assert "saved" not in crops(ctx, NINE)["drawn"]["nanowells"][0]["rules"]
