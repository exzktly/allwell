"""``util.public_data``: resume, cancel, progress, the free-space check, the lock and removal, against a fake host.

No network: ``opener`` is the seam. The archive served is 40 bytes read and hashed eight at a time, so every chunk
boundary is one a test can stop at.
"""
from __future__ import annotations

import errno
import hashlib
import logging
import os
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
                 declared=None, stop_at=None, content_range=None):
        self.body, self.ranges, self.status, self.content_range = body, ranges, status, content_range
        self.fail_after, self.fail_with = fail_after, fail_with or ConnectionResetError("reset by peer")
        self.declared, self.stop_at = declared, stop_at
        self.requests: list[str | None] = []

    def __call__(self, request, timeout):
        asked = request.get_header("Range")
        self.requests.append(asked)
        start = int(asked[len("bytes="):-1]) if asked and self.ranges else 0
        status = self.status or (206 if asked and self.ranges else 200)
        response = Response(self, self.body[start:self.stop_at], status)
        if status == 206:
            response.headers["Content-Range"] = (self.content_range if self.content_range is not None
                                                 else f"bytes {start}-{len(self.body) - 1}/{len(self.body)}")
        return response


class Response:
    def __init__(self, host, body, status):
        self.host, self.body, self.status, self.sent, self.asked = host, body, status, 0, []
        self.headers = {} if host.declared == "none" else {"Content-Length": str(host.declared or len(body))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        self.asked.append(n)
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
    monkeypatch.setattr(public_data, "NET_CHUNK", 8)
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


def test_a_resumed_part_that_was_never_the_file_is_downloaded_once_more_from_the_start(cache):
    part(cache).write_bytes(b"x" * 16)
    host = Host()
    assert fetch(cache, host).read_bytes() == PAYLOAD
    assert host.requests == ["bytes=16-", None] and not part(cache).exists()


def test_a_complete_part_that_is_wrong_is_downloaded_from_the_start(cache):
    part(cache).write_bytes(b"x" * 40)
    host = Host()
    assert fetch(cache, host).read_bytes() == PAYLOAD
    assert host.requests == [None]


def test_the_second_try_from_the_start_is_the_last(cache):
    part(cache).write_bytes(PAYLOAD[:16])
    host = Host(bytes(reversed(PAYLOAD)))
    with pytest.raises(public_data.PublicDataCorrupt, match="SHA-256"):
        fetch(cache, host)
    assert host.requests == ["bytes=16-", None] and not part(cache).exists()


@pytest.mark.parametrize("content_range", ["bytes 0-39/40", ""])
def test_a_range_that_does_not_start_where_the_part_ends_restarts_the_file(cache, content_range):
    part(cache).write_bytes(PAYLOAD[:16])
    host = Host(content_range=content_range)
    assert fetch(cache, host).read_bytes() == PAYLOAD
    assert host.requests == ["bytes=16-", None]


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


def test_progress_counts_through_what_was_held_and_ends_at_the_total(cache):
    part(cache).write_bytes(PAYLOAD[:16])
    seen = []
    fetch(cache, Host(), progress=lambda done, total: seen.append((done, total)))
    assert seen == [(8, 40), (16, 40), (16, 40), (24, 40), (32, 40), (40, 40), (40, 40)]


def test_progress_starts_over_when_the_host_restarts_the_file(cache):
    part(cache).write_bytes(PAYLOAD[:16])
    seen = []
    fetch(cache, Host(ranges=False), progress=lambda done, total: seen.append(done))
    assert seen == [8, 16, 0, 8, 16, 24, 32, 40, 40]


def test_a_stamped_archive_still_reports_that_it_is_complete(cache):
    fetch(cache, Host())
    seen = []
    host = Host()
    fetch(cache, host, progress=lambda done, total: seen.append((done, total)))
    assert seen == [(40, 40)] and host.requests == []


def test_a_complete_part_reports_its_hashing_then_the_total(cache):
    part(cache).write_bytes(PAYLOAD)
    seen = []
    fetch(cache, Host(), progress=lambda done, total: seen.append(done))
    assert seen == [8, 16, 24, 32, 40, 40]


def test_an_unstamped_cached_file_is_hashed_with_progress_and_can_be_cancelled(cache):
    (cache / "set.zip").write_bytes(PAYLOAD)
    seen = []
    assert fetch(cache, Host(), progress=lambda done, total: seen.append(done)).read_bytes() == PAYLOAD
    assert seen == [8, 16, 24, 32, 40, 40]
    (cache / "set.zip.verified").unlink()
    asked = []
    host = Host()
    with pytest.raises(public_data.DownloadCancelled):
        fetch(cache, host, cancelled=lambda: asked.append(1) or len(asked) == 3)
    assert (cache / "set.zip").read_bytes() == PAYLOAD and host.requests == []


def test_the_network_is_read_a_small_piece_at_a_time_through_read1(cache, monkeypatch):
    monkeypatch.setattr(public_data, "NET_CHUNK", 4)
    opened = []

    class Read1(Response):
        def read1(self, n):
            return Response.read(self, n)

        def read(self, n):
            pytest.fail("read() was used where read1() exists")

    def open_(request, timeout):
        response = Host()(request, timeout)
        response.__class__ = Read1
        opened.append(response)
        return response

    seen = []
    fetch(cache, open_, progress=lambda done, total: seen.append(done))
    assert set(opened[0].asked) == {4} and seen == [0, *range(4, 41, 4), 40]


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


@pytest.mark.skipif(os.name == "nt", reason="flock is the POSIX lock")
@pytest.mark.parametrize("code", [errno.ENOSYS, errno.ENOLCK, errno.EOPNOTSUPP])
def test_a_volume_that_cannot_lock_is_downloaded_to_without_the_lock(cache, monkeypatch, caplog, code):
    import fcntl

    def refuse(fd, op):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(fcntl, "flock", refuse)
    got = []
    worker = threading.Thread(target=lambda: got.append(fetch(cache, Host())), daemon=True)
    with caplog.at_level(logging.WARNING, logger=public_data.__name__):
        worker.start()
        worker.join(5)
    assert got == [cache / "set.zip"], "it waited for a lock the volume cannot give"
    assert "cannot be locked" in caplog.text and "downloading without the lock" in caplog.text


@pytest.mark.skipif(os.name == "nt", reason="flock is the POSIX lock")
def test_a_lock_another_process_holds_is_waited_for(cache, monkeypatch):
    import fcntl

    def held(fd, op):
        raise BlockingIOError(errno.EWOULDBLOCK, "held")

    monkeypatch.setattr(fcntl, "flock", held)
    with (cache / "x.lock").open("ab") as handle:
        assert public_data._try_lock(handle) is False


# ── this machine's own failures ──────────────────────────────────────────────────────────────────────────────────────

def test_a_part_that_cannot_be_written_is_a_local_error_naming_it(cache):
    part(cache).mkdir()
    host = Host()
    with pytest.raises(public_data.PublicDataLocalError) as caught:
        fetch(cache, host)
    assert str(caught.value).startswith(f"{part(cache)}: IsADirectoryError")
    assert not isinstance(caught.value, public_data.PublicDataUnavailable)


def test_a_write_that_fails_part_way_is_a_local_error(cache, monkeypatch):
    real_open = type(part(cache)).open

    class Full:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.handle.close()

        def write(self, block):
            raise OSError(errno.ENOSPC, "No space left on device")

    def open_(self, mode="r", *a, **k):
        handle = real_open(self, mode, *a, **k)
        return Full(handle) if self.name.endswith(".part") and "w" in mode else handle

    monkeypatch.setattr(type(part(cache)), "open", open_)
    with pytest.raises(public_data.PublicDataLocalError, match="No space left on device"):
        fetch(cache, Host())


def test_a_folder_that_cannot_be_made_is_a_local_error(cache):
    (cache / "file").write_text("")
    with pytest.raises(public_data.PublicDataLocalError, match="file"):
        public_data.fetch("set", dest_dir=cache / "file" / "sub", opener=Host())


# ── removal ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_remove_deletes_the_archive_with_its_stamp_part_and_lock(cache):
    fetch(cache, Host())
    part(cache).write_bytes(b"x")
    (cache / "other.zip").write_bytes(b"kept")
    removed = public_data.remove("set", dest_dir=cache)
    assert sorted(p.name for p in removed) == ["set.zip", "set.zip.lock", "set.zip.part", "set.zip.verified"]
    assert sorted(p.name for p in cache.iterdir()) == ["other.zip"]
    assert public_data.remove("set", dest_dir=cache) == []


def test_remove_refuses_while_another_process_downloads(cache):
    fetch(cache, Host())
    with (cache / "set.zip.lock").open("ab") as lock:
        assert public_data._try_lock(lock)
        with pytest.raises(public_data.PublicDataLocalError, match="another process is downloading it"):
            public_data.remove("set", dest_dir=cache)
    assert (cache / "set.zip").exists() and (cache / "set.zip.verified").exists()
