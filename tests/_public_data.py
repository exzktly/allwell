"""Test helper for the public-data lane: ask for a dataset, get its verified path or a skip.

``util/public_archives.py`` holds the records (URL, size, SHA-256) and ``util/public_data.py`` does the
downloading; this module is how a test reaches them. Only the files named in ``tests/_lanes.py::PUBLIC_DATA_FILES`` (and the offline test of
this helper, ``test_zstack_public_fetch.py``) may call :func:`require`: a test anywhere else that asked for a
dataset would put a 108 MB download in a lane that is not gated on it.

Nothing here touches the network at import time or during collection; ``require`` does, once, when a test runs
and the cache does not already hold the dataset.
"""
from __future__ import annotations

import os
import tempfile
import zipfile
from pathlib import Path

import pytest

from tests._skip_or_fail import skip_or_fail
from util import public_data

REQUIRED_VAR = "ALLWELL_PUBLIC_DATA_REQUIRED"


def require(name: str) -> Path:
    """The verified archive for dataset *name*: from the cache, else fetched once.

    A network that refuses skips the test with the host and the error, or fails it when
    ``ALLWELL_PUBLIC_DATA_REQUIRED=1`` (CI sets it: a lane that skips silently there reads as run and is not).
    A cached or downloaded file whose size or hash is wrong always fails, and is deleted. So does a failure of the
    cache folder itself (full, read-only, a file held open): that is this machine, not the network.
    """
    try:
        return public_data.fetch(name)
    except public_data.PublicDataUnavailable as exc:
        message = f"{name} not cached and the download failed: {exc}"
        skip_or_fail(message, REQUIRED_VAR)
    except public_data.PublicDataCorrupt as exc:
        pytest.fail(f"{name} is corrupt: {exc}")
    except (public_data.PublicDataLocalError, public_data.PublicDataNoSpace) as exc:
        pytest.fail(f"{name} could not be written to the cache: {type(exc).__name__}: {exc}")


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
