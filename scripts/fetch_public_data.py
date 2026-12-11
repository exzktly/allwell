"""Fetch and verify the two public datasets the Z-stack work is tested against.

Neither dataset is committed to the repository or redistributed from it: each is downloaded from its own host
into a cache directory outside the tree, and checked against the size and SHA-256 recorded here. The terms of
each dataset are its host's own (``celltrackingchallenge.net`` for the Cell Tracking Challenge data, the Open
Microscopy Environment's downloads page for the OME sample); read them before redistributing anything.

    python scripts/fetch_public_data.py [cho|tubhiswt|all] [--check]

Prints one line per dataset (path, size, ``verified`` or the reason) and exits 0 when every dataset named is
verified, 1 otherwise. ``--check`` downloads nothing: it only reports what the cache holds.

The cache is ``$ALLWELL_PUBLIC_DATA_DIR``, else ``~/.cache/allwell-zstack-data``. A file that was verified once is
stamped (``<file>.verified`` holding ``"<sha256> <size> <mtime_ns>"``) and is not hashed again while its size and
modification time still match the stamp, so a test that asks for it a hundred times reads 108 MB once.

Standard library only: ``scripts/`` is read by every guard, and CI runs this before it has installed the test
stack. Verification is never disabled (``urllib`` honours the proxy variables and ``SSL_CERT_FILE``).
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

CHUNK = 1 << 20


@dataclass(frozen=True)
class PublicDataset:
    """One downloadable archive: where it is, what it is called in the cache, and what it must hold."""

    name: str
    url: str
    filename: str
    size: int
    sha256: str


DATASETS: dict[str, PublicDataset] = {
    "cho": PublicDataset(
        name="cho",
        url="https://data.celltrackingchallenge.net/training-datasets/Fluo-N3DH-CHO.zip",
        filename="Fluo-N3DH-CHO.zip",
        size=108_592_002,
        sha256="48d7e32b6408dddd04f1b6e4153e91f19181b405f4c75610629a25e05d40fe77",
    ),
    "tubhiswt": PublicDataset(
        name="tubhiswt",
        url="https://downloads.openmicroscopy.org/images/OME-TIFF/2016-06/tubhiswt-4D.zip",
        filename="tubhiswt-4D.zip",
        size=108_469_270,
        sha256="5302ba69f9ab99743b92b2338f9e46743b71ba3c33a65efc55efc25e1414073c",
    ),
}


class PublicDataUnavailable(Exception):
    """The network refused, timed out, or the host answered something other than 200. Names the host and error."""


class PublicDataCorrupt(Exception):
    """The bytes are not the dataset's: size or SHA-256 differ. Names both values; the file has been deleted."""


def cache_dir() -> Path:
    """``$ALLWELL_PUBLIC_DATA_DIR``, else ``~/.cache/allwell-zstack-data``."""
    override = os.environ.get("ALLWELL_PUBLIC_DATA_DIR")
    return Path(override) if override else Path.home() / ".cache" / "allwell-zstack-data"


def _stamp_path(path: Path) -> Path:
    return path.with_name(path.name + ".verified")


def _stamp_text(dataset: PublicDataset, path: Path) -> str:
    return f"{dataset.sha256} {dataset.size} {path.stat().st_mtime_ns}"


def _stamped(dataset: PublicDataset, path: Path) -> bool:
    """True when *path* is the right size and its stamp still matches it, so no hashing is needed."""
    stamp = _stamp_path(path)
    if not path.is_file() or not stamp.is_file() or path.stat().st_size != dataset.size:
        return False
    return stamp.read_text().strip() == _stamp_text(dataset, path)


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _delete(path: Path) -> None:
    path.unlink(missing_ok=True)
    _stamp_path(path).unlink(missing_ok=True)


def _problem(dataset: PublicDataset, path: Path) -> str | None:
    """Why *path* is not the dataset (its size, else its SHA-256, differs), or ``None`` when it is."""
    size = path.stat().st_size
    if size != dataset.size:
        return f"{dataset.filename}: {size} bytes, expected {dataset.size}"
    found = _sha256_of(path)
    if found != dataset.sha256:
        return f"{dataset.filename}: SHA-256 {found}, expected {dataset.sha256}"
    return None


