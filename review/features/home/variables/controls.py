"""The Variables layer's definition rail as specs (``ui.controls``): the selected variable's **Name**, **Type** and
**Unit**, the **Add variable** command, and the three value commands (**▲**, **▼**, **Remove value**).

The variable the form shows is the one the rail has selected (``controller.selected_variable_id``); a spec reads and
writes **that variable's** fields on ``ctx.state.selection.variables``, through the controller's committers
(``commit_name``, ``commit_kind``, ``commit_unit``), which store the new set, keep the undo, autosave and repaint. So the
form never holds a value of its own: ``refresh_variables`` refreshes the binder and the fields show the variable's.

A text field commits on Enter or on leaving it, exactly as the hand-wired fields did (``commit="finish"``): the fields
are filled from the variable on every repaint, never set from code into the committers, and committing per keystroke
would rename the variable while it is typed (``unique_name`` turns a second *Dose* into *Dose 2* mid-word). The Unit
is greyed, saying why, on a Text variable; each value command is greyed, saying why, where it has nothing to act on or
cannot move further (the clamp is visible rather than a press that does nothing).

What stays hand-built: the rail of variable rows, each painted with its coverage and its own × (a list's rows, which
carry their ids in ``Qt.UserRole``), the value list and its entry, the plate and the chips.
"""

from __future__ import annotations

from review.domain.sample_variables import NUMBER, TEXT
from review.features.home.variables import controller as vc
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

NO_VARIABLE = "Select a variable first."
NO_VALUE = "Select a value in the list first."
FIRST_VALUE = "This value is already first."
LAST_VALUE = "This value is already last."
NOT_NUMBER = "Only a Number variable takes a unit."

_UNIT_W = 96
_SECTION = k.card("Variables")

_KIND_TIP = "Number is what lets this variable be a plot's x axis, and is the only type that takes a unit."


class VariablesStore:
    """The selected variable's definition, as paths (``variable.name`` / ``.kind`` / ``.unit``)."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def variable(self):
        variable_id = vc.selected_variable_id(self.ctx)
        return vc._vset(self.ctx).by_id(variable_id) if variable_id else None

    def value_position(self) -> tuple[int | None, int]:
        """``(index of the selected value in the selected variable's values, how many values it has)``."""
        variable = self.variable()
        values = list(getattr(variable, "values", ()) or ())
        value_id = vc.selected_value_id(self.ctx)
        return next((i for i, v in enumerate(values) if v.id == value_id), None), len(values)

    def read(self, path: str):
        variable = self.variable()
        if path == "variable.name":
            return variable.name if variable is not None else ""
        if path == "variable.kind":
            return variable.kind if variable is not None else TEXT
        if path == "variable.unit":
            return variable.unit if variable is not None else ""
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        if path == "variable.name":
            vc.commit_name(self.ctx, str(value or ""))
        elif path == "variable.kind":
            vc.commit_kind(self.ctx, str(value))
        elif path == "variable.unit":
            vc.commit_unit(self.ctx, str(value or ""))
        else:
            raise KeyError(path)


def _unit_reason(store: VariablesStore) -> str | None:
    variable = store.variable()
    return None if variable is not None and variable.is_numeric() else NOT_NUMBER


def _remove_reason(store: VariablesStore) -> str | None:
    return None if store.value_position()[0] is not None else NO_VALUE


def _up_reason(store: VariablesStore) -> str | None:
    index, _count = store.value_position()
    return NO_VALUE if index is None else FIRST_VALUE if index == 0 else None


def _down_reason(store: VariablesStore) -> str | None:
    index, count = store.value_position()
    return NO_VALUE if index is None else LAST_VALUE if index >= count - 1 else None


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="var_add", kind=k.ACTION, label="Add variable", place=_SECTION, button=k.DEFAULT,
                on_press=lambda s: vc.add_variable(s.ctx), registry="_var_add"),
    ControlSpec(id="var_name", kind=k.TEXT, label="Name", place=_SECTION, bind="variable.name",
                registry="_var_name"),
    ControlSpec(id="var_kind", kind=k.CHOICE, label="Type", place=_SECTION, bind="variable.kind",
                options=(Option(TEXT, "Text"), Option(NUMBER, "Number")), tooltip=_KIND_TIP, registry="_var_kind"),
    ControlSpec(id="var_unit", kind=k.TEXT, label="Unit", place=_SECTION, bind="variable.unit", placeholder="µM",
                max_width=_UNIT_W, disabled=_unit_reason, registry="_var_unit"),
    ControlSpec(id="value_up", kind=k.ACTION, label="▲", place=k.card("Values"), button=k.DEFAULT,
                tooltip="Move this value earlier in the order.", on_press=lambda s: vc.move_value(s.ctx, -1),
                disabled=_up_reason, registry="_var_value_up"),
    ControlSpec(id="value_down", kind=k.ACTION, label="▼", place=k.card("Values"), button=k.DEFAULT,
                tooltip="Move this value later in the order.", on_press=lambda s: vc.move_value(s.ctx, +1),
                disabled=_down_reason, registry="_var_value_down"),
    ControlSpec(id="value_remove", kind=k.ACTION, label="Remove value", place=k.card("Values"), button=k.DEFAULT,
                tooltip="Drop this value. Wells holding it become unassigned.",
                on_press=lambda s: vc.remove_value(s.ctx), disabled=_remove_reason, registry="_var_value_remove"),
)
