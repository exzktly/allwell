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

from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit, QWidget

from tests._page_datasets import STACK_READOUT, STACK_READOUTS, TRACKED_KINDS, prepare
from tests._screens import pump
from tests._track_build import in_this_build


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
            yield from _plane_two(win, qapp, kind, key, phone)
            yield from _planes_strip(win, qapp, key, phone)
            continue
        for i in range(bar.count()):
            bar.setCurrentIndex(i)
            pump(qapp, 20, 250)
            name = f"{key}/{bar.tabText(i)}"
            prepare(win, qapp, kind, name, wells)
            yield name
            yield from _controls_sheet(shell, qapp, name, phone, opened)
            yield from _plane_two(win, qapp, kind, name, phone)
            yield from _side_views(win, qapp, kind, name, phone)
            yield from _planes_strip(win, qapp, name, phone)
            # On the nanowell and tracked datasets only: on the others the Nanowells and Tracking pages show their
            # empty states, and the pages opened over them would be measured as pages with nothing to show. Not where
            # the sheet's own walk runs, which opens these pages and every other page's besides.
            if kind in ("nanowell", *TRACKED_KINDS) and opened is None:
                yield from _inspector_pages(review, qapp, name, seen.setdefault(name.split("/")[0], set()))
    if kind == "mini":
        win._on_titlebar_mode_seg(2)
        pump(qapp)
        for tool in shell._h.tool_names() if phone else win._datasets.tool_names():
            (shell._pick_tool if phone else win._datasets.show_tool)(tool)
            pump(qapp, 20, 200)
            yield f"datasets/{tool}"
            yield from _sample_data_states(win, qapp, tool)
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


#: The Sample Data page with each card in a state seen only after a press (``"datasets/Sample Data ▸ working"``).
SAMPLE_STATES_STOP = "datasets/Sample Data ▸ working"


def sample_data_states(controller) -> None:
    """Put the Sample Data page's cards in the states no page shows as it opens (CLAUDE.md §7.10 #1): the synthetic
    plate ready with a long diagnostic and its delete confirmation open, CHO downloading with the tracking note, and
    the mouse embryos failed with their reason. Shown as the controller shows them; nothing is downloaded."""
    from datasets.demo_data.card_compute import CardState

    cards = controller.page.cards
    note = ("Its suggested settings track cells, which needs Trackastra on this computer. Local tracking is not set "
            "up. Set it up under Track cells, choose a remote under Run on, or untick Track cells.")
    cards["synthetic"].show_state(CardState(
        "ready", "Ready", "success", action="Analyze with suggested settings", can_delete=True, can_review=True,
        diagnostic="Diagnostic failed: 60 of 64 nuclei found. Missed in A01 (fields f0, f1) and B02 (field f1).",
        diagnostic_tone="failure"))
    cards["synthetic"].ask_delete(3_412_345)
    cards["cho"].show_state(CardState("working", "Downloading", "attention", action="", cancellable=True, note=note))
    cards["cho"].show_progress("downloading", 42_000_000, 108_592_002)
    cards["bbbc050"].show_state(CardState(
        "failed", "Failed", "failure", action="Try again", can_delete=True,
        reason="data.broadinstitute.org did not answer (URLError: <urlopen error timed out>)."))


def _sample_data_states(win, qapp, tool: str) -> Iterator[str]:
    controller = getattr(win._datasets, "_controllers", {}).get("demo_data")
    if tool != "Sample Data" or controller is None:
        return
    sample_data_states(controller)
    pump(qapp, 20, 200)
    yield SAMPLE_STATES_STOP
    controller.refresh()
    for card in controller.page.cards.values():
        card.close_confirm()
    pump(qapp, 20, 100)


#: The pages that host a Z bar, each with the registry key of its bar, and the suffix of the stop the tour yields on
#: the ``stacks`` dataset once ``.`` has been pressed on the page.
PLANE_STOP = " ▸ plane 2"


