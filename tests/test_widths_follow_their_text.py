"""A width follows the text it holds (``ui.metrics``), and a table's columns follow their headers and cells.

A width written in pixels holds its text at one type size; phone layout scales the type after a widget is built,
and the text is cut. The helpers here measure the text in the widget's own font and add the widget's own chrome,
so the answer is the width Qt itself would ask for that text.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QWidget,
)

from ui import metrics, theme  # noqa: E402


@pytest.fixture
def themed(qapp):
    """The app's style sheet on the application, as the app runs it, and taken off again after (scale included)."""
    before = qapp.styleSheet()
    theme.apply_app_stylesheet(qapp, theme.qss())
    yield qapp
    theme.apply_ui_scale(1.0)
    qapp.setStyleSheet(before)


def _scale_type(qapp, factor: float) -> None:
    """Scale the type as phone layout and the UI scale do: the size tokens, then the style sheet built from them."""
    theme.apply_ui_scale(factor)
    theme.apply_app_stylesheet(qapp, theme.qss())
    QApplication.processEvents()


@pytest.mark.parametrize("make, text", [
    (lambda: _with(QSpinBox(), lambda w: w.setRange(0, 99999)), "99999"),
    (lambda: _with(QDoubleSpinBox(), lambda w: (w.setRange(0, 9999), w.setDecimals(2))), "9999.00"),
    (lambda: _with(QComboBox(), lambda w: (w.addItems(["Mean intensity", "a"]),
                                           w.setSizeAdjustPolicy(QComboBox.AdjustToContents))), "Mean intensity"),
    (lambda: QLabel("Denominator metric"), "Denominator metric"),
    (lambda: _with(QLabel("Quantity"), lambda w: (w.setMargin(5), w.setIndent(7))), "Quantity"),
    (lambda: QPushButton("Export plots…"), "Export plots…"),
    (lambda: _with(QPushButton("400%"), lambda w: w.setFlat(True)), "400%"),
    (lambda: QPushButton("&Save"), "&Save"),
])
def test_the_width_for_a_text_is_the_width_qt_asks_for_it(qtbot, themed, make, text):
    """Each kind of widget, holding exactly the text it is measured for, under the app's style sheet: the helper's
    width is Qt's own size hint for it, to the pixel — the chrome (frame, padding, buttons, arrow) included."""
    widget = make()
    qtbot.addWidget(widget)
    assert metrics.text_width(widget, text) == widget.sizeHint().width()


def _with(widget, setup):
    setup(widget)
    return widget


def test_a_line_edit_s_width_is_its_text_plus_a_chrome_that_does_not_depend_on_the_text(qtbot, themed):
    edit = QLineEdit()
    qtbot.addWidget(edit)
    chrome = metrics.text_width(edit, "")
    assert chrome > 0
    for text in ("12.5", "Mean intensity", "W" * 12):
        assert metrics.text_width(edit, text) == chrome + metrics.text_advance(edit, text)


def test_a_width_grows_with_the_widget_s_type(qtbot, themed):
    """The point of measuring: phone layout scales the type, and a width measured again grows with it."""
    edit = QLineEdit()
    qtbot.addWidget(edit)
    desk = metrics.chars_width(edit, 6)
    advance = metrics.text_advance(edit, "000000")
    _scale_type(themed, 1.7)
    assert metrics.text_advance(edit, "000000") >= advance * 1.6
    assert metrics.chars_width(edit, 6) > desk + advance * 0.6


def test_chars_width_is_the_width_of_that_many_digits(qtbot, themed):
    spin = QSpinBox()
    qtbot.addWidget(spin)
    assert metrics.chars_width(spin, 4) == max(metrics.text_width(spin, d * 4) for d in "0123456789")


def _table(qtbot, labels):
    table = QTableWidget(0, len(labels))
    table.setHorizontalHeaderLabels(labels)
    qtbot.addWidget(table)
    return table


