"""A page's primary action is recognisable before it can run (UX review row U9).

Every Datasets tool page opens with its primary action disabled — nothing is chosen yet — and the style sheet drew
a disabled primary exactly as it drew a disabled default button: the same fill, the same hairline edge, the same
ink. So "Run" and "Add to queue" were two identical grey buttons, and the page did not say which one was its action
until the user had filled it in. A disabled primary keeps the accent on its edge; its label stays in the disabled
ink, so it does not look ready to press.

Measured in pixels under every theme the app offers, because which rule wins is decided by the style sheet's
cascade and not by any one line of it.
"""

from __future__ import annotations

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QWidget

from tests._theme_sheets import sheet  # noqa: F401  (fixture)
from ui import buttons


def _edge(button) -> QColor:
    """The colour of the button's left edge, half-way down: a border pixel, clear of the rounded corners."""
    image = button.grab().toImage()
    return image.pixelColor(0, image.height() // 2)


def _disabled_pair(qapp):
    host = QWidget()
    row = QHBoxLayout(host)
    primary = buttons.primary("Run", host)
    default = buttons.default("Add to queue", host)
    for b in (primary, default):
        b.setEnabled(False)
        row.addWidget(b)
    host.show()
    qapp.processEvents()
    return host, primary, default


def _close(a: QColor, b: QColor, tolerance: int = 24) -> bool:
    return all(abs(x - y) <= tolerance for x, y in zip(a.getRgb()[:3], b.getRgb()[:3]))


def test_a_disabled_primary_is_edged_in_the_accent(qapp, sheet):  # noqa: F811
    host, primary, _default = _disabled_pair(qapp)
    accent = QColor(sheet.Colors.accent)
    edge = _edge(primary)
    host.close()
    assert _close(edge, accent), (
        f"a disabled primary's edge is {edge.name()}, not the accent {accent.name()}: it reads as any other button")


def test_a_disabled_default_is_not_edged_in_the_accent(qapp, sheet):  # noqa: F811
    host, _primary, default = _disabled_pair(qapp)
    accent = QColor(sheet.Colors.accent)
    edge = _edge(default)
    host.close()
    assert not _close(edge, accent), f"a disabled default button's edge is the accent {accent.name()}"


def test_a_disabled_primary_still_says_it_cannot_run(qapp, sheet):  # noqa: F811
    """The accent is on the edge only: the label keeps the disabled ink and the fill the control's, not the
    accent fill of a primary that can run."""
    host, primary, _default = _disabled_pair(qapp)
    image = primary.grab().toImage()
    middle = image.pixelColor(image.width() // 2, 2)
    host.close()
    assert not _close(middle, QColor(sheet.Colors.accent)), "a disabled primary is filled with the accent"
