"""Image Table's Controls sheet on a phone (UX review U17).

The sheet was the desk's builder poured into one column: the layout could be built only by dragging chips, which on a
phone's sheet is the gesture that scrolls it; every LUT channel stood its colormap, min, max, Auto and *per cell* one
above another; and the ON threshold's stepper and the zoom were turned into columns (``tests/test_phone_fit.py`` holds
those two). A chip now opens, when pressed, the moves a drop could make, and a LUT row is three parts, each kept on one line.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

pytest.importorskip("PySide6")

from review.features.image_browser.image_table import builder_view as B  # noqa: E402
from tests.test_image_table_builder_shelf import _fake_ctx  # noqa: E402


def _ctx():
    return _fake_ctx(wells=["A01", "A02"], channels=["gfp", "rfp"], timepoints=["T01", "T02"], fovs=["1", "2"])


def test_each_chip_offers_the_moves_its_drop_targets_accept():
    spec = B.builder_spec(_ctx())             # Well on the rows, Timepoint across, FOV fixed; GFP and RFP under Well
    assert B.chip_moves(spec, "well") == [("Move to Columns", "cols"), ("Move to Fixed", "fixed")]
    assert B.chip_moves(spec, "fov") == [("Move to Rows", "rows"), ("Move to Columns", "cols")]
    assert B.chip_moves(spec, "newchan:GFP") == [("Nest under Rows", "rows"), ("Nest under Columns", "cols")]
    assert B.chip_moves(spec, "chan:rows:0") == [("Move to Columns", "cols"), ("Back to Channels", "tray")]
    spec.cols.root = None                     # an axis with no root still takes a channel dropped on it
    assert B.chip_moves(spec, "newchan:GFP") == [("Nest under Rows", "rows"), ("Nest under Columns", "cols")]
    assert B.chip_moves(spec, "chan:rows:0") == [("Move to Columns", "cols"), ("Back to Channels", "tray")]
    # Each offer is a drop its target accepts.
    for tok in ("well", "fov", "newchan:GFP", "chan:rows:0"):
        for _label, zone in B.chip_moves(spec, tok):
            accepts = {"rows": B._accept_axis, "cols": B._accept_axis, "fixed": B._accept_fixed,
                       "tray": B._accept_tray}[zone]
            assert accepts(tok), (tok, zone)


def _press(qtbot, chip, monkeypatch, choose: str) -> list[str]:
    """Press *chip* as a thumb does (down and up, no drag) and pick *choose* from the menu it opens; the labels the
    menu offered."""
    offered: list[str] = []

    def pick(menu, _pos):
        offered.extend(a.text() for a in menu.actions())
        return next(a for a in menu.actions() if a.text() == choose)

    monkeypatch.setattr("widgets.menu_exec.exec_transient_menu", pick)
    qtbot.mouseClick(chip, Qt.LeftButton, pos=QPoint(4, 4))
    return offered


def test_pressing_a_tray_chip_nests_its_channel_under_the_axis_chosen(qtbot, monkeypatch):
    ctx = _ctx()
    spec = B.builder_spec(ctx)
    spec.rows.channels = []                   # GFP back in the tray: no channel nested anywhere
    monkeypatch.setattr(B, "_edit", lambda _ctx: None)
    chip = B._tray_chip(ctx, "GFP")
    qtbot.addWidget(chip)
    chip.show()
    offered = _press(qtbot, chip, monkeypatch, "Nest under Columns")
    assert offered == ["Nest under Rows", "Nest under Columns"]
    assert ([c.channel for c in spec.cols.channels], spec.rows.channels) == (["GFP"], [])


def test_pressing_a_root_chip_moves_it(qtbot, monkeypatch):
    ctx = _ctx()
    spec = B.builder_spec(ctx)
    monkeypatch.setattr(B, "_edit", lambda _ctx: None)
    pill = B._root_pill(ctx, spec, "rows", "well")
    qtbot.addWidget(pill)
    pill.show()
    _press(qtbot, pill, monkeypatch, "Move to Fixed")
    assert spec.rows.root is None and "well" in B._fixed_dims(spec)


def test_a_lut_row_is_three_lines_on_a_phone_not_one_per_item(qtbot, qapp):
    """Fitted to a phone's sheet at touch size, the row is three lines — the channel and its colormap, then min and
    max, then Auto and *per cell* — not one line per item."""
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QCheckBox, QToolButton

    from tests._touch_sizes import touch_sizes
    from ui.phone_fit import fit_content

    ctx = _ctx()
    spec = B.builder_spec(ctx)
    content = QWidget()
    qtbot.addWidget(content)
    QVBoxLayout(content).addWidget(B._lut_row(ctx, "GFP", [spec.rows.channels[0]]))
    content.show()
    with touch_sizes(qapp, QRect(0, 0, 432, 936), [content]):
        content.resize(380, 600)
        qapp.processEvents()
        fit_content(content, 380)
        content.layout().activate()
        qapp.processEvents()
        y = lambda w: w.mapTo(content, QPoint()).y()     # noqa: E731
        lo, hi = (e for e in content.findChildren(QLineEdit) if e.objectName() == "ITBLutEdit")
        auto = next(b for b in content.findChildren(QToolButton) if b.objectName() == "ITBLutFit")
        per_cell = next(b for b in content.findChildren(QCheckBox) if b.text() == "per cell")
        assert y(lo) == y(hi), (y(lo), y(hi))
        assert abs(y(auto) - y(per_cell)) < auto.height() and y(auto) > y(lo), (y(auto), y(per_cell), y(lo))


def test_a_fixed_one_digit_value_is_shown_three_characters_wide(qtbot):
    """A field of view's "1" sized the Fixed combo to 40 px, under a thumb on a phone."""
    from PySide6.QtWidgets import QComboBox

    ctx = _ctx()
    spec = B.builder_spec(ctx)
    body = QWidget()
    qtbot.addWidget(body)
    QVBoxLayout(body)
    B._rt(ctx).fixed_panel_body = body
    B._build_fixed(ctx, spec)
    combo = next(c for c in body.findChildren(QComboBox) if c.objectName() == "ITBCombo")
    assert combo.currentText() == "1"
    three = QComboBox()
    qtbot.addWidget(three)
    three.setObjectName("ITBCombo")
    three.addItems(["000"])
    assert combo.sizeHint().width() >= three.sizeHint().width(), (combo.sizeHint(), three.sizeHint())


