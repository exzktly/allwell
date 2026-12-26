"""The MCP server with the real All-Well behind it, met by a real client (tracker row AG8).

``tests/test_agent_mcp_server.py`` holds the server to its rules with a worker that only pretends, and
``tests/test_agent_*_app.py`` hold the worker with no server in front. Here are the things only the pair can show: that a
dataset, its numbers and its pictures come through whole and leave the files alone, that what the app refuses reaches the
agent in the app's words, that a worker that dies is replaced with the same dataset open, and that a person who says no,
or cannot be asked, leaves nothing behind.

Slow lane: each test starts the app. It needs a second Python and skips without ``ALLWELL_AGENT_PYTHON``::

    ALLWELL_AGENT_PYTHON=<agent env>/bin/python scripts/test.sh tests/test_agent_mcp_real_worker.py -m ""
"""

from __future__ import annotations

import hashlib
import os
import signal
import threading
import time
from pathlib import Path

import pytest
import scipy.stats

from tests._agent_processes import gone
from tests._czi_fixture import plate_metadata_xml, plate_tiles, write_czi
from tests._real_agent import RealAgent, says_no, says_yes
from tests._standin_remote import field_plate
from tests.fixtures.compare_dataset import CTRL, DRUG, LEVEL, build_compare_dataset, by_hand

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300),
              pytest.mark.skipif(not Path("/proc/self/task").exists(), reason="finds the worker through /proc")]

GROUPS = [{"name": "Ctrl", "wells": CTRL}, {"name": "Drug", "wells": DRUG}]
AT = {"groups": GROUPS, "channel": "gfp", "timepoint_h": 24, "replicate_unit": "well"}
DRAWN = {"kind": "Bar Plots", "groups": GROUPS, "channel": "gfp", "timepoints_h": [24]}
WELCH = "t-test (Welch, unequal var)"


def _files(root: Path) -> dict:
    """Every file by content; the read cache beside the tables is All-Well's."""
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def _the_worker_dies(agent: RealAgent) -> None:
    """Between requests: the server has collected it. A request sent sooner is one that was not answered, as in the next."""
    worker = agent.worker()
    os.kill(worker, signal.SIGKILL)
    deadline = time.monotonic() + 10
    while Path(f"/proc/{worker}").exists():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def _the_worker_dies_answering(agent: RealAgent, tool: str, **arguments) -> str:
    """It is held still before the request is sent, so the request is in its hands when it dies."""
    worker = agent.worker()
    os.kill(worker, signal.SIGSTOP)
    end = threading.Timer(1.5, os.kill, (worker, signal.SIGKILL))
    end.start()
    said = agent.refused(tool, **arguments)
    end.join()
    assert gone(worker)
    return said


