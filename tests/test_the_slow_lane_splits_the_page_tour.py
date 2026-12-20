"""The every-page test is run by its own runners in ``slow-lane.yml``, and together they run every case once.

``tests/test_every_page_renders.py`` is about 78 minutes of work, more than a round-robin shard's batch cap, so
``scripts/test_slow.sh`` leaves it out of the shards and ``.github/workflows/slow-lane.yml`` gives it matrix entries of its
own, each selecting cases by ``-k`` on their ids (``<dataset>-<screen>``). Nothing makes the entries add up to the roster:
a dataset or a screen added to ``tests/_page_datasets.py`` / ``tests/_screens.py`` that no entry selects is rendered
nowhere on GitHub, and an entry that overlaps another renders a case twice. This holds the sum, the cap arithmetic and the
exclusion from the shards.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from _pytest.mark.expression import Expression

from tests._page_datasets import DATASETS
from tests._screens import SCREENS

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "slow-lane.yml"
SLOW_SCRIPT = ROOT / "scripts" / "test_slow.sh"
FILE = "tests/test_every_page_renders.py"

#: Setting up a runner (checkout, Qt libraries, the test stack) and uploading the reports, in seconds, that a job's cap
#: must leave beyond its batch's cap: ~2-10 minutes were measured for the Qt libraries alone.
SETUP_MARGIN_S = 600


def _entries() -> list[dict]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["slow"]["strategy"]["matrix"]["include"]


def _page_tour_entries() -> list[dict]:
    return [entry for entry in _entries() if entry.get("every_page_k")]


def _selects(expression: str, case_id: str) -> bool:
    """``-k`` semantics: a name matches an identifier when it contains it."""
    return Expression.compile(f"({expression}) and not design_pending").evaluate(lambda ident: ident in case_id)


def test_every_case_is_selected_by_exactly_one_runner():
    case_ids = [f"{dataset}-{screen}" for dataset in DATASETS for screen in SCREENS]
    taken = {case: [entry["name"] for entry in _page_tour_entries() if _selects(entry["every_page_k"], case)]
             for case in case_ids}
    assert all(len(runners) == 1 for runners in taken.values()), (
        "every (dataset, screen) must be rendered by exactly one every-page runner in slow-lane.yml; "
        f"not once: { {case: runners for case, runners in taken.items() if len(runners) != 1} }")


def test_the_shards_leave_the_page_tour_to_its_runners():
    script = SLOW_SCRIPT.read_text(encoding="utf-8")
    assert re.search(rf"SEPARATE_FILES=\(.*{re.escape(FILE)}.*\)", script), (
        f"scripts/test_slow.sh must leave {FILE} out of the round-robin (SEPARATE_FILES), or a shard's batch cap kills it")
    assert not any("every_page_k" in entry and "shard" in entry for entry in _entries()), "an entry is both a shard and a slice"
    assert "--only tests/test_every_page_renders.py" in WORKFLOW.read_text(encoding="utf-8")


def test_no_runner_is_asked_to_hold_more_than_its_caps_allow():
    for entry in _entries():
        batch, job = entry["batch_seconds"], entry["job_minutes"] * 60
        assert batch + SETUP_MARGIN_S <= job, (
            f"{entry['name']}: the batch cap {batch} s leaves under {SETUP_MARGIN_S} s of the job's {job} s for setup")
    assert len({entry["artifact"] for entry in _entries()}) == len(_entries()), "two entries upload to one artifact name"
