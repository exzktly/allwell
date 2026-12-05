"""The documents carry no merge-conflict marker.

A conflict in ARCHITECTURE.md was once resolved by deleting the ``<<<<<<<`` and ``>>>>>>>`` lines and leaving the
``=======`` between them, in the middle of the module table; in Markdown that line ends the table, so every row
after it rendered as loose text. Nothing reads the documents for markers, so it sat on ``main`` unnoticed.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = sorted((ROOT / "_Docs" / "Markdowns").glob("*.md")) + [ROOT / "CLAUDE.md"]
MARKER = re.compile(r"^(<{7}|={7}|>{7}|\|{7})(\s|$)")


def markers_in(text: str) -> list[int]:
    """The 1-based line numbers of *text* that are a conflict marker (outside fenced code blocks)."""
    found, fenced = [], False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced and MARKER.match(line):
            found.append(number)
    return found


def test_no_document_carries_a_conflict_marker():
    bad = {doc.relative_to(ROOT).as_posix(): markers_in(doc.read_text(encoding="utf-8")) for doc in DOCS}
    bad = {name: lines for name, lines in bad.items() if lines}
    assert not bad, f"conflict markers left in the documents (file: lines): {bad}"


def test_the_check_sees_a_lone_separator_and_not_a_fenced_one():
    assert markers_in("| a | b |\n=======\n| c | d |\n") == [2]
    assert markers_in("<<<<<<< HEAD\nx\n>>>>>>> 1234567 (msg)\n") == [1, 3]
    assert markers_in("```\n=======\n```\n") == []
    assert markers_in("Title\n========\n") == []
