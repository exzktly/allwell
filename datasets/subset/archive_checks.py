"""What Subset looks at in a well's own archive before what it wrote takes its place. The message of an
:class:`ArchiveProblem` is for the person."""

from __future__ import annotations

import zipfile
from pathlib import Path

class ArchiveProblem(ValueError):
    """An archive cannot be used as it is. The message is user-facing."""


def read_back(staged: Path, expected: dict[str, tuple[int, int]]) -> None:
    """Read every file of *staged* to its end, and refuse it unless it holds just *expected*: ``{name: (CRC, size)}``."""
    try:
        with zipfile.ZipFile(staged) as zf:
            found = {info.filename: (info.CRC, info.file_size) for info in zf.infolist()}
            wrong = sorted(name for name in found.keys() | expected.keys() if found.get(name) != expected.get(name))
            bad = wrong[0] if wrong else zf.testzip()       # compares each file's bytes with its CRC
    except (OSError, zipfile.BadZipFile) as exc:
        raise ArchiveProblem(str(exc)) from exc
    if bad:
        raise ArchiveProblem(f"{bad} is not in it as it should be")