#: Widgets that take typed characters, so a ``.`` sent to one is theirs and not the page's shortcut: a person who steps the
#: bar by key has clicked the image, not a field.
_TAKES_TYPING = (QLineEdit, QComboBox, QAbstractSpinBox, QTextEdit, QPlainTextEdit)


def _z_bar_keys() -> dict[str, str]:
    """``page -> registry key of its Z bar``, from the three modules that build one (not copied here)."""
    from review.features.image_browser.playground import zbar_view as playground
    from review.features.smfish import zbar_view as smfish

    keys = {"Image Browser/Segmentation": "_review_image_z_bar", "Image Browser/Playground": playground.BAR_KEY,
            "smFISH": smfish.BAR_KEY}
    if in_this_build():
        # The Tracking film's bar is in the inspector's Detail tab beside the film, which ``prepare`` focuses on the page's first
        # view (Traces): the inspector opens only when the focused track changes, and the tour closes it after each page, so on
        # the views after it the film is not on screen to step.
        from review.features.tracking import state as tracking_state
        from review.features.tracking import viewer_view

        keys[f"Tracking/{tracking_state.VIEW_LABELS[tracking_state.VIEWS[0]]}"] = viewer_view.Z_BAR_KEY
    return keys


_FILM_VIEW = "Traces"                                       # the Tracking view the film is focused on (see ``_z_bar_keys``)


def _plane_two(win, qapp, kind: str, name: str, phone: bool) -> Iterator[str]:
    """On the ``stacks`` dataset, the page with its Z bar stepped to plane 2 by the key a person presses (``.``),
    yielded as ``"<page> ▸ plane 2"``: the look-only state (the chip's long sentence, Stage held to Raw, dashed outlines,
    the disabled edit tools' tooltips) appears only after that press, and no stop of the tour pressed anything.
    On a phone the page's Controls sheet is opened there too (Show is in it). The page is put back as measured after,
    so the pages after it are measured as opened.

    Sends the key to the page; setting the view on the bar or the state would leave the key binding untested."""
    if kind not in STACK_READOUTS:
        return
    key = _z_bar_keys().get(name)
    if key is None:
        return
    if name.startswith("Tracking/") and kind != "tracked-volume":
        # Only the tracked-volume dataset has a film: on ``stacks`` and ``cho`` the Tracking page shows its empty state.
        return
    if kind == "cho" and name == "smFISH":
        # The CHO run measured no spots, so the smFISH page shows its empty state and has no Z bar to step.
        return
    if kind == "tracked-volume" and not name.startswith("Tracking/"):
        # This dataset steps the Tracking film's bar only (``STACK_READOUTS`` holds the film's readout, which is not the
        # image pages'); its smFISH page shows its empty state and has no bar, and the image pages are measured as opened.
        return
    shell = win._phone
    ctx = win._review._ctx
    bar = ctx.widgets.get_or_none(key)
    if kind == "tracked-volume" and (bar is None or not bar.isVisible()):
        # The film is in the inspector's Detail tab, which the page's ⚙ Controls sheet (yielded just before this) closed on a
        # phone: focusing the track again opens it, as a person pressing the track's row does.
        from review.features.tracking import controller as tracking

        tracking.clear_focus(ctx)
        tracking.set_focus(ctx, "A01", 6)
        pump(qapp, 20, 450)
        bar = ctx.widgets.get_or_none(key)
    assert bar is not None and bar.isVisible(), f"{name}: the Z bar is not on the page, so there is no plane to step to"
    press_period(win, qapp, name, bar, STACK_READOUTS[kind])
    stop = name + PLANE_STOP
    pump(qapp, 20, 450)
    yield stop
    yield from _controls_sheet(shell, qapp, stop, phone, None)
    from review.domain.z_view import ZView

    bar.set_view(ZView.MEASURED)
    pump(qapp, 20, 300)


#: The suffix of the stop on which a page's side views are drawn (``"<page> ▸ Side views"``), on the stacks datasets.
SIDE_STOP = " ▸ Side views"


