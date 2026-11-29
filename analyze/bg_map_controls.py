"""The Background map's controls as specs (``ui.controls``): the *Pair blanks…* button on the Analyze form and the
commands of the editor window it opens.

* The button (:data:`PAIR_BLANKS`) is on the form's state (``analyze.flatfield`` / ``analyze.background``) and is
  offered, hidden rather than greyed, exactly while a correction reads a blank well — the condition the Background
  well field itself is shown on.
* The editor window's controls (:data:`MODE`, :data:`UNDO`, :data:`CLEAR`, :data:`CLOSE`) are bound to a
  :class:`ui.dialog_store.DialogState` holding the mode (``bgmap.mode``) and the window's own commands. The plate, the
  blank list and the *Split plate…* menu stay hand-built widgets: a plate editor, a list rebuilt from the map and a menu
  whose entries are worded from the plate are not kinds a spec renders.
"""

from __future__ import annotations

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

#: The editor's two modes: what a gesture on the plate does.
MODE_BLANKS = "blanks"
MODE_BLOCKS = "blocks"

NOTHING_TO_UNDO = "Nothing to undo yet."


def _reads_a_blank(store) -> bool:
    """Whether a correction reads the Background well field: the same condition that shows the field."""
    return "empty_well" in (store.read("analyze.flatfield"), store.read("analyze.background"))


PAIR_BLANKS = ControlSpec(
    id="bg_map_pair", kind=k.ACTION, label="Pair blanks…", button=k.DEFAULT, place=k.card("Image correction"),
    tooltip=(
        "Pair each blank with the wells it corrects, instead of pooling "
        "every Background well into one plate-wide reference. Use this when "
        "the blanks differ because of the treatment — a compound that "
        "fluoresces puts real signal into its own blank, and pooling "
        "spreads it over the whole plate. With a pairing in force every "
        "well the run processes must be named by exactly one blank, or the "
        "run refuses to start."),
    visible=_reads_a_blank, on_press=lambda store: store.press("pair_blanks"))

_WINDOW = k.Placement(k.DIALOG_BODY)
_FOOT = k.Placement(k.DIALOG_FOOT)

MODE = ControlSpec(
    id="bg_map_mode", kind=k.SEGMENTED, label="Plate mode", place=_WINDOW, bind="bgmap.mode",
    label_hidden="the two choices say what a click on the plate does, and the hint under them names the mode",
    options=(
        Option(MODE_BLANKS, "Choose blank wells",
               tip="Click a well to make it a blank, or click a blank to stop it being "
                   "one. The Background well field follows."),
        Option(MODE_BLOCKS, "Assign wells to a blank",
               tip="Pick a blank below, then drag across the wells it corrects.")))

UNDO = ControlSpec(
    id="bg_map_undo", kind=k.ACTION, label="Undo", button=k.DEFAULT, place=_FOOT,
    tooltip="Step back one drag, split or clear (Ctrl+Z).",
    disabled=lambda s: None if s.context["can_undo"]() else NOTHING_TO_UNDO,
    on_press=lambda s: s.context["undo"]())

CLEAR = ControlSpec(
    id="bg_map_clear", kind=k.ACTION, label="Clear pairing", button=k.DEFAULT, place=_FOOT,
    tooltip="Drop the map and pool every blank into one reference.",
    on_press=lambda s: s.context["clear"]())

#: The window's one primary, so Enter closes it. A *Close* is not destructive and the window is non-modal, so it
#: hides rather than accepts: reopening finds the same window.
CLOSE = ControlSpec(
    id="bg_map_close", kind=k.ACTION, label="Close", button=k.PRIMARY, place=_FOOT,
    on_press=lambda s: s.call("hide"))

FOOT = (UNDO, CLEAR, CLOSE)