def test_a_drag_or_a_release_off_the_chip_opens_no_menu(qtbot, monkeypatch):
    """Only a press let go on the chip, short of a drag, is a tap: a drag carries the chip as before, and a press let
    go off the chip is let go of."""
    ctx = _ctx()
    spec = B.builder_spec(ctx)
    opened: list = []
    monkeypatch.setattr("widgets.menu_exec.exec_transient_menu", lambda menu, _pos: opened.append(menu) or None)
    dragged: list = []
    monkeypatch.setattr(B.QDrag, "exec", lambda self, *_a: dragged.append(self) or Qt.IgnoreAction)
    pill = B._root_pill(ctx, spec, "rows", "well")
    qtbot.addWidget(pill)
    pill.show()
    qtbot.mousePress(pill, Qt.LeftButton, pos=QPoint(4, 4))
    qtbot.mouseMove(pill, QPoint(60, 4))
    qtbot.mouseRelease(pill, Qt.LeftButton, pos=QPoint(60, 4))
    assert (len(dragged), opened) == (1, [])
    qtbot.mousePress(pill, Qt.LeftButton, pos=QPoint(4, 4))
    qtbot.mouseRelease(pill, Qt.LeftButton, pos=QPoint(4, pill.height() + 40))
    assert opened == []
    qtbot.mouseClick(pill, Qt.LeftButton, pos=QPoint(4, 4))
    assert len(opened) == 1                       # and a tap on it still opens its menu
