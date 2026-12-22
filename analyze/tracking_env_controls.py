"""The *Local tracking* dialog's controls as specs, on its own typed state.

The dialog (``analyze.tracking_env_dialog``) keeps them on :class:`LocalTrackingState` with one binder over an
``analyze.dialog_controls.DialogStore`` whose prefix is ``loctrack``. Ships with the Tracking feature
(``profiles/full.toml``).
"""

from __future__ import annotations

from dataclasses import dataclass

from services.tracking_env import LocalTracking
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

@dataclass
class LocalTrackingState:
    """What the dialog's controls vary with."""

    #: The committed text of the path field, normalised.
    path: str = ""
    #: A check of the path is running; *result* is what the last one said.
    checking: bool = False
    result: LocalTracking | None = None
    #: *Copy commands* was pressed within the last two seconds.
    copied: bool = False


_BODY = k.Placement(k.DIALOG_BODY)
_FOOT = k.Placement(k.DIALOG_FOOT)

COPY = ControlSpec(
    id="loctrack_copy", kind=k.ACTION, button=k.DEFAULT, place=_BODY,
    label=lambda store: "Copied" if store.read("loctrack.copied") else "Copy commands",
    on_press=lambda store: store.press("copy"))
PATH = ControlSpec(
    id="loctrack_path", kind=k.TEXT, label="Python", place=_BODY, bind="loctrack.path", commit="finish",
    label_hidden="the dialog draws it beside the field")
BROWSE = ControlSpec(
    id="loctrack_browse", kind=k.ACTION, label="Browse…", button=k.DEFAULT, place=_BODY,
    on_press=lambda store: store.press("browse"))
TEST = ControlSpec(
    id="loctrack_test", kind=k.ACTION, label="Download and test", button=k.PRIMARY, place=_FOOT,
    on_press=lambda store: store.press("test"))
CLOSE = ControlSpec(
    id="loctrack_close", kind=k.ACTION, label="Close", button=k.DEFAULT, place=_FOOT,
    on_press=lambda store: store.press("close"))
