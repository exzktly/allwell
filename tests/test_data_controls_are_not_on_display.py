"""A control that changes what is computed sits on the inspector's Data side.

Review's inspector splits a page's controls three ways (``review/core/
inspector_panels.py``): **Data** — which cells or wells are counted and the
numbers computed from them, which is the band itself and the band's
``tab="data"`` panels; **Display** — how those numbers are shown, the page's
root Display panel and its rows; **Style** — the figure's export look.

The pages placed controls by feel, and several that change the numbers sat on
Display: the error band's statistic and its replicate unit on four plot pages,
the Bar tab's replicate pooling, the Heat Map's replicate-set average, the cell
scatter's gate filter, and the image stage on two image pages. Each of those is
listed below with the reason it is Data, and each page is built through the
registry's own builder so the check sees the widget where the app puts it.

The wrong implementation each case rejects: the control built back into the
page's Display panel, which is exactly where every one of them used to be.
"""

from __future__ import annotations

from tests._summary_text import as_read

import pytest
from PySide6.QtWidgets import QApplication, QToolButton, QWidget

from review.core import inspector_panels as panels
from review.core import inspector_service as svc
from tests._minimal_shell import build_page

#: page -> ``(widget key, why it is a Data control)``. A key is a widget
#: registry key; ``"row:<title>"`` is the page's band row of that title (the
#: Statistics row holds the shared error-band and replicate-unit specs,
#: ``review.core.statistics_specs``); ``"panel:<key>"`` is the row of a page built
#: for the inspector when it opens (``inspector_panels.make_spec_panel``), whose
#: control does not exist until then, so the row's own panel is what is checked.
DATA_CONTROLS: dict[str, list[tuple[str, str]]] = {
    "Bar Plots": [
        ("panel:_bar_statistics_btn", "pooling a replicate set's wells changes each column's number"),
        ("row:Statistics", "the error band's statistic is computed, not drawn, and the replicate unit changes the "
                           "spread"),
    ],
    "Line Graphs": [("row:Statistics", "the error band's statistic and the replicate unit")],
    "Response Curves": [("row:Statistics", "the error bars' statistic and the replicate unit")],
    "Scatter Plot": [
        ("row:Statistics", "the aggregate points' error bars"),
        ("_scatter_apply_gates_btn", "keeps only the gated cells: a subset of the cloud"),
    ],
    "Heat Map": [
        ("panel:_heatmap_statistics_btn", "replaces each well's value with its replicate set's average"),
        ("row:Statistics", "the statistic of the ± the grid prints and the replicate unit of that ±"),
    ],
    "Cell Browser": [("_cell_browser_source_seg", "which image the crops are cut from")],
    "Segmentation": [("panel:_review_image_stage_btn", "which stage of the image is shown")],
}


def _targets(ctx, key: str) -> list[QWidget]:
    widget = ctx.widgets.get_or_none(key)
    return [widget] if widget is not None else []


def _panels_by_content(window) -> dict[int, panels.Panel]:
    out = {}
    for button in window.findChildren(QToolButton):
        panel = panels.panel_of(button)
        if panel is not None:
            out[id(panel.content)] = panel
    return out


def _owning_panel(widget: QWidget, by_content: dict[int, panels.Panel]) -> panels.Panel | None:
    """The innermost panel *widget* was built into, or ``None`` for a band control.

    A widget inside a panel is that panel's content's descendant; a panel's
    button is a band control even though the content is parented to it, so the
    walk starts at the widget itself rather than at a panel button."""
    node = widget
    while node is not None:
        panel = by_content.get(id(node))
        if panel is not None:
            return panel
        node = node.parentWidget()
    return None


@pytest.mark.parametrize("name", sorted(DATA_CONTROLS))
def test_a_control_that_changes_the_numbers_is_on_the_data_side(name, qtbot, mini_dataset):
    ctx, window, _frame, _bands = build_page(qtbot, name, mini_dataset)
    by_content = _panels_by_content(window)
    for key, why in DATA_CONTROLS[name]:
        if key.startswith(("panel:", "row:")):
            if key.startswith("row:"):
                title = key.split(":", 1)[1]
                row = next((b for b in window.findChildren(QToolButton)
                            if (p := panels.panel_of(b)) is not None and p.title == title), None)
            else:
                row = ctx.widgets.get_or_none(key.split(":", 1)[1])
            panel = panels.panel_of(row) if row is not None else None
            assert panel is not None, f"{name}: built no {key!r} — the roster names a row the page no longer has"
            assert panel.tab == "data", (
                f"{name}: {key!r} opens on the {panel.tab} tab ({panel.title!r}), but it is a Data control — {why}")
            continue
        found = _targets(ctx, key)
        assert found, f"{name}: built no {key!r} — the roster names a control the page no longer has"
        for widget in found:
            panel = _owning_panel(widget, by_content)
            assert panel is None or panel.tab == "data", (
                f"{name}: {key!r} is on the {panel.tab} tab ({panel.title!r}), but it is a Data "
                f"control — {why}")


