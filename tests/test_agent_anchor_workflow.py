"""Lost and mistaken central squares, found and mended by an agent, from CZI files to the right counts (tracker row AG61).

The session of ``tests/test_agent_workflow.py`` with its client, server, worker and stand-in Slurm host, over a painted plate
whose arrays go wrong in the two ways a run cannot mend:

* **A02** loses its square at 24h: cells cover it and the array lies off the middle of the images. The timepoint gets no
  addresses, so none of the well's nanowells can be followed over the day.
* **B01** has the square under cells at both timepoints, beside a round nanowell with debris at its corners, which the run takes
  for it. Every address of the well is another nanowell's, at both timepoints alike, so nothing contradicts it.
* **A01** is as it should be and must stay byte for byte.

What a reader of the picture has to do, seeing the square, is stood in for by the painter's knowledge of where it is. How often a
reader does see it is measured, not tested: the tracker has the numbers. It skips without ``ALLWELL_AGENT_PYTHON``::

    ALLWELL_AGENT_PYTHON=<agent env>/bin/python scripts/test.sh tests/test_agent_anchor_workflow.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from pathlib import Path

import pytest

from tests._real_agent import RealAgent

pytest.importorskip("PySide6")
pytest.importorskip("openpyxl")

from tests import _nanowell_anchor_plate as spoiled  # noqa: E402
from tests import _nanowell_czi_plate as painted  # noqa: E402
from tests.test_agent_workflow import HOST, SAID, _hashes, cluster, pytestmark  # noqa: E402, F401

WELLS, LOST, MISTAKEN = ["A01", "A02", "B01"], ("A02", "24h"), "B01"
#: The address the run gives the square of the mistaken well: that of the nanowell the debris is not at.
DECOY = (1, 0)


def _spoil(squares: dict):
    """What hides the squares; where each was goes in *squares*."""
    import numpy as np

    def over(well, timepoint, seen) -> None:
        places = dict(zip(seen.array.addresses, seen.sites_um))
        squares[well, timepoint] = tuple(float(v) for v in places[0, 0])
        look = spoiled.Look(clump=1.0)
        if (well, timepoint) == LOST or well == MISTAKEN:
            spoiled._paint_over(seen, places[0, 0], spoiled.PITCH * 0.6, spoiled._clump(look, np.random.default_rng(3)))
        if well == MISTAKEN:
            spoiled._paint_over(seen, places[DECOY], spoiled.PITCH * 0.6, spoiled._corner_chips(look))
    return over


def _counts(out: Path, well: str) -> dict[tuple[int, int], dict[str, int]]:
    """Each nanowell's count at each timepoint, by the address the run gave it; those without a count or an address left out."""
    found: dict = {}
    with (out / "nanowells" / f"{well}.csv").open() as table:
        for row in csv.DictReader(table):
            if row["nw_q"] and row["n_cells"]:
                found.setdefault((int(float(row["nw_q"])), int(float(row["nw_r"]))), {})[row["timepoint"]] = int(float(row["n_cells"]))
    return found


def _painted(plate, well: str) -> dict[tuple[int, int], dict[str, int]]:
    return {(q, r): dict(zip(painted.TIMEPOINTS, n)) for (w, q, r), n in plate.cells.items() if w == well}


def _followed(counts: dict) -> dict:
    return {at: n for at, n in counts.items() if len(n) == len(painted.TIMEPOINTS)}


def _as_the_app_tells(agent, well: str, places) -> dict[tuple[int, int], list]:
    """The same nanowells' counts over time, from the picture of them the Nanowells page makes."""
    answer = agent.call("nanowell_image", nanowells=[{"well": well, "q": q, "r": r} for q, r in places], channel="phase")
    assert not answer.is_error, answer.text
    return {(n["q"], n["r"]): [t["cells_counted"] for t in n["timepoints"]] for n in answer.data["drawn"]["nanowells"]}


def _analysed(agent, plate, folder: Path) -> Path:
    ask = {"source": str(plate.folder), "destination": str(folder / "plate")}
    begun = agent.do("start_conversion", **ask, plan_id=agent.do("plan_conversion", **ask)["plan_id"])
    assert agent.follow(begun["job_id"], limit_s=120)["state"] == "done"
    ask = {"path": str(folder / "plate"), "settings": SAID, "run_on": HOST}
    begun = agent.do("start_run", **ask, plan_id=agent.do("plan_run", **ask)["plan_id"])
    ended = agent.follow(begun["job_id"], limit_s=600)
    assert ended["state"] == "partial" and ended["result"]["partial_wells"] == ["A02"], ended
    return folder / "plate"


def _look_and_set(agent, well: str, hours: float, square) -> dict:
    """What the tools' own words ask for: the picture, the same with names, then the name of the square."""
    seen = agent.call("nanowell_anchor_view", well=well, timepoint_h=hours)
    assert not seen.is_error and len(seen.pictures) == 1, seen.text
    assert seen.data["drawn"]["is_the_middle"] and seen.data["drawn"]["names"] is None
    assert not any(word in json.dumps(seen.data) for word in ("fiducial", "origin", "0,0", "address"))
    names = agent.call("nanowell_anchor_view", well=well, timepoint_h=hours, names=True).data["drawn"]["names"]
    name = min(names, key=lambda n: math.dist(names[n], square))
    assert math.dist(names[name], square) < 15, "every place has a name, the one under cells too"
    return agent.do("set_nanowell_anchor", well=well, timepoint_h=hours, name=name)


