"""The band's timepoint (and series) pickers: a plain ``MultiSelectButton`` adopted by a page's binder.

Response, Bar and the two Scatter tabs keep their ticks as a ``{timepoint: bool}`` dict on their state and word the
whole button ("Timepoints: 2 of 5"), which the picker keeps as a caption and a value (``widgets.summary_button``). The
button is *plain* (the tooltip it was given), opens the page's own checkbox page of the inspector, and is bound by a ``multi`` spec so the binder
lists its options and keeps its ticks on the state. Because it opens a page, its face is marked as a row that does
(``bandPanel``), so the Data tab's form draws it as a list row like its neighbours.
"""

from __future__ import annotations

from util.timepoint import label as timepoint_label
from collections.abc import Callable, Mapping

from ui.controls.build import adopt
from ui.controls.spec import ControlSpec, Option
from widgets.control_band_form import PANEL_PROPERTY, PANEL_ROW
from widgets.multi_select import MultiSelectButton
from widgets.summary_button import set_summary, split_summary_text


def plain_picker(ctx, binder, spec: ControlSpec, parent, face: Callable[[], str],
                 opener: Callable[[], None]) -> MultiSelectButton:
    """The button for *spec*: *face* words it, *opener* shows its page, the binder keeps it on the state."""
    button = MultiSelectButton(parent, noun=spec.label, title=spec.label, plain=True)
    button._button.setProperty("variant", "default")
    button.faceButton().setProperty(PANEL_PROPERTY, PANEL_ROW)     # its press opens an inspector page
    # The page words the face "Timepoints: 2 of 5"; it is kept as a caption and a value, so the band draws the caption
    # above the button and the button reads the value (design tracker P12).
    button.setFaceFormatter(lambda _checked, _every: split_summary_text(face()))
    button.setOpener(lambda _b: opener())
    adopt(spec, button, binder, registry=ctx.widgets)
    return button


def refresh_face(button, text: str) -> None:
    """Put *text* on a picker's face: a ``MultiSelectButton`` words its own face from the formatter its page gave it, so
    it is asked to read again; a plain button is given *text* as a summary, its caption and value apart, as a picker's
    face is (design tracker P12)."""
    refresh = getattr(button, "refreshFace", None)
    if callable(refresh):
        refresh()
    else:
        set_summary(button, *split_summary_text(text))


def timepoint_options(selections: Mapping | None) -> list[Option]:
    """One option per timepoint of a ``{timepoint: bool}`` selection, in time order."""
    return [Option(tp, timepoint_label(tp)) for tp in sorted((selections or {}).keys(), key=float)]


def ticked(selections: Mapping | None) -> list[str]:
    """The ticked timepoints of a selection, in time order."""
    sel = selections or {}
    return [tp for tp in sorted(sel.keys(), key=float) if sel.get(tp)]


def set_ticks(selections: dict, chosen) -> None:
    """Make the timepoints in *chosen* the ticked ones, in place (the dict is the page's state)."""
    picked = set(chosen)
    for tp in list(selections):
        selections[tp] = tp in picked
