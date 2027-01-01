"""What a run that finishes a stopped in-place one does with the images beside a well's archive, before it may say that the folder
is finished.

An image that the archive holds is deleted, one that it does not hold is added to it, and one that it holds differently
stays where it is and is named. :func:`may_go` alone decides that an image may be deleted, from what the archive on disk
reads back; nothing is compared with, added to or deleted for an archive that does not read back whole.
"""

from __future__ import annotations

import io
import shutil
import zipfile
import zlib
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import tifffile

from core.local_storage import format_bytes
from datasets.import_loose.import_loose_compute import pictures_in, plane_groups, plane_indices, some
from pipeline.zstack import read_plane_indices, read_stack, stack_header
from util.aw_safe import swallow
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


def _recorded_planes(packed: bytes) -> dict[int, np.ndarray]:
    """``original index -> plane`` of the stack *packed*; empty for a member that does not say which planes it holds."""
    with swallow("read a packed stack"):
        stack, pages = read_stack(io.BytesIO(packed)), read_plane_indices(io.BytesIO(packed))
        if stack.ndim == 3:
            return dict(zip(range(len(stack)) if pages is None else pages, stack))
    return {}


def _only_plane(path: Path) -> np.ndarray | None:
    """The image *path* when it is one plane and nothing else; ``None`` for one with more in it or that cannot be read."""
    with swallow(f"read {path.name}"):
        with tifffile.TiffFile(path) as tif:
            if len(tif.series) != 1 or pictures_in(path) != 1:
                return None
        plane = read_stack(path)
        return plane[0] if plane.ndim == 3 else plane
    return None


def same_values(packed: np.ndarray, plane: np.ndarray) -> bool:
    """Whether the two have one shape and every value, a value that is not a number being the same as another such."""
    return np.array_equal(packed, plane, equal_nan=packed.dtype.kind in "fc" and plane.dtype.kind in "fc")


def _same(packed: np.ndarray, plane: np.ndarray) -> bool:
    """Whether the two have one shape, type and every value."""
    return packed.dtype.newbyteorder("=") == plane.dtype.newbyteorder("=") and same_values(packed, plane)


def may_go(archive: Path, images: dict[Path, tuple[str, int | None]], alone: Collection[str]) -> tuple[set[Path], str]:
    """Which of *images* may be deleted because *archive* holds them, and why the archive is not whole, or ``""``.

    The one place that decides it. *images* gives each image's member and, under a schema with ``z``, its plane's original
    index. An image that is its own member is held when the bytes are the same. A plane is held when the stack records that
    plane with the same shape, type and values; a member with one plane records none, so a plane is held by it only when
    *alone* names it, the planes the run recorded that it packs by themselves."""
    if why := damage(archive):
        return set(), why
    held: set[Path] = set()
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        for member in {member for member, _index in images.values()} & names:
            packed = zf.read(member)
            planes: dict[int, np.ndarray] | None = None
            for path in (p for p, (of, _index) in images.items() if of == member):
                index = images[path][1]
                with swallow(f"compare {path.name} with {archive.name}"):
                    if index is None or path.name in alone:
                        if packed == path.read_bytes():
                            held.add(path)
                            continue
                    if index is None:
                        continue
                    if planes is None:
                        planes = _recorded_planes(packed)
                    plane = _only_plane(path) if index in planes else None
                    if plane is not None and _same(planes[index], plane):
                        held.add(path)
    return held, ""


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


def _size_packed(path: Path) -> int:
    """At most how many bytes *path* takes in an archive: a stack's planes are stored as they are, however they came."""
    with swallow(f"read the size of {path.name}"):
        rows, columns, dtype, depth = stack_header(path)
        return max(path.stat().st_size, rows * columns * dtype.itemsize * depth)
    return path.stat().st_size


def _no_room(archive: Path, added: list[Path]) -> str:
    """What the disk lacks for writing *archive* again with *added*, beside the one that is there, or ``""``."""
    needed = archive.stat().st_size + sum(map(_size_packed, added))
    needed += needed // 50
    free = shutil.disk_usage(archive.parent).free
    return "" if free >= needed else f"{format_bytes(needed)} are needed and {format_bytes(free)} are free"


def settle(well: str, archive: Path, files: list[Path], *, loose: bool, schema: list[str], sep: str, base: int,
           write_member: Callable, alone: Collection[str], pack_alone: Callable[[list[Path]], None]) -> Settled:
    """Bring the images *files* of *well* into its *archive*, or say why they are not in it. They are in the well's folder, or
    *loose* in the folder being zipped. *base* is the number the first plane carries in the archives. *write_member* is ``apply``'s,
    which writes every archive. *alone* is :func:`may_go`'s, and *pack_alone* records more of them before they are packed."""
    folder = files[0].parent
    where = f"{folder.name}/"
    stacking = "z" in schema
    groups, _no_plane = plane_groups(files, schema, sep)
    images: dict[Path, tuple[str, int | None]] = {}
    for member, group in groups.items():
        images.update(zip(group, ((member, i) for i in (
            plane_indices(group, schema, sep, base) if stacking else [None] * len(group)))))
    gone, damaged = may_go(archive, images, alone)
    if damaged:
        return Settled(problem=(
            f"{well}: {archive.name} is damaged ({damaged}), so {len(files)} image(s) in {where} were left there. Move {archive.name} "
            f"out of {archive.parent.name}/ and run again to zip them."))
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
    new = {member: group for member, group in groups.items()
           if member not in names and all(images[p][1] is None or images[p][1] >= 0 for p in group)}
    added = [path for group in new.values() for path in group]
    if new:
        if short := _no_room(archive, added):
            return Settled(problem=(
                f"{well}: {len(added)} image(s) in {where} are not in {archive.name}, and the disk has no room to write that zip "
                f"again with them: {short}. Nothing of this well was changed. Free some space and run again."))
        pack_alone([group[0] for group in new.values() if stacking and len(group) == 1])
        try:
            _grow(archive, new, {m: [images[p][1] for p in group] if stacking else None for m, group in new.items()}, write_member)
        except ValueError as exc:               # planes that make no stack, which is said of the image
            return Settled(problem=f"{well}: nothing was added to {archive.name}, and {where} was left as it was. {exc}")
        wanted = [path for path in images if path in gone or path in added]     # the archive on disk is another one now
        packed, damaged = may_go(archive, {path: images[path] for path in wanted}, alone)
        if len(packed) < len(wanted):
            lacks = damaged or f"it does not hold {some([p.name for p in wanted if p not in packed])}"
            return Settled(problem=f"{well}: {archive.name} was written again but {lacks}; its originals in {where} were kept.")
        gone = packed
    if loose:
        for path in gone:
            path.unlink()
    else:
        replace_folder_with_archive(folder, gone)
    other = [path.name for path in images if path not in gone]
    problem = ""
    if other:
        problem = (f"{well}: the stack already in {archive.name} does not hold {some(other)}, left in {where}. " if stacking else
                   f"{well}: {archive.name} already holds another image under the name of {some(other)}, left in {where}. ")
        problem += f"Take what is left out of {where}{'' if stacking else ', or rename it,'} and run again."
    return Settled(len(added), problem)
