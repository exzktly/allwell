"""On a phone held upright, a plot's Appearance tab gives its settings the sheet's height (PHONE_SHEET_TRACKER P9).

The Appearance tab is the figure's style panel (``review/features/export/properties_view.py``): a column of settings
that scrolls itself, with the panel's foot under it — *Reset · Save preset · Export…* and the "N settings not offered
for this plot" line. The phone's bottom sheet stood as tall as what it holds up to its share of the window
(``ui.phone_inspector.sheet_height``), and a panel that scrolls itself says nothing by its size about how much it
holds, so the sheet opened at its share and the header, the tab row and the foot left the settings a 96–273 px sliver
(114 px on most plot pages) at touch sizes. The panel now asks for the host's full height when it is the tab's page
(``appearance_tab.page_for`` lends it ``large``; ``Inspector.wantedSize``), so the sheet opens to the whole room above
the foot strip on that tab, and the settings take what the header, tabs and foot leave.

Measured through the phone's path: the page is Bar Plots on the minimal shell at the phone's touch sizes
(``tests/_touch_sizes.py``), the inspector's host is a phone sheet as ``PhoneShell`` registers one, and the sheet is
given the height ``sheet_height`` computes for the tab on show, as the phone shell's bottom sheet asks it.

Name the wrong implementation that still passes: a sheet that opened tall while the panel kept its settings area at
its own preferred height would leave the same sliver in a taller sheet, so the settings area itself is measured; and
a settings area that took the height by pushing the foot off the sheet would hide *Export…*, so the foot is measured
below the settings and inside the sheet.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QScrollArea, QWidget  # noqa: E402

from tests._screens import PHONE_UPRIGHT, FakeScreen, pump  # noqa: E402

#: The room above the foot strip on a 432 x 936 phone held upright (``test_a_spec_page_fits_once_its_row_is_pressed``).
ROOM = 818
#: The share of the sheet the settings must have: at the sheet's share of the window they had 114 of a 561 px sheet.
SETTINGS_SHARE = 0.5


def _top(w: QWidget, host: QWidget) -> int:
    return w.mapTo(host, QPoint(0, 0)).y()


def test_the_appearance_tab_opens_the_sheet_full_and_gives_its_settings_the_height(qtbot, tmp_path, qapp,
                                                                                   monkeypatch):
    from core import phone_layout
    from review.core import inspector_service as svc
    from tests._spec_pages import _barplot_page
    from tests._touch_sizes import touch_sizes
    from tests.test_nanowell_subset_fits_a_phone import _Sheet
    from ui import phone_inspector, theme
    from ui.phone_shell import SHEET_HEIGHT_SHARE

    with FakeScreen(PHONE_UPRIGHT):
        monkeypatch.setattr(phone_layout, "is_on", lambda: True)
        ctx = _barplot_page(qtbot, tmp_path)
        ctx.window.resize(PHONE_UPRIGHT.width(), PHONE_UPRIGHT.height())
        ctx.window.setStyleSheet(theme.qss())
        ctx.window.show()
        sheet = _Sheet(qtbot, ctx, (PHONE_UPRIGHT.width(), ROOM))
        svc.set_phone_host(ctx, sheet)
        insp = svc.inspector(ctx)
        tops = (ctx.window, sheet.holder, insp)
        with touch_sizes(qapp, PHONE_UPRIGHT, [w for top in tops for w in (top, *top.findChildren(QWidget))]) as unit:
            ctx.window.setStyleSheet(theme.qss())
            sheet.holder.setStyleSheet(theme.qss())
            assert svc.open_tab(ctx, "appearance"), "Bar Plots has no Appearance tab"
            pump(qapp, 20, 100)
            assert insp.wantedSize() == "full", "the Appearance tab's style panel asks for no more than half a sheet"
            height = phone_inspector.sheet_height(insp, PHONE_UPRIGHT.width(), PHONE_UPRIGHT.height(), ROOM,
                                                  SHEET_HEIGHT_SHARE, phone_layout.touch_px(unit, theme.Spacing.sm))
            sheet.holder.resize(PHONE_UPRIGHT.width(), height)
            pump(qapp, 20, 100)

            page = insp.currentSlot()
            areas = [a for a in sheet.holder.findChildren(QScrollArea)
                     if a.isVisibleTo(sheet.holder) and a is not page and page.isAncestorOf(a)]
            assert areas, "the Appearance tab shows no settings area of its own"
            settings = max(areas, key=lambda a: a.viewport().height())
            room = settings.viewport().height()
            assert height == ROOM, f"the sheet opened {height} px tall on the Appearance tab, the room is {ROOM}"
            assert room >= SETTINGS_SHARE * height, (
                f"the settings have {room} px of a {height} px sheet: a sliver under the header and the foot")

            foot = [b for b in sheet.holder.findChildren(QAbstractButton)
                    if b.isVisibleTo(sheet.holder) and b.text().startswith("Export")]
            assert foot, "the Appearance tab's foot (Reset · Save preset · Export…) is not shown"
            bottom = _top(settings, sheet.holder) + settings.height()
            assert _top(foot[0], sheet.holder) >= bottom - 1, "the foot is not below the settings"
            assert _top(foot[0], sheet.holder) + foot[0].height() <= height + 1, "the foot runs off the sheet"
