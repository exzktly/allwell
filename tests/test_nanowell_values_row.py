"""The Nanowells Data page's sections for which nanowells count and how their values are normalised, and the Display
page's one **Display range** row (the surfaces work, then design language, #1375).

The six settings of which nanowells count and how their values are normalised — Baseline and its average, Rim
focus, Fixed cohort, the moving average and Responding above — were a Values page behind a band row; the band is one
row now (Metric, Channel, Where, Along x), and they are lines of the Data page's *Cohort*, *Baseline* and *Smoothing*
sections — one row (*Subset, baseline & more*) into the inspector's Data tab, which is the band — each the control the page always had under the same registry name. The four
*Range* buttons beside each picture became one row of the Display page's *Pictures* section. Driven through the real
page builder in the minimal shell of ``test_nanowell_page.py``: the page is opened, its own controls are changed, and
what the inspector shows is read back.
"""

from __future__ import annotations

from tests._summary_text import as_read

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell.sections_panel import is_offered  # noqa: E402
from tests.test_nanowell_page import _loaded, page  # noqa: E402,F401

_VALUES = ("_nw_baseline_cb", "_nw_rim_focus_box", "_nw_cohort_box", "_nw_moving_spin", "_nw_baseline_moving_spin",
           "_nw_responding_edit")


def test_the_data_page_one_row_into_the_data_tab_holds_the_settings(page, qtbot):  # noqa: F811
    """The Data tab is the band, laid out as a form, and its *Subset, baseline & more* row opens the Data page that holds these."""
    _loaded(qtbot, page)
    nwc.set_view(page, "distribution")
    assert svc.open_tab(page, "data")
    inspector = svc.inspector(page)
    qtbot.mouseClick(page.widgets.get("_nw_data_btn"), Qt.LeftButton)
    assert svc.is_showing(page, page.widgets.get("_nw_data_panel"))
    for name in _VALUES:
        assert page.widgets.get("_nw_data_panel").isAncestorOf(page.widgets.get(name)), name
    assert page.widgets.get("_nw_responding_edit").isVisibleTo(inspector)       # Distribution counts against it
    # The dataset's QC turns Rim focus on, and the page says so where the setting is.
    assert page.widgets.get("_nw_rim_focus_box").isChecked()
    page.widgets.get("_nw_cohort_box").setChecked(True)
    assert page.widgets.get("_nw_cohort_box").isChecked() and nwc._state(page).cohort is True


def test_the_values_are_not_offered_on_a_view_that_draws_no_value(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    for view in ("qc", "identity"):
        nwc.set_view(page, view)
        for name in _VALUES:
            assert not is_offered(page, page.widgets.get(name)), (view, name)
    nwc.set_view(page, "trajectories")
    assert is_offered(page, page.widgets.get("_nw_baseline_cb"))
    # Trajectories counts no threshold: its line of the page is not offered there.
    assert not is_offered(page, page.widgets.get("_nw_responding_edit"))


def test_the_display_tab_holds_the_one_display_range_row(page, qtbot):  # noqa: F811
    from review.core import inspector_panels as panels

    _loaded(qtbot, page)
    from review.features.nanowell._section_controls import DISPLAY_SPECS

    assert [spec.registry for spec in DISPLAY_SPECS] == ["_nw_display_range_btn"]
    display = page.widgets.get("_nw_display_btn")
    panel = panels.panel_of(display)
    assert panel is not None and panel.root and panel.tab == "appearance"
    rng = page.widgets.get("_nw_display_range_btn")
    assert panel.content.isAncestorOf(rng)
    assert as_read(rng) == "Display range: auto ›"
    assert svc.open_tab(page, "appearance")
    qtbot.mouseClick(rng, Qt.LeftButton)
    assert svc.is_showing(page, page.widgets.get("_nw_range_page"))
    nwc.set_display_range(page, 2.0, 50.0)
    assert as_read(rng) == "Display range: 2–50 ›"
