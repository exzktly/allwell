"""What an agent is told about an All-Well window that has the same dataset open, and what it then may not do.

``core/open_datasets.py`` knows which window has what. Reading beside a window is safe. Saving is not, since the window
later writes its own copy over it, so a save is refused. A run or a conversion is only warned about: the app lets a person
start one into the dataset they have open.
"""

from __future__ import annotations

from pathlib import Path

from agent.protocol import Refused
from core.open_datasets import windows_with

OPEN = ("An All-Well window on this computer has this dataset open. Reading it here is safe. A change made in the window is "
        "seen here only after open_dataset is called again. save_groups, save_cell_rules, save_ratios, save_spot_counts, save_triage, save_cell_list, "
        "save_plot, remove_saved_plot, save_nanowell_settings and set_nanowell_anchor are refused until the person closes that window or opens another dataset in it.")
NOT_OPEN = ("No All-Well window on this computer has this dataset open. A window on another computer, or of another user of "
            "this one, cannot be seen.")
REFUSED = ("An All-Well window on this computer has this dataset open and would later save its own copy over this, so nothing "
           "was changed. Ask the person to close that window, or to open another dataset in it, and then try again.")
SAVED = ("No All-Well window on this computer had this dataset open. If one on another computer or of another user has, which "
         "cannot be seen, it shows this only once the dataset is opened again there, and it may save its own copy over this.")
WRITES = ("An All-Well window on this computer has this dataset open. It does not follow what is written: until the dataset "
          "is opened again there, it can show old results, or old and new ones together.")


def seen(folder: Path) -> dict:
    found = windows_with(folder) > 0
    return {"open": found, "note": OPEN if found else NOT_OPEN}


def refuse_if_open(folder: Path) -> None:
    """Called right before a save writes: a window records a dataset before it reads it, so one that is not seen here reads
    what is about to be saved."""
    if windows_with(folder):
        raise Refused(REFUSED)


def warnings(*folders: Path) -> list[str]:
    """For a plan that writes in *folders*. Not part of what a plan's id stands for: closing the window changes no plan."""
    return [WRITES] if windows_with(*folders) else []
