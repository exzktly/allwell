"""An inspector page's rows are the design's inspector rows (``_Docs/design/surfaces_mockup.html``, the phone sheet, and
``design_language_mockup.html``), measured through real page builders and pressed open as a user opens them.

What each case holds:

* **Rows** — a row is its caption on the left and its control on the right, on one line, and a pop-up takes the width
  its row gives it, never its longest entry's (Scatter's Axes pickers held a phone's sheet 838 px wide).
* **Switches** — a single on/off setting in an inspector row is a switch on the right of its caption, the binding unchanged;
  in a form card or a dialog it stays a check box.
* **Check rows** — a list of several on/off items is rows, each its label on the left and a small check box on the right,
  under All / None.
* **Page rows** — a row that opens a page is a list row on an inspector page and in the phone sheet's Data form: no button
  face, its value on the right, then ›, the whole row pressable.

Name the wrong implementation that still passes (CLAUDE.md §7.8): a page whose row did not open measures nothing, so
each case asserts the press opened its page; a check that only asked for a widget's type would pass a switch drawn
with its track on the left, so the switch's track is located against the row's right edge; a check that asked whether
a box is "somewhere" would pass a left-hand check box, so the indicator's rectangle is measured.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton, QApplication, QCheckBox, QComboBox, QLabel, QStyle, QStyleOptionButton, QVBoxLayout, QWidget,
)


def _settle() -> None:
    for _ in range(3):
        QApplication.processEvents()


def _row_of(widget: QWidget) -> QWidget:
    """The inspector row *widget* sits in."""
    node = widget.parentWidget()
    while node is not None and node.objectName() != "InspectorRow":
        node = node.parentWidget()
    assert node is not None, f"{widget!r} is in no inspector row"
    return node


def _box(widget: QWidget, row: QWidget):
    """*widget*'s rectangle in *row*'s coordinates."""
    top_left = widget.mapTo(row, QPoint(0, 0))
    return top_left.x(), top_left.y(), top_left.x() + widget.width(), top_left.y() + widget.height()


def _press_row(ctx, title: str):
    """Press the band's row that opens page *title*, as a user does; returns the open page's content."""
    from review.core import inspector_panels, inspector_service

    rows = [b for b in ctx.window.findChildren(QAbstractButton)
            if (p := inspector_panels.panel_of(b)) is not None and p.title == title]
    assert rows, f"no row opens {title!r}"
    panel = inspector_panels.panel_of(rows[0])
    if panel.root:
        inspector_panels.press(rows[0])
        content = panel.content
    else:
        assert inspector_panels.press(rows[0]), f"pressing {title!r} opened no page"
        content = panel.content
    _settle()
    assert inspector_service.inspector(ctx).holds(content) or content.isVisible(), f"{title!r} is not on show"
    return content


# ── caption left, control right, never wider than the row ───────────────

_LONG_ENTRY = "A property whose name is far longer than any row of a phone's sheet has room for"


def test_scatter_axes_rows_put_each_caption_beside_a_picker_that_never_takes_its_longest_entry_s_width(
        qtbot, mini_dataset):
    """Scatter ▸ Axes, pressed open: each picker is in an inspector row, its caption on the same line to its left, its
    right edge inside the row; and a picker asks for less than its longest entry's width (the row gives it what there
    is, and its list shows the entries whole).

    The edit that breaks it: in ``ui/controls/build.fit_to_row`` drop ``setSizeAdjustPolicy`` (a picker then asks for
    its longest entry), or put the Axes page back on its ``LabelledField`` host (no ``InspectorRow``)."""
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Scatter Plot", mini_dataset)
    content = _press_row(ctx, "Axes")
    combos = [c for c in content.findChildren(QComboBox) if c.property("specId") and c.isVisible()]
    assert len(combos) == 4, [c.property("specId") for c in combos]
    for combo in combos:
        row = _row_of(combo)
        left, top, right, bottom = _box(combo, row)
        assert 0 <= left and right <= row.width(), (combo.property("specId"), left, right, row.width())
        captions = [lab for lab in row.findChildren(QLabel) if lab.isVisible() and lab.text()]
        assert len(captions) == 1, [lab.text() for lab in captions]
        c_left, c_top, c_right, c_bottom = _box(captions[0], row)
        assert c_right <= left, f"{captions[0].text()!r} is not left of its picker"
        assert abs((c_top + c_bottom) - (top + bottom)) <= 4, f"{captions[0].text()!r} is not on its picker's line"
        assert combo.sizeAdjustPolicy() == QComboBox.AdjustToMinimumContentsLengthWithIcon, combo.property("specId")
        asked = combo.minimumSizeHint().width()
        combo.addItem(_LONG_ENTRY)                  # an entry longer than any row has room for
        assert combo.minimumSizeHint().width() == asked < combo.fontMetrics().horizontalAdvance(_LONG_ENTRY), (
            f"{combo.property('specId')} asks for its longest entry's width")
        combo.removeItem(combo.count() - 1)
    # One edge for the page's pickers, whatever their captions' lengths.
    assert len({_box(c, _row_of(c))[0] for c in combos}) == 1


def test_a_long_caption_is_cut_short_on_one_line_and_says_itself_in_its_tooltip(qapp):
    """A caption longer than its share of the row stays one line, cut short, the whole text its tooltip, and the row
    asks for no more than a narrow page has. The edit that breaks it: make the caption a plain
    ``text_roles.field_label`` (its minimum width is its whole text, so the page cannot be narrower than the caption)."""
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import ColumnRows, render_rows
    from ui.controls.spec import ControlSpec, Option

    caption = "A caption far longer than the room a narrow phone row leaves it"
    spec = ControlSpec(id="m", kind=k.CHOICE, label=caption, place=k.data("S"), bind="p.m",
                       options=(Option("a", "An entry of a good length as well"),))
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.setContentsMargins(0, 0, 0, 0)
    rows = render_rows(ColumnRows(page, lay), [spec], Binder(MappingStore({"p.m": "a"})))
    label = rows["m"].label
    whole = label.fontMetrics().horizontalAdvance(caption)
    page.resize(whole, 200)                      # the caption's share of this row is two fifths of its text
    page.show()
    _settle()
    assert page.minimumSizeHint().width() < whole
    assert label.width() < whole, "the caption was given its whole width"
    assert label.text() == caption and label.toolTip() == caption and not label.wordWrap()
    assert label.height() < 2 * label.fontMetrics().height()
    page.close()


# ── a single on/off setting is a switch, on the right of its caption ─────

def test_a_checkbox_on_an_inspector_page_is_a_switch_whose_track_is_at_the_row_s_right_edge(qtbot, mini_dataset):
    """Cell Browser's Appearance page (Boundaries, Spot counts: check-box specs), opened by its row: each is a
    ``ToggleSwitch`` reading its caption on the left, its track at the right edge of a row it fills, and bound as before
    (a press reaches the staged state).

    The edit that breaks it: in ``ui/controls/build.build_control`` build ``QCheckBox`` for every CHECKBOX
    (``kind == k.CHECKBOX and not inspector_row`` → ``kind == k.CHECKBOX``), or drop ``trailing=inspector_row``."""
    from tests._minimal_shell import build_page
    from widgets.toggle_switch import ToggleSwitch

    ctx, _window, _frame, _bands = build_page(qtbot, "Cell Browser", mini_dataset)
    _press_row(ctx, "Display")
    st = ctx.runtime.cell_browser.state
    for name, text in (("_cell_browser_boundary_cb", "Boundaries"), ("_cell_browser_label_spot_cb", "Spot counts")):
        switch = ctx.widgets.get(name)
        assert isinstance(switch, ToggleSwitch) and switch.text() == text, (name, type(switch).__name__)
        row = _row_of(switch)
        left, _top, right, _bottom = _box(switch, row)
        assert (left, right) == (0, row.width()), f"{text!r} does not fill its row"
        track = switch.trackRect()
        assert switch.width() - track.right() <= track.height(), f"{text!r}'s track is not at the right edge"
        assert switch.fontMetrics().horizontalAdvance(text) < track.left(), f"{text!r}'s text is not left of its track"
    before = st.want_boundaries
    boundaries = ctx.widgets.get("_cell_browser_boundary_cb")
    qtbot.mouseClick(boundaries, Qt.LeftButton, pos=QPoint(boundaries.width() // 4, boundaries.height() // 2))
    assert st.want_boundaries is (not before), "a press on the switch's row did not reach the state"


def test_a_checkbox_in_a_form_stays_a_checkbox_and_one_in_the_phone_sheet_is_a_switch(qtbot):
    """The same check-box spec is a check box in a form card and in a band, and a switch in the phone sheet's copy of
    the band's row (``ui/controls/sheet.rebuild_for_sheet``) and on an inspector page ("checkbox in a form, switch in
    an inspector row"). The edit that breaks it: drop ``inspector_row=True`` from ``rebuild_for_sheet``."""
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import ColumnRows, render_band, render_form, render_rows
    from ui.controls.sheet import rebuild_for_sheet
    from ui.controls.spec import ControlSpec
    from widgets.control_band import ControlBand
    from widgets.form_grid import FormGrid
    from widgets.toggle_switch import ToggleSwitch

    def spec(home):
        return ControlSpec(id="c", kind=k.CHECKBOX, label="Fixed cohort", place=home, bind="p.c")

    store = MappingStore({"p.c": True})
    form = FormGrid()
    qtbot.addWidget(form)
    in_form = render_form(form, [spec(k.card("Plot"))], Binder(store))["c"].widget
    assert isinstance(in_form, QCheckBox) and not isinstance(in_form, ToggleSwitch)
    band = ControlBand()
    qtbot.addWidget(band)
    in_band = render_band(band, [spec(k.band())], Binder(store))["c"].widget
    assert not isinstance(in_band, ToggleSwitch)
    item = next(w for w in band.findChildren(QCheckBox))
    sheet, label = rebuild_for_sheet(item)
    assert isinstance(sheet, ToggleSwitch) and sheet.isTrailing() and label == ""
    page = QWidget()
    qtbot.addWidget(page)
    binder = Binder(store)
    on_page = render_rows(ColumnRows(page, QVBoxLayout(page)), [spec(k.data("Cohort"))], binder)["c"].widget
    binder.refresh()
    assert isinstance(on_page, ToggleSwitch) and on_page.isTrailing() and on_page.isChecked()
    on_page.setChecked(False)                       # the user's press: written as the check box's was
    assert store.values["p.c"] is False


