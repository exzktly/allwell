"""The public-data fetch, its command line and its test helper, offline.

A local "dataset" is served by a ``file://`` URL into a scratch cache, so none of this reaches a network; the
one test that wants a refusal points at a port nothing listens on. The real archives are the public-data lane's
(``tests/test_zstack_public_data.py``).
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import re
from pathlib import Path

import pytest

from tests import _lanes
from tests._public_data import REQUIRED_VAR, extract, require
from util import public_data
from util.public_archives import ARCHIVES, PublicArchive

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = bytes(range(256)) * 40
SHA = hashlib.sha256(PAYLOAD).hexdigest()


def files(cache):
    """What the cache holds, lock files apart."""
    return sorted(p.name for p in cache.iterdir() if p.suffix != ".lock") if cache.exists() else []


def _cli():
    spec = importlib.util.spec_from_file_location("fetch_public_data_cli", ROOT / "scripts" / "fetch_public_data.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def served(tmp_path, monkeypatch):
    """A one-file dataset ``fake`` whose source is a local file; returns ``(fetcher, source, cache)``."""
    fetcher = public_data
    source = tmp_path / "source" / "fake.zip"
    source.parent.mkdir()
    source.write_bytes(PAYLOAD)
    cache = tmp_path / "cache"
    monkeypatch.setenv("ALLWELL_PUBLIC_DATA_DIR", str(cache))
    monkeypatch.delenv(REQUIRED_VAR, raising=False)
    monkeypatch.setitem(ARCHIVES, "fake", PublicArchive(
        name="fake", url=source.as_uri(), filename="fake.zip", size=len(PAYLOAD), sha256=SHA))
    return fetcher, source, cache


def test_a_good_download_is_verified_and_stamped(served):
    fetcher, source, cache = served
    path = fetcher.fetch("fake")
    assert path == cache / "fake.zip"
    assert path.read_bytes() == PAYLOAD
    assert (cache / "fake.zip.verified").read_text().strip() == f"{SHA} {len(PAYLOAD)} {path.stat().st_mtime_ns}"
    assert files(cache) == ["fake.zip", "fake.zip.verified"]


def test_a_cached_file_is_not_hashed_again(served, monkeypatch):
    fetcher, source, cache = served
    first = fetcher.fetch("fake")
    source.unlink()   # a second download is impossible too
    monkeypatch.setattr(fetcher.hashlib, "sha256", lambda *a, **k: pytest.fail("the cached file was hashed again"))
    assert fetcher.fetch("fake") == first


def test_a_cached_file_that_changed_is_not_trusted_by_its_stamp(served):
    fetcher, source, cache = served
    path = fetcher.fetch("fake")
    stamp_before = (cache / "fake.zip.verified").read_text()
    mtime = path.stat().st_mtime_ns
    path.write_bytes(bytes(reversed(PAYLOAD)))   # same size, other bytes
    os.utime(path, ns=(mtime + 10**9, mtime + 10**9))   # a clock too coarse to see the rewrite must not matter
    again = fetcher.fetch("fake")                # hashed, found wrong, deleted, fetched afresh from the source
    assert again.read_bytes() == PAYLOAD
    assert (cache / "fake.zip.verified").read_text() != stamp_before


def test_a_wrong_hash_is_deleted_and_named(served):
    fetcher, source, cache = served
    wrong = bytes(reversed(PAYLOAD))   # the same size, so only the hash can tell
    assert len(wrong) == len(PAYLOAD) and wrong != PAYLOAD
    source.write_bytes(wrong)
    error = path = None
    try:
        path = fetcher.fetch("fake")
    except fetcher.PublicDataCorrupt as exc:
        error = exc
    assert error is not None, f"no exception was raised and {path} exists"
    assert SHA in str(error) and hashlib.sha256(wrong).hexdigest() in str(error)
    assert files(cache) == [], "a wrong file, a partial one or a stamp was left behind"


def test_a_short_file_is_corrupt_not_unavailable(served):
    fetcher, source, cache = served
    source.write_bytes(PAYLOAD[:-1])
    with pytest.raises(fetcher.PublicDataCorrupt) as caught:
        fetcher.fetch("fake")
    assert not isinstance(caught.value, fetcher.PublicDataUnavailable)
    assert f"{len(PAYLOAD) - 1} bytes, expected {len(PAYLOAD)}" in str(caught.value)
    assert files(cache) == []


def _refused(fetcher, monkeypatch):
    for var in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(var, "*")   # a proxy in the environment must not answer for a closed port
    monkeypatch.setitem(ARCHIVES, "fake", PublicArchive(
        name="fake", url="http://127.0.0.1:9/fake.zip", filename="fake.zip", size=len(PAYLOAD), sha256=SHA))


def test_a_refused_url_is_unavailable_and_names_the_host(served, monkeypatch):
    fetcher, source, cache = served
    _refused(fetcher, monkeypatch)
    with pytest.raises(fetcher.PublicDataUnavailable) as caught:
        fetcher.fetch("fake", timeout=5)
    assert "127.0.0.1:9" in str(caught.value)
    assert caught.value.__cause__ is not None
    assert files(cache) == []


def test_require_skips_with_the_reason(served, monkeypatch):
    fetcher, source, cache = served
    _refused(fetcher, monkeypatch)
    with pytest.raises(pytest.skip.Exception) as caught:
        require("fake")
    assert re.fullmatch(r"fake not cached and the download failed: 127\.0\.0\.1:9: .+", str(caught.value)), \
        str(caught.value)


def test_require_fails_when_the_data_is_required(served, monkeypatch):
    fetcher, source, cache = served
    _refused(fetcher, monkeypatch)
    monkeypatch.setenv(REQUIRED_VAR, "1")
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as caught:
        require("fake")
    assert caught.type is pytest.fail.Exception, "a required archive that cannot be fetched must fail, not skip"
    assert str(caught.value).startswith("fake not cached and the download failed: 127.0.0.1:9: ")


def test_require_fails_a_corrupt_download_even_when_the_data_is_not_required(served):
    fetcher, source, cache = served
    source.write_bytes(bytes(reversed(PAYLOAD)))
    with pytest.raises(pytest.fail.Exception) as caught:
        require("fake")
    assert str(caught.value).startswith("fake is corrupt: ")


def test_require_fails_when_the_cache_folder_itself_fails_even_when_the_data_is_not_required(served):
    fetcher, source, cache = served
    (cache / "fake.zip.part").mkdir(parents=True)   # this machine's fault, never a reason to skip
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as caught:
        require("fake")
    assert caught.type is pytest.fail.Exception
    assert str(caught.value).startswith("fake could not be written to the cache: PublicDataLocalError: ")


def test_require_returns_the_verified_path_without_the_network(served, monkeypatch):
    fetcher, source, cache = served
    assert require("fake") == cache / "fake.zip"
    source.unlink()
    assert require("fake") == cache / "fake.zip"


def test_extract_makes_its_own_directory_under_the_worker_scratch(served, tmp_path, monkeypatch):
    import zipfile

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("ALLWELL_SCRATCH_DIR", str(scratch))
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("top/one.txt", "1")
        z.writestr("top/two.txt", "2")
    (one,) = extract(archive, ["top/one.txt"])
    assert scratch in one.parents and one.read_text() == "1"
    assert not list(one.parent.rglob("two.txt"))


def test_the_default_cache_is_outside_the_tree(monkeypatch, tmp_path):
    fetcher = public_data
    monkeypatch.delenv("ALLWELL_PUBLIC_DATA_DIR", raising=False)
    assert fetcher.cache_dir() == Path.home() / ".cache" / "allwell-zstack-data"
    monkeypatch.setenv("ALLWELL_PUBLIC_DATA_DIR", "/somewhere/else")
    assert fetcher.cache_dir() == Path("/somewhere/else")
    assert fetcher.cache_dir(tmp_path) == Path("/somewhere/else")   # the variable wins over a caller's default
    monkeypatch.delenv("ALLWELL_PUBLIC_DATA_DIR")
    assert fetcher.cache_dir(tmp_path) == tmp_path


def test_no_test_outside_the_lane_asks_for_a_dataset():
    """A test that called ``require`` outside the gated roster would put 108 MB in a lane not gated on it."""
    # Judged by what a file calls, not by whether its text names the helper: the placement guard and its bite cases
    # name ``tests._public_data`` as data and fetch nothing.
    from tests._repo_scan import parse_source_transient
    from tests.test_zstack_tests_are_placed import calls_require
    allowed = set(_lanes.PUBLIC_DATA_FILES) | {Path(__file__).name}
    offenders = [p.name for p in sorted(Path(__file__).parent.glob("test_*.py"))
                 if p.name not in allowed and calls_require(parse_source_transient(p))]
    assert offenders == []


def test_check_downloads_nothing(served, monkeypatch, capsys):
    fetcher, source, cache = served
    monkeypatch.setattr(fetcher.urllib.request, "urlopen", lambda *a, **k: pytest.fail("--check opened a URL"))
    assert _cli().main(["cho", "--check"]) == 1   # nothing cached: reported, not fetched
    assert "not cached" in capsys.readouterr().out
    assert files(cache) == []
    assert fetcher.check("fake") == (cache / "fake.zip", "not cached")


def test_the_command_line_fetches_and_says_why_it_could_not(served, monkeypatch, capsys):
    fetcher, source, cache = served
    cli = _cli()
    monkeypatch.setitem(ARCHIVES, "cho", PublicArchive("cho", source.as_uri(), "cho.zip", len(PAYLOAD), SHA))
    assert cli.main(["cho"]) == 0 and ": verified" in capsys.readouterr().out
    monkeypatch.setitem(ARCHIVES, "cho", PublicArchive("cho", source.as_uri(), "other.zip", len(PAYLOAD) + 1, SHA))
    assert cli.main(["cho"]) == 1
    assert "PublicDataCorrupt: other.zip" in capsys.readouterr().out
    monkeypatch.setitem(ARCHIVES, "cho", PublicArchive("cho", source.as_uri(), "third.zip", len(PAYLOAD), SHA))
    (cache / "third.zip.part").mkdir()
    assert cli.main(["cho"]) == 1
    assert "PublicDataLocalError: " in capsys.readouterr().out


# ── the classification the every-page tour relies on ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raised, expected", [
    (lambda: pytest.skip("no network"), ("skip", "no network")),
    (lambda: pytest.fail("required and refused", pytrace=False), ("fail", "required and refused")),
    (lambda: (_ for _ in ()).throw(public_data.PublicDataCorrupt("bad hash")), ("fail", "bad hash")),
])
def test_a_missing_public_archive_is_classified_not_raised(raised, expected, monkeypatch):
    from tests import _page_datasets

    monkeypatch.setattr("tests._public_data.require", lambda name: raised())
    assert _page_datasets.public_data_missing("cho") == expected
    assert _page_datasets.public_data_missing("mini") is None
