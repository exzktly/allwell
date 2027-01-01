"""Which images of a folder that Zip Loose Folder was stopped in are still to be packed, from the archives' lists alone.

A stopped run can leave a well's folder beside its archive: the originals of a well it was deleting, or images that arrived
since. The page counts here what a finishing run would pack, and says what it would not. The run itself compares the images
(:mod:`~datasets.import_loose.leftovers`).
"""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from util.well_token import canonical_well_label


@dataclass(frozen=True)
class Sorted:
    """The images of a stopped folder, by what a finishing run does with them."""

    to_zip: dict[str, list[Path]] = field(default_factory=dict)
    #: ``(image, why it would not be packed)``.
    left_out: tuple[tuple[str, str], ...] = ()
    #: The images whose name, or whose stack, is there already: the archives' lists cannot say whether they are the same.
    beside: tuple[str, ...] = ()
    #: ``(archive, well folder)``.
    damaged: tuple[tuple[str, str], ...] = ()


def well_archives(folder: Path) -> dict[str, Path]:
    """``well -> archive`` of the archives directly in *folder* and of those a run has moved into its ``in/``."""
    places = [folder] if folder.name.lower() == "in" else [folder, folder / "in"]
    return {well: path for place in reversed(places) if place.is_dir() for path in place.iterdir()
            if path.suffix.lower() == ".zip" and path.is_file() and (well := canonical_well_label(path.stem))}


def sort_out(by_well: dict[str, list[Path]], folder: Path, member_of: Callable[[Path], str]) -> Sorted:
    """Sort the matched images *by_well* of the stopped *folder*. *member_of* gives the name an image is packed under."""
    archives = well_archives(folder)
    to_zip: dict[str, list[Path]] = {}
    left_out: list[tuple[str, str]] = []
    beside: list[str] = []
    damaged: list[tuple[str, str]] = []
    for well, files in by_well.items():
        grouped = {path.name: path for path in files if path.parent != folder}
        sizes: dict[str, int] = {}
        if well in archives:
            try:
                with zipfile.ZipFile(archives[well]) as zf:
                    sizes = {info.filename: info.file_size for info in zf.infolist()}
            except (OSError, zipfile.BadZipFile):
                damaged.append((archives[well].name, well))
                continue
        for path in files:
            member = member_of(path)
            if path.parent == folder and path.name in grouped:
                there = grouped[path.name]
                if path.stat().st_size == there.stat().st_size:
                    beside.append(path.name)
                else:
                    left_out.append((path.name, f"{there.parent.name}/ already holds an image of that name"))
            elif member not in sizes:
                to_zip.setdefault(well, []).append(path)
            elif member == path.name and path.stat().st_size != sizes[member]:
                left_out.append((path.name, f"{archives[well].name} already holds an image of that name"))
            else:
                beside.append(path.name)
    return Sorted(to_zip, tuple(left_out), tuple(beside), tuple(damaged))
