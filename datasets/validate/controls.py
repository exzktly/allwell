"""The Validate & Repair page's two follow-up actions as specs (``ui.controls``).

*Apply repairs* and *Complete this run in Analyze* sit in the foot row between *Add to queue* and the primary *Check*
(``datasets.core.tool_page.foot_row``'s ``after=``). Whether each is offered, and why a greyed one is greyed, is
written here as predicates of the page's :class:`~datasets.validate.state.ValidateState`, which the page's one
binder keeps on the buttons.

The dataset folder is a spec too (a ``widgets.path_field.PathField``, which keeps the dataset check, the pending
state for a queued job's output and the lock during a run). *Check* and *Add to queue* are the foot row's own
(``tool_page.foot_row``), whose reason line reads the path fields.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from datasets.core.dataset_fields import is_dataset
from datasets.validate.state import ValidateState
from ui.controls import spec as k
from ui.controls.spec import ControlSpec
from widgets.path_field import folder_picker

CARD = "Dataset"
NOT_REPAIRABLE = "These findings can't be repaired automatically."
NOTHING_TO_REPAIR = "Nothing to repair: a check offers repairs when it finds metadata it can fix."


class ValidateStore:
    """The Validate page's state as paths, and the two intents its actions raise."""

    def __init__(self, state: ValidateState, *, apply_repairs: Callable[[], object],
                 complete_run: Callable[[str], object]) -> None:
        self.state = state
        self._apply_repairs = apply_repairs
        self._complete_run = complete_run

    def read(self, path: str) -> Any | None:
        if path.startswith("validate."):
            return getattr(self.state, path.split(".", 1)[1])
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        if path != "validate.dataset":
            raise KeyError(path)        # the follow-up actions hold no value
        self.state.dataset = str(value or "")

    def apply_repairs(self) -> None:
        self._apply_repairs()

    def complete_run(self) -> None:
        self._complete_run(self.state.root)


def _repair_reason(store) -> str | None:
    if store.read("validate.repairable"):
        return None
    return NOT_REPAIRABLE if store.read("validate.has_findings") else NOTHING_TO_REPAIR


DATASET = ControlSpec(
    id="validate_dataset", kind=k.PATH, label="Dataset folder", place=k.card(CARD), bind="validate.dataset",
    extra={"pick": folder_picker("Select dataset folder"), "validator": is_dataset})

#: The foot row's follow-up actions, left of the primary.
SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(
        id="validate_apply_repairs", kind=k.ACTION, label="Apply repairs", button=k.DEFAULT,
        place=k.Placement(k.DIALOG_FOOT), disabled=_repair_reason,
        on_press=lambda store: store.apply_repairs()),
    ControlSpec(
        id="validate_complete_run", kind=k.ACTION, label="Complete this run in Analyze", button=k.DEFAULT,
        place=k.Placement(k.DIALOG_FOOT), visible=lambda store: bool(store.read("validate.needs_completion")),
        on_press=lambda store: store.complete_run()),
)
