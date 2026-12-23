"""Atomic, verified publication of the per-well ``.zip`` archives.

All-Well hands two kinds of archive to the user: the per-well *input* archives
in ``in/`` (``<WELL>.zip``) and the per-well *output* archives in ``out/``
(``<WELL>_out.zip``). Both are written from several call sites — the pipeline's
compressor, the incremental merge, the Analyze-side input normaliser and the
remote runner's upload staging — and every one of them has to honour the same
two invariants, because these archives are opened by hand in Finder / Explorer
at least as often as they are opened by All-Well itself:

* **A published archive is readable.** The staged bytes are fsynced and the
  central directory is re-read from the staging file before it takes the
  target's name, so a run that is hard-killed (or a network share that drops)
  mid-write leaves the staging file behind rather than a truncated
  ``<WELL>.zip``. A truncated archive is one of the things macOS Archive
  Utility reports as *"Unable to expand …. It is in an unsupported format."*
* **A published archive has members.** A zero-member zip is structurally valid
  — Python and ``unzip`` read it as an empty archive — but macOS Archive
  Utility refuses to expand it, and All-Well reads it as a well whose images
  have all vanished. A caller with nothing to write must not create the file at
  all; :func:`atomic_zip` raises :class:`ZipWriteError` rather than publish one.

Qt-free and stdlib-only: the pipeline, ``services/`` and the GUI all write
well archives, so the helper has to live where the pipeline can import it.
"""

from __future__ import annotations

import os
import shutil
import zipfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "TMP_PREFIX",
    "FolderReplacement",
    "ZipWriteError",
    "atomic_zip",
    "fsync_path",
    "replace_folder_with_archive",
    "staging_path",
    "zip_members",
]

# Staging files are named so a later inspection can tell them apart from a
# user's own file: the prefix is what the pipeline's image scanners skip, and
# the pid keeps two concurrent well workers off each other's staging file.
TMP_PREFIX = "__aw_tmp_"


class ZipWriteError(RuntimeError):
    """A staged archive failed its pre-publication check.

    The target is untouched when this is raised — either it never existed or it
    still holds the previous, complete archive.
    """


def fsync_path(path: Path | str) -> None:
    """Open *path* read-only and fsync it; ignore filesystems that don't allow it.

    Best-effort by design: network shares and some FUSE mounts reject fsync on
    a directory (or on any handle), and a durability hint that raises is worse
    than one that quietly does nothing.
    """
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        try:
            os.fsync(fd)
        except OSError:
            pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def staging_path(target: Path) -> Path:
    """The staging file :func:`atomic_zip` builds *target* on."""
    return target.with_name(f"{TMP_PREFIX}{target.name}.pid{os.getpid()}")


def zip_members(path: Path | str) -> list[str]:
    """Member names of the archive at *path*, read from its central directory.

    Cheap regardless of archive size — the directory is a footer, so this costs
    the same on a 20 MB well and a 20 GB one, and it never decompresses a
    member. Raises :class:`zipfile.BadZipFile` or ``OSError`` when the archive
    is truncated, empty-as-in-zero-bytes, or not a zip at all.
    """
    with zipfile.ZipFile(path, "r") as zf:
        return zf.namelist()


@dataclass(frozen=True)
class FolderReplacement:
    """What :func:`replace_folder_with_archive` did to one well folder.

    ``kept`` names the files left behind, relative to the folder and sorted, so
    a caller can say in its log line what did *not* go into the archive.
    ``folder_removed`` is ``True`` only when nothing was left to keep.
    """

    kept: tuple[str, ...]
    folder_removed: bool


def _entry_identity(path: Path) -> tuple[str, str]:
    """A folder entry's identity for :func:`replace_folder_with_archive`: its
    own final name, under its parent directory's real path.

    Deliberately **not** ``Path.resolve()``, which follows the last component
    too and so hands back one path for a symlink and the file it points at.
    That conflation lost something in both directions:

    * A symlink *inside* the folder pointing at an archived file resolved equal
      to that file, so it was not counted among the files left behind — the
      folder looked empty of un-archived content and was removed, taking a name
      the archive holds no member for. That is the destructive half.
    * An archived path that is *itself* a symlink out of the folder resolved to
      somewhere outside, so it was dropped from the archived set and then
      reported back as ``kept``. A caller's log line listing "files not
      archived" named a file that was archived, and never removed the link.

    Resolving only the *parent* keeps a symlinked ancestor directory from
    splitting two spellings of the same folder apart, while leaving the final
    component lexical — which is the level a zip member name lives at, and the
    level at which two hard links to one inode are correctly two entries.
    """
    return (os.path.realpath(path.parent), path.name)


