"""The user manual, one heading at a time.

The whole file is over a megabyte, more than a model can read at once, so what is offered is a list of its headings and
the text under each.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from agent.protocol import Refused

MANUAL = Path(__file__).resolve().parents[2] / "_Docs" / "Markdowns" / "README_WellViewer.md"

_HEADING = re.compile(r"(#{1,6})\s+(.*\S)")


@dataclass(frozen=True)
class Section:
    slug: str
    level: int
    title: str
    text: str


def sections(markdown: str) -> list[Section]:
    """Every heading with the text up to the next one, in order. A ``#`` inside a code block is not a heading."""
    cut: list[tuple[int, str, list[str]]] = []
    fenced = False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else _HEADING.match(line)
        if match:
            cut.append((len(match[1]), match[2], [line]))
        elif cut:
            cut[-1][2].append(line)
    out, used = [], {}
    for level, title, lines in cut:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "section"
        used[slug] = used.get(slug, 0) + 1
        if used[slug] > 1:
            slug = f"{slug}-{used[slug]}"
        out.append(Section(slug, level, title, "\n".join(lines).strip() + "\n"))
    return out


def contents(parts: list[Section]) -> str:
    listing = "\n".join(f"{'  ' * (s.level - 1)}- {s.title}: allwell://manual/{s.slug}" for s in parts)
    return f"All-Well's user manual, by section. Read one with its address.\n\n{listing}\n"


def section(parts: list[Section], slug: str) -> str:
    for part in parts:
        if part.slug == slug:
            return part.text
    raise Refused(f"The manual has no section {slug!r}. allwell://manual lists them.")