# ── a list of on/off items is check rows under All / None ───────────────

def _indicator_rect(box: QCheckBox):
    """Where *box* draws its check box: its own answer when it places it, else the style's."""
    if hasattr(box, "indicatorRect"):
        return box.indicatorRect()
    opt = QStyleOptionButton()
    box.initStyleOption(opt)
    return box.style().subElementRect(QStyle.SE_CheckBoxIndicator, opt, box)


def test_correlation_features_are_check_rows_with_the_box_on_the_right_under_all_and_none(qtbot, mini_dataset):
    """Multivariate ▸ Features, opened by its row: every feature is a row whose box is at the row's right edge and
    whose label starts at its left, the rows under the All / None pair; ticking All reaches the page's state.

    The edit that breaks it: build ``QCheckBox`` rather than ``CheckRow`` in ``widgets/multi_select.MultiSelect.setItems``
    (its box is then at the left)."""
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Multivariate", mini_dataset)
    content = _press_row(ctx, "Features")
    picker = content.findChild(QWidget, "MvFeatureList")
    assert picker is not None
    boxes = [b for b in picker.boxes() if b.isVisible()]
    assert len(boxes) >= 2
    for box in boxes:
        ind = _indicator_rect(box)
        assert ind.right() >= box.width() - ind.width() - 2, f"{box.text()!r}'s box is not at the right"
        assert box.mapTo(picker, QPoint(0, 0)).x() == 0
        assert box.width() == picker.width(), f"{box.text()!r} does not fill the list's width"
        assert picker.all_button.mapTo(picker, QPoint(0, 0)).y() < box.mapTo(picker, QPoint(0, 0)).y()
    picker.all_button.click()
    assert all(b.isChecked() for b in boxes if b.isEnabled()) and any(b.isEnabled() for b in boxes)


