"""What Subset looks at in the wells' own archives before it rewrites or copies them, and before a rewrite takes one's place.

Every check raises :class:`ArchiveProblem`, whose message is for the person. The first is asked while planning, before
anything is written: an edit in place that stops at an archive it cannot cut could never be finished.
"""

from __future__ import annotations

import contextlib
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path

#: ``(the well, its archive)``. A well kept as a folder has no archive, and a folder cannot hold one name twice.
Archives = Iterable[tuple[str, Path]]


class ArchiveProblem(ValueError):
    """An archive cannot be used as it is. The message is user-facing."""


@contextlib.contextmanager
def _reading(well: str, archive: Path):
    try:
        with zipfile.ZipFile(archive) as zf:
            yield zf, [info for info in zf.infolist() if not info.is_dir()]
    except (OSError, zipfile.BadZipFile) as exc:
        raise ArchiveProblem(f"Well {well}'s archive {archive.name} can't be read ({exc}). Nothing was changed.") from exc


def refuse_ambiguous_archives(archives: Archives, keeps: Callable[[str], bool], *, in_place: bool, cuts_planes: bool) -> None:
    """Refuse an archive that holds one name twice with different contents, when only one of the two would be written.

    A zip can, and every reader then gives the later one, while a rewrite or a copy writes each name once and takes the first.
    In place the other image would be gone for good, without having been named among what is removed; a copy would hold the one
    nothing has read. The same bytes twice are one image. An archive that cannot be read is refused for the same reason.
    """
    for well, archive in archives:
        with _reading(well, archive) as (_zf, infos):
            kept = [info for info in infos if keeps(info.filename)]
        if in_place and len(kept) == len(infos) and not cuts_planes:
            continue        # it is not rewritten
        seen: dict[str, tuple[int, int]] = {}
        for info in kept:
            content = (info.CRC, info.file_size)
            if seen.setdefault(info.filename, content) != content:
                raise ArchiveProblem(
                    f"Well {well}'s archive {archive.name} holds two different files called {info.filename!r}. "
                    + ("Editing in place would keep one of them and delete the other for good." if in_place else
                       "The new dataset would hold only one of them.")
                    + " Take one of the two out of the archive first. Nothing was changed.")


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
