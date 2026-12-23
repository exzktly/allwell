"""Fetch a public dataset archive into a cache and verify it: resumable, cancellable, with progress.

The records (URL, size, SHA-256) are ``util/public_archives.py``. A file that was verified once is stamped
(``<file>.verified`` holding ``"<sha256> <size> <mtime_ns>"``) and is not hashed again while its size and
modification time still match the stamp.

A download streams into ``<file>.part``. An interruption or a cancel leaves that file in place, and the next
:func:`fetch` asks the host for the rest with an HTTP ``Range`` request, having hashed what is already there. A
host that answers the whole file instead (status 200), or a range that does not start where the part ends, restarts
it. A resumed download that is then the wrong file is fetched once more from the start, because the part it
continued may have been the damaged half. A lock file keeps two processes from writing the same part at once; the
second waits, then finds the first one's verified archive. A volume that cannot lock at all (Lustre without its
``flock`` option, NFS mounted ``nolock``, some network shares) is downloaded to without the lock, and that is logged.

Failures are named by where they happened: :class:`PublicDataUnavailable` for the host or the network,
:class:`PublicDataLocalError` for the folder being written to (full, read-only, a file held open), with its path.

Standard library only; it imports nothing from this repository but the records. ``pipeline/zstack_measure.py``
is sent to a remote host with both files beside it, where they are imported by their bare names. Certificate
verification is never disabled (``urllib`` honours the proxy variables and ``SSL_CERT_FILE``).
"""
from __future__ import annotations

import errno
import hashlib
import http.client
import logging
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

if __package__:   # imported as util.public_data in a checkout
    from util.public_archives import ARCHIVES, PublicArchive
else:             # imported by its bare name beside public_archives.py on a remote host (services/zstack_measure.py)
    from public_archives import ARCHIVES, PublicArchive

log = logging.getLogger(__name__)

#: Bytes read from disk at a time when hashing.
CHUNK = 1 << 20
#: The most bytes taken from the network at a time, so progress and a cancel are heard on a slow link.
NET_CHUNK = 1 << 16
#: Free space asked for beyond what is still to download, as a fraction of the archive's size.
SPACE_MARGIN = 0.1
#: How often a download waiting for another process's lock looks again.
LOCK_POLL_S = 0.2
#: The errors a non-blocking lock gives when another process holds it. Any other error means the volume cannot lock.
_HELD = {errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES} | {getattr(errno, "EDEADLOCK", errno.EAGAIN)}

Progress = Callable[[int, int], None]


class PublicDataUnavailable(Exception):
    """The network refused, timed out, was cut off, or the host answered something else. Names the host and error."""


class PublicDataCorrupt(Exception):
    """The bytes are not the dataset's: size or SHA-256 differ. Names both values; the file has been deleted."""


class PublicDataNoSpace(Exception):
    """The volume does not hold what is left to download. Names the folder, what is free and what is needed."""


class PublicDataLocalError(Exception):
    """The folder being written to failed (full, read-only, a file held open, being downloaded into). Names the path."""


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


