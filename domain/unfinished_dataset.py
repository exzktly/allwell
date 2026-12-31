"""A dataset that a Datasets tool began to write, or to change in place, and did not finish.

Each of those tools puts a hidden file in the dataset's folder before the first well and takes it away after the last. The
archives that are there are whole, so nothing else on disk says that wells are missing: a raw plate of which half the wells
were copied looks like a small plate. Every place that takes a folder for a dataset asks here, so they all say the same.
"""

from __future__ import annotations

from pathlib import Path

#: The file Subset leaves in a dataset whose archives it is cutting (``subset_compute.IN_PLACE_MARKER``).
IN_PLACE = ".aw_subset_in_place"
#: What every other tool's file is called (each tool's ``IN_PROGRESS_MARKER``).
ANY = ".aw_*_in_progress"
#: What Sample Data keeps in the folder it is preparing a sample in.
SAMPLE = ".aw_sample_in_progress"
#: The tools that make a dataset out of others, by the file each leaves, under the names of their pages (``datasets.tab``).
COPIES = {".aw_concat_in_progress": "Concatenate Datasets", ".aw_subset_in_progress": "Subset / Split",
          ".aw_merge_in_progress": "Merge Plates"}
_CONVERTERS = {".aw_czi_in_progress": "Convert CZI", ".aw_nd2_in_progress": "Convert ND2",
               ".aw_ome_in_progress": "Convert OME-TIFF", ".aw_import_loose_in_progress": "Zip Loose Folder"}
_WRITERS = {**COPIES, **_CONVERTERS, SAMPLE: "Sample Data"}


def marker_of(root: Path | str) -> Path | None:
    """The file of the tool that has not finished with the dataset *root*, or ``None`` for a dataset that is whole."""
    root = Path(root)
    in_place = root / IN_PLACE
    return in_place if in_place.is_file() else next(iter(sorted(root.glob(ANY))), None)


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
