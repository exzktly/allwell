"""Every Review page starts its text one inset in from its left edge (UX review U20).

Pages started their first line at 0, 12, 16 or 24 px, so the eye found a different margin on every page.
``theme.Metrics.page_inset`` is the one inset: the control band pads its row by it, and what sits under the band
starts where the band's text does. ``tests/_layout_checks.page_inset`` measures it on every page at the desk
(``tests/test_every_page_renders.py``); these hold the check itself and the shared sources it rests on.
"""

from __future__ import annotations

import pytest
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from core import phone_layout
from tests._layout_checks import page_inset
from ui import theme


@pytest.fixture
def window(qapp):
    """A window holding a stand-in for the Review centre (``CentreTabs``) with one page on it."""
    win = QWidget()
    win.resize(800, 600)
    lay = QVBoxLayout(win)
    lay.setContentsMargins(0, 0, 0, 0)
    notebook = QStackedWidget(win)
    notebook.setObjectName("CentreTabs")
    lay.addWidget(notebook)
    page = QWidget(notebook)
    notebook.addWidget(page)
    win.show()
    qapp.processEvents()
    yield win, page
    win.close()
    win.deleteLater()


def _place(qapp, page, widget, x):
    widget.move(x, 20)
    widget.resize(120, 24)
    widget.show()
    qapp.processEvents()


@pytest.mark.parametrize("x, found", [(0, True), (24, True), (theme.Metrics.page_inset, False)])
def test_the_check_measures_where_a_page_s_text_starts(qapp, window, x, found):
    win, page = window
    _place(qapp, page, QLabel("First line", page), x)
    findings = page_inset(win)
    assert bool(findings) is found, findings
    if found:
        assert f"content starts {x} px in, not {theme.Metrics.page_inset}" in findings[0].detail


def test_text_beside_a_picture_that_starts_the_page_is_not_a_margin(qapp, window):
    """Past ``PAGE_INSET_REACH`` the page's left is a canvas or a table, and the first text is no margin."""
    from tests._layout_checks import PAGE_INSET_REACH

    win, page = window
    _place(qapp, page, QPushButton("Resolve", page), PAGE_INSET_REACH + 1)
    assert page_inset(win) == []
    _place(qapp, page, QLabel("Frame", page), PAGE_INSET_REACH)
    assert page_inset(win), "an inset at the edge of the reach is still judged"


def test_a_label_s_own_margin_counts_as_where_its_text_starts(qapp, window):
    win, page = window
    label = QLabel("Note", page)
    label.setContentsMargins(theme.Metrics.page_inset, 0, 0, 0)
    _place(qapp, page, label, 0)
    assert page_inset(win) == []


def test_a_picture_is_not_a_line_of_text(qapp, window):
    """A thumbnail or an image label may run to the page's edge; the check reads only what carries text."""
    win, page = window
    picture = QLabel(page)
    picture.setPixmap(QPixmap(20, 20))
    _place(qapp, page, picture, 0)
    _place(qapp, page, QPushButton(page), 3)
    _place(qapp, page, QPushButton("Run", page), theme.Metrics.page_inset)
    assert page_inset(win) == []


def test_the_control_band_pads_its_row_by_the_page_inset(qapp):
    """The inset is defined by the band: what sits under it starts where the band's text does."""
    from widgets.control_band import ControlBand

    band = ControlBand()
    try:
        m = band.layout().contentsMargins()
        assert (m.left(), m.right()) == (theme.Metrics.page_inset, theme.Metrics.page_inset)
    finally:
        band.deleteLater()


def test_the_nanowell_status_line_is_inset_at_the_desk_and_not_in_the_phone_strip(qapp):
    """Lent to the phone's bottom strip the line is padded by the strip; at the desk it starts at the page inset."""
    from review.features.nanowell import _phone as nw_phone

    line = QWidget()
    try:
        assert not phone_layout.is_on()
        nw_phone.inset_status_line(line)
        assert line.contentsMargins().left() == theme.Metrics.page_inset
        phone_layout.set_on(True)
        assert line.contentsMargins().left() == 0
        phone_layout.set_on(False)
        assert line.contentsMargins().left() == theme.Metrics.page_inset
    finally:
        phone_layout.set_on(False)
        line.deleteLater()


def test_a_centred_line_sets_no_margin_but_the_same_line_left_aligned_does(qapp, window):
    """An empty state's message is centred across the page: its box starts where the page's padding puts it (16 px),
    and its text wherever centring does. Wrong implementation: skipping every label, which this keeps judging."""
    from PySide6.QtCore import Qt

    win, page = window
    label = QLabel("This dataset has no tracks", page)
    label.setAlignment(Qt.AlignCenter)
    _place(qapp, page, label, 16)
    assert page_inset(win) == []
    label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    qapp.processEvents()
    assert page_inset(win), "a left-aligned line 16 px in is a margin, and the wrong one"
