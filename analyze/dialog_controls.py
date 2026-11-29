"""The remote dialogs' controls as specs (``ui.controls``), each on a typed state of its own.

The Analyze pane's remote dialogs (``remote_dialog``, ``remote_storage_dialog``, ``granted_node_log_dialog``,
``scheduler_test_dialog``) each had a foot row of buttons whose labels, enabled state and visibility the dialog set by hand
as its work went on. The foot rows are action specs rendered with ``ui.controls.build.render_actions`` (``render_foot`` for a dialog with a
primary action, the dialog's default, so Enter does it; the viewers have none) and one binder per dialog keeps them on that
dialog's state. The store here
is the one all of them share: ``"<prefix>.<field>"`` paths over a state dataclass, and the named intents the actions raise.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from services.remote_cache_gc import IN_USE_WINDOW_S
from ui.controls import spec as k
from ui.controls.spec import ControlSpec


class DialogStore:
    """A dialog's state as ``"<prefix>.<field>"`` paths, and the named intents its action specs raise."""

    def __init__(self, state, prefix: str, intents: dict[str, Callable[[], object]] | None = None) -> None:
        self.state = state
        self._prefix = prefix + "."
        self._intents = intents or {}

    def _name(self, path: str) -> str:
        if not path.startswith(self._prefix):
            raise KeyError(path)
        return path[len(self._prefix):]

    def read(self, path: str) -> Any | None:
        return getattr(self.state, self._name(path))

    def write(self, path: str, value) -> None:
        setattr(self.state, self._name(path), value)

    def press(self, name: str) -> None:
        self._intents[name]()


_FOOT = k.Placement(k.DIALOG_FOOT)


# ── Test scheduler ───────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class SchedulerTestState:
    """The Test scheduler window: whether its test has ended (its one button then reads *Close*, not *Cancel*)."""

    finished: bool = False


SCHEDULER_CLOSE = ControlSpec(
    id="scheduler_close", kind=k.ACTION, button=k.DEFAULT, place=_FOOT,
    label=lambda store: "Close" if store.read("scheduler.finished") else "Cancel",
    on_press=lambda store: store.press("close"))


# ── Granted node log ─────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class GrantedLogState:
    """The Granted node log window holds nothing the foot row varies with."""


GRANTED_REFRESH = ControlSpec(id="granted_refresh", kind=k.ACTION, label="Refresh", button=k.DEFAULT, place=_FOOT,
                              on_press=lambda store: store.press("refresh"))
GRANTED_COPY = ControlSpec(id="granted_copy", kind=k.ACTION, label="Copy all", button=k.DEFAULT, place=_FOOT,
                           on_press=lambda store: store.press("copy"))
GRANTED_CLOSE = ControlSpec(id="granted_close", kind=k.ACTION, label="Close", button=k.DEFAULT, place=_FOOT,
                            on_press=lambda store: store.press("close"))


# ── Remote storage ───────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class StorageState:
    """The Remote storage window: the two day counts and what decides which buttons can be pressed."""

    #: Days *Expire in* sets on the selected folders.
    expire_days: int = 14
    #: The host-wide rule as typed, and as saved on the host (*Save* is offered while they differ).
    host_days: int = 0
    saved_days: int = 0
    #: A listing or an edit is in flight, a folder is selected, and the server's folders have been read.
    busy: bool = False
    selected: bool = False
    listed: bool = False


WAIT = "Wait for the server to answer."
SELECT_FOLDERS = "Select one or more folders first."
READ_FIRST = "Read the server's folders first."
UNCHANGED = "The days are unchanged."


def _folder_action(store) -> str | None:
    if store.read("storage.busy"):
        return WAIT
    return None if store.read("storage.selected") else SELECT_FOLDERS


def _storage_action(spec_id: str, label: str, button: str, intent: str, tooltip: str = "", *,
                    disabled=_folder_action) -> ControlSpec:
    return ControlSpec(id=spec_id, kind=k.ACTION, label=label, button=button, place=_FOOT, disabled=disabled,
                       on_press=lambda store: store.press(intent), tooltip=tooltip)


def _save_reason(store) -> str | None:
    if store.read("storage.busy"):
        return WAIT
    return None if store.read("storage.host_days") != store.read("storage.saved_days") else UNCHANGED


def _sweep_reason(store) -> str | None:
    if store.read("storage.busy"):
        return WAIT
    return None if store.read("storage.listed") else READ_FIRST


STORAGE_KEEP = _storage_action(
    "storage_keep", "Keep forever", k.DEFAULT, "keep",
    "The expiry rule, the cache clean-up, the earlier-attempt clean-up and a run's own Auto-delete never remove the "
    "selected folders. Delete still can.")
STORAGE_EXPIRE = _storage_action("storage_expire", "Expire in", k.DEFAULT, "expire",
                                 "Remove the selected folders automatically after this many days.")
STORAGE_CLEAR = _storage_action("storage_clear", "Use host rule", k.DEFAULT, "clear",
                                "Drop the selected folders' own setting; the host-wide rule applies again.")
STORAGE_DELETE = _storage_action("storage_delete", "Delete", k.DESTRUCTIVE, "delete")
STORAGE_REFRESH = _storage_action("storage_refresh", "Refresh", k.QUIET, "refresh",
                                  disabled=lambda store: WAIT if store.read("storage.busy") else None)
STORAGE_SAVE = _storage_action(
    "storage_save", "Save", k.DEFAULT, "save",
    "Applied at the start of every run on this host. Folders in use, kept folders, and datasets a run used in the last "
    f"{IN_USE_WINDOW_S // 86400} days are never removed.", disabled=_save_reason)
STORAGE_SWEEP = _storage_action("storage_sweep", "Remove expired now", k.DEFAULT, "sweep", disabled=_sweep_reason)
STORAGE_CLOSE = _storage_action("storage_close", "Close", k.DEFAULT, "close", disabled=lambda _store: None)
STORAGE_HOST_DAYS = ControlSpec(
    id="storage_host_days", kind=k.NUMBER, label="Remove folders left untouched for (days, 0 = never)",
    place=k.card("Automatic clean-up"), bind="storage.host_days", minimum=0,
    label_hidden="the form row's own caption names it")
STORAGE_EXPIRE_DAYS = ControlSpec(
    id="storage_expire_days", kind=k.NUMBER, label="Expire after days", place=k.card("Folders on the server"),
    bind="storage.expire_days", minimum=1, label_hidden="the row's own caption reads “Expire in … days”")


# ── Bootstrap log ────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class BootstrapState:
    """The Bootstrap log window: the bootstrap is running until it ends, and Cancel and Close take turns."""

    running: bool = True
    #: Cancel was pressed: the signal is sent, and the process is on its way out.
    cancelling: bool = False


def _cancel_reason(store) -> str | None:
    if not store.read("bootstrap.running"):
        return "The bootstrap has already ended."
    return "Cancel was sent; waiting for the bootstrap to stop." if store.read("bootstrap.cancelling") else None


BOOTSTRAP_CANCEL = ControlSpec(
    id="bootstrap_cancel", kind=k.ACTION, label="Cancel", button=k.DESTRUCTIVE, place=_FOOT,
    disabled=_cancel_reason, on_press=lambda store: store.press("cancel"))
BOOTSTRAP_CLOSE = ControlSpec(
    id="bootstrap_close", kind=k.ACTION, label="Close", button=k.DEFAULT, place=_FOOT,
    disabled=lambda store: "The bootstrap is still running: Cancel stops it." if store.read("bootstrap.running") else None,
    on_press=lambda store: store.press("close"))
