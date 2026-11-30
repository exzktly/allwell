"""*Colour by*, *Split by* and *Then by* as control specs (``ui.controls``), shared by every surface that offers them.

Three plot settings choose a sample variable to decorate the figure by: ``ctx.state.plot.colour_by_variable``,
``split_by_variable`` and ``sub_split_by_variable``. They are **decoration, not scope**: none changes what a member is or
moves a number, which is why they sit in a *Colour & split* page of their own and not beside *Group by*. The Plotting
band's page and the Nanowells page each show the same three controls over the same state, so they are specs here, once:
a choice per setting, its entries the plate's variables behind the status quo (*Plate colours*, *One band*, *No
sub-bands*; the Nanowells page calls the first *Occupancy*, since its dots are coloured by occupancy, not by plate
position), its value read from the state, and a surface's binder keeps its three on it.

**Writes** go where each surface always sent them (the band: ``group_by_controller.set_decoration_variable``; the
Nanowells page: its own ``on_decoration``, which also redraws the page). **Settling the state** is separate from showing
it: :func:`settle` clears a variable that no longer exists, a *Then by* with no *Split by* to nest inside, and a *Then
by* that names the *Split by* variable (sub-bands by the band's own variable are one sub-band per band carrying the
band's name, a repeated header row nobody chose), so the next redraw never decorates by a variable nothing offers. The
controls then read the settled state, and every binder that has joined (:func:`follow`, held weakly) is re-read by
:func:`refresh_followed`.

While the plate has no variables the controls are hidden and the page says so in a note instead (the row is listed all
the same: a control that vanishes until something is defined elsewhere cannot be found). *Then by* is greyed, saying
why, while *Split by* is off.
"""

from __future__ import annotations

import weakref
from typing import Any

from PySide6.QtWidgets import QLabel

from core.safe import swallow
from review.core.group_by_controller import (
    NO_COLOUR_LABEL, NO_SPLIT_LABEL, NO_SUBSPLIT_LABEL, NO_VARIABLES_NOTE,
)
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

#: The three settings, in the order the page lists them, each with its caption and its status quo.
FIELDS = ("colour_by_variable", "split_by_variable", "sub_split_by_variable")
TITLES = {"colour_by_variable": "Colour by", "split_by_variable": "Split by", "sub_split_by_variable": "Then by"}
NO_LABELS = {"colour_by_variable": NO_COLOUR_LABEL, "split_by_variable": NO_SPLIT_LABEL,
             "sub_split_by_variable": NO_SUBSPLIT_LABEL}
#: Why *Then by* is greyed while *Split by* is off.
THEN_BY_REASON = "Choose a Split by variable first — these bands are drawn inside its bands."


def path(field: str) -> str:
    return f"decor.{field}"


def field_of(bind: str) -> str:
    return bind.split(".", 1)[1]


def is_path(bind: str) -> bool:
    return bind.startswith("decor.") and bind.split(".", 1)[1] in FIELDS


def _variables(ctx) -> list:
    vset = getattr(ctx.state.selection, "variables", None)
    return list(getattr(vset, "variables", ()) or ())


def _split_by_variable(ctx) -> str:
    return str(getattr(ctx.state.plot, "split_by_variable", "") or "")


def have_variables(ctx) -> bool:
    return bool(_variables(ctx))


def options(ctx, field: str, colour_label: str = NO_COLOUR_LABEL) -> list[Option]:
    """The status quo, then each variable of the plate (*Then by* without the *Split by* variable)."""
    exclude = _split_by_variable(ctx) if field == "sub_split_by_variable" else ""
    label = colour_label if field == "colour_by_variable" else NO_LABELS[field]
    return [Option("", label), *[Option(v.id, v.name) for v in _variables(ctx) if not exclude or v.id != exclude]]


def read(ctx, bind: str) -> str:
    """The setting's value: its variable while the plate still offers it, else the status quo."""
    field = field_of(bind)
    keep = str(getattr(ctx.state.plot, field, "") or "")
    return keep if keep in {o.value for o in options(ctx, field)} else ""