def _side_toggle(ctx, name: str):
    """The box or button that turns a page's side views on, found where its page registered it: the Segmentation page's tool-row button,
    the Playground's Display checkbox, the Tracking film's box (all through the widgets they built, none by a name made up here)."""
    if name == "Image Browser/Segmentation":
        from review.features.image_browser.review_image import _side_views_page

        return ctx.widgets.get_or_none(_side_views_page.BUTTON_KEY)
    if name == "Image Browser/Playground":
        return ctx.widgets.get_or_none("_playground_side_cb")
    viewer = ctx.widgets.get_or_none("_tr_viewer")
    return None if viewer is None else viewer._sv.box


def side_inputs(ctx, name: str):
    """The ``SideInputs`` *name*'s side views were last drawn from, or ``None`` before the first draw: the Tracking film keeps them on
    its viewer's ``SideViews``, the image pages on their canvas."""
    if name.startswith("Tracking/"):
        viewer = ctx.widgets.get_or_none("_tr_viewer")
        side = getattr(viewer, "_sv", None)
        return getattr(side, "inputs", None)
    if name == "Image Browser/Playground":
        from review.features.image_browser.playground._side_views import CANVAS_KEY
    else:
        from review.features.image_browser.review_image._side_views_page import CANVAS_KEY
    return getattr(ctx.widgets.get_or_none(CANVAS_KEY), "_side_inputs", None)


def side_views_settled(inp, before) -> bool:
    """Whether *inp* is a draw made after the press (not the *before* the press left on the canvas) that shows what a person
    would wait for: the strips, or a message other than ``Reading the stack…``, which is only the read off the GUI thread
    still going."""
    from review.domain import side_views as sv

    if inp is None or inp is before:
        return False
    return inp.cuts is not None or (bool(inp.message) and inp.message != sv.READING)


#: The longest the tour waits for a page's stack to be read and its strips drawn. The stacks datasets' fields read in well under a
#: second here; this is the bound past which a stop that never draws is a finding, not a slow read.
SIDE_VIEWS_WAIT_S = 30.0


def wait_for_side_views(qapp, read, before, name: str, limit_s: float = SIDE_VIEWS_WAIT_S) -> None:
    """Pump until ``read()`` is a settled draw (``side_views_settled``), so the stop measures the strips rather than the
    ``Reading the stack…`` placeholder a fixed wait can catch. Raises when *limit_s* passes first."""
    import time

    end = time.monotonic() + limit_s
    while not side_views_settled(read(), before):
        if time.monotonic() > end:
            raise AssertionError(f"{name}: the side views were not drawn within {limit_s:.0f} s of ticking them "
                                 f"(last drawn: {read()!r:.200})")
        pump(qapp, 5, 50)
    pump(qapp, 20, 120)


def _side_views(win, qapp, kind: str, name: str, phone: bool) -> Iterator[str]:
    """On the stacks datasets, the page with its side views ticked, yielded as ``"<page> ▸ Side views"``: the picture that replaces
    the image (a figure with two strips and a corner of text) is on screen only after the press, and no other stop of the tour pressed it.
    The Tracking film has them on the tracked-volume dataset only (its film is the only one). The page is put back after."""
    if kind not in STACK_READOUTS or name not in ("Image Browser/Segmentation", "Image Browser/Playground", f"Tracking/{_FILM_VIEW}"):
        return
    if name.startswith("Tracking/") != (kind == "tracked-volume"):
        return                                              # the film's dataset has the film only; the image pages' have no film
    if kind == "cho" and name != "Image Browser/Segmentation" and name != "Image Browser/Playground":
        return
    ctx = win._review._ctx
    if name.startswith("Tracking/"):
        viewer = ctx.widgets.get_or_none("_tr_viewer")
        if viewer is None or not viewer.isVisible():
            from review.features.tracking import controller as tracking

            tracking.clear_focus(ctx)
            tracking.set_focus(ctx, "A01", 6)
            pump(qapp, 20, 450)
    box = _side_toggle(ctx, name)
    # On a phone the toggle lives in the ⚙ Controls sheet, not on the page: it is pressed there by the program (``click`` works on a
    # control that is built and enabled), and the figure that replaces the image is what the stop measures.
    assert box is not None and box.isEnabled() and (phone or box.isVisible()), (
        f"{name}: the side-views toggle is not on the page, so there is nothing to tick")
    before = side_inputs(ctx, name)
    box.click()
    wait_for_side_views(qapp, lambda: side_inputs(ctx, name), before, name)
    yield name + SIDE_STOP
    box.click()
