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
    assert metrics.chars_width(spin, 4) == metrics.text_width(spin, "0000")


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
    desk = table.columnWidth(4)
    _scale_type(themed, 1.7)
    assert cut() == []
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