def settle(ctx) -> None:
    """Clear what the plate no longer offers, so the next redraw decorates by nothing that is gone."""
    plot = ctx.state.plot
    ids = {v.id for v in _variables(ctx)}
    for field in ("colour_by_variable", "split_by_variable"):
        if str(getattr(plot, field, "") or "") not in ids | {""}:
            setattr(plot, field, "")
    split = _split_by_variable(ctx)
    sub = str(getattr(plot, "sub_split_by_variable", "") or "")
    if sub and (not split or sub == split or sub not in ids):
        plot.sub_split_by_variable = ""


def specs(*, colour_label: str = NO_COLOUR_LABEL) -> tuple[ControlSpec, ...]:
    """The three choices. *colour_label* names the way back from *Colour by* on a surface whose undecorated figure is
    not drawn in the band's plate colours."""
    place = k.data("Colour & split")

    def one(field: str, **kw) -> ControlSpec:
        return ControlSpec(
            id=f"decor_{field.removesuffix('_variable')}", kind=k.CHOICE, label=TITLES[field], place=place,
            bind=path(field), options=lambda s, f=field: options(s.ctx, f, colour_label),
            visible=lambda s: have_variables(s.ctx), **kw)

    return (one("colour_by_variable"), one("split_by_variable"),
            one("sub_split_by_variable",
                disabled=lambda s: None if _split_by_variable(s.ctx) else THEN_BY_REASON))


class DecorationStore:
    """A store of just these controls, for a surface with no store of its own (the Nanowells page). *write* is what a
    choice does there: ``write(field, variable_id)``."""

    def __init__(self, ctx, write) -> None:
        self.ctx = ctx
        self._write = write

    def read(self, bind: str) -> Any:
        return read(self.ctx, bind)

    def write(self, bind: str, value) -> None:
        self._write(field_of(bind), str(value or ""))


def follow(ctx, binder) -> None:
    """Have *binder* re-read its choices whenever the settings change (:func:`refresh_followed`). Held weakly."""
    held = ctx.runtime.plot_groups.decoration_binders
    if held is None:
        held = weakref.WeakSet()
        ctx.runtime.plot_groups.decoration_binders = held
    held.add(binder)


def refresh_followed(ctx) -> None:
    # A context built without the Plotting groups' runtime (a page that has none) follows no binders.
    groups = getattr(ctx.runtime, "plot_groups", None)
    for binder in list(getattr(groups, "decoration_binders", None) or ()):
        with swallow("Colour & split: refresh a surface's controls"):
            binder.refresh()


def make_row(ctx, band, binder, *, title: str, note_name: str, summary, tooltip: str,
             colour_label: str = NO_COLOUR_LABEL):
    """The *Colour & split* row of *band*: its page is the three choices and, while the plate has no variables, a note
    saying so, built for the inspector each time the row opens and deleted when it leaves. *binder* holds the choices
    (its store resolves the ``decor.<field>`` paths). Returns the row's button."""
    from review.core import inspector_panels
    from ui.controls.build import ColumnRows, render_rows

    def build(panel, layout) -> None:
        note = QLabel(NO_VARIABLES_NOTE, panel)
        note.setWordWrap(True)
        note.setProperty("textRole", "help")
        layout.addWidget(note)
        ctx.widgets.register(note_name, note)
        render_rows(ColumnRows(panel, layout), specs(colour_label=colour_label), binder)
        binder.refresh()

    row = inspector_panels.make_spec_panel(title, band, build, ctx=ctx, tab="data", summary=summary)
    row.setToolTip(tooltip)
    follow(ctx, binder)

    def keep_current() -> None:
        note = ctx.widgets.get_or_none(note_name)
        if note is not None and _alive(note):
            note.setVisible(not have_variables(ctx))
        inspector_panels.refresh(row)

    binder.after_refresh(keep_current)
    return row


def _alive(widget) -> bool:
    import shiboken6

    return shiboken6.isValid(widget)
