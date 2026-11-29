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
