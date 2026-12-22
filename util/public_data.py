"""Fetch a public dataset archive into a cache and verify it: resumable, cancellable, with progress.

The records (URL, size, SHA-256) are ``util/public_archives.py``. A file that was verified once is stamped
(``<file>.verified`` holding ``"<sha256> <size> <mtime_ns>"``) and is not hashed again while its size and
modification time still match the stamp.

A download streams into ``<file>.part``. An interruption or a cancel leaves that file in place, and the next
:func:`fetch` asks the host for the rest with an HTTP ``Range`` request, having hashed what is already there. A
host that answers the whole file instead (status 200) restarts it. A lock file keeps two processes from
writing the same part at once; the second waits, then finds the first one's verified archive.

Standard library only; it imports nothing from this repository but the records. ``pipeline/zstack_measure.py``
is sent to a remote host with both files beside it, where they are imported by their bare names. Certificate
verification is never disabled (``urllib`` honours the proxy variables and ``SSL_CERT_FILE``).
"""
from __future__ import annotations

import hashlib
import http.client
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

try:
    from util.public_archives import ARCHIVES, PublicArchive
except ImportError:   # beside this file on a remote host (services/zstack_measure.py)
    from public_archives import ARCHIVES, PublicArchive

CHUNK = 1 << 20
#: Free space asked for beyond what is still to download, as a fraction of the archive's size.
SPACE_MARGIN = 0.1
#: How often a download waiting for another process's lock looks again.
LOCK_POLL_S = 0.2


class PublicDataUnavailable(Exception):
    """The network refused, timed out, was cut off, or the host answered something else. Names the host and error."""


class PublicDataCorrupt(Exception):
    """The bytes are not the dataset's: size or SHA-256 differ. Names both values; the file has been deleted."""


class PublicDataNoSpace(Exception):
    """The volume does not hold what is left to download. Names the folder, what is free and what is needed."""


class DownloadCancelled(Exception):
    """The caller cancelled. What had arrived is kept, and the next fetch carries on from it."""


def cache_dir(default: Path | str | None = None) -> Path:
    """``$ALLWELL_PUBLIC_DATA_DIR``, else *default*, else ``~/.cache/allwell-zstack-data``."""
    override = os.environ.get("ALLWELL_PUBLIC_DATA_DIR")
    if override:
        return Path(override)
    return Path(default) if default is not None else Path.home() / ".cache" / "allwell-zstack-data"


def _stamp_path(path: Path) -> Path:
    return path.with_name(path.name + ".verified")


def _part_path(path: Path) -> Path:
    return path.with_name(path.name + ".part")


def _stamp_text(archive: PublicArchive, path: Path) -> str:
    return f"{archive.sha256} {archive.size} {path.stat().st_mtime_ns}"


def _write_stamp(archive: PublicArchive, path: Path) -> None:
    _stamp_path(path).write_text(_stamp_text(archive, path) + "\n")


def _stamped(archive: PublicArchive, path: Path) -> bool:
    """True when *path* is the right size and its stamp still matches it, so no hashing is needed."""
    stamp = _stamp_path(path)
    if not path.is_file() or not stamp.is_file() or path.stat().st_size != archive.size:
        return False
    return stamp.read_text().strip() == _stamp_text(archive, path)


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _delete(path: Path) -> None:
    path.unlink(missing_ok=True)
    _stamp_path(path).unlink(missing_ok=True)


def _problem(archive: PublicArchive, path: Path) -> str | None:
    """Why *path* is not the archive (its size, else its SHA-256, differs), or ``None`` when it is."""
    size = path.stat().st_size
    if size != archive.size:
        return f"{archive.filename}: {size} bytes, expected {archive.size}"
    found = _sha256_of(path)
    if found != archive.sha256:
        return f"{archive.filename}: SHA-256 {found}, expected {archive.sha256}"
    return None


def _cancel_check(cancelled) -> Callable[[], None]:
    """A function that raises :class:`DownloadCancelled` once *cancelled* (a callable, or an event) says so."""
    asked = getattr(cancelled, "is_set", cancelled)

    def check() -> None:
        if asked is not None and asked():
            raise DownloadCancelled("the download was cancelled")
    return check


def _try_lock(handle) -> bool:
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


@contextmanager
def _locked(path: Path, check: Callable[[], None]) -> Iterator[None]:
    """Hold ``<path>.lock`` for this process (closing it, or the process ending, lets it go)."""
    with path.with_name(path.name + ".lock").open("ab") as handle:
        while not _try_lock(handle):
            check()
            time.sleep(LOCK_POLL_S)
        yield


def _require_space(directory: Path, archive: PublicArchive, have: int) -> None:
    need = archive.size - have + int(archive.size * SPACE_MARGIN)
    try:
        free = shutil.disk_usage(directory).free
    except OSError:
        return   # a volume that cannot be asked is not refused; a full one fails as it is written
    if free < need:
        raise PublicDataNoSpace(f"Not enough free space to download {archive.filename} into {directory}: "
                                f"{free:,} bytes free, {need:,} needed")


