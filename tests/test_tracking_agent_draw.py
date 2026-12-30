"""What ``agent.draw_tracks`` answers and refuses (``review/features/tracking/_agent_*.py``), on tracks whose numbers are known."""

from __future__ import annotations

import base64
import json

import pytest

pytest.importorskip("tifffile")
pytest.importorskip("PySide6")

from agent.protocol import METHODS, Refused, encode_result, read_params  # noqa: E402
from review.data.data_loading import get_rows  # noqa: E402
from review.data.well_summary import summarize_frame  # noqa: E402
from tests._minimal_shell import load_dataset, minimal_shell  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402

GROUPS = [{"name": "Drug", "wells": ["B01"]}, {"name": "Control", "wells": ["A02", "A01"]}]


@pytest.fixture(autouse=True)
def _the_figures_rc_the_app_pins():
    import matplotlib

    from startup import mpl_rc

    with matplotlib.rc_context(mpl_rc.APP_RC):
        yield


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_tracked_dataset(tmp_path_factory.mktemp("tracks") / "ds", wells=("A01", "A02", "B01"), fovs=("001",),
                                 gap_fov=None, pixel_size_um=0.5)


def opened(qtbot, path):
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, path)
    # The app's load keeps each well's summary; the minimal shell's does not.
    ctx.state.dataset.summaries = {w: summarize_frame(get_rows(ctx, w)) for w in ctx.state.dataset.well_paths}
    return ctx


@pytest.fixture
def ctx(qtbot, plate):
    return opened(qtbot, plate.out_dir)


def answer(ctx, method: str, **asked) -> dict:
    service = "agent.describe" if method == "describe_dataset" else f"agent.{method}"
    return json.loads(encode_result(1, ctx.features.query(
        service, ctx, read_params(METHODS[method], asked))))["result"]


def draw(ctx, view="motility", **asked) -> dict:
    got = answer(ctx, "draw_tracks", view=view, **{"groups": GROUPS, **asked})
    assert base64.b64decode(got["png"]).startswith(b"\x89PNG") and got["figure_id"]
    return got["drawn"]


def refused(ctx, method="draw_tracks", **asked) -> str:
    with pytest.raises(Refused) as caught:
        answer(ctx, method, **{**({"groups": GROUPS} if method == "draw_tracks" else {}), **asked})
    return str(caught.value)


def of(rows: list[dict], **named) -> dict:
    (row,) = [r for r in rows if all(r[k] == v for k, v in named.items())]
    return row


#: In force: only the track that lasts the whole movie, 2 px a frame of 0.5 h and 0.5 µm a pixel.
WHOLE = {"min_steps": 6}


# ── the numbers ──────────────────────────────────────────────────────────────
def test_speed_is_the_one_a_person_works_out_by_hand_and_the_unit_is_the_well(ctx):
    drawn = draw(ctx, settings=WHOLE)
    control = of(drawn["groups"], group="Control")
    assert control["speed"] == {"mean": 2.0, "sd_across_wells": 0.0, "wells_with_a_value": 2, "tracks": 11}
    assert control["straightness"]["mean"] == 1.0
    assert control["mean_squared_displacement"]["points"][1] == {"lag": 1.0, "value": 4.0}        # 2 frames, 4 px, 2 µm
    assert of(drawn["wells"], well="A02") == {"group": "Control", "well": "A02", "speed_median": 2.0, "tracks_with_a_speed": 10,
                                              "straightness_median": 1.0}
    assert drawn["tracks"] == {"all": 108, "kept_for_speed_and_straightness": 12, "kept_for_displacement": 12}
    assert "speed (µm/h)" in drawn["value_is"] and drawn["unit"].startswith("The unit is the well")
    drug = of(drawn["groups"], group="Drug")["speed"]
    assert (drug["sd_across_wells"], drug["wells_with_a_value"]) == (None, 1)
    assert drawn["warnings"] == ["Drug: one well, so there is no spread between wells, and a difference from another group cannot "
                                 "be tested."]
    assert drawn["units"] == {"length": "µm", "time": "h", "pixel_size_um": 0.5, "frame_interval_h": 0.5,
                              "frame_interval_from": "timepoints", "frames_unevenly_spaced": False, "notes": []}
    assert [(g["name"], g["wells"]) for g in drawn["groups_named"]] == [(g["name"], g["wells"]) for g in GROUPS]
    assert drawn["page_says"] == ["3 wells in 2 groups · positions are drift-corrected"]


