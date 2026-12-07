"""A tour of every page of the full app.

:func:`tour` navigates to each page in turn and yields its name once the page is on screen and
holds its data; the caller measures or photographs it. On a phone it also yields the phone's own
chrome (the rail drawer, the Controls sheet, the Wells sheet) over a plot page, every page with its Controls sheet
open, and on the phone held upright the sheet's other tabs and the pages behind its rows. The pages come from
the app itself — the Review sections the rail shows, each section's page tabs, the Datasets tools,
Analyze's views — so a page added tomorrow is visited without anyone adding it here.
"""

from __future__ import annotations

from collections.abc import Iterator

from tests._page_datasets import prepare
from tests._screens import pump


def tour(win, qapp, *, kind: str, wells: set[str], phone: bool, sheet_pages: bool = False) -> Iterator[str]:
    """Each page's name once it is on screen. *sheet_pages* (the screen is :data:`SHEET_PAGES_SCREEN`) also walks
    each Controls sheet's tabs and the pages behind its rows (:func:`_sheet_pages`)."""
    review, shell = win._review, win._phone
    opened: dict[str, set[str]] | None = {} if sheet_pages else None

    def reselect() -> None:
        # Some pages (the Image Browser's single-well pickers) narrow the selection; the next page starts
        # from the full one again.
        review._set_selected_wells(set(wells), commit=True)
        pump(qapp, 20, 300)

    win._on_titlebar_mode_seg(0)
    pump(qapp)
    seen: dict[str, set[str]] = {}                    # the inspector pages already measured, by title, per top-level page
    nav = review._section_nav
    for key, _label in nav.shownItems():
        row = getattr(nav, "_rows", {}).get(key)
        if phone and row is not None and row.isHidden():
            continue                                  # Review CSV and Batch Export are not offered on a phone
        reselect()
        nav.setCurrentKey(key)
        pump(qapp, 20, 250)
        bar = review._page_tabs_bar_by_name.get(key)
        if bar is None:
            prepare(win, qapp, kind, key, wells)
            yield key
            yield from _controls_sheet(shell, qapp, key, phone, opened)
            continue
        for i in range(bar.count()):
            bar.setCurrentIndex(i)
            pump(qapp, 20, 250)
            name = f"{key}/{bar.tabText(i)}"
            prepare(win, qapp, kind, name, wells)
            yield name
            yield from _controls_sheet(shell, qapp, name, phone, opened)
            # On the nanowell and tracked datasets only: on the others the Nanowells and Tracking pages show their
            # empty states, and the pages opened over them would be measured as pages with nothing to show. Not where
            # the sheet's own walk runs, which opens these pages and every other page's besides.
            if kind in ("nanowell", "tracked") and opened is None:
                yield from _inspector_pages(review, qapp, name, seen.setdefault(name.split("/")[0], set()))
    if kind == "mini":
        win._on_titlebar_mode_seg(2)
        pump(qapp)
        for tool in shell._h.tool_names() if phone else win._datasets.tool_names():
            (shell._pick_tool if phone else win._datasets.show_tool)(tool)
            pump(qapp, 20, 200)
            yield f"datasets/{tool}"
        win._on_titlebar_mode_seg(1)
        pump(qapp)
        views = shell._h.page_views() if phone else [""]
        for view in views:
            if view:
                shell._pick_page_view(view)
                pump(qapp, 20, 200)
            yield f"analyze/{view or 'form'}"
    if phone and kind == "mini":
        win._on_titlebar_mode_seg(0)
        pump(qapp)
        reselect()
        nav.setCurrentKey("Plotting")
        review._page_tabs_bar_by_name["Plotting"].setCurrentIndex(0)
        pump(qapp, 20, 300)
        shell._h.set_navigator(True)
        pump(qapp, 20, 300)
        yield "chrome/drawer"
        shell._h.set_navigator(False)
        pump(qapp, 20, 200)
        shell.open_controls()
        pump(qapp, 20, 300)
        yield "chrome/controls sheet"
        shell.close_controls(now=True)
        pump(qapp, 20, 200)
        shell.open_wells()
        pump(qapp, 20, 300)
        yield "chrome/wells sheet"
        shell.close_wells(now=True)
        pump(qapp, 20, 200)


#: The suffix of a page name the tour yields with that page's ⚙ Controls sheet open over it.
SHEET_SUFFIX = " ▸ Controls"


#: What joins a page's name to a surface opened over it: ``"<page> ▸ Controls"``, ``"<page> ▸ <tab>"``,
#: ``"<page> ▸ <tab> ▸ <row>"``. A stop whose name holds it measures the page beneath only as a backdrop.
OVER = " ▸ "

