"""The two live documents hold each level-2 heading once.

A doc edit that spliced a paragraph in with a string substitution once appended the rest of ``ARCHITECTURE.md`` a
second time (+19,246 lines, a second ``## Change history``), and nothing in the suite read it: every guard that
reads the document finds what it looks for in either copy.  A level-2 heading (a line starting ``## ``) that
appears twice is how that shows.  If a document ever needs the same ``##`` title twice, give one of them a
different title; there is no allowlist.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parents[1] / "_Docs" / "Markdowns"
LIVE_DOCS = ("ARCHITECTURE.md", "README_WellViewer.md")


def repeated_level2_headings(text: str) -> dict[str, int]:
    """``{heading: count}`` for every line starting ``## `` that occurs more than once.

    Code fences are deliberately not tracked: ``ARCHITECTURE.md`` holds an odd number of column-0 fence lines, so a
    fence toggle drifts out of step, and in the appended-copy case that hid every heading of the second copy.
    """
    counts: Counter[str] = Counter(line.strip() for line in text.splitlines() if line.startswith("## "))
    return {heading: n for heading, n in counts.items() if n > 1}


@pytest.mark.parametrize("name", LIVE_DOCS)
def test_a_live_document_repeats_no_level_two_heading(name):
    repeated = repeated_level2_headings((DOCS / name).read_text(encoding="utf-8"))
    assert not repeated, f"{name} repeats these `## ` headings (a spliced-in copy of the document?): {repeated}"