def _download(archive: PublicArchive, part: Path, *, opener, timeout: float,
              progress: Callable[[int, int], None] | None, check: Callable[[], None]) -> str:
    """Stream the archive into *part*, resuming what it holds, and return the SHA-256 of the whole part."""
    host = urllib.parse.urlsplit(archive.url).netloc or archive.url
    digest = hashlib.sha256()
    have = 0
    if part.is_file():
        with part.open("rb") as handle:
            for block in iter(lambda: handle.read(CHUNK), b""):
                check()
                digest.update(block)
                have += len(block)
    if have == archive.size:
        return digest.hexdigest()   # everything arrived and only the rename was missed
    check()
    _require_space(part.parent, archive, have)
    request = urllib.request.Request(archive.url, headers={"Range": f"bytes={have}-"} if have else {})
    try:
        with opener(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if status == 206 and have:
                mode = "ab"
            elif status in (None, 200):   # no status at all is a file: URL; either way the whole file is coming
                mode, have, digest = "wb", 0, hashlib.sha256()
            else:
                raise PublicDataUnavailable(f"{host} answered HTTP {status} for {archive.url}")
            declared = getattr(response, "headers", {}).get("Content-Length")
            received = 0
            with part.open(mode) as out:
                if progress is not None:
                    progress(have, archive.size)
                while True:
                    check()
                    block = response.read(CHUNK)
                    if not block:
                        break
                    digest.update(block)
                    out.write(block)
                    received += len(block)
                    if progress is not None:
                        progress(have + received, archive.size)
            if declared is not None and received < int(declared):
                raise PublicDataUnavailable(
                    f"{host}: the connection closed after {received} of {int(declared)} bytes")
    except urllib.error.HTTPError as exc:
        if exc.code == 416:   # the host has no such range: what is held cannot be continued
            part.unlink(missing_ok=True)
        raise PublicDataUnavailable(f"{host}: {type(exc).__name__}: {exc}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        raise PublicDataUnavailable(f"{host}: {type(exc).__name__}: {exc}") from exc
    return digest.hexdigest()


def fetch(name: str, *, dest_dir: Path | str | None = None, progress: Callable[[int, int], None] | None = None,
          cancelled=None, opener=None, timeout: float = 60) -> Path:
    """The verified path of archive *name*, downloading it once if it is not there.

    *dest_dir* is the folder to keep it in (:func:`cache_dir` when omitted). *progress* is called with
    ``(bytes held, total bytes)``. *cancelled* is a callable or an event, looked at between chunks; when it says
    so :class:`DownloadCancelled` is raised. *opener* stands in for ``urllib.request.urlopen``.

    A cached file whose stamp still matches is returned without hashing. A file with no valid stamp is hashed and
    stamped, or deleted and fetched again when it is wrong. A download is checked for size, then for its hash,
    and only then renamed into place; one that fails either is deleted and raises :class:`PublicDataCorrupt`.
    One that stops part way raises :class:`PublicDataUnavailable` and is kept for the next call.
    """
    archive = ARCHIVES[name]
    directory = Path(dest_dir) if dest_dir is not None else cache_dir()
    path = directory / archive.filename
    if _stamped(archive, path):
        return path
    check = _cancel_check(cancelled)
    directory.mkdir(parents=True, exist_ok=True)
    with _locked(path, check):
        if _stamped(archive, path):
            return path
        if path.is_file():
            if _problem(archive, path) is None:
                _write_stamp(archive, path)
                return path
            _delete(path)   # a cached file that is wrong is fetched afresh; a download wrong again raises
        part = _part_path(path)
        if part.is_file() and part.stat().st_size > archive.size:
            part.unlink()
        found = _download(archive, part, opener=opener or urllib.request.urlopen, timeout=timeout,
                          progress=progress, check=check)
        size = part.stat().st_size
        if size != archive.size:
            part.unlink(missing_ok=True)
            raise PublicDataCorrupt(f"{archive.filename}: downloaded {size} bytes, expected {archive.size}; "
                                    f"the partial file was deleted")
        if found != archive.sha256:
            part.unlink(missing_ok=True)
            raise PublicDataCorrupt(f"{archive.filename}: downloaded SHA-256 {found}, expected {archive.sha256}; "
                                    f"the file was deleted")
        os.replace(part, path)
        _write_stamp(archive, path)
    return path


def check(name: str, *, dest_dir: Path | str | None = None) -> tuple[Path, str]:
    """What the cache holds for *name*, without downloading: ``(path, "verified")`` or ``(path, reason)``."""
    archive = ARCHIVES[name]
    path = (Path(dest_dir) if dest_dir is not None else cache_dir()) / archive.filename
    if not path.is_file():
        return path, "not cached"
    if _stamped(archive, path):
        return path, "verified"
    problem = _problem(archive, path)
    if problem is not None:
        return path, f"corrupt: {problem}"
    _write_stamp(archive, path)
    return path, "verified"
