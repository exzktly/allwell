"""A page out of sight sets no floor for the page on screen.

A ``QStackedWidget`` asks for the largest least size among its pages, shown or not. Spatial's plot card is pinned to
two plot rows, so once Spatial had been opened the Review centre, the pane stack above it and so the whole window
needed 888 px of height on every page — Analyze's included — and a 1280 × 720 tablet laid every page out under its
least size, rows drawn over one another, until the app restarted (``SMALL_SCREEN_FIT_TRACKER.md`` F2, F16).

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
