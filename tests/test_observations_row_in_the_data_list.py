"""*Observations* in the Data tab's list reads as the rows around it: its name, then its value and ›.

The button stands in a slot of the Plotting band on a phone and in Split View, and at the right end of the tab row at
the desk (``app_shell_view.place_page_tab_trailing``), so the band read as a form holds a plain widget with the button
inside, or nothing, and the button arrives and leaves while the form stands. Driven through the real builders: the
band's Observations row, the page's tab row and the band's ``setForm``, which the desk's Data tab and the phone's
sheet both call.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QLabel, QSizePolicy, QSplitter, QTabBar, QVBoxLayout, QWidget  # noqa: E402

from core import phone_layout  # noqa: E402
from review.core import app_shell_view as shell  # noqa: E402
from review.core import observation_band as ob  # noqa: E402
from review.domain.observation import NANOWELLS  # noqa: E402
from widgets.control_band import ControlBand  # noqa: E402
from widgets.list_row import LIST_ROW_PROPERTY, painter_of, text_width  # noqa: E402


@pytest.fixture
def plotting(qtbot, tmp_path):
    from tests._minimal_shell import load_dataset, minimal_shell
    from tests.fixtures.nanowell_dataset import build_nanowell_dataset

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    root = build_nanowell_dataset(tmp_path / "nw")
    load_dataset(ctx, root / "out")
    ctx.state.dataset.data_dir = root / "out"
    window._h_pane = QSplitter(Qt.Horizontal)               # where the inspector's column goes
    window.setCentralWidget(window._h_pane)
    central = QWidget()
    window._h_pane.addWidget(central)
    column = QVBoxLayout(central)
    host = shell.build_page_tabs_host(window, central)
    column.addWidget(host)
    bar = QTabBar()
    bar.addTab("Bar Plots")
    shell.register_page_tabs(window, "Plotting", bar)
    band = ControlBand(central)
    column.addWidget(band)
    ob.build_observation_controls(ctx, band)
    ob.refresh(ctx, "Bar Plots")
    window.resize(700, 500)
    window.show()
    yield ctx, window, band
    if phone_layout.is_on():
        phone_layout.set_on(False)


def _split(ctx, window, on: bool) -> None:
    ctx.runtime.split.active = on
    shell.show_page_tabs(window, "Plotting")


def _phone(ctx, window, on: bool) -> None:
    phone_layout.set_on(on)


def _form(band):
    band.setForm(True, label_width=110, row_height=44, gap=8)
    return band.form()


def _row(ctx, form):
    slot = ctx.widgets.get("_plotting_observations_grp")
    return next(row for row, item in form.rows("Data") if item is slot)


def _names(row) -> list[str]:
    return [c.text() for c in row.findChildren(QLabel, options=Qt.FindDirectChildrenOnly) if not c.isHidden()]


def _rings(row) -> list:
    return [c for c in row.findChildren(QWidget, options=Qt.FindDirectChildrenOnly) if type(c).__name__ == "_RowRing"]


def _desk_look(button) -> tuple:
    return (button.property(LIST_ROW_PROPERTY), painter_of(button), button.sizePolicy().horizontalPolicy(),
            button.minimumWidth(), button.maximumWidth(), button.property("ringOnRow"))


def _reads_as_a_row(ctx, form, value: str) -> None:
    row, button = _row(ctx, form), ctx.widgets.get("_plotting_observations_btn")
    assert not row.isHidden()
    assert _names(row) == ["Observations"]
    assert row.layout().itemAt(0).widget().text() == "Observations", "the name is not the row's left column"
    name = row.layout().itemAt(0).widget()
    assert name.maximumWidth() == min(110, text_width(name.font(), "Observations"))
    assert painter_of(button).parts(button) == ("", value)
    assert button.sizePolicy().horizontalPolicy() == QSizePolicy.Expanding
    assert button.accessibleName() == f"Observations: {value}"


@pytest.mark.parametrize("move", [_phone, _split], ids=["phone", "split view"])
@pytest.mark.parametrize("form_first", [True, False], ids=["while the form stands", "before the form"])
def test_the_row_reads_like_its_neighbours_and_the_tab_row_gets_its_button_back(plotting, qtbot, move, form_first):
    """Wrong implementations: only an item that is itself the button dressed (the slot's boxed button stays), the
    button dressed only as the form is built (it arrives later when the desk inspector is already open), or the look
    left on the button as it goes back to the tab row."""
    ctx, window, band = plotting
    shell.show_page_tabs(window, "Plotting")
    button = ctx.widgets.get("_plotting_observations_btn")
    page = window._page_tabs_by_name["Plotting"]
    assert button.parentWidget() is page
    before = _desk_look(button)
    if form_first:
        form = _form(band)
        assert _row(ctx, form).isHidden(), "a row for a button that stands on the tab row"
        move(ctx, window, True)
    else:
        move(ctx, window, True)
        form = _form(band)
    for _round in range(2):                               # a second move finds nothing left over from the first
        _reads_as_a_row(ctx, form, "Cells")
        move(ctx, window, False)
        assert button.parentWidget() is page
        assert _desk_look(button) == before
        assert _row(ctx, form).isHidden() and _names(_row(ctx, form)) == []
        qtbot.wait(1)                                     # lets the dropped name and ring be deleted
        assert len(_row(ctx, form).findChildren(QLabel, options=Qt.FindDirectChildrenOnly)) == 0
        assert not _rings(_row(ctx, form))
        move(ctx, window, True)
    _reads_as_a_row(ctx, form, "Cells")


def test_the_rows_hairline_shows_under_the_whole_row(plotting, qtbot):
    """Wrong implementation: the slot left with the sheet's blanket fill, which covers the line under the value."""
    from PySide6.QtGui import QColor

    from ui import theme

    ctx, window, band = plotting
    _split(ctx, window, True)
    window.setStyleSheet(theme.qss())
    form = _form(band)
    row, button = _row(ctx, form), ctx.widgets.get("_plotting_observations_btn")
    qtbot.waitUntil(button.isVisible)
    shot = row.grab().toImage()
    y = shot.height() - 1
    under_name = shot.pixelColor(20, y)
    assert under_name == QColor(theme.Colors.border_subtle), "no hairline at all: the sheet's rule did not apply"
    assert shot.pixelColor(shot.width() - 20, y) == under_name


def test_a_changed_value_shows_in_the_row_and_the_form_undone_gives_the_button_back(plotting, monkeypatch):
    ctx, window, band = plotting
    button = ctx.widgets.get("_plotting_observations_btn")
    _split(ctx, window, True)
    before = _desk_look(button)
    form = _form(band)
    monkeypatch.setattr("review.core.plot_orchestrator.redraw_every_scope", lambda c: None)
    ctx.widgets.get("_plotting_binder").write("plot.observations", NANOWELLS)
    _reads_as_a_row(ctx, form, "Nanowells")
    band.setForm(False)
    assert _desk_look(button) == before
    assert button.parentWidget() is ctx.widgets.get("_plotting_observations_grp")
    _split(ctx, window, False)                            # the form's host is not deleted yet: it must not take
    _split(ctx, window, True)                             # the button back up as it returns to the slot
    assert _desk_look(button) == before


def test_a_press_on_the_name_presses_the_button_and_the_row_rings_with_its_focus(plotting, qtbot):
    ctx, window, band = plotting
    _split(ctx, window, True)
    form = _form(band)
    row, button = _row(ctx, form), ctx.widgets.get("_plotting_observations_btn")
    band.show()
    from review.core import inspector_service

    name = row.layout().itemAt(0).widget()
    qtbot.waitUntil(button.isVisible)
    qtbot.mouseClick(name, Qt.LeftButton)
    assert inspector_service.inspector(ctx).currentKey() == "Observations"
    [ring] = _rings(row)
    button.setFocus(Qt.TabFocusReason)
    qtbot.waitUntil(button.hasFocus)
    assert not ring.isHidden() and row.layout().contentsMargins().left() > 0
    _split(ctx, window, False)                            # the button leaves a row that stays
    assert row.layout().contentsMargins().left() == 0
    assert button.property("ringOnRow") is None
    pressed = []
    button.clicked.connect(lambda *_: pressed.append(True))
    qtbot.mouseClick(row, Qt.LeftButton)                  # the row the button left presses nothing
    assert pressed == []


def test_a_standard_plate_shows_no_row(qtbot, mini_dataset):
    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, mini_dataset)
    band = ControlBand()
    qtbot.addWidget(band)
    ob.build_observation_controls(ctx, band)
    ob.refresh(ctx, "Bar Plots")
    form = _form(band)
    assert _row(ctx, form).isHidden()