def test_one_track_is_followed_in_the_motility_view(ctx):
    assert draw(ctx, track={"well": "B01", "track_id": 3})["track"] == {      # 7 px a frame until it leaves
        "well": "B01", "track_id": 3, "speed": 7.0, "straightness": 1.0}
    assert "track" not in draw(ctx)


def test_divisions_are_counted_for_each_cell_the_movie_started_with(ctx):
    drawn = draw(ctx, "divisions", settings={"min_cycle_steps": 2})
    control = of(drawn["groups"], group="Control")
    assert control["cell_cycle"] == {"mean": 2.0, "sd_across_wells": 0.0, "wells_with_a_value": 2}      # four frames
    assert control["fraction_of_starting_cells_that_divided"]["mean"] == 0.25
    assert (control["starting_cells"], control["starting_cells_that_divided"], control["tracks_born_at_a_division"],
            control["complete_cycles"], control["cycles_too_short"]) == (44, 11, 44, 11, 0)
    curve = {p["x"]: p["divisions_so_far"] for p in control["divisions_per_starting_cell"]["points"]}
    assert (curve[1.0], curve[1.5], curve[3.0], curve[3.5]) == (0.0, 0.25, 0.25, 0.5)
    assert of(drawn["wells"], well="A01") == {"group": "Control", "well": "A01", "cell_cycle_median": 2.0, "cycles": 1,
                                              "fraction_divided": 0.25, "starting_cells": 4, "starting_cells_that_divided": 1}
    # With the page's own shortest cycle, none is long enough: not computed is not zero.
    plain = of(draw(ctx, "divisions")["groups"], group="Control")
    assert plain["cell_cycle"] == {"mean": None, "sd_across_wells": None, "wells_with_a_value": 0} and plain["cycles_too_short"] == 11


def test_traces_give_the_groups_mean_over_its_wells_and_say_which_tracks_are_not_drawn(ctx):
    drawn = draw(ctx, "traces", channel="gfp", metric="mean_intensity", track={"well": "A01", "track_id": 2})
    control = of(drawn["groups"], group="Control")
    # A cell reads base + 10 * frame + its nucleus: at 0 h the wells' means are 100 + 4.5 and 300 + 4.5.
    assert control["points"][0] == {"x": 0.0, "mean": 204.5, "sd_across_wells": 141.421, "wells": 2}
    assert (control["wells"], control["tracks"]) == (2, 88)
    assert of(drawn["wells"], well="A01")["points"][0] == {"x": 0.0, "mean": 104.5}
    assert drawn["track"]["points"] == [{"x": 0.5 * i, "value": 102.0 + 10 * i} for i in range(4)], "it ends early, at its division"
    assert (drawn["channel"], drawn["metric"], drawn["value_is"], drawn["x_is"]) == (
        "GFP", "Mean Intensity", "GFP Mean Intensity", "time of the movie (h)")
    assert drawn["tracks_not_drawn"] == [{"tracks": 12, "why": "one frame long"}]
    assert drawn["tracks"] == {"kept": 96, "drawn_as_lines": 96}
    fewer = draw(ctx, "traces", settings={"min_steps": 6, "show_tracks": False})
    assert fewer["tracks_not_drawn"] == [{"tracks": 12, "why": "one frame long"}, {"tracks": 84, "why": "shorter than 6.0 h"}]
    assert fewer["tracks"] == {"kept": 12, "drawn_as_lines": 0}
    born = draw(ctx, "traces", settings={"x_mode": "since_birth"})
    assert born["x_is"] == "time since the division that made the track (h)"
    assert {"tracks": 48, "why": "not born in the movie"} in born["tracks_not_drawn"]


