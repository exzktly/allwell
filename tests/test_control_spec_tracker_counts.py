"""The control-spec tracker's counts come from its own rows (CLAUDE.md §6.1 rule 3).

``_Docs/Markdowns/CONTROL_SPEC_TRACKER.md`` carries one row per page, dialog and piece of machinery, each with a
state. Its *Counts* section is checked against those rows here, so a row moved to ``done`` without the count
following — or a count edited to read better than the rows — fails. A row is ``done`` only with evidence, so every
``done`` row names a test file that exists.
"""

from __future__ import annotations

import re
from collections import Counter

from tests._repo_scan import REPO_ROOT

TRACKER = REPO_ROOT / "_Docs" / "Markdowns" / "CONTROL_SPEC_TRACKER.md"
STATES = ("done", "doing", "todo", "declined")
_ROW = re.compile(r"^\|\s*([A-Z]+\d+[a-z]?)\s*\|(.*)\|\s*(done|doing|todo|declined)\s*\|(.*)\|\s*$", re.M)


def _rows():
    return _ROW.findall(TRACKER.read_text(encoding="utf-8"))


def test_the_row_ids_are_unique():
    ids = [row[0] for row in _rows()]
    assert ids and len(ids) == len(set(ids)), [i for i, n in Counter(ids).items() if n > 1]


def test_the_counts_are_the_rows_counted():
    text = TRACKER.read_text(encoding="utf-8")
    block = re.search(r"<!-- counts -->(.*?)<!-- /counts -->", text, re.S)
    assert block, "the tracker has lost its counts block"
    written = {k: int(v) for k, v in re.findall(r"^(\w+): (\d+)$", block.group(1), re.M)}
    counted = Counter(row[2] for row in _rows())
    assert written == {state: counted.get(state, 0) for state in STATES}


def test_a_done_row_names_a_test_that_exists():
    for row_id, _item, state, evidence in _rows():
        if state != "done":
            continue
        named = re.findall(r"`(tests/[\w/]+\.py)", evidence)
        assert named, f"{row_id} is done with no test named as its evidence"
        for path in named:
            assert (REPO_ROOT / path).is_file(), f"{row_id} names {path}, which does not exist"