@pytest.mark.timeout(900)
def test_lost_and_mistaken_squares_are_mended_and_the_counts_become_the_painted_ones(tmp_path, cluster, monkeypatch):  # noqa: F811
    monkeypatch.setenv("AW_NODE_KEEPS_MASKS", "1")
    data, squares = tmp_path / "data", {}
    plate = painted.write_plate(data / "czi", WELLS, off_middle={LOST: (250.0, 200.0)}, spoil=_spoil(squares))
    truth = {well: _painted(plate, well) for well in WELLS}

    with RealAgent(tmp_path, [data]) as agent:
        folder = _analysed(agent, plate, data)
        out, images = folder / "out", _hashes((folder / "in").glob("*.zip"))
        agent.do("open_dataset", path=str(folder))

        # Before: one well cannot be followed, and the other is followed wrongly while the run calls it good.
        before = {well: _counts(out, well) for well in WELLS}
        assert _followed(before["A01"]) == truth["A01"]
        assert _followed(before["A02"]) == {}, "no nanowell has an address at both timepoints"
        wrong = {at for at, n in _followed(before[MISTAKEN]).items() if n != truth[MISTAKEN].get(at)}
        assert len(wrong) > 30
        some = [at for at in sorted(wrong) if at in truth[MISTAKEN] and at not in ((0, 0), DECOY)][:4]
        told = _as_the_app_tells(agent, MISTAKEN, some)
        assert all(told[at] != list(truth[MISTAKEN][at].values()) for at in some)

        # What needs a look.
        problems = agent.do("nanowell_problems")
        assert {"well": "A02", "timepoint": "24h", "problem": "not_addressed", "an_anchor_can_help": True}.items() <= next(
            row for row in problems["problems"] if row["well"] == "A02" and row["timepoint"] == "24h").items()
        doubted = {(row["well"], row["timepoint"]) for row in problems["problems"]
                   if row["problem"] == "sources_disagree"}
        assert doubted and {well for well, _tp in doubted} == {MISTAKEN}
        assert "A02" in {row["well"] for row in agent.do("qc_triage")["rows"]}

        # The squares, by the pictures.
        lost = _look_and_set(agent, "A02", 24.0, squares[LOST])
        assert lost["choice"]["the_run_took"] is None or not lost["choice"]["the_run_took"]["used"]
        for hours, timepoint in ((0.0, "0h"), (24.0, "24h")):
            choice = _look_and_set(agent, MISTAKEN, hours, squares[MISTAKEN, timepoint])["choice"]
            assert (choice["the_run_took"]["used"], choice["the_run_took"]["nanowells_apart"]) == (True, 1.0)

        # The run again.
        untouched = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (out / "nanowells").glob("A01*.csv")}
        assert untouched
        plain = agent.do("plan_run", path=str(folder), run_on=HOST, settings=SAID)
        assert any("Anchors no run has used yet: A02, B01" in w and "rerun_for_anchors" in w for w in plain["warnings"])
        ask = {"path": str(folder), "run_on": HOST, "rerun_for_anchors": True}
        planned = agent.do("plan_run", **ask)
        assert planned["would_do"]["runs_wells"] == planned["would_do"]["replaces_wells"] == ["A02", "B01"], planned
        uploaded, asked = len(cluster.uploaded()), len(agent.asked)
        begun = agent.do("start_run", **ask, plan_id=planned["plan_id"])
        (question,) = agent.asked[asked:]
        assert "This runs wells AGAIN" in question and "RESULTS THAT WILL BE REPLACED (2): A02, B01" in question
        assert "Marks it uses (3): A02 at 24h (set by an AI agent), B01 at 0h (set by an AI agent)" in question
        ended = agent.follow(begun["job_id"], limit_s=600)
        assert (ended["state"], ended["result"]["shortfall"]) == ("done", None), ended
        assert "A01.zip" not in cluster.uploaded()[uploaded:]
        # The masks of the first run went to the host with the wells. Where the square was lost, every cell came from them. Where it
        # was mistaken, the array's edge moves with it, and so do the nanowells the well's template is taken over: what the
        # segmenter is given is not what it was.
        log = next(tmp_path.rglob(f"jobs/{begun['job_id']}/log.txt")).read_text()
        kept = re.findall(r"Well (\w+) — (\d+) of (\d+) segmenter input\(s\) had their cell masks from an earlier run, (\d+) segmented", log)
        assert {well for well, *_n in kept} == {"A02", "B01"}, log[-3000:]
        assert all(int(had) == int(asked_for) > 0 and made == "0" for well, had, asked_for, made in kept if well == "A02"), kept

        # After: every nanowell that can be followed has the painted counts, and the well nobody touched is what it was.
        agent.do("open_dataset", path=str(folder))
        after = {well: _followed(_counts(out, well)) for well in WELLS}
        for well, at_least in (("A02", 30), (MISTAKEN, 40)):
            hidden = (0, 0)                             # its own cells lie under the ones that cover the square
            measured = {at: n for at, n in after[well].items() if at != hidden}
            assert len(measured) >= at_least and measured == {at: truth[well][at] for at in measured}, well
        told = _as_the_app_tells(agent, MISTAKEN, some)
        assert told == {at: list(truth[MISTAKEN][at].values()) for at in some}
        assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (out / "nanowells").glob("A01*.csv")} == untouched
        left = agent.do("nanowell_problems")
        assert left["wells_to_run_again"] == []
        assert not [row for row in left["problems"] if row["problem"] in ("not_addressed", "contradicted", "sources_disagree")]

    assert _hashes((folder / "in").glob("*.zip")) == images