def _is_under(candidate: str, root: str) -> bool:
    """Whether the real directory *candidate* is *root* or sits inside it."""
    return candidate == root or candidate.startswith(root.rstrip(os.sep) + os.sep)


def replace_folder_with_archive(
    folder: Path | str,
    archived: Iterable[Path | str],
    *,
    remove_dir: Callable[[Path], None] | None = None,
) -> FolderReplacement:
    """Delete the files that went into an archive, and only those.

    Every path in All-Well that turns a ``<well>/`` folder into ``<well>.zip``
    packs an **extension-filtered** subset of the folder and then has to decide
    what to do with the folder itself. Removing the whole thing destroys
    everything the filter skipped — OME companion XML, acquisition logs, mask
    subdirectories, and on macOS the ``.DS_Store`` in every folder a user has
    opened in Finder — with no copy anywhere, because the archive beside it
    holds only the images.

    So the folder is not the unit of deletion; the archived files are. This
    removes exactly the files named in *archived*, then removes *folder* only
    when no file is left in it. A folder that still holds something survives
    carrying just that remainder, and the caller reports it
    (:attr:`FolderReplacement.kept`) instead of announcing the folder gone.

    The extension filter deliberately stays with the caller. The four zipping
    paths do not agree on it and are not meant to — see ``util/image_exts.py``
    on why the folder zipper's ``.tif``/``.tiff`` is a different question from
    what the pipeline will group as input — so this takes the files that were
    actually written rather than re-deriving them from a rule of its own.

    *remove_dir* replaces the directory removal for callers that already own a
    hardened one (the pipeline's ``remove_directory`` retries a Windows
    AV-scanner lock). The default mirrors what these call sites did before:
    ``shutil.rmtree(..., ignore_errors=True)``, so a folder held open by
    another process leaves the folder rather than failing the run — the files
    are gone from it either way, and the archive beside it is complete.

    Paths in *archived* that are not inside *folder* are ignored: this deletes
    a caller's own inputs, so a mistaken path must not reach outside the folder
    it was handed.

    **A symlink is its own name, never its target's.** A zip member is a name,
    so the unit this compares is a name too — see :func:`_entry_identity` for
    the two ways the previous identity (``Path.resolve()`` on both sides) lost
    something. Every entry that is not a real directory counts, symlinks
    included: a link the archive holds no member for is a file left in the
    folder, and the folder must survive carrying it.
    """
    folder = Path(folder)
    root = os.path.realpath(folder)

    archived_entries: dict[tuple[str, str], Path] = {}
    for p in archived:
        path = Path(p)
        key = _entry_identity(path)
        if _is_under(key[0], root):
            archived_entries[key] = path

    kept: list[str] = []
    for p in sorted(folder.rglob("*")):
        if p.is_dir() and not p.is_symlink():
            continue
        if _entry_identity(p) in archived_entries:
            continue
        kept.append(p.relative_to(folder).as_posix())

    if kept:
        # Leave the folder standing, holding the remainder. Drop only what the
        # archive now carries, so the bytes exist in exactly one place.
        for p in sorted(archived_entries.values()):
            try:
                p.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                # The archive already holds this file, so a locked original is
                # a disk-space problem rather than a data one; the next run
                # finds it and re-packs an identical member.
                pass
        return FolderReplacement(kept=tuple(kept), folder_removed=False)

    if remove_dir is not None:
        remove_dir(folder)
    else:
        shutil.rmtree(folder, ignore_errors=True)
    # ``ignore_errors=True`` returns quietly on a locked file or a permission
    # error, and this used to report ``folder_removed=True`` regardless — a
    # caller that logs "replaced the folder with the archive", or that counts
    # reclaimed space, was told a removal had happened that had not. The
    # question the flag is meant to answer is whether the folder is gone, so
    # ask the filesystem.
    return FolderReplacement(kept=(), folder_removed=not folder.exists())


