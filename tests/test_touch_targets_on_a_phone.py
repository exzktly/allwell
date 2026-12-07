"""Every control a thumb presses is at least the touch floor on a phone, in both directions (UX review U16).

The touch style sheet held every control's *height* to ``phone_layout.TOUCH_MIN_PT`` and left its width to its text,
so a one-glyph button — the phone's Share ⇪, the Inspector's ‹, a pencil, a swatch, a folder — was as narrow as its
glyph, 12–45 px. A spin box's arrows are half its height by construction, and a slider was as tall as its groove. Each
is measured here at phone size the way ``tests/_layout_checks.small_touch_targets`` measures every page of the tour.

The width floor is for buttons marked one glyph wide (``widgets.touch_glyph``) and no others: a style sheet's
``min-width`` is an explicit minimum, and on a labelled button it replaced the label's own minimum, so the phone's
bottom strip squeezed "Dimension reduction ▾" to 184 of its 199 px and ``ui.phone_fit`` stopped stacking rows of
segments it no longer saw overflow.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect, QSize
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QStyle, QStyleOptionSpinBox, QToolButton, QWidget

from tests._repo_scan import parse_source, python_sources, rel

PHONE = QRect(0, 0, 432, 936)


def _floor(unit: float) -> int:
    from core import phone_layout

    return round(phone_layout.TOUCH_MIN_PT * unit)


def _row(qtbot, *widgets) -> QWidget:
    host = QWidget()
    lay = QHBoxLayout(host)
    for w in widgets:
        lay.addWidget(w)
    qtbot.addWidget(host)
    host.show()
    return host


def _settle(qapp, host) -> None:
    host.adjustSize()
    qapp.processEvents()


def _up_arrow(box) -> QRect:
    option = QStyleOptionSpinBox()
    box.initStyleOption(option)
    return box.style().subControlRect(QStyle.CC_SpinBox, option, QStyle.SC_SpinBoxUp, box)


def _one_glyph_buttons():
    from ui import buttons
    from widgets.color_mark import ColorButton
    from widgets.icon_button import IconButton
    from widgets.inspector import Inspector
    from widgets.overflow_row import OverflowRow
    from widgets.path_field import PathField

    x = buttons.tool_button()
    buttons.set_icon(x, "x")                        # an icon in place of text: one glyph, through the shared helper
    # The hand-built ones come off the widgets that build them, kept alive by the module-level list.
    owners = [Inspector(), OverflowRow(None), PathField("Folder", pick=lambda *_a: None)]
    _OWNERS[:] = owners
    found = {"x": x, "pencil": IconButton("pencil"), "swatch": ColorButton(size=QSize(20, 20)),
             "back": owners[0].back_button, "more": owners[1].more, "folder": owners[2]._browse_btn}
    for b in found.values():
        b.setVisible(True)
    return found


_OWNERS: list = []


def test_a_one_glyph_button_is_a_thumb_wide_on_a_phone(qtbot, qapp):
    from tests._touch_sizes import touch_sizes

    found = _one_glyph_buttons()
    host = _row(qtbot, *found.values())
    with touch_sizes(qapp, PHONE, [host]) as unit:
        _settle(qapp, host)
        floor = _floor(unit)
        narrow = {name: b.width() for name, b in found.items() if b.width() < floor}
        assert not narrow, f"under the {floor} px floor: {narrow}"
        # A floor, not a padding: the outer width is the floor, not the floor plus the padding round the contents.
        assert found["swatch"].width() == floor, found["swatch"].width()


def test_a_labelled_button_keeps_its_own_minimum_on_a_phone(qtbot, qapp):
    """No explicit minimum width reaches a button with a label: its label's minimum is what a layout reads."""
    from tests._touch_sizes import touch_sizes
    from ui import buttons

    page, push = buttons.tool_button(), QPushButton("Dimension reduction")
    page.setText("Dimension reduction ▾")
    host = _row(qtbot, page, push)
    with touch_sizes(qapp, PHONE, [host]):
        _settle(qapp, host)
        assert (page.minimumWidth(), push.minimumWidth()) == (0, 0)


def test_the_desk_keeps_its_narrow_buttons(qtbot, qapp):
    from ui import theme

    qapp.setStyleSheet(theme.qss())
    back = QToolButton()
    back.setText("‹")
    host = _row(qtbot, back)
    _settle(qapp, host)
    assert back.width() < 40, back.width()          # the floor is phone layout's only