#: The one screen on which the tour opens every tab of each Controls sheet and the page behind each of their rows
#: (:func:`_sheet_pages`, which says why upright only).
SHEET_PAGES_SCREEN = "phone-upright"

#: Top-level pages whose Controls sheet holds one tab and no row that opens a page, so the walk yields nothing past
#: ``"<page> ▸ Controls"`` there. ``tests/test_every_page_renders.py`` requires every other top-level page whose sheet
#: was opened on :data:`SHEET_PAGES_SCREEN` to have yielded a deeper stop, and an entry here that now yields one fails.
SHEETS_WITH_NOTHING_BEHIND = {
    "Statistics": "its sheet is one tab, the Statistics band's form, with no row on it that opens a page",
    "Saved Plots": "its sheet is one tab, the Saved Plots band's form, with no row on it that opens a page",
}


def _controls_sheet(shell, qapp, name: str, phone: bool, opened: dict[str, set[str]] | None = None) -> Iterator[str]:
    """On a phone, every page's ⚙ Controls sheet, open over its page: the sheet holds most of a page's controls
    there, laid out as a form, and the tour used to open it on one Plotting page only — while the sheets of ten other
    pages scrolled sideways. At the desk, and on a page with no controls to lend, nothing.

    With *opened* (on :data:`SHEET_PAGES_SCREEN`), the sheet's other tabs and the pages behind its rows are walked too
    (:func:`_sheet_pages`); *opened* holds, per top-level page, the titles of the pages already opened."""
    if not phone or shell._current_band() is None:
        return
    shell.open_controls()
    pump(qapp, 20, 300)
    yield name + SHEET_SUFFIX
    if opened is not None:
        yield from _sheet_pages(shell, qapp, name, opened.setdefault(name.split("/")[0], set()))
    shell.close_controls(now=True)
    pump(qapp, 20, 200)


def _sheet_pages(shell, qapp, name: str, seen: set[str]) -> Iterator[str]:
    """Inside an open Controls sheet: each of its tabs other than the one it opened on, yielded as
    ``"<page> ▸ <tab>"``, and on each tab's root page every row that opens a page of its own, pressed as a person
    presses it, yielded as ``"<page> ▸ <tab> ▸ <title>"`` and closed again (back to the root) before the next.

    A tab is measured on every view, because each view's tab holds that view's own controls (every plot's Appearance
    is its own). A page behind a row is measured once per top-level page (*seen*, by title), on the first view that
    offers it: the Nanowells page's eight views share one band, and its *Layers* page opened on each would measure
    one page eight times.

    Only on the phone held upright (:data:`SHEET_PAGES_SCREEN`), for the cost (CLAUDE.md §2: the every-page test is
    a ~16-minute slow-lane file of eighteen cases): the walk adds about 45 stops to a case — some 23 tabs and 22 pages
    on each of the three datasets — which on all five phone and Duo screens would be some 225 stops a dataset.
    Upright is the one to keep: its sheet is the narrowest, 432 px, so a page that fits there fits the sideways sheet
    (a right-hand panel as wide as the upright phone) and the Duo's; and it is the half-height sheet, so a tab
    squeezed to a sliver shows there. What the other screens add is height, and the pressed-open fit test
    (``tests/test_a_spec_page_fits_once_its_row_is_pressed.py``) measures every page built from specs upright and
    sideways at the phone's touch sizes."""
    from PySide6.QtWidgets import QAbstractButton
    from shiboken6 import isValid

    from review.core import inspector_panels as panels
    from review.core import inspector_service

    ctx = shell._win._review._ctx
    insp = inspector_service.inspector(ctx)
    opened_on = insp.currentTab()
    for key, title in list(insp.tabs()):
        if not insp.isTabEnabled(key) or not insp.showTab(key):
            continue
        pump(qapp, 20, 300)
        tab = f"{name}{OVER}{title}"
        if key != opened_on:
            yield tab
        root = insp.currentWidget()
        rows = [b for b in (root.findChildren(QAbstractButton) if root is not None else [])
                if b.isVisibleTo(root) and (panels.panel_of(b) is not None or b.property("inspectorRow"))]
        for row in rows:
            if not isValid(row) or insp.currentTab() != key:
                continue
            panel = panels.panel_of(row)
            if panel is not None and panel.root:
                continue                  # it opens a tab, which the loop above shows
            label = panel.title if panel is not None else row.text().split(":")[0].strip()
            if not label or label in seen:
                continue
            seen.add(label)
            depth = insp.depth()
            if panel is not None:
                panels.press(row)
            else:
                row.click()               # a page row of a page (Display range) opens its page through its own press
            pump(qapp, 20, 300)
            if insp.currentTab() != key or insp.depth() <= depth:
                continue                  # the press opened no page here
            yield f"{tab}{OVER}{label}"
            # Back to the root before the next row: pages pushed one over another stack their crumb ("Data › Colour
            # split › Layers › …"), which is no page a person opens.
            for _ in range(insp.depth() - depth):
                inspector_service.pop(ctx)
                pump(qapp, 20, 200)
    if opened_on is not None:
        insp.showTab(opened_on)
        pump(qapp, 10, 100)


