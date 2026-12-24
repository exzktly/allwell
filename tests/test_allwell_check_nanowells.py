"""``allwell_check.py`` on nanowell plates: the painted plate of ``tests/test_agent_anchors.py`` as a finished dataset, and CZI
files converted and analysed as a trial run, with the suite's stand-in for Cellpose.

The dataset's **A02** has no addresses at 24h, and at both timepoints of **B01** the run took a nanowell with debris at its corners
for the central square, one nanowell from where it is. A person has set the anchor of A01 at 0h, where the run was right, and of B01
at 0h, where it was not.
"""

from __future__ import annotations

import json
import os
import textwrap

import pytest
from PIL import Image

from tests import _nanowell_anchor_plate as painted
from tests import _nanowell_czi_plate as scanned
from tests._repo_scan import REPO_ROOT
from tests._standin_remote import _NODE_SITECUSTOMIZE
from tests.test_allwell_check import _command, _items, _state_of
from util.nanowell_anchors import anchors_path, set_anchor

pytestmark = pytest.mark.timeout(400)


@pytest.fixture(scope="module")
def looked(tmp_path_factory):
    root, look = tmp_path_factory.mktemp("nanowells"), painted.Look
    built = painted.write_plate(root / "theirs", {
        ("A01", "0h"): look(cells=6), ("A01", "24h"): look(cells=8), ("A02", "0h"): look(cells=6),
        ("A02", "24h"): look(shift_um=(250, 200), clump=1.0),
        ("B01", "0h"): look(decoy=(1, 0), clump=1.0), ("B01", "24h"): look(decoy=(1, 0), clump=1.0)})
    with pytest.MonkeyPatch.context() as patch:
        painted.run(built, patch)
    for key in (("A01", "0h"), ("B01", "0h")):
        set_anchor(anchors_path(built.inp), *key, built.truth[key])
    before = _state_of(built.folder)
    said = _command(root, "--dataset", built.folder, "--pictures", "--output", root / "r")
    assert said.returncode == 0, said.stdout
    return {"out": root / "r", "said": said.stdout, "same": _state_of(built.folder) == before,
            "result": json.loads((root / "r" / "check.json").read_text(encoding="utf-8"))}


def test_the_arrays_are_counted_as_the_qc_view_counts_them(looked):
    arrays = _items(looked["result"], "dataset")["Nanowell arrays"]
    numbers = arrays["numbers"]
    counts = {c["class"]: c["timepoints"] for c in numbers["classes"] if c["timepoints"]}
    assert arrays["verdict"] == "PROBLEM" and sum(counts.values()) == numbers["timepoints"] == 6
    assert counts["not_addressed"] == 1 and numbers["needing_a_look"] == sum(
        counts.get(c, 0) for c in ("not_addressed", "anchor_waiting", "sources_disagree", "inconclusive"))
    lost = next(e for e in numbers["needs_a_look"] if e["class"] == "not_addressed")
    assert (lost["well"], lost["timepoint_h"], lost["from"]) == ("A02", 24.0, "nothing")
    # B01's square is a nanowell off the middle of its outline at both timepoints, and no other timepoint's is.
    assert numbers["square_to_outline_nanowells"]["on_another_nanowell"] == 2
    assert {"is": "conflict: the square is not where the array's outline puts the centre", "timepoints": 2} in numbers["evidence"]


def test_the_runs_choice_is_measured_against_the_anchors_set_by_hand(looked):
    by_hand = _items(looked["result"], "fiducials")["Squares set by hand"]
    assert by_hand["verdict"] == "PROBLEM" and "at 1 of 2 timepoints" in by_hand["says"]
    off = {(a["well"], a["timepoint_h"]): a["runs_square_off_by"] for a in by_hand["numbers"]["anchors"]}
    assert off["A01", 0.0] < 0.1 and 0.9 < off["B01", 0.0] < 1.1
    assert {a["set_by"] for a in by_hand["numbers"]["anchors"]} == {"person"}


