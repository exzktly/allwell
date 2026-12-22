"""A *Planes strip* tile's header stays tall enough for its wrapped text once the style sheet has reached it.

The header is a word-wrapped label whose font comes from the ``help`` text role, which the style sheet applies when the
label is polished, after the tile has sized itself. A tile sized on the unpolished font was one line tall, and on the
iPhone Duo cases of the every-page tour the polished (larger, touch-scaled) text wrapped to 52 px in a 15 px label.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QFontMetrics

from tests.test_cell_browser_tile_modes import SHAPED, _strip, world  # noqa: F401  (the fixture)


def _needed(widget) -> int:
    header = widget._header
    fm = QFontMetrics(header.font())
    return fm.boundingRect(QRect(0, 0, header.width(), 10000), int(Qt.TextWordWrap), header.text()).height()


def test_the_header_is_tall_enough_after_the_label_is_polished(qtbot, world):  # noqa: F811
    from review.features.image_browser.cell_browser.tiles_view import StripTileWidget

    widget = StripTileWidget(world.ctx, world.descriptor(SHAPED), _strip(world, SHAPED))
    qtbot.addWidget(widget)
    widget.fit_width(widget._square + 2 * widget._pad)       # as narrow as a tile goes: the header wraps most
    # The style sheet reaching the label after the tile sized itself, as the theme's help role does on a phone: a larger font.
    widget.setStyleSheet('QLabel[textRole="help"] { font-size: 28px; }')
    widget.show()
    widget._header.ensurePolished()
    qtbot.wait(50)
    assert widget._header.height() >= _needed(widget), (widget._header.height(), _needed(widget))
    assert widget.square_rects()[0].top() >= widget._header.geometry().bottom()


def test_a_font_change_after_sizing_resizes_the_header(qtbot, world):  # noqa: F811
    """What touch scaling does to the label after the tile exists: a larger font must grow the header, not clip it."""
    from review.features.image_browser.cell_browser.tiles_view import StripTileWidget

    widget = StripTileWidget(world.ctx, world.descriptor(SHAPED), _strip(world, SHAPED))
    qtbot.addWidget(widget)
    widget.show()
    widget.fit_width(widget._square + 2 * widget._pad)
    before = widget._header.height()
    font = widget._header.font()
    font.setPixelSize(font.pixelSize() * 2 if font.pixelSize() > 0 else 30)
    widget._header.setFont(font)
    qtbot.wait(50)
    assert widget._header.height() >= _needed(widget) > before, (before, widget._header.height(), _needed(widget))
    assert widget.square_rects()[0].top() >= widget._header.geometry().bottom()