@contextmanager
def atomic_zip(
    target: Path | str,
    *,
    compression: int = zipfile.ZIP_DEFLATED,
    compresslevel: int | None = None,
    durable: bool = True,
    verify: bool | None = None,
) -> Iterator[zipfile.ZipFile]:
    """Build the archive *target* on a staging file, publish it once verified.

    Yields a write-mode :class:`zipfile.ZipFile`; add members to it with
    ``write()`` / ``writestr()`` as usual. On a clean exit the staging file is
    fsynced, re-opened, checked to hold exactly the members that were written,
    and only then renamed over *target*. Any exception — including
    :class:`ZipWriteError` from the checks — removes the staging file and
    leaves *target* as it was.

    The member-list check answers "is the index complete?", which is not the
    same question as "does the data read back?". A central directory listing
    every member is what a truncated *tail* lacks, but bytes corrupted inside a
    deflate stream leave the index untouched: the archive opens, lists all its
    members, and raises ``Bad CRC-32`` only when something reads one. So
    *verify* additionally runs ``testzip()``, which decompresses every member
    and checks its stored CRC. It defaults to *durable*, and for the same
    reason: an archive holding the only copy of data a pipeline just computed
    is worth the read-back, while a container copy whose source is still on
    disk beside it is not. Measured at 0.55s for a 56 MB, 40-member archive of
    dense 16-bit image data — real, and proportional to the write it follows.

    Raises :class:`ZipWriteError` if nothing was written to the archive: that
    means a caller-side guard is missing, and publishing the member-less result
    would leave the user with a ``<WELL>.zip`` that macOS refuses to expand.

    *compresslevel* is passed straight through to :class:`zipfile.ZipFile`.
    The Datasets tools pass ``1``: re-deflating already-dense microscopy image
    data at the default level 6 spends a lot of CPU for negligible size
    reduction, and those callers are performing a container-level copy rather
    than a size-optimization pass.

    ``durable=False`` skips the two ``fsync`` calls, keeping the staging file,
    the member-list verification and the atomic rename. Everything a *reader*
    can observe is unchanged — the target either does not exist or holds a
    complete, verified archive, never a readable short one — and only
    durability across a power loss is given up. Forcing a freshly written
    archive to disk costs the bulk of the write (measured: ~77% of the time to
    publish a filtered plate), which is worth paying when the archive is the
    only copy of data a hard-killed pipeline just computed, and not worth
    paying for a copy whose source is still sitting on disk beside it and which
    the tool's own in-progress marker already tells the next attempt to redo.
    Callers computing new data should leave it ``True``.
    """
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = staging_path(target)
    published = False
    try:
        with zipfile.ZipFile(
            tmp, "w", compression=compression, compresslevel=compresslevel,
        ) as zf:
            yield zf
            # Read the member list before close() — the write-mode handle knows
            # what it was asked to store; the re-read below says what landed.
            written = sorted(zf.namelist())
        if not written:
            raise ZipWriteError(
                f"refusing to publish {target.name}: nothing was written to it "
                "(a member-less archive is one macOS will not expand)"
            )
        if durable:
            fsync_path(tmp)
        try:
            landed = sorted(zip_members(tmp))
        except (OSError, zipfile.BadZipFile) as exc:
            raise ZipWriteError(
                f"staged archive for {target.name} did not read back: {exc}"
            ) from exc
        if landed != written:
            raise ZipWriteError(
                f"staged archive for {target.name} read back with "
                f"{len(landed)} member(s), {len(written)} were written"
            )
        if durable if verify is None else verify:
            try:
                with zipfile.ZipFile(tmp) as _zf:
                    bad = _zf.testzip()
            except (OSError, zipfile.BadZipFile) as exc:
                raise ZipWriteError(
                    f"staged archive for {target.name} did not verify: {exc}"
                ) from exc
            if bad is not None:
                raise ZipWriteError(
                    f"refusing to publish {target.name}: member {bad!r} failed "
                    "its CRC check, so the archive would read as complete and "
                    "return corrupt pixels"
                )
        os.replace(str(tmp), str(target))
        published = True
        if durable:
            # The rename itself is metadata: fsync the directory so a crash
            # right after this can't resurrect the older archive (or no
            # archive).
            fsync_path(target.parent)
    finally:
        if not published:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
