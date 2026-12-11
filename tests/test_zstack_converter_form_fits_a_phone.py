"""The converters' pages with the ``Z stacks`` row shown fit a phone (the row only appears once a scan has found a stack).

Split from ``tests/test_zstack_converter_form.py`` because this half is geometry, which runs locally and never in CI
(``tests/_lanes.py::UI_LANE_FILES``), where that file is behaviour and must keep running there. The every-page render test
measures a page before anything is chosen, so it never sees the row (CLAUDE.md §7.10 #1): each page is scanned onto an
11-plane source and measured in the phone-scaled Datasets pane.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_phone_fit import _min_width, datasets_pane  # noqa: F401  (the module-scoped phone-scaled pane)
from tests.test_zstack_converter_form import (
    DEPTH, _czi, _drive_ome, _drive_packed, _nd2, _offered, _ome,
)

@pytest.mark.parametrize("tool, kind, make, drive", [
    ("Convert ND2", "nd2_import", _nd2, _drive_packed),
    ("Convert CZI", "czi_import", _czi, _drive_packed),
    ("Convert OME-TIFF", "ome_import", _ome, _drive_ome),
])
def test_a_converter_page_with_the_z_row_shown_fits_a_phone(datasets_pane, tmp_path, tool, kind, make, drive):
    """The pane at phone layout's touch and type scale, in a 400 px page, after a scan found a stack: the page the
    every-page render test never measures, because it measures a page before anything is chosen."""
    from PySide6.QtWidgets import QScrollArea

    from ui import phone_fit

    datasets_pane.show_tool(tool)
    QApplication.processEvents()
    page = datasets_pane._controllers[kind].page
    drive(page, make(tmp_path, DEPTH), tmp_path / "dest")
    QApplication.processEvents()
    assert _offered(page) == (True, True), "the scan found a stack and the row is not shown"
    areas = [a for a in page.findChildren(QScrollArea) if a.isVisible() and a.widget() is not None]
    area = max(areas, key=lambda a: a.widget().height())
    phone_fit.fit(area)
    try:
        QApplication.processEvents()
        need, have = _min_width(area.widget()), area.viewport().width()
        assert need <= have, f"{tool} with the Z stacks row shown is {need} px wide in a {have} px page"
        assert page._z_import_cb.isVisible() and page._z_label.isVisible()
        assert page._z_label.mapTo(area.viewport(), page._z_label.rect().topLeft()).x() >= 0
    finally:
        phone_fit.unfit(area)
