"""The Subset editor's *Match*, *Saved*, *Name* and *Save / Rename / Delete* as control specs over the editor's draft.

The editor draws them as inspector rows: *Match* (*All conditions* / *Any condition*), *Saved* with a ⋯ menu holding
*Save*, *Rename* and *Delete*, and *Name*, each captioned on the left by its spec's label.

The editor keeps what a person has written and not applied: the conditions in its rows, and, beside them, the draft this
module types — :class:`SubsetDraft`: whether a nanowell must meet *all* or *any* of the conditions, the name typed in the
box, and the saved name the box was last filled from (so a name being typed is never pulled from under the cursor). The page
keeps that draft across leaving the editor, which is why the Conditions page stays one the page holds rather than one built
for each opening.

:class:`SubsetStore` reads and writes the draft, and asks the editor for what only it knows (whether its rows wait for
Apply, the subset in use and the name it is saved under). Every enable rule and every tooltip is what the hand-written
``_enable_names`` set: Save needs conditions, a typed name and nothing waiting for Apply (and says "Apply the changes
first" while something is), Rename needs a saved subset in use and a new typed name, Delete a saved subset in use, and the
Saved list is greyed while nothing is saved. Each greyed control says why in a sentence of its own (NO_SUBSET_SAVED, CANNOT_SAVE, CANNOT_RENAME, CANNOT_DELETE).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

_NAME_TIP = ("A name for the subset as written, kept with this dataset: it is listed in the Subset box from then on, "
             "one click to use again. Saving under a name already kept replaces that subset.")
_SAVE_TIP = "Keep the subset as written under the name typed beside it, in this dataset."
_RENAME_TIP = "Give the saved subset in use the name typed beside it."
_DELETE_TIP = "Forget the saved subset in use. The figure keeps using it until you choose another."
_SAVED_TIP = ("Switch to another subset saved in this dataset: its conditions become the subset in use and every view "
              "redraws with them. Edits not applied are discarded, as Reset does.")
#: The saved-subsets dropdown's entry while the subset in use is saved under no name.
UNSAVED_LABEL = "(not saved)"
_MATCH_TIP = ("All conditions: a nanowell is used only when it meets every condition.\n"
              "Any condition: a nanowell is used when it meets at least one.")
#: Why Save waits: what it keeps is the subset in use, which the changes written but not applied are not yet.
APPLY_FIRST = "Apply the changes first: Save keeps the subset in use."
NO_SUBSET_SAVED = "No subset is saved yet"
CANNOT_SAVE = "Add a condition and type a name to save the subset"
CANNOT_RENAME = "Choose a saved subset and type a new name for it"
CANNOT_DELETE = "Choose a saved subset to delete it"
NAME_PLACEHOLDER = "Name this subset to save it"


@dataclass
class SubsetDraft:
    """What the editor holds beside its rows."""

    #: Whether a nanowell must meet ``"all"`` or ``"any"`` of the conditions, as written.
    match: str = "all"
    #: The name typed in the box.
    name: str = ""
    #: The saved name the subset in use had when the box was last filled; ``None`` refills it regardless.
    named: str | None = None


class SubsetStore:
    """The editor's draft as paths: ``subset.match``, ``subset.name`` and ``subset.saved`` (the name the subset in use is
    saved under, ``""`` for none), and the three name commands."""

    def __init__(self, editor) -> None:
        self.editor = editor

    @property
    def draft(self) -> SubsetDraft:
        return self.editor.draft

    @property
    def st(self):
        return self.editor._state()

    # ── what the rules ask ────────────────────────────────────────────────
    def typed(self) -> str:
        return " ".join(self.draft.name.split())

    def active(self) -> bool:
        return self.st is not None and self.st.subset.is_active()

    def saved_names(self) -> list[str]:
        return list(self.st.saved_subsets) if self.st is not None else []

    # ── read and write by path ────────────────────────────────────────────
    def read(self, path: str) -> Any | None:
        if path == "subset.match":
            return self.draft.match
        if path == "subset.name":
            return self.draft.name
        if path == "subset.saved":
            return self.editor.current_name()
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        if path == "subset.match":
            self.draft.match = value or "all"
            self.editor.changed()
        elif path == "subset.name":
            self.draft.name = value or ""
        elif path == "subset.saved":
            self.editor.choose_saved(value)
        else:
            raise KeyError(path)

    def press(self, name: str) -> None:
        {"save": self.editor.save_named, "rename": self.editor.rename_named,
         "delete": self.editor.delete_named}[name]()


# ── the options and the reasons ──────────────────────────────────────────────

def _saved_options(store: SubsetStore) -> list[Option]:
    return [Option("", UNSAVED_LABEL), *(Option(name, name) for name in store.saved_names())]


def _saved_disabled(store: SubsetStore) -> str | None:
    return None if store.saved_names() else NO_SUBSET_SAVED


def _save_disabled(store: SubsetStore) -> str | None:
    if store.editor.pending():
        return APPLY_FIRST
    return None if store.active() and store.typed() else CANNOT_SAVE


def _rename_disabled(store: SubsetStore) -> str | None:
    name = store.editor.current_name()
    return None if name and store.typed() and store.typed() != name else CANNOT_RENAME


def _delete_disabled(store: SubsetStore) -> str | None:
    return None if store.editor.current_name() else CANNOT_DELETE


_NAMES = k.data("Conditions")
#: Whether a nanowell must meet every condition or one of them: the row *Match*, its entries named in full.
MATCH_OPTIONS = (Option("all", "All conditions"), Option("any", "Any condition"))
MATCH = ControlSpec(id="subset_match", kind=k.CHOICE, label="Match", place=_NAMES, bind="subset.match",
                    options=MATCH_OPTIONS, tooltip=_MATCH_TIP)
SAVED = ControlSpec(id="subset_saved", kind=k.CHOICE, label="Saved", place=_NAMES, bind="subset.saved",
                    options=_saved_options, disabled=_saved_disabled, tooltip=_SAVED_TIP)
NAME = ControlSpec(id="subset_name", kind=k.TEXT, label="Name", place=_NAMES, bind="subset.name", commit="set",
                   placeholder=NAME_PLACEHOLDER, tooltip=_NAME_TIP)
SAVE = ControlSpec(id="subset_save", kind=k.ACTION, label="Save", button=k.DEFAULT, place=_NAMES, tooltip=_SAVE_TIP,
                   disabled=_save_disabled, on_press=lambda store: store.press("save"))
RENAME = ControlSpec(id="subset_rename", kind=k.ACTION, label="Rename", button=k.DEFAULT, place=_NAMES,
                     tooltip=_RENAME_TIP, disabled=_rename_disabled, on_press=lambda store: store.press("rename"))
DELETE = ControlSpec(id="subset_delete", kind=k.ACTION, label="Delete", button=k.DEFAULT, place=_NAMES,
                     tooltip=_DELETE_TIP, disabled=_delete_disabled, on_press=lambda store: store.press("delete"))
SPECS: tuple[ControlSpec, ...] = (MATCH, SAVED, NAME, SAVE, RENAME, DELETE)