def test_the_lineage_of_a_track_is_its_family(ctx):
    drawn = draw(ctx, "lineage", channel="GFP", track={"well": "B01", "track_id": 8})
    assert drawn["lineage"] == {"well": "B01", "field": "001", "root_track_id": 2, "tracks": 5, "divisions": 2, "generations": 3}
    assert [(b["track_id"], b["parent_track_id"], b["from"], b["to"], b["fate"], b["mean_value"]) for b in drawn["branches"]] == [
        (2, None, 0.0, 1.5, "divided", 217.0), (6, 2, 2.0, 3.5, "divided", 258.0), (7, 2, 2.0, 5.5, "present at end", 279.0),
        (8, 6, 4.0, 5.5, "present at end", 300.0), (9, 6, 4.0, 5.5, "present at end", 301.0)]
    assert drawn["unit"].startswith("One family of cells") and drawn["warnings"] == []


def test_cells_that_are_in_no_track_are_counted(ctx):
    rows = ctx.state.dataset.cache["B01"]
    rows.loc[rows["nucleus_id"] == 1, "track_id"] = float("nan")
    drawn = draw(ctx)
    assert drawn["cells"] == {"counted": 600, "in_a_track": 588, "in_no_track": 12}


# ── times and lengths ────────────────────────────────────────────────────────
def test_without_a_pixel_size_a_speed_is_in_pixels_and_the_answer_says_so(qtbot, tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None)
    drawn = draw(opened(qtbot, ds.out_dir), groups=[{"name": "a", "wells": ["A01"]}], settings=WHOLE)
    assert drawn["groups"][0]["speed"]["mean"] == 4.0 and "speed (px/h)" in drawn["value_is"]
    assert (drawn["units"]["length"], drawn["units"]["pixel_size_um"]) == ("px", None)
    assert "No pixel size is known for A01, so lengths are in pixels and no speed is in µm." in drawn["units"]["notes"]


def _with(monkeypatch, change):
    """Every well as ``change(WellData)`` makes it when the page collects it."""
    from review.features.tracking import collect

    real = collect.collect_wells
    monkeypatch.setattr(collect, "collect_wells", lambda *a: {w: change(w, d) for w, d in real(*a).items()})


def _timed(data, interval, hours, um=0.5):
    from dataclasses import replace

    from review.features.tracking.units_compute import make_units

    return replace(data, interval=interval, hours=hours, units=make_units(um, "", interval))


def test_without_an_interval_time_is_counted_in_frames(ctx, monkeypatch):
    _with(monkeypatch, lambda _w, d: _timed(d, None, None))
    drawn = draw(ctx, settings={"min_steps": 12})
    assert of(drawn["groups"], group="Control")["speed"]["mean"] == 1.0 and "speed (µm/frame)" in drawn["value_is"]
    assert (drawn["units"]["time"], drawn["units"]["frame_interval_h"]) == ("frame", None)
    assert "No frame interval is known for A02, A01, B01, so times are counted in frames and no speed is per hour." in [
        n.replace("B01, A02, A01", "A02, A01, B01").replace("A01, A02, B01", "A02, A01, B01") for n in drawn["units"]["notes"]]


def test_an_uneven_interval_and_wells_that_differ_are_said(ctx, monkeypatch):
    from review.domain.track_time import Interval

    uneven = Interval(hours=0.25, source="acquisition", uneven=True)
    _with(monkeypatch, lambda w, d: _timed(d, uneven, tuple(0.25 * i for i in range(12)), 1.0) if w == "B01" else d)
    units = draw(ctx)["units"]
    assert units["frames_unevenly_spaced"] is True
    assert units["pixel_size_um"] == [{"value": 1.0, "wells": ["B01"]}, {"value": 0.5, "wells": ["A02", "A01"]}] or (
        sorted(units["pixel_size_um"], key=lambda r: r["value"]) == [{"value": 0.5, "wells": ["A01", "A02"]}, {"value": 1.0, "wells": ["B01"]}])
    assert {r["value"] for r in units["frame_interval_h"]} == {0.25, 0.5}
    assert any("unevenly spaced" in n for n in units["notes"])


