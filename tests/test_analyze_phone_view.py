"""Analyze in phone layout: the form is the page, the run a strip above it.

Reported: in phone layout the Analyze pane was "basically unusable" — it opened
on an idle dashboard and an empty log, its whole form was behind ☰, and Run sat
at the foot of a ~3,500 px column inside that drawer. ``analyze/phone_view.py``
rearranges the same widgets into two views (Settings, Progress) and moves the
run controls to a bar at the bottom of the pane; leaving phone layout puts
everything back.

The real window's wiring (the page button, the rail collapse leaving the form
alone) is pinned in ``test_phone_layout_app.py``; this file pins the view
itself on a bare ``AnalyzeTab``. So is the plate being laid out afresh when
the strip leaves its compact form (``PlateProgress.setCompact``): a bare pane
could not reproduce the stale grid the real window drew, so a test here would
pass with the fix deleted.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from analyze.phone_view import PROGRESS, SETTINGS
from core import phone_layout
from core.panes import PANEL_IS_PAGE
from ui import theme


@pytest.fixture
def tab(qtbot):
    from analyze.tab import AnalyzeTab
    t = AnalyzeTab()
    qtbot.addWidget(t)
    t.resize(420, 900)
    t.show()
    qtbot.waitExposed(t)
    yield t
    phone_layout.set_on(False)


def _pump() -> None:
    for _ in range(5):
        QApplication.processEvents()


def test_phone_layout_makes_the_form_the_page_with_run_at_the_foot(tab):
    # The log waits behind "Show log" until a run starts (the Run card); open it, as a user would, so the
    # layout below is measured with it on screen.
    tab._raw_log_cb.click()
    form = tab._left_sidebar
    splitter = form.parentWidget()
    run_row = tab._run_btn.parentWidget()
    home = run_row.parentWidget()
    view = tab._phone_view

    phone_layout.set_on(True)
    _pump()
    assert view.current() == SETTINGS
    assert splitter.orientation() == Qt.Vertical
    assert splitter.indexOf(form) == 1, "the run strip is not above the form"
    assert form.isVisible() and form.property(PANEL_IS_PAGE)
    assert form.width() == splitter.width(), "the form kept its desk rail width"
    assert tab._dashboard.isCompact() and not tab._log.isVisible()
    lay = tab.layout()
    assert lay.indexOf(run_row) == lay.count() - 1, "Run is not at the foot of the pane"
    assert run_row.objectName() == "PhoneRunBar"
    # The shell lends a row of this kind to the bottom strip (``ui/phone_shell._lend_strip_row``), so phone layout has
    # one bar at the foot rather than the run bar above the strip.
    from widgets import form_registry
    assert form_registry.kind_of(run_row) == "strip"

    phone_layout.set_on(False)
    _pump()
    assert splitter.orientation() == Qt.Horizontal
    assert splitter.indexOf(form) == 0
    assert run_row.parentWidget() is home and run_row.objectName() == ""
    assert not tab._dashboard.isCompact() and not form.property(PANEL_IS_PAGE)
    assert form.isVisible() and tab._log.isVisible()


def test_progress_shows_the_run_and_hides_the_form(tab):
    # The log waits behind "Show log" until a run starts (the Run card); open it, as a user would, so the
    # layout below is measured with it on screen.
    tab._raw_log_cb.click()
    view = tab._phone_view
    phone_layout.set_on(True)
    _pump()
    view.show_view(PROGRESS)
    _pump()
    assert view.current() == PROGRESS
    assert not tab._left_sidebar.isVisible()
    assert not tab._dashboard.isCompact() and tab._log.isVisible()
    view.show_view(SETTINGS)
    _pump()
    assert tab._left_sidebar.isVisible() and tab._dashboard.isCompact()


def test_a_run_starting_shows_progress(tab):
    """The Stop button turning enabled is what every way of starting a run
    shares; it, not the Run button, is what the view watches."""
    view = tab._phone_view
    phone_layout.set_on(True)
    _pump()
    tab._stop_btn.setEnabled(False)
    assert view.current() == SETTINGS
    tab._stop_btn.setEnabled(True)
    assert view.current() == PROGRESS
    assert not tab._left_sidebar.isVisible()


def test_a_run_starting_at_the_desk_changes_nothing(tab):
    view = tab._phone_view
    tab._stop_btn.setEnabled(False)
    tab._stop_btn.setEnabled(True)
    assert view.current() == SETTINGS
    assert tab._left_sidebar.isVisible() and not tab._dashboard.isCompact()



def _y_in(tab, w) -> tuple[int, int]:
    top = w.mapTo(tab, w.rect().topLeft()).y()
    return top, top + w.height()


@pytest.fixture
def hosted(tab):
    """The pane as a child placed by geometry, as in the real window: a
    top-level pane grows to its own minimum height and the page is never
    short. Yields ``place(w, h)``, which sizes the page."""
    from PySide6.QtWidgets import QWidget
    host = QWidget()
    host.resize(390, 360)
    tab.setParent(host)
    host.show()
    phone_layout.set_on(True)
    tab._dashboard.setStacked(True)   # the shell's half of phone layout
    _pump()

    def place(w: int, h: int) -> None:
        # Placed once phone layout is on, as the shell lays the pane into the
        # page. Placed before, the geometry is clamped to the *desktop*
        # layout's minimum, which under the app's stylesheet is 361 px.
        host.resize(w, h)
        tab.setGeometry(0, 0, w, h)
        _pump()
        assert tab.height() == h

    try:
        yield place
    finally:
        # The pane is the fixture's to tear down, not the host's to delete.
        tab.setParent(None)
        host.deleteLater()


def _bottom_of(tab, w) -> int:
    return _y_in(tab, w)[1]


def test_progress_on_a_short_screen_fits_the_page_without_scrolling(tab, hosted):
    """Reported: in phone layout the log box and the page's scroll bar were
    clipped by the run controls, and the outer scroll bar read as part of the
    log. The page fits: the plate shrinks, at its own aspect, so the dashboard,
    a readable log and the run bar are all on screen at once, and no scroll bar
    is shown. (The column sits in a scroll area that scrolls only when even the
    plate's floor does not fit — ``test_progress_shorter_than_its_floor_scrolls``.
    This test used to require no scroll area at all, which was stricter than the
    report and forbade that fallback.)

    Run under the bare style sheet, where the page's floor is 520 px; the application's own sheet raises that floor
    to 541 px (``test_progress_fits_under_the_application_style_sheet``)."""
    _assert_progress_fits(tab, hosted, 520)


def test_progress_fits_under_the_application_style_sheet(tab, hosted, qapp):
    """The window the user sees always carries ``theme.qss()``, which pads the Card header (+5 px), the Card border
    (+2) and the Card body (+12) and so raises the Progress column's floor from 497 to 516 px, and the run bar from
    23 to 25: the page needs 541 px under the sheet, where the bare-sheet test above passes at 520. Below 541 the
    page scrolls, which is the floor's designed fallback, not a defect; at 560 px it must still fit by shrinking the
    plate, so the sheet's padding cannot have eaten the fit unnoticed."""
    sheet_before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    try:
        _assert_progress_fits(tab, hosted, 560)
    finally:
        qapp.setStyleSheet(sheet_before)