def test_a_fitted_column_is_as_wide_as_its_header_and_its_widest_cell(qtbot, themed):
    table = _table(qtbot, ["Name", "Denominator metric"])
    table.insertRow(0)
    wide = QComboBox()
    wide.addItems(["a far longer metric name than the header"])
    table.setCellWidget(0, 0, wide)
    metrics.fit_columns(table)
    header = table.horizontalHeader()
    assert table.columnWidth(0) == wide.sizeHint().width()          # the cell is wider than "Name"
    assert table.columnWidth(1) == header.sectionSizeHint(1)        # the header is the widest thing in column 1


def test_kept_columns_follow_the_type_when_it_is_scaled_after_the_table_is_built(qtbot, themed):
    """Phone layout scales the type after the table is built. A fit taken once at construction held the desk's
    widths, and the phone cut "Denominator metric" (CLAUDE.md §7.10 #2)."""
    table = _table(qtbot, ["Name", "Denominator metric"])
    metrics.keep_columns_fitted(table)
    desk = table.columnWidth(1)
    assert desk == table.horizontalHeader().sectionSizeHint(1)
    _scale_type(themed, 1.7)
    assert table.columnWidth(1) == table.horizontalHeader().sectionSizeHint(1) > desk * 1.5


def test_kept_columns_take_in_a_row_added_later(qtbot, themed):
    """A row added once the table is on screen and settled (the Ratios editor's Add): nothing about the table's
    font or style changes, so only the model's own signal can ask for the fit."""
    table = _table(qtbot, ["Name"])
    metrics.keep_columns_fitted(table)
    table.show()
    qtbot.waitExposed(table)
    QApplication.processEvents()
    table.insertRow(0)
    wide = QLineEdit("x")
    wide.setMinimumWidth(400)
    table.setCellWidget(0, 0, wide)
    QApplication.processEvents()
    assert table.columnWidth(0) == 400                              # its least width, wider than its hint


def test_the_ratios_table_shows_every_header_whole_at_the_desk_and_on_a_phone(qtbot, themed):
    """The Ratios editor's columns were a tuple of pixel widths (140, 130, 150, 140, 170, 110) that held its
    headers at the desk's type size only. Built through the real panel, with a ratio in it, each column is at least
    as wide as its header, and still is once the type is scaled as a phone scales it."""
    import types

    from review.domain.ratio_models import RatioMetric
    from review.features.home.ratios.tab_view import RatioMetricsPanel

    channel = types.SimpleNamespace(
        ratio_metrics=[RatioMetric(name="gfp_over_mcherry", numerator_channel="gfp",
                                   numerator_metric="mean_intensity", denominator_channel="mcherry",
                                   denominator_metric="mean_intensity", epsilon=0.0)],
        fluor_channels=["gfp", "mcherry"])
    app = types.SimpleNamespace(_app_state=types.SimpleNamespace(channel=channel),
                                _persistence=types.SimpleNamespace(schedule_save=lambda scope: None))
    parent = QWidget()
    qtbot.addWidget(parent)
    panel = RatioMetricsPanel(app, parent)
    parent.show()
    QApplication.processEvents()
    table = panel._table
    header = table.horizontalHeader()

    def cut():
        return [header.model().headerData(c, 1) for c in range(table.columnCount())
                if table.columnWidth(c) < header.sectionSizeHint(c)]

    assert table.rowCount() == 1
    assert cut() == []
    # Each column is its header or its widest cell and no wider. The epsilon spin box's range runs to 1e9 at six
    # places (a 383 px hint); its column is sized for the text it names, and the box holds its width for the same text,
    # so the widget fits the column rather than running ~250 px past the table's last column.
    eps = table.cellWidget(0, 5)
    assert table.columnWidth(5) == max(header.sectionSizeHint(5), metrics.text_width(eps, "1000.000000")) < 200

    def eps_fits():
        QApplication.processEvents()
        assert eps.minimumWidth() <= table.columnWidth(5), (eps.minimumWidth(), table.columnWidth(5))
        assert eps.width() <= table.columnWidth(5), (eps.width(), table.columnWidth(5))

    eps_fits()
    desk = table.columnWidth(4)
    _scale_type(themed, 1.7)
    assert cut() == []
    eps_fits()
    assert table.columnWidth(4) > desk * 1.4
    assert table.columnWidth(4) == header.sectionSizeHint(4)        # "Denominator metric": its header decides it


