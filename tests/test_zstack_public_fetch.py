"""The public-data fetch script and its test helper, offline.

A local "dataset" is served by a ``file://`` URL into a scratch cache, so none of this reaches a network; the
one test that wants a refusal points at a port nothing listens on. The real archives are the public-data lane's
(``tests/test_zstack_public_data.py``).
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path

import pytest

from tests import _lanes
from tests._public_data import REQUIRED_VAR, extract, fetch_module, require

PAYLOAD = bytes(range(256)) * 40
SHA = hashlib.sha256(PAYLOAD).hexdigest()


@pytest.fixture
def served(tmp_path, monkeypatch):
    """A one-file dataset ``fake`` whose source is a local file; returns ``(fetcher, source, cache)``."""
    fetcher = fetch_module()
    source = tmp_path / "source" / "fake.zip"
    source.parent.mkdir()
    source.write_bytes(PAYLOAD)
    cache = tmp_path / "cache"
    monkeypatch.setenv("ALLWELL_PUBLIC_DATA_DIR", str(cache))
    monkeypatch.delenv(REQUIRED_VAR, raising=False)
    monkeypatch.setitem(fetcher.DATASETS, "fake", fetcher.PublicDataset(
        name="fake", url=source.as_uri(), filename="fake.zip", size=len(PAYLOAD), sha256=SHA))
    return fetcher, source, cache


def test_a_good_download_is_verified_and_stamped(served):
    fetcher, source, cache = served
    path = fetcher.fetch("fake")
    assert path == cache / "fake.zip"
    assert path.read_bytes() == PAYLOAD
    assert (cache / "fake.zip.verified").read_text().strip() == f"{SHA} {len(PAYLOAD)} {path.stat().st_mtime_ns}"
    assert sorted(p.name for p in cache.iterdir()) == ["fake.zip", "fake.zip.verified"]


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
    assert list(cache.iterdir()) == [], "a wrong file, a partial one or a stamp was left behind"


def test_a_short_file_is_corrupt_not_unavailable(served):
    fetcher, source, cache = served
    source.write_bytes(PAYLOAD[:-1])
    with pytest.raises(fetcher.PublicDataCorrupt) as caught:
        fetcher.fetch("fake")
    assert not isinstance(caught.value, fetcher.PublicDataUnavailable)
    assert f"{len(PAYLOAD) - 1} bytes, expected {len(PAYLOAD)}" in str(caught.value)
    assert list(cache.iterdir()) == []


def _refused(fetcher, monkeypatch):
    for var in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(var, "*")   # a proxy in the environment must not answer for a closed port
    monkeypatch.setitem(fetcher.DATASETS, "fake", fetcher.PublicDataset(
        name="fake", url="http://127.0.0.1:9/fake.zip", filename="fake.zip", size=len(PAYLOAD), sha256=SHA))


def test_a_refused_url_is_unavailable_and_names_the_host(served, monkeypatch):
    fetcher, source, cache = served
    _refused(fetcher, monkeypatch)
    with pytest.raises(fetcher.PublicDataUnavailable) as caught:
        fetcher.fetch("fake", timeout=5)
    assert "127.0.0.1:9" in str(caught.value)
    assert caught.value.__cause__ is not None
    assert not cache.exists() or list(cache.iterdir()) == []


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


def test_the_manifest_holds_the_sizes_and_hashes_of_section_4a():
    fetcher = fetch_module()
    assert {n: (d.filename, d.size, d.sha256) for n, d in fetcher.DATASETS.items() if n != "fake"} == {
        "cho": ("Fluo-N3DH-CHO.zip", 108_592_002,
                "48d7e32b6408dddd04f1b6e4153e91f19181b405f4c75610629a25e05d40fe77"),
        "tubhiswt": ("tubhiswt-4D.zip", 108_469_270,
                     "5302ba69f9ab99743b92b2338f9e46743b71ba3c33a65efc55efc25e1414073c"),
    }
    assert fetcher.DATASETS["cho"].url.startswith("https://") and fetcher.DATASETS["tubhiswt"].url.startswith("https://")


def test_loading_the_script_reaches_no_network(monkeypatch):
    import urllib.request

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("a download at import time"))
    monkeypatch.delitem(sys.modules, "fetch_public_data", raising=False)
    assert fetch_module().DATASETS


def test_the_default_cache_is_outside_the_tree(monkeypatch):
    fetcher = fetch_module()
    monkeypatch.delenv("ALLWELL_PUBLIC_DATA_DIR", raising=False)
    assert fetcher.cache_dir() == Path.home() / ".cache" / "allwell-zstack-data"
    monkeypatch.setenv("ALLWELL_PUBLIC_DATA_DIR", "/somewhere/else")
    assert fetcher.cache_dir() == Path("/somewhere/else")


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
    assert fetcher.main(["cho", "--check"]) == 1   # nothing cached: reported, not fetched
    assert "not cached" in capsys.readouterr().out
    assert not cache.exists() or list(cache.iterdir()) == []
    assert fetcher.check("fake") == (cache / "fake.zip", "not cached")


# ── the loader and the classification the every-page tour relies on ──────────────────────────────────────────────────

def _fake_script(tmp_path, body: str):
    script = tmp_path / "fake_fetch.py"
    script.write_text(body)
    return script


def test_a_second_thread_never_gets_a_half_built_fetch_module(tmp_path, monkeypatch):
    import threading

    from tests import _public_data

    monkeypatch.setitem(sys.modules, "fetch_public_data", None)   # undo removes the fake; delitem would leave it
    monkeypatch.setattr(_public_data, "_SCRIPT", _fake_script(tmp_path, "import time\ntime.sleep(0.5)\nFINISHED = True\n"))
    seen: list[bool] = []

    def ask():
        seen.append(hasattr(_public_data.fetch_module(), "FINISHED"))

    threads = [threading.Thread(target=ask) for _ in range(2)]
    threads[0].start()
    while sys.modules.get("fetch_public_data") is None and threads[0].is_alive():
        pass   # the first thread has registered the module and is inside its slow exec
    threads[1].start()
    for thread in threads:
        thread.join()
    assert seen == [True, True], "a thread was handed the module before its exec finished"


def test_a_fetch_module_that_failed_to_load_is_not_left_registered(tmp_path, monkeypatch):
    from tests import _public_data

    monkeypatch.setitem(sys.modules, "fetch_public_data", None)   # undo removes the fake; delitem would leave it
    monkeypatch.setattr(_public_data, "_SCRIPT", _fake_script(tmp_path, "raise RuntimeError('broken script')\n"))
    with pytest.raises(RuntimeError, match="broken script"):
        _public_data.fetch_module()
    assert sys.modules.get("fetch_public_data") is None


@pytest.mark.parametrize("raised, expected", [
    (lambda: pytest.skip("no network"), ("skip", "no network")),
    (lambda: pytest.fail("required and refused", pytrace=False), ("fail", "required and refused")),
    (lambda: (_ for _ in ()).throw(fetch_module().PublicDataCorrupt("bad hash")), ("fail", "bad hash")),
])
def test_a_missing_public_archive_is_classified_not_raised(raised, expected, monkeypatch):
    from tests import _page_datasets

    monkeypatch.setattr("tests._public_data.require", lambda name: raised())
    assert _page_datasets.public_data_missing("cho") == expected
    assert _page_datasets.public_data_missing("mini") is None
