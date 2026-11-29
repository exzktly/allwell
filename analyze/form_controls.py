"""The Analyze form's controls that are specs (``ui.controls``), on :class:`~analyze.form_state.AnalyzeFormState`.

One binder (``tab._form_binder``) keeps them on the state; :class:`FormStore` is the store. *Data* is the first card:
*Browse…* beside the input folder; *Channels*: *Add channel*; *Segmentation*: the method. The folder itself is a read-only display the form fills from a pick, a preset, a
sidecar or a queued job, and shows in full (a ``PathField`` shows the folder's name and a hint, which is a different
control); the state follows it. Each spec says what it is and when it is offered.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option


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

#: Segmentation routines: (CLI value, friendly label). The combo stores the value so the label can read naturally
#: without changing argv.
SEG_METHODS = (
    ("stardist_nuclei", "StarDist — nuclei"),
    ("stardist_seeded_watershed_cell", "StarDist + watershed — cell"),
    ("cellpose", "Cellpose (general)"),
    ("cellpose_labelfree", "Label-free (Cellpose, brightfield)"),
    ("classical_threshold", "Classical (Otsu + watershed)"),
)

METHOD_LOCKED = "Nanowell arrays are segmented label-free, so the method is fixed."


def seg_method_options(_store) -> list[Option]:
    """The methods this build can run. Cellpose is a removable, torch-backed segmenter (profiles/full.toml): a
    profile that does not list it ships no torch or cellpose, so its methods are dropped from the picker rather
    than offered and failed at pipeline start."""
    from core.profile import active_profile

    profile = active_profile()
    cellpose_ok = profile.features is None or "Cellpose" in profile.features
    return [Option(value, label) for value, label in SEG_METHODS
            if cellpose_ok or not value.startswith("cellpose")]


SEG_METHOD = ControlSpec(
    id="analyze_seg_method", kind=k.CHOICE, label="Method", place=k.card("Segmentation"), bind="analyze.seg_method",
    options=seg_method_options, tooltip=lambda store: dict(SEG_METHODS).get(store.read("analyze.seg_method"), ""),
    disabled=lambda store: METHOD_LOCKED if store.read("analyze.method_locked") else None)

def follow_text(page, field: str, edit) -> None:
    """Keep ``page._form_state.<field>`` equal to a text box on every change, typed or set (a preset, a sidecar, a
    queued job): connected before anything reacts to the box, so a reader finds the state already current."""
    edit.textChanged.connect(lambda text: setattr(page._form_state, field, text))


def follow_value(page, field: str, combo) -> None:
    """The same for a ``widgets.value_combo.ValueCombo``: the state holds its value."""
    combo.currentIndexChanged.connect(lambda _i: setattr(page._form_state, field, combo.value()))


def follow_checked(page, field: str, box) -> None:
    """The same for a check box."""
    box.toggled.connect(lambda on: setattr(page._form_state, field, bool(on)))


ADD_CHANNEL = ControlSpec(
    id="analyze_add_channel", kind=k.ACTION, label="Add channel", button=k.DEFAULT, place=k.card("Channels"),
    on_press=lambda store: store.press("add_channel"))

SPECS: tuple[ControlSpec, ...] = (INPUT_BROWSE, ADD_CHANNEL, SEG_METHOD)
