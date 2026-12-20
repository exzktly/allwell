"""The slow lane's ``real-linker`` job runs the real tracking linker, and a skip there must read as a failure.

``tests/_track_real.py`` is the one helper that decides whether a real-linker test skips; ``ALLWELL_TRACK_REQUIRED=1``
makes it fail with the same reason. The workflow job sets that variable and names the tests the helper guards.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tests import _track_real as real_linker

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "slow-lane.yml"


def test_a_missing_linker_skips_without_the_variable(monkeypatch):
    monkeypatch.delenv(real_linker.REQUIRED_VAR, raising=False)
    with pytest.raises(pytest.skip.Exception, match="no_such_package is not installed here"):
        real_linker.require_packages("no_such_package")


def test_a_missing_linker_fails_with_the_reason_when_required(monkeypatch):
    monkeypatch.setenv(real_linker.REQUIRED_VAR, "1")
    with pytest.raises(pytest.fail.Exception, match="ALLWELL_TRACK_REQUIRED=1.*no_such_package is not installed here"):
        real_linker.require_packages("no_such_package")


def test_the_job_requires_the_linker_and_runs_every_test_that_asks_for_it():
    job = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["real-linker"]
    run_step = next(step for step in job["steps"] if step.get("name") == "Run the real-linker tests")
    assert run_step["env"]["ALLWELL_TRACK_REQUIRED"] == "1"
    assert job["env"]["ALLWELL_TRACK_PYTHON"].endswith("/.allwell-track-venv/bin/python")
    assert "timeout-minutes" in job
    asking = {p.name for p in WORKFLOW.parents[2].joinpath("tests").glob("test_*.py")
              if "_track_real" in p.read_text(encoding="utf-8") and p.name != Path(__file__).name}
    assert asking == {"test_track_step.py", "test_zstack_tracking_link.py", "test_zstack_public_tracking.py"}
    assert all(f"tests/{name}" in run_step["run"] for name in asking)
