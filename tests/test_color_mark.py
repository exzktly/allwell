"""``widgets.color_mark.ColorMark`` paints its glyph at the size asked for."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def test_a_glyph_is_drawn_at_the_size_asked_for_under_the_application_sheet(qapp):
    """The application sheet's ``* { font-size }`` replaces a widget's own font when it is polished, so a glyph's
    ``point_size`` set on the widget was asked for and never drawn (#1385 review row D6)."""
    from PySide6.QtWidgets import QApplication

    from ui import theme
    from widgets.color_mark import ColorMark

    app = QApplication.instance()
    before = app.styleSheet()
    theme.apply_app_stylesheet(app, theme.qss())
    try:
        from PySide6.QtGui import QImage

        def drawn(point_size):
            mark = ColorMark(theme.Colors.success, shape="dot", size=16, text="✓", point_size=point_size)
            mark.ensurePolished()
            mark.resize(16, 16)
            image = QImage(16, 16, QImage.Format_ARGB32)
            image.fill(0)
            mark.render(image)
            return mark, image

        small, small_image = drawn(7)
        assert small.glyphFont().pixelSize() == 7
        assert small.font().pixelSize() != 7, "the sheet no longer overrides the widget's font, so this measures nothing"
        _large, large_image = drawn(14)
        assert small_image != large_image, "the glyph is drawn at one size whatever is asked for"
    finally:
        app.setStyleSheet(before)