#: The pages whose inspector pages the tour opens, each once, on the first of the page's views that offers it, on the
#: screens where the Controls sheet's own walk (:func:`_sheet_pages`) does not run — the desk, where the inspector is
#: docked, and the phone and Duo screens other than :data:`SHEET_PAGES_SCREEN`: the Nanowells page, whose views share
#: most of the inspector's pages, and the Tracking page, whose views share a band. Every page's on every screen would be
#: the whole app's cost five times over.
#:
#: Each prefix maps to the registry key of one control in that page's band: the band is found by walking up from that
#: widget, so a page named by a prefix alone, with no key, would find no band and silently walk nothing.
INSPECTOR_PAGES_OF = {"Nanowells/": "_nw_metric_cb", "Tracking/": "_tr_channel_cb"}


def _inspector_pages(review, qapp, name: str, seen: set[str]) -> Iterator[str]:
    """Each inspector page the page's band opens — a row such as *Values ›* or *Layers ›*, the Display and Style
    tabs, and the rows a Display tab holds — open over the page, yielded as ``"<page> ▸ <title>"``, each title once.
    A page is opened as a press of its button opens it, and closed again before the next."""
    from PySide6.QtWidgets import QAbstractButton

    from review.core import inspector_panels as panels
    from review.core import inspector_service
    from widgets.control_band import ControlBand

    if not name.startswith(tuple(INSPECTOR_PAGES_OF)):
        return
    # The page's own band: the one holding the control the page names (on a phone it may be lent to the Controls
    # sheet, closed).
    key = next(key for prefix, key in INSPECTOR_PAGES_OF.items() if name.startswith(prefix))
    anchor = review._ctx.widgets.get_or_none(key)
    band = anchor
    while band is not None and not isinstance(band, ControlBand):
        band = band.parentWidget()
    for band in [band] if band is not None else []:
        for button in band.findChildren(QAbstractButton):
            panel = panels.panel_of(button)
            if panel is None or panel.title in seen or not _offered(button, band):
                continue
            ctx = panels._ctx_of(button, panel)
            if ctx is None:
                continue
            seen.add(panel.title)
            panels.press(button)
            pump(qapp, 20, 300)
            yield f"{name} ▸ {panel.title}"
            # The rows a root page holds that open a page of their own (Display ▸ Display range).
            for row in panel.content.findChildren(QAbstractButton):
                inner = panels.panel_of(row)
                label = inner.title if inner is not None else row.text().split(":")[0].strip()
                if label in seen or not (inner is not None or row.property("inspectorRow")):
                    continue
                seen.add(label)
                if inner is not None:
                    panels.press(row)
                else:
                    row.click()
                pump(qapp, 20, 300)
                yield f"{name} ▸ {panel.title} ▸ {label}"
                if inner is not None:
                    # Back to the root page before the next row: pages pushed one over another stack their crumb
                    # ("Data › Colour split › Layers › …"), which is no page a person opens.
                    inspector_service.pop(ctx)
                    pump(qapp, 20, 200)
            inspector_service.close(ctx)
            pump(qapp, 20, 200)


def _offered(button, band) -> bool:
    """Whether *button* is on the band's current view: not hidden itself nor by any group between it and the band.

    The band's display and style buttons are parked in a hidden holder of the band (``band_fixed_actions._sources``), out
    of its row and never painted: they are what the Appearance tab is found by. The holder is hidden on purpose, so it is
    not a group that hides what is in it; a leaf's slot shows and hides the buttons themselves."""
    holder = getattr(band, "_aw_tab_sources", None)         # ``band_fixed_actions._sources`` makes it
    widget = button
    while widget is not None and widget is not band:
        if widget.isHidden() and widget is not holder:
            return False
        widget = widget.parentWidget()
    return widget is band
