"""A nanowell plate analysed for an agent, through the real worker, a job and the real pipeline on rendered tiles.

Cellpose is not here: the pipeline's process counts cells with the suite's threshold stand-in, put there the way the
stand-in cluster does it (``tests/_standin_remote.py::_NODE_SITECUSTOMIZE``).
"""

from __future__ import annotations

import json
import textwrap

import pytest

from tests._agent_worker import AgentProcess
from tests._standin_remote import _NODE_SITECUSTOMIZE
from tests.test_agent_run import _follow, _hashes
from tests.test_nanowell_reanchor import _write_plate


@pytest.fixture
def stand_in_segmenter(tmp_path, monkeypatch):
    from tests._repo_scan import REPO_ROOT

    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "sitecustomize.py").write_text(textwrap.dedent(_NODE_SITECUSTOMIZE))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "site"))
    monkeypatch.setenv("AW_NODE_SEGMENTER_FROM", str(REPO_ROOT))


@pytest.mark.timeout(240)
def test_a_nanowell_plate_is_planned_from_its_record_and_measured(tmp_path, stand_in_segmenter):
    plate, _truth = _write_plate(tmp_path)
    raw, ask = _hashes(plate / "in"), {"path": str(plate), "settings": {"plate": "nanowell", "nanowell_format": "100um",
                                                                       "wells": ["A01", "B01"]}}
    with AgentProcess(tmp_path) as worker:
        planned = worker.ask("plan_run", **ask)["result"]
        assert planned["needs_an_answer"] == []
        read = planned["settings"]["read_from_the_dataset"]
        assert (read["nuclear_token"], read["fluor_tokens"], read["pixel_size_um"]) == ("PHASE", ["PHASE", "GFP"], 4.3)
        begun = worker.ask("start_run", **ask, plan_id=planned["plan_id"], approved=True)["result"]
        ended = _follow(worker, begun["job_id"], limit_s=200)
        assert ended["state"] == "done" and ended["result"]["wells_measured"] == ["A01", "B01"], ended
        again = worker.ask("plan_run", **ask)
        assert "nothing to run" in again["error"]["message"], again
    assert _hashes(plate / "in") == raw
    grid = json.loads((plate / "out" / "nanowells" / "A01_grid.json").read_text())
    assert {t["status"] for t in grid["timepoints"].values()} == {"ok"}
