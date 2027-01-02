"""Copy a file of saved work beside itself before it is replaced. Qt-free: Review's persistence and the dataset tools
both use it."""

from __future__ import annotations

import errno
import logging
import os
from collections.abc import Iterator
from pathlib import Path

from util.aw_safe import swallow

_logger = logging.getLogger("review")

#: What ``fsync`` answers on a filesystem that has no such call. Anything else means the bytes may not be on disk.
_NO_FSYNC = {errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS}


def kept_names(p: Path, tag: str = "unreadable") -> Iterator[Path]:
    """The names a kept copy of *p* may take: numbered ones, then one that cannot already be taken, so running out of
    tidy names never turns into abandoning every save from here on. *tag* says in the name why the copy was made."""
    for n in range(1, 100):
        yield p.with_name(f"{p.stem}.{tag}-{n}{p.suffix}")
    yield p.with_name(f"{p.stem}.{tag}-{os.getpid()}-{os.urandom(4).hex()}{p.suffix}")


def keep_copy(p: Path, tag: str = "unreadable") -> Path:
    """Copy *p* beside itself and return the copy, or the copy already there that holds the same bytes. Raises
    ``OSError`` when no copy can be made; no file that exists is written."""
    data = p.read_bytes()
    for alt in kept_names(p, tag):
        if alt.exists():
            with swallow(f"reading the kept copy {alt}"):
                if alt.read_bytes() == data:
                    return alt
            continue
        try:
            fh = open(alt, "xb")
        except FileExistsError:             # a link that leads nowhere, or another program took the name just now
            continue
        try:
            with fh:
                fh.write(data)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError as exc:
                    if exc.errno not in _NO_FSYNC:
                        raise
                    _logger.debug("fsync unsupported for %s: %s", alt, exc)
        except OSError:
            # A copy cut short must not pass for one.
            with swallow(f"removing the part-written {alt}"):
                alt.unlink()
            raise
        return alt
    raise OSError(f"no free name to keep a copy of {p.name} under")