def test_a_dataset_is_read_and_survives_the_worker(tmp_path):
    data, other = build_compare_dataset(tmp_path / "data" / "plate"), build_compare_dataset(tmp_path / "other" / "plate")
    before = _files(data)
    a, b = (list(by_hand(data, wells, above=50.0).values()) for wells in (CTRL, DRUG))
    with RealAgent(tmp_path, [tmp_path / "data"]) as agent:
        assert "No dataset is open. Call open_dataset" in agent.refused("draw_plot", **DRAWN)
        assert f"{other} is outside the folders" in agent.refused("open_dataset", path=str(other))
        assert "not been briefed" in agent.refused("plate_briefing", path=str(data)), "answered with no dataset open"
        opened = agent.do("open_dataset", path=str(data))
        assert "plate briefing" in opened.pop("tell_the_person")
        assert (opened["wells"], opened["timepoints_h"]) == (sorted(LEVEL), [0.0, 24.0, 48.0])
        assert [c["name"] for c in opened["channels"]] == ["gfp", "mcherry", "dapi"]
        assert f"{other} is outside the folders" in agent.refused("open_dataset", path=str(other))
        assert agent.do("describe_dataset") == opened, "a folder that was refused leaves the open dataset open"
        briefed = agent.do("plate_briefing")
        kept = agent.do("plate_briefing", path=str(data))
        assert briefed["dataset"]["wells"] == len(LEVEL) and kept["look_first"] == briefed["look_first"]
        value = agent.do("explain_value", well="A01", channel="gfp", timepoint_h=24.0)["drawn"]
        assert value["value"] and any("There is no picture" in note for note in value["notes"])

        # The app's own refusals, with the names that do exist.
        said = agent.refused("compare_groups", **{**AT, "channel": "yfp"}, test=WELCH)
        assert "yfp" in said and "Available: gfp, mcherry, dapi" in said
        said = agent.refused("draw_plot", **{**DRAWN, "groups": [{"name": "Ctrl", "wells": ["A01", "H12"]}]})
        assert "H12" in said and f"Available: {', '.join(sorted(LEVEL))}" in said

        compared = agent.do("compare_groups", **AT, test=WELCH)
        assert compared["comparisons"][0]["p"] == pytest.approx(float(scipy.stats.ttest_ind(a, b, equal_var=False).pvalue))
        drawn = agent.call("draw_plot", **DRAWN)
        (picture,) = drawn.pictures
        assert picture.startswith(b"\x89PNG") and len(picture) > 5000
        assert [(v["group"], v["n"]) for v in drawn.data["drawn"]["values"]] == [("Ctrl", 3), ("Drug", 2)], "B03 has no cells at 24 h"
        assert [v["value"] for v in drawn.data["drawn"]["values"]] == pytest.approx([sum(a) / len(a), sum(b) / len(b)])

        _the_worker_dies(agent)
        again = agent.do("compare_groups", **AT, test=WELCH)
        notices = again.pop("server_notices")
        assert again == compared, "the same dataset is open again, and the answer is the same"
        assert len(notices) == 2 and "started again" in notices[0] and notices[1].startswith(f"{data} was reopened")
        # A figure lives in the worker that drew it. Its id must not come to mean another figure.
        said = agent.refused("save_plot", figure_id=drawn.data["figure_id"], title="Lost")
        assert f"There is no figure '{drawn.data['figure_id']}' to save" in said

        said = _the_worker_dies_answering(agent, "compare_groups", **AT, test=WELCH)
        assert "compare_groups was not answered: All-Well stopped" in said and "The next request starts it again" in said
        again = agent.do("describe_dataset")
        assert "during compare_groups" in again.pop("server_notices")[0] and again == opened
        assert "server_notices" not in agent.do("describe_dataset"), "said once"
        assert agent.asked == [], "reading asks the person nothing"
        last = agent.worker()
    assert gone(last), "the session took its worker with it"
    assert _files(data) == before


def _czi(folder: Path) -> Path:
    folder.mkdir(parents=True)
    write_czi(folder / "run.czi", plate_tiles(wells=2, fovs=1, timepoints=1, channels=2),
              xml=plate_metadata_xml(scene_wells={0: "A01", 1: "B02"}, channels=["DAPI", "GFP"]))
    return folder


@pytest.mark.parametrize("person", ["says no", "cannot be asked"])
def test_without_a_yes_nothing_is_begun(tmp_path, person):
    """The plans are the real ones, for work that would really start. What they leave is an empty state and the raw files."""
    data = tmp_path / "data"
    source, (images, results) = _czi(data / "czi"), field_plate(data, ("A01", "A02"))
    before = _files(data)
    cannot = person == "cannot be asked"
    with RealAgent(tmp_path, [data], person=says_yes if cannot else says_no, can_ask=not cannot) as agent:
        convert = {"source": str(source), "destination": str(data / "made")}
        run = {"path": str(images.parent), "settings": {"plate": "ordinary", "segmentation_method": "classical_threshold"}}
        for plan, start, ask in (("plan_conversion", "start_conversion", convert), ("plan_run", "start_run", run)):
            planned = agent.do(plan, **ask)
            assert planned["plan_id"] and planned["needs_an_answer"] == []
            said = agent.refused(start, **ask, plan_id=planned["plan_id"])
            assert "Nothing was started" in said
            assert ("has no way to ask them" if cannot else "the request for the person's approval was declined") in said
        if cannot:
            assert agent.asked == []
        else:
            conversion, analysis = agent.asked
            assert f'From: "{source}"' in conversion and str(data / "made") in conversion
            assert str(images) in analysis and str(results) in analysis
        assert not list(agent.state.rglob("job.json")), "no job was made"
    assert _files(data) == before and not (data / "made").exists()