def _assert_progress_fits(tab, hosted, height: int) -> None:
    # The log waits behind "Show log" until a run starts (the Run card); open it, as a user would, so the
    # layout below is measured with it on screen.
    tab._raw_log_cb.click()
    from PySide6.QtWidgets import QScrollArea
    from analyze.phone_view import LOG_MIN_LINES
    view = tab._phone_view
    dash, log, plate = tab._dashboard, tab._log, tab._dashboard._plate
    run_bar = tab._run_btn.parentWidget()
    # Short enough that the full-width plate does not fit, tall enough that the plate's floor does.
    hosted(390, height)
    view.show_view(PROGRESS)
    _pump()

    column = view._parts()[2]
    assert not any(isinstance(a, QScrollArea) and a.isAncestorOf(dash) and a.verticalScrollBar().isVisible()
                   for a in tab.findChildren(QScrollArea)), \
        "the Progress page shows a scroll bar though it fits"
    plate_top, plate_bottom = _y_in(tab, plate)
    log_top, log_bottom = _y_in(tab, log)
    bar_top = _y_in(tab, run_bar)[0]
    assert plate_bottom <= _bottom_of(tab, dash) <= log_top, \
        f"the plate (to y={plate_bottom}) runs into the log (from y={log_top})"
    assert log_bottom <= bar_top == _bottom_of(tab, column), \
        f"the log (to y={log_bottom}) runs under the run bar (from y={bar_top})"
    assert _bottom_of(tab, run_bar) == tab.height()
    lines = (log.height() - 2 * log.frameWidth()) // log.fontMetrics().lineSpacing()
    assert lines >= LOG_MIN_LINES, f"the log keeps {lines} lines, not {LOG_MIN_LINES}"
    # Shrunk by width and height together: a height cap alone at full width
    # squeezes the wells flat and runs the plate's labels together.
    assert plate.height() == plate.heightForWidth(plate.width())
    natural = plate.heightForWidth(dash.plate_room_width())
    assert plate.maximumHeight() < natural, "the plate did not give way"


