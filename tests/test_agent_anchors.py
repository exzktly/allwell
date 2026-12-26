"""``nanowell_problems``, ``nanowell_anchor_view``, ``set_nanowell_anchor``, ``qc_triage`` and a run for anchors, over one
painted plate the real pipeline ran (``tests/_nanowell_anchor_plate.py``). In-process; the session of an agent, with the run
itself, is ``tests/test_agent_anchor_workflow.py``.

* **A01**: nothing wrong.
* **A02**: at 24h cells cover the square and the array lies off the middle, so the run gives the timepoint no addresses.
* **B01**: at both timepoints the square is under cells and a round nanowell beside it has debris at its corners, which the run
  takes for the square. It calls both timepoints good.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import shutil

import numpy as np
import pytest

pytest.importorskip("PySide6")

from agent.protocol import PlanRun, Refused, RunSettings  # noqa: E402
from review.features.nanowell import _agent_anchor_view as view  # noqa: E402
from tests import _nanowell_anchor_plate as painted  # noqa: E402
from tests.test_agent_field_image import opened  # noqa: E402
from tests.test_agent_nanowells import answer  # noqa: E402
from util.nanowell_anchors import Anchor, anchors_path, read_anchors, set_anchor  # noqa: E402

LOST, MISTAKEN = ("A02", "24h"), ("B01", "0h")


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    look = painted.Look
    built = painted.write_plate(tmp_path_factory.mktemp("anchors") / "plate", {
        ("A01", "0h"): look(), ("A01", "24h"): look(),
        ("A02", "0h"): look(), ("A02", "24h"): look(shift_um=(250, 200), clump=1.0),
        ("B01", "0h"): look(decoy=(1, 0), clump=1.0), ("B01", "24h"): look(decoy=(1, 0), clump=1.0)})
    with pytest.MonkeyPatch.context() as patch:
        painted.run(built, patch)
    return built


@pytest.fixture
def plate(ran, tmp_path):
    shutil.copytree(ran.folder, tmp_path / "plate")
    return painted.Built(tmp_path / "plate", ran.truth, ran.sites)


@pytest.fixture
def ctx(plate, qtbot):
    return opened(qtbot, plate.folder)


def refused(ctx, method, **asked) -> str:
    with pytest.raises(Refused) as caught:
        answer(ctx, method, **asked)
    return str(caught.value)


def pixels(shown) -> np.ndarray:
    from PIL import Image

    return np.asarray(Image.open(io.BytesIO(base64.b64decode(shown["png"]))).convert("RGB")).astype(int)


def set_at(ctx, where, at, **more) -> dict:
    return answer(ctx, "set_nanowell_anchor", well=where[0], timepoint_h=float(where[1][:-1]), x_um=at[0], y_um=at[1], **more)


def test_the_fixture_is_wrong_where_it_says(plate):
    grids = {w: json.loads((plate.out / "nanowells" / f"{w}_grid.json").read_text()) for w in ("A01", "A02", "B01")}
    blocks = {w: g.get("timepoints", g) for w, g in grids.items()}
    assert blocks["A02"]["24h"]["status"] == "unaddressed"
    assert blocks["B01"]["0h"]["origin_method"] == blocks["B01"]["24h"]["origin_method"] == "fiducial"


# ── what the run recorded ──

def test_the_run_record_is_the_pipeline_info_page_s_and_the_file_whole(ctx, plate):
    from review.features.home.pipeline_info.tab_view import build_pipeline_info_subtab
    from PySide6.QtWidgets import QTreeWidget, QVBoxLayout, QWidget

    told = answer(ctx, "run_record")
    host = QWidget()
    QVBoxLayout(host)
    build_pipeline_info_subtab(ctx, host)
    tree = host.findChild(QTreeWidget)
    page = {}
    for i in range(tree.topLevelItemCount() - 1):              # the last is the raw record
        node = tree.topLevelItem(i)
        page[node.text(0)] = {node.child(k).text(0): node.child(k).text(1) for k in range(node.childCount())}
    assert told["recorded"] and told["summary"] == page and page["Channels"]
    info = json.loads((plate.out / "pipeline_info.json").read_text())
    long = {row["parameter"] for row in told["too_long_to_list"]}
    assert set(told["parameters"]) | long == set(info) and not set(told["parameters"]) & long
    assert all(told["parameters"][name] == info[name] for name in told["parameters"])


def test_a_long_parameter_is_named_and_given_whole_when_asked_for(ctx, monkeypatch):
    from review.features.home.pipeline_info import _agent_run_record as record

    monkeypatch.setattr(record, "raw_pipeline_info", lambda _ctx: {"schema_version": 3, "notes": ["x" * 40] * 200})
    told = answer(ctx, "run_record")
    assert [row["parameter"] for row in told["too_long_to_list"]] == ["notes"] and told["parameters"] == {"schema_version": 3}
    assert answer(ctx, "run_record", parameters=["notes"]) == {"parameters": {"notes": ["x" * 40] * 200}}
    assert "schema_version" in refused(ctx, "run_record", parameters=["schema"])


def test_the_run_s_own_squares_are_listed_as_its_records_hold_them(ctx, plate):
    told = answer(ctx, "nanowell_fiducials")
    rows = {(row["well"], row["timepoint"]): row for row in told["timepoints"]}
    seen = 0
    for path in (plate.out / "nanowells").glob("*_grid.json"):
        grid = json.loads(path.read_text())
        for tp, block in grid.get("timepoints", grid).items():
            at = (block.get("fiducial") or {}).get("position_um")
            row = rows.pop((path.name[:3], tp))
            assert [row["square_x_um"], row["square_y_um"]] == (list(at) if at else [None, None])
            assert (row["status"], row["anchor"]) == (block["status"], None)
            seen += at is not None
    assert not rows and seen and told["not_listed"] == {}
    listed = answer(ctx, "nanowell_fiducials", wells=["B01"])["timepoints"]
    assert {row["well"] for row in listed} == {"B01"} and "sources_disagree" in {row["class"] for row in listed}
    assert "H12" in refused(ctx, "nanowell_fiducials", wells=["H12"])


def test_a_long_plate_says_which_timepoints_of_which_wells_it_left_out(ctx, monkeypatch):
    from review.features.nanowell import _agent_fiducials as fiducials

    whole = len(answer(ctx, "nanowell_fiducials")["timepoints"])
    monkeypatch.setattr(fiducials, "MAX_ROWS", 3)
    told = answer(ctx, "nanowell_fiducials")
    assert len(told["timepoints"]) == 3 and sum(told["not_listed"].values()) == whole - 3


# ── the run's square beside a choice ──

def _green_ring(shown) -> tuple[float, float]:
    ys, xs = np.nonzero((pixels(shown)[..., 1] > 200) & (pixels(shown)[..., 0] < 80))
    return (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2


def test_the_runs_square_and_a_chosen_one_are_ringed_on_the_montage_where_they_are(ctx, plate):
    from review.features.nanowell._agent_anchor_set import origin_at
    from review.features.nanowell.collect import load_nanowell_data

    well = {"well": "B01", "timepoint_h": 0.0, "montage": True}
    names = answer(ctx, "nanowell_anchor_view", well="B01", timepoint_h=0, names=True)["drawn"]["names"]
    truth = plate.truth["B01", "0h"]
    chosen = min(names, key=lambda n: np.hypot(names[n][0] - truth[0], names[n][1] - truth[1]))
    wrong = origin_at(load_nanowell_data(plate.out, wells=["B01"]), "B01", "0h")
    rings = {}
    for at in ("the_runs_square", chosen):
        got = answer(ctx, "edit_image", panels=[{**well, "marks": [{"at": at, "color": "#00ff00"}]}], max_px=1000)
        (panel,) = got["drawn"]["panels"]
        assert panel["marks"][0]["drawn"] and panel["marks"][0]["in_the_picture"]
        x, y = _green_ring(got)
        assert tuple(pixels(got)[round(y), round(x)][:3]) == (0, 255, 0), "an x in the middle of the ring"
        scale = panel["um_per_px"] / panel["picture_px_per_image_px"]
        view = answer(ctx, "nanowell_anchor_view", well="B01", timepoint_h=0)["drawn"]["stitched_image"]
        rings[at] = (view["left_um"] + x * scale, view["top_um"] + y * scale)
    assert np.hypot(*np.subtract(rings["the_runs_square"], wrong)) < 5 and np.hypot(*np.subtract(rings[chosen], truth)) < 5
    assert np.hypot(*np.subtract(wrong, truth)) > 50


def test_a_place_that_is_not_there_is_said_and_an_anchor_is_shown_once_set(ctx, plate, tmp_path):
    panels = [{"well": "B01", "timepoint_h": 0.0, "montage": True, "marks": [{"at": "anchor"}]}]
    (mark,) = answer(ctx, "edit_image", panels=panels)["drawn"]["panels"][0]["marks"]
    assert mark["drawn"] is False and mark["because"] == "No anchor is set at this timepoint."
    bare, said = (pixels(answer(ctx, "edit_image", panels=[{**panels[0], "marks": marks}])) for marks in ([], [{"at": "anchor", "color": "#00ff00"}]))
    changed = np.nonzero((bare != said).any(axis=-1))[0]
    assert len(changed) > 100 and changed.max() < len(bare) / 8, "the picture says so, at its top"
    set_at(ctx, ("B01", "0h"), plate.truth["B01", "0h"])
    got = answer(ctx, "save_image", panels=panels, destination=str(tmp_path / "after.png"))
    assert got["panels"][0]["marks"][0]["drawn"] and (tmp_path / "after.png").is_file()
    assert "Available" in refused(ctx, "edit_image", panels=[{**panels[0], "marks": [{"at": "n99999"}]}])


def test_a_region_in_um_is_the_montage_s(ctx):
    named = answer(ctx, "nanowell_anchor_view", well="A01", timepoint_h=0, names=True)["drawn"]
    middle = named["stitched_image"]["middle_um"]
    name, (x, y) = min(named["names"].items(), key=lambda held: np.hypot(*np.subtract(held[1], middle)))
    region = [x - 200.0, y - 200.0, x + 200.0, y + 200.0]
    got = answer(ctx, "edit_image", panels=[{"well": "A01", "timepoint_h": 0.0, "montage": True, "unit": "um", "region": region,
                                             "marks": [{"at": name, "color": "#00ff00"}]}])
    assert np.subtract(_green_ring(got), np.array(got["drawn"]["size_px"]) / 2) == pytest.approx([0, 0], abs=8)


# ── what needs a look ──

def test_the_problems_are_the_qc_views_with_its_reason_and_its_action(ctx):
    from review.features.nanowell import _agent_problems as problems, qc_compute as qc

    told = answer(ctx, "nanowell_problems")
    matrix = qc.plate_qc(problems.plate_records(ctx))
    assert told["counts"] == {state: matrix.counts.get(state, 0) for state in qc.QC_STATES}
    (lost,) = [row for row in told["problems"] if (row["well"], row["timepoint"]) == LOST]
    assert (lost["problem"], lost["timepoint_h"], lost["an_anchor_can_help"]) == ("not_addressed", 24.0, True)
    assert "No accepted fiducial" in lost["is"] and lost["do_this"].startswith("Click the middle of the central square")
    assert told["anchors"] == told["wells_to_run_again"] == []


def test_a_square_mistaken_at_every_timepoint_of_a_well_is_a_problem_of_its_own(ctx):
    doubted = answer(ctx, "nanowell_problems", problems=["sources_disagree"])["problems"]
    assert ("B01", "0h") in {(row["well"], row["timepoint"]) for row in doubted} and "A01" not in {r["well"] for r in doubted}
    assert all(row["an_anchor_can_help"] and "may have taken another nanowell" in row["is"] for row in doubted)


def test_wells_and_kinds_narrow_the_list_and_a_wrong_name_is_refused(ctx):
    assert answer(ctx, "nanowell_problems", wells=["A01"])["problems"] == []
    assert answer(ctx, "nanowell_problems", problems=["contradicted"])["problems"] == []
    assert "H12" in refused(ctx, "nanowell_problems", wells=["H12"])


def test_triage_rows_are_the_pages(ctx):
    from review.features.home.triage import collect as tc

    told = answer(ctx, "qc_triage")
    assert len(told["rows"]) == len(tc.triage_rows(ctx)) > 0
    (row,) = [r for r in told["rows"] if (r["well"], r["timepoint"]) == LOST]
    assert (row["stage"], row["decision"]) == ("processing", "open") and "addressed" in row["problem"]
    assert answer(ctx, "qc_triage", wells=["A01"])["rows"] == []


# ── the picture ──

def test_the_first_picture_is_the_middle_of_the_montage_and_says_nothing_of_the_runs_choice(ctx, plate):
    shown = answer(ctx, "nanowell_anchor_view", well="B01", timepoint_h=0)
    drawn = shown["drawn"]
    image = drawn["stitched_image"]
    middle = ((image["left_um"] + image["right_um"]) / 2, (image["top_um"] + image["bottom_um"]) / 2)
    assert drawn["is_the_middle"] and drawn["names"] is None
    at = drawn["shows"]
    assert ((at["left_um"] + at["right_um"]) / 2, (at["top_um"] + at["bottom_um"]) / 2) == pytest.approx(middle, abs=2)
    told = json.dumps(drawn)
    assert not any(word in told for word in ("fiducial", "origin", "0,0", "address", "ring")), told
    block = json.loads((plate.out / "nanowells" / "B01_grid.json").read_text())
    taken = (block.get("timepoints") or block)["0h"]["fiducial"]["position_um"]
    assert all(str(round(v)) not in told for v in taken), "the run's guess, in numbers"
    rgb = pixels(shown)
    assert (rgb.max(axis=2) - rgb.min(axis=2)).max() == 0, "a grey picture: any mark on it would have a colour"


def test_it_centres_on_the_montage_where_the_array_does_not(ctx, plate):
    shown = answer(ctx, "nanowell_anchor_view", well="A02", timepoint_h=24)["drawn"]
    at = shown["shows"]
    centre = ((at["left_um"] + at["right_um"]) / 2, (at["top_um"] + at["bottom_um"]) / 2)
    assert math.dist(centre, plate.truth[LOST]) > 250 and shown["is_the_middle"]


def test_names_cover_a_place_the_run_missed_and_name_no_address(ctx, plate):
    path = plate.out / "nanowells" / "B01.csv"
    import pandas as pd

    table = pd.read_csv(path)
    truth = plate.truth[MISTAKEN]
    gone = (table["timepoint"] == "0h") & (np.hypot(table["well_x_um"] - truth[0], table["well_y_um"] - truth[1]) < 40)
    assert gone.sum() == 1
    table[~gone].to_csv(path, index=False)
    shown = answer(ctx, "nanowell_anchor_view", well="B01", timepoint_h=0, names=True)["drawn"]["names"]
    assert min(math.dist(at, truth) for at in shown.values()) < 15
    assert sorted(shown, key=lambda n: int(n[1:])) == list(shown) and all(n[0] == "n" and n[1:].isdigit() for n in shown)
    name = min(shown, key=lambda n: math.dist(shown[n], truth))
    choice = answer(ctx, "set_nanowell_anchor", well="B01", timepoint_h=0, name=name)["choice"]
    assert choice["the_run_detected_a_nanowell_there"] is False and "no obstacle" in choice["notes"][0]


def test_no_name_stands_off_the_stitched_image(ctx):
    asked = {"well": "A02", "timepoint_h": 24, "names": True, "across": 8}
    drawn = answer(ctx, "nanowell_anchor_view", **asked, center_x_um=1400.0, center_y_um=1400.0)["drawn"]
    edge = drawn["stitched_image"]
    assert drawn["shows"]["right_um"] > edge["right_um"] + 200, "the picture reaches past the image"
    assert drawn["names"] and all(x < edge["right_um"] and y < edge["bottom_um"] for x, y in drawn["names"].values())


def test_an_anchor_that_is_set_leaves_no_mark_on_the_picture(ctx):
    """It may have been set wrongly, and the next look is to be as free of it as the first."""
    asked = {"well": "B01", "timepoint_h": 0}
    first = pixels(answer(ctx, "nanowell_anchor_view", **asked))
    set_at(ctx, MISTAKEN, (741.0, 741.0))
    assert (pixels(answer(ctx, "nanowell_anchor_view", **asked)) == first).all()


def test_a_look_goes_where_it_is_sent(ctx):
    names = answer(ctx, "nanowell_anchor_view", well="A01", timepoint_h=0, names=True)["drawn"]["names"]
    name, at = next(iter(names.items()))
    close = answer(ctx, "nanowell_anchor_view", well="A01", timepoint_h=0, center_on=name, across=3)["drawn"]
    shows = close["shows"]
    assert ((shows["left_um"] + shows["right_um"]) / 2, (shows["top_um"] + shows["bottom_um"]) / 2) == pytest.approx(at, abs=3)
    assert not close["is_the_middle"] and not close["all_of_it_shown"]
    whole = answer(ctx, "nanowell_anchor_view", well="A01", timepoint_h=0, across=10)["drawn"]
    assert whole["all_of_it_shown"] and whole["is_the_middle"]
    assert (pixels(answer(ctx, "nanowell_anchor_view", well="A01", timepoint_h=0, across=3, picture_from="tiles")).std()) > 20


@pytest.mark.parametrize("asked, says", [
    ({"across": 30}, "from 2 to 24"), ({"center_x_um": 5000.0, "center_y_um": 0.0}, "outside the stitched image"),
    ({"center_x_um": 5.0}, "both center_x_um"), ({"center_on": "n999"}, "n999"),
    ({"center_on": "n9", "center_x_um": 5.0}, "not both"), ({"names": True, "across": 14}, "at most 13")])
def test_a_look_it_cannot_give_is_refused(ctx, asked, says):
    assert says in refused(ctx, "nanowell_anchor_view", well="A01", timepoint_h=0, **asked)


def test_a_picture_with_images_that_cannot_be_read_is_refused_not_black(ctx, monkeypatch):
    from review.features.nanowell import controller as nwc

    monkeypatch.setattr(nwc, "_want_tiles", lambda *_a: None)
    monkeypatch.setattr(nwc, "_load_tiles", lambda *_a, **_k: None)
    assert "Use the montage" in refused(ctx, "nanowell_anchor_view", well="A01", timepoint_h=0, picture_from="tiles")


def test_the_shape_is_named_once():
    assert view.FIDUCIAL_SHAPES[view.FIDUCIAL_SHAPE].startswith("a square")


# ── the anchor ──

def test_setting_one_says_what_the_run_took_and_what_the_other_timepoint_says(ctx, plate):
    images = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in plate.inp.glob("*.zip")}
    record = (plate.inp / "acquisition.json").read_bytes()
    told = set_at(ctx, MISTAKEN, plate.truth[MISTAKEN])
    assert told["before"]["set_by"] is None and told["after"]["set_by"] == "agent"
    assert read_anchors(anchors_path(plate.inp)) == {MISTAKEN: Anchor(*MISTAKEN, *plate.truth[MISTAKEN], made_by="agent")}
    took = told["choice"]["the_run_took"]
    assert (took["used"], took["same_nanowell"], took["nanowells_apart"]) == (True, False, 1.0)
    (other,) = told["choice"]["other_timepoints"]["compared"]
    assert (other["timepoint"], other["same_nanowell"]) == ("24h", False) and told["choice"]["other_timepoints"]["agree"] is False
    assert told["wells_to_run_again"] == ["B01"] and told["choice"]["notes"] == []
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in plate.inp.glob("*.zip")} == images
    assert (plate.inp / "acquisition.json").read_bytes() == record


def test_where_the_run_took_nothing_it_says_so_and_a_far_choice_is_unusual_not_refused(ctx, plate):
    addresses, sites = plate.sites["A02", "0h"]
    far = max(sites, key=lambda s: math.dist(s, (741, 741)))
    choice = set_at(ctx, ("A02", "0h"), far)["choice"]
    assert any("unusual" in note for note in choice["notes"]) and choice["from_the_middle_nanowells"] > 3
    lost = set_at(ctx, LOST, plate.truth[LOST])["choice"]
    assert lost["the_run_took"] is None or lost["the_run_took"]["used"] is False
    assert lost["notes"] == []


def test_a_point_off_the_lattice_says_the_run_would_not_use_it(ctx, plate):
    x, y = plate.truth[MISTAKEN]
    choice = set_at(ctx, MISTAKEN, (x + 80, y))["choice"]
    assert choice["off_that_place_um"] > 43 and "without addresses" in choice["notes"][0]


def test_before_puts_back_what_was_there(ctx, plate):
    first = set_at(ctx, MISTAKEN, plate.truth[MISTAKEN])
    moved = set_at(ctx, MISTAKEN, (700.0, 700.0))
    assert moved["before"] == first["after"]
    back = answer(ctx, "set_nanowell_anchor", restore=moved["before"])
    assert back["after"] == first["after"] and back["choice"] is None
    assert answer(ctx, "set_nanowell_anchor", restore=first["before"])["after"]["set_by"] is None
    assert read_anchors(anchors_path(plate.inp)) == {}
    assert "nothing else" in refused(ctx, "set_nanowell_anchor", well="B01", restore=first["before"])
    assert "the dataset that is open" in refused(ctx, "set_nanowell_anchor", restore={**first["before"], "dataset": "/elsewhere"})


def test_a_persons_anchor_stays_unless_they_asked_and_comes_back_as_theirs(ctx, plate):
    path = anchors_path(plate.inp)
    set_anchor(path, *MISTAKEN, (741.0, 741.0))
    for asked in ({"x_um": 700.0, "y_um": 700.0}, {"clear": True}):
        assert "A person set the anchor" in refused(ctx, "set_nanowell_anchor", well="B01", timepoint_h=0, **asked)
    assert read_anchors(path)[MISTAKEN].position() == (741.0, 741.0)
    told = set_at(ctx, MISTAKEN, (700.0, 700.0), replace_the_persons=True)
    assert (told["before"]["set_by"], told["after"]["set_by"]) == ("person", "agent")
    assert answer(ctx, "set_nanowell_anchor", restore=told["before"])["after"]["set_by"] == "person"
    assert read_anchors(path)[MISTAKEN].made_by is None


def test_a_persons_click_makes_an_agents_anchor_theirs(ctx, plate):
    from review.features.nanowell import _agent_anchor_set as setting, controller as nwc

    set_at(ctx, MISTAKEN, (700.0, 700.0))
    nwc.set_anchor_at(setting._page(view.Shown(ctx, "B01", 0.0)), 741.0, 741.0)
    assert read_anchors(anchors_path(plate.inp))[MISTAKEN] == Anchor(*MISTAKEN, 741.0, 741.0)


@pytest.mark.parametrize("asked, says", [
    ({}, "Give the well"), ({"well": "B01", "timepoint_h": 0}, "Give one of"),
    ({"well": "B01", "timepoint_h": 0, "clear": True, "name": "n3"}, "Give one of"),
    ({"well": "B01", "timepoint_h": 0, "x_um": 3.0}, "both x_um and y_um"),
    ({"well": "B01", "timepoint_h": 0, "name": "0,0"}, "0,0"),
    ({"well": "B01", "timepoint_h": 0, "clear": True}, "none to clear")])
def test_a_change_it_cannot_make_is_refused_and_writes_nothing(ctx, plate, asked, says):
    assert says in refused(ctx, "set_nanowell_anchor", **asked)
    assert not anchors_path(plate.inp).exists()


def test_it_is_refused_while_a_window_has_the_dataset_open(ctx, plate, monkeypatch):
    from agent import open_windows

    def open_in_a_window(folder):
        raise Refused(f"open: {folder}")

    monkeypatch.setattr(open_windows, "refuse_if_open", open_in_a_window)
    with pytest.raises(Refused, match="open: "):
        set_at(ctx, MISTAKEN, (700.0, 700.0))
    assert not anchors_path(plate.inp).exists()

def test_the_other_timepoints_are_compared_by_the_stage_and_a_contradicted_one_is_not(ctx, plate, monkeypatch):
    """A well whose stage stood 172 um further right at 24h shows the same nanowell one place over there."""
    from types import SimpleNamespace

    from review.features.nanowell import _agent_anchor_set as setting

    shown = view.Shown(ctx, "B01", 0.0)
    blocks = shown.data.grids["B01"]
    at = setting.origin_at(shown.data, "B01", "24h")
    here = blocks["0h"].get("stage_offset_um") or (0.0, 0.0)
    blocks["0h"]["stage_offset_um"] = blocks["24h"]["stage_offset_um"] = here
    assert setting._others(ctx, shown, at)["agree"] is True
    blocks["24h"]["stage_offset_um"] = (here[0] + shown.pitch, here[1])
    assert setting._others(ctx, shown, at)["agree"] is False
    assert setting._others(ctx, shown, (at[0] + shown.pitch, at[1]))["agree"] is True
    denied = SimpleNamespace(cells={("B01", "24h"): SimpleNamespace(state=setting.qc.CONTRADICTED)})
    monkeypatch.setattr(setting.qc, "plate_qc", lambda _records: denied)
    assert setting._others(ctx, shown, at)["compared"] == []


def test_an_anchor_that_cannot_be_saved_is_a_refusal(ctx, plate, monkeypatch):
    import util.nanowell_anchors as anchors

    def full(*_args, **_more):
        raise OSError("no space left")

    monkeypatch.setattr(anchors, "set_anchor", full)
    with pytest.raises(Refused, match="could not be saved.*no space left.*Nothing was changed"):
        set_at(ctx, MISTAKEN, (700.0, 700.0))


# ── the run for them ──

@pytest.fixture
def runs(tmp_path, monkeypatch):
    from analyze import agent_run

    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))
    return agent_run


def planned(runs, plate, **more):
    return runs.plan(PlanRun(path=str(plate.folder), run_on="this computer", rerun_for_anchors=True, **more))


def test_a_run_for_anchors_is_the_buttons(ctx, plate, runs):
    """Its wells and scope are what the button hands to Analyze, and its settings the recorded ones."""
    from types import SimpleNamespace

    from review.core import analyze_handoff
    from review.features.nanowell import full_montage_compute as fmc
    from review.features.nanowell._agent_anchor_set import Shown

    set_at(ctx, MISTAKEN, plate.truth[MISTAKEN])
    handed = {}
    shell = SimpleNamespace(_open_dataset_in_analyze=lambda path, info, **how: handed.update(how, path=path, info=info))
    page = SimpleNamespace(window=SimpleNamespace(window=lambda: shell), state=ctx.state)
    wells = fmc.wells_to_rerun(Shown(ctx, "B01", 0.0).data)
    assert analyze_handoff.open_in_analyze(page, force_wells=wells, only_wells=wells, incremental=False)
    plan = planned(runs, plate)
    assert plan["needs_an_answer"] == [], plan
    now = plan["settings"]["read_from_the_dataset"]
    assert plan["would_do"]["runs_wells"] == plan["would_do"]["replaces_wells"] == handed["only_wells"] == handed["force_wells"] == ["B01"]
    assert now["only_wells"] == ["B01"] and not now["incremental"] and not now["force"]
    recorded = handed["info"]["execution_options"]
    for key in ("nanowell_format", "nuclear_token", "fluor_tokens", "phase_token", "csv_prefix", "nanowell_segment_on"):
        assert now[key] == recorded[key], key
    assert float(now["nanowell_cell_diameter_um"]) == recorded["nanowell_cell_diameter_um"]
    assert plan["rerun_for_anchors"] == [{"well": "B01", "timepoint": "0h", "set_by": "agent",
                                          "x_um": plate.truth[MISTAKEN][0], "y_um": plate.truth[MISTAKEN][1]}]


def test_a_run_for_anchors_on_a_host_asks_for_what_the_buttons_does(ctx, plate, runs, tmp_path, monkeypatch, qtbot):
    """The whole request, each option of it, against the Analyze page's own form after *Re-run anchored wells…*. The last run was
    on a host, whose record holds what only a host is given."""
    from analyze.tab import AnalyzeTab
    from services.remote_config import RemoteHost, write_remote
    from tests._remotes import add_remote

    write_remote(RemoteHost(name="lab", ssh_alias="lab", compute_launcher="srun -p gpu --gres=gpu:1 --cpus-per-task=8"),
                 path=tmp_path / "remotes.toml")
    set_at(ctx, MISTAKEN, plate.truth[MISTAKEN])
    path = plate.out / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["execution_options"].update(no_run_check=True, no_auto_threshold=True, cpu_only=True, suspend_file="/home/somebody/x", input_dir="/home/somebody/.allwell-staging/datasets/1/",
                                     remote_batch_size=3,
                                     output_dir="/home/somebody/.allwell-staging/runs/1/out", remote_upload_ahead="well", workers=2)
    path.write_text(json.dumps(info))

    form = AnalyzeTab()
    qtbot.addWidget(form)
    form._apply_pipeline_info(info)
    form._input_edit.setText(str(plate.folder))
    form._existing_output_cb.setValue("skip")
    form._only_wells_edit.setText("B01")
    form._force_wells_edit.setText("B01")
    add_remote(form, "lab")
    page = form._collect_run_spec()
    agents = runs._work_out(PlanRun(path=str(plate.folder), run_on="lab", rerun_for_anchors=True)).spec

    from analyze.domain.run_options import same_setting

    ours, theirs = agents.runner_opts(), page.runner_opts()
    assert theirs["run_check"] and not theirs["cpu_only"] and (int(theirs["workers"]), int(theirs["remote_batch_size"])) == (2, 3)
    assert {k: (ours.get(k), theirs.get(k)) for k in {*ours, *theirs} if not same_setting(ours.get(k), theirs.get(k))} == {}
    assert (agents.remote_name, agents.cleanup_remote, agents.output_filter) == (page.remote_name, page.cleanup_remote, page.output_filter)


def test_moving_an_anchor_makes_it_another_plan(ctx, plate, runs):
    set_at(ctx, MISTAKEN, plate.truth[MISTAKEN])
    first = planned(runs, plate)["plan_id"]
    assert planned(runs, plate)["plan_id"] == first
    set_at(ctx, MISTAKEN, (700.0, 700.0))
    assert planned(runs, plate)["plan_id"] != first


def test_a_run_for_anchors_is_refused_where_there_is_none_or_with_anything_else(ctx, plate, runs):
    with pytest.raises(Refused, match="No anchor was set"):
        planned(runs, plate)
    set_at(ctx, MISTAKEN, (700.0, 700.0))
    with pytest.raises(Refused, match="goes with no settings"):
        planned(runs, plate, settings=RunSettings(plate="nanowell"))
    with pytest.raises(Refused, match="neither after_job nor replace"):
        planned(runs, plate, replace=True)


def test_a_recorded_setting_the_form_cannot_hold_is_named_and_nothing_is_planned(ctx, plate, runs):
    set_at(ctx, MISTAKEN, (700.0, 700.0))
    path = plate.out / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["execution_options"]["nanowell_segment_scale"] = "a rule of a later version"
    path.write_text(json.dumps(info))
    with pytest.raises(Refused, match="cannot be put back as they were.*nanowell_segment_scale"):
        planned(runs, plate)


@pytest.mark.parametrize("key, value, option", [
    ("nanowell_cell_diameter_um", 17.5, "nanowell_cell_diameter_um"), ("nanowell_occluded_below", 0.41, "nanowell_occluded_below"),
    ("nanowell_segment_on", "raw", "nanowell_segment_on"), ("csv_prefix", "mine", "csv_prefix"), ("workers", 3, "workers"),
    ("nanowell_cellpose_model", "cyto3", "nanowell_cellpose_model")])
def test_each_recorded_setting_is_in_force_again(ctx, plate, runs, key, value, option):
    set_at(ctx, MISTAKEN, (700.0, 700.0))
    path = plate.out / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["execution_options"][key] = value
    path.write_text(json.dumps(info))
    from analyze.domain.run_options import same_setting

    assert same_setting(planned(runs, plate)["settings"]["read_from_the_dataset"][option], value)


def test_what_the_last_run_settled_by_itself_is_settled_again(ctx, plate, runs, monkeypatch):
    """A radius scaled from the pixel size, and boxes that were empty, are left for the run to settle again."""
    set_at(ctx, MISTAKEN, (700.0, 700.0))
    path = plate.out / "pipeline_info.json"
    info = json.loads(path.read_text())
    recorded = info["execution_options"]
    assert (recorded["focus_min"], recorded["stardist_prob_thresh"]) == (0.0, -1.0)
    recorded.update(tophat_radius_nir=61, tophat_radius_fluor=61)
    block = {"method": "none", "pixel_size_um": 1.0, **{c: {"radius_px": 61, "source": "scaled", "radius_um": 61.0} for c in ("nir", "fluor")}}
    info["background_radius"] = recorded["background_radius"] = block
    path.write_text(json.dumps(info))
    from analyze import agent_anchor_rerun as rerun

    judge, seen = rerun._refuse_other_settings, {}
    monkeypatch.setattr(rerun, "_refuse_other_settings", lambda was, opts, *a, **k: (seen.update(opts), judge(was, opts, *a, **k)))
    planned(runs, plate)
    assert {key: seen[key] for key in ("stardist_prob_thresh", "stardist_nms_thresh", "tophat_radius_nir", "tophat_radius_fluor",
                                       "focus_min") if seen[key]} == {}


def test_a_briefing_leads_with_the_arrays_that_need_a_look(ctx):
    got = answer(ctx, "plate_briefing")
    problems = answer(ctx, "nanowell_problems")
    said = [f for f in got["look_first"] if f["look_with"].startswith("nanowell_problems")]
    assert {w for f in said for w in f["wells"]} == {p["well"] for p in problems["problems"]} and said
    assert all(f["how_much"] == "deal with first" for f in said)
    assert sum(f["well_timepoints"] for f in said) == len(problems["problems"])
    assert any(row["finding"].startswith("nanowell_not_addressed") for row in answer(ctx, "qc_triage")["rows"])
    assert not any(f["what"].startswith("nanowell not addressed") for f in got["look_first"]), "said once"


def test_a_value_of_a_nanowell_plate_is_explained_with_its_array(ctx):
    channel = answer(ctx, "plate_briefing")["dataset"]["channels"][0]
    told = answer(ctx, "explain_value", well="B01", channel=channel, timepoint_h=24.0)
    assert pixels(told).size and told["drawn"]["known_problems"]["nanowell_arrays"][0]["well"] == "B01"
    assert "stitched" in told["drawn"]["notes"][0]


def test_a_briefing_names_the_wells_whose_anchors_wait_for_a_run(ctx, plate):
    assert not [f for f in answer(ctx, "plate_briefing")["look_first"] if f["look_with"] == "plan_run"]
    set_at(ctx, ("B01", "24h"), plate.truth[("B01", "24h")])
    (waiting,) = [f for f in answer(ctx, "plate_briefing")["look_first"] if f["look_with"] == "plan_run"]
    assert waiting["wells"] == ["B01"]