def test_a_spin_box_is_typed_into_on_a_phone_and_keeps_its_arrows_at_the_desk(qtbot, qapp):
    from tests._touch_sizes import touch_sizes
    from ui import theme
    from widgets.spin_box import DoubleSpinBox, SpinBox

    qapp.setStyleSheet(theme.qss())
    boxes = [SpinBox(), DoubleSpinBox()]
    host = _row(qtbot, *boxes)
    _settle(qapp, host)
    assert all(_up_arrow(b).width() > 0 for b in boxes)
    with touch_sizes(qapp, PHONE, [host]) as unit:
        _settle(qapp, host)
        assert [_up_arrow(b).width() for b in boxes] == [0, 0]
        assert all(b.width() >= _floor(unit) and b.height() >= _floor(unit) for b in boxes), [b.size() for b in boxes]


def test_a_slider_is_a_thumb_tall_on_a_phone(qtbot, qapp):
    from PySide6.QtCore import Qt

    from tests._touch_sizes import touch_sizes
    from widgets.styled_slider import StyledSlider

    slider = StyledSlider(Qt.Horizontal)
    host = _row(qtbot, slider)
    with touch_sizes(qapp, PHONE, [host]) as unit:
        _settle(qapp, host)
        assert slider.height() >= _floor(unit), slider.height()


def _findings(window):
    from tests._layout_checks import small_touch_targets

    return [f for f in small_touch_targets(window)]


def test_the_check_names_a_control_under_the_floor_and_passes_one_at_it(qtbot, qapp):
    """The tour's check bites: a button pinned under the floor is reported, by its size; one at the floor is not."""
    from tests._touch_sizes import touch_sizes

    small, fine = QToolButton(), QToolButton()
    small.setText("×")
    fine.setText("Fine")
    host = _row(qtbot, small, fine)
    with touch_sizes(qapp, PHONE, [host]) as unit:
        small.setFixedSize(20, _floor(unit))
        fine.setFixedSize(_floor(unit), _floor(unit))
        _settle(qapp, host)
        found = _findings(host)
    assert [(f[1], f[2]) for f in found] == [("QToolButton", f"20 px wide (floor {_floor(unit)} px): '×'")], found


@pytest.mark.parametrize("reason,reported", [("sideways bar", False), ("", True)])
def test_a_control_below_the_floor_on_purpose_passes_only_with_its_reason(qtbot, qapp, reason, reported):
    """``phone_layout.BELOW_TOUCH_FLOOR`` with a reason exempts a control; an empty one exempts nothing."""
    from core import phone_layout
    from tests._touch_sizes import touch_sizes

    small = QToolButton()
    small.setText("☰")
    host = _row(qtbot, small)
    with touch_sizes(qapp, PHONE, [host]) as unit:
        small.setFixedSize(20, _floor(unit))
        small.setProperty(phone_layout.BELOW_TOUCH_FLOOR, reason)
        _settle(qapp, host)
        found = _findings(host)
    assert [f[1] for f in found] == (["QToolButton"] if reported else []), found


def test_a_wrapped_check_box_is_its_row_s_size(qtbot, qapp):
    """A wrapped check box's label toggles it, so its narrow indicator is not reported."""
    from tests._touch_sizes import touch_sizes
    from widgets.wrap_checkbox import WrapCheckBox

    box = WrapCheckBox("Exclude from analysis")
    host = _row(qtbot, box)
    with touch_sizes(qapp, PHONE, [host]):
        _settle(qapp, host)
        assert _findings(host) == []


@pytest.mark.parametrize("arrows", [True, False])
def test_the_check_reads_a_spin_box_s_arrows_as_its_style_lays_them_out(qtbot, qapp, arrows):
    from tests._touch_sizes import touch_sizes
    from widgets.spin_box import SpinBox

    box = SpinBox()
    host = _row(qtbot, box)
    with touch_sizes(qapp, PHONE, [host]):
        if arrows:                                   # the desk's arrows, put back on a phone
            box.setStyleSheet("QSpinBox::up-button, QSpinBox::down-button { width: 14px; }")
        _settle(qapp, host)
        kinds = [f[2] for f in _findings(host)]
    assert bool(kinds) is arrows and all(k.startswith("arrows ") for k in kinds), kinds