def test_progress_shorter_than_its_floor_scrolls_rather_than_overlapping(tab, hosted):
    """A page shorter than the column with its plate at its floor — a phone held sideways, 432 px, less the bars —
    has nothing left to give. The column's layout laid the stage rail and the plate out under their least heights,
    on top of the colour key. It keeps its least height in a scroll area and
    scrolls. Wrong implementations: the column laid straight into the splitter (laid out under its least), or a
    scroll area measured by the column's own height (the fit then never shrinks the plate at all)."""
    from PySide6.QtWidgets import QApplication

    from tests._layout_checks import laid_out_under_least

    view = tab._phone_view
    plate = tab._dashboard._plate
    hosted(780, 220)
    view.show_view(PROGRESS)
    _pump()
    column = view._parts()[2]
    assert laid_out_under_least(tab) == []
    assert column.height() >= column.minimumSizeHint().height()
    assert view._scroll.verticalScrollBar().maximum() > 0, "the column does not scroll"
    # The fit still took what it could: the plate is at its floor, not at its full width.
    assert plate.maximumHeight() < plate.heightForWidth(tab._dashboard.plate_room_width())
    hosted(780, 900)
    QApplication.processEvents()
    _pump()
    assert view._scroll.verticalScrollBar().maximum() == 0, "with room, the column still scrolls"


def test_progress_on_a_tall_screen_keeps_the_full_width_plate(tab, hosted):
    """The fit only takes what the page lacks: with room to spare the plate is
    as wide as the column, as it was before the fit existed."""
    view = tab._phone_view
    plate = tab._dashboard._plate
    hosted(390, 1400)
    view.show_view(PROGRESS)
    _pump()
    natural = plate.heightForWidth(tab._dashboard.plate_room_width())
    assert plate.maximumHeight() == natural


def test_the_fit_follows_the_page_when_it_grows_again(tab, hosted):
    """A rotation or a resize refits: the plate shrunk for a short page grows
    back on a tall one rather than keeping the cap it was given."""
    view = tab._phone_view
    plate = tab._dashboard._plate
    hosted(390, 480)
    view.show_view(PROGRESS)
    _pump()
    natural = plate.heightForWidth(tab._dashboard.plate_room_width())
    assert plate.maximumHeight() < natural
    hosted(390, 1400)
    assert plate.maximumHeight() == natural


def test_leaving_phone_layout_hands_back_the_log_and_plate_sizes(tab, hosted):
    from widgets.plate_geometry import apply_plate_geometry
    view = tab._phone_view
    dash, log, plate = tab._dashboard, tab._log, tab._dashboard._plate
    log_min = log.minimumHeight()
    hosted(390, 360)
    view.show_view(PROGRESS)
    _pump()
    assert log.minimumHeight() > log_min
    dash.setStacked(False)
    phone_layout.set_on(False)
    _pump()
    assert log.minimumHeight() == log_min
    expected = (plate.maximumWidth(), plate.maximumHeight())
    apply_plate_geometry(plate, role="status")
    assert (plate.maximumWidth(), plate.maximumHeight()) == expected, \
        "the plate kept the phone fit's caps at the desk"


def test_settings_keeps_the_strip_and_desk_gets_the_column_back(tab):
    # The log waits behind "Show log" until a run starts (the Run card); open it, as a user would, so the
    # layout below is measured with it on screen.
    tab._raw_log_cb.click()
    view = tab._phone_view
    form = tab._left_sidebar
    splitter = form.parentWidget()
    phone_layout.set_on(True)
    _pump()
    view.show_view(PROGRESS)
    _pump()
    view.show_view(SETTINGS)
    _pump()
    right = view._parts()[2]
    assert splitter.widget(0) is view._scroll and view._scroll.isAncestorOf(right)
    assert right.maximumHeight() < 1000, "the Settings strip is not capped at its height"
    assert view._scroll.maximumHeight() < 1000, "the Settings strip's scroll area is not capped at its height"
    view.show_view(PROGRESS)
    _pump()
    phone_layout.set_on(False)
    _pump()
    assert [splitter.widget(i) for i in range(splitter.count())] == [form, right]
    assert right.isVisible() and tab._dashboard.isVisible() and tab._log.isVisible()


