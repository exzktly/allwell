"""Shared I/O helpers for persistence modules.

Centralises the tmp + ``os.replace`` pattern so a crash, signal, or full-disk
condition mid-write can't leave a truncated JSON sidecar, and the
read-modify-write pattern layered on top of it (:func:`update_json_atomic`) so
one writer's update cannot silently discard another's.

Windows-specific note: ``os.replace`` and ``open(..., "w")`` can both raise
``PermissionError`` when another process briefly holds a handle on the
target — antivirus scanners (Defender / cloud-sync agents like
OneDrive/Dropbox), Excel viewers, or the IDE indexer all do this for
tens to hundreds of milliseconds at a time. On POSIX neither call cares
about other readers. The retry-with-backoff loops below absorb those
transient handle conflicts so the smFISH writer doesn't surface
``[WinError 5] Access is denied`` to the user mid-Apply.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple

from core.safe import swallowed
from util.csv_gz import is_gz_csv_name, plain_name
from util.json_write import JSON_READ_ERRORS
from review.persistence import provenance as _provenance

_logger = logging.getLogger("review")


# --------------------------------------------------------------------------
# Deferring a write to the background writer
# --------------------------------------------------------------------------
#
# Thread-local rather than a module global, and that is load-bearing: the
# background writer runs these same functions to do the actual I/O, and on its
# thread there is no sink, so the call executes inline instead of re-queueing
# itself for ever.
_sink = threading.local()

#: A no-arg callable performing the I/O and returning ``(ok, detail)``.
#: ``detail`` is a human-readable reason, read only when *ok* is false.
Job = Callable[[], "tuple[bool, str]"]


@contextmanager
def background_writes(submit: "Callable[[Job], None]") -> Iterator[None]:
    """Within this block, ``deferrable=True`` writes are handed to *submit*.

    *submit* takes one no-arg callable returning ``(ok, detail)`` and is
    expected to run it on another thread —
    :class:`review.persistence._writer.PersistenceWriter` is the
    implementation, and ``PersistenceRegistry._flush`` is the only caller.
    Nesting restores the outer sink; a thread with no sink writes inline.

    Only calls that pass ``deferrable=True`` are redirected. That opt-in is at
    the call site on purpose: deferring changes what the return value *means*
    (see :func:`update_json_atomic`), so only a site whose result is not
    inspected in the same call may take it.
    """
    prev = getattr(_sink, "submit", None)
    _sink.submit = submit
    try:
        yield
    finally:
        _sink.submit = prev


@contextmanager
def posting_to_gui() -> "Iterator[list[Callable[[], None]]]":
    """For the background writer: within this block :func:`on_gui_thread` collects instead of calling, and the writer
    hands what was collected to the GUI thread."""
    prev = getattr(_sink, "posted", None)
    _sink.posted = []
    try:
        yield _sink.posted
    finally:
        _sink.posted = prev


def on_gui_thread(call: "Callable[[], None]") -> None:
    """Run *call*, which touches widgets: at once, unless this is the background writer's thread."""
    posted = getattr(_sink, "posted", None)
    if posted is None:
        call()
    else:
        posted.append(call)


class BlockRecord(NamedTuple):
    """A *record* of :func:`update_json_atomic` for a write that replaces saved blocks.

    *record* is called with the document about to be written and answers the set its mark goes in, or ``None``.
    *replacing* is called first with the file and the bytes the write replaces; it raises ``OSError`` to stop it."""

    record: "Callable[[dict], set[str] | None]"
    replacing: "Callable[[Path, bytes], None]"


def defer_io(job: Job) -> bool:
    """Hand *job* to the active background writer. ``False`` when there is none.

    ``False`` is the ordinary answer everywhere except inside a debounced
    autosave, and the caller then performs the I/O itself.
    """
    submit = getattr(_sink, "submit", None)
    if submit is None:
        return False
    submit(job)
    return True


