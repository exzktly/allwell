"""Image Table's *Crop view* entry reads "Stop cropping" from the ⋯ menu while cropping, as it does on the button.

The Crop view menu sets its entry's text as it opens (``aboutToShow``). On a narrow strip the button is in the
``OverflowRow``'s ⋯, which copies the menu's actions without the menu ever being shown, so the entry read
"Start cropping (drag on an image)" while crop mode was on. The ⋯ now tells a button's menu it is about to show before
copying it (``widgets/overflow_row.py::_fill_menu``). Driven through the tab's real builder in the minimal shell.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def test_the_crop_entry_in_the_overflow_menu_says_stop_while_cropping(qtbot):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.image_browser.image_table.tab_view import (
        CROP_START_TEXT, CROP_STOP_TEXT, build_image_table_tab,
    )
    from tests._minimal_shell import minimal_shell
    from widgets.overflow_row import OverflowRow

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    build_image_table_tab(ctx, frame)
    strip = next(r for r in frame.findChildren(OverflowRow)
                 if any(getattr(w, "text", lambda: "")() == "Generate" for w in r.items()))
    window.show()
    strip.setFixedWidth(260)
    qtbot.wait(5)
    strip.fit()
    crop_btn = next(w for w in strip.items() if getattr(w, "text", lambda: "")().startswith("Crop view"))
    assert crop_btn in strip.hidden_items(), "the strip is wide enough to keep Crop view: the test measures nothing"

    def entry_texts():
        strip._fill_menu()
        return [a.text() for a in strip.menu.actions() if a.text() in (CROP_START_TEXT, CROP_STOP_TEXT)]

    assert entry_texts() == [CROP_START_TEXT]
    crop = ctx.runtime.image_table.crop_tool
    crop.toggle_mode()
    assert crop.mode
    assert entry_texts() == [CROP_STOP_TEXT], "the ⋯ entry offers to start a crop that is already running"
