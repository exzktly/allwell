"""The Analyze form's controls that are specs (``ui.controls``), on :class:`~analyze.form_state.AnalyzeFormState`.

One binder (``tab._form_binder``) keeps them on the state; :class:`FormStore` is the store. *Data* is the first card:
*Browse…* beside the input folder; *Channels*: *Add channel*. The folder itself is a read-only display the form fills from a pick, a preset, a
sidecar or a queued job, and shows in full (a ``PathField`` shows the folder's name and a hint, which is a different
control); the state follows it. Each spec says what it is and when it is offered.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec


class AnalyzeFormStore:
    """The form's state as ``"analyze.<field>"`` paths, and the named intents its action specs raise."""

    def __init__(self, state, *, intents: dict[str, Callable[[], object]] | None = None) -> None:
        self.state = state
        self._intents = intents or {}

    @staticmethod
    def _name(path: str) -> str:
        prefix, _dot, name = path.partition(".")
        if prefix != "analyze" or not name:
            raise KeyError(path)
        return name

    def read(self, path: str) -> Any | None:
        return getattr(self.state, self._name(path))

    def write(self, path: str, value) -> None:
        setattr(self.state, self._name(path), value)

    def press(self, name: str) -> None:
        self._intents[name]()


INPUT_BROWSE = ControlSpec(
    id="analyze_input_browse", kind=k.ACTION, label="Browse…", button=k.DEFAULT, place=k.card("Data"),
    on_press=lambda store: store.press("browse_input"))

ADD_CHANNEL = ControlSpec(
    id="analyze_add_channel", kind=k.ACTION, label="Add channel", button=k.DEFAULT, place=k.card("Channels"),
    on_press=lambda store: store.press("add_channel"))

SPECS: tuple[ControlSpec, ...] = (INPUT_BROWSE, ADD_CHANNEL)
