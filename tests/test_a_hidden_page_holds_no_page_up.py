"""A page out of sight sets no floor for the page on screen.

A ``QStackedWidget`` asks for the largest least size among its pages, shown or not. Spatial's plot card is pinned to
two plot rows, so once Spatial had been opened the Review centre, the pane stack above it and so the whole window
needed 888 px of height on every page — Analyze's included — and a 1280 × 720 tablet laid every page out under its
least size, rows drawn over one another, until the app restarted.

The stacks that hold pages — Review's centre and Plotting stacks, the Datasets tools, the shell's pane stack — are
``widgets.page_stack.LeastOfCurrentPageStack``s, whose least size is the current page's.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


def _page(floor: int) -> QWidget:
    page = QWidget()
    QVBoxLayout(page).addWidget(QLabel("content", page))
    page.setMinimumHeight(floor)
    return page


@pytest.mark.parametrize("stack_class", ["LeastOfCurrentPageStack", "NamedPageStack"])
def test_a_stack_asks_for_its_current_page_s_least_height(qtbot, stack_class):
    """Wrong implementation: the plain stack, which asks for 888 px on the short page because the tall page exists."""
    from widgets import page_stack

    stack = getattr(page_stack, stack_class)()
    qtbot.addWidget(stack)
    short, tall = _page(120), _page(888)
    if stack_class == "NamedPageStack":
        stack.addPage("short", short)
        stack.addPage("tall", tall)
    else:
        stack.addWidget(short)
        stack.addWidget(tall)
    stack.setCurrentWidget(short)
    assert stack.minimumSizeHint().height() == 120
    stack.setCurrentWidget(tall)
    assert stack.minimumSizeHint().height() == 888
    stack.setCurrentWidget(short)
    assert stack.minimumSizeHint().height() == 120


def test_a_window_holding_the_stack_gets_its_floor_back_when_the_tall_page_goes(qtbot):
    """The real shape: the stack inside a page inside a window. Opening the tall page raises the window's least
    height; leaving it lowers it again — a layout above the stack reads the new floor, not the stack alone."""
    from widgets.page_stack import NamedPageStack

    win = QWidget()
    qtbot.addWidget(win)
    lay = QVBoxLayout(win)
    lay.addWidget(QLabel("chrome", win))
    stack = NamedPageStack(win)
    lay.addWidget(stack)
    stack.addPage("short", _page(120))
    stack.addPage("tall", _page(888))
    win.show()
    stack.setCurrentByName("short")
    before = win.minimumSizeHint().height()
    stack.setCurrentByName("tall")
    assert win.minimumSizeHint().height() >= before + 888 - 120
    stack.setCurrentByName("short")
    assert win.minimumSizeHint().height() == before < 888


def test_the_shell_s_pane_stack_is_one():
    """Analyze and Datasets are pages of the shell's pane stack beside Review's centre; a plain stack there held
    them to Review's tallest page. Read from the builder's source, since building the shell is a full app."""
    import inspect

    from review.core import app_shell_view

    src = inspect.getsource(app_shell_view)
    assert "win._central_pane_stack = LeastOfCurrentPageStack()" in src


def test_a_tab_widget_asks_for_its_current_page_s_least_width(qtbot):
    """A tab widget lays its pages in a stack of its own, which asked for the widest least width among them: the
    Image Browser's Segmentation page (533 px) held the Image Table page, which needs 107, to 537 px on a 432 px phone
    held upright. Wrong implementations: a plain ``QTabWidget``, or one that drops its own bar and frame from the
    answer."""
    from PySide6.QtWidgets import QTabWidget

    from widgets.page_stack import LeastOfCurrentPageTabs

    sizes = {}
    for cls in (QTabWidget, LeastOfCurrentPageTabs):
        tabs = cls()
        qtbot.addWidget(tabs)
        narrow, wide = QWidget(), QWidget()
        narrow.setMinimumSize(100, 50)
        wide.setMinimumSize(533, 50)
        tabs.addTab(narrow, "Image Table")
        tabs.addTab(wide, "Segmentation")
        tabs.setCurrentIndex(0)
        sizes[cls] = tabs.minimumSizeHint()
        if cls is LeastOfCurrentPageTabs:
            plain = sizes[QTabWidget]
            # The bar and frame stay in: what the plain widget adds to its stack's 533 is added to the current 100.
            assert sizes[cls].width() == plain.width() - 533 + 100
            assert sizes[cls].height() == plain.height()
            tabs.setCurrentIndex(1)
            assert tabs.minimumSizeHint().width() == plain.width()


def test_the_image_browser_s_and_home_s_sub_tabs_are_one():
    """Read from the builders' source, since building either page is a full app."""
    import inspect

    from review.features.home import tab_view as home
    from review.features.image_browser import tab_view as image_browser

    for module in (image_browser, home):
        assert "sub_tabs = LeastOfCurrentPageTabs(parent)" in inspect.getsource(module), module.__name__


def test_a_plot_s_empty_state_stack_asks_for_the_page_it_shows(qtbot):
    """Every plot page is wrapped in a stack with its "no data" placeholder. Wrong implementation: a plain
    ``QStackedWidget``, which asked for the placeholder's least height while the plot showed, so on a short window
    the plot page was laid out under it (Spatial in CI's font: 135 px of the 206 the placeholder needs)."""
    from types import SimpleNamespace

    from review.core.ui_helpers import wrap_with_empty_state

    host = QWidget()
    host.setMinimumHeight(10)
    stack = wrap_with_empty_state(SimpleNamespace(), host)
    qtbot.addWidget(stack)
    placeholder = stack.widget(0)
    assert placeholder.minimumSizeHint().height() > 40, "the placeholder must be the taller page, or this measures nothing"
    stack.setCurrentIndex(1)
    assert stack.minimumSizeHint().height() == 10
    stack.setCurrentIndex(0)
    assert stack.minimumSizeHint().height() >= placeholder.minimumSizeHint().height()
