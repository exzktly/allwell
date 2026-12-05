"""Every main page draws its first row at the same height.

The complaint this guards against: switching pages moved the top of the page.
The shell chrome was never the cause — the centre stack starts at the same y in
all three modes — but each page body added its own offset on top of it. A 12 px
inset on the page root here, a bespoke toolbar row there, a control band whose
height came from whichever control the page happened to put in it, and a 1 px
pane border around the bodies nested in a ``QTabWidget``: the first row of a
page's own chrome landed anywhere from level with the stack to 52 px below it.

The contract (``widgets/page_body.py``): a main page body that carries controls
is a ``ControlBand`` flush against the top of the page, one row tall, then the
page's content. A *form page* has no band (ARCHITECTURE.md §8, *The pages*): its first row is
its own page title, and its controls are in cards — Analyze and the Datasets
tools (#1375), and in Review, Home and Batch Export (#1375). Those are
named in :data:`FORM_PAGES`, each with its row, and must indeed carry no band.
A page or sub-tab none of whose controls scopes what it shows builds no band
either (``widgets.page_body.build_bandless_body``, #1375: Saved Cells, the Image
Table, the Playground); those are named in :data:`BANDLESS`, each with its
reason, must carry no band, and their body must still start at the stack top.

What this asserts, against a real window with every page and sub-tab built:

* every page's band starts exactly at the centre stack's top, in all three
  modes and inside the nested sub-tab widgets;
* no page root re-introduces a top inset;
* no band is shorter than one row.

A band that *wraps* is taller, and so is one holding a control taller than a row
(the ``SegmentedControl`` on Multivariate, Spatial and Scatter). Both move only
the content below the band, never its top edge, so the height assertion is a
floor rather than an equality.

Slow lane: this builds the whole application window once (the fixture is
module-scoped so the ~2000-QObject construction is paid a single time).
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QStackedWidget, QTabWidget, QWidget

from widgets.control_band import ControlBand

pytestmark = pytest.mark.slow

#: The window the measurements are taken in. Fixed so a band that wraps here
#: wraps for everyone reading a failure message.
_W, _H = 1640, 980


def _pump(qapp, n: int = 15) -> None:
    for _ in range(n):
        qapp.processEvents()


def _top(win, widget: QWidget) -> int:
    """*widget*'s top edge in window coordinates."""
    return widget.mapTo(win, QPoint(0, 0)).y()


def _bands(widget: QWidget) -> list[ControlBand]:
    return [b for b in widget.findChildren(ControlBand) if b.isVisible()]


@pytest.fixture(scope="module")
def shell(qapp, tmp_path_factory):
    """A live ``AllWellApp`` with the mini dataset loaded and every page built."""
    from tests.fixtures.mini_dataset import build_mini_dataset
    from allwell import AllWellApp

    data = build_mini_dataset(tmp_path_factory.mktemp("alignment") / "mini")
    win = AllWellApp(None)
    win.resize(_W, _H)
    win.show()
    _pump(qapp)
    win._review._load_path(data)
    _pump(qapp, 25)

    build_pending = win._review._ctx.runtime.centre.build_pending
    for name in win._review._notebook.pageNames():
        if name and build_pending is not None:
            build_pending(name)
    _pump(qapp, 25)
    yield win
    win.close()


#: Review's pages that are forms, with no band (ARCHITECTURE.md §8, *The pages*), and why each one is.
FORM_PAGES = {
    "Home": "the report and the editors carry their own commands; Import sits beside Sample Map's switch",
    "Batch Export": "each mode's title row carries Sync from app and Export",
}


#: Pages and sub-tabs that show no control band because nothing on them scopes what they show, and why each one
#: is (#1375's ``widgets.page_body.build_bandless_body``: an empty band reads as a row of missing controls). Keyed
#: by what is on screen: a top-level page, or the sub-tab a page with sub-tabs shows. Their body still starts
#: level with the centre stack's top, which is what this file is for; the inset below that is the body's own.
BANDLESS = {
    "Saved Cells": "its lists carry their own buttons; nothing on the page scopes what it shows",
    "Image Table": "its builder shelf is its band (ARCHITECTURE.md §8, *Stated exceptions*)",
    "Playground": "its controls are in the column beside its canvas; none scopes the page",
}


def _shown_leaf(page: QWidget) -> tuple[str | None, QWidget]:
    """The sub-tab *page* shows and its body, or ``(None, page)`` for a page without sub-tabs."""
    tabs = [t for t in page.findChildren(QTabWidget) if t.isVisible()]
    if not tabs:
        return None, page
    return tabs[0].tabText(tabs[0].currentIndex()), tabs[0].currentWidget()


def _review_pages(shell) -> list[tuple[str, QWidget]]:
    nb = shell._review._notebook
    return [(name, nb._by_name[name]) for name in nb.pageNames() if name]