def test_a_group_of_checkbox_specs_on_an_inspector_page_is_a_check_list_whose_all_writes_each(qtbot):
    """A group made only of check boxes is one list (``render_check_list``): All / None over a row per spec, each row
    bound as its check box; All writes each that can change and leaves a greyed one as it was. The edit that breaks
    it: drop the check-list branch at the top of ``render_rows`` (each becomes a switch of its own)."""
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import ColumnRows, render_rows
    from ui.controls.spec import ControlSpec
    from widgets.check_row import CheckList, CheckRow

    store = MappingStore({"l.a": False, "l.b": True, "l.c": False})
    specs = [ControlSpec(id=key, kind=k.CHECKBOX, label=name, place=k.data("Layers", "layers"), bind=f"l.{key}",
                         **({"disabled": lambda s: "Not on this frame"} if key == "c" else {}))
             for key, name in (("a", "Cells"), ("b", "Nuclei"), ("c", "Anchors"))]
    page = QWidget()
    qtbot.addWidget(page)
    binder = Binder(store)
    built = render_rows(ColumnRows(page, QVBoxLayout(page)), specs, binder)
    binder.refresh()
    rows = [built[key].widget for key in "abc"]
    assert all(type(r) is CheckRow for r in rows)
    lists = page.findChildren(CheckList)
    assert len(lists) == 1 and lists[0].rows() == rows
    assert [r.isChecked() for r in rows] == [False, True, False]
    lists[0].all_button.click()
    assert store.values == {"l.a": True, "l.b": True, "l.c": False}
    assert store.writes == [("l.a", True)]
    lists[0].none_button.click()
    assert store.values == {"l.a": False, "l.b": False, "l.c": False}