def test_a_length_of_time_is_a_whole_number_of_frames(ctx, monkeypatch):
    from review.domain.track_time import Interval

    third = Interval(hours=1 / 3, source="acquisition", uneven=False)
    _with(monkeypatch, lambda _w, d: _timed(d, third, tuple(i / 3 for i in range(12))))
    (used,) = draw(ctx, settings={"min_steps": 0.7})["settings_in_force"]       # what the page's box shows for two frames
    assert used["value"] == 0.6667
    assert refused(ctx, view="motility", settings={"min_steps": 0.5}) == (
        "min_steps must be a whole number of frames, and the frame interval is 0.333333 h: the nearest to 0.5 h is 0.666667 h.")
    assert "takes a number" in refused(ctx, view="motility", settings={"min_steps": "long"})


def test_a_well_whose_stage_movement_was_not_corrected_is_named(qtbot, tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, pixel_size_um=0.5)
    for path in (ds.out_dir / "tracks").glob("*_record.json"):
        record = json.loads(path.read_text())
        record["provenance"]["drift_correction"] = False
        path.write_text(json.dumps(record))
    drawn = draw(opened(qtbot, ds.out_dir), groups=[{"name": "a", "wells": ["A01"]}])
    assert "Movement of the stage was not corrected in A01, so it is part of the speeds and paths there." in drawn["units"]["notes"]


# ── what is left out, and what is refused ────────────────────────────────────
@pytest.fixture
def partly(qtbot, tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01", "A02", "B01"), fovs=("001",), gap_fov=None, copies={},
                               stale=("A02",), untracked=("B01",), pixel_size_um=0.5)
    return opened(qtbot, ds.out_dir)


def test_wells_that_cannot_be_drawn_are_named_with_the_reason(partly):
    drawn = draw(partly)
    assert {w["well"] for w in drawn["wells_not_drawn"]} == {"A02", "B01"} and all(w["why"] for w in drawn["wells_not_drawn"])
    assert [g["group"] for g in drawn["groups"]] == ["Control"] and [w["well"] for w in drawn["wells"]] == ["A01"]
    assert len(drawn["page_says"]) == 2 and "B01" in drawn["page_says"][0]


def test_a_track_that_cannot_be_drawn_is_refused_with_the_reason(ctx, partly):
    of_a01 = "Its 9 tracks are numbered 1 to 9."
    assert refused(ctx, view="motility", track={"well": "A01", "track_id": 12}) == f"A01 has no track 12. {of_a01}"
    assert "Unknown well of track among those drawn 'C05'" in refused(ctx, view="motility", track={"well": "C05", "track_id": 1})
    assert refused(ctx, view="traces", track={"well": "A01", "track_id": 5}) == "Track 5 of A01 is not drawn: it is one frame long."
    assert refused(ctx, view="motility", track={"well": "A01", "track_id": 3}, settings=WHOLE) == (
        "Track 3 of A01 is not drawn: it is shorter than the shortest track drawn (6.0 h), which min_steps sets.")
    assert refused(ctx, view="traces", track={"well": "A01", "track_id": 1}, settings={"tracks": "born"}) == (
        "Track 1 of A01 is not drawn: it was not born in the movie.")
    assert refused(ctx, view="lineage", track={"well": "A01", "track_id": 1}, settings={"lineage": "B01:2"}).startswith(
        "Track 1 of A01 is not in the lineage drawn, lineage 2 of B01.")
    assert "marks no single track" in refused(ctx, view="divisions", track={"well": "A01", "track_id": 1})
    assert refused(partly, view="motility", track={"well": "A02", "track_id": 1}).startswith("A02 has no track to follow: ")


def test_a_dataset_without_tracks_says_so_and_what_would_make_them(qtbot, tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None, untracked=("A01",))
    ctx = opened(qtbot, ds.out_dir)
    words = ("This dataset has no tracks. Tracks are made by a run with Track cells ticked on the Analyze form, on this computer "
             "or on a remote host. Nanowell runs are not tracked.")
    assert refused(ctx, groups=[{"name": "a", "wells": ["A01"]}]) == words
    assert refused(ctx, "list_settings", kind="Tracking traces") == words
    assert answer(ctx, "describe_dataset")["tracks"] == {"wells": [], "note": words}


