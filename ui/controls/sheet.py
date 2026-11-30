"""Phone layout's Controls sheet builds its own copy of a control the band rendered from a spec.

The sheet reads the page's band down as a form (``widgets.control_band_form.BandForm``). An item of the band that the
builder rendered from a control spec carries its :class:`ui.controls.binding.Bound` record — the spec and the page's
binder — so the sheet can render that spec again, into its own row, on the same binder, instead of moving the band's
widget into the sheet and back. The band's widget stays in the band; the binder keeps both on the state, and drops the
sheet's copy once the sheet's form is deleted. The sheet's copy is built as an inspector row's
(``build_control(inspector_row=True)``): a check box on the band is a switch in the sheet, its caption on the left
and its track at the right. A hand-built item, or one bound with ``adopt`` (its widget is the page's own and cannot
be built again), is moved as before.

ARCHITECTURE.md's *Phone layout* and *The control specs* describe the design.
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from ui.controls import spec as k
from ui.controls.binding import Bound, bound_of
from ui.controls.build import _WidgetAdapter, build_control

#: The kinds the sheet builds anew: the settings a band holds. An action or a page row is a button the form lays out
#: as one already; a multi-select or an adopted widget is the page's own.
_REBUILT = frozenset({k.CHOICE, k.SEGMENTED, k.NUMBER, k.TEXT, k.CHECKBOX, k.SWITCH, k.PATH})


def _band_record(item: QWidget) -> "Bound | None":
    """The record of the spec control *item* is, or holds as its one control: the item the band laid out for it."""
    for w in (item, *item.findChildren(QWidget)):
        bound = bound_of(w)
        if bound is not None and (bound.widget is item or bound.item is item):
            return bound
    return None


def rebuild_for_sheet(item: QWidget) -> tuple[QWidget, str] | None:
    """``(widget, label)``: a control for the sheet's row, rendered from the spec *item* was, on the page's binder —
    or ``None`` when *item* is not a spec control the sheet builds (it is moved instead)."""
    bound = _band_record(item)
    if bound is None or bound.spec.kind not in _REBUILT or isinstance(bound.adapter, _WidgetAdapter):
        return None
    binder = bound.binder
    if binder is None:
        return None
    spec = bound.spec
    # A row of the sheet is an inspector row: an on/off setting is a switch on the right of its caption.
    widget, adapter = build_control(spec, None, in_inspector=True, store=binder.store, inspector_row=True)
    binder.attach(spec, widget, adapter, home=k.DATA)          # the sheet is the inspector's Data tab
    binder.refresh()
    label = "" if spec.label_hidden or spec.kind in (k.CHECKBOX, k.SWITCH) else spec.label_for(binder.store)
    return widget, label
