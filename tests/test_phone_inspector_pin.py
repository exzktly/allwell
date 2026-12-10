"""Pinning the inspector beside the page on a phone held sideways.

Asked for from a phone: sideways, the inspector (the Controls sheet) is a panel over the right of the page, closed by a
tap on ✕ and gone whenever the page changes, so reading it beside the figure it describes meant opening it again and
again. Its header now offers **Pin**: pressed, the panel becomes a column docked right of the page (the docked column
an unfolded foldable already gets, on the other side), the figure laid out beside it rather than under it, and it
stays from page to page and from launch to launch. Upright there is no Pin — the sheet rises from the foot over half
the plot — and an unfolded foldable docks already.

Driven through ``PhoneShell`` on the window ``test_phone_layout`` builds for the docked column, on a patched screen of
a phone's size.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QRect, QSettings  # noqa: E402
from PySide6.QtWidgets import QLabel  # noqa: E402

from tests.test_phone_layout import _docked_window, _pump, app_sheet  # noqa: E402,F401

#: A phone held sideways and upright (390 × 844 pt at one pixel a point), so the window fits the offscreen screen.
_SIDEWAYS = QRect(0, 0, 844, 390)
_UPRIGHT = QRect(0, 0, 390, 844)


@pytest.fixture
def settings(tmp_path):
    store = QSettings(str(tmp_path / "pin.ini"), QSettings.IniFormat)
    yield store
    store.sync()


def _with_store(shell, store):
    shell._settings = lambda: store
    shell._load_settings()


def test_pin_docks_the_inspector_right_of_the_page_keeping_what_it_shows(qapp, app_sheet, settings):
    """Wrong implementations: Pin that closes and re-opens the panel (every page it held goes back to its owner, so the
    Detail tab comes back empty), a column on the left where the panel was on the right, or a pin forgotten next
    launch."""
    from tests._screens import FakeScreen
    from widgets.docked_panel import DockedPanel
    from widgets.drawer import Drawer

    with FakeScreen(_SIDEWAYS):
        win, shell, split, page, band = _docked_window(qapp)
        _with_store(shell, settings)
        shell.set_on(True, restyle=False)
        try:
            _pump(qapp)
            assert not shell.is_docked()
            shell.open_controls()
            _pump(qapp)
            insp = shell._wired_inspector
            assert isinstance(shell._sheet, Drawer) and split.count() == 1
            assert insp.isPinOffered() and not insp.isPinned()
            detail = QLabel("the selected nanowell")
            insp.setTabWidget("detail", detail)
            insp.showTab("detail")
            insp.pin_button.click()                                     # Pin, as a person presses it
            _pump(qapp)
            sheet = shell._sheet
            assert isinstance(sheet, DockedPanel) and sheet.isOpen()
            assert split.indexOf(page) == 0 and split.indexOf(sheet) == 1, "not docked right of the page"
            assert sheet.isAncestorOf(insp) and insp.isPinned()
            assert insp.currentTab() == "detail" and insp.tabWidget("detail") is detail, "pinning dropped the page"
            assert page.mapTo(win, page.rect().topRight()).x() <= sheet.mapTo(win, sheet.rect().topLeft()).x()
            assert page.width() >= 360, "the page beside the column is narrower than the narrowest phone"
            assert QSettings.value(settings, "ui/phone_inspector_pinned") in (True, "true")
            # A page change keeps it, as an unfolded foldable's column is kept.
            shell.refresh()
            _pump(qapp)
            assert shell._sheet is sheet and sheet.isOpen()
            # Unpinned, it is a panel over the page again, still showing what it showed.
            insp.pin_button.click()
            _pump(qapp)
            assert isinstance(shell._sheet, Drawer) and shell._sheet.isOpen() and split.count() == 1
            assert insp.tabWidget("detail") is detail and not insp.isPinned()
        finally:
            shell.set_on(False)
            _pump(qapp)


def test_a_pin_holds_from_launch_to_launch_and_its_close_holds_until_controls(qapp, app_sheet, settings):
    from tests._screens import FakeScreen
    from widgets.docked_panel import DockedPanel

    settings.setValue("ui/phone_inspector_pinned", True)
    with FakeScreen(_SIDEWAYS):
        win, shell, split, page, band = _docked_window(qapp)
        _with_store(shell, settings)
        shell.set_on(True, restyle=False)
        try:
            shell.refresh()
            _pump(qapp)
            sheet = shell._sheet
            assert isinstance(sheet, DockedPanel) and sheet.isOpen() and split.indexOf(sheet) == 1
            shell._wired_inspector.close_button.click()                # ✕ closes it ...
            _pump(qapp)
            assert not sheet.isOpen()
            shell.refresh()                                             # ... and a page change does not undo that
            _pump(qapp)
            assert not shell._sheet.isOpen()
            shell.toggle_controls()                                     # ⚙ Controls brings it back, still pinned
            _pump(qapp)
            assert shell._sheet.isOpen() and split.indexOf(shell._sheet) == 1
        finally:
            shell.set_on(False)
            _pump(qapp)


def test_upright_there_is_no_pin_and_a_pin_waits_for_sideways(qapp, app_sheet, settings):
    from tests._screens import FakeScreen
    from widgets.drawer import Drawer

    settings.setValue("ui/phone_inspector_pinned", True)
    with FakeScreen(_UPRIGHT):
        win, shell, split, page, band = _docked_window(qapp)
        _with_store(shell, settings)
        shell.set_on(True, restyle=False)
        try:
            _pump(qapp)
            assert not shell.is_docked() and not shell.pin_offered()
            shell.open_controls()
            _pump(qapp)
            assert isinstance(shell._sheet, Drawer) and split.count() == 1
            assert not shell._wired_inspector.isPinOffered()
        finally:
            shell.set_on(False)
            _pump(qapp)
