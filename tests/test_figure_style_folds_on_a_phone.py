"""The Properties panel's folds, on a phone's Appearance sheet (UX review U13).

Each of the panel's sections — Profile & format, Colors, Bars, … — sits under the panel's *Figure style* heading, and
its title was set at the section-heading size, so on a phone a fold's title outranked the heading it sits under. Its
header was 36 px tall, under the touch row every other row a thumb presses is held to. A fold inside a group is now
:data:`widgets.collapsible_section.GROUP`, titled at body size, and every fold's header is a touch row on a phone.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect


def _section(level):
    from widgets.collapsible_section import CollapsibleSection

    sec = CollapsibleSection("Profile & format", level=level)
    sec.resize(400, sec.sizeHint().height())
    sec.show()
    return sec


def _title_px(sec) -> int:
    sec.ensurePolished()
    title = sec._header.title_label
    title.ensurePolished()
    return title.font().pixelSize()


def test_a_fold_inside_a_group_is_titled_below_the_group_s_heading(qtbot, qapp):
    pytest.importorskip("PySide6")
    from ui import theme
    from widgets.collapsible_section import GROUP, SECTION

    qapp.setStyleSheet(theme.qss())
    group, card = _section(GROUP), _section(SECTION)
    qtbot.addWidget(group)
    qtbot.addWidget(card)
    assert _title_px(group) == theme.Typography.body_size
    assert _title_px(card) == theme.Typography.h3_size     # a card's own title keeps the heading size


def test_the_properties_panel_s_folds_are_group_folds(qtbot, monkeypatch):
    """The panel's sections sit under its *Figure style* heading, so each is a group fold."""
    from tests.test_properties_follow_the_plot import _sidebar
    from widgets.collapsible_section import GROUP, CollapsibleSection

    _a, _f, sb = _sidebar(qtbot, monkeypatch, "_line_fig")
    folds = sb.findChildren(CollapsibleSection)
    assert folds and {f.property("level") for f in folds} == {GROUP}, {f.titleText(): f.property("level") for f in folds}


def test_a_fold_s_header_is_a_touch_row_on_a_phone(qtbot, qapp):
    from core import phone_layout
    from tests._touch_sizes import touch_sizes
    from widgets.collapsible_section import GROUP

    sec = _section(GROUP)
    qtbot.addWidget(sec)
    with touch_sizes(qapp, QRect(0, 0, 432, 936), [sec]) as unit:
        sec.adjustSize()
        qapp.processEvents()
        assert sec._header.height() >= round(phone_layout.TOUCH_ROW_PT * unit), sec._header.height()
