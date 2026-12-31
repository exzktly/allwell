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

IN_PROGRESS_MARKER = ".aw_import_loose_in_progress"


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


def begin_in_place(root: Path | str) -> None:
    """Mark the dataset *root* as being zipped where it stands. The marker of a conversion into it is left as it is."""
    if not marker.read_run_marker(root, IN_PROGRESS_MARKER):
        marker.write_run_marker(root, IN_PROGRESS_MARKER, {})


def finish_in_place(root: Path | str) -> None:
    """Take away what :func:`begin_in_place` wrote."""
    if marker.read_run_marker(root, IN_PROGRESS_MARKER) == {}:
        marker.clear_run_marker(root, IN_PROGRESS_MARKER, "import-loose")


def finish(dest: Path | str) -> None:
    marker.clear_run_marker(dest, IN_PROGRESS_MARKER, "import-loose")
