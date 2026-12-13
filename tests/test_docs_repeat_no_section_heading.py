"""The two live documents hold each level-2 heading once.

A doc edit that spliced a paragraph in with a string substitution once appended the rest of ``ARCHITECTURE.md`` a
second time (+19,246 lines, a second ``## Change history``), and nothing in the suite read it: every guard that
reads the document finds what it looks for in either copy.  A level-2 heading (``## ``, outside code fences) that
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
    """``{heading: count}`` for every ``## `` heading outside a fenced code block that occurs more than once."""
    counts: Counter[str] = Counter()
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            counts[line.strip()] += 1
    return {heading: n for heading, n in counts.items() if n > 1}


@pytest.mark.parametrize("name", LIVE_DOCS)
def test_a_live_document_repeats_no_level_two_heading(name):
    repeated = repeated_level2_headings((DOCS / name).read_text(encoding="utf-8"))
    assert not repeated, f"{name} repeats these `## ` headings (a spliced-in copy of the document?): {repeated}"