def test_every_view_of_the_nanowells_is_held_against_the_page(looked):
    of = _items(looked["result"], "dataset")
    for view in ("distribution", "array", "extremes"):
        assert of[f"Nanowells, {view}: is Claude's the app's"]["verdict"] == "OK", of


def test_the_pictures_say_nothing_of_the_answers(looked):
    out = looked["out"]
    assert sorted(p.name for p in out.iterdir()) == ["check.json", "fiducial_answers.json", "plots_1.png", "squares_1.png"]
    with Image.open(out / "squares_1.png") as sheet:
        assert sheet.info == {} and max(sheet.size) <= 1500 and sheet.size[0] > 1400
    told = json.loads((out / "fiducial_answers.json").read_text(encoding="utf-8"))["answers"]
    assert [a["panel"] for a in told] == [1, 2, 3, 4, 5, 6]
    of = {(a["well"], a["timepoint_h"]): a for a in told}
    assert of["B01", 0.0]["shown_because"] == "an anchor was set by hand" and of["A02", 24.0]["shown_because"] == "needs a look"
    # The square is in the middle of the panel, and the run's choice a nanowell (a seventh of the panel) to its right.
    (x, y), (wrong_x, _y) = of["B01", 0.0]["set_by_hand_at"], of["B01", 0.0]["runs_square_at"]
    assert abs(x - 0.5) < 0.02 and abs(y - 0.5) < 0.02 and 0.11 < wrong_x - x < 0.16
    assert "fiducial_answers.json" not in looked["said"].split("Send these:")[1].split("Send this only after")[0]
    assert "fiducial_answers.json" in looked["result"]["send_later"]


def test_the_dataset_is_as_it_was(looked):
    assert looked["same"]


def test_a_trial_run_converts_and_measures_one_well(tmp_path):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "sitecustomize.py").write_text(textwrap.dedent(_NODE_SITECUSTOMIZE))
    scanned.write_plate(tmp_path / "scans", ["A01", "A02"])
    before = _state_of(tmp_path / "scans")
    ask = ("--czi", tmp_path / "scans", "--try-run")
    path = {"PYTHONPATH": os.pathsep.join(filter(None, (str(tmp_path / "site"), os.environ.get("PYTHONPATH")))),
            "AW_NODE_SEGMENTER_FROM": str(REPO_ROOT)}
    said = _command(tmp_path, *ask, "--nanowells", "100um", "--output", tmp_path / "r", **path)
    result = json.loads((tmp_path / "r" / "check.json").read_text(encoding="utf-8"))
    of = _items(result, "images")
    assert {name: item["verdict"] for name, item in of.items()} == dict.fromkeys(of, "OK"), said.stdout
    assert of["Convert one well"]["numbers"]["wells"] == ["A01"] and of["Convert one well"]["numbers"]["timepoints"] == 1
    assert of["Analyse it"]["numbers"]["wells_measured"] == ["A01"] and of["Analyse it"]["numbers"]["took_s"] > 0
    assert of["Open the trial run's results"]["numbers"]["cells"] > 100
    assert of["The trial run's nanowell arrays"]["numbers"]["timepoints"] == 1
    assert _state_of(tmp_path / "scans") == before
    assert (tmp_path / "r" / "not for sending" / "trial run" / "out").is_dir()


def test_a_trial_run_that_has_a_question_asks_it(tmp_path):
    """Without saying the plate is one of nanowells of a size, the run is not guessed at."""
    scanned.write_plate(tmp_path / "scans", ["A01"])
    _command(tmp_path, "--czi", tmp_path / "scans", "--try-run", "--setting", "plate=nanowell", "--output", tmp_path / "r")
    of = _items(json.loads((tmp_path / "r" / "check.json").read_text(encoding="utf-8")), "images")
    assert of["Analyse it"]["verdict"] == "NOT CHECKED" and "--setting nanowell_format=" in of["Analyse it"]["says"], of["Analyse it"]
    assert of["What the trial run found"]["verdict"] == "NOT CHECKED"
