"""A lane narrowed to the files a change reaches is handed to pytest as one file, not as a thousand arguments.

pytest collects a named test file's directory again for every argument it is given: 1,155 selected fast-lane files
took 142 s to collect where the whole of ``tests/`` takes 12 s, and on CI every xdist worker paid it, which held the
fast lane past its 15-minute cap with nothing failing. ``scripts/test.sh`` therefore writes its selection to a file
and passes ``-p tests._lane_files --lane-files=<path>``, and that plugin skips every other test file while pytest
walks ``tests/`` once (CLAUDE.md §2).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

from tests._repo_scan import REPO_ROOT

_TEST_SH = REPO_ROOT / "scripts" / "test.sh"

#: Two small files whose tests are pure, so collecting them costs nothing.
_PICKED = ("tests/test_doc_version_sync.py", "tests/test_docs_carry_no_conflict_markers.py")


def _collect(args: list[str]) -> list[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-qq", "-p", "no:cacheprovider", "-m", "not slow", *args],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    return sorted(line for line in out.stdout.splitlines() if "::" in line)


def test_a_lane_file_collects_exactly_the_tests_its_files_hold(tmp_path):
    listed = tmp_path / "lane.txt"
    listed.write_text("\n".join(_PICKED) + "\n", encoding="utf-8")
    by_name = _collect(list(_PICKED))
    by_lane = _collect(["-p", "tests._lane_files", f"--lane-files={listed}"])
    assert by_name, "naming the two files collected nothing"
    assert by_lane == by_name
    assert {item.split("::")[0] for item in by_lane} == set(_PICKED)


def test_the_script_hands_a_selection_over_as_one_lane_file_and_never_as_arguments():
    text = _TEST_SH.read_text(encoding="utf-8")
    assert not re.search(r'set -- "\$\{SELECTED\[@\]\}"', text), (
        "scripts/test.sh passes a selection as arguments again; pytest re-collects tests/ once per argument")
    calls = re.findall(r"^\s*narrow_to_selected\s*$", text, re.M)
    # The fast lane, the gated lanes, a resumed run (ALLWELL_RESUME, scripts/lane_status.py --unsettled) and a long list
    # of files (--files-from). A gated lane run whole narrows to its roster on the line that found one, so it is not
    # among these.
    assert len(calls) == 4, ("the fast lane, the gated lanes, a resumed run and a long list of files should each narrow "
                             f"through the lane file: {calls}")
    assert 'LANE_ARGS=(-p tests._lane_files "--lane-files=$LANE_FILES")' in text, "the option must be one word, or pytest reads the path as a test"
    assert '"${LANE_ARGS[@]+"${LANE_ARGS[@]}"}"' in text
