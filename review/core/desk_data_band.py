"""At the desk, the page's controls band is the inspector's **Data** tab while the inspector is open.

The inspector's Data tab holds what is plotted and what changes its numbers (ARCHITECTURE.md, *The inspector*). In
phone layout the Controls sheet has always shown the page's band there, read down as a form. At the desk the band is
laid out the same way while the inspector is open: :func:`hold` lays it out as a one-column form
(``ControlBand.setForm``, the same widgets moved, nothing rebuilt) in a page of the inspector's own, lends that page
as the Data tab, and hides the band on its page, so the plot takes the row's height. :func:`release` puts every
control back in the row, in its order, and shows the band again. ``inspector_service`` calls both, in step with
lending the band's tab group to the inspector's cap: the band's own buttons are lent first (``lendActions`` refuses a
band that is already a form) and taken back last.

A page's **Data page** (``inspector_panels.make_data_page``, Nanowells' *Subset & baseline*) was the Data tab's first page at
the desk when the band stayed in its row. With the band in the Data tab, that page is reached the way a phone reaches
it: its button, which the desk otherwise never shows, is a row of the form, and pressing it opens the page.

Qt is used here and nothing outside Review's own core is imported beyond the generic widgets.
"""

from __future__ import annotations

import shiboken6
from PySide6.QtWidgets import QWidget

from ui import theme
from widgets import form_registry
from widgets.control_band import ControlBand
from widgets.segmented_control import SegmentedControl

#: The attribute a held band carries (and each of its Data pages' buttons): whether it was hidden before the
#: inspector took it, so :func:`release` gives that back rather than showing what its page meant to hide.
_WAS_HIDDEN = "_aw_desk_data_band_was_hidden"


def can_hold(band) -> bool:
    """Whether *band* can be the Data tab: a control band (not a page's own block of controls, such as the Image
    Table's shelf) with at least one control its page shows besides the buttons lent to the inspector's cap."""
    if band is None or not shiboken6.isValid(band) or not isinstance(band, ControlBand):
        return False
    return any(not w.isHidden() for w in band.scopeItems())


def is_held(band) -> bool:
    """Whether *band* is laid out in the inspector's Data tab now."""
    return band is not None and shiboken6.isValid(band) and hasattr(band, _WAS_HIDDEN)


def hold(inspector, band) -> bool:
    """Lay *band* out as a form in a page the *inspector* owns, lend that page as its Data tab and hide the band on
    its page. Returns whether it did. Call it after the band's own buttons were lent (``lendActions``)."""
    if not can_hold(band) or is_held(band) or band.form() is not None:
        return False
    page = QWidget()                     # ``setForm`` names it ``ControlBandForm``, the application sheet's rule
    band.setForm(True, label_width=theme.Metrics.form_label_w, row_height=ControlBand.ROW_H,
                 gap=theme.Spacing.sm, host=page)
    # A page's Data page was the tab's first page while the band was in its row; it gives the tab back, and its
    # button — a row of the form now — is how it is reached.
    if inspector.tabWidget("data") is not None:
        inspector.setTabWidget("data", None)
    inspector.setTabWidget("data", page, owned=True)
    _show_data_page_rows(band, True)
    _let_segments_collapse(band, True)
    setattr(band, _WAS_HIDDEN, band.isHidden())
    band.hide()
    return True


def release(inspector, band, *, phone: bool = False) -> None:
    """Undo :func:`hold`: every control back in *band*'s row, the inspector's page dropped, the band shown (unless its
    page had hidden it). *phone* says phone layout is coming on (the caller, which picks the inspector's host, knows):
    a Data page's button then takes its phone rule, a row of the sheet's form, rather than the desk's hidden."""
    if not is_held(band):
        return
    was_hidden = getattr(band, _WAS_HIDDEN)
    delattr(band, _WAS_HIDDEN)
    form = band.form()
    page = form.host if form is not None else None
    _show_data_page_rows(band, False, phone=phone)
    _let_segments_collapse(band, False)
    band.setForm(False)
    if page is not None and shiboken6.isValid(inspector) and inspector.tabWidget("data") is page:
        inspector.setTabWidget("data", None)          # owned: the inspector deletes it
    band.setHidden(was_hidden)


def _show_data_page_rows(band, on: bool, *, phone: bool = False) -> None:
    """Show the buttons of *band*'s Data pages while it is a form in the inspector; when it is a row again, give each
    back its own rule for the layout (``form_registry.custom_apply``: shown in phone layout only), or else the
    visibility it had before."""
    # cycle: desk_data_band -> inspector_panels -> inspector_service -> desk_data_band
    from review.core import inspector_panels

    for button in inspector_panels.data_page_buttons(band):
        if on:
            setattr(button, _WAS_HIDDEN, button.isHidden())
            button.show()
            continue
        was_hidden = getattr(button, _WAS_HIDDEN, button.isHidden())
        if hasattr(button, _WAS_HIDDEN):
            delattr(button, _WAS_HIDDEN)
        apply = form_registry.custom_apply(button)
        if apply is not None:
            apply(phone)
        else:
            button.setHidden(was_hidden)


#: The attribute a segmented control of a held band carries: whether it was collapsible before the hold.
_WAS_COLLAPSIBLE = "_aw_desk_data_band_was_collapsible"


def _let_segments_collapse(band, on: bool) -> None:
    """While *band* is the Data tab, let each segmented control in it give way to the column's width as a pop-up of
    the same choices (``SegmentedControl.setCollapsible``), as an inspector row's are: Spatial's *Level* (Cell ·
    Colony · Intra-colony · Surface) is wider than the column and was cut off. Back in the row, each gets back what
    it had."""
    for item in band.scopeItems():
        found = [item] if isinstance(item, SegmentedControl) else item.findChildren(SegmentedControl)
        for seg in found:
            if on:
                setattr(seg, _WAS_COLLAPSIBLE, seg.isCollapsible())
                seg.setCollapsible(True)
            elif hasattr(seg, _WAS_COLLAPSIBLE):
                seg.setCollapsible(getattr(seg, _WAS_COLLAPSIBLE))
                delattr(seg, _WAS_COLLAPSIBLE)
