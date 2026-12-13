"""The Cell Browser's count label holds its whole text, and only its text, in the Controls sheet at any width.

The label reads ``Showing 2 / 2 cells`` over ``Tiles show the measured image (…)`` (the sentence
``review.domain.z_view.tiles_note`` words). In the sheet it is a caption of the band's form, and the page sets its text
after the form is built, so the sheet's nested layout kept the one line the label had: the page-render test measured it
26 px high where its text needed 78 on the iPhone Duo's unfolded screens.

The band is given a host of its own (``ControlBand.setForm(host=…)``, as the phone's sheet does) whose width the test
sets, so the label really is a different width in every case (asserted), unlike the minimal shell's window, which never
goes below 729 px. The page's real builder and the controller's own ``_update_count`` set the text.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

Z_BLOCK = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11))}
SHORT = "Showing 2 / 2 cells"

#: Host widths of the sheet: a narrow pane, an upright phone, the Duo's folded and unfolded pages.
WIDTHS = (200, 300, 432, 699, 939)


def _needed(label) -> int:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFontMetrics

    margins = label.contentsMargins()
    room = label.width() - margins.left() - margins.right()
    return QFontMetrics(label.font()).boundingRect(0, 0, room, 100_000, int(Qt.TextWordWrap), label.text()).height()


@pytest.fixture
def sheet(qtbot, mini_dataset):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.features.image_browser.cell_browser.tab_view import build_cell_browser_tab
    from tests._minimal_shell import load_dataset, minimal_shell
    from widgets.control_band import band_of

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, mini_dataset)
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    build_cell_browser_tab(ctx, frame)
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "z": Z_BLOCK}
    label = ctx.widgets.get("_cell_browser_count_label")
    host = QWidget()
    qtbot.addWidget(host)
    band_of(label).setForm(True, label_width=110, row_height=40, gap=8, host=host)     # the phone's Controls sheet
    return ctx, label, host


def _settle(qtbot, host, width):
    host.setFixedWidth(width)
    host.show()
    qtbot.wait(80)
    host.resize(width, 1)            # as short as its content allows: a host left tall hands its slack to the caption
    qtbot.wait(80)


@pytest.mark.parametrize("width", WIDTHS)
def test_the_z_note_is_held_whole_and_the_label_is_the_width_the_case_names(sheet, qtbot, width):
    from review.domain.z_view import tiles_note
    from review.features.image_browser.cell_browser import controller

    ctx, label, host = sheet
    _settle(qtbot, host, width)
    controller._update_count(ctx)
    qtbot.wait(120)
    assert tiles_note(Z_BLOCK, wells={}) in label.text()
    assert 0 < label.width() <= width, f"the label is {label.width()} px in a sheet {width} px wide"
    assert label.height() >= _needed(label), (
        f"wrapped text needs {_needed(label)}px, has {label.height()}px at a sheet {width}px wide (label {label.width()}px)")
    section = label.parentWidget()
    below = [c for c in section.children() if c is not label and getattr(c, "isVisible", lambda: False)()
             and c.objectName() != "ControlSheetSectionTitle"]
    assert below, "the section holds no row below the caption"
    first = min(below, key=lambda c: c.y())
    assert first.y() >= label.y() + label.height(), (
        f"the first row below the caption starts at {first.y()}, inside it (the caption ends at {label.y() + label.height()})")
    assert section.height() >= section.minimumSizeHint().height(), (
        f"the section is {section.height()} px tall where its content needs {section.minimumSizeHint().height()}")


def test_the_label_is_a_different_width_in_every_case(sheet, qtbot):
    ctx, label, host = sheet
    seen = []
    for width in WIDTHS:
        _settle(qtbot, host, width)
        seen.append(label.width())
    assert seen == sorted(set(seen)), f"the cases do not vary the label's width: {seen}"


def test_a_shorter_text_gives_its_height_back(sheet, qtbot):
    from review.features.image_browser.cell_browser import controller

    ctx, label, host = sheet
    _settle(qtbot, host, 300)
    one_line = label.fontMetrics().height()
    controller._update_count(ctx)
    qtbot.wait(120)
    tall = label.height()
    assert tall >= 2 * one_line
    label.setText("word " * 80)
    qtbot.wait(120)
    assert label.height() >= _needed(label) > tall
    label.setText(SHORT)
    qtbot.wait(150)
    assert label.height() == one_line, f"a one-line text keeps {label.height()} px (a line is {one_line})"


def test_a_wider_sheet_wraps_to_fewer_lines(sheet, qtbot):
    ctx, label, host = sheet
    label.setText("word " * 60)
    _settle(qtbot, host, 200)
    narrow = label.height()
    assert narrow >= _needed(label)
    _settle(qtbot, host, 939)
    qtbot.wait(150)
    assert label.height() < narrow, f"{label.height()} px in the wide sheet vs {narrow} px in the narrow one"
    assert label.height() >= _needed(label)


def test_giving_the_band_back_restores_the_caption(sheet, qtbot):
    """The band's own row has the caption as it was: its minimum height back, and no filter left on the label."""
    from widgets.control_band import band_of

    ctx, label, host = sheet
    band = band_of(label)
    _settle(qtbot, host, 300)
    label.setText("word " * 80)
    qtbot.wait(150)
    assert label.minimumHeight() > 30
    band.setForm(False)
    assert label.minimumHeight() == 0, f"the caption keeps a minimum of {label.minimumHeight()} px in the band's row"
    label.resize(120, 20)
    label.setText("word " * 80)
    qtbot.wait(100)
    assert label.minimumHeight() == 0, "the released filter went on setting the label's minimum height"
