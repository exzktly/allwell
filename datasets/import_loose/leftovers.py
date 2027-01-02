"""What an in-place run does with the images it finds beside a well's archive, before it may say that the folder is finished.

An image that the archive holds is deleted, one that it does not hold is added to it, and one that it holds differently
stays where it is and is named. Nothing is compared with, added to or deleted for an archive that does not read back whole.
"""

from __future__ import annotations

import io
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import tifffile

from datasets.import_loose.import_loose_compute import plane_groups, plane_indices, some
from pipeline.zstack import read_plane_indices, read_stack
from util.zip_write import atomic_zip, replace_folder_with_archive


#: What reading a damaged archive raises. Bytes that are wrong inside a member can fail to decompress before its check is made.
UNREADABLE = (OSError, EOFError, zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError)


class NotFinished(ValueError):
    """A run zipped what it could, and the folder still holds images that are in no archive. The mark stays."""


@dataclass(frozen=True)
class Settled:
    """What became of the images beside one archive."""

    added: int = 0
    problem: str = ""


def damage(archive: Path) -> str:
    """Why *archive* is not whole, or ``""``: it opens, and every member reads back intact."""
    try:
        with zipfile.ZipFile(archive) as zf:
            bad = zf.testzip()
    except UNREADABLE as exc:
        return str(exc) or type(exc).__name__
    return f"its member {bad} does not read back intact" if bad else ""


def _holds(packed: bytes, path: Path, index: int | None) -> bool:
    """Whether the member *packed* is the image *path*, or a stack whose plane of the original *index* is."""
    if packed == path.read_bytes():
        return True
    if index is None:
        return False
    try:
        stack, plane = read_stack(io.BytesIO(packed)), read_stack(path)
        pages = read_plane_indices(io.BytesIO(packed))
    except (OSError, ValueError, tifffile.TiffFileError):       # a member that is no image, or an image that is not
        return False
    pages = list(range(len(stack))) if pages is None else pages
    plane = plane[0] if plane.ndim == 3 else plane
    return stack.ndim == 3 and index in pages and bool((stack[pages.index(index)] == plane).all())


def _grow(archive: Path, groups: dict[str, list[Path]], indices: dict[str, list[int] | None],
          write_member: Callable) -> None:
    """Publish *archive* again with the members *groups* beside those it has."""
    with atomic_zip(archive) as new:
        with zipfile.ZipFile(archive) as old:           # closed before the new one takes its name
            new.comment = old.comment
            for info in old.infolist():
                new.writestr(info, old.read(info), compress_type=info.compress_type)
        for member, files in groups.items():
            write_member(new, member, files, indices[member] or [])


def settle(well: str, archive: Path, files: list[Path], *, loose: bool, schema: list[str], sep: str, base: int,
           write_member: Callable, falls_short: Callable) -> Settled:
    """Bring the images *files* of *well* into its *archive*, or say why they are not in it. They are in the well's folder, or
    *loose* in the folder being zipped. *base* is the number the first plane carries in the archives. *write_member* and *falls_short* are
    ``apply``'s, which write and check every archive."""
    folder = files[0].parent
    where = f"{folder.name}/"
    if why := damage(archive):
        return Settled(problem=(
            f"{well}: {archive.name} is damaged ({why}), so {len(files)} image(s) in {where} were left there. Move {archive.name} "
            f"out of {archive.parent.name}/ and run again to zip them."))
    stacking = "z" in schema
    groups, _no_plane = plane_groups(files, schema, sep)
    new: dict[str, list[Path]] = {}
    indices: dict[str, list[int] | None] = {}
    there: list[Path] = []
    other: list[Path] = []
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        for member, group in groups.items():
            numbers = plane_indices(group, schema, sep, base) if stacking else [None] * len(group)
            if member not in names and all(n is None or n >= 0 for n in numbers):
                new[member], indices[member] = group, numbers if stacking else None
                continue
            if member not in names:
                other += group
                continue
            packed = zf.read(member)
            for path, number in zip(group, numbers):
                (there if _holds(packed, path, number) else other).append(path)
    if new:
        _grow(archive, new, indices, write_member)
        added = [path for group in new.values() for path in group]
        if short := falls_short(archive, added, groups=new if stacking else None) or damage(archive):
            return Settled(problem=f"{well}: {archive.name} was written again but {short}; its originals in {where} were kept.")
        there += added
    if loose:
        for path in there:
            path.unlink()
    else:
        replace_folder_with_archive(folder, there)
    problem = ""
    if other:
        names = some([p.name for p in other])
        problem = (f"{well}: the stack already in {archive.name} does not hold {names}, left in {where}. " if stacking else
                   f"{well}: {archive.name} already holds another image under the name of {names}, left in {where}. ")
        problem += f"Take what is left out of {where}{'' if stacking else ', or rename it,'} and run again."
    return Settled(sum(map(len, new.values())), problem)
