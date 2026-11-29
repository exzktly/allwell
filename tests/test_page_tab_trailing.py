"""A page's tab row can carry a trailing widget at its right end: the Plotting pages' Observations row, a mode of
every Plotting page, which moved off their band so a page with nanowells fits it on one row (the user's decision,
design-language tracker §9.1 step 30). It goes back to its home slot on the band wherever the tab row is not on
screen — on a phone, in Split View — so it is never unreachable."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTabBar, QWidget

from core import phone_layout
from review.core import app_shell_view as shell


@pytest.fixture
def setup(qtbot):
    root = QWidget()
    qtbot.addWidget(root)
    win = SimpleNamespace()
    host = shell.build_page_tabs_host(win, root)
    bar = QTabBar()
    bar.addTab("Bar Plots")
    shell.register_page_tabs(win, "Plotting", bar)
    slot = QWidget(root)
    QHBoxLayout(slot)
    row = QPushButton("Observations: Cells ›")
    slot.layout().addWidget(row)
    shell.register_page_tab_trailing(win, "Plotting", row, slot)
    root.show()
    yield win, host, row, slot
    if phone_layout.is_on():
        phone_layout.set_on(False)


def test_it_sits_at_the_right_of_the_tab_row_while_that_row_is_shown(setup):
    win, host, row, slot = setup
    shell.show_page_tabs(win, "Plotting")
    page = win._page_tabs_by_name["Plotting"]
    assert host.currentWidget() is page and row.parentWidget() is page
    assert slot.isHidden(), "an empty slot is left on the band"


def test_it_goes_home_on_a_phone_and_where_the_row_is_blank(setup):
    win, host, row, slot = setup
    shell.show_page_tabs(win, "Plotting")
    phone_layout.set_on(True)
    assert row.parentWidget() is slot and not slot.isHidden(), "on a phone the row is unreachable on the hidden tab row"
    phone_layout.set_on(False)
    assert row.parentWidget() is win._page_tabs_by_name["Plotting"]
    win._ctx = SimpleNamespace(runtime=SimpleNamespace(split=SimpleNamespace(active=True)))
    shell.show_page_tabs(win, "Plotting")
    assert row.parentWidget() is slot, "in Split View the tab row is blank"


def test_moving_it_keeps_its_own_hidden_state(setup):
    win, _host, row, slot = setup
    row.hide()                                     # the page has no nanowell view: its own rule hides it
    shell.show_page_tabs(win, "Plotting")
    assert row.isHidden()
    phone_layout.set_on(True)
    assert row.isHidden() and slot.isHidden()