def test_the_description_names_the_wells_with_tracks(partly):
    assert answer(partly, "describe_dataset")["tracks"]["wells"] == ["A01", "A02"]


def test_groups_and_wells_are_checked(ctx):
    assert "Unknown well in group 'x' 'H12'" in refused(ctx, groups=[{"name": "x", "wells": ["H12"]}])
    assert refused(ctx, groups=[]) == ("No wells selected. This dataset has no saved groups and no wells selected, so name "
                                       "groups. Wells with tracks: A01, A02, B01.")


def test_a_measure_the_view_does_not_use_is_refused(ctx):
    assert refused(ctx, view="motility", channel="gfp") == (
        "channel changes nothing in the Motility view: it is a setting of the Traces and Lineage views.")
    assert "Unknown choice of channel 'rfp'" in refused(ctx, view="traces", channel="rfp")
    assert "Unknown choice of metric" in refused(ctx, view="traces", metric="loudness")


def test_a_figure_of_something_else_is_refused(ctx, monkeypatch):
    from dataclasses import replace

    from review.features.tracking import controller

    real = controller._draw_view

    def swapped(page):
        real(page)
        page.st.drawn = replace(page.st.drawn, groups=[(n, ["A01"]) for n, _w in page.st.drawn.groups])

    monkeypatch.setattr(controller, "_draw_view", swapped)
    assert refused(ctx, view="motility").startswith("The app drew other groups than asked")


# ── settings ─────────────────────────────────────────────────────────────────
def test_a_setting_is_the_pages_and_the_answer_says_which_are_in_force(ctx):
    drawn = draw(ctx, "traces", settings={"panels": "together", "y_lim_min": 50, "max_lines": 5})
    used = {row["name"]: row for row in drawn["settings_in_force"]}
    assert (used["panels"]["value"], used["max_lines"]["value"]) == ("together", 5)
    assert float(used["y_lim_min"]["value"]) == 50
    assert drawn["tracks"]["drawn_as_lines"] == 5
    assert not any("changed_nothing" in row for row in used.values())


def test_a_setting_that_changes_nothing_is_said_to(ctx):
    (used,) = draw(ctx, "traces", settings={"max_lines": 400})["settings_in_force"]
    assert used["changed_nothing"] is True


def test_what_is_no_setting_of_the_view_is_refused_by_name(ctx):
    assert refused(ctx, view="traces", settings={"min_cycle_steps": 2}).endswith("has no min_cycle_steps: it is a setting of the Divisions view.")
    assert "Unknown setting of Tracking, Traces 'spin'" in refused(ctx, view="traces", settings={"spin": 2})
    assert "channel is set by the request's own channel" in refused(ctx, view="traces", settings={"channel": "GFP"})
    assert "editor cannot be set here" in refused(ctx, view="traces", settings={"editor": "motile"})


def test_every_lineage_of_a_field_is_drawn_with_the_pages_settings_and_said_as_a_field(ctx):
    drawn = draw(ctx, "lineage", channel="GFP", settings={"lineage_show": "field"})
    of = drawn["field_of_lineages"]
    assert (of["lineages_drawn"], of["tracks"], of["divisions"]) == (1, 5, 2) and of["lineages_in_field"] > 1
    assert drawn["lineages"] == [{"root_track_id": 2, "tracks": 5}] and "lineage" not in drawn
    assert {row["root_track_id"] for row in drawn["branches"]} == {2} and len(drawn["branches"]) == 5
    assert drawn["unit"].startswith("The families of cells of one field")
    everything = draw(ctx, "lineage", channel="GFP", settings={"lineage_show": "field", "lineage_dividing": False})
    assert everything["field_of_lineages"]["lineages_drawn"] == of["lineages_in_field"]
    assert "not among the lineages drawn" in refused(
        ctx, view="lineage", track={"well": "A01", "track_id": 1}, settings={"lineage_show": "field"})