def test_a_long_text_in_a_row_out_of_view_still_sizes_its_column(qtbot, themed):
    """Qt's own column hint reads only the rows in view on a table that is showing; the fit reads every row."""
    from PySide6.QtWidgets import QTableWidgetItem

    table = _table(qtbot, ["Name"])
    table.resize(300, 120)
    table.show()
    qtbot.waitExposed(table)
    for row in range(40):
        table.insertRow(row)
        table.setItem(row, 0, QTableWidgetItem("a" if row < 39 else "a much longer name at the very bottom"))
    metrics.fit_columns(table)
    assert table.columnWidth(0) == table.sizeHintForIndex(table.model().index(39, 0)).width() + 1


def test_kept_columns_take_in_a_header_relabelled_later(qtbot, themed):
    table = _table(qtbot, ["N"])
    metrics.keep_columns_fitted(table)
    table.show()
    qtbot.waitExposed(table)
    QApplication.processEvents()
    narrow = table.columnWidth(0)
    table.setHorizontalHeaderLabels(["A header much longer than N"])
    QApplication.processEvents()
    assert table.columnWidth(0) == table.horizontalHeader().sectionSizeHint(0) > narrow


@pytest.mark.parametrize("scale", [1.0, 1.7])
def test_the_merge_count_holds_its_widest_reading_in_the_type_it_was_built_in(qtbot, themed, scale):
    """The Concatenate dashboard's `n/total` readout was 40 px: "96/96" at the desk's type, cut at a larger one. It
    is measured for every well merged whenever the wells are set — the rail is built before they are known."""
    from datasets.concatenate.dashboard import ConcatDashboard

    _scale_type(themed, scale)
    dash = ConcatDashboard()
    qtbot.addWidget(dash)
    dash.set_wells([f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 13)])
    cnt = dash._rail["merge"][3]
    cnt.setText("96/96")
    assert cnt.width() == cnt.minimumWidth() >= cnt.sizeHint().width()


@pytest.mark.parametrize("text", ["12.5", "Mean intensity", "88888888", "W" * 12])
def test_a_line_edit_at_its_text_width_shows_the_text_whole_and_no_narrower_does(qtbot, themed, text):
    """Qt's own line edit hint is a fixed count of characters, so it is no reference here: the edit itself is. At the
    measured width the text is not scrolled with the cursor at its end; two pixels narrower it is."""
    def scrolled_by(width):
        edit = QLineEdit(text)
        qtbot.addWidget(edit)
        edit.setFixedWidth(width)
        edit.show()
        QApplication.processEvents()
        edit.setCursorPosition(len(text))
        QApplication.processEvents()
        end = edit.cursorRect().x()
        edit.setCursorPosition(0)
        QApplication.processEvents()
        return edit.fontMetrics().horizontalAdvance(text) - (end - edit.cursorRect().x())

    probe = QLineEdit(text)
    qtbot.addWidget(probe)
    width = metrics.text_width(probe, text)
    assert scrolled_by(width) == 0
    assert scrolled_by(width - 2) > 0


def test_a_count_of_digits_holds_the_widest_digit_that_many_times(qtbot, themed):
    """The app's face draws its digits at different widths ("1" is narrower than "0" or "4").

    The edit is set in the bundled face, registered as the app registers it at boot. Left to the platform's
    sans-serif, a machine without Inter installed (CI's runner) draws tabular digits, and every digit measures alike.
    """
    from startup.app_fonts import register_qt_fonts

    family, _mono = register_qt_fonts()
    assert family, "the bundled UI face did not register"
    edit = QLineEdit()
    edit.setStyleSheet(f'font-family: "{family}";')
    qtbot.addWidget(edit)
    widths = {digit: metrics.text_width(edit, digit * 8) for digit in "0123456789"}
    assert widths["4"] > widths["0"]            # the fixture: a face whose digits differ, as the app's does
    assert metrics.chars_width(edit, 8) == max(widths.values())


