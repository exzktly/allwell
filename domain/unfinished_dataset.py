"""A dataset that a Datasets tool began to write, or to change in place, and did not finish.

Each of those tools puts a hidden file in the dataset's folder before the first well and takes it away after the last. The
archives that are there are whole, so nothing else on disk says that wells are missing: a raw plate of which half the wells
were copied looks like a small plate. Every place that takes a folder for a dataset asks here, so they all say the same.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from util.well_token import canonical_well_label

#: The file Subset leaves in a dataset whose archives it is cutting (``subset_compute.IN_PLACE_MARKER``).
IN_PLACE = ".aw_subset_in_place"
#: What every other tool's file is called (each tool's ``IN_PROGRESS_MARKER``).
ANY = ".aw_*_in_progress"
#: What Sample Data keeps in the folder it is preparing a sample in.
SAMPLE = ".aw_sample_in_progress"
#: Zip Loose Folder's mark, and the key under which it records the folder it is zipping where it stands, with the schema and
#: the separator: ``{"folder": "in" or "", "filename_schema": …, "filename_sep": …}``, and what
#: ``datasets.import_loose.resume`` adds.
LOOSE = ".aw_import_loose_in_progress"
ZIPPING = "zipping"
#: The tools that make a dataset out of others, by the file each leaves, under the names of their pages (``datasets.tab``).
COPIES = {".aw_concat_in_progress": "Concatenate Datasets", ".aw_subset_in_progress": "Subset / Split",
          ".aw_merge_in_progress": "Merge Plates"}
_CONVERTERS = {".aw_czi_in_progress": "Convert CZI", ".aw_nd2_in_progress": "Convert ND2",
               ".aw_ome_in_progress": "Convert OME-TIFF", LOOSE: "Zip Loose Folder"}
_WRITERS = {**COPIES, **_CONVERTERS}


def marker_of(root: Path | str) -> Path | None:
    """The file of the tool that has not finished with the dataset *root*, or ``None`` for a dataset that is whole."""
    root = Path(root)
    in_place = root / IN_PLACE
    return in_place if in_place.is_file() else next(iter(sorted(root.glob(ANY))), None)


def in_place_root(folder: Path | str) -> tuple[Path, str]:
    """The dataset that zipping *folder* where it stands changes, and what the mark records *folder* as: the dataset
    above a folder named ``in``, else *folder* itself."""
    folder = Path(folder)
    return (folder.parent, "in") if folder.name.lower() == "in" else (folder, "")


def well_folders(folder: Path | str) -> list[Path]:
    """The ``<well>/`` folders directly in *folder* that hold TIFs."""
    found: list[Path] = []
    try:
        # The name is tested before the entry is asked whether it is a directory: a folder of loose images has none of these
        # and one entry per file, and on a file system that reports no entry types the question is a ``stat``.
        with os.scandir(folder) as it:
            candidates = sorted((e for e in it if canonical_well_label(e.name)), key=lambda e: e.name)
    except OSError:
        return []
    for entry in candidates:
        try:
            if not entry.is_dir():
                continue
            with os.scandir(entry.path) as inner:
                if any(f.name.lower().endswith((".tif", ".tiff")) and f.is_file() for f in inner):
                    found.append(Path(entry.path))
        except OSError:
            continue
    return found


def in_place_run(folder: Path | str) -> dict | None:
    """What Zip Loose Folder recorded of zipping exactly *folder* where it stands and not finishing, or ``None`` when it was
    not. ``{}`` when the mark is there and does not say: then the images in well folders say it, which a conversion into
    the dataset never leaves."""
    root, part = in_place_root(folder)
    try:
        found = json.loads((root / LOOSE).read_text(encoding="utf-8"))
    except OSError:
        return None
    except ValueError:
        found = None
    if not isinstance(found, dict) or not found:
        return {} if well_folders(folder) else None
    zipping = found.get(ZIPPING)
    if isinstance(zipping, dict):
        return zipping if zipping.get("folder") == part else None
    return {} if zipping == part else None


def stopped_in_place(folder: Path | str) -> bool:
    """Whether Zip Loose Folder was zipping exactly *folder* where it stands and has not finished, which leaves images in
    its well folders that running it again there takes up."""
    return in_place_run(folder) is not None


def unfinished_note(root: Path | str, *, but_not: str = "") -> str:
    """What to say of the dataset *root* when a tool has not finished with it, or ``""``. *but_not* is a file to pass over:
    Subset takes a dataset it was cutting, because that is where the person finishes the cut."""
    marker = marker_of(root)
    if marker is None or marker.name == but_not:
        return ""
    if marker.name == IN_PLACE:
        return ("Subset / Split was changing this dataset in place and has not finished, so some wells are cut and others are not. "
                "Choose it as the source there and run the same edit again to finish it.")
    if marker.name == SAMPLE:
        return ("Sample Data in Datasets was preparing this sample and has not finished, so some wells may be missing. "
                "Prepare the sample again there.")
    return (f"{_WRITERS.get(marker.name, 'A tool')} in Datasets was writing this dataset and has not finished, so some wells may "
            "be missing. Start it again there with the same settings to finish it.")


def refusal_as_source(root: Path | str, *, but_not: str = "") -> str:
    """:func:`unfinished_note` for a tool that would copy *root*, with the way on when the source files are gone; or ``""``."""
    note = unfinished_note(root, but_not=but_not)
    if not note:
        return ""
    marker = marker_of(root)
    return (f"It is not a whole dataset. {note} If you know that every well is there, delete the hidden file "
            f"{marker.name if marker else ''} in it.")