def test_the_settings_of_each_view_are_listed_with_the_pages_choices(ctx):
    band = {"Tracking traces": {"x_mode", "tracks", "min_steps"}, "Tracking lineage": {
                "lineage_show", "lineage", "lineage_field", "lineage_dividing", "colour_by"},
            "Tracking divisions": {"min_cycle_steps"}, "Tracking motility": {"min_steps", "msd_min_steps", "max_lag_steps"},
            "Tracking table": {"table_start", "table_fate", "table_search"}}
    for kind, names in band.items():
        groups = {g["group"]: {s["name"] for s in g["settings"]} for g in answer(ctx, "list_settings", kind=kind)["groups"]}
        assert groups["What is plotted"] == names
        assert ("Axes" in groups) == (kind != "Tracking table")
    listed = answer(ctx, "list_settings", kind="Tracking traces", group="What is plotted")["settings"]
    tracks = of(listed, name="tracks")
    assert tracks["choices"] == [{"value": "all", "label": "All tracks"}, {"value": "whole_movie", "label": "Whole movie"},
                                 {"value": "born", "label": "Born in movie"}]
    shortest = of(listed, name="min_steps")
    assert (shortest["value"], shortest["default"], shortest["label"]) == (2.0, 2.0, "Shortest track (h)")


# ── the cells that count ─────────────────────────────────────────────────────
def test_cells_left_out_for_one_request_are_left_out_of_its_tracks_alone(ctx):
    before = draw(ctx, "traces", channel="GFP")
    cut = draw(ctx, "traces", channel="GFP", cells={"inclusion_floors": {"gfp": 250}})
    # Every cell of A01 reads below 250, so none of its tracks has a cell that counts.
    assert of(before["wells"], well="A01")["tracks"] == 8
    assert {k: v for k, v in of(cut["wells"], well="A01").items() if k != "group"} == {"well": "A01", "tracks": 0, "points": []}
    assert of(cut["tracks_not_drawn"], why="with no cell that counts")["tracks"] >= 9
    assert cut["cells"]["counted"] < before["cells"]["counted"] and cut["cell_rules_of_this_request"]
    assert draw(ctx, "traces", channel="GFP") == before


@pytest.mark.parametrize("cells", [{"on_cutoffs": {"gfp": 5}}, {"spot_cutoffs": {"gfp": 5}}, {"spot_cutoffs_3d": {"gfp": 5}},
                                   {"gates_to_be_on": []}])
def test_a_rule_for_on_cells_is_refused_because_the_page_counts_every_cell(ctx, cells):
    (name,) = cells
    assert refused(ctx, view="motility", cells=cells).startswith(f"The Tracking page draws every cell that counts, ON or OFF, so {name} ")


# ── nothing is left behind ───────────────────────────────────────────────────
def _held(ctx) -> str:
    from dataclasses import asdict

    st, sel = ctx.state.feature_slice("tracking"), ctx.state.selection
    return repr((st.to_config(), st.data, st.focus, sel.selections, sorted(sel.selected_wells), sorted(sel.active_solo_wells),
                 sel.current_selection_id, ctx.state.export_prefs, asdict(ctx.state.plot), ctx.state.cell_gating.fluor_gates))


def test_a_request_leaves_the_app_and_the_next_request_as_they_were(ctx, qtbot):
    from PySide6.QtWidgets import QApplication

    plain, held = draw(ctx, "traces"), _held(ctx)
    qtbot.wait(50)                                      # what was deleted goes when the event loop runs, as it does in the worker
    windows = len(QApplication.topLevelWidgets())
    draw(ctx, "traces", channel="GFP", track={"well": "A01", "track_id": 2}, cells={"inclusion_floors": {"gfp": 110}},
         settings={"panels": "together", "min_steps": 1, "axis_label_size": 20, "y_log": True})
    refused(ctx, view="traces", settings={"panels": "together", "spin": 1})
    refused(ctx, view="traces", settings={"y_lim_min": 5, "max_lines": -4})
    assert _held(ctx) == held
    qtbot.wait(50)
    assert len(QApplication.topLevelWidgets()) == windows
    assert draw(ctx, "traces") == plain


