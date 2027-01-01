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
import os
import socket
from collections.abc import Callable
from pathlib import Path

from datasets.core import convert_marker as marker
from datasets.core.convert_marker import ResumeState
from domain.unfinished_dataset import LOOSE as IN_PROGRESS_MARKER, ZIPPING, in_place_root, in_place_run, stopped_in_place
from util.aw_safe import swallow
from util.process_identity import pid_alive, process_started, still_running
from util.schema import parse_schema
from util.well_token import canonical_well_label
from util.zip_write import TMP_PREFIX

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


#: What the mark holds beside the settings: the planes packed by themselves, and the process that is zipping.
_ALONE, _BY = "alone", "by"


def _in_place(folder: Path | str, schema: str, sep: str) -> dict:
    return {"folder": in_place_root(folder)[1], "filename_schema": ":".join(parse_schema(schema)), "filename_sep": sep}


def other_settings(folder: Path | str, schema: str, sep: str) -> str:
    """Why an in-place run of *folder* under *schema* and *sep* may not finish the one that was stopped there, or ``""``.

    Refused and not run with the recorded settings in their place: the wells already zipped were read one way, and a plate
    of which some archives hold stacks and others single planes is read wrongly without a word. The person sees which settings
    those were, and nothing else than what the page shows is ever run."""
    found = in_place_run(folder)
    if not found or found.items() >= _in_place(folder, schema, sep).items():
        return ""
    return (f"Zip Loose Folder was stopped while zipping this folder with the filename schema {found.get('filename_schema')} "
            f"and the separator “{found.get('filename_sep')}”. Set both as they were to finish it, so that every well is "
            "read the same way.")


def _this_process() -> dict:
    return {"host": socket.gethostname(), "pid": os.getpid(), "started": process_started(os.getpid())}


def packed_alone(folder: Path | str) -> set[str]:
    """The names of the planes that the run of *folder* recorded as the only one of their image (:func:`pack_alone`)."""
    names = (in_place_run(folder) or {}).get(_ALONE)
    return {name for name in names if isinstance(name, str)} if isinstance(names, list) else set()


def pack_alone(folder: Path | str, planes: list[Path], alone: set[str]) -> None:
    """Record, before they are packed, that *planes* are each the only one of their image. Such an image goes into its archive
    byte for byte under a name without the plane's number, so nothing in the archive says which plane it is. *alone* is the run's own copy of the names, kept up with the mark."""
    alone.update(path.name for path in planes)
    if not planes or not in_place_run(folder):
        return
    root, _part = in_place_root(folder)
    found = marker.read_run_marker(root, IN_PROGRESS_MARKER) or {}
    found[ZIPPING][_ALONE] = sorted(packed_alone(folder) | {path.name for path in planes})
    marker.write_run_marker(root, IN_PROGRESS_MARKER, found)


def clear_staging(folder: Path | str) -> None:
    """Delete the archives that the stopped run of *folder* had begun and not published, when it ran on this computer and its
    process is gone. They are known by their name and the process's number in it; any other file stays."""
    by = (in_place_run(folder) or {}).get(_BY)
    if not isinstance(by, dict) or by.get("host") != socket.gethostname() or not isinstance(pid := by.get("pid"), int):
        return
    started = by.get("started")
    if still_running(pid, started) if started else pid_alive(pid):
        return
    for place in (Path(folder), Path(folder) / "in"):
        for path in place.glob(f"{TMP_PREFIX}*.zip.pid{pid}"):
            if canonical_well_label(path.name[len(TMP_PREFIX):].split(".zip")[0]):
                with swallow(f"delete {path.name}"):
                    path.unlink()


def begin_in_place(folder: Path | str, schema: str, sep: str) -> Callable[[], None]:
    """Mark the dataset *folder* belongs to as having it zipped where it stands, with the settings and this process. What a conversion into the
    dataset recorded in the same file is kept beside it. Returns what puts the file back as it was."""
    root, _part = in_place_root(folder)
    path = root / IN_PROGRESS_MARKER
    before = path.read_bytes() if path.exists() else None
    found = marker.read_run_marker(root, IN_PROGRESS_MARKER) or {}
    if ZIPPING not in found or stopped_in_place(folder):
        marker.write_run_marker(root, IN_PROGRESS_MARKER, {
            **found, ZIPPING: {**_in_place(folder, schema, sep), _ALONE: sorted(packed_alone(folder)), _BY: _this_process()}})

    def undo() -> None:
        if before is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(before)

    return undo


def finish_in_place(folder: Path | str) -> None:
    """Take away what :func:`begin_in_place` recorded for *folder*, and the file with it when it holds nothing else."""
    if not stopped_in_place(folder):
        return
    root, _part = in_place_root(folder)
    rest = {k: v for k, v in (marker.read_run_marker(root, IN_PROGRESS_MARKER) or {}).items() if k != ZIPPING}
    if rest:
        marker.write_run_marker(root, IN_PROGRESS_MARKER, rest)
    else:
        marker.clear_run_marker(root, IN_PROGRESS_MARKER, "import-loose")


def finish(dest: Path | str) -> None:
    marker.clear_run_marker(dest, IN_PROGRESS_MARKER, "import-loose")
