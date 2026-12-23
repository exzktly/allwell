"""Each public archive's URL, size and SHA-256 are written in ``util/public_archives.py`` and nowhere else.

A second copy of one (a downloader of its own, a CI cache key spelled out) goes stale without anything failing.
The values searched for are read from the records, so this file holds none of them.
"""
from __future__ import annotations

from pathlib import Path

from tests._repo_scan import REPO_ROOT, python_sources, rel
from util.public_archives import ARCHIVES

RECORDS_FILE = "util/public_archives.py"


def scanned_files() -> list[Path]:
    """The application's Python, ``scripts/`` and the workflows. Tests may pin what they like."""
    return [*python_sources(), *sorted((REPO_ROOT / "scripts").glob("*")), *sorted((REPO_ROOT / ".github").rglob("*.yml"))]


def copies(files, archives) -> list[str]:
    """``file: what`` for every URL, hash or size of a record written in one of *files*."""
    found = []
    for path in files:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for name, archive in archives.items():
            for what, spellings in (("url", (archive.url,)), ("sha256", (archive.sha256,)),
                                    ("size", (str(archive.size), f"{archive.size:_}"))):
                if any(spelling in text for spelling in spellings):
                    found.append(f"{path.name}: {name} {what}")
    return found


def test_the_scan_reaches_the_records_and_the_places_a_copy_has_lived():
    names = {rel(p) for p in scanned_files() if p.is_relative_to(REPO_ROOT)}
    assert {RECORDS_FILE, "pipeline/zstack_measure.py", "scripts/fetch_public_data.py",
            ".github/workflows/ci.yml"} <= names


def test_no_archive_is_written_down_a_second_time():
    others = [p for p in scanned_files() if rel(p) != RECORDS_FILE]
    problems = copies(others, ARCHIVES)
    assert problems == [], "written outside util/public_archives.py:\n  " + "\n  ".join(problems)
