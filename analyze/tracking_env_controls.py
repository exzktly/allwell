"""The *Local tracking* dialog's controls as specs, on its own typed state.

The dialog (``analyze.tracking_env_dialog``) keeps them on :class:`LocalTrackingState` with one binder over an
``analyze.dialog_controls.DialogStore`` whose prefix is ``loctrack``. Ships with the Tracking feature
(``profiles/full.toml``).
"""

from __future__ import annotations

from dataclasses import dataclass

from services.tracking_env import LocalTracking, Problem
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

@dataclass
class LocalTrackingState:
    """What the dialog's controls vary with."""

    #: The committed text of the path field, normalised.
    path: str = ""
    #: The field's text has been still for a moment, differs from *path* and names no file: Enter would check it.
    unchecked: bool = False
    #: A check of the path is running; *result* is what the last one said.
    checking: bool = False
    result: LocalTracking | None = None
    #: *Copy commands* was pressed within the last two seconds.
    copied: bool = False
    #: The stage of a download and test that is going (``download``, ``test`` or ``check``), else empty; and how its
    #: last one failed, until another path is committed.
    stage: str = ""
    failure: Problem | None = None
    #: A run is going on this computer.
    local_run: bool = False


#: What a download and test is doing, as the status line says it (the line adds the time to the first two) and as the
#: controls it locks give it for their reason.
STAGES = {"download": "Downloading the models…", "test": "Testing…", "check": "Checking this Python…"}

RUN_GOING = "A run is going on this computer"
NO_PATH = "Choose the Python in step 2 first"
BEING_CHECKED = "This Python is being checked"
INSTALL_FIRST = "Run the commands in step 1 first"
ANOTHER_PYTHON = "Choose another Python in step 2"

#: Problems that leave *Download and test* worth pressing.
CAN_TEST = frozenset({"weights_missing", "package_version"})
_NEEDS_INSTALL = frozenset({"package_missing", "import_failed", "wrong_version"})


def test_reason(store) -> str | None:
    """Why *Download and test* cannot be pressed now, or ``None``: the first that holds."""
    if store.read("loctrack.local_run"):
        return RUN_GOING
    if not store.read("loctrack.path"):
        return NO_PATH
    if store.read("loctrack.checking"):
        return BEING_CHECKED
    result = store.read("loctrack.result")
    problem = None if result is None else result.problem
    if problem is None or problem.code in CAN_TEST:
        return None
    return INSTALL_FIRST if problem.code in _NEEDS_INSTALL else ANOTHER_PYTHON


def _locked(store) -> str | None:
    """What keeps the path and the buttons that start something locked: a download and test that is going."""
    return STAGES.get(store.read("loctrack.stage"))


def _test_off(store) -> str | None:
    return _locked(store) or test_reason(store)


_BODY = k.Placement(k.DIALOG_BODY)
_FOOT = k.Placement(k.DIALOG_FOOT)

COPY = ControlSpec(
    id="loctrack_copy", kind=k.ACTION, button=k.DEFAULT, place=_BODY,
    label=lambda store: "Copied" if store.read("loctrack.copied") else "Copy commands",
    on_press=lambda store: store.press("copy"))
PATH = ControlSpec(
    id="loctrack_path", kind=k.TEXT, label="Python", place=_BODY, bind="loctrack.path", commit="finish",
    label_hidden="the dialog draws it beside the field", disabled=_locked)
BROWSE = ControlSpec(
    id="loctrack_browse", kind=k.ACTION, label="Browse…", button=k.DEFAULT, place=_BODY,
    on_press=lambda store: store.press("browse"), disabled=_locked)
TEST = ControlSpec(
    id="loctrack_test", kind=k.ACTION, button=k.PRIMARY, place=_FOOT, disabled=_test_off,
    label=lambda store: "Testing…" if store.read("loctrack.stage") else "Download and test",
    on_press=lambda store: store.press("test"))
CLOSE = ControlSpec(
    id="loctrack_close", kind=k.ACTION, button=k.DEFAULT, place=_FOOT,
    label=lambda store: "Cancel" if store.read("loctrack.stage") else "Close",
    on_press=lambda store: store.press("close"))
