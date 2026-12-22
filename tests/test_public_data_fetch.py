"""``util.public_data.fetch``: resume, cancel, progress, the free-space check and the lock, against a fake host.

No network: ``opener`` is the seam. The archive served is 40 bytes read eight at a time, so every chunk boundary is
one a test can stop at.
"""
from __future__ import annotations

import hashlib
import http.client
import threading
import time
import urllib.error
from collections import namedtuple

import pytest

from util import public_data
from util.public_archives import ARCHIVES, PublicArchive

PAYLOAD = bytes(range(100, 140))
URL = "https://example.invalid/set.zip"
Usage = namedtuple("Usage", "total used free")


class Host:
    """A fake ``urlopen``: serves *body*, honouring Range unless told not to, and records every request."""

    def __init__(self, body=PAYLOAD, *, ranges=True, status=None, fail_after=None, fail_with=None,
                 declared=None, stop_at=None):
        self.body, self.ranges, self.status = body, ranges, status
        self.fail_after, self.fail_with = fail_after, fail_with or ConnectionResetError("reset by peer")
        self.declared, self.stop_at = declared, stop_at
        self.requests: list[str | None] = []

    def __call__(self, request, timeout):
        asked = request.get_header("Range")
        self.requests.append(asked)
        start = int(asked[len("bytes="):-1]) if asked and self.ranges else 0
        status = self.status or (206 if asked and self.ranges else 200)
        return Response(self, self.body[start:self.stop_at], status)


