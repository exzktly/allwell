"""Test helper for the public-data lane: ask for a dataset, get its verified path or a skip.

``scripts/fetch_public_data.py`` holds the manifest (URL, size, SHA-256) and does the downloading; this module
is how a test reaches it. Only the files named in ``tests/_lanes.py::PUBLIC_DATA_FILES`` (and the offline test of
this helper, ``test_zstack_public_fetch.py``) may call :func:`require`: a test anywhere else that asked for a
dataset would put a 108 MB download in a lane that is not gated on it.

Nothing here touches the network at import time or during collection; ``require`` does, once, when a test runs
and the cache does not already hold the dataset.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

import pytest

REQUIRED_VAR = "ALLWELL_PUBLIC_DATA_REQUIRED"
_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fetch_public_data.py"


_LOAD_LOCK = threading.Lock()


def fetch_module():
    """The one loaded ``scripts/fetch_public_data.py`` (registered, so its dataclass resolves its own module).

    Loaded under a lock, so a second thread waits for the first to finish rather than receiving the half-built module
    that ``sys.modules`` holds while ``exec_module`` runs; a load that raises is unregistered, so the next call
    tries again instead of returning a module that never finished."""
    with _LOAD_LOCK:
        module = sys.modules.get("fetch_public_data")
        if module is None:
            spec = importlib.util.spec_from_file_location("fetch_public_data", _SCRIPT)
            module = importlib.util.module_from_spec(spec)
            sys.modules["fetch_public_data"] = module
            try:
                spec.loader.exec_module(module)
            except BaseException:
                sys.modules.pop("fetch_public_data", None)
                raise
        return module


def require(name: str) -> Path:
    """The verified archive for dataset *name*: from the cache, else fetched once.

    A network that refuses skips the test with the host and the error, or fails it when
    ``ALLWELL_PUBLIC_DATA_REQUIRED=1`` (CI sets it: a lane that skips silently there reads as run and is not).
    A cached or downloaded file whose size or hash is wrong always fails, and is deleted.
    """
    fetcher = fetch_module()
    try:
        return fetcher.fetch(name)
    except fetcher.PublicDataUnavailable as exc:
        message = f"{name} not cached and the download failed: {exc}"
        if os.environ.get(REQUIRED_VAR) == "1":
            pytest.fail(message)
        pytest.skip(message)
    except fetcher.PublicDataCorrupt as exc:
        pytest.fail(f"{name} is corrupt: {exc}")


def scratch_dir(prefix: str) -> Path:
    """A fresh directory under this worker's ``ALLWELL_SCRATCH_DIR`` (never a numbered pytest temporary directory, CLAUDE.md section 2)."""
    return Path(tempfile.mkdtemp(prefix=prefix + "-", dir=os.environ.get("ALLWELL_SCRATCH_DIR") or None))


def extract(zip_path: Path, members: list[str], dest: Path | None = None) -> list[Path]:
    """Extract only the named *members* of *zip_path* (never the whole archive) and return their paths, in order.

    *dest* is a directory the caller owns; with none, a fresh one is made under ``ALLWELL_SCRATCH_DIR`` (each
    worker has its own) rather than under pytest's numbered temporary directories, which cost every later test
    in the session a directory listing (CLAUDE.md §2, rule 4). A name the archive lacks raises ``KeyError``.
    """
    if dest is None:
        dest = scratch_dir("public-data")
    with zipfile.ZipFile(zip_path) as archive:
        for member in members:
            archive.getinfo(member)   # KeyError before anything is written
        return [Path(archive.extract(member, dest)) for member in members]