# Bounded retry budget for transient Windows handle conflicts (AV,
# cloud sync, etc. typically release within 50–500ms). At 100ms base
# with exponential backoff we burn 100+200+400+800+1600 = 3.1s max
# before propagating — long enough to outlast a normal AV scan, short
# enough that a real lock (file genuinely held open by Excel) still
# surfaces an error promptly.
_RETRY_ATTEMPTS = 5
_RETRY_BASE_DELAY_S = 0.10


def _unique_tmp_path(path: Path) -> Path:
    """Return a per-call tmp filename so concurrent atomic_write callers
    (different processes, retry-driven cleanup races) never collide on
    a single fixed ``<path>.tmp`` name. Includes pid + a uuid4 segment."""
    return path.with_suffix(
        f"{path.suffix}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    )


def _retry_on_permission_error(op_name: str, op):
    """Run *op* (a no-arg callable) with exponential backoff retries on
    ``PermissionError``. Re-raises on the final attempt — callers decide
    whether to log + swallow or propagate. *op_name* is included in
    nothing user-facing; it exists so debuggers can step on a meaningful
    frame label."""
    last_exc: PermissionError | None = None
    for attempt in range(_RETRY_ATTEMPTS):
        try:
            return op()
        except PermissionError as exc:
            last_exc = exc
            if attempt == _RETRY_ATTEMPTS - 1:
                raise
            time.sleep(_RETRY_BASE_DELAY_S * (2 ** attempt))
    # Unreachable — the final attempt either returns or re-raises.
    assert last_exc is not None
    raise last_exc


# --------------------------------------------------------------------------
# Suspending writes under a directory
# --------------------------------------------------------------------------
#
# The headless report (``allwell_report.py``) loads a dataset into the real app
# and replays each saved plot, which moves gating, groups and view state the
# way a user restoring a plot would. A report must change nothing about the
# dataset it reports on, so while it runs every write under that dataset's
# folder — and its sidecar, which may sit one level up — **raises**
# :class:`WritesSuspended` here, at the functions that land them, and is
# counted. Raising rather than returning is the point: a caller that thinks its
# write landed goes on to do what depends on it — the legacy-sidecar migration
# deletes the files it absorbed, the QC migration deletes ``qc_params.json`` —
# and a suppressed write that reported success would have deleted the user's
# only copy. ``WritesSuspended`` is an ``OSError``, so every caller that already
# survives a failed write survives this one by the same path. Process-wide
# rather than thread-local, because the background writer is another thread.
_suspended_roots: list[Path] = []
#: Single files that may be written although a folder holding them is suspended (:func:`writes_allowed`).
_allowed_files: list[Path] = []
_suspended_count = 0
_suspend_lock = threading.Lock()


class WritesSuspended(OSError):
    """A write refused because writes are suspended under its path."""


@contextmanager
def writes_suspended(*roots: Path) -> Iterator[None]:
    """Within this block, nothing at or under any of *roots* is written.

    A root may be a directory (everything under it) or a single file. Each
    refused write is counted (:func:`suppressed_writes`) and logged at INFO.
    """
    resolved = [Path(r).resolve() for r in roots]
    with _suspend_lock:
        _suspended_roots.extend(resolved)
    try:
        yield
    finally:
        with _suspend_lock:
            for r in resolved:
                _suspended_roots.remove(r)


@contextmanager
def writes_allowed(*files: Path) -> Iterator[None]:
    """Within this block exactly *files* may be written, whatever suspension covers them; everything else stays refused.

    For a process that holds a dataset suspended for as long as it is open and is then asked to save one thing into it
    (``review/persistence/checked_update.py``). The caller lets every pending save meet the suspension first, since one
    aimed at the same file would otherwise land here.
    """
    resolved = [Path(f).resolve() for f in files]
    with _suspend_lock:
        _allowed_files.extend(resolved)
    try:
        yield
    finally:
        with _suspend_lock:
            for f in resolved:
                _allowed_files.remove(f)


def suppressed_writes() -> int:
    """How many writes :func:`writes_suspended` has refused in this process."""
    return _suspended_count


def is_suspended(path: Path) -> bool:
    """Whether a write to *path* would be refused. Counts nothing.

    For a caller about to do something destructive *before* its write — rename
    a file aside, copy a backup — so it can decline the whole operation rather
    than discover the refusal half-way through.
    """
    with _suspend_lock:
        if not _suspended_roots:
            return False
        roots, allowed = list(_suspended_roots), list(_allowed_files)
    try:
        target = Path(path).resolve()
    except OSError:
        return False
    return target not in allowed and any(target == r or r in target.parents for r in roots)


def refuse_if_suspended(path: Path) -> None:
    """Raise :class:`WritesSuspended` (and count it) when *path* is suspended."""
    global _suspended_count
    if not is_suspended(path):
        return
    with _suspend_lock:
        _suspended_count += 1
    _logger.info("write to %s refused: writes are suspended under its dataset "
                 "(a headless report is running)", path)
    raise WritesSuspended(f"writes are suspended under {path}")


def _replace_with_text(path: Path, text: str, *, durable: bool, only_if=None) -> bool:
    """Land *text* at *path* through a uniquified tmp file + ``os.replace``.

    The half of :func:`atomic_write_json` that touches the filesystem, split out
    so the serialisation can stay on the calling thread while this runs on the
    background writer. Raises ``OSError`` exactly as before.

    It is also where the dataset's provenance log learns what changed
    (:mod:`review.persistence.provenance`): the file is read just before the
    replace and compared with *text* just after it, on this same thread, so a
    write that fails records nothing.

    *only_if* is asked once the new bytes are on the disk, just before the replace: ``False`` leaves the file alone and is
    returned.
    """
    refuse_if_suspended(path)
    before = _provenance.before_write(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _unique_tmp_path(path)

    def _write_tmp() -> None:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            if not durable:
                return
            try:
                os.fsync(fh.fileno())
            except OSError:
                # fsync isn't supported on every filesystem (e.g. some
                # network mounts). The replace below is still atomic on
                # POSIX and Windows.
                swallowed("atomic_write_json: fsync unsupported on this fs")

    try:
        _retry_on_permission_error("write_tmp", _write_tmp)
        if only_if is not None and not only_if():
            return False
        _retry_on_permission_error("replace", lambda: os.replace(tmp, path))
    finally:
        # If replace didn't run (exception during write), clean up the
        # tmp file rather than leaving it behind. unlink can also race
        # against AV; retry but never propagate from the cleanup arm.
        try:
            if tmp.exists():
                _retry_on_permission_error("unlink", tmp.unlink)
        except OSError:
            swallowed("atomic_write_json: tmp cleanup unlink failed")
    _provenance.after_write(path, before, text, durable=durable)
    return True


def content_mark(data: bytes) -> str:
    """What the bytes of a file are known by; line ends as Windows writes them do not count."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def atomic_write_json(path: Path, data: Any, *, indent: int = 2,
                      durable: bool = True, deferrable: bool = False, record: set[str] | None = None, only_if=None) -> bool:
    """Serialise *data* as JSON to *path*, atomically.

    Writes to a uniquified ``<path>.<pid>.<rand>.tmp`` then
    ``os.replace`` onto the destination so a reader never sees a
    partial file. Parents are created on demand. Both the initial
    ``open`` and the final ``os.replace`` retry on Windows
    ``PermissionError`` (AV / cloud sync / viewer holding the handle).

    ``durable=False`` skips the ``fsync`` before the replace. The replace is
    still atomic, so no reader ever sees a partial file; what is given up is
    the guarantee that the bytes have reached the platter before this returns,
    which only matters if the machine loses power in the next moment. Debounced
    autosaves on the GUI thread pass False: an fsync on a network share is a
    visible pause there, and the value is rewritten seconds later anyway.

    *record* is given the :func:`content_mark` of what is written. *only_if*, for a write made here, is
    :func:`_replace_with_text`'s; ``False`` is returned when it refused.

    Raises ``OSError`` on filesystem failure — callers decide whether to
    catch (usually yes, with a logger.warning) or propagate (Save-via-dialog
    paths where the user should see the error).
    """
    path = Path(path)
    # Serialise here, on the calling thread, whether or not the write is
    # deferred. It snapshots *data* — the persistence doc handed in by
    # ``_doc.write`` is the live in-memory cache, and a background thread
    # iterating it while the GUI thread edits it would raise "dictionary
    # changed size during iteration" and lose the write. It also keeps a
    # payload that cannot be serialised raising here, in the caller's frame,
    # rather than on a thread with nobody to tell.
    text = json.dumps(data, indent=indent)
    if record is not None:
        # Before the write: a file that holds this text was written by this session, whenever the write lands.
        record.add(content_mark(text.encode("utf-8")))
    if deferrable and defer_io(
            lambda: _write_result(path, text, durable=durable)):
        return True
    return _replace_with_text(path, text, durable=durable, only_if=only_if)


def _write_result(path: Path, text: str, *, durable: bool) -> tuple[bool, str]:
    """:func:`_replace_with_text` in the ``(ok, detail)`` shape a job returns."""
    try:
        _replace_with_text(path, text, durable=durable)
    except OSError as exc:
        return False, f"could not write {path.name}: {exc}"
    return True, ""


def atomic_write_text(path: Path, text: str) -> None:
    """Same shape as ``atomic_write_json`` but for arbitrary text payloads.

    Used by ``smfish_worker`` to write per-well CSVs. Inherits the same
    retry-on-``PermissionError`` and uniquified tmp filename so a
    concurrent AV scan on a freshly-written CSV doesn't surface
    ``[WinError 5] Access is denied`` mid Apply-Global-Threshold.
    """
    path = Path(path)
    refuse_if_suspended(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _unique_tmp_path(path)

    def _write_tmp() -> None:
        # A ``.csv.gz`` target must hold gzip bytes: writing the plain text under
        # that name would leave a file every reader rejects as a corrupt archive.
        if is_gz_csv_name(path.name):
            with open(tmp, "wb") as raw:
                with gzip.GzipFile(filename=plain_name(path.name), mode="wb",
                                   fileobj=raw, compresslevel=6) as gz:
                    gz.write(text.encode("utf-8"))
                raw.flush()
                try:
                    os.fsync(raw.fileno())
                except OSError:
                    swallowed("atomic_write_text: fsync unsupported on this fs")
            return
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                swallowed("atomic_write_text: fsync unsupported on this fs")

    try:
        _retry_on_permission_error("write_tmp", _write_tmp)
        _retry_on_permission_error("replace", lambda: os.replace(tmp, path))
    finally:
        try:
            if tmp.exists():
                _retry_on_permission_error("unlink", tmp.unlink)
        except OSError:
            swallowed("atomic_write_text: tmp cleanup unlink failed")


def update_json_atomic(
    path: Path,
    mutate: "Callable[[dict], dict | None]",
    *,
    create_missing: bool = False,
    attempts: int = 4,
    durable: bool = True,
    deferrable: bool = False,
    record: "set[str] | BlockRecord | None" = None,
) -> bool:
    """Read *path*, apply *mutate* to the object in it, and write it back.

    Returns ``True`` when the file was written, ``False`` on every refusal:
    a missing file (unless *create_missing*), a payload that is not a JSON
    object, a *mutate* that returned ``None``, an unwritable destination, or a
    file being rewritten so persistently by somebody else that the update could
    not be landed on a copy it had actually read.

    **Why this exists.** ``pipeline_info.json`` has several writers — the smFISH
    thresholds, the cell-gating block, the sample definitions, and the pipeline
    itself, which owns ``fluor_tokens``, ``schema`` and ``available_timepoints``
    and rewrites the file at the end of a run. Analyze and Review share one
    window, so a run can finish while the viewer is between its own read and its
    own write. Each writer preserved the keys it *read*, which makes a lost
    update look like the pipeline's keys reverting on their own — the symptom of
    a viewer that suddenly cannot see a channel or a timepoint the run produced.

    **What the guard is, and what it is not.** The file is compared byte-for-byte
    against the copy that was read, immediately before the replace; a difference
    means another writer landed in between, so the mutation is re-applied to the
    new content instead of overwriting it. That is optimistic concurrency, not a
    lock: it narrows the window from "however long the caller takes to build its
    block" — arbitrarily long, since callers read state, format values and log —
    to the microseconds between the final comparison and ``os.replace``. It
    needs no cooperation from the other writer, which is what makes it usable
    here at all: the pipeline runs in a separate process (often on a remote
    host) and takes no lock this code could share. A residual race remains and
    is deliberate; the alternative is a lock protocol every writer of the file,
    in every process, would have to honour.

    *record* is passed to :func:`atomic_write_json`; a :class:`BlockRecord` is first given the bytes about to be replaced,
    then each document about to be written, as *mutate* left it. Both run where *mutate* does.

    *mutate* is called with the parsed object and returns the object to write,
    or ``None`` to abandon the update. It must be free of side effects the
    caller cannot afford to repeat, because a concurrent write re-runs it.

    *durable* is passed to :func:`atomic_write_json`; pass False from a
    debounced GUI-thread autosave, where an fsync per keystroke-pause is a
    visible stall on a network share.

    *deferrable* lets the whole read-modify-verify-write loop run on the
    background writer when one is active (see :func:`background_writes`). The
    seven filesystem round trips above are what froze the window for about a
    second per autosave on a network share, and the loop moves as a unit
    because the re-read guard is only worth anything next to the write it
    guards. **It changes what the return value means:** a deferred call returns
    ``True`` for "accepted for writing", not "written", and a later failure is
    reported by the writer — logged, and put on the status line — instead of
    returned here. Only pass it from a call site that does not inspect the
    result, and note that *mutate* then runs on the writer thread, so it must
    read nothing but the ``existing`` dict it is handed.
    """
    path = Path(path)
    if deferrable and defer_io(lambda: (
            _update_json_now(path, mutate, create_missing=create_missing,
                             attempts=attempts, durable=durable, record=record),
            f"{path.name} refused the update; see the log",
    )):
        return True
    return _update_json_now(path, mutate, create_missing=create_missing,
                            attempts=attempts, durable=durable, record=record)


def _update_json_now(
    path: Path,
    mutate: "Callable[[dict], dict | None]",
    *,
    create_missing: bool,
    attempts: int,
    durable: bool,
    record: "set[str] | BlockRecord | None",
) -> bool:
    """:func:`update_json_atomic`'s loop, always inline on the calling thread."""
    for attempt in range(max(1, attempts)):
        try:
            raw = path.read_bytes() if path.exists() else None
        except OSError as exc:
            _logger.warning("Could not read %s: %s", path, exc)
            return False
        if raw is None:
            if not create_missing:
                return False
            doc: Any = {}
        else:
            try:
                doc = json.loads(raw.decode("utf-8"))
            except JSON_READ_ERRORS as exc:
                _logger.warning("Could not parse %s: %s", path, exc)
                return False
            if not isinstance(doc, dict):
                _logger.warning("%s is not a JSON object; not updating.", path)
                return False

        updated = mutate(doc)
        if updated is None:
            return False

        # Before the comparison below, so that what lands in between is compared and not overwritten.
        if isinstance(record, BlockRecord) and raw is not None:
            try:
                record.replacing(path, raw)
            except OSError as exc:
                _logger.warning("Not writing over %s: %s", path, exc)
                return False

        # Re-read immediately before the write and compare against the bytes
        # the mutation was built from. Content, not mtime: two writes inside one
        # filesystem timestamp tick are exactly the case this has to catch.
        try:
            current = path.read_bytes() if path.exists() else None
        except OSError as exc:
            _logger.warning("Could not re-read %s: %s", path, exc)
            return False
        if current != raw:
            _logger.info(
                "%s changed while it was being updated (attempt %d of %d); "
                "re-applying the change to the new contents.",
                path, attempt + 1, max(1, attempts),
            )
            continue

        try:
            marks = record.record(updated) if isinstance(record, BlockRecord) else record
            atomic_write_json(path, updated, durable=durable, record=marks)
        except OSError as exc:
            _logger.warning("Could not write %s: %s", path, exc)
            return False
        return True

    _logger.warning(
        "Gave up updating %s after %d attempts — another writer is rewriting "
        "it continuously. The change was not saved.", path, max(1, attempts),
    )
    return False