def test_a_build_without_the_page_says_so(ctx, monkeypatch):
    real = type(ctx.features).query
    monkeypatch.setattr(type(ctx.features), "query", lambda self, name, *a, **kw: kw.get("default") if "track" in name
                        else real(self, name, *a, **kw))
    assert refused(ctx, "list_settings", kind="Tracking traces") == "This build of All-Well has no Tracking page."
    assert answer(ctx, "describe_dataset")["tracks"]["wells"] is None


def test_long_curves_and_lists_are_cut_and_the_answer_says_by_how_much():
    from review.features.tracking import _agent_values as av

    curve = av.curve({"x": list(range(1000)), "wells": [3] * 1000}, 100)
    assert len(curve["points"]) == 92 and curve["points_left_out"] == 908
    assert (curve["points"][0], curve["points"][-1]) == ({"x": 0.0, "wells": 3}, {"x": 999.0, "wells": 3})
    assert av.curve({"x": [1, 2]}, 2) == {"points": [{"x": 1.0}, {"x": 2.0}]} and av.curve({"x": []}, 5) == {"points": []}
    assert av.cut(list(range(5)), "wells", 3) == {"wells": [0, 1, 2], "wells_left_out": 2}
    assert av.cut([1], "wells", 3) == {"wells": [1]}


def test_a_view_that_needs_more_height_than_the_card_gets_it(ctx):
    import io

    from PIL import Image

    heights = [Image.open(io.BytesIO(base64.b64decode(answer(ctx, "draw_tracks", view=view, groups=GROUPS)["png"]))).size[1]
               for view in ("traces", "motility")]
    assert heights[0] < 700 and heights[1] > 900, "Motility's paths are a second row of panels, not squeezed into one card"


def test_a_sample_of_the_paths_is_said_to_be_one(ctx):
    control = of(draw(ctx)["groups"], group="Control")
    assert (control["paths_drawn"], control["paths_kept"]) == (60, 88)


def test_a_time_correction_the_page_does_not_apply_is_said(ctx, monkeypatch):
    words = "The time correction set on this dataset's plots is not applied on the Tracking page: its times are the recorded ones."
    assert words not in draw(ctx)["warnings"]
    monkeypatch.setattr(ctx.state.plot, "time_scale", 2.0)
    assert words in draw(ctx)["warnings"]


def test_a_track_followed_on_the_page_is_followed_only_where_its_well_is_drawn(ctx):
    from agent.protocol import Group
    from review.features.tracking import _agent_page

    ctx.state.feature_slice("tracking").focus = ("B01", 2)
    kept = {}
    for well, focus in (("B01", ("B01", 2)), ("A01", None)):
        with _agent_page.page_of(ctx, "motility", groups=[Group(well, [well])]) as page:
            page.collect(kept)
            assert page.st.focus == focus
    assert ctx.state.feature_slice("tracking").focus == ("B01", 2)


def test_what_makes_the_figure_less_than_it_looks_is_said(ctx, monkeypatch):
    from dataclasses import replace

    from review.data import mask_source
    from review.features.tracking import controller

    cover = controller.page_coverage
    monkeypatch.setattr(controller, "page_coverage", lambda c: replace(cover(c), fields_left_out=(("A01", "003", "it was not tracked"),)))
    monkeypatch.setattr(mask_source, "edit_notice", lambda _ctx: "Includes cells edited in the track editor.")
    monkeypatch.setattr(ctx.state.dataset, "persistence_doc_degraded", True)
    drawn = draw(ctx)
    assert drawn["fields_not_tracked"] == [{"well": "A01", "field": "003", "why": "it was not tracked"}]
    assert "A01 field 003: it was not tracked." in drawn["page_says"][0]
    assert "Includes cells edited in the track editor." in drawn["page_says"]
    assert drawn["warnings"][-1].startswith("The file of saved groups, plots and settings could not be read")


