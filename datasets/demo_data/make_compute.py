"""Fetch and prepare one sample dataset, without Qt: what the Sample Data page's worker thread does, and an agent's job.

:func:`make` is ``util.public_data.fetch`` (download, resume, verify) and then one of :func:`preparers`' steps. Each way it
can end short is a :class:`NotMade` with the card's state and the reason in the card's words: the network not answering, no
connection at all (*offline*), a damaged download, a full disk, the download folder failing, the preparation refusing, or a
cancel. A cancelled download keeps what had arrived, so the reason says the next try resumes it. An error of this computer's
own (the download folder, or anything unexpected) is wrapped in a sentence that says what could not be done, with the error
named inside it.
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

from datasets.demo_data import demo_data_compute, synthetic_compute
from datasets.demo_data.card_compute import CHECKING, CONVERTING, DOWNLOADING, FAILED, MAKING, OFFLINE
from datasets.demo_data.catalogue import SampleEntry
from datasets.demo_data.check_compute import ANSWER_KEY_NAME
from datasets.demo_data.demo_data_compute import PrepareCancelled, PrepareError
from util import public_data
from util.public_archives import ARCHIVES
from util.public_data import (
    DownloadCancelled, PublicDataCorrupt, PublicDataLocalError, PublicDataNoSpace, PublicDataUnavailable,
)
from util.safe_delete import safe_rmtree

log = logging.getLogger(__name__)

#: The third state besides FAILED and OFFLINE: the user stopped it, and the card goes back to its rest.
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


class NotMade(Exception):
    """The sample was not made. *state* is FAILED, OFFLINE or CANCELLED, and the message the reason in the card's words."""

    def __init__(self, state: str, reason: str) -> None:
        super().__init__(reason)
        self.state = state


def preparers(loose: Callable | None) -> dict[str, Prepare | None]:
    """Each sample's prepare step, ``(archive, dest, *, log, cancelled)``, or ``None`` when its converter is missing from
    this build. *loose* is Zip Loose Folder's converter, passed in because a tool imports no other tool."""

    def ctc(sample_id: str) -> Prepare:
        def prepare(archive, dest, *, log, cancelled):
            return demo_data_compute.prepare_ctc(sample_id, archive, dest, loose, log=log, cancelled=cancelled)
        return prepare

    def bbbc050(archive, dest, *, log, cancelled):
        return demo_data_compute.prepare_bbbc050(archive, dest, loose, log=log, cancelled=cancelled)

    made: dict[str, Prepare] = {**{sample_id: ctc(sample_id) for sample_id in demo_data_compute.CTC_SEQUENCES},
                                "bbbc050": bbbc050}
    return {**{sample_id: prepare if loose is not None else None for sample_id, prepare in made.items()},
            synthetic_compute.SAMPLE_ID: _make_synthetic}


def _make_synthetic(_archive, dest: Path, *, log, cancelled) -> None:
    synthetic_compute.render_synthetic_plate(dest)
    if cancelled():   # drawing takes about a second and is not interrupted; a cancel during it still keeps nothing
        safe_rmtree(dest, inside=Path(dest).parent)
        raise PrepareCancelled("Cancelled.")
    log(f"Drew the synthetic plate in {dest}")


def clear_unfinished(dest: Path, samples_root: Path, say: Callable[[str], None]) -> None:
    """Remove what an unfinished preparation left in the page's own folder for a sample: one with no ``demo.json``."""
    if dest.exists() and not (dest / ANSWER_KEY_NAME).is_file():
        say(f"Clearing what an unfinished preparation left in {dest}")
        safe_rmtree(dest, inside=samples_root)


def make(sample: SampleEntry, *, dest: Path, downloads: Path, prepare: Prepare, stage: Callable[[str], None],
         progress: Callable[[int, int], None], say: Callable[[str], None], cancelled: Callable[[], bool],
         samples_root: Path | None = None) -> None:
    """Download *sample*'s archive into *downloads* (when it has one), then *prepare* its dataset in *dest*, or raise
    :class:`NotMade`. With *samples_root* the folder is the page's own and is cleared of an unfinished preparation first."""
    try:
        archive = None
        if sample.archive:
            cached = downloads / ARCHIVES[sample.archive].filename
            stage(CHECKING if cached.is_file() else DOWNLOADING)
            archive = public_data.fetch(sample.archive, dest_dir=downloads, progress=progress, cancelled=cancelled)
        stage(CONVERTING if sample.archive else MAKING)
        if samples_root is not None:
            clear_unfinished(dest, samples_root, say)
        prepare(archive, dest, log=say, cancelled=cancelled)
    except DownloadCancelled as exc:
        raise NotMade(CANCELLED, DOWNLOAD_CANCELLED) from exc
    except PrepareCancelled as exc:
        raise NotMade(CANCELLED, PREPARE_CANCELLED) from exc
    except PublicDataUnavailable as exc:
        host = host_of(sample)
        if _offline(exc):
            raise NotMade(OFFLINE, NO_CONNECTION.format(host=host)) from exc
        raise NotMade(FAILED, NO_ANSWER.format(host=host, reason=str(exc).removeprefix(f"{host}: "))) from exc
    except PublicDataCorrupt as exc:
        log.warning("sample %s: %s", sample.id, exc)
        raise NotMade(FAILED, DAMAGED) from exc
    except PublicDataNoSpace as exc:
        log.warning("sample %s: %s", sample.id, exc)
        raise NotMade(FAILED, NO_SPACE.format(n=_space_needed(exc, sample), folder=downloads)) from exc
    except PublicDataLocalError as exc:
        log.warning("sample %s: %s", sample.id, exc)
        raise NotMade(FAILED, LOCAL_ERROR.format(error=exc)) from exc
    except PrepareError as exc:   # the preparation's own refusal, written for the card
        log.warning("preparing sample %s refused: %s", sample.id, exc)
        raise NotMade(FAILED, str(exc)) from exc
    except Exception as exc:   # anything else: named with its type inside the card's sentence
        log.warning("preparing sample %s failed", sample.id, exc_info=True)
        raise NotMade(FAILED, UNEXPECTED.format(error=f"{type(exc).__name__}: {exc}")) from exc