# ── a row that opens a page is a list row ─────────────────────────────────

def _draws_a_button_edge(button: QAbstractButton) -> bool:
    """Whether *button* draws a button's box: half way down, its outermost pixel on the right differs from the pixel
    three in from it — a box's edge line against its face. A list row draws nothing there (its hover fill and its
    hairline are the only things it paints besides its text, and the › sits further in). Measured against the pixel
    beside it rather than a theme colour: the minimal shell's unstyled button draws Qt's own edge, never
    ``Colors.button_edge``, and a test reading that colour saw no box on a plain button either."""
    image = button.grab().toImage()
    middle, right = image.height() // 2, image.width() - 1
    return image.pixelColor(right, middle).rgba() != image.pixelColor(right - 3, middle).rgba()


def test_a_row_that_opens_a_page_on_an_inspector_page_is_a_list_row_with_no_button_face(qtbot, mini_dataset):
    """Cell Browser's Appearance page holds *Brightness ›*, a row that opens a page: it fills the page's width, reads
    its title (the text the page set stays whole), draws no button box, and pressing it opens its page.

    The edit that breaks it: drop ``make_list_row(button)`` from ``inspector_panels.as_display_row`` (the row is a
    button again, its edge drawn in the button edge's colour)."""
    from review.core import inspector_panels, inspector_service
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Cell Browser", mini_dataset)
    content = _press_row(ctx, "Display")
    row = ctx.widgets.get("_cell_browser_lut_btn")
    assert row.isVisible() and row.parentWidget() is content
    assert row.width() == content.width()
    assert row.text().startswith("Brightness")
    assert not _draws_a_button_edge(row), "the row draws a button's box"
    assert inspector_panels.press(row)
    assert inspector_service.is_showing(ctx, inspector_panels.panel_of(row).content)


