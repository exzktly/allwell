"""Row U35: the track editor's cell inspector is the app's right-hand property inspector, not a look of its own.

Each test holds one piece of the reuse at the boundary a person sees it at, against the thing it reuses rather than against a
number written here: the column's ground and edge are the docked panel's (``widgets.docked_panel.take_docked_look``), drawn in
pixels under the application stylesheet; its header is built from the parts of ``widgets.inspector.Inspector``'s; every group of
rows is a ``CollapsibleSection`` at the Properties panel's rank holding the Properties panel's own grid, compared with a real
``ExportStyleSidebar``'s; a relative is the app's quiet button (row U48); *Copy values* sits in a foot under the scrolling sections,
as the Properties panel's commands do. The cell, the frame summary and the pair come from a real editor
(``tests.test_tracking_editor_inspector.Rig``).
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QPushButton, QScrollArea

from review.features.tracking import editor_inspector_view as view
from review.features.tracking import inspector_compute as ic
from tests.test_tracking_editor_inspector import CENTRE, Rig, a_real_runs_columns  # noqa: F401 — fixtures
from tests.test_tracking_editor_tools import clean_memo, desk  # noqa: F401 — fixtures
from ui import theme
from widgets.collapsible_section import GROUP, CollapsibleSection
from widgets.elided_label import ElidedLabel
from widgets.focus_chip import FocusChip
from widgets.overflow_row import OverflowRow
from widgets.stepper import control_row_height

pytest.importorskip("tifffile")

CELL_SECTIONS = ["Links", "Measurements", view.MORE_TITLE, "Status", "Edits to this cell"]
#: The frame summary's sections at frame 5 (``02h30m``): the lost cells' section names the frame before it (row U52).
SUMMARY_SECTIONS = ["Cells by link state", "Lost after 02h00m", "Problems ahead", "Edits"]


@pytest.fixture
def rig(qtbot, tmp_path):
    return Rig(qtbot, tmp_path)


def _grid(section: CollapsibleSection) -> QGridLayout:
    (grid,) = section.body().findChildren(QGridLayout)
    return grid


def _properties_grid(qtbot, monkeypatch) -> QGridLayout:
    """A section grid of a real Properties panel (``ExportStyleSidebar``), the thing the cell inspector's rows must be."""
    from matplotlib.figure import Figure

    from review.features.export.properties_view import ExportStyleSidebar
    from tests._properties_access import _stub_app

    fig = Figure(figsize=(4, 3))
    fig.add_subplot(111).plot([1, 2], [1, 2])
    app = _stub_app()
    app._line_fig = fig
    monkeypatch.setattr(ExportStyleSidebar, "_redraw_bound_figure", lambda self: True, raising=False)
    sidebar = ExportStyleSidebar(app, None, fig, None, default_name="line")
    qtbot.addWidget(sidebar)
    sections = [s for s in sidebar.findChildren(CollapsibleSection) if s.body().findChildren(QGridLayout)]
    assert sections, "the Properties panel built no section grid to compare with"
    return _grid(sections[0])


def _assert_properties_grid(grid: QGridLayout, properties: QGridLayout) -> None:
    assert grid.columnMinimumWidth(0) == properties.columnMinimumWidth(0) == theme.Metrics.dock_label_w
    assert (grid.horizontalSpacing(), grid.verticalSpacing()) == (properties.horizontalSpacing(), properties.verticalSpacing())
    assert (grid.columnStretch(0), grid.columnStretch(1)) == (properties.columnStretch(0), properties.columnStretch(1)) == (0, 1)


# ── the ground and the edge ─────────────────────────────────────────────────────────────────────────────────


