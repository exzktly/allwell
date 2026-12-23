"""A folder that a Datasets tool, or a conversion, began to write and did not finish.

Each of those tools puts a hidden file in the folder first and takes it away last. The archives beside it can each be
whole while the plate is not, and nothing else in the folder says so: a raw plate of which half the wells were copied looks
like a small plate. So an agent's requests that would take such a folder for a dataset ask here first.
"""

from __future__ import annotations

from pathlib import Path

from agent.protocol import Refused
from domain.unfinished_dataset import ANY, COPIES, IN_PLACE
from util.zip_append import pending_refusal

_COPIES = {**COPIES, IN_PLACE: "Subset / Split, changing this dataset in place"}


def refuse_unfinished_copy(folder: Path) -> None:
    """Before *folder* is opened or analysed. A stopped conversion is not refused: its own plan says how to go on."""
    for name, tool in _COPIES.items():
        if (folder / name).is_file():
            way_on = ("The person can finish that on All-Well's Subset / Split page. Or call plan_subset with in_place and nothing "
                      "chosen: it plans the rest of the same edit, and nothing else." if name == IN_PLACE else
                      "Its plan, made again with the same datasets and destination, clears it and starts over.")
            raise Refused(f"{folder} is not a whole dataset: {tool} was writing it and did not finish. {way_on}")


def unfinished_addition(in_dir: Path) -> str:
    """Why *in_dir* must not be read as it stands, because an addition in place stopped half way there; or ``""``."""
    why = pending_refusal(in_dir)
    return why and f"{why} plan_undo_addition works out undoing it from here."


def refuse_unfinished_source(folder: Path) -> None:
    """Before *folder* is copied into another dataset."""
    refuse_unfinished_copy(folder)
    for path in folder.glob(ANY):
        raise Refused(f"{folder} is not a whole dataset: what was writing it did not finish ({path.name}). Finish that "
                      "first, or wells and images would be missing from the copy without a word.")