def test_settings_sideways_gives_the_page_to_the_form_and_follows_a_turn(tab, hosted):
    """Sideways the run strip, the form's pinned footer and the run bar left the form's scroll area 108 px of a
    432 px window — a sliver. The strip is dropped from Settings sideways and comes back upright; the pane
    turning (the shell does not tell the view) is what re-decides it."""
    view = tab._phone_view
    right = view._parts()[2]
    form = tab._left_sidebar
    hosted(390, 780)
    assert view.current() == SETTINGS
    assert right.isVisibleTo(tab), "upright, Settings lost its run strip"
    upright_form = form.height()

    hosted(780, 390)
    assert not right.isVisibleTo(tab), "sideways, the run strip still takes the page's height"
    assert form.height() >= 0.6 * tab.height(), f"the form is {form.height()} px of a {tab.height()} px pane"

    hosted(390, 780)
    assert right.isVisibleTo(tab), "the strip did not come back when the pane turned upright"
    assert form.height() == upright_form

    hosted(780, 390)
    view.show_view(PROGRESS)
    _pump()
    assert right.isVisibleTo(tab), "Progress lost the run column sideways"
    phone_layout.set_on(False)
    _pump()
    assert right.isVisibleTo(tab) and tab._dashboard.isVisible()


def test_a_drag_on_a_status_plate_scrolls_the_page(qtbot):
    """The run dashboard's plate fills most of the Progress page; if it kept
    every drag that started on it, there would be almost nowhere left to
    scroll from. A plate that selects wells still keeps its drags."""
    from ui.phone_shell import _plate_owns_drag
    from widgets.plate_geometry import apply_plate_geometry
    from widgets.well_plate_selector import WellPlateSelector
    status, picker = WellPlateSelector(), WellPlateSelector()
    qtbot.addWidget(status)
    qtbot.addWidget(picker)
    apply_plate_geometry(status, role="status")
    apply_plate_geometry(picker, role="picker")
    assert not _plate_owns_drag(status) and not _plate_owns_drag(status._grid)
    assert _plate_owns_drag(picker) and _plate_owns_drag(picker._grid)
    status.setReportOnly(False)                          # a read-out made a control again keeps its drags
    assert _plate_owns_drag(status) and _plate_owns_drag(status._grid)


def test_a_plate_is_known_by_what_it_declares_not_by_its_class_name(qtbot):
    """The shell found a plate by ``type(w).__name__ in ("WellPlateSelector", "_PlateGrid")``, so a view's own
    subclass of the plate — a different name, the same drag — lost every drag that started on its frame to the
    page's scroll. It declares instead (``form_registry.declare_drag_owner``), and the shell reads that."""
    from ui.phone_shell import _plate_owns_drag
    from widgets.well_plate_selector import WellPlateSelector

    class PaintPlate(WellPlateSelector):
        pass

    plate = PaintPlate()
    qtbot.addWidget(plate)
    assert _plate_owns_drag(plate)
    plate.setReportOnly(True)
    assert not _plate_owns_drag(plate)


def test_sideways_the_stage_rail_sits_beside_the_plate_without_its_bars(qtbot):
    """Sideways the page is ~264 pt tall; with the stage rail above it the
    plate had under a hundred points left. Beside it, the rail takes its
    minimum width — its per-stage bars go, the dot and count saying the same —
    and the plate the rest of the row. Upright, all of it comes back."""
    from PySide6.QtWidgets import QBoxLayout
    from widgets.run_dashboard import RunDashboard
    dash = RunDashboard()
    qtbot.addWidget(dash)
    dash.resize(440, 300)
    dash.show()
    dash.setStacked(True)
    bars = [row.bar for row in dash._rail.values()]
    assert bars and all(b.isVisibleTo(dash) for b in bars)
    assert dash._body_lay.direction() == QBoxLayout.TopToBottom
    upright_room = dash.plate_room_width()

    dash.setRailBeside(True)
    _pump()
    assert dash._body_lay.direction() == QBoxLayout.LeftToRight
    assert not any(b.isVisibleTo(dash) for b in bars)
    rail = dash._rail_host
    assert rail.maximumWidth() == rail.minimumSizeHint().width()
    assert dash.plate_room_width() == (dash._body.width() - rail.width()
                                       - dash._body_lay.spacing())
    assert dash.plate_room_width() < upright_room

    dash.setRailBeside(False)
    _pump()
    assert dash._body_lay.direction() == QBoxLayout.TopToBottom
    assert all(b.isVisibleTo(dash) for b in bars)
    assert dash.plate_room_width() == upright_room



