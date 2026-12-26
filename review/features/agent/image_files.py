"""``agent.list_files`` and the reading of one image file: what lies in a folder or archive the person allowed.

Nothing here writes, and no dataset or app is needed. The MCP server has held the path to the allowed folders.
"""

from __future__ import annotations

import fnmatch
import io
import os
import zipfile
from pathlib import Path

import numpy as np

from agent.protocol import ListFiles, Refused

MOST_LISTED = 300
READABLE = (".tif", ".tiff", ".png", ".jpg", ".jpeg")
_NEEDS_CONVERTING = (".czi", ".nd2")


def list_files(_ctx, params: ListFiles) -> dict:
    path = Path(params.path)
    if path.is_dir():
        names = sorted(os.scandir(path), key=lambda e: (not e.is_dir(), e.name.lower()))
        rows = [{"name": e.name, "is": "folder" if e.is_dir() else _kind(e.name), "bytes": None if e.is_dir() else _bytes(e)}
                for e in names]
        what = "a folder"
    elif zipfile.is_zipfile(path):
        with _archive(path) as archive:
            rows = [{"name": i.filename, "is": _kind(i.filename), "bytes": i.file_size}
                    for i in archive.infolist() if not i.is_dir()]
        what = "an archive: give edit_image its path as file and a name from here as member"
    elif path.suffix.lower() in READABLE:
        return {"path": str(path), "is": "an image", "image": describe(path, None)}
    else:
        return {"path": str(path), "is": _kind(path.name), "bytes": path.stat().st_size}
    if params.pattern:
        rows = [row for row in rows if fnmatch.fnmatch(row["name"].lower(), params.pattern.lower())]
    return {"path": str(path), "is": what, "files": rows[:MOST_LISTED], "not_listed": max(0, len(rows) - MOST_LISTED)}


def _bytes(entry) -> int | None:
    try:
        return entry.stat().st_size
    except OSError:                       # a link that leads to nothing is listed without a size
        return None


def _kind(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix in READABLE:
        return "image"
    if suffix in _NEEDS_CONVERTING:
        return "microscope file, readable once plan_conversion has made a dataset of it"
    return "archive" if suffix == ".zip" else "file"


def _archive(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise Refused(f"{path} cannot be read as an archive: {exc}.") from exc


def _opened(path: Path, member: str | None):
    """What a decoder reads *path*, or *member* of the archive at *path*, from; and the file's own name."""
    if member is None:
        if path.is_dir() or zipfile.is_zipfile(path):
            raise Refused(f"{path} is a folder or an archive. Give one image; list_files names those in it.")
        return path, path.name
    with _archive(path) as archive:
        try:
            return io.BytesIO(archive.read(member)), Path(member).name
        except KeyError:
            raise Refused(f"{path} holds no {member!r}. list_files names what it holds.") from None


def _checked(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix not in READABLE:
        raise Refused(f"{name} cannot be read here. Images it can read end in {', '.join(READABLE)}"
                      + ("; plan_conversion makes a dataset of a microscope file." if suffix in _NEEDS_CONVERTING else "."))
    return suffix


def describe(path: Path, member: str | None) -> dict:
    values, pages = read_page(path, member, 1)
    return {"size_px": [values.shape[1], values.shape[0]], "pages": pages, "type": str(values.dtype), "page_1": {
        "lowest": float(values.min()), "median": float(np.median(values)), "highest": float(values.max())}}


def read_page(path: Path, member: str | None, page: int) -> tuple[np.ndarray, int]:
    """The values of *page* (from 1) as they are in the file, rows by columns or with colors last, and how many pages it has."""
    source, name = _opened(path, member)
    suffix = _checked(name)
    try:
        if suffix in (".tif", ".tiff"):
            import tifffile

            with tifffile.TiffFile(source) as held:
                pages = len(held.pages)
                _need_page(page, pages, name)
                values = held.pages[page - 1].asarray()
                if held.pages[page - 1].planarconfig == 2 and values.ndim == 3:
                    values = np.moveaxis(values, 0, -1)
        else:
            from PIL import Image

            with Image.open(source) as held:
                pages = 1
                _need_page(page, pages, name)
                values = np.asarray(held.convert("RGB") if held.mode not in ("L", "I", "F", "I;16", "1") else held)
    except Refused:
        raise
    except Exception as exc:                  # each decoder has errors of its own, and none of them is this app's
        raise Refused(f"{name} could not be read: {type(exc).__name__}: {exc}") from exc
    if values.ndim not in (2, 3) or values.ndim == 3 and values.shape[2] not in (3, 4) or not values.size:
        raise Refused(f"{name} holds no plain picture on page {page}: its values are {' x '.join(map(str, values.shape))}.")
    return values[..., :3] if values.ndim == 3 else values, pages


def _need_page(page: int, pages: int, name: str) -> None:
    if not 1 <= page <= pages:
        raise Refused(f"{name} has {pages} page(s), so there is no page {page}.")