def _lock_path(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


@contextmanager
def _local(path: Path) -> Iterator[None]:
    """Turn an operating-system error on *path* (this machine's disk, not the host) into :class:`PublicDataLocalError`."""
    try:
        yield
    except OSError as exc:
        raise PublicDataLocalError(f"{path}: {type(exc).__name__}: {exc}") from exc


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


def _hash_into(digest, path: Path, total: int, check: Callable[[], None] | None = None,
               progress: Progress | None = None) -> int:
    """Feed *path* to *digest* a :data:`CHUNK` at a time, hearing a cancel and reporting progress; the bytes read."""
    done = 0
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            if check is not None:
                check()
            digest.update(block)
            done += len(block)
            if progress is not None:
                progress(min(done, total), total)
    return done


def _sha256_of(path: Path, check: Callable[[], None] | None = None, progress: Progress | None = None,
               total: int = 0) -> str:
    digest = hashlib.sha256()
    _hash_into(digest, path, total, check, progress)
    return digest.hexdigest()


def _delete(path: Path) -> None:
    path.unlink(missing_ok=True)
    _stamp_path(path).unlink(missing_ok=True)


def _problem(archive: PublicArchive, path: Path, check: Callable[[], None] | None = None,
             progress: Progress | None = None) -> str | None:
    """Why *path* is not the archive (its size, else its SHA-256, differs), or ``None`` when it is."""
    size = path.stat().st_size
    if size != archive.size:
        return f"{archive.filename}: {size} bytes, expected {archive.size}"
    found = _sha256_of(path, check, progress, archive.size)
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


def _try_lock(handle) -> bool | None:
    """True when this process now holds the lock, False when another one does, None when the volume cannot lock."""
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in _HELD:
            return False
        log.warning("%s cannot be locked (%s: %s); downloading without the lock", handle.name,
                    type(exc).__name__, exc)
        return None
    return True


@contextmanager
def _locked(path: Path, check: Callable[[], None]) -> Iterator[None]:
    """Hold ``<path>.lock`` for this process (closing it, or the process ending, lets it go)."""
    lock = _lock_path(path)
    with _local(lock):
        handle = lock.open("ab")
    with handle:
        while _try_lock(handle) is False:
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


def _range_start(response) -> int | None:
    """Where a 206 answer's ``Content-Range: bytes START-END/TOTAL`` starts, or ``None`` when it does not say."""
    found = re.match(r"\s*bytes\s+(\d+)-", getattr(response, "headers", {}).get("Content-Range") or "")
    return int(found.group(1)) if found else None


def _stream(response, part: Path, mode: str, have: int, digest, archive: PublicArchive, host: str,
            progress: Progress | None, check: Callable[[], None]) -> None:
    """Write the body of *response* into *part*, at most :data:`NET_CHUNK` bytes per read."""
    declared = getattr(response, "headers", {}).get("Content-Length")
    read = getattr(response, "read1", None) or response.read
    received = 0
    with _local(part):
        out = part.open(mode)
    with out:
        if progress is not None:
            progress(have, archive.size)
        while True:
            check()
            block = read(NET_CHUNK)
            if not block:
                break
            digest.update(block)
            with _local(part):
                out.write(block)
            received += len(block)
            if progress is not None:
                progress(have + received, archive.size)
    if declared is not None and received < int(declared):
        raise PublicDataUnavailable(f"{host}: the connection closed after {received} of {int(declared)} bytes")


def _download(archive: PublicArchive, part: Path, *, opener, timeout: float,
              progress: Progress | None, check: Callable[[], None]) -> str:
    """Stream the archive into *part*, resuming what it holds, and return the SHA-256 of the whole part."""
    host = urllib.parse.urlsplit(archive.url).netloc or archive.url
    digest = hashlib.sha256()
    have = _hash_into(digest, part, archive.size, check, progress) if part.is_file() else 0
    if have == archive.size:
        return digest.hexdigest()   # everything arrived and only the rename was missed
    check()
    _require_space(part.parent, archive, have)
    try:
        while True:
            request = urllib.request.Request(archive.url, headers={"Range": f"bytes={have}-"} if have else {})
            with opener(request, timeout=timeout) as response:
                status = getattr(response, "status", None)
                if status == 206 and have:
                    start = _range_start(response)
                    if start != have:   # not the bytes asked for: start the file again rather than splice them in
                        log.warning("%s answered a range starting at %s for bytes=%d-; downloading %s again",
                                    host, start, have, archive.filename)
                        have, digest = 0, hashlib.sha256()
                        with _local(part):
                            part.unlink(missing_ok=True)
                        continue
                    mode = "ab"
                elif status in (None, 200):   # no status at all is a file: URL; either way the whole file is coming
                    mode, have, digest = "wb", 0, hashlib.sha256()
                else:
                    raise PublicDataUnavailable(f"{host} answered HTTP {status} for {archive.url}")
                _stream(response, part, mode, have, digest, archive, host, progress, check)
                return digest.hexdigest()
    except urllib.error.HTTPError as exc:
        if exc.code == 416:   # the host has no such range: what is held cannot be continued
            with _local(part):
                part.unlink(missing_ok=True)
        raise PublicDataUnavailable(f"{host}: {type(exc).__name__}: {exc}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        raise PublicDataUnavailable(f"{host}: {type(exc).__name__}: {exc}") from exc


def _download_verified(archive: PublicArchive, part: Path, *, opener, timeout: float,
                       progress: Progress | None, check: Callable[[], None]) -> None:
    """Download into *part* until it is the archive; a resumed download that is wrong is tried once from the start."""
    while True:
        resumed = part.is_file() and part.stat().st_size > 0
        found = _download(archive, part, opener=opener, timeout=timeout, progress=progress, check=check)
        size = part.stat().st_size
        if size == archive.size and found == archive.sha256:
            return
        part.unlink(missing_ok=True)
        if resumed:
            log.warning("%s was wrong after resuming its part; downloading it again from the start", archive.filename)
            continue
        if size != archive.size:
            raise PublicDataCorrupt(f"{archive.filename}: downloaded {size} bytes, expected {archive.size}; "
                                    f"the partial file was deleted")
        raise PublicDataCorrupt(f"{archive.filename}: downloaded SHA-256 {found}, expected {archive.sha256}; "
                                f"the file was deleted")


def fetch(name: str, *, dest_dir: Path | str | None = None, progress: Progress | None = None,
          cancelled=None, opener=None, timeout: float = 60) -> Path:
    """The verified path of archive *name*, downloading it once if it is not there.

    *dest_dir* is the folder to keep it in (:func:`cache_dir` when omitted). *progress* is called with
    ``(bytes held, total bytes)``: while a held part or an unstamped file is hashed, as bytes arrive, and with
    ``(total, total)`` once the archive is verified, whichever way it got there; a host that restarts the file
    starts the count again from 0. *cancelled* is a callable or an event, looked at between chunks (and while
    waiting for another process's lock); when it says so :class:`DownloadCancelled` is raised. *opener* stands in
    for ``urllib.request.urlopen``.

    A cached file whose stamp still matches is returned without hashing. A file with no valid stamp is hashed and
    stamped, or deleted and fetched again when it is wrong. A download is checked for size, then for its hash,
    and only then renamed into place; one that fails either is deleted and raises :class:`PublicDataCorrupt`
    (after one more try from the start when it had resumed a part). One that stops part way raises
    :class:`PublicDataUnavailable` and is kept for the next call. A failure of the folder itself raises
    :class:`PublicDataLocalError`.
    """
    archive = ARCHIVES[name]
    directory = Path(dest_dir) if dest_dir is not None else cache_dir()
    path = directory / archive.filename
    check = _cancel_check(cancelled)
    with _local(directory):
        verified = _stamped(archive, path)
    if not verified:
        with _local(directory):
            directory.mkdir(parents=True, exist_ok=True)
        with _locked(path, check), _local(directory):
            verified = _stamped(archive, path)
            if not verified and path.is_file():
                if _problem(archive, path, check, progress) is None:
                    _write_stamp(archive, path)
                    verified = True
                else:
                    _delete(path)   # a cached file that is wrong is fetched afresh; a download wrong again raises
            if not verified:
                part = _part_path(path)
                if part.is_file() and part.stat().st_size > archive.size:
                    part.unlink()
                _download_verified(archive, part, opener=opener or urllib.request.urlopen, timeout=timeout,
                                   progress=progress, check=check)
                os.replace(part, path)
                _write_stamp(archive, path)
    if progress is not None:
        progress(archive.size, archive.size)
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
    with _local(path):
        _write_stamp(archive, path)
    return path, "verified"


def remove(name: str, *, dest_dir: Path | str | None = None) -> list[Path]:
    """Delete archive *name* from the cache with its ``.verified``, ``.part`` and ``.lock`` files; the paths removed.

    Raises :class:`PublicDataLocalError` when another process is downloading it (it holds the lock) or a file
    cannot be deleted. The lock file itself is deleted last, after the lock is let go; on a system that will not
    delete a file another process has open, it is left behind and that is logged.
    """
    archive = ARCHIVES[name]
    path = (Path(dest_dir) if dest_dir is not None else cache_dir()) / archive.filename
    lock = _lock_path(path)
    removed = []
    if lock.is_file():
        with _local(lock):
            handle = lock.open("ab")
        with handle:
            if _try_lock(handle) is False:
                raise PublicDataLocalError(f"{path}: another process is downloading it")
            removed += _remove_files(path)
        try:
            lock.unlink()
            removed.append(lock)
        except OSError as exc:
            log.warning("%s was left behind: %s: %s", lock, type(exc).__name__, exc)
    else:
        removed += _remove_files(path)
    return removed


def _remove_files(path: Path) -> list[Path]:
    removed = []
    for each in (path, _stamp_path(path), _part_path(path)):
        if each.exists():
            with _local(each):
                each.unlink()
            removed.append(each)
    return removed