def test_no_text_is_cut_at_the_edge_of_the_picture(ctx):
    import io

    import numpy as np
    from PIL import Image

    got = answer(ctx, "draw_tracks", view="traces", groups=GROUPS, channel="GFP", settings={"axis_label_size": 24})
    pixels = np.asarray(Image.open(io.BytesIO(base64.b64decode(got["png"]))).convert("RGB"))
    for edge in (pixels[:, 0], pixels[:, -1], pixels[0], pixels[-1]):
        assert (edge == edge[0]).all()


# ── the page itself ──────────────────────────────────────────────────────────
def _artists(figure) -> list:
    """What is on each axes: its labels, limits, and every line's points."""
    import numpy as np

    return [(ax.get_xlabel(), ax.get_ylabel(), ax.yaxis.label.get_size(), np.round(ax.get_xlim(), 6).tolist(),
             np.round(ax.get_ylim(), 6).tolist(),
             sorted((str(line.get_gid()), str(np.round(np.asarray(line.get_xydata(), float), 6).tolist())) for line in ax.get_lines()))
            for ax in figure.axes]


@pytest.mark.parametrize("view", ["traces", "divisions", "motility", "lineage"])
def test_with_nothing_else_asked_the_figure_is_the_pages_own(qtbot, plate, monkeypatch, view):
    """Ruling R17, on a dataset with groups, a floor, Appearance settings and page settings that are no defaults."""
    from domain.selections_format import make_selection
    from review.core.plot_style import figure_prefs
    from review.features.tracking import _agent_draw, _agent_page, controller
    from review.features.tracking import _agent_values as av
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", plate.out_dir)
    st = ctx.state.feature_slice("tracking")
    st.view, st.channel, st.metric, st.min_steps, st.max_lines, st.max_lag_steps = view, "GFP", "Mean Intensity", 3, 2, 4
    ctx.state.selection.selections = [make_selection(name=n, wells=w, name_is_verbatim=True, fallback_color_idx=i)
                                      for i, (n, w) in enumerate([("Late", ["B01"]), ("Early", ["A02", "A01"])])]
    figure_prefs(ctx, ctx.widgets.get("_tr_fig"))["y_lim_max"] = "77"
    ctx.state.export_prefs.style_prefs["axis_label_size"] = 21
    ctx.state.cell_gating.fluor_gates["gfp"] = 130.0
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.drawn is not None and set(st.data or ()) == {"A01", "A02", "B01"}, timeout=10000)
    ctx.widgets.get("_tr_card").setPlotTheme("pub")             # the look every export has, and an agent's picture
    controller._draw_view(ctx)
    pages, page_drawn = _artists(ctx.widgets.get("_tr_fig")), st.drawn
    figures = []
    # The page's figure is as wide as its card is in this window; a name at the end of a line takes its share of that.
    monkeypatch.setattr(_agent_page, "WIDTH_IN", ctx.widgets.get("_tr_fig").get_figwidth())
    monkeypatch.setattr(_agent_draw, "_keep", lambda _ctx, _fig, _drawn: "f")
    real = _agent_draw._make
    monkeypatch.setattr(_agent_draw, "_make", lambda page, *a: (made := real(page, *a), figures.append((page.figure, page.st.drawn)))[0])
    drawn = answer(ctx, "draw_tracks")["drawn"]
    figure, its = figures[0]
    assert drawn["view"] == view and _artists(figure) == pages
    assert av.values_of(its, st) == av.values_of(page_drawn, st) and its.groups == page_drawn.groups and its.caption == page_drawn.caption
    assert drawn["groups_are"].startswith("the page's own")
    used = {row["name"]: row["value"] for row in drawn["settings_in_force"]}
    assert float(used["y_lim_max"]) == 77 and used["axis_label_size"] == 21 and used.get("min_steps", 1.5) == 1.5 and used.get("max_lines", 2) == 2
    if view in ("traces", "motility"):
        assert "min_steps" in used
    assert any("GFP" in line.upper() for line in drawn["quality_filters"] + [str(g) for g in drawn["gates"]] + [str(drawn)])