def test_a_taller_stage_rail_beside_the_plate_is_room_the_plate_may_take(qtbot):
    """Sideways the stage rail sits beside the plate. A remote run has five
    stages, so the rail can be the taller of the two, and then it, not the
    plate, sets the body row's minimum height. The fit reads the plate's room
    from the column's minimum, which hides that, so ``_fit_progress`` adds
    ``rail_height_beside_plate``: the rail's height above the plate's, beside
    it only — above the plate (upright) the rail's height is not the plate's
    to take."""
    from widgets.run_dashboard import RunDashboard
    dash = RunDashboard()
    qtbot.addWidget(dash)
    dash.reset(remote=True, total=4)
    dash.show()
    plate = dash._plate
    dash.setStacked(True)
    plate.setMinimumHeight(40)
    assert dash.rail_height_beside_plate(plate) == 0          # rail above the plate
    dash.setRailBeside(True)
    _pump()
    plate.setMinimumHeight(40)
    rail_min = dash._rail_host.minimumSizeHint().height()
    assert rail_min > 40
    assert dash.rail_height_beside_plate(plate) == rail_min - 40
    plate.setMinimumHeight(rail_min + 10)
    assert dash.rail_height_beside_plate(plate) == 0          # the plate is the taller
    dash.setStacked(False)
    assert dash.rail_height_beside_plate(plate) == 0          # the desk: no fit at all


def test_the_run_log_wraps_on_a_phone_and_not_at_the_desk(tab):
    """The log is Analyze's, so its phone form is Analyze's phone view's: the
    shell is not handed it. Wrong implementation: nothing sets the mode, which a
    log left at NoWrap would pass in the desk half only."""
    from PySide6.QtWidgets import QTextEdit

    assert tab._log.lineWrapMode() == QTextEdit.NoWrap
    phone_layout.set_on(True)
    _pump()
    assert tab._log.lineWrapMode() == QTextEdit.WidgetWidth
    phone_layout.set_on(False)
    _pump()
    assert tab._log.lineWrapMode() == QTextEdit.NoWrap


def test_sideways_the_dashboard_is_capped_only_while_the_log_is_beside_it(tab, hosted):
    """The shell caps the sideways dashboard so the log has the rest of the row
    (``phone_layout.SIDEWAYS_SUMMARY_CAP``). With the log closed nothing is
    beside it: the capped dashboard sat in a third of a 1280 px card and wrapped
    its colour key onto a second line."""
    dash = tab._dashboard
    cap = 300
    # What ``PhoneShell._apply_analyze_columns`` does to a dashboard sideways.
    dash.setProperty(phone_layout.SIDEWAYS_SUMMARY_CAP, cap)
    dash.setMaximumWidth(cap)
    hosted(1280, 720)
    tab._phone_view.show_view(PROGRESS)
    _pump()
    assert not tab._raw_log_cb.isChecked()
    assert dash.maximumWidth() > 1000, "the cap held with no log beside the dashboard"
    assert dash.width() > cap

    tab._raw_log_cb.click()
    _pump()
    assert dash.maximumWidth() == cap, "the log opened and the dashboard kept the whole row"

    tab._raw_log_cb.click()
    _pump()
    assert dash.maximumWidth() > 1000


def test_the_shell_records_the_sideways_cap_it_applies():
    """The Progress view reads the cap the shell wrote; a shell that applied the
    cap without recording it would leave the view nothing to restore."""
    import ast
    from pathlib import Path

    from tests._repo_scan import parse_source
    src = Path(__file__).resolve().parents[1] / "ui" / "phone_shell.py"
    fn = next(n for n in ast.walk(parse_source(src))
              if isinstance(n, ast.FunctionDef) and n.name == "_apply_analyze_columns")
    body = ast.unparse(fn)
    assert "SIDEWAYS_SUMMARY_CAP" in body and "setProperty" in body


def test_settings_upright_shows_the_whole_run_strip_without_scrolling(tab, hosted):
    """Upright, Settings keeps the run strip above the form. Wrapped in a scroll area for Progress (F5), the strip had
    only a cap and no floor, so the splitter squeezed it to a 54 px viewport over its 151 px of content: a sliver that
    scrolled, with the status line out of sight (the every-page render test's ``sliver`` on ``analyze/Settings``).
    Wrong implementation: a cap alone, or a height measured once before the dashboard goes compact."""
    view = tab._phone_view
    hosted(432, 800)
    view.show_view(PROGRESS)
    _pump()
    view.show_view(SETTINGS)
    _pump()
    box = view._scroll.widget()
    assert view._scroll.isVisibleTo(tab), "upright, Settings lost its run strip"
    assert view._scroll.viewport().height() >= box.height() > 0, (
        f"the Settings strip scrolls: a {view._scroll.viewport().height()} px viewport over {box.height()} px")
