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
from tests._track_build import in_this_build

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


def _selects(expression: str, *names: str) -> bool:
    """``-k`` semantics, on the exact string the workflow passes: an identifier matches when a name contains it, and
    case is ignored (pytest lowercases both sides)."""
    lowered = [name.lower() for name in names]
    return Expression.compile(expression).evaluate(lambda ident: any(ident.lower() in name for name in lowered))


#: What pytest's ``-k`` sees of the one test that reads every case together (its name and its module's).
DESIGN_PENDING_TEST = ("test_the_design_pending_findings_still_fire", "test_every_page_renders")


def test_every_case_is_selected_by_exactly_one_runner():
    case_ids = [f"{dataset}-{screen}" for dataset in DATASETS for screen in SCREENS]
    taken = {case: [entry["name"] for entry in _page_tour_entries()
                    if _selects(entry["every_page_k"], case, "test_every_page_renders")]
             for case in case_ids}
    assert all(len(runners) == 1 for runners in taken.values()), (
        "every (dataset, screen) must be rendered by exactly one every-page runner in slow-lane.yml; "
        f"not once: { {case: runners for case, runners in taken.items() if len(runners) != 1} }")


def test_every_runner_selects_a_case_and_leaves_the_design_pending_test_to_a_whole_run():
    case_ids = [f"{dataset}-{screen}" for dataset in DATASETS for screen in SCREENS]
    empty = []
    for entry in _page_tour_entries():
        if not any(_selects(entry["every_page_k"], case, "test_every_page_renders") for case in case_ids):
            # The tracked runner selects nothing in a build without Tracking (``DATASETS`` leaves ``tracked`` out
            # there). On GitHub the tree always has the feature, so it selects; in a deleted copy pytest collects
            # nothing for it and ``scripts/test_slow.sh`` fails the run ("No tests ran"), which is right.
            if "tracked-" in entry["every_page_k"].lower() and not in_this_build():
                continue
            empty.append(entry["name"])
    assert not empty, f"these every-page runners select no case, so they would run nothing: {empty}"
    reads_everything = [entry["name"] for entry in _page_tour_entries()
                        if _selects(entry["every_page_k"], *DESIGN_PENDING_TEST)]
    # Today a case-id selection already misses that test (its name carries no `<dataset>-` id), so the deselection is
    # redundant; it is required in words anyway, so a later `-k` on something its name does contain cannot pull it in.
    unnamed = [entry["name"] for entry in _page_tour_entries() if "not design_pending" not in entry["every_page_k"]]
    assert not unnamed, f"these runners' -k expression does not say `not design_pending`: {unnamed}"
    assert not reads_everything, (
        "a slice cannot judge `test_the_design_pending_findings_still_fire`, which reads every case at once; "
        f"these runners' -k expression does not deselect it: {reads_everything}")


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
