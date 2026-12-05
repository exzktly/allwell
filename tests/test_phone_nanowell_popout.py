"""The nanowell crops pop-out in phone layout — the "crop montage" of the report.

Reported from a phone: the crop montage, among other pop-out windows, "not sized for mobile … the buttons get
clipped, window is impossible to close". The pop-out is a 900 × 640 non-modal dialog holding a row of controls and
a plot card, with no button of its own that closes it: on a phone its only way out was the title bar's ✕.

Built here as the app builds it — the Nanowells page through ``build_nanowell_tab`` in the minimal shell, the
pop-out opened by ``controller.pop_out_crops`` — with a ``PhoneShell`` on the shell's window and phone layout on.
The phone's screen and the shell's sweep are ``tests/test_phone_windows.py``'s.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QPushButton, QWidget  # noqa: E402

from tests.test_nanowell_page import _page, _write_nanowell_dataset  # noqa: E402
from tests.test_phone_windows import _WINDOWS, UPRIGHT, _on_screen, _pump, phone  # noqa: E402,F401


def test_the_crops_pop_out_covers_the_phone_and_closes_from_its_foot(qtbot, tmp_path, qapp, phone):  # noqa: F811
    from review.features.nanowell import controller as nwc
    from ui import theme
    from ui.phone_shell import PhoneHandles, PhoneShell

    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path))
    ctx.state.selection.selected_wells = {"A01"}
    qapp.setStyleSheet(theme.qss())
    shell = PhoneShell(ctx.window, PhoneHandles())
    shell.desk_button.setParent(ctx.window)
    shell._rail_status.setParent(ctx.window)
    shell.set_on(True)
    _pump(qapp)
    shell._sweep_timer.stop()                    # the test ticks the sweep itself

    nwc.pop_out_crops(ctx)                       # the page's Pop out button
    popout = ctx.widgets.get("_nw_popout")
    _WINDOWS.append(popout)
    _pump(qapp)
    shell._sweep(force=False)                    # what the shell's 300 ms tick runs
    _pump(qapp)

    assert popout.isVisible()
    assert popout.frameGeometry() == UPRIGHT, "the pop-out does not cover the phone's screen"
    close = popout.findChild(QPushButton, "PhoneWindowClose")
    assert close is not None and _on_screen(close, UPRIGHT), "the pop-out has no Close on the screen"
    card = ctx.widgets.get("_nw_popout_card")
    assert popout.findChild(QWidget, "PhoneWindowBody").isAncestorOf(card), "the crops are not in what scrolls"
    close.click()
    _pump(qapp)
    assert not popout.isVisible()


def test_the_controls_panel_follows_phone_layout_turned_on_and_off_while_the_pop_out_is_open(
        qtbot, tmp_path, qapp, phone):  # noqa: F811
    """The pop-out opened at a desk, then phone layout turned on and off with it still open. Before, the panel was
    placed only when the window opened: on the phone it stayed a 280 px desk column beside a figure squeezed to 142 px
    of the 428 px window, and back at the desk a sheet stayed over the figure."""
    from review.features.nanowell import controller as nwc
    from review.features.nanowell.popout_panel_view import PopoutPanel
    from ui import theme
    from ui.phone_shell import PhoneHandles, PhoneShell

    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path))
    ctx.state.selection.selected_wells = {"A01"}
    qapp.setStyleSheet(theme.qss())
    shell = PhoneShell(ctx.window, PhoneHandles())
    shell.desk_button.setParent(ctx.window)
    shell._rail_status.setParent(ctx.window)
    shell._sweep_timer.stop()

    nwc.pop_out_crops(ctx)                       # opened at a desk
    popout = ctx.widgets.get("_nw_popout")
    _WINDOWS.append(popout)
    _pump(qapp, 10)
    (panel,) = popout.findChildren(PopoutPanel)
    card = ctx.widgets.get("_nw_popout_card")
    toggle = ctx.widgets.get("_nw_popout_controls_btn")
    assert not panel.is_sheet() and toggle.isChecked()

    shell.set_on(True)                           # phone layout turned on with the pop-out open
    _pump(qapp)
    shell._sweep(force=False)
    _pump(qapp, 20)
    window = panel.parentWidget()
    assert panel.is_sheet(), f"the panel is still a desk column at {panel.geometry()} beside the figure"
    assert not toggle.isChecked() and not panel.isVisible(), "the sheet was left open over the phone's figure"
    assert card.width() >= window.width() - 2, f"the figure is {card.width()} px of a {window.width()} px window"
    toggle.setChecked(True)                      # the person opens the sheet
    _pump(qapp, 10)
    assert panel.geometry().width() == window.width() and panel.geometry().bottom() == window.height() - 1

    shell.set_on(False)                          # and back to the desk with the panel open
    _pump(qapp, 10)
    popout.resize(1180, 680)
    _pump(qapp, 10)
    assert not panel.is_sheet(), "the panel is still a sheet over the desk's figure"
    assert panel.isVisible() and panel.geometry().left() >= card.geometry().right(), \
        f"the panel {panel.geometry()} is not beside the figure {card.geometry()}"