def _statistics_rows(window) -> list[QToolButton]:
    return [b for b in window.findChildren(QToolButton)
            if (p := panels.panel_of(b)) is not None and p.title == "Statistics"]


def _spec_widget(ctx, spec_id: str):
    """The control of spec *spec_id* on the page the inspector shows."""
    page = svc.inspector(ctx).currentWidget()
    found = [w for w in page.findChildren(QWidget) if w.property("specId") == spec_id]
    assert len(found) == 1, (spec_id, found)
    return found[0]


def test_the_statistics_row_reads_the_toggles_it_holds(qtbot, mini_dataset):
    """Pressing the real Statistics button opens it on the Data tab, and
    pressing the SEM/SD toggle inside it changes what the row reads.

    Wrong implementations: a row whose summary is read once at build time (it
    would keep saying ``SEM``), or a panel left on the Display tab."""
    ctx, window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    rows = _statistics_rows(window)
    assert len(rows) == 1
    row = rows[0]
    before = bool(ctx.state.plot.use_sem)
    assert as_read(row).startswith(f"Statistics: {'SEM' if before else 'SD'} · ")
    assert panels.press(row)
    QApplication.processEvents()
    insp = svc.inspector(ctx)
    assert svc.is_open(ctx) and insp.currentTab() == "data"
    # The SEM / SD choice is a segmented control (design language, #1375): choose the other segment.
    _spec_widget(ctx, "stat_spread").setCurrentByData(not before)
    QApplication.processEvents()
    assert bool(ctx.state.plot.use_sem) is not before
    assert as_read(row).startswith(f"Statistics: {'SD' if before else 'SEM'} · "), as_read(row)
    svc.close(ctx)


def test_the_statistics_page_is_built_for_the_inspector_and_deleted_when_it_leaves(qtbot, mini_dataset):
    """A page whose Statistics page holds only the shared specs owns it: pressing the row builds it, leaving deletes it.

    Wrong implementation: the page built once and lent, whose controls would outlive the page."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent

    ctx, window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    (row,) = _statistics_rows(window)
    assert panels.press(row)
    spread, fov = _spec_widget(ctx, "stat_spread"), _spec_widget(ctx, "stat_fov")
    svc.pop(ctx)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(spread) and not shiboken6.isValid(fov), \
        "the Statistics page was lent, not built for the inspector"


def test_choosing_sd_on_one_page_is_shown_by_every_other_pages_statistics_page(qtbot, mini_dataset):
    """The error band and the replicate unit are one setting for the whole app: pressing SD or the FOV switch on
    one page's Statistics page changes the state, and another page's Statistics row and page show it.

    Wrong implementation: a control per page that writes the state but is re-read only on its own page (the rows'
    summaries or the other page's segment would keep saying what they said before)."""
    ctx, window, frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    (line_row,) = _statistics_rows(window)
    host = frame.parentWidget()
    bar_frame = QWidget(host)
    host.layout().addWidget(bar_frame, 1)
    ctx.features.get("Bar Plots").build(ctx, bar_frame)
    (bar_row,) = [b for b in _statistics_rows(window) if b is not line_row]
    QApplication.processEvents()

    ctx.state.plot.use_sem, ctx.state.plot.use_fov_replicates = True, False
    svc.pop(ctx)
    assert panels.press(line_row)
    _spec_widget(ctx, "stat_spread").setCurrentByData(False)           # SD, pressed on Line Graphs
    QApplication.processEvents()
    assert ctx.state.plot.use_sem is False
    assert as_read(bar_row).startswith("Statistics: SD · per well"), as_read(bar_row)

    svc.pop(ctx)
    assert panels.press(bar_row)
    assert _spec_widget(ctx, "stat_spread").currentData() is False      # Bar Plots' own segment shows it
    _spec_widget(ctx, "stat_fov").click()                               # per FOV, pressed on Bar Plots
    QApplication.processEvents()
    assert ctx.state.plot.use_fov_replicates is True
    assert as_read(line_row).startswith("Statistics: SD · per FOV"), as_read(line_row)

    svc.pop(ctx)
    assert panels.press(line_row)
    assert _spec_widget(ctx, "stat_fov").isChecked() is True            # and Line Graphs' switch shows it
    svc.close(ctx)