def test_every_review_page_starts_its_band_at_the_stack_top(shell, qapp):
    nb = shell._review._notebook
    stack_top = _top(shell, nb)
    offenders = []
    for name, page in _review_pages(shell):
        nb.setCurrentByName(name)
        _pump(qapp)
        bands = _bands(page)
        if name in FORM_PAGES:
            if bands:
                offenders.append(f"{name}: listed as a form page but shows a band")
            continue
        leaf, body = _shown_leaf(page)
        bandless = leaf if leaf in BANDLESS else name if name in BANDLESS else None
        if bandless is not None:
            if bands:
                offenders.append(f"{name}: {bandless} is listed as having no band but shows one")
            elif _top(shell, body) != stack_top:
                offenders.append(f"{name}: {bandless}'s body top {_top(shell, body)}, stack top {stack_top}")
            continue
        if not bands:
            offenders.append(f"{name}: no control band (page reserves no row)")
            continue
        top = min(_top(shell, b) for b in bands)
        if top != stack_top:
            offenders.append(f"{name}: band top {top}, stack top {stack_top}")
    assert not offenders, "pages whose first row is not level:\n  " + "\n  ".join(offenders)


def test_the_form_page_roster_names_real_pages(shell):
    names = {name for name, _page in _review_pages(shell)}
    assert set(FORM_PAGES) <= names, sorted(set(FORM_PAGES) - names)


def test_the_bandless_roster_names_real_pages_and_sub_tabs(shell):
    names = {name for name, _page in _review_pages(shell)}
    for _name, page in _review_pages(shell):
        for tabs in page.findChildren(QTabWidget):
            names |= {tabs.tabText(i) for i in range(tabs.count())}
    assert set(BANDLESS) <= names, sorted(set(BANDLESS) - names)


def test_nested_sub_tab_bodies_fill_their_host(shell, qapp):
    """A sub-tab's body starts at the top of the widget hosting it.

    Image Browser and Home nest their leaves in a ``QTabWidget``
    whose own bar is hidden (it is mirrored into the mode band), so the pane
    border that bar would have sat on has nothing left to close — and its top
    edge used to push every nested body a pixel below where an un-nested page's
    body starts. A leaf that carries its own band must also start it flush
    against the body's top, exactly as a top-level page does.
    """
    nb = shell._review._notebook
    offenders = []
    for name, page in _review_pages(shell):
        nb.setCurrentByName(name)
        _pump(qapp)
        for tabs in page.findChildren(QTabWidget):
            host_top = _top(shell, tabs)
            for i in range(tabs.count()):
                tabs.setCurrentIndex(i)
                _pump(qapp)
                leaf = f"{name} / {tabs.tabText(i)}"
                body = tabs.widget(i)
                if _top(shell, body) != host_top:
                    offenders.append(
                        f"{leaf}: body top {_top(shell, body)}, host top {host_top}"
                    )
                for band in _bands(body):
                    if _top(shell, band) != _top(shell, body):
                        offenders.append(
                            f"{leaf}: band top {_top(shell, band)}, "
                            f"body top {_top(shell, body)}"
                        )
    assert not offenders, "nested bodies not level:\n  " + "\n  ".join(offenders)


def test_no_page_root_re_introduces_a_top_inset(shell, qapp):
    """The page root's top margin is what a band flush at the top costs.

    Every page that used to sit 12 px low did so by setting one here.
    """
    offenders = []
    for name, page in _review_pages(shell):
        layout = page.layout()
        if layout is None or name in FORM_PAGES:      # a form page's padding is its own (ARCHITECTURE.md §8, *The pages*)
            continue
        top = layout.contentsMargins().top()
        if top:
            offenders.append(f"{name}: page root top margin {top}")
    assert not offenders, "pages with a top inset:\n  " + "\n  ".join(offenders)


def test_no_band_is_shorter_than_one_row(shell, qapp):
    nb = shell._review._notebook
    offenders = []
    for name, page in _review_pages(shell):
        nb.setCurrentByName(name)
        _pump(qapp)
        for band in _bands(page):
            if band.height() < ControlBand.band_height():
                offenders.append(
                    f"{name}: band {band.height()}px, one row is "
                    f"{ControlBand.band_height()}px"
                )
    assert not offenders, "bands under one row:\n  " + "\n  ".join(offenders)


@pytest.mark.parametrize("mode,index", [("review", 0), ("analyze", 1), ("datasets", 2)])
def test_each_mode_starts_its_first_row_at_the_stack_top(shell, qapp, mode, index):
    """Switching Review / Analyze / Datasets must not move the first row either: Review's page tabs, which head its
    page panel (window style W1), and the two form panes' own first row, all at the centre stack's top."""
    stack: QStackedWidget = shell._review._central_pane_stack
    stack.setCurrentIndex(index)
    _pump(qapp)
    pane = stack.widget(index)
    if mode == "review":
        first = shell._review._page_tabs_host
    else:
        assert not _bands(pane), f"{mode} is a form pane and shows a band"
        first = next(w for w in pane.findChildren(QWidget) if w.isVisible())
    assert _top(shell, first) == _top(shell, stack), (
        f"{mode} pane's first row is not level with the centre stack's top"
    )
    stack.setCurrentIndex(0)
    _pump(qapp)