def test_a_row_that_opens_a_page_in_the_phone_sheet_is_pressed_by_its_label(qtbot, mini_dataset):
    """Bar Plots' band laid out as the phone sheet's Data form: *Statistics* is a row whose title is in the label
    column and whose button draws its value and › with no box; a press on the label opens the page.

    The edit that breaks it: drop the ``_PressThrough`` filter in ``widgets/control_band_form.BandForm._add_scope``
    (a press on the label does nothing), or the ``make_list_row`` call in ``_label_from_button`` (a box again)."""
    from PySide6.QtTest import QTest

    from review.core import inspector_panels, inspector_service
    from tests._minimal_shell import build_page
    from ui.controls.sheet import rebuild_for_sheet

    ctx, _window, _frame, bands = build_page(qtbot, "Bar Plots", mini_dataset)
    band = bands[0]
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(400, 600)
    band.setForm(True, label_width=104, row_height=40, gap=8, rebuild=rebuild_for_sheet, host=host)
    host.show()
    _settle()
    # The band's caption group (``widgets.control_band.SummaryGroup``) holds a summary's button and hands it over as
    # its face, as the form reads it.
    faces = [(row, item.faceButton() if callable(getattr(item, "faceButton", None)) else item)
             for row, item in band.form().rows("Data")]
    found = [(row, item) for row, item in faces
             if isinstance(item, QAbstractButton) and inspector_panels.panel_of(item) is not None
             and inspector_panels.panel_of(item).title == "Statistics"]
    assert found, "no Statistics row in the form"
    row, button = found[0]
    label = next(lab for lab in row.findChildren(QLabel) if lab.parentWidget() is row and lab.isVisible())
    assert label.text() == "Statistics"
    assert not _draws_a_button_edge(button), "the row's value draws a button's box"
    QTest.mouseClick(label, Qt.LeftButton, pos=label.rect().center())
    _settle()
    assert inspector_service.is_showing(ctx, inspector_panels.panel_of(button).content), "pressing the label did nothing"
    band.setForm(False)


def test_a_page_row_spec_on_an_inspector_page_is_a_list_row_with_no_button_face(qtbot):
    """A ``PAGE_ROW`` spec rendered onto an inspector page (``render_rows`` into ``ColumnRows``) is the design's list
    row too, not only a button a page shaped with ``as_display_row``: it fills its row, reads its title, and draws no
    box. The edit that breaks it: drop ``make_list_row(w, hairline=False)`` from ``build_control``'s PAGE_ROW branch."""
    from PySide6.QtWidgets import QVBoxLayout

    from ui import theme
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import ColumnRows, render_rows
    from ui.controls.spec import ControlSpec

    spec = ControlSpec(id="range", kind=k.PAGE_ROW, label="Display range", place=k.appearance("Pictures"),
                       on_press=lambda _s: None, summary=lambda _s: "Auto")
    host = QWidget()
    qtbot.addWidget(host)
    host.setStyleSheet(theme.qss())
    column = QVBoxLayout(host)
    binder = Binder(MappingStore({}))
    render_rows(ColumnRows(host, column), [spec], binder)
    binder.refresh()
    host.resize(400, 120)
    host.show()
    _settle()
    (button,) = [b for b in host.findChildren(QAbstractButton) if b.property("specId") == "range"]
    assert button.width() >= host.width() - 2 * column.contentsMargins().left() - 2
    assert button.hasFocus(), "the only control of a shown window has the focus"
    button.clearFocus()                      # a focused row draws its focus edge, which is not a box
    _settle()
    assert not _draws_a_button_edge(button), "the page row draws a button's box"


@pytest.mark.parametrize("pixels", range(11, 27))
def test_a_list_row_s_caption_given_room_is_drawn_whole(qapp, pixels):
    """A list row's caption with room to spare is drawn whole at every font size. Measured in whole pixels rounded
    down (``QFontMetrics.horizontalAdvance``) and elided against its fractional width, a caption given exactly its own
    width was always cut short: Nanowells ▸ Array ▸ Appearance read *Laye…* in a 406 px row on an upright phone. The
    edit that breaks it: ``text_width`` back to ``QFontMetrics(font).horizontalAdvance(text)``."""
    from PySide6.QtGui import QFont

    from widgets.list_row import caption_fit

    for caption in ("Layers", "Display range", "Color & split", "Fold change", "Statistics"):
        font = QFont()
        font.setPixelSize(pixels)
        _keep, shown = caption_fit(font, caption, "", 380, 8)
        assert shown == caption, f"{caption!r} at {pixels} px drawn {shown!r}"
