"""Every code fence in the live documents is closed, so no section renders as code.

ARCHITECTURE.md carried a fence opened by the fold-change data-flow diagram and never closed. Every later fence then
paired with the wrong partner, and three whole sections (Cross-cutting concerns, How-to guides, Debugging recipes)
rendered as one block of code text. Nothing failed: the file was still valid Markdown, only wrong. This guard reads
the fences the way a CommonMark renderer does (a line opening with up to three spaces and three backticks toggles a
block) and fails when a document ends inside one, or when a level-two heading falls inside one, which is the visible
symptom.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE_DOCS = (
    ROOT / "_Docs" / "Markdowns" / "ARCHITECTURE.md",
    ROOT / "_Docs" / "Markdowns" / "README_WellViewer.md",
    ROOT / "CLAUDE.md",
)
_FENCE = re.compile(r"^ {0,3}```")


def fence_problems(text: str) -> list[str]:
    """The fence faults in *text*: each level-two heading inside a code block, and an unclosed final block."""
    problems: list[str] = []
    open_at = 0
    for number, line in enumerate(text.split("\n"), 1):
        if _FENCE.match(line):
            open_at = 0 if open_at else number
        elif open_at and line.startswith("## "):
            problems.append(f"line {number}: heading {line!r} sits inside the code block opened at line {open_at}")
    if open_at:
        problems.append(f"the code block opened at line {open_at} is never closed")
    return problems


def test_every_live_document_closes_its_fences():
    found = {doc.name: fence_problems(doc.read_text(encoding="utf-8")) for doc in LIVE_DOCS}
    assert not any(found.values()), found


def test_the_guard_fires_on_an_unclosed_fence():
    text = "# Doc\n\n```\ndiagram\n\n## 10. Next section\n\nprose\n"
    assert fence_problems(text) == [
        "line 6: heading '## 10. Next section' sits inside the code block opened at line 3",
        "the code block opened at line 3 is never closed",
    ]


def test_the_guard_passes_closed_fences():
    assert fence_problems("# Doc\n\n```bash\nls\n```\n\n## 2. Next\n\n   ```\nx\n   ```\n") == []
