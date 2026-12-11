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


#: A small phone held sideways (an iPhone SE, 667 × 375 pt).
_SMALL_SIDEWAYS = QRect(0, 0, 667, 375)


def test_a_phone_too_narrow_for_the_column_offers_no_pin(qapp, app_sheet, settings):
    """Design review D6: pinned on a 667 pt phone the column would be 307 pt, narrower than the 390 pt the sideways
    panel was widened to because controls overflowed at 360. There it offers no Pin, and a pin saved on a wider phone
    leaves the panel over the page. Wrong implementation: a column squeezed to whatever is left."""
    from tests._screens import FakeScreen
    from ui.phone_shell import LANDSCAPE_SHEET_PT, PIN_MIN_ACROSS_PT
    from widgets.drawer import Drawer

    assert PIN_MIN_ACROSS_PT == LANDSCAPE_SHEET_PT + 360 and 667 < PIN_MIN_ACROSS_PT <= 844
    settings.setValue("ui/phone_inspector_pinned", True)
    with FakeScreen(_SMALL_SIDEWAYS):
        win, shell, split, page, band = _docked_window(qapp)
        _with_store(shell, settings)
        shell.set_on(True, restyle=False)
        try:
            _pump(qapp)
            assert shell.is_landscape() and not shell.pin_offered() and not shell.is_docked()
            shell.open_controls()
            _pump(qapp)
            assert isinstance(shell._sheet, Drawer) and split.count() == 1
            assert not shell._wired_inspector.isPinOffered()
        finally:
            shell.set_on(False)
            _pump(qapp)


def test_controls_reads_pressed_exactly_while_the_pinned_column_shows(qapp, app_sheet, settings):
    """Design review D7: ✕ on a pinned column hides it and leaves it pinned, which can read as Unpin. ⚙ Controls is
    pressed exactly while the column shows, and ✕ says it keeps the pin. Wrong implementations: Controls left pressed
    after ✕, or ✕ still named a bare Close while pinned."""
    from tests._screens import FakeScreen
    from widgets.inspector import CLOSE_NAME, HIDE_PINNED_NAME

    settings.setValue("ui/phone_inspector_pinned", True)
    with FakeScreen(_SIDEWAYS):
        win, shell, split, page, band = _docked_window(qapp)
        _with_store(shell, settings)
        shell.set_on(True, restyle=False)
        try:
            shell.refresh()
            _pump(qapp)
            insp = shell._wired_inspector
            assert shell._sheet.isOpen() and shell.controls_button.isChecked()
            assert insp.close_button.accessibleName() == HIDE_PINNED_NAME == insp.close_button.toolTip()
            insp.close_button.click()
            _pump(qapp)
            assert not shell._sheet.isOpen() and not shell.controls_button.isChecked() and insp.isPinned()
            shell.controls_button.click()
            _pump(qapp)
            assert shell._sheet.isOpen() and shell.controls_button.isChecked()
            insp.pin_button.click()                                     # unpinned, ✕ is a plain Close again
            _pump(qapp)
            assert insp.close_button.accessibleName() == CLOSE_NAME
        finally:
            shell.set_on(False)
            _pump(qapp)


def test_the_pressed_pin_is_drawn_in_the_accent_under_the_theme(qapp, app_sheet, settings):
    """Design review D10: the reviewer saw the pin only unthemed and asked whether its pressed state reads as pressed.
    Under the app's own style sheet the pressed pin is drawn with the accent edge and glyph and the selected fill, as
    every checked icon button is; let out, none of it. Measured in pixels, the form the user sees it in."""
    from PySide6.QtGui import QColor
    from tests._screens import FakeScreen
    from ui import theme

    def accent_pixels(button) -> int:
        image = button.grab().toImage()
        accent = QColor(theme.Colors.accent)
        near = 0
        for y in range(image.height()):
            for x in range(image.width()):
                c = image.pixelColor(x, y)
                near += (abs(c.red() - accent.red()) + abs(c.green() - accent.green())
                         + abs(c.blue() - accent.blue())) < 40
        return near

    with FakeScreen(_SIDEWAYS):
        win, shell, split, page, band = _docked_window(qapp)
        _with_store(shell, settings)
        qapp.setStyleSheet(theme.qss())
        shell.set_on(True, restyle=False)
        try:
            shell.open_controls()
            _pump(qapp)
            pin = shell._wired_inspector.pin_button
            loose = accent_pixels(pin)
            pin.click()
            _pump(qapp)
            pin = shell._wired_inspector.pin_button
            assert pin.isChecked()
            pressed = accent_pixels(pin)
            assert loose == 0 and pressed >= 2 * (pin.width() + pin.height()) // 2, (loose, pressed)
            import os
            out = os.environ.get("ALLWELL_PIN_SHOT")
            if out:
                shell._sheet.grab().save(out)
        finally:
            shell.set_on(False)
            _pump(qapp)