def test_the_column_is_drawn_on_the_docked_panels_ground_with_its_hairline_on_the_edge_facing_the_strip(qtbot, qapp):
    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    try:
        inspector = view.CellInspector(open_=True)
        qtbot.addWidget(inspector)
        inspector.resize(theme.Metrics.cell_inspector_w, 600)
        inspector.show()
        assert inspector.property("dockedPanel") is True and inspector.property("edge") == "left"
        image = inspector.grab().toImage()
        ground = image.pixelColor(image.width() // 2, image.height() * 3 // 4).name().upper()    # the empty scroll area
        edge = image.pixelColor(0, image.height() * 3 // 4).name().upper()
        assert ground == theme.Colors.rail.upper() != theme.Colors.canvas.upper()
        assert edge == theme.Colors.border_subtle.upper()
    finally:
        qapp.setStyleSheet(before)


# ── the header ──────────────────────────────────────────────────────────────────────────────────────────────


def test_the_header_is_built_from_the_app_inspectors_parts(qtbot):
    from widgets.inspector import Inspector

    reference = Inspector()
    inspector = view.CellInspector(open_=True)
    qtbot.addWidget(reference)
    qtbot.addWidget(inspector)
    heading = inspector.heading()
    # The same text role as the app inspector's title, whatever that role is: the editor follows the shared header.
    assert heading.property("textRole") == reference.title_label.property("textRole") == "sectionHeading"
    assert heading.property("role") is None                           # no property nothing reads (test_theme_selectors)
    # The column folds from the handle on its left edge (row U65): the header holds no button.
    assert [b for b in inspector._head.findChildren(QAbstractButton)] == []


# ── sections and rows ───────────────────────────────────────────────────────────────────────────────────────


def test_a_picked_cells_groups_are_properties_sections_with_the_properties_panels_grid_and_row_height(rig, monkeypatch):
    properties = _properties_grid(rig.qtbot, monkeypatch)
    rig.pick(3, 7)
    sections = rig.inspector.sections()
    assert [s.titleText() for s in sections] == CELL_SECTIONS
    for section in sections:
        assert isinstance(section, CollapsibleSection) and section.property("level") == GROUP
        _assert_properties_grid(_grid(section), properties)
    measurements = _grid(sections[1])
    area = rig.inspector.value_label("Area (px)")
    row = measurements.getItemPosition(measurements.indexOf(area))[0]
    assert measurements.rowMinimumHeight(row) == control_row_height()      # a Properties row's height: one holding a field
    assert area.property("textRole") == view.VALUE_ROLE == "number"      # row U48: the number role, right-aligned
    assert area.alignment() & Qt.AlignRight
    assert rig.inspector.more_section() is sections[2] and not sections[2].isExpanded()


def test_the_summary_and_a_pair_are_built_of_the_same_sections(rig, monkeypatch):
    properties = _properties_grid(rig.qtbot, monkeypatch)
    rig.goto(5)
    assert isinstance(rig.ready(), ic.SummaryState)
    assert [s.titleText() for s in rig.inspector.sections()] == SUMMARY_SECTIONS
    for section in rig.inspector.sections():
        _assert_properties_grid(_grid(section), properties)
    rig.tool("Merge")
    rig.cell(*CENTRE[7](5))
    rig.cell(*CENTRE[8](5))
    assert isinstance(rig.ready(), ic.PairState)
    assert [s.titleText() for s in rig.inspector.sections()] == ["The two cells", "Merged cell"]
    for section in rig.inspector.sections():
        _assert_properties_grid(_grid(section), properties)


def test_a_section_a_person_folds_stays_folded_when_the_next_cell_is_drawn(rig):
    rig.pick(3, 7)
    (measurements,) = [s for s in rig.inspector.sections() if s.titleText() == "Measurements"]
    rig.qtbot.mouseClick(measurements.header(), Qt.LeftButton)
    assert not measurements.isExpanded()
    rig.pick(7, 3)                                                    # another cell: the page is built again
    again = {s.titleText(): s for s in rig.inspector.sections()}
    assert again["Measurements"] is not measurements and not again["Measurements"].isExpanded()
    assert again["Links"].isExpanded()


# ── links and the foot ──────────────────────────────────────────────────────────────────────────────────────


def test_a_relative_is_a_quiet_button_that_goes_to_a_cell(rig):
    # Row U48 replaced the status bar's FocusChip (a tight bold pill unlike any button of the app's) with the app's quiet button.
    rig.pick(3, 7)
    link = rig.inspector.button(f"InspectorChip_3 @ {rig.inspector.state().parent.timepoint}")
    assert isinstance(link, QPushButton) and link.property("variant") == "quiet"
    assert not isinstance(link.parent(), FocusChip)


def test_copy_values_is_in_a_foot_under_the_sections_at_the_right_and_only_for_a_cell(rig):
    rig.pick(3, 7)
    inspector = rig.inspector
    copy = inspector.button(view.COPY_NAME)
    foot = inspector.foot()
    assert isinstance(foot, OverflowRow) and copy.parent() is foot and foot.isVisibleTo(inspector)
    scroll = inspector.findChild(QScrollArea)
    assert not scroll.isAncestorOf(copy)                              # fixed under the scrolling sections
    top = copy.mapTo(inspector, QPoint(0, 0)).y()
    assert top >= scroll.mapTo(inspector, QPoint(0, 0)).y() + scroll.height()
    right = copy.mapTo(inspector, QPoint(copy.width(), 0)).x()
    assert inspector.width() - right <= theme.Spacing.sm + theme.Spacing.xs   # at the right, inside the foot's margin
    rig.tools.cancel()
    rig.goto(5)
    from tests.test_tracking_editor_strip import hover

    hover(rig, 0, 0)
    assert isinstance(rig.ready(), ic.SummaryState) and not foot.isVisibleTo(inspector)
    assert view.COPY_NAME not in inspector.button_names()


# ── the column's width ──────────────────────────────────────────────────────────────────────────────────────


def test_a_cells_page_fits_the_column_with_its_sections_open_folded_and_with_a_long_status(rig, qapp):
    """A folded header as wide as its title and its preview widened the page past the viewport, and with no sideways scroll
    the right-aligned values were cut off (an area of 25 read ``2``)."""
    before = qapp.styleSheet()
    qapp.setStyleSheet(theme.qss())
    try:
        inspector = rig.inspector
        state = rig.pick(3, 7)
        # the style sheet draws a section by its object name, so none may have one of its own
        assert {s.objectName() for s in inspector.sections()} == {"CollapsibleSection"}
        assert inspector.more_section().titleText() == view.MORE_TITLE
        inspector._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)    # the narrowest the viewport gets
        assert inspector.width() == theme.Metrics.cell_inspector_w

        def over() -> int:
            qapp.processEvents()
            return inspector._scroll.widget().minimumSizeHint().width() - inspector._scroll.viewport().width()

        assert not inspector.more_section().isExpanded() and over() <= 0
        for section in inspector.sections():
            section.setExpanded(False)
        assert over() <= 0
        previews = {s.titleText(): s.findChild(ElidedLabel, view.SUMMARY_VALUE_NAME) for s in inspector.sections()}
        qapp.processEvents()
        assert not previews["Links"].is_elided() and not previews[view.MORE_TITLE].is_elided()    # room enough: drawn whole
        status = ("Created", "Track edited", "Removed from the tracks")
        inspector.show_state(replace(state, status=status))
        assert over() <= 0
        (shown,) = [s for s in inspector.sections() if s.titleText() == "Status"]
        preview = shown.findChild(ElidedLabel, view.SUMMARY_VALUE_NAME)
        assert preview.is_elided() and preview.toolTip() == ", ".join(status)
        assert preview.property("textRole") == "help"
    finally:
        qapp.setStyleSheet(before)
