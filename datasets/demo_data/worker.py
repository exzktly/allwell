"""Fetch and prepare one sample dataset off the UI thread.

A thin ``QThread`` in the pane's usual shape (``datasets/validate/worker.py``): the work is
``util.public_data.fetch`` (download, resume, verify) and then a prepare callable the controller hands in (one of
``demo_data_compute``'s with its converter bound, or the synthetic renderer), and everything the page hears arrives
through queued signals. Cancel is Qt's interruption flag, which ``fetch`` looks at between network reads and the
prepare steps between files.

Each way the work can end is named for the card (``failed(state, reason)``): the network not answering, no
connection at all (*offline*), a damaged download, a full disk, the download folder failing, the preparation
refusing, or a cancel. A cancelled download keeps what had arrived, so the reason says the next try resumes it.
An error of this computer's own (the download folder, or anything unexpected) is wrapped in a sentence that says
what could not be done, with the error named inside it.

A sample folder that is not ready (it has no ``demo.json``, which the prepare steps write last) is what a
preparation that never finished left behind: the app was closed or killed while it converted. It is the app's own,
so it is cleared before the next preparation rather than refused as a folder that already holds files.
"""
from __future__ import annotations

import errno
import logging
import re
import socket
import urllib.error
import urllib.parse
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from datasets.demo_data.card_compute import CHECKING, CONVERTING, DOWNLOADING, FAILED, MAKING, OFFLINE
from datasets.demo_data.check_compute import ANSWER_KEY_NAME
from datasets.demo_data.catalogue import SampleEntry
from datasets.demo_data.demo_data_compute import PrepareCancelled, PrepareError
from util import public_data
from util.public_archives import ARCHIVES
from util.public_data import (
    DownloadCancelled, PublicDataCorrupt, PublicDataLocalError, PublicDataNoSpace, PublicDataUnavailable,
)
from util.safe_delete import safe_rmtree

log = logging.getLogger(__name__)

#: The third ``failed`` state besides FAILED and OFFLINE: the user stopped it, and the card goes back to its rest.
CANCELLED = "cancelled"

NO_ANSWER = "{host} did not answer ({reason})."
NO_CONNECTION = "No connection to {host}."
DAMAGED = "The download is damaged (its checksum does not match) and was deleted."
NO_SPACE = "Not enough space: needs {n} MB in {folder}."
DOWNLOAD_CANCELLED = "Download cancelled. What had arrived is kept, and the next try resumes the download from there."
PREPARE_CANCELLED = "Cancelled. Nothing was kept."
LOCAL_ERROR = "The download folder could not be used ({error})."
UNEXPECTED = "The sample could not be prepared ({error})."

#: The socket errors that mean this computer has no route out, rather than a host that would not talk.
_NO_ROUTE = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN}

Prepare = Callable[..., object]


def host_of(sample: SampleEntry) -> str:
    url = ARCHIVES[sample.archive].url if sample.archive else ""
    return urllib.parse.urlsplit(url).netloc or url


def _offline(exc: BaseException) -> bool:
    """Whether *exc* (a :class:`PublicDataUnavailable`) is this computer having no connection: a name that does not
    resolve, or no route to any network. The cause is read, never the message."""
    cause = exc.__cause__
    reason = getattr(cause, "reason", None) if isinstance(cause, urllib.error.URLError) else cause
    if isinstance(reason, socket.gaierror):
        return True
    return isinstance(reason, OSError) and reason.errno in _NO_ROUTE


def _space_needed(exc: PublicDataNoSpace, sample: SampleEntry) -> int:
    """The megabytes the refusal says are needed; the archive's size and margin when it does not say."""
    found = re.search(r"([\d,]+) needed", str(exc))
    need = int(found.group(1).replace(",", "")) if found else int(
        ARCHIVES[sample.archive].size * (1 + public_data.SPACE_MARGIN))
    return -(-need // 1_000_000)


class SampleWorker(QThread):
    """Downloads *sample*'s archive into *downloads* (when it has one), then calls *prepare* to make its dataset."""

    stage = Signal(str)
    progress = Signal(object, object)    # (bytes held, total bytes): Python ints, past 2**31
    logLine = Signal(str)
    succeeded = Signal(str)              # the sample's dataset folder
    failed = Signal(str, str)            # (FAILED, OFFLINE or CANCELLED, the reason in the card's words)

    def __init__(self, sample: SampleEntry, *, dest: Path, downloads: Path, prepare: Prepare,
                 samples_root: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self.sample = sample
        self._dest, self._downloads, self._prepare = Path(dest), Path(downloads), prepare
        #: The folder the samples live in: a not-ready sample folder inside it is cleared before preparing.
        self._root = Path(samples_root) if samples_root is not None else self._dest.parent
        self._last_mb = -1

    def _on_progress(self, done: int, total: int) -> None:
        mb = done // 1_000_000
        if mb != self._last_mb or done == total:   # a signal per megabyte, not per 64 KiB read
            self._last_mb = mb
            self.progress.emit(done, total)

    def _clear_unfinished(self) -> None:
        """Remove what an unfinished preparation left in the sample's folder: a folder with no ``demo.json``."""
        if self._dest.exists() and not (self._dest / ANSWER_KEY_NAME).is_file():
            self.logLine.emit(f"Clearing what an unfinished preparation left in {self._dest}")
            safe_rmtree(self._dest, inside=self._root)

    def run(self) -> None:  # noqa: D102 — QThread
        sample = self.sample
        try:
            archive = None
            if sample.archive:
                cached = self._downloads / ARCHIVES[sample.archive].filename
                self.stage.emit(CHECKING if cached.is_file() else DOWNLOADING)
                archive = public_data.fetch(sample.archive, dest_dir=self._downloads, progress=self._on_progress,
                                            cancelled=self.isInterruptionRequested)
            self.stage.emit(CONVERTING if sample.archive else MAKING)
            self._clear_unfinished()
            self._prepare(archive, self._dest, log=self.logLine.emit, cancelled=self.isInterruptionRequested)
        except DownloadCancelled:
            self.failed.emit(CANCELLED, DOWNLOAD_CANCELLED)
        except PrepareCancelled:
            self.failed.emit(CANCELLED, PREPARE_CANCELLED)
        except PublicDataUnavailable as exc:
            host = host_of(sample)
            if _offline(exc):
                self.failed.emit(OFFLINE, NO_CONNECTION.format(host=host))
            else:
                said = str(exc).removeprefix(f"{host}: ")
                self.failed.emit(FAILED, NO_ANSWER.format(host=host, reason=said))
        except PublicDataCorrupt as exc:
            log.warning("sample %s: %s", sample.id, exc)
            self.failed.emit(FAILED, DAMAGED)
        except PublicDataNoSpace as exc:
            log.warning("sample %s: %s", sample.id, exc)
            self.failed.emit(FAILED, NO_SPACE.format(n=_space_needed(exc, sample), folder=self._downloads))
        except PublicDataLocalError as exc:
            log.warning("sample %s: %s", sample.id, exc)
            self.failed.emit(FAILED, LOCAL_ERROR.format(error=exc))
        except PrepareError as exc:   # the preparation's own refusal, written for the card
            log.warning("preparing sample %s refused: %s", sample.id, exc)
            self.failed.emit(FAILED, str(exc))
        except Exception as exc:   # anything else: named with its type inside the card's sentence
            log.warning("preparing sample %s failed", sample.id, exc_info=True)
            self.failed.emit(FAILED, UNEXPECTED.format(error=f"{type(exc).__name__}: {exc}"))
        else:
            self.succeeded.emit(str(self._dest))
