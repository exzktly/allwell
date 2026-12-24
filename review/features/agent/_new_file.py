"""Where a request may write a file of its own, and how the file gets there whole.

Shared by the requests that write one file for the person (a report, a movie). The MCP server has already held the path to
the allowed folders; what is held here is what the file may stand beside.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable, Collection
from pathlib import Path
from typing import TypeVar

from agent.protocol import Refused
from util.image_exts import GROUP_IMAGE_EXTS

T = TypeVar("T")
#: Files that say a folder holds a microscope's images. A PNG or JPEG is as often a figure.
RAW_IMAGES = (GROUP_IMAGE_EXTS | {".czi", ".nd2"}) - {".png", ".jpg", ".jpeg"}


def destination(given: str, suffixes: Collection[str], is_a: str, what: str) -> Path:
    """*given* as a path that a *what* (``"report"``) may be written to. *is_a* says what it is, for a wrong ending."""
    path = Path(given).expanduser()
    if not path.is_absolute():
        raise Refused(f"{given!r} is not an absolute path.")
    path = path.resolve()
    if path.suffix.lower() not in suffixes:
        raise Refused(f"{path} does not end in {' or '.join(suffixes)}. {is_a}")
    if path.is_dir():
        raise Refused(f"{path} is a folder. Give the {what} file's own name.")
    if not path.parent.is_dir():
        raise Refused(f"The folder {path.parent} does not exist. The {what} is written only into a folder that does.")
    refuse_among_raw_images(path.parent)
    return path


def refuse_among_raw_images(folder: Path) -> None:
    """Refuse to write in *folder*, which is there, when it or one it is in holds a microscope's images."""
    inputs = next((f for f in (folder, *folder.parents) if f.name.lower() == "in" and (f.parent / "out").is_dir()), None)
    if inputs is None and any(Path(name).suffix.lower() in RAW_IMAGES for name in os.listdir(folder)):
        inputs = folder
    if inputs is not None:
        raise Refused(f"{inputs} holds raw images, and nothing is written there. Choose another folder.")


def write_whole(dest: Path, write: Callable[[Path], T], *, over: bool = False) -> T:
    """Let *write* fill a file beside *dest*, then move it into place, so a failure leaves what was there. Without *over*
    a file that has appeared at *dest* meanwhile is not written over."""
    # A name of its own: two workers writing one destination do not share a half-written file.
    try:
        handle, name = tempfile.mkstemp(prefix=".allwell-", suffix=dest.suffix, dir=dest.parent)
    except OSError as exc:
        raise Refused(f"{dest.parent} cannot be written to: {exc.strerror}.") from exc
    os.close(handle)
    part = Path(name)
    try:
        made = write(part)
        # mkstemp makes a file only its owner can read; this one gets what a new file here would have.
        umask = os.umask(0)
        os.umask(umask)
        part.chmod(0o666 & ~umask)
        if not over and dest.exists():
            raise Refused(f"{dest} appeared while it was being written, and it is not written over. Choose another name.")
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)
    return made
