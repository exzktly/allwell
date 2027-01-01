"""An interrupted Zip Loose Folder run, and whether a later one may finish it.

The marker is the one every converter leaves (``datasets/core/convert_marker.py``): written before the first archive and
dropped after the last, so a folder that still has it is not a whole plate. What differs is what it records. The other
converters read one file, whose size and time say whether it is still the same. A folder's own size and time do not
change when an image in it is replaced, so here every image that goes into the archives is recorded, by its place in the
folder, size and modification time, as one digest.

The page asks before a run is started, on the UI thread, where one ``stat`` per image is too much on a network share
(``tests/test_import_loose_scan_cost.py``). It compares everything but the digest (:func:`state_by_name`). The run
compares all of it (:func:`state`).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from datasets.core import convert_marker as marker
from datasets.core.convert_marker import ResumeState
from domain.unfinished_dataset import LOOSE as IN_PROGRESS_MARKER, ZIPPING, in_place_root, stopped_in_place

#: Why a copy is not made of a folder that was being zipped where it stands.
STOPPED_COPY = ("Zip Loose Folder was stopped while zipping this folder where it stands, so a copy would hold only the images "
                "that are not yet in a well folder. Tick Group in place and run it again to finish.")


def _settings(source: Path | str, schema: str, sep: str) -> dict:
    return {"source": str(Path(source).resolve()), "filename_schema": schema, "filename_sep": sep}


def signature(source: Path | str, schema: str, sep: str, by_well: dict[str, list[Path]]) -> dict:
    """Everything that decides what the archives hold: the folder, how its names are read, and each image."""
    listed = []
    for path in sorted(p for files in by_well.values() for p in files):
        stat = path.stat()
        listed.append([path.relative_to(source).as_posix(), stat.st_size, stat.st_mtime_ns])
    return {**_settings(source, schema, sep), "images": hashlib.sha256(json.dumps(listed).encode()).hexdigest()}


def state(dest: Path | str, whole: dict) -> ResumeState:
    """Whether the run whose :func:`signature` is *whole* may go on from what *dest* holds."""
    return marker.resume_state(dest, IN_PROGRESS_MARKER, whole)


def state_by_name(dest: Path | str, source: Path | str, schema: str, sep: str) -> ResumeState:
    """:func:`state` without looking at the images. The run itself still refuses if one of them has changed."""
    found = marker.read_run_marker(dest, IN_PROGRESS_MARKER) or {}
    return state(dest, {**_settings(source, schema, sep), "images": found.get("images")})


def refusal(dest: Path | str, whole: dict) -> str:
    """Why a run of *whole* may not go on in *dest*, which holds another interrupted run, or ``""``."""
    found = state(dest, whole)
    if not found.mismatched:
        return ""
    recorded = marker.read_run_marker(dest, IN_PROGRESS_MARKER) or {}
    if {**recorded, "images": None} == {**whole, "images": None}:
        return ("The images in the source folder have changed since the conversion that was interrupted here, so the wells "
                "already converted may not match them. Empty this folder, or choose another.")
    return found.hint()


def interrupted(dest: Path | str) -> bool:
    return marker.read_run_marker(dest, IN_PROGRESS_MARKER) is not None


def begin(dest: Path | str, whole: dict) -> None:
    marker.write_run_marker(dest, IN_PROGRESS_MARKER, whole)


def begin_in_place(folder: Path | str) -> bool:
    """Mark the dataset *folder* belongs to as having it zipped where it stands. Returns whether this call wrote the mark:
    one that is there already, of an earlier run of this or of a conversion into the dataset, is left as it is."""
    root, part = in_place_root(folder)
    if (root / IN_PROGRESS_MARKER).exists():
        return False
    marker.write_run_marker(root, IN_PROGRESS_MARKER, {ZIPPING: part})
    return True


def finish_in_place(folder: Path | str) -> None:
    """Take away the mark :func:`begin_in_place` wrote for *folder*."""
    if stopped_in_place(folder):
        marker.clear_run_marker(in_place_root(folder)[0], IN_PROGRESS_MARKER, "import-loose")


def finish(dest: Path | str) -> None:
    marker.clear_run_marker(dest, IN_PROGRESS_MARKER, "import-loose")