def test_a_one_character_field_is_a_thumb_wide_on_a_phone(qtbot, qapp):
    """The filename schema's separator box is held to the width of one character at the desk; on a phone the touch
    floor is its minimum. Only a marked field: on polish a style sheet's minimum replaces one set in code, so a floor
    on every line edit took a 160 px field down to the floor."""
    from PySide6.QtWidgets import QLineEdit

    from tests._touch_sizes import touch_sizes
    from widgets.spin_box import SpinBox

    from widgets.schema_picker import SchemaPicker

    picker = SchemaPicker()
    sep, wide, box = picker._sep_edit, QLineEdit(), SpinBox()
    wide.setMinimumWidth(160)                       # a field a builder sized: the floor must not take it down
    host = _row(qtbot, picker, wide, box)
    with touch_sizes(qapp, PHONE, [host]) as unit:
        _settle(qapp, host)
        assert sep.width() == _floor(unit), sep.width()
        assert (wide.minimumWidth(), box.lineEdit().minimumWidth()) == (160, 0)


def test_a_lut_s_name_is_not_squeezed_under_its_buttons(qtbot, qapp):
    """The LUT trigger is a push button with no text of its own, so its minimum was its empty label's: a row short of
    room squeezed "viridis" to 20 of its 64 px under the reverse and reset buttons. Its minimum is its layout's."""
    from tests._touch_sizes import touch_sizes
    from widgets.lut_selector import LutSelector

    lut = LutSelector(lut="viridis")
    host = _row(qtbot, lut)
    with touch_sizes(qapp, PHONE, [host]):
        host.resize(10, 60)
        qapp.processEvents()
        name = lut._trigger_name
        assert name.width() >= name.sizeHint().width(), (name.width(), name.sizeHint().width())


def test_a_width_fixed_in_code_survives_a_round_trip_to_a_phone(qtbot, qapp):
    """The touch floor's ``min-width`` replaces a marked widget's code-set minimum, and Qt resets it to 0 when the
    rule goes: the separator field fixed at 30 px and a 14 px color dot came back from phone layout free to be
    squeezed. ``phone_shell.remember_code_minimums`` / ``restore_code_minimums`` give the widths back."""
    from tests._touch_sizes import touch_sizes
    from ui import theme
    from widgets.color_mark import ColorButton
    from widgets.schema_picker import SchemaPicker

    qapp.setStyleSheet(theme.qss())
    picker, dot = SchemaPicker(), ColorButton(size=QSize(14, 14))
    host = _row(qtbot, picker, dot)
    _settle(qapp, host)
    sep = picker._sep_edit
    desk = [(w.minimumWidth(), w.maximumWidth()) for w in (sep, dot)]
    with touch_sizes(qapp, PHONE, [host]) as unit:
        _settle(qapp, host)
        assert dot.width() == _floor(unit)
    _settle(qapp, host)
    assert [(w.minimumWidth(), w.maximumWidth()) for w in (sep, dot)] == desk, desk


def _duo() -> QRect:
    from tests._screens import SCREENS

    return SCREENS["phone-duo-upright"]


def test_image_table_s_own_rules_leave_the_touch_floor_to_the_touch_sheet(qtbot, qapp):
    """The shelf's sheet named its combos, LUT fields and × by object name, which outranks the touch sheet's rules on
    the bare classes whatever their order: on the iPhone Duo's Controls panel, which no rule of the drawer's own
    outranks, they were 35, 34 and 61 px under a 66 px floor."""
    from review.features.image_browser.image_table import builder_view as B
    from tests._touch_sizes import touch_sizes
    from tests.test_image_table_on_a_phone import _ctx

    ctx = _ctx()
    spec = B.builder_spec(ctx)
    row = B._lut_row(ctx, "GFP", [spec.rows.channels[0]])
    x = B._x_btn("Remove", lambda: None)
    host = _row(qtbot, row, x)
    with touch_sizes(qapp, _duo(), [host]) as unit:
        _settle(qapp, host)
        floor = _floor(unit) - 1
        sizes = {w.objectName(): (w.width(), w.height()) for w in (*host.findChildren(QWidget), x)
                 if w.objectName() in ("ITBCombo", "ITBLutEdit", "ITBX")}
    assert sorted(sizes) == ["ITBCombo", "ITBLutEdit", "ITBX"], sizes
    assert all(h >= floor for _w, h in sizes.values()), (floor, sizes)
    assert sizes["ITBX"][0] >= floor, (floor, sizes)


