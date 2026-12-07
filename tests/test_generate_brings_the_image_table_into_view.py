"""Pressing Generate brings the Image Table into view (UX review U23).

The builder shelf fills the first screen at a desk, so the table it generates began below it, at y ≈ 780 on a
980 px window, out of view. A press of Generate scrolls the page so the table's heading is at the top of its view,
the builder one scroll up; a redraw an edit started does not move the page. Driven through the tab's real builder in
the minimal shell, on a window shorter than the builder, pressing the real button.
"""

from __future__ import annotations

import pytest

from ui import theme

pytest.importorskip("PySide6")


def _page(qtbot):
    from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

    from review.features.image_browser.image_table.tab_view import build_image_table_tab
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    build_image_table_tab(ctx, frame)
    window.resize(1200, 420)
    window.show()
    qtbot.waitExposed(window)
    qtbot.wait(20)
    heading = next(lb for lb in frame.findChildren(QLabel) if lb.text() == "Image table")
    scroll = next(s for s in frame.findChildren(QScrollArea) if s.widget().isAncestorOf(heading))
    generate = next(b for b in frame.findChildren(QPushButton) if b.text() == "Generate")
    return ctx, scroll, heading, generate


def _heading_y(scroll, heading) -> int:
    return heading.mapTo(scroll.viewport(), heading.rect().topLeft()).y()


def test_generate_scrolls_the_table_s_heading_to_the_top(qtbot):
    _ctx, scroll, heading, generate = _page(qtbot)
    assert scroll.verticalScrollBar().value() == 0
    assert _heading_y(scroll, heading) > scroll.viewport().height() // 2, \
        "the builder must push the table down the first screen, or this measures nothing"
    top = heading.mapTo(scroll.widget(), heading.rect().topLeft()).y()
    generate.click()
    qtbot.wait(30)
    bar = scroll.verticalScrollBar()
    # As near the top as the page allows: with nothing generated in this shell the page may end before the heading
    # reaches the top.
    assert bar.value() == min(bar.maximum(), top - theme.Spacing.xs) and bar.value() > 0, \
        f"scrolled to {bar.value()} of {bar.maximum()}; the heading is {top} px down the page"


def test_a_redraw_an_edit_starts_leaves_the_page_where_it_is(qtbot):
    from review.features.image_browser.image_table.controller import image_table_generate

    ctx, scroll, _heading, _generate = _page(qtbot)
    image_table_generate(ctx)
    qtbot.wait(30)
    assert scroll.verticalScrollBar().value() == 0