class Response:
    def __init__(self, host, body, status):
        self.host, self.body, self.status, self.sent = host, body, status, 0
        self.headers = {} if host.declared == "none" else {"Content-Length": str(host.declared or len(body))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        if self.host.fail_after is not None and self.sent >= self.host.fail_after:
            raise self.host.fail_with
        block = self.body[self.sent:self.sent + n]
        self.sent += len(block)
        return block


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setitem(ARCHIVES, "set", PublicArchive(
        "set", URL, "set.zip", len(PAYLOAD), hashlib.sha256(PAYLOAD).hexdigest()))
    monkeypatch.setattr(public_data, "CHUNK", 8)
    monkeypatch.setattr(public_data, "LOCK_POLL_S", 0.01)
    return tmp_path


def fetch(cache, host, **kw):
    return public_data.fetch("set", dest_dir=cache, opener=host, **kw)


def part(cache):
    return cache / "set.zip.part"


# ── resume ───────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("failure", [ConnectionResetError("reset"), http.client.IncompleteRead(b"")])
def test_an_interrupted_download_is_kept_and_the_next_call_asks_for_the_rest(cache, failure):
    with pytest.raises(public_data.PublicDataUnavailable, match="example.invalid"):
        fetch(cache, Host(fail_after=16, fail_with=failure))
    assert part(cache).read_bytes() == PAYLOAD[:16] and not (cache / "set.zip").exists()
    host = Host()
    assert fetch(cache, host).read_bytes() == PAYLOAD
    assert host.requests == ["bytes=16-"] and not part(cache).exists()


def test_a_first_download_asks_for_no_range(cache):
    host = Host()
    fetch(cache, host)
    assert host.requests == [None]


@pytest.mark.parametrize("status", [200, None])
def test_a_host_that_sends_the_whole_file_restarts_it(cache, status):
    part(cache).write_bytes(PAYLOAD[:16])
    host = Host(ranges=False, status=status)

    def open_(request, timeout):
        response = host(request, timeout)
        response.status = status
        return response

    assert fetch(cache, open_).read_bytes() == PAYLOAD
    assert host.requests == ["bytes=16-"]


def test_a_connection_closed_short_of_the_declared_length_is_an_interruption(cache):
    with pytest.raises(public_data.PublicDataUnavailable, match="closed after 24 of 40 bytes"):
        fetch(cache, Host(stop_at=24, declared=40))
    assert part(cache).read_bytes() == PAYLOAD[:24]


@pytest.mark.parametrize("declared", ["none", None])
def test_a_body_that_is_short_and_says_nothing_longer_is_the_wrong_file(cache, declared):
    with pytest.raises(public_data.PublicDataCorrupt, match="24 bytes, expected 40"):
        fetch(cache, Host(stop_at=24, declared=declared))
    assert not part(cache).exists()


def test_a_resumed_part_that_was_never_the_file_is_deleted(cache):
    part(cache).write_bytes(b"x" * 16)
    with pytest.raises(public_data.PublicDataCorrupt, match="SHA-256"):
        fetch(cache, Host())
    assert not part(cache).exists() and not (cache / "set.zip").exists()


def test_a_part_longer_than_the_archive_is_thrown_away_first(cache):
    part(cache).write_bytes(b"x" * 41)
    host = Host()
    assert fetch(cache, host).read_bytes() == PAYLOAD
    assert host.requests == [None]


def test_a_complete_part_is_verified_without_asking_the_host(cache):
    part(cache).write_bytes(PAYLOAD)
    host = Host()
    assert fetch(cache, host).read_bytes() == PAYLOAD
    assert host.requests == [] and (cache / "set.zip.verified").exists()


def _http_error(code):
    def open_(request, timeout):
        raise urllib.error.HTTPError(URL, code, "no", {}, None)
    return open_


@pytest.mark.parametrize("code, kept", [(416, False), (503, True)])
def test_only_a_range_the_host_will_not_serve_discards_the_part(cache, code, kept):
    part(cache).write_bytes(PAYLOAD[:16])
    with pytest.raises(public_data.PublicDataUnavailable):
        fetch(cache, _http_error(code))
    assert part(cache).exists() is kept


@pytest.mark.parametrize("held, status", [(16, 204), (0, 206)])
def test_an_answer_that_is_not_the_one_asked_for_is_refused_and_the_part_kept(cache, held, status):
    if held:
        part(cache).write_bytes(PAYLOAD[:held])
    with pytest.raises(public_data.PublicDataUnavailable, match=f"HTTP {status}"):
        fetch(cache, Host(status=status))
    assert (part(cache).read_bytes() if held else b"") == PAYLOAD[:held]


# ── cancel and progress ──────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("as_event", [False, True])
def test_a_cancel_stops_between_chunks_and_keeps_what_arrived(cache, as_event):
    event = threading.Event()

    def progress(done, total):
        if done >= 16:
            event.set()

    with pytest.raises(public_data.DownloadCancelled):
        fetch(cache, Host(), progress=progress, cancelled=event if as_event else event.is_set)
    assert part(cache).read_bytes() == PAYLOAD[:16]
    host = Host()
    assert fetch(cache, host, cancelled=lambda: False).read_bytes() == PAYLOAD
    assert host.requests == ["bytes=16-"]


def test_a_cancel_before_the_start_asks_the_host_nothing(cache):
    host = Host()
    with pytest.raises(public_data.DownloadCancelled):
        fetch(cache, host, cancelled=lambda: True)
    assert host.requests == []


def test_a_cancel_while_the_held_part_is_being_read_is_heard(cache):
    part(cache).write_bytes(PAYLOAD[:32])
    seen = []

    def cancelled():
        seen.append(1)
        return len(seen) == 2   # the second chunk of the part

    host = Host()
    with pytest.raises(public_data.DownloadCancelled):
        fetch(cache, host, cancelled=cancelled)
    assert host.requests == [] and len(seen) == 2


def test_progress_counts_from_what_was_held_and_ends_at_the_total(cache):
    part(cache).write_bytes(PAYLOAD[:16])
    seen = []
    fetch(cache, Host(), progress=lambda done, total: seen.append((done, total)))
    assert seen == [(16, 40), (24, 40), (32, 40), (40, 40)]


def test_progress_starts_over_when_the_host_restarts_the_file(cache):
    part(cache).write_bytes(PAYLOAD[:16])
    seen = []
    fetch(cache, Host(ranges=False), progress=lambda done, total: seen.append(done))
    assert seen == [0, 8, 16, 24, 32, 40]


# ── free space ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _free(monkeypatch, free):
    monkeypatch.setattr(public_data.shutil, "disk_usage", lambda path: Usage(10**9, 0, free))


@pytest.mark.parametrize("held, need", [(0, 44), (16, 28)])
def test_the_space_asked_for_is_what_is_left_plus_a_tenth(cache, monkeypatch, held, need):
    if held:
        part(cache).write_bytes(PAYLOAD[:held])
    host = Host()
    _free(monkeypatch, need - 1)
    with pytest.raises(public_data.PublicDataNoSpace) as caught:
        fetch(cache, host)
    assert str(caught.value) == (f"Not enough free space to download set.zip into {cache}: "
                                 f"{need - 1:,} bytes free, {need:,} needed")
    assert host.requests == []
    _free(monkeypatch, need)
    assert fetch(cache, host).read_bytes() == PAYLOAD


def test_a_volume_that_cannot_be_asked_is_not_refused(cache, monkeypatch):
    def broken(path):
        raise OSError("no statvfs here")

    monkeypatch.setattr(public_data.shutil, "disk_usage", broken)
    assert fetch(cache, Host()).read_bytes() == PAYLOAD


# ── two downloads at once ────────────────────────────────────────────────────────────────────────────────────────────

def test_a_second_fetch_waits_for_the_first_and_takes_its_archive(cache, monkeypatch):
    monkeypatch.setattr(public_data, "_sha256_of", lambda path: pytest.fail("the first one's archive was hashed again"))
    lock = (cache / "set.zip.lock").open("ab")
    assert public_data._try_lock(lock)
    host, got = Host(), []
    def ask():
        try:
            got.append(fetch(cache, host))
        except pytest.fail.Exception as failed:
            got.append(str(failed))

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    time.sleep(0.2)
    assert not got and host.requests == [], "it did not wait for the lock"
    (cache / "set.zip").write_bytes(PAYLOAD)
    public_data._write_stamp(ARCHIVES["set"], cache / "set.zip")
    lock.close()
    worker.join(10)
    assert got == [cache / "set.zip"] and host.requests == []


def test_a_fetch_waiting_for_the_lock_can_be_cancelled(cache):
    with (cache / "set.zip.lock").open("ab") as lock:
        assert public_data._try_lock(lock)
        event = threading.Event()
        timer = threading.Timer(0.1, event.set)
        timer.start()
        with pytest.raises(public_data.DownloadCancelled):
            fetch(cache, Host(), cancelled=event)
        timer.join()