def _restyle(qapp, factor):
    """A switch into or out of phone layout's type, as the shell makes it: the scale, the sheet, then the widgets."""
    from ui.phone_shell import all_live_widgets, explicit_fonts, rescale_widgets

    prev = theme.ui_scale()
    fonts = explicit_fonts()
    _scale_type(qapp, factor)
    rescale_widgets(prev, factor, all_live_widgets(), fonts)
    QApplication.processEvents()


def test_a_width_measured_while_phone_type_is_on_is_scaled_from_its_desk_width(qtbot, themed):
    """phone_shell takes a fixed width set while a scale is in force for a desk literal and leaves it alone, then
    scales it on the next switch. A width measured in the phone's type stayed the phone's at the desk, and was
    multiplied again on the next switch (3x the width it needed). A held width is measured again in each type."""
    host = QWidget()
    qtbot.addWidget(host)
    _restyle(themed, 3.0)
    edit = QLineEdit("12345.67", host)
    metrics.hold_chars_width(edit, 8)
    phone = edit.width()
    assert phone == metrics.chars_width(edit, 8)
    _restyle(themed, 1.0)
    assert edit.width() == metrics.chars_width(edit, 8) < phone / 2
    _restyle(themed, 3.0)
    assert edit.width() == phone


def test_a_column_the_user_dragged_survives_the_table_being_hidden_and_shown(qtbot, themed):
    """Home's sub-tabs hide and show the Ratios table on every switch; that is not a reason to undo a drag."""
    table = _table(qtbot, ["Name"])
    metrics.keep_columns_fitted(table)
    table.show()
    qtbot.waitExposed(table)
    QApplication.processEvents()
    table.setColumnWidth(0, 300)
    table.hide()
    table.show()
    QApplication.processEvents()
    assert table.columnWidth(0) == 300


def test_a_caption_held_to_its_fields_width_stays_with_the_field_through_a_type_change(qtbot, themed):
    """Batch Export's min / max captions are as wide as the limit fields under them. Both are measured again in the
    new type; a caption set once would have been scaled by phone_shell while the field beside it was re-measured."""
    host = QWidget()
    qtbot.addWidget(host)
    field = QLineEdit(host)
    caption = QLabel("min", host)
    metrics.hold_chars_width(field, 7)
    metrics.hold_width(caption, lambda _w: metrics.chars_width(QLineEdit(), 7))
    for factor in (3.0, 1.0, 1.7):
        _restyle(themed, factor)
        assert caption.width() == field.width() == metrics.chars_width(field, 7)


def test_keeping_a_table_fitted_leaves_no_model_wrapper_behind(qapp):
    """``keep_columns_fitted`` listens to the table's C++-created model. Read as
    ``model.rowsInserted``, PySide6 6.7 caches a signal instance on the model's
    wrapper — a cycle the collector cannot see — and the wrapper outlived every
    closed window (``tests/test_a_closed_review_app_is_freed.py``). The string
    form connects without it; the refit on a new header must still happen."""
    import gc

    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QTableWidget, QWidget

    from ui.metrics import keep_columns_fitted

    def wrappers() -> int:
        gc.collect()
        return sum(type(o).__name__ == "QAbstractTableModel" for o in gc.get_objects())

    before = wrappers()
    parent = QWidget()
    table = QTableWidget(1, 2, parent)
    keep_columns_fitted(table)
    narrow = table.columnWidth(1)
    table.setHorizontalHeaderLabels(["a", "a header far wider than the column was"])
    qapp.processEvents()
    assert table.columnWidth(1) > narrow
    parent.deleteLater()
    del parent, table
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qapp.processEvents()
    assert wrappers() == before