def test_a_held_button_fills_the_row_and_gets_its_ceiling_back(qtbot):
    from review.core.inspector_panels import make_popover_button
    from PySide6.QtWidgets import QHBoxLayout

    band = ControlBand()
    qtbot.addWidget(band)
    button = make_popover_button("Fit", band, tab="data")[0]
    button.setMaximumWidth(80)
    holder = QWidget()
    QHBoxLayout(holder).addWidget(button)
    band.add_scope("", holder)
    form = _form(band)
    row = next(row for row, item in form.rows("Data") if item is holder)
    assert _names(row) == ["Fit"] and button.maximumWidth() > 80
    band.setForm(False)
    assert button.maximumWidth() == 80


def test_a_widget_holding_an_ordinary_button_is_left_alone(qtbot):
    from PySide6.QtWidgets import QHBoxLayout, QPushButton

    band = ControlBand()
    qtbot.addWidget(band)
    holder, button = QWidget(), QPushButton("Run")
    QHBoxLayout(holder).addWidget(button)
    band.add_scope("", holder)
    row = next(row for row, item in _form(band).rows("Data") if item is holder)
    assert _names(row) == [] and painter_of(button) is None
    assert _rings(row) == []


def test_a_widget_holding_more_than_such_a_button_is_not_taken_for_it(qtbot):
    """Wrong implementation: any item with a panel row's button somewhere in it, which would name a whole group after
    one of its buttons."""
    from review.core.inspector_panels import make_popover_button
    from PySide6.QtWidgets import QHBoxLayout

    band = ControlBand()
    qtbot.addWidget(band)
    button = make_popover_button("Fit", band, tab="data")[0]
    holder = QWidget()
    lay = QHBoxLayout(holder)
    lay.addWidget(button)
    lay.addWidget(QWidget())
    band.add_scope("", holder)
    form = _form(band)
    row = next(row for row, item in form.rows("Data") if item is holder)
    assert _names(row) == [] and painter_of(button) is None
    assert _rings(row) == []


@pytest.mark.parametrize("kind", ["QComboBox", "QLabel", "QPushButton"])
def test_an_empty_widget_given_something_else_later_is_not_made_a_row(qtbot, kind):
    from PySide6 import QtWidgets

    band = ControlBand()
    qtbot.addWidget(band)
    holder = QWidget()
    lay = QtWidgets.QHBoxLayout(holder)
    band.add_scope("", holder)
    row = next(row for row, item in _form(band).rows("Data") if item is holder)
    added = getattr(QtWidgets, kind)()
    if kind != "QComboBox":
        added.setText("a: b")
    lay.addWidget(added)
    assert _names(row) == [] and _rings(row) == []
    assert not added.property("ringOnRow") and added.property(LIST_ROW_PROPERTY) is None
