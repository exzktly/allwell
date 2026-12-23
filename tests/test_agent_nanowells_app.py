"""``draw_nanowells`` and ``test_nanowells`` asked of the real worker process, as its MCP server asks.

Slow lane: it starts the app once. What the answers hold is ``tests/test_agent_nanowells.py``; this is that they arrive
from a dataset the app opened itself, with its rules, and that nothing of one dataset is in the next one's answer.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest

from tests._agent_worker import AgentProcess
from tests.fixtures.compare_dataset import build_compare_dataset
from tests.test_agent_nanowells import CONTROL, COUNTS, DRUG, TWO
from tests.test_nanowell_page import _write_nanowell_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

EDGE = {"nanowell": {"subset": {"match": "any", "conditions": [{"field": "ring", "op": "ge", "a": 20}]},
                     "moving": 3, "control": "Drug"}}


def _snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def test_the_worker_draws_and_tests_the_open_plates_nanowells(tmp_path):
    counts = {w: COUNTS[w] for w in CONTROL + DRUG}
    plain = _write_nanowell_dataset(tmp_path / "plain", counts=counts)
    (plain / "persistence.json").unlink()
    edge = _write_nanowell_dataset(tmp_path / "edge", counts=counts)
    (edge / "persistence.json").write_text(json.dumps(EDGE))
    cells = build_compare_dataset(tmp_path / "cells")
    before = [_snapshot(p) for p in (plain, edge)]
    drawn = {"groups": TWO, "metric": "n", "timepoint_h": 10}
    with AgentProcess(tmp_path) as worker:
        assert {"draw_nanowells", "test_nanowells", "nanowell_test_design"} <= set(worker.hello["methods"])
        design = worker.ask("nanowell_test_design", control_wells=3, treatment_wells=[2])["result"]
        assert design["treatments"][0]["possible"] is False, "needs no dataset"
        assert worker.ask("draw_nanowells", **drawn)["error"]["message"].startswith("No dataset is open.")
        assert worker.ask("open_dataset", path=str(edge))["ok"]
        narrowed = worker.ask("draw_nanowells", **drawn)["result"]["drawn"]
        assert [r["nanowells"] for r in narrowed["values"]] == [2] * 7      # rings 20 and 21
        assert narrowed["rules"]["dataset"]["conditions"] == ["Ring (steps from the centre) ≥20"]
        assert "Moving average over 3 timepoints" in narrowed["saved_page_settings_not_applied"]

        assert worker.ask("open_dataset", path=str(plain))["ok"]
        answer = worker.ask("draw_nanowells", **drawn)["result"]
        assert base64.b64decode(answer["png"]).startswith(b"\x89PNG")
        assert [r["nanowells"] for r in answer["drawn"]["values"]] == [20] * 7
        assert answer["drawn"]["rules"]["dataset"] is None and answer["drawn"]["saved_page_settings_not_applied"] == []
        tested = worker.ask("test_nanowells", **drawn, control="Untreated")["result"]
        assert tested["drawn"]["verdicts"] == [{"treatment": "Drug", "verdict": "rare responders detected"}]
        assert len(tested["more_png"]) == len(tested["drawn"]["pictures"]) - 1 > 0
        assert worker.ask("test_nanowells", **drawn, control="Untreated")["result"]["drawn"] == tested["drawn"]

        assert worker.ask("open_dataset", path=str(cells))["ok"]
        assert "This dataset has no nanowells" in worker.ask("draw_nanowells", **drawn)["error"]["message"]
    assert [_snapshot(p) for p in (plain, edge)] == before