#: The suffix of the stop the tour yields on a whole-volume dataset once the Cell Browser's *Tiles show* is *Planes strip* and
#: Generate has been pressed (a strip tile, and the band with the choice in it, appear only after that press).
STRIP_STOP = " ▸ Planes strip"


def _planes_strip(win, qapp, name: str, phone: bool) -> Iterator[str]:
    """On a whole-volume dataset, the Cell Browser with *Tiles show* set to *Planes strip* through its own control and the
    gallery generated, yielded as ``"Image Browser/Cell Browser ▸ Planes strip"``, then with its Controls sheet open on a phone.
    The tour's datasets that are whole volumes (today ``tracked-volume``) hold images the Image Browser cannot find, so the stop
    measures the page with the choice made and an empty gallery; a strip tile's own width on a phone is measured by
    ``tests/test_cell_browser_tile_modes.py``. The choice is put back after, so the pages after it are measured as opened."""
    if name != "Image Browser/Cell Browser":
        return
    from PySide6.QtWidgets import QComboBox

    from review.data.volume_mask import is_volume
    from review.features.image_browser.cell_browser import controller

    ctx = win._review._ctx
    if not is_volume(ctx):
        return
    widget = ctx.widgets.get_or_none("_cell_browser_tiles_show")
    combo = widget if isinstance(widget, QComboBox) else None if widget is None else widget.findChild(QComboBox)
    assert combo is not None, f"{name}: a whole-volume dataset offers no Tiles show choice"
    assert phone or widget.isVisibleTo(win), f"{name}: the Tiles show choice is not on the desk's band"
    combo.setCurrentIndex(combo.findData("planes"))
    controller.apply_filters(ctx, live_sync=True)
    pump(qapp, 20, 450)
    stop = name + STRIP_STOP
    yield stop
    yield from _controls_sheet(win._phone, qapp, stop, phone, None)
    combo.setCurrentIndex(combo.findData("centre"))
    pump(qapp, 20, 300)


def press_period(win, qapp, name: str, bar, expect: str = STACK_READOUT) -> None:
    """Send ``.`` to *bar*'s page with the keyboard focus on it, and pump until the bar reads *expect* (plane 2 of the
    ``stacks`` dataset's eleven, unless a test's own dataset is another depth). The one place a test presses the key a
    person presses: ``tests/test_zstack_bar_phone.py`` calls it too."""
    import time

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QShortcut
    from PySide6.QtTest import QTest

    host = next((sc.parent() for sc in win.findChildren(QShortcut)
                 if sc.key().toString() == "." and isinstance(sc.parent(), QWidget)
                 and sc.parent().isAncestorOf(bar)), None)
    assert host is not None, f"{name}: no '.' shortcut is installed on the page holding the Z bar"
    target = next((w for w in host.findChildren(QWidget)
                   if w.isVisible() and w.isEnabled() and w.focusPolicy() != Qt.NoFocus
                   and not isinstance(w, _TAKES_TYPING)), host)
    win.activateWindow()
    pump(qapp, 10, 200)
    target.setFocus()
    pump(qapp, 5, 100)
    QTest.keyClick(target, Qt.Key_Period)
    readout = bar.scrubber.readout
    deadline = time.monotonic() + 30
    while readout.text() != expect and time.monotonic() < deadline:
        pump(qapp, 5, 100)
    assert readout.text() == expect, f"{name}: pressing '.' left the Z bar reading {readout.text()!r}, not {expect!r}"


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