def _download(dataset: PublicDataset, part: Path, timeout: float) -> str:
    """Stream the archive into *part* and return the SHA-256 of what arrived."""
    host = urllib.parse.urlsplit(dataset.url).netloc or dataset.url
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(dataset.url, timeout=timeout) as response:   # noqa: S310 (a pinned URL)
            status = getattr(response, "status", None)
            if status not in (None, 200):
                raise PublicDataUnavailable(f"{host} answered HTTP {status} for {dataset.url}")
            with part.open("wb") as out:
                for block in iter(lambda: response.read(CHUNK), b""):
                    digest.update(block)
                    out.write(block)
    except PublicDataUnavailable:
        part.unlink(missing_ok=True)
        raise
    except (urllib.error.URLError, OSError, ValueError) as exc:
        part.unlink(missing_ok=True)
        raise PublicDataUnavailable(f"{host}: {type(exc).__name__}: {exc}") from exc
    return digest.hexdigest()


def fetch(name: str, *, timeout: float = 60) -> Path:
    """The verified path of dataset *name* in the cache, downloading it once if it is not there.

    A cached file whose stamp still matches is returned without hashing. A file with no valid stamp is hashed and
    stamped, or deleted and fetched again when it is wrong. A download is checked for size, then for the hash it
    was streamed through, and only then renamed into place; a result that fails either is deleted and raises
    :class:`PublicDataCorrupt`, never returned.
    """
    dataset = DATASETS[name]
    directory = cache_dir()
    path = directory / dataset.filename
    if _stamped(dataset, path):
        return path
    if path.is_file():
        if _problem(dataset, path) is None:
            _stamp_path(path).write_text(_stamp_text(dataset, path) + "\n")
            return path
        _delete(path)   # a cached file that is wrong is fetched afresh; a download that is wrong again raises
    directory.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.part.{os.getpid()}")
    found = _download(dataset, part, timeout)
    size = part.stat().st_size
    if size != dataset.size:
        part.unlink(missing_ok=True)
        raise PublicDataCorrupt(f"{dataset.filename}: downloaded {size} bytes, expected {dataset.size}; "
                                f"the partial file was deleted")
    if found != dataset.sha256:
        part.unlink(missing_ok=True)
        raise PublicDataCorrupt(f"{dataset.filename}: downloaded SHA-256 {found}, expected {dataset.sha256}; "
                                f"the file was deleted")
    os.replace(part, path)
    _stamp_path(path).write_text(_stamp_text(dataset, path) + "\n")
    return path


def check(name: str) -> tuple[Path, str]:
    """What the cache holds for *name*, without downloading: ``(path, "verified")`` or ``(path, reason)``."""
    dataset = DATASETS[name]
    path = cache_dir() / dataset.filename
    if not path.is_file():
        return path, "not cached"
    if _stamped(dataset, path):
        return path, "verified"
    problem = _problem(dataset, path)
    if problem is not None:
        return path, f"corrupt: {problem}"
    _stamp_path(path).write_text(_stamp_text(dataset, path) + "\n")
    return path, "verified"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("which", nargs="?", default="all", choices=[*DATASETS, "all"])
    parser.add_argument("--check", action="store_true", help="report what the cache holds; download nothing")
    args = parser.parse_args(argv)
    names = list(DATASETS) if args.which == "all" else [args.which]
    failed = False
    for name in names:
        size = DATASETS[name].size
        if args.check:
            path, verdict = check(name)
        else:
            try:
                path, verdict = fetch(name), "verified"
            except (PublicDataUnavailable, PublicDataCorrupt) as exc:
                path, verdict = cache_dir() / DATASETS[name].filename, f"{type(exc).__name__}: {exc}"
        failed = failed or verdict != "verified"
        print(f"{name}: {path} {size} bytes: {verdict}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
