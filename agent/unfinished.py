"""A folder that a Datasets tool, or a conversion, began to write and did not finish.

Each of those tools puts a hidden file in the folder first and takes it away last. The archives beside it can each be
whole while the plate is not, and nothing else in the folder says so: a raw plate of which half the wells were copied looks
like a small plate. So an agent's requests that would take such a folder for a dataset ask here first.
"""

from __future__ import annotations

from pathlib import Path

from agent.protocol import Refused

_IN_PLACE = ".aw_subset_in_place"
#: The tools that make a dataset out of others, by the file each leaves (``IN_PROGRESS_MARKER``, ``IN_PLACE_MARKER``).
COPIES = {".aw_concat_in_progress": "Concatenate", ".aw_subset_in_progress": "Subset / Split",
          ".aw_merge_in_progress": "Merge plates", _IN_PLACE: "Subset / Split, changing this dataset in place"}
#: ... and what every tool's file is called, the converters' too.
ANY = ".aw_*_in_progress"


def refuse_unfinished_copy(folder: Path) -> None:
    """Before *folder* is opened or analysed. A stopped conversion is not refused: its own plan says how to go on."""
    for name, tool in COPIES.items():
        if (folder / name).is_file():
            way_on = ("The person finishes that on All-Well's Subset / Split page." if name == _IN_PLACE else
                      "Its plan, made again with the same datasets and destination, clears it and starts over.")
            raise Refused(f"{folder} is not a whole dataset: {tool} was writing it and did not finish. {way_on}")


def refuse_unfinished_source(folder: Path) -> None:
    """Before *folder* is copied into another dataset."""
    refuse_unfinished_copy(folder)
    for path in folder.glob(ANY):
        raise Refused(f"{folder} is not a whole dataset: what was writing it did not finish ({path.name}). Finish that "
                      "first, or wells and images would be missing from the copy without a word.")
