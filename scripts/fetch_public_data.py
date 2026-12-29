"""Fetch and verify the public datasets the Z-stack work and the sample datasets are tested against.

No dataset is committed to the repository or redistributed from it: each is downloaded from its own host
into a cache directory outside the tree. The URLs, sizes and hashes are ``util/public_archives.py`` and the
downloading is ``util/public_data.py``; this is their command line. The terms of each dataset are its host's own;
read them before redistributing anything.

    python scripts/fetch_public_data.py [cho|tubhiswt|bbbc050|bbbc050-gt|hela|gowt1|all] [--check]

Prints one line per dataset (path, size, ``verified`` or the reason) and exits 0 when every dataset named is
verified, 1 otherwise. ``--check`` downloads nothing: it only reports what the cache holds. The cache is
``$ALLWELL_PUBLIC_DATA_DIR``, else ``~/.cache/allwell-zstack-data``.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # run by path, so the repository is not on the path

from util import public_data  # noqa: E402
from util.public_archives import ARCHIVES  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("which", nargs="?", default="all", choices=[*ARCHIVES, "all"])
    parser.add_argument("--check", action="store_true", help="report what the cache holds; download nothing")
    args = parser.parse_args(argv)
    names = list(ARCHIVES) if args.which == "all" else [args.which]
    failed = False
    for name in names:
        archive = ARCHIVES[name]
        if args.check:
            path, verdict = public_data.check(name)
        else:
            try:
                path, verdict = public_data.fetch(name), "verified"
            except (public_data.PublicDataUnavailable, public_data.PublicDataCorrupt,
                    public_data.PublicDataNoSpace, public_data.PublicDataLocalError) as exc:
                path, verdict = public_data.cache_dir() / archive.filename, f"{type(exc).__name__}: {exc}"
        failed = failed or verdict != "verified"
        print(f"{name}: {path} {archive.size} bytes: {verdict}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