def test_a_spec_s_desk_ceiling_never_holds_a_control_under_the_touch_floor(qtbot, qapp):
    """``ControlSpec.max_width`` is a desk ceiling in desk pixels. Playground's Auto (``LUT_AUTO_W``) and its
    threshold fields (70) kept it on the Duo, where the floor is 66 px: 54 and 56 px wide, the "auto" placeholder
    clipped. It is scaled with the type now and never under the floor; back at the desk it is the desk's again."""
    from ui import theme
    from ui.controls import spec as k
    from ui.controls.build import build_control
    from tests._touch_sizes import touch_sizes

    field, _adapter = build_control(k.ControlSpec(id="f", kind=k.TEXT, label="F", place=k.card("C"), bind="x.f", placeholder="auto",
                                                  max_width=40), None)
    host = _row(qtbot, field)
    assert field.maximumWidth() == 40
    with touch_sizes(qapp, _duo(), [field]) as unit:
        _settle(qapp, host)
        assert field.maximumWidth() == max(round(40 * theme.ui_scale()), _floor(unit)), field.maximumWidth()
        assert field.width() >= _floor(unit) - 1, field.width()
    assert field.maximumWidth() == 40


def _ceiling_field(max_width: int = 40):
    from ui.controls import spec as k
    from ui.controls.build import build_control

    field, _adapter = build_control(k.ControlSpec(id="f", kind=k.TEXT, label="F", place=k.card("C"), bind="x.f",
                                                  max_width=max_width), None)
    return field


def test_a_width_measured_in_the_current_type_is_not_scaled_again(qtbot, qapp):
    """Batch Export's axis-limit fields carry a spec ceiling measured in the type in force *and* a width
    ``ui.metrics`` holds. Built in phone layout the ceiling is a phone measurement, which the rescale back to the desk
    puts on the field as if it were the desk's (the review measured 134 px stored for an 82 px field). The held width
    is re-fixed at its measure after the pass, so the field still matches the caption column it aligns with: this pins
    that end state, which a change to either half's order could break."""
    from ui import metrics, phone_shell

    field = _ceiling_field(max_width=200)           # a width measured in a phone's type, wider than the desk's
    metrics.hold_chars_width(field, 6)
    host = _row(qtbot, field)
    _settle(qapp, host)
    held = metrics.chars_width(field, 6)
    phone_shell.rescale_widgets(1.7, 1.0, [field])  # back at the desk
    _settle(qapp, host)
    assert field.maximumWidth() == field.minimumWidth() == held, (field.minimumWidth(), field.maximumWidth(), held)


def test_a_ceiling_the_controls_sheet_lifted_stays_lifted_and_comes_back_at_the_scale_in_force(qtbot, qapp):
    """The Controls sheet's form lifts a field's ceiling so every control spans the column. A turn of the phone or a
    new text size rescales with the sheet still open: that put the ceiling back on a field in the form (MAX to 68 px).
    And the form gives the ceiling back, on leaving, at the scale then in force rather than the one it captured."""
    from ui import theme
    from tests._touch_sizes import touch_sizes
    from widgets.control_band_form import BandForm

    field = _ceiling_field()
    host = QWidget()
    qtbot.addWidget(host)
    form = BandForm(host, [field], [], label_width=80, row_height=40, gap=4)
    host.show()
    lifted = field.maximumWidth()
    assert lifted > 10_000, lifted
    with touch_sizes(qapp, _duo(), [field]) as unit:
        _settle(qapp, host)
        assert field.maximumWidth() == lifted                    # still the column's, in the form
        form.undo()
        assert field.maximumWidth() == theme.desk_ceiling(40) >= _floor(unit), field.maximumWidth()


def test_no_code_puts_a_spec_s_ceiling_on_its_widget_by_hand():
    """``ui.controls.build`` gives a spec's ``max_width`` to its widget as a desk ceiling (``theme.hold_desk_ceiling``).
    The Cell Gating optimizer set it again raw after building, so a field built in phone layout was held at the
    desk's 64 px under the Duo's 66 px floor until the next rescale."""
    import ast

    found = []
    for path in python_sources():
        for node in ast.walk(parse_source(path)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("setMaximumWidth", "setFixedWidth")
                    and any(isinstance(a, ast.Attribute) and a.attr == "max_width" for a in node.args)):
                found.append(f"{rel(path)}:{node.lineno}")
    assert found == [], found
